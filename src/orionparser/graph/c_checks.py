"""Constraint checks of the C graph builder that need types or constants (docs/specs/c-property-graph-spec.md
§12.8.1, 2026-12-10, audit4): Orion rejects what Clang 18 rejects where the builder has the information.

Every check reports Clang's first error at Clang's place (the analysis's message, ``CUnit.diagnostic``).  The
GNU mode follows Clang's lenient tier (§12.8: implicit int / implicit function declarations / -Wreturn-type are
accepted there); the strict mode (``gnu_extensions=False``) is Clang -std=c17 -pedantic-errors, which also
reports the extensions marked ``pedantic`` (never inside a system header or under ``__extension__``).
Nothing is checked in tolerant mode (§13).

Checks (Clang's diagnostic in parentheses):
  * array bounds: a negative constant ("declared as an array with a negative size" / "array size is negative",
    at the bound); a variable bound at file scope ("variable length array declaration not allowed at file
    scope", at the name)
  * integer constant expressions (case values, enumerator values, bit-field widths, _Static_assert): reading a
    non-const object or calling a function ("expression is not an integer constant expression", at the
    expression); a const object or a comma: folded by Clang, an extension (pedantic); a floating case value
    ("integer constant expression must have integer type")
  * _Static_assert whose condition is 0 ("static assertion failed", at the condition)
  * duplicate case values in one switch (Clang's ActOnFinishSwitchStmt order: the smallest value first, at the
    later case; a GNU case range that overlaps, at its low value)
  * return: a void expression from a non-void function ("returning 'void' from a function with incompatible
    result type", at the expression); strict mode: a value from a void function, no value from a non-void one
    (-Wreturn-type, at `return`), a void expression from a void function (pedantic)
  * a conditional expression with exactly one void side (pedantic, at that side)
  * arithmetic on `void *` / pointers to functions and sizeof / _Alignof of void or a function type (pedantic,
    GNU extensions: at the operator / the operand)
  * an inline function with external linkage that uses a static function or file-scope static variable
    (pedantic, C17 6.7.4p3: at the use)
  * a typedef redefined with a different type, a name redefined as a different kind of symbol in the same scope
    (at the new name)
"""
from __future__ import annotations

PTR, ARR, FUN = "ptr", "array", "func"

_BUILTIN_WORDS = {"signed", "unsigned", "short", "long", "int", "char", "_Bool", "void", "float", "double",
                  "_Complex", "__int128"}


def _canonical_words(words):
    """A builtin type written as specifier words (any order, C17 6.7.2p2) -> one canonical spelling, or None if
    it is not a plain builtin type.  `char`, `signed char` and `unsigned char` are three types."""
    parts = words.split()
    if not parts or any(p not in _BUILTIN_WORDS for p in parts):
        return None
    count = {w: parts.count(w) for w in _BUILTIN_WORDS}
    sign = "unsigned" if count["unsigned"] else "signed" if count["signed"] else None
    if count["char"]:
        return {None: "char", "signed": "signed char", "unsigned": "unsigned char"}[sign]
    for name in ("void", "_Bool"):
        if count[name]:
            return name
    if count["float"] or count["double"]:
        name = "float" if count["float"] else "long double" if count["long"] else "double"
        return ("_Complex " if count["_Complex"] else "") + name
    if count["__int128"]:
        return ("unsigned " if sign == "unsigned" else "") + "__int128"
    size = "short" if count["short"] else "long long" if count["long"] == 2 else "long" if count["long"] else "int"
    return ("unsigned " if sign == "unsigned" else "") + size


class SemanticError(ValueError):
    """A constraint the builder found violated; ``offset`` is its place in the preprocessed text."""

    def __init__(self, message, offset):
        super().__init__(message)
        self.offset = offset


class SemanticChecks:
    """Mixin of CGraphBuilder: the checks above."""

    def checks_init(self, unit):
        self.check_on = (not getattr(unit, "tolerant", False) or getattr(unit, "force_checks", False)) \
            and hasattr(unit, "diagnostic")
        self.strict = not getattr(unit, "gnu_extensions", True)
        self.extension_depth = 0
        self.switch_cases = []

    # -- reporting ---------------------------------------------------------------------------------------------
    def reject(self, offset, message, pedantic=False):
        if not self.check_on or offset is None:
            return
        if pedantic:
            if not self.strict or self.extension_depth:
                return
            loc = self.loc_at(offset, offset + 1)
            if loc is not None and getattr(loc, "in_system_header", False):
                return
        raise SemanticError(self.unit.diagnostic(offset, message), offset)

    def start_of(self, e):
        span = self.positions.get(id(e)) if isinstance(e, dict) else None
        return span[0] if span else None

    def end_of(self, e):
        span = self.positions.get(id(e)) if isinstance(e, dict) else None
        return span[1] if span else None

    def written_start(self, e):
        """Where expression ``e`` starts as written, its enclosing parentheses included (Clang's ParenExpr)."""
        start, end = self.start_of(e), self.end_of(e)
        if start is None or end is None:
            return start
        while True:
            before = start - 1
            while before >= 0 and self.source[before].isspace():
                before -= 1
            after = end
            while after < len(self.source) and self.source[after].isspace():
                after += 1
            if before >= 0 and self.source[before] == "(" and after < len(self.source) and self.source[after] == ")":
                start, end = before, after + 1
            else:
                return start

    def operand_start(self, e):
        """Where the operand of `sizeof x` / `sizeof(x)` starts (after the keyword): Clang points there."""
        start = self.start_of(e)
        if start is None:
            return None
        at = start
        while at < len(self.source) and (self.source[at].isalnum() or self.source[at] == "_"):
            at += 1
        while at < len(self.source) and self.source[at].isspace():
            at += 1
        return at

    def operator_after(self, e, op):
        """The offset of operator ``op`` written right after expression ``e``."""
        end = self.end_of(e)
        if end is None:
            return None
        at = end
        while at < len(self.source) and (self.source[at].isspace() or self.source[at] in ")"):
            if self.source[at] == ")":
                break
            at += 1
        return at if self.source.startswith(op, at) else self.token_after(end, op)

    # -- types -------------------------------------------------------------------------------------------------
    def void_type(self, ct):
        ct = self.resolve(ct)
        return ct is not None and ct[0] == "void" and not ct[1]

    def pointee_kind(self, ct):
        """"void" for a pointer to void, "function" for a pointer to a function, None otherwise / unknown."""
        ct = self.resolve(ct)
        if ct is None or ct[1][:1] != (PTR,):
            return None
        rest = ct[1][1:]
        if rest[:1] == (FUN,):
            return "function"
        if not rest:
            inner = self.resolve((ct[0], ()))
            if inner is not None and inner[0] == "void" and not inner[1]:
                return "void"
        return None

    # -- pointer arithmetic, sizeof ----------------------------------------------------------------------------
    def check_pointer_arithmetic(self, e, op, left, right):
        if not self.check_on or not self.strict or op not in ("+", "-"):
            return
        kinds = [self.pointee_kind(self.ctype.get(side)) for side in (left, right)]
        if op == "-" and kinds[0] and kinds[1]:
            self.reject(self.operator_after(e["left"], "-"), "arithmetic on pointers to void is a GNU extension",
                        pedantic=True)
        for kind in kinds:
            if kind:
                what = "a pointer to void" if kind == "void" else "a pointer to the function type"
                self.reject(self.operator_after(e["left"], op), f"arithmetic on {what} is a GNU extension",
                            pedantic=True)

    def check_increment(self, e, op, child):
        if not self.check_on or not self.strict:
            return
        kind = self.pointee_kind(self.ctype.get(child))
        if kind:
            offset = self.start_of(e) if e.get("prefix", True) else self.operator_after(e["operand"], op)
            self.reject(offset, f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                                f"is a GNU extension", pedantic=True)

    def check_compound_assignment(self, e, op, left):
        if not self.check_on or not self.strict or op not in ("+=", "-="):
            return
        kind = self.pointee_kind(self.ctype.get(left))
        if kind:
            self.reject(self.operator_after(e["left"], op),
                        f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                        f"is a GNU extension", pedantic=True)

    def check_sizeof(self, e, op, ct, type_operand):
        if not self.check_on or not self.strict or ct is None:
            return
        resolved = self.resolve(ct)
        if resolved is None:
            return
        what = "sizeof" if op == "sizeof" else "alignof"
        offset = self.start_of(e) if type_operand else self.operand_start(e)
        if resolved[0] == "void" and not resolved[1]:
            self.reject(offset, f"invalid application of '{what}' to a void type", pedantic=True)
        elif resolved[1][:1] == (FUN,):
            self.reject(offset, f"invalid application of '{what}' to a function type", pedantic=True)

    # -- conditional, return -----------------------------------------------------------------------------------
    def check_conditional(self, e, then_node, else_node):
        if not self.check_on or not self.strict or e.get("consequent") is None:
            return
        sides = [(e["consequent"], then_node), (e["alternate"], else_node)]
        voids = [self.void_type(self.ctype.get(node)) for _, node in sides]
        if voids[0] != voids[1]:
            side = sides[0][0] if voids[0] else sides[1][0]
            self.reject(self.written_start(side), "C99 forbids conditional expressions with only one void side",
                        pedantic=True)

    def check_return(self, s, value):
        if not self.check_on or self.fn is None:
            return
        fct = self.resolve(self.ctype.get(self.fn.node))
        if fct is None or fct[1][:1] != (FUN,):
            return
        returned = self.resolve((fct[0], fct[1][1:]))
        if returned is None:
            return
        void_function = returned[0] == "void" and not returned[1]
        name = self.fn.name
        keyword = self.start_of(s)
        expression = s.get("expression")
        if expression is None:
            if not void_function:                # (Clang: ext_return_missing_expr, DefaultError)
                self.reject(keyword, f"non-void function '{name}' should return a value")
            return
        ct = self.ctype.get(value)
        if ct is None:
            try:
                typed = self.evaluator.type_of(expression)      # (literals, sizeof …)
            except (KeyError, TypeError, AttributeError, ValueError):
                typed = None
            ct = typed[0] if typed is not None else None
        if ct is None:
            return
        void_value = self.void_type(ct)
        if void_function:
            if void_value:
                self.reject(keyword, f"void function '{name}' should not return void expression", pedantic=True)
            else:                                # (Clang: ext_return_has_expr, DefaultError)
                self.reject(keyword, f"void function '{name}' should not return a value")
        elif void_value:
            self.reject(self.written_start(expression),
                        "returning 'void' from a function with incompatible result type")

    def check_void_value(self, offset, value, message):
        """A void expression used as a value: an initializer of an object, the right side of an assignment."""
        if not self.check_on or value is None:
            return
        if self.void_type(self.ctype.get(value)):
            self.reject(offset, message)

    def check_void_assignment(self, e, op, right):
        if op == "=":
            self.check_void_value(self.operator_after(e["left"], op), right,
                                  "assigning from incompatible type 'void'")
        else:
            self.check_void_value(self.operator_after(e["left"], op), right,
                                  "invalid operands to binary expression (void)")

    # -- inline functions (C17 6.7.4p3) ------------------------------------------------------------------------
    def check_internal_in_inline(self, e, target):
        if not self.check_on or not self.strict or self.fn is None or self.unevaluated:
            return
        fdata = self.nodes[self.fn.node]
        if not fdata.get("inline") or fdata.get("storage") == "static":
            return
        data = self.nodes[target]
        internal = data.get("storage") == "static" and (
            data["kind"] == "Func" or (data["kind"] == "Var" and data.get("role") == "global"))
        if internal:
            self.reject(self.start_of(e), f"static {'function' if data['kind'] == 'Func' else 'variable'} "
                                          f"'{data.get('name')}' is used in an inline function with external linkage",
                        pedantic=True)

    # -- integer constant expressions --------------------------------------------------------------------------
    def ice_problem(self, e):
        """None if ``e`` may be an integer constant expression; "error" if Clang cannot fold it (it reads an
        object that is not const, or calls a function); "fold" if Clang folds it (a const object, a comma):
        an extension; "float" for a floating constant."""
        worst = None
        stack = [(e, False)]
        while stack:
            x, unevaluated = stack.pop()
            if not isinstance(x, dict):
                if isinstance(x, list):
                    stack.extend((y, unevaluated) for y in x)
                continue
            kind = x.get("type")
            if kind in ("TypeName",):
                continue
            if kind == "UnaryExpression" and x.get("operator") in ("sizeof", "_Alignof", "__alignof__"):
                stack.append((x["operand"], True))
                continue
            if kind == "GNUTypeof":
                continue
            if unevaluated:
                stack.extend((v, True) for v in x.values() if isinstance(v, (dict, list)))
                continue
            if kind == "Identifier":
                target = self.lookup(x["name"])
                if target is None:
                    continue
                data = self.nodes[target]
                if data["kind"] == "Var" and data.get("role") == "enumerator":
                    continue
                if data["kind"] == "Var" and "const" in (data.get("qualifiers") or ()) \
                        and not data.get("pointer_depth") and not data.get("array_dims"):
                    worst = worst or "fold"
                    continue
                return "error"
            if kind in ("CallExpression",):
                callee = x.get("callee") or {}
                if callee.get("type") == "Identifier" and callee.get("name", "").startswith("__builtin_"):
                    continue                    # (`__builtin_constant_p` … are constants)
                return "error"
            if kind in ("AssignmentExpression",) or (kind == "UnaryExpression" and x.get("operator") in ("++", "--")):
                return "error"
            if kind == "CommaExpression":
                worst = worst or "fold"
            if kind in ("GNUStatementExpression", "CompoundLiteral"):
                return "error"
            stack.extend((v, False) for k, v in x.items() if isinstance(v, (dict, list)))
        return worst

    def check_ice(self, e, what):
        """``what``: "case", "enumerator", "bit-field", "static-assert"."""
        if not self.check_on or e is None:
            return
        if what == "case" and e.get("type") == "NumericLiteral" and isinstance(self.evaluator.number(e["raw"]),
                                                                                 float):
            self.reject(self.written_start(e), "integer constant expression must have integer type")
        problem = self.ice_problem(e)
        if problem == "error":
            self.reject(self.written_start(e), "static assertion expression is not an integral constant expression"
                        if what == "static-assert" else "expression is not an integer constant expression")
        elif problem == "fold":
            self.reject(self.written_start(e), "expression is not an integer constant expression; folding it to a "
                                          "constant is a GNU extension", pedantic=True)

    def check_static_assert(self, s, value):
        self.check_ice(s["test"], "static-assert")
        if value == 0:
            self.reject(self.written_start(s["test"]), "static assertion failed")

    # -- array bounds ------------------------------------------------------------------------------------------
    def check_bound(self, size, value, name=None):
        if isinstance(value, int) and value < 0:
            self.reject(self.written_start(size), f"'{name}' declared as an array with a negative size" if name
                        else "array size is negative")

    def check_file_scope_vla(self, chain, name, name_offset):
        if self.fn is not None or not self.check_on:
            return
        for d in chain:
            if d["type"] == "ArrayDeclarator" and d.get("size") is not None:
                value = self.constant(d["size"])
                if not isinstance(value, int) and self.ice_problem(d["size"]) == "error":
                    self.reject(name_offset, "variable length array declaration not allowed at file scope")

    # -- switch ------------------------------------------------------------------------------------------------
    def check_switch(self, cases):
        """Duplicate case values of one switch (Clang's ActOnFinishSwitchStmt)."""
        if not self.check_on:
            return
        scalars = sorted(((v, at, e) for v, last, at, e in cases if last is None and isinstance(v, int)),
                         key=lambda c: (c[0], c[1]))
        for (v1, _, _), (v2, at, e) in zip(scalars, scalars[1:]):
            if v1 == v2:
                self.reject(self.written_start(e), f"duplicate case value '{v2}'")
        ranges = sorted(((v, last, at, e) for v, last, at, e in cases
                         if last is not None and isinstance(v, int) and isinstance(last, int) and v <= last),
                        key=lambda c: c[0])
        values = [s[0] for s in scalars]
        from bisect import bisect_left, bisect_right
        for i, (lo, hi, at, e) in enumerate(ranges):
            k = bisect_left(values, lo)
            overlap = k < len(values) and values[k] < hi
            j = bisect_right(values, hi)
            overlap = overlap or (j > 0 and values[j - 1] >= lo)
            overlap = overlap or (i > 0 and lo <= ranges[i - 1][1])
            if overlap:
                self.reject(self.written_start(e), "duplicate case value")

    # -- redeclarations ----------------------------------------------------------------------------------------
    def canonical_type(self, ct, dims=(), depth=0):
        """A comparable form of a ctype, or None when it is not known well enough to compare."""
        if ct is None or depth > 20:
            return None
        base, derivs = ct
        if isinstance(base, int):
            if base in self.typedef_ct:
                inner = self.canonical_type(self.typedef_ct[base], self.typedef_dims.get(base, ()), depth + 1)
                return None if inner is None else (inner[0], tuple(derivs) + inner[1], tuple(dims) + inner[2])
            return (("tag", base), tuple(derivs), tuple(dims))
        if isinstance(base, str):
            name = _canonical_words(base)
            if name is None:
                return None
            return (("builtin", name), tuple(derivs), tuple(dims))
        return None

    def check_typedef_redefinition(self, name, node, offset):
        if not self.check_on or offset is None:
            return
        previous = self.scopes[-1].get(name)
        if previous is None or previous == node:
            return
        data = self.nodes[previous]
        if not (data["kind"] == "Type" and data.get("category") == "typedef"):
            self.reject(offset, f"redefinition of '{name}' as different kind of symbol")
            return
        old = self.canonical_type(self.typedef_ct.get(previous), self.typedef_dims.get(previous, ()))
        new = self.canonical_type(self.typedef_ct.get(node), self.typedef_dims.get(node, ()))
        if old is None or new is None:
            return
        if any(not isinstance(d, int) for d in old[2] + new[2]):
            if old[:2] != new[:2]:
                self.reject(offset, f"typedef redefinition with different types")
            return
        if old != new:
            self.reject(offset, f"typedef redefinition with different types")

    def check_ordinary_redefinition(self, name, offset):
        """An object / function named like a typedef of the same scope."""
        if not self.check_on or offset is None:
            return
        previous = self.scopes[-1].get(name)
        if previous is not None and self.nodes[previous]["kind"] == "Type" \
                and self.nodes[previous].get("category") == "typedef":
            self.reject(offset, f"redefinition of '{name}' as different kind of symbol")
