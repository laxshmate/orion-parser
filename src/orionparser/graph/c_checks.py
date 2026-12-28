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

import re

from .c_analysis_warnings import AnalysisWarnings
from .c_diag_pragmas import DiagPragmas

PTR, ARR, FUN = "ptr", "array", "func"

_UNSIGNED_NAMES = {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long",
                   "unsigned __int128", "char16_t"}
_BUILTIN_WORDS = {"signed", "unsigned", "short", "long", "int", "char", "_Bool", "void", "float", "double",
                  "_Complex", "__int128", "__float128", "_Float128", "_Float16", "__fp16", "__bf16", "__NSConstantString"}


def _canonical_words(words):
    """A builtin type written as specifier words (any order, C17 6.7.2p2) -> one canonical spelling, or None if
    it is not a plain builtin type.  `char`, `signed char` and `unsigned char` are three types."""
    parts = words.split()
    if len(parts) == 1 and parts[0].startswith(("__SV", "__clang_sv")):
        from orionparser.languages.c.clang_builtins import AARCH64_TYPES      # (AArch64's SVE types: sizeless)
        return parts[0] if parts[0] in AARCH64_TYPES else None
    if not parts or any(p not in _BUILTIN_WORDS for p in parts):
        return None
    count = {w: parts.count(w) for w in _BUILTIN_WORDS}
    sign = "unsigned" if count["unsigned"] else "signed" if count["signed"] else None
    if count["char"]:
        return {None: "char", "signed": "signed char", "unsigned": "unsigned char"}[sign]
    for name in ("void", "_Bool"):
        if count[name]:
            return name
    if count["__float128"] or count["_Float128"]:
        # (`_Float128` is GCC's name in the system headers, and what mode(TF) makes on x86-64: Clang's __float128)
        return ("_Complex " if count["_Complex"] else "") + "__float128"
    if count["__NSConstantString"]:
        return "__NSConstantString"
    for half in ("_Float16", "__fp16", "__bf16"):
        if count[half]:
            return ("_Complex " if count["_Complex"] else "") + half
    if count["float"] or count["double"]:
        name = "float" if count["float"] else "long double" if count["long"] else "double"
        return ("_Complex " if count["_Complex"] else "") + name
    if count["__int128"]:
        return ("unsigned " if sign == "unsigned" else "") + "__int128"
    size = "short" if count["short"] else "long long" if count["long"] == 2 else "long" if count["long"] else "int"
    return ("unsigned " if sign == "unsigned" else "") + size


# the pedantic messages that are Clang's ExtWarn, not Extension: `__extension__` does not silence them
_EXTENSION_WARNING = re.compile(r"variable length array folded to constant array|field '.*' with variable sized type|"
                                r"'main' is not allowed to be declared|'_Alignof' applied to an expression")


class SemanticError(ValueError):
    """A constraint the builder found violated; ``offset`` is its place in the preprocessed text."""

    def __init__(self, message, offset):
        super().__init__(message)
        self.offset = offset


_CONDITION_BEFORE = re.compile(r"\b(?:if|while|switch)\s*\Z")


class SemanticChecks(AnalysisWarnings):
    """Mixin of CGraphBuilder: the checks above."""

    def checks_init(self, unit):
        self.check_on = (not getattr(unit, "tolerant", False) or getattr(unit, "force_checks", False)) \
            and hasattr(unit, "diagnostic")
        self.strict = not getattr(unit, "gnu_extensions", True)
        self.diag_pragmas = DiagPragmas(getattr(unit, "source", None))
        self.pedantic_on = self.strict or bool(self.diag_pragmas)    # (an extension check can matter: spec 12.22.5)
        self.extension_depth = 0
        self.switch_cases = []
        self.check_node = None
        # [(start, end)] of the declarations and function definitions that `__extension__` starts (spec 12.22.21)
        self.extension_spans = (getattr(unit, "positions", None) or {}).get(("extension_spans",), ())
        self.held_rejects = None        # (while not None: the errors of the checks run later in Clang, see hold)

    # -- reporting ---------------------------------------------------------------------------------------------
    def diag_override(self, offset, message, kind=None):
        """What ``#pragma GCC|clang diagnostic`` makes of the diagnostic: "error", "drop" or None (spec 12.22.5)."""
        if not self.diag_pragmas:
            return None
        return self.diag_pragmas.override(offset, message, kind)

    acting = None           # (the offset of the name of the declarator whose own Sema the checks run stand for)

    def acting_on(self, offset, check, *args, **kwargs):
        """Run ``check(…)``, what Clang's Sema does with the declarator whose name is at ``offset`` once it is read
        (GetTypeForDeclarator and after: its type, attributes, redeclarations — not what the parser acts on inside
        it: parameters, expressions).  An error collected there comes after an error Clang reports before it acts
        on that declarator: implicit int, the parameter declarations of a K&R definition (source_map's ordering;
        audit9 Z)."""
        saved, self.acting = self.acting, offset
        try:
            return check(*args, **kwargs)
        finally:
            self.acting = saved

    attribute_errors = False        # (the errors reported now are of an attribute's argument, as it is parsed)

    rejects_made = 0        # (errors reported or held so far: a check that only dropped a warning made none)

    def reject(self, offset, message, pedantic=False, forced=False):
        if not self.check_on or offset is None:
            return
        override = None if forced else self.diag_override(offset, message, "pedantic" if pedantic else None)
        if override == "drop":
            return
        if pedantic:
            if not self.strict and override != "error":
                return
            if (self.extension_depth or any(start <= offset < end for start, end in self.extension_spans)) \
                    and _EXTENSION_WARNING.match(message) is None:
                return
            loc = self.loc_at(offset, offset + 1)
            if loc is not None and getattr(loc, "in_system_header", False):
                return
        self.rejects_made += 1
        if self.held_rejects is not None:
            self.held_rejects.append((offset, message, self.check_node, self.acting, self.check_written,
                                      self.attribute_errors, bool(getattr(self, "before_typos", False))))
            return
        collected = getattr(self.unit, "collected_semantic", None)
        if collected is not None:
            # (the part of a file before a syntax error, completed: every error is kept with the end of the
            # construct it is about; only those that end before the syntax error count)
            node = self.check_node
            until = self.end_of(node) if isinstance(node, dict) and self.end_of(node) is not None else offset
            if self.check_written is node and isinstance(node, dict):
                # (a check of the construct ``node`` is in: once its parentheses are read, `switch ((2.5 w))`)
                begin, until = self.written_extent(node)
            else:
                begin = None
            # (``before_typos``: a check Clang makes before the typos of the enclosing expression are corrected —
            # a designated initializer's designators: an undeclared identifier in its value comes after it)
            # (an error of an attribute's argument has no start: it keeps the builder's order, the attributes being read
            # with the declarator, before Sema acts on it; spec 12.22.21)
            # (``whole``: its start all the same, for a literal inside it that the lexer rejects; spec 12.22.22)
            whole = begin if begin is not None else self.start_of(node) if isinstance(node, dict) else None
            start = None if self.attribute_errors or isinstance(node, dict) and node.get("type") == "AttributeArgument" \
                else whole
            collected.append((offset, until, self.unit.diagnostic(offset, message),
                              bool(getattr(self, "before_typos", False)), start, self.acting, whole))
            return
        raise SemanticError(self.unit.diagnostic(offset, message), offset)

    def hold(self, check, *args, **kwargs):
        """Run ``check(*args)`` keeping its errors (returned) instead of reporting them: Clang makes them after the
        expression they are about is built (an integer constant expression is verified after Sema has built it —
        `enum { F = __builtin_fabs(--0.0) < 1 };` is "expression is not assignable" at the `--` first); report them
        with ``release`` once the expression's own checks have run."""
        saved, self.held_rejects = self.held_rejects, []
        try:
            check(*args, **kwargs)
            return self.held_rejects
        finally:
            self.held_rejects = saved

    def release(self, held, expression=None):
        """Report the errors ``hold`` kept, in order, after those of ``expression`` (the one they are about: its own
        checks ran before, so the errors before a syntax error, kept in Clang's order, have them after)."""
        saved = self.check_node, self.check_written, self.acting, self.attribute_errors
        early = getattr(self, "before_typos", False)
        try:
            for offset, message, node, *kept in held or ():
                self.check_node, self.check_written = node, None
                if kept:
                    self.acting, self.check_written, self.attribute_errors = kept[:3]
                    self.before_typos = early or kept[3:4] == [True]
                self.reject(offset, message, forced=True)
        finally:
            self.before_typos = early
            self.check_node, self.check_written, self.acting, self.attribute_errors = saved

    check_written = None    # (the node ``about(…, written=True)`` was called with)

    def about(self, node, written=False):
        """The AST node the next check is about (its end bounds where the error can be reported, see reject).
        ``written``: the check is one of the construct that holds the expression ``node`` (a condition, an
        initializer), made once the parentheses around it are read (audit9 Zg)."""
        self.check_node = node
        self.check_written = node if written else None
        return node

    def start_of(self, e):
        span = self.positions.get(id(e)) if isinstance(e, dict) else None
        return span[0] if span else None

    def end_of(self, e):
        span = self.positions.get(id(e)) if isinstance(e, dict) else None
        return span[1] if span else None

    def followed_by(self, e, text):
        """``text`` is written right after the node ``e``."""
        at = self.end_of(e)
        while at is not None and self.source[at:at + 1].isspace():
            at += 1
        return at is not None and self.source.startswith(text, at)

    def written_start(self, e, low=None, high=None, begin=False, depth=0):
        """Where expression ``e`` starts as written, its enclosing parentheses included (Clang's ParenExpr); not
        past ``low`` / ``high`` (the inside of a call's parentheses: they are not a ParenExpr).  ``begin``: from
        Clang's getBeginLoc of ``e`` (begin_loc: a postfix expression's base with its parentheses)."""
        start, end = (self.begin_loc(e, depth) if begin else self.start_of(e)), self.end_of(e)
        if start is None or end is None:
            return start
        while True:
            before = start - 1
            while before >= 0 and self.source[before].isspace():
                before -= 1
            after = end
            while after < len(self.source) and self.source[after].isspace():
                after += 1
            if low is not None and high is not None and (before < low or after > high):
                return start
            if before >= 0 and self.source[before] == "(" and after < len(self.source) and self.source[after] == ")":
                start, end = before, after + 1
            else:
                return start

    def written_extent(self, e):
        """(start, end) of expression ``e`` as written, its enclosing parentheses included, but for those of an `if`,
        `while` or `switch`: its condition is acted on before their `)` is read."""
        start, end = self.start_of(e), self.end_of(e)
        source = self.source
        while start is not None and end is not None:
            before = start - 1
            while before >= 0 and source[before].isspace():
                before -= 1
            after = end
            while after < len(source) and source[after].isspace():
                after += 1
            if before < 0 or source[before] != "(" or source[after:after + 1] != ")" \
                    or _CONDITION_BEFORE.search(source, max(before - 40, 0), before):
                break
            start, end = before, after + 1
        return start, end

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

    def designator_kind(self, ct):
        """"function" for a function designator (`h + 1`: it decays to a pointer to the function type)."""
        ct = self.resolve(ct)
        return "function" if ct is not None and ct[1][:1] == (FUN,) else None

    def null_pointer_cast(self, e):
        """``e`` (of a pointer type) is a null pointer constant: casts to pointer types of an integer constant
        expression of value 0 (Clang's CK_NullToPointer chain)."""
        while e.get("type") == "UnaryExpression" and e.get("operator") == "__extension__":
            e = e["operand"]
        if e.get("type") != "CastExpression":
            return False
        target = self.type_name_ft(e["target"])
        if target is None or target[0] != "p":
            return False
        operand = e["operand"]
        inner = self.value_ft(operand)
        if inner is not None and inner[0] == "p":
            return self.null_pointer_cast(operand)
        return self.null_constant(operand) is True

    # -- pointer arithmetic, sizeof ----------------------------------------------------------------------------
    def check_pointer_arithmetic(self, e, op, left, right):
        self.about(e)
        self.check_operand_values(e, op)
        if not self.check_on or not self.pedantic_on or op not in ("+", "-"):
            return
        kinds = [self.pointee_kind(self.ctype.get(side)) or self.designator_kind(self.ctype.get(side))
                 for side in (left, right)]
        if op == "+":
            from .c_types import B, strip_cvr
            # (diagnoseArithmeticOnNullPointer, the GNU idiom: a null pointer constant of a char type plus an integer;
            # audit9 W 4)
            for side_e in (e["left"], e["right"]):
                other = e["right"] if side_e is e["left"] else e["left"]
                t = self.value_ft(side_e)
                if t is not None and t[0] == "p" and t[1] is not None and strip_cvr(t[1]) in (
                        B("char"), B("signed char"), B("unsigned char")) and self.is_integer(self.value_ft(other)) \
                        and self.null_pointer_cast(side_e):
                    self.reject(self.operator_after(e["left"], "+"),
                                "arithmetic on a null pointer treated as a cast from integer to pointer is a GNU "
                                "extension", pedantic=True)
                    break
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
        if not self.check_on or not self.pedantic_on:
            return
        kind = self.pointee_kind(self.ctype.get(child))
        if kind:
            offset = self.start_of(e) if e.get("prefix", True) else self.operator_after(e["operand"], op)
            self.reject(offset, f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                                f"is a GNU extension", pedantic=True)

    def check_compound_assignment(self, e, op, left):
        self.about(e)
        self.check_operand_values(e, op, compound=True)
        if not self.check_on or not self.pedantic_on or op not in ("+=", "-="):
            return
        kind = self.pointee_kind(self.ctype.get(left))
        if kind:
            self.reject(self.operator_after(e["left"], op),
                        f"arithmetic on a pointer to {'void' if kind == 'void' else 'the function type'} "
                        f"is a GNU extension", pedantic=True)

    def check_sizeof(self, e, op, ct, type_operand):
        self.about(e)
        if not self.check_on or not self.pedantic_on:
            return
        what = "sizeof" if op == "sizeof" else "alignof"
        offset = self.start_of(e) if type_operand else self.operand_start(e)
        if ct is None and not type_operand:
            # (a call of a builtin the graph has no type for: its declared result type — `sizeof(__builtin_trap())`
            # is of void; audit9 Y)
            if self.void_t(self.expr_ft(e["operand"])):
                self.reject(offset, f"invalid application of '{what}' to a void type", pedantic=True)
            return
        if ct is None:
            return
        resolved = self.resolve(ct)
        if resolved is None:
            return
        if resolved[0] == "void" and not resolved[1]:
            self.reject(offset, f"invalid application of '{what}' to a void type", pedantic=True)
        elif resolved[1][:1] == (FUN,):
            self.reject(offset, f"invalid application of '{what}' to a function type", pedantic=True)

    # -- conditional, return -----------------------------------------------------------------------------------
    def check_conditional(self, e, then_node, else_node):
        self.about(e)
        if not self.check_on or not self.pedantic_on or e.get("consequent") is None:
            return
        sides = [(e["consequent"], then_node), (e["alternate"], else_node)]
        voids = [self.void_type(self.ctype.get(node)) for _, node in sides]
        if voids[0] != voids[1]:
            side = sides[0][0] if voids[0] else sides[1][0]
            self.reject(self.written_start(side), "C99 forbids conditional expressions with only one void side",
                        pedantic=True)

    def check_return(self, s, value):
        # (Clang's ActOnReturnStmt runs before the `;` is looked for: the end of the value bounds it)
        self.about(s.get("expression"), written=True)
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
            if not void_function:                      # (Clang: ext_return_missing_expr, DefaultError)
                message = f"non-void function '{name}' should return a value"
                override = self.diag_override(keyword, message)
                if override == "error" or (override is None and return_type):
                    self.reject(keyword, message, forced=True)
            return
        ct = self.ctype.get(value)
        if ct is None:
            try:
                typed = self.evaluator.type_of(expression)      # (literals, sizeof …)
            except (KeyError, TypeError, AttributeError, ValueError):
                typed = None
            ct = typed[0] if typed is not None else None
        # (a type the checker knows and the builder's ctype does not: `*(c ? a : b)` of incompatible pointers is void)
        known = self.value_ft(expression)
        void_value = (known is not None and self.void_t(known)) or (ct is not None and self.void_type(ct))
        if ct is None and not void_value:
            return
        if void_function:
            if void_value:
                self.reject(keyword, f"void function '{name}' should not return void expression", pedantic=True)
            else:                                # (Clang: ext_return_has_expr, DefaultError)
                message = f"void function '{name}' should not return a value"
                override = self.diag_override(keyword, message)
                if override == "error" or (override is None and return_type):
                    self.reject(keyword, message, forced=True)
        elif void_value:
            whole = self.var_ft.get(self.fn.node) if self.fn is not None else None
            self.reject(self.written_start(expression), "returning 'void' from a function with incompatible result "
                        "type" + (f" {self.show(whole[1])}" if whole is not None and whole[0] == "f" and whole[1]
                                  else ""))

    def check_void_value(self, offset, value, message):
        """A void expression used as a value: an initializer of an object, the right side of an assignment."""
        if not self.check_on or value is None:
            return
        if self.void_type(self.ctype.get(value)):
            self.reject(offset, message)

    def check_void_assignment(self, e, op, right):
        self.about(e)
        if op == "=":
            from .c_types import unqual
            target = self.expr_ft(e["left"])
            self.check_void_value(self.operator_after(e["left"], op), right, (
                f"assigning to {self.show(unqual(target))} from" if target is not None else "assigning from")
                + " incompatible type 'void'")
        else:
            self.check_void_value(self.operator_after(e["left"], op), right,
                                  "invalid operands to binary expression (void)")

    # -- inline functions (C17 6.7.4p3) ------------------------------------------------------------------------
    def check_internal_in_inline(self, e, target):
        self.about(e)
        if not self.check_on or not self.pedantic_on or self.fn is None or self.unevaluated:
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
    def check_main(self, info, chain, declarator, definition=None):
        """The file-scope declarations of `main`: not `inline` (at it), not `_Noreturn` (an extension, at it),
        returning `int` ("'main' must return 'int'", at the first type specifier), at most 3 parameters, of the
        types `int`, `char **`, `char **` (`char const **`, `char * const *`, `char const * const *` too) — at
        the name.  A `()` main is not checked (Clang's FunctionNoProtoType); the parameters of a K&R definition
        are those of its declarations (``definition``; audit9 Z)."""
        self.about(None)
        if not self.check_on or self.fn is not None or getattr(self.unit, "lenient", False) \
                or not chain or chain[0]["type"] != "FunctionDeclarator":
            return
        type_start, inline_at, noreturn_at, static_at = self.positions.get(("main", id(declarator)),
                                                                          (None, None, None, None))
        name_at = self.name_offset(declarator)
        if static_at is not None:       # (a Warning of -Wmain: an error only under a diagnostic pragma)
            self.type_reject(static_at, "'main' should not be declared static", "warning")
        if inline_at is not None:
            self.reject(inline_at, "'main' is not allowed to be declared inline")
        if noreturn_at is not None:
            self.reject(noreturn_at, "'main' is not allowed to be declared _Noreturn", pedantic=True)
        base = info["base"]
        returned = self.canonical_type((base[0], tuple(self.derivs(chain[1:])) + tuple(base[1])))
        if returned is not None and (returned[:2] != (("builtin", "int"), ()) or (len(chain) == 1 and info["quals"])):
            self.reject(type_start if type_start is not None else name_at, "'main' must return 'int'")
        parameters = chain[0]["parameters"]
        if parameters and parameters[0]["type"] == "Identifier" and definition is not None:
            declared = {self.chain(item["declarator"])[0]: {"type": "Parameter", "specifiers": decl["specifiers"],
                                                            "declarator": item["declarator"]}
                        for decl in definition.get("parameterDeclarations") or () for item in decl["declarators"]}
            parameters = [declared.get(p["name"], {"type": "Parameter", "specifiers": ["int"], "declarator": None})
                          for p in parameters]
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
    def ice_problem(self, e, boolean=False):
        """Clang's Sema::VerifyIntegerConstantExpression (C; ``boolean``: of a static assertion's condition, which
        is converted to bool first — a floating or pointer condition is folded): None if ``e`` is an integer
        constant expression
        (CheckICE, ``ice_kind``); else Clang folds it (Expr::EvaluateAsRValue in a constant context, c_constant):
        "fold" when that gives an integer without side effects — an extension, -Wgnu-folding-constant (pedantic),
        reported at ``self.fold_at`` — and "error" otherwise, at ``self.ice_error_at``.  Both places follow
        Clang's notes: the subexpression of a lone note_invalid_subexpr_in_const_expr (an object read, a call: at
        its name; a pointer subtraction of two objects: at the operator), else the start of ``e``; where Orion's
        evaluator fails without a note of Clang's, the first subexpression that is not a constant
        (``_syntactic_failure``)."""
        if self.ice_kind(e) == "ice":
            return None
        found, effects = self.evaluator.fold(e, constant=True)
        notes = self.evaluator.last_notes
        from .c_constant import Int, Ptr
        if boolean and isinstance(found, (float, Ptr)):
            found = Int(int(bool(found.truth() if isinstance(found, Ptr) else found)))   # (converted to bool)
        if isinstance(found, Int) and not effects:
            self.fold_at = self.note_place(e, notes, None)
            return "fold"
        self.ice_error_at = self.note_place(e, notes, self._syntactic_failure(e))
        return "error"

    def note_place(self, e, notes, fallback):
        """Where VerifyIntegerConstantExpression reports: the getExprLoc of a lone invalid-subexpression note,
        else the start of the expression (a note Orion's evaluator does not give: ``fallback``)."""
        if len(notes) == 1 and notes[0][0] in ("sub", "read"):
            at = self.expr_loc(notes[0][1]) if notes[0][0] == "sub" else self.written_start(
                notes[0][1], *(notes[0][2] if len(notes[0]) > 2 else ()))
            if at is not None:
                return at
        if notes and notes[0][0] == "silent" and fallback is not None:
            return fallback
        return self.written_start(e, begin=True)

    def begin_loc(self, x, depth=0):
        """Clang's getBeginLoc of an expression: a postfix expression (a subscript, a member access, a call, `x++`)
        begins where its base does - with the parentheses around the base, a ParenExpr (`((v4si){…})[2]`: at the
        outer `(`; audit9 U QO)."""
        if not isinstance(x, dict) or depth > 100:
            return None
        kind = x.get("type")
        base = x.get("base") if kind in ("SubscriptExpression", "MemberExpression") else \
            x.get("callee") if kind == "CallExpression" else \
            x.get("operand") if kind == "UnaryExpression" and x.get("operator") in ("++", "--") \
            and not x.get("prefix", True) else \
            x.get("left") if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression") else \
            x.get("test") if kind == "ConditionalExpression" else None
        start = self.start_of(x)
        if isinstance(base, dict):
            inner = self.written_start(base, begin=True, depth=depth + 1)
            if inner is not None and (start is None or inner < start):
                return inner
        return start

    def expr_loc(self, x, depth=0):
        """Clang's Expr::getExprLoc of an expression: the operator of a binary / postfix unary / conditional
        expression, the member name of a member access, that of the base of a subscript, else its start."""
        if not isinstance(x, dict) or depth > 100:
            return None
        kind = x.get("type")
        if kind in ("BinaryExpression", "AssignmentExpression"):
            return self.op_after(x["left"], x["operator"])
        if kind == "CommaExpression":
            return self.op_after(x["left"], ",")
        if kind == "ConditionalExpression":
            return self.op_after(x["test"], "?")
        if kind == "UnaryExpression" and x.get("operator") in ("++", "--") and not x.get("prefix", True):
            return self.op_after(x["operand"], x["operator"])
        if kind == "SubscriptExpression":
            if self.written_start(x["base"]) != self.start_of(x["base"]):
                return self.written_start(x["base"], begin=True)     # (a ParenExpr base: its `(`)
            return self.expr_loc(x["base"], depth + 1)
        if kind == "MemberExpression" and self.swizzle_of(x) is not None:
            return self.begin_loc(x)                # (ExtVectorElementExpr has no getExprLoc of its own; audit9 Z)
        if kind == "MemberExpression":
            at = self.op_after(x["base"], x["operator"])
            if at is None:
                return self.start_of(x)
            at += len(x["operator"])
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            return at
        return self.start_of(x)

    def ice_kind(self, e, depth=0):
        """Clang's CheckICE (ExprConstant.cpp) for C: "ice", "unevaluated" (IK_ICEIfUnevaluated: a C99 comma, a
        division by zero — constants only where not evaluated) or "not"."""
        if not isinstance(e, dict) or depth > 200:
            return "ice"
        kind = e.get("type")
        if self.floating_rules() and kind not in ("CastExpression",):
            try:
                t = self.value_ft(e)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                t = None
            if t is not None and not self.is_integer(t):
                return "not"                    # (not of an integer type)
        rank = {"ice": 0, "unevaluated": 1, "not": 2}

        def worst(*kinds):
            return max(kinds, key=lambda k: rank[k])

        if kind in ("NumericLiteral", "CharacterLiteral"):
            if not self.floating_rules():
                return "ice"
            return "not" if isinstance(self.evaluator.number(e["raw"]), float) and kind == "NumericLiteral" \
                else "ice"
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is not None and self.nodes[target].get("role") == "enumerator":
                return "ice"
            return "not"
        if kind in ("StringLiteral", "SubscriptExpression", "MemberExpression", "CompoundLiteral",
                    "GNUStatementExpression", "AssignmentExpression", "GNULabelAddress"):
            return "not"
        if kind == "GenericSelection":
            selected = self.generic_selected(e)
            if selected is None:
                return "ice"
            return self.ice_kind(e["associations"][selected]["expression"], depth + 1)
        if kind == "BuiltinExpression":
            name = e.get("name")
            if name == "__builtin_types_compatible_p":
                return "ice"
            if name in ("__builtin_offsetof", "offsetof"):
                return self._eval_in_ice(e)
            if name == "__builtin_vectorelements":
                return "ice" if self.vector_elements(e) is not None else "not"
            return "not"
        if kind == "UnaryExpression":
            op = e["operator"]
            if op in ("++", "--", "&", "*"):
                return "not"
            if op == "sizeof":
                return "not" if self.sizeof_vla(e["operand"]) else "ice"
            if op in ("_Alignof", "__alignof__", "__alignof"):
                return "ice"
            return self.ice_kind(e["operand"], depth + 1)
        if kind == "CommaExpression":
            left, right = self.ice_kind(e["left"], depth + 1), self.ice_kind(e["right"], depth + 1)
            if left == right == "ice":
                return "unevaluated"            # (C99 6.6p3: a comma only where it is not evaluated)
            return worst(left, right)
        if kind == "BinaryExpression":
            op = e["operator"]
            left, right = self.ice_kind(e["left"], depth + 1), self.ice_kind(e["right"], depth + 1)
            if op in ("&&", "||"):
                if left == "ice" and right == "unevaluated":
                    value = self.evaluator.value(e["left"])
                    if value is not None and (op == "&&") != (value == 0):
                        return right
                    return "ice"
                return worst(left, right)
            if op in ("/", "%") and left == right == "ice":
                divisor = self.evaluator.value(e["right"])
                if divisor == 0:
                    return "unevaluated"
                if divisor == -1 and self._signed_minimum(e["left"], e["right"]):
                    return "unevaluated"
            return worst(left, right)
        if kind == "CastExpression":
            return self._cast_ice_kind(e, depth)
        if kind == "ConditionalExpression":
            if e.get("consequent") is None:     # GNU `a ?: b` (BinaryConditionalOperator)
                common = self.ice_kind(e["test"], depth + 1)
                if common == "not":
                    return common
                other = self.ice_kind(e["alternate"], depth + 1)
                if other == "not":
                    return other
                if common == "unevaluated":
                    return common
                if other == "unevaluated" and (self.evaluator.value(e["test"]) or 0) != 0:
                    return "ice"
                return other
            test = e["test"]
            while test.get("type") == "CastExpression":
                test = test["operand"]
            if test.get("type") == "CallExpression" and test["callee"].get("type") == "Identifier" \
                    and test["callee"]["name"] == "__builtin_constant_p":
                from .c_constant_builtins import builtin_name
                if builtin_name(self.evaluator, "__builtin_constant_p") is not None:
                    return self._eval_in_ice(e)     # (only the side chosen counts, fully evaluated: GCC PR38377)
            cond = self.ice_kind(e["test"], depth + 1)
            if cond == "not":
                return cond
            then, other = self.ice_kind(e["consequent"], depth + 1), self.ice_kind(e["alternate"], depth + 1)
            if then == "not":
                return then
            if other == "not":
                return other
            if cond == "unevaluated":
                return cond
            if then == other == "ice":
                return "ice"
            return other if self.evaluator.value(e["test"]) == 0 else then
        if kind == "CallExpression":
            callee = e["callee"]
            if callee.get("type") != "Identifier":
                return "not"
            from .c_constant_builtins import builtin_name
            name = builtin_name(self.evaluator, callee["name"])
            if name == "__builtin_choose_expr" and len(e["arguments"]) == 3:
                cond = self.evaluator.ice_value(e["arguments"][0])
                if cond is None:
                    return "not"
                return self.ice_kind(e["arguments"][1 if cond else 2], depth + 1)
            if name is None:
                return "not"
            return self._eval_in_ice(e)         # (a builtin: CheckEvalInICE)
        return "not"

    def check_choose_conditions(self, e):
        """The condition of each `__builtin_choose_expr` in ``e`` is an integer constant expression (Sema's
        ActOnChooseExpr: VerifyIntegerConstantExpression without folding): "'__builtin_choose_expr' requires a
        constant expression", where Clang reports."""
        if not self.check_on:
            return
        from .c_constant_builtins import builtin_name
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(reversed(x))
                continue
            if not isinstance(x, dict):
                continue
            if x.get("type") == "CallExpression" and x["callee"].get("type") == "Identifier" \
                    and x["callee"]["name"] == "__builtin_choose_expr" and len(x.get("arguments") or ()) == 3 \
                    and builtin_name(self.evaluator, "__builtin_choose_expr") is not None:
                cond = x["arguments"][0]
                stack.append(cond)
                problem = self.ice_problem(cond) if not self.names_unresolved(cond) else None
                if problem is not None:
                    # (acted on as the call is read, before a typo in the other arguments is corrected; audit9 Zc)
                    about, before = self.check_node, getattr(self, "before_typos", False)
                    acting, self.acting = self.acting, None
                    self.check_node, self.before_typos = x, True
                    try:
                        self.reject(self.fold_at if problem == "fold" else self.ice_error_at,
                                    "'__builtin_choose_expr' requires a constant expression")
                    finally:
                        self.check_node, self.before_typos, self.acting = about, before, acting
                stack.extend(reversed(x["arguments"][1:]))
                continue
            stack.extend(reversed([v for v in x.values() if isinstance(v, (dict, list))]))

    def _eval_in_ice(self, e):
        """CheckEvalInICE: an integer folded without side effects, in a constant context."""
        from .c_constant import Int
        found, effects = self.evaluator.fold(e, constant=True)
        # (EM_ConstantExpression: undefined behavior — a signed overflow, a NaN result, a float out of an integer
        # type's range — stops the evaluation)
        return "ice" if isinstance(found, Int) and not effects and not self.evaluator.last_ub else "not"

    def _signed_minimum(self, e, divisor):
        """``e`` (an integer constant expression) is the minimum of the signed type of the division (`INT_MIN /
        -1`): of the usual arithmetic conversions of both operands — the operands Clang's CheckICE evaluates are
        the converted ones (`(signed char)0x80 / -1` divides the int -128: a constant)."""
        from .c_constant import Int, _common
        found, other = self.evaluator.evaluate(e), self.evaluator.evaluate(divisor)
        if not isinstance(found, Int) or not isinstance(other, Int):
            return False
        bits, signed = _common(found, other)
        return signed and found.value == -(1 << (bits - 1))

    def _cast_ice_kind(self, e, depth):
        """CheckICE of a cast: the immediate floating literal of an explicit cast is a constant when it fits;
        otherwise only an integral (or to _Bool, or no-op) conversion of an integer constant expression is one."""
        operand = e["operand"]
        target = self.type_name_ft(e["target"])
        if self.floating_rules() and target is not None and not self.is_integer(target) \
                and not (target[0] == "b" and target[1] == "_Bool"):
            return "not"                        # (the cast is not of an integer type)
        if operand.get("type") == "NumericLiteral" and isinstance(self.evaluator.number(operand["raw"]), float):
            if not self.floating_rules():
                return "ice"
            if target is None:
                return "ice"
            return "ice" if self.float_fits(self.evaluator.number(operand["raw"]), target) else "not"
        if self.floating_rules():
            try:
                source = self.value_ft(operand)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                source = None
            if source is not None and not (self.is_integer(source) or (source[0] == "b" and source[1] == "_Bool")):
                return "not"                    # (a floating, pointer … operand: not an integral conversion)
        return self.ice_kind(operand, depth + 1)

    def _syntactic_failure(self, e):
        """The first subexpression that is not a constant (an object read, a call: at its start; an assignment,
        `++`: at its operator; a division by zero: the start of ``e``), or None: where Clang reports when Orion's
        evaluator fails without a note of Clang's."""
        failures = self._ice_walk(e)[1]
        if not failures:
            return None
        at, division = min(failures, key=lambda f: (f[0] is None, f[0] or 0))
        return self.written_start(e) if division or at is None else at

    def _ice_walk(self, e):
        """(worst, failures) of the syntactic walk below (the places for ``_syntactic_failure``)."""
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
        return worst, failures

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

    def check_ice(self, e, what, about=None):
        """``what``: "case", "enumerator", "bit-field", "static-assert", "designator".  ``about``: the construct
        the check belongs to (its end bounds where the error may be reported: c_checks.reject), else ``e``."""
        self.about(e if about is None else about, written=about is None)
        if not self.check_on or e is None or self.names_unresolved(e):
            return                      # (an undeclared identifier: a dependent expression, not checked; audit9 Z)
        self.check_choose_conditions(e)
        if what != "static-assert" and self.floating_rules():
            # (VerifyIntegerConstantExpression: the type first; a static assertion is converted to bool instead)
            try:
                t = self.value_ft(e)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                t = None
            if t is not None and not self.is_integer(t) and t[0] in ("b", "p", "a", "f", "s"):
                self.reject(self.written_start(e), f"integer constant expression must have integer type, not "
                                                   f"{self.show(t)}")
        problem = self.ice_problem(e, boolean=what == "static-assert")
        self.about(e if about is None else about, written=about is None)       # (the evaluation checked designators of its own: audit9 O)
        if problem == "error":
            self.reject(self.ice_error_at, "static assertion expression is not an integral constant expression"
                        if what == "static-assert" else "expression is not an integer constant expression")
        elif problem == "fold":
            self.reject(self.fold_at, "expression is not an integer constant expression; folding it to a "
                                      "constant is a GNU extension", pedantic=True)

    def check_bitfield_width(self, width, value, name, offset):
        """Clang's VerifyBitField: a negative width, a named bit-field of width zero (at the member's name, or
        the start of the member declaration for an unnamed one).  (A width wider than the type is not checked:
        the widths of the types are the target's.)"""
        self.about(width, written=True)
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
            self.reject(self.failed_condition_at(s["test"]), "static assertion failed")
        self.check_value_known(s["test"], value, "static assertion")

    def check_value_known(self, e, value, what):
        """(audit9 N) An integer constant expression (CheckICE) always has a value for Clang: one Orion's evaluator
        does not find must not pass as if the checks on it had passed (a static assertion, a case label, a
        bit-field width, an array bound) - Orion stops there, at the expression, saying so."""
        if value is not None or not self.check_on or not isinstance(e, dict) or self.held_rejects:
            return                          # (with an error kept, that one is reported)
        if self.ice_kind(e) == "ice":
            self.fail(e, f"the value of this integer constant expression ({what}) is not known to Orion")

    def strip_to_written(self, e):
        """Expr::IgnoreParenImpCasts of the AST (parentheses and implicit casts are not in it): also what
        IgnoreParens skips — `__extension__`, the selected `_Generic` association, the chosen arm of
        `__builtin_choose_expr`."""
        for _ in range(200):
            if not isinstance(e, dict):
                return e
            kind = e.get("type")
            if kind == "UnaryExpression" and e.get("operator") == "__extension__":
                e = e["operand"]
            elif kind == "GenericSelection":
                selected = self.generic_selected(e)
                if selected is None:
                    return e
                e = e["associations"][selected]["expression"]
            elif kind == "CallExpression" and isinstance(e.get("callee"), dict) and \
                    e["callee"].get("type") == "Identifier" and e["callee"].get("name") == "__builtin_choose_expr" \
                    and len(e.get("arguments") or ()) == 3 and self.lookup("__builtin_choose_expr") is None:
                chosen = self.constant(e["arguments"][0])
                if not isinstance(chosen, int):
                    return e
                e = e["arguments"][1 if chosen else 2]
            else:
                return e
        return e

    def failed_condition_at(self, test):
        """Where Clang reports a failed static assertion (Sema::BuildStaticAssertDeclaration with
        findFailedBooleanCondition): the condition is split into the terms of its `&&` conjunction (through
        parentheses); the first term that is not an integer literal and folds to false (EvaluateAsBooleanCondition)
        is the one reported, at its start (parentheses and implicit casts skipped); when none is — or it is an
        integer literal — the start of the whole condition, parentheses included."""
        terms = []

        def collect(clause, depth=0):
            inner = self.strip_to_written(clause)
            if depth < 200 and isinstance(inner, dict) and inner.get("type") == "BinaryExpression" \
                    and inner.get("operator") == "&&":
                collect(inner["left"], depth + 1)
                collect(inner["right"], depth + 1)
            else:
                terms.append(clause)

        collect(test)
        failed = None
        for term in terms:
            written = self.strip_to_written(term)
            if self.is_integer_literal(written):
                continue
            try:
                folded = self.evaluator.fold_truth(term)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                folded = None
            if folded is False:
                failed = written
                break
        if failed is None:
            failed = self.strip_to_written(test)
        if self.is_integer_literal(failed) or self.start_of(failed) is None:
            return self.written_start(test)
        return self.start_of(failed)

    def is_integer_literal(self, e):
        """Clang's IntegerLiteral (not a character, a floating or an imaginary literal)."""
        return isinstance(e, dict) and e.get("type") == "NumericLiteral" and \
            self.evaluator.integer_literal(e["raw"]) is not None

    # -- array bounds ------------------------------------------------------------------------------------------
    def check_bound(self, size, value, name=None):
        self.about(size, written=True)
        if isinstance(value, int) and value < 0:
            self.reject(self.written_start(size), f"'{name}' declared as an array with a negative size" if name
                        else "array size is negative")
        elif isinstance(value, int) and not self.holds_array_type(size) and value.bit_length() > (32 if self.int_bits("long") == 32 else 61):
            # (ConstantArrayType::getMaxSizeBits: more elements than bytes can be addressed; audit9 Zc)
            self.reject(self.written_start(size), f"array is too large ({value} elements)")

    @staticmethod
    def holds_array_type(e):
        """An array type is written in ``e`` (`sizeof(int[-1])`: it has bounds, and errors, of its own)."""
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get("type") == "ArrayDeclarator":
                    return True
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
        return False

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
        if old != new or self.compatible(self.typedef_ft.get(previous), self.typedef_ft.get(node)) is False:
            # (hasSameType: the qualifiers count, `typedef const int T` after `typedef int T`; audit9 Zg)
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
