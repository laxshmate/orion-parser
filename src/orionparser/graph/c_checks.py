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

_UNSIGNED_NAMES = {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long",
                   "unsigned __int128", "char16_t"}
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
        self.check_node = None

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
        collected = getattr(self.unit, "collected_semantic", None)
        if collected is not None:
            # (the part of a file before a syntax error, completed: every error is kept with the end of the
            # construct it is about; only those that end before the syntax error count)
            node = self.check_node
            until = self.end_of(node) if isinstance(node, dict) and self.end_of(node) is not None else offset
            collected.append((offset, until, self.unit.diagnostic(offset, message)))
            return
        raise SemanticError(self.unit.diagnostic(offset, message), offset)

    def about(self, node):
        """The AST node the next check is about (its end bounds where the error can be reported, see reject)."""
        self.check_node = node
        return node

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
        self.about(e)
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
        self.about(e)
        if not self.check_on or not self.strict:
            return
        kind = self.pointee_kind(self.ctype.get(child))
        if kind:
            offset = self.start_of(e) if e.get("prefix", True) else self.operator_after(e["operand"], op)
            self.reject(offset, f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                                f"is a GNU extension", pedantic=True)

    def check_compound_assignment(self, e, op, left):
        self.about(e)
        if not self.check_on or not self.strict or op not in ("+=", "-="):
            return
        kind = self.pointee_kind(self.ctype.get(left))
        if kind:
            self.reject(self.operator_after(e["left"], op),
                        f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                        f"is a GNU extension", pedantic=True)

    def check_sizeof(self, e, op, ct, type_operand):
        self.about(e)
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
        self.about(e)
        if not self.check_on or not self.strict or e.get("consequent") is None:
            return
        sides = [(e["consequent"], then_node), (e["alternate"], else_node)]
        voids = [self.void_type(self.ctype.get(node)) for _, node in sides]
        if voids[0] != voids[1]:
            side = sides[0][0] if voids[0] else sides[1][0]
            self.reject(self.written_start(side), "C99 forbids conditional expressions with only one void side",
                        pedantic=True)

    def check_return(self, s, value):
        # (Clang's ActOnReturnStmt runs before the `;` is looked for: the end of the value bounds it)
        self.about(s.get("expression"))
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
        # (-Wno-error=return-type, the lenient tier: GNU mode only, -pedantic-errors keeps them errors)
        return_type = not (getattr(self.unit, "lenient", False) and not self.strict)
        if expression is None:
            if not void_function and return_type:      # (Clang: ext_return_missing_expr, DefaultError)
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
            elif return_type:                    # (Clang: ext_return_has_expr, DefaultError)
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
        self.about(e)
        if op == "=":
            self.check_void_value(self.operator_after(e["left"], op), right,
                                  "assigning from incompatible type 'void'")
        else:
            self.check_void_value(self.operator_after(e["left"], op), right,
                                  "invalid operands to binary expression (void)")

    # -- inline functions (C17 6.7.4p3) ------------------------------------------------------------------------
    def check_internal_in_inline(self, e, target):
        self.about(e)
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

    # -- main (Clang's Sema::CheckMain: a hosted implementation; -ffreestanding, the lenient tier, skips it) --
    def check_main(self, info, chain, declarator):
        """The file-scope declarations of `main`: not `inline` (at it), not `_Noreturn` (an extension, at it),
        returning `int` ("'main' must return 'int'", at the first type specifier), at most 3 parameters, of the
        types `int`, `char **`, `char **` (`char const **`, `char * const *`, `char const * const *` too) — at
        the name.  A K&R or `()` main is not checked (Clang's FunctionNoProtoType)."""
        self.about(None)
        if not self.check_on or self.fn is not None or getattr(self.unit, "lenient", False) \
                or not chain or chain[0]["type"] != "FunctionDeclarator":
            return
        type_start, inline_at, noreturn_at = self.positions.get(("main", id(declarator)), (None, None, None))
        name_at = self.name_offset(declarator)
        if inline_at is not None:
            self.reject(inline_at, "'main' is not allowed to be declared inline")
        if noreturn_at is not None:
            self.reject(noreturn_at, "'main' is not allowed to be declared _Noreturn", pedantic=True)
        base = info["base"]
        returned = self.canonical_type((base[0], tuple(self.derivs(chain[1:])) + tuple(base[1])))
        if returned is not None and (returned[:2] != (("builtin", "int"), ()) or (len(chain) == 1 and info["quals"])):
            self.reject(type_start if type_start is not None else name_at, "'main' must return 'int'")
        parameters = chain[0]["parameters"]
        if not parameters or parameters[0]["type"] == "Identifier":
            return
        variadic = any(p["type"] == "Ellipsis" for p in parameters)
        parameters = [p for p in parameters if p["type"] != "Ellipsis"]
        if len(parameters) == 1 and parameters[0]["declarator"] is None and self.is_void(parameters[0]):
            parameters = []
        if variadic:
            self.reject(name_at, "'main' is not allowed to be declared variadic", pedantic=True)
        if len(parameters) > 3:
            self.reject(name_at, f"too many parameters ({len(parameters)}) for 'main': must be 0, 2, or 3")
        for index, param in enumerate(parameters[:3]):
            fits = self.main_parameter_fits(param, "int" if index == 0 else "char **")
            if fits is False:
                self.reject(name_at, f"{('first', 'second', 'third')[index]} parameter of 'main' "
                                     f"({('argument count', 'argument array', 'environment')[index]}) must be of type "
                                     f"'{'int' if index == 0 else 'char **'}'")

    def main_parameter_fits(self, param, expected):
        """True / False if the parameter's type is / is not ``expected`` as CheckMain takes it (the top-level
        qualifiers aside; for `char **`, `const` at the inner levels too); None if it is not known."""
        if param.get("type") != "Parameter":
            return None
        specs = param["specifiers"]
        quals = {s for s in specs if isinstance(s, str) and s in ("const", "volatile", "restrict", "_Atomic")}
        named = [s for s in specs if isinstance(s, dict)]
        if named:
            if len(named) > 1 or named[0].get("type") != "TypedefName":
                return False if named[0].get("type") in ("StructSpecifier", "UnionSpecifier") else None
            base = self.lookup(named[0]["name"])
            if base is None or base not in self.typedef_ct:
                return None
        else:
            base = " ".join(s for s in specs if isinstance(s, str) and s not in quals
                            and s not in ("register", "auto", "static", "extern", "typedef", "_Thread_local",
                                          "inline", "_Noreturn"))
        _, pchain = self.chain(param["declarator"]) if param["declarator"] is not None else (None, [])
        derivs = list(self.derivs(pchain))
        if derivs[:1] in ([ARR], [FUN]):
            derivs[0] = PTR                     # (a parameter of array / function type is a pointer)
        found = self.canonical_type((base, tuple(derivs)))
        if found is None:
            return None
        if expected == "int":
            return found[:2] == (("builtin", "int"), ())
        if found[:2] != (("builtin", "char"), (PTR, PTR)):
            return False
        levels = [set(node.get("qualifiers") or ()) for node in pchain]
        inner = (levels[1] if len(levels) > 1 else set()) | quals
        if not inner:
            return True
        return (inner | (levels[0] if levels else set())) <= {"const"}

    # -- integer constant expressions --------------------------------------------------------------------------
    def ice_problem(self, e):
        """None if ``e`` may be an integer constant expression; "error" if Clang cannot fold it (it reads an
        object that is not const, or calls a function); "fold" if Clang folds it (a const object, a comma, a
        floating operand that is not the immediate operand of a cast — C17 6.6p6, Clang's CheckICE): an
        extension.  After "error", ``self.ice_error_at`` is Clang's place of the diagnostic: the first
        subexpression its evaluator fails on (an object read, a call: its name; an assignment, `++`: its
        operator), or the start of ``e`` when that is a division by zero."""
        worst = None
        failures = []                       # (offset, division by zero?)
        stack = [(e, False, False)]
        while stack:
            x, unevaluated, guarded = stack.pop()     # (guarded: an arm not taken)
            if not isinstance(x, dict):
                if isinstance(x, list):
                    stack.extend((y, unevaluated, guarded) for y in x)
                continue
            kind = x.get("type")
            if kind in ("TypeName",):
                continue
            if kind == "UnaryExpression" and x.get("operator") in ("sizeof", "_Alignof", "__alignof__"):
                if x["operator"] == "sizeof" and not unevaluated and self.sizeof_vla(x["operand"]):
                    # (the size of a VLA is computed at run time: not a constant, Clang's CheckICE)
                    if not guarded:
                        failures.append((self.start_of(x), False))
                    else:
                        worst = worst or "fold"
                    continue
                stack.append((x["operand"], True, guarded))
                continue
            if kind == "GNUTypeof":
                continue
            if kind == "GenericSelection" and not unevaluated:
                # (Clang's CheckICE: the result expression only; the controlling expression is not evaluated)
                selected = self.generic_selected(x)
                chosen = x["associations"] if selected is None else [x["associations"][selected]]
                stack.extend((a["expression"], False, guarded) for a in chosen)
                continue
            if unevaluated:
                stack.extend((v, True, guarded) for v in x.values() if isinstance(v, (dict, list)))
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
                if not guarded:
                    failures.append((self.start_of(x), False))
                    continue
                worst = worst or "fold"     # (in an arm not taken: folded, Clang's ICEIfUnevaluated)
                continue
            if kind == "NumericLiteral":
                if self.floating_rules() and isinstance(self.evaluator.number(x["raw"]), float):
                    worst = worst or "fold"     # (a floating constant not under a cast)
                continue
            if kind == "CastExpression" and self.floating_rules():
                operand = x["operand"]
                target = self.type_name_ft(x["target"])
                if operand.get("type") == "NumericLiteral" and isinstance(self.evaluator.number(operand["raw"]),
                                                                          float):
                    # (the immediate operand of a cast: a constant unless it does not fit the type)
                    if self.is_integer(target) and not self.float_fits(self.evaluator.number(operand["raw"]),
                                                                       target):
                        worst = worst or "fold"
                    elif not self.is_integer(target) and target is not None:
                        worst = worst or "fold"
                    continue
                source = self.value_ft(operand)
                if target is not None and source is not None and not (
                        (self.is_integer(target) or self.void_t(target)) and self.is_integer(source)):
                    worst = worst or "fold"     # (a cast that is not integral: not an ICE, folded)
                stack.append((operand, False, guarded))
                continue
            if kind in ("CallExpression",):
                callee = x.get("callee") or {}
                if callee.get("type") == "Identifier" and callee.get("name", "").startswith("__builtin_"):
                    continue                    # (`__builtin_constant_p` … are constants)
                if not guarded:
                    failures.append((self.start_of(x), False))
                    continue
                worst = worst or "fold"     # (in an arm not taken: folded, Clang's ICEIfUnevaluated)
                continue
            if kind in ("AssignmentExpression",) or (kind == "UnaryExpression" and x.get("operator") in ("++", "--")):
                if not guarded:
                    at = self.op_after(x["left"], x["operator"]) if kind == "AssignmentExpression" \
                        else self.unary_op_at(x, x["operator"])
                    failures.append((at if at is not None else self.start_of(x), False))
                    continue
                worst = worst or "fold"     # (in an arm not taken: folded, Clang's ICEIfUnevaluated)
                continue
            if kind == "CommaExpression":
                worst = worst or "fold"
            if kind in ("GNUStatementExpression", "CompoundLiteral"):
                if not guarded:
                    failures.append((self.start_of(x), False))
                    continue
                worst = worst or "fold"     # (in an arm not taken: folded, Clang's ICEIfUnevaluated)
                continue
            if kind == "ConditionalExpression" and x.get("consequent") is not None:
                truth = self.evaluator.value(x["test"])
                if truth is not None:           # (the arm not taken is not evaluated: `0 ? 1/0 : 2` is constant)
                    stack.append((x["test"], False, guarded))
                    stack.append((x["consequent"] if truth else x["alternate"], False, guarded))
                    stack.append((x["alternate"] if truth else x["consequent"], False, True))
                    continue
            if kind == "BinaryExpression" and x.get("operator") in ("&&", "||"):
                left = self.evaluator.value(x["left"])
                if left is not None and bool(left) == (x["operator"] == "||"):
                    stack.append((x["left"], False, guarded))
                    stack.append((x["right"], False, True))
                    continue
            if kind == "BinaryExpression" and x.get("operator") in ("/", "%") and not guarded \
                    and self.evaluator.value(x["right"]) == 0:
                # (a division by zero is not a constant: Clang's CheckICE)
                failures.append((self.start_of(x), True))
            stack.extend((v, False, guarded) for k, v in x.items() if isinstance(v, (dict, list)))
        if failures:
            at, division = min(failures, key=lambda f: (f[0] is None, f[0] or 0))
            self.ice_error_at = self.written_start(e) if division or at is None else at
            return "error"
        return worst

    @staticmethod
    def floating_rules():
        """C17 6.6p6 for floating operands in integer constant expressions (check_c_mutations turns it off)."""
        return True

    def sizeof_vla(self, operand):
        """The operand of `sizeof` (a type name or an expression) has a variable length array type."""
        if not isinstance(operand, dict):
            return False
        if operand.get("type") == "TypeName":
            t = self.type_name_ft(operand)
        elif operand.get("type") in ("Identifier", "SubscriptExpression", "UnaryExpression", "MemberExpression"):
            if operand.get("type") == "UnaryExpression" and operand.get("operator") not in ("*", "__extension__"):
                return False
            t = self.expr_ft(operand)
        else:
            return False
        while t is not None and t[0] == "a":
            if t[2] == "?":
                return True
            t = t[1]
        return False

    def float_fits(self, value, target):
        """APFloat::convertToInteger toward zero of ``value`` to the integer type ``target`` is not invalid."""
        name = self.integer_name(target)
        if name is None or value != value or value in (float("inf"), float("-inf")):
            return name is None
        if name == "_Bool":
            low, high = 0, 1
        else:
            bits = self.int_bits(name) or 32
            unsigned = name in _UNSIGNED_NAMES or (name == "char" and not self.evaluator.char_signed)
            low, high = (0, (1 << bits) - 1) if unsigned else (-(1 << (bits - 1)), (1 << (bits - 1)) - 1)
        return low <= int(value) <= high

    def check_ice(self, e, what):
        """``what``: "case", "enumerator", "bit-field", "static-assert"."""
        self.about(e)
        if not self.check_on or e is None:
            return
        if what == "case" and e.get("type") == "NumericLiteral" and isinstance(self.evaluator.number(e["raw"]),
                                                                                 float):
            self.reject(self.written_start(e), "integer constant expression must have integer type")
        problem = self.ice_problem(e)
        if problem == "error":
            self.reject(self.ice_error_at, "static assertion expression is not an integral constant expression"
                        if what == "static-assert" else "expression is not an integer constant expression")
        elif problem == "fold":
            self.reject(self.written_start(e), "expression is not an integer constant expression; folding it to a "
                                          "constant is a GNU extension", pedantic=True)

    def check_bitfield_width(self, width, value, name, offset):
        """Clang's VerifyBitField: a negative width, a named bit-field of width zero (at the member's name, or
        the start of the member declaration for an unnamed one).  (A width wider than the type is not checked:
        the widths of the types are the target's.)"""
        self.about(width)
        if not isinstance(value, int):
            return
        if value < 0:
            self.reject(offset, f"bit-field '{name}' has negative width ({value})" if name
                        else f"anonymous bit-field has negative width ({value})")
        elif value == 0 and name:
            self.reject(offset, f"named bit-field '{name}' has zero width")

    def check_static_assert(self, s, value):
        self.check_ice(s["test"], "static-assert")
        self.about(s)                   # (Clang acts on the static assertion after its `;`)
        if value == 0:
            self.reject(self.written_start(s["test"]), "static assertion failed")

    # -- array bounds ------------------------------------------------------------------------------------------
    def check_bound(self, size, value, name=None):
        self.about(size)
        if isinstance(value, int) and value < 0:
            self.reject(self.written_start(size), f"'{name}' declared as an array with a negative size" if name
                        else "array size is negative")

    # -- switch ------------------------------------------------------------------------------------------------
    def check_switch(self, cases, switch=None):
        """Duplicate case values of one switch (Clang's ActOnFinishSwitchStmt, at the end of the switch)."""
        self.about(switch)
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
        self.about(None)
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
        self.about(None)
        if not self.check_on or offset is None:
            return
        previous = self.scopes[-1].get(name)
        if previous is not None and self.nodes[previous]["kind"] == "Type" \
                and self.nodes[previous].get("category") == "typedef":
            self.reject(offset, f"redefinition of '{name}' as different kind of symbol")
