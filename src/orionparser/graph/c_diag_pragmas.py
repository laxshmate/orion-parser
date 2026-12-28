"""`#pragma GCC|clang diagnostic` (docs/specs/c-property-graph-spec.md §12.22.5).

Clang keeps a diagnostic state per source position: ``push`` / ``pop`` and ``error`` / ``fatal`` / ``warning`` /
``ignored "-Wname"`` change the severity of the diagnostics in the group ``name`` from there on.  The pragmas stay in
the preprocessed text (both preprocessors print them), so the state at an offset is a replay of the pragmas before it.

Only diagnostics Orion can detect are mapped (``DIAGNOSTICS``: message pattern -> flag, groups).  Everything else a
pragma could name is a warning Orion does not model (the unknown-group warning, ``-Wunused-*`` …): no effect.
"""
import re
from bisect import bisect_right

_PRAGMA = re.compile(r'^[ \t]*#[ \t]*pragma[ \t]+(?:GCC|clang)[ \t]+diagnostic[ \t]+([a-z]+)(?:[ \t]+"((?:[^"\\\n]|\\.)*)")?',
                     re.M)
_SEVERITY = {"error": "error", "fatal": "error", "warning": "warning", "ignored": "ignored"}

# flag -> the groups that contain it (besides itself and "everything")
_GNU = ("gnu", "pedantic")
GROUPS = {
    "gnu-pointer-arith": ("pointer-arith", *_GNU),
    "pointer-to-int-cast": (),
    "vla": (),
    "unused-variable": ("unused", "all", "most"),
    "unused-const-variable": ("unused-variable", "unused", "all", "most"),
    "unused-function": ("unused", "all", "most"),
    "unneeded-internal-declaration": ("unused-function", "unused", "all", "most"),
    "unused-label": ("unused", "all", "most"),
    "unused-parameter": ("extra",),
    "comment": ("all", "most"),
    "comment:multiline": ("all", "most", "pedantic"),
    "missing-prototypes": (),
    "int-to-pointer-cast": (),
    "gnu-null-pointer-arithmetic": ("null-pointer-arithmetic", "extra", *_GNU),
    "pointer-arith": ("pedantic",),
    "gnu-folding-constant": _GNU,                  # (the ICE one: `expression is not an integer constant expression; folding it …`)
    "gnu-folding-constant:vla": ("gnu",),          # (the VLA one: clang puts only this message of the group outside -Wpedantic)
    "gnu-flexible-array-initializer": _GNU,
    "gnu-compound-literal-initializer": _GNU,
    "gnu-variable-sized-type-not-at-end": ("gnu",),
    "gnu-union-cast": _GNU,
    "format-pedantic": ("pedantic",),              # (not a member of -Wformat)
    "format": ("most", "all"),
    "gnu-complex-integer": _GNU,
    "flexible-array-extensions": ("pedantic",),
    "incompatible-pointer-types-discards-qualifiers": ("incompatible-pointer-types",),
    "incompatible-pointer-types": (),
    "incompatible-function-pointer-types": ("incompatible-pointer-types",),
    "pointer-sign": (),
    "int-conversion": ("conversion",),
    "compare-distinct-pointer-types": (),
    "ordered-compare-function-pointers": (),
    "pointer-integer-compare": (),
    "void-ptr-dereference": (),
    "pointer-type-mismatch": (),
    "conditional-type-mismatch": (),
    "excess-initializers": (),
    "many-braces-around-scalar-init": (),
    "incompatible-library-redeclaration": (),
    "builtin-requires-header": (),
    "implicit-int": ("implicit", "most", "all"),
    "knr-promoted-parameter": (),
    "static-in-inline": ("pedantic",),
    "main": (),
    "return-type": ("most", "all"),
    "implicit-function-declaration": ("implicit", "most", "all"),
    "division-by-zero": ("div-by-zero",),
    "shift-count-overflow": (),
    "shift-count-negative": (),
    "": ("pedantic",),                       # (an extension with no flag of its own: -Wpedantic only)
    # (the parser's extensions, require_gnu: PARSER_FLAGS)
    "gnu-empty-struct": _GNU,
    "gnu-case-range": _GNU,
    "gnu-conditional-omitted-operand": _GNU,
    "gnu-label-as-value": _GNU,
    "gnu-alignof-expression": ("gnu",),
    "gnu-offsetof-extensions": _GNU,
    "gnu-auto-type": _GNU,
    "gnu-statement-expression": _GNU,
    "gnu-designator": ("gnu",),
    "gnu-range-designator": (*_GNU, "gnu-designator"),
    "zero-length-array": _GNU,
    "c23-extensions": ("c2x-extensions", "pedantic"),
    "c23-label": ("c23-extensions", "c2x-extensions"),
    "fixed-enum-extension": ("pedantic",),
    "extra-semi": ("pedantic",),
    "strict-prototypes": ("pedantic",),
    "duplicate-decl-specifier": (),
    "plain-complex": (),
    "missing-declarations": (),
    "gnu-binary-literal": _GNU,
    "gnu-imaginary-constant": _GNU,
    "dollar-in-identifier-extension": ("pedantic",),
    "delimited-escape-sequence-extension": ("pedantic",),
    "unknown-escape-sequence": (),
    "vector-conversion": ("vector-conversions",),
    "bitfield-constant-conversion": ("constant-conversion", "conversion"),
    "single-bit-bitfield-constant-conversion": ("bitfield-constant-conversion", "constant-conversion", "conversion"),
}

# the `what` of the parser's require_gnu -> the flag of Clang's diagnostic
PARSER_FLAGS = {
    "complex integer types": "gnu-complex-integer",
    "empty struct or union": "gnu-empty-struct",
    "empty initializer": "c23-extensions",
    "unnamed parameter in a function definition": "c23-label",
    "declaration does not declare anything": "missing-declarations",
    "forward reference to an 'enum' type": "",
    "enumeration types with a fixed underlying type are a Clang extension": "fixed-enum-extension",
    "'_Static_assert' with no message": "c23-label",
    "zero size array": "zero-length-array",
    "old-style field designator": "gnu-designator",
    "range designator": "gnu-range-designator",
    "missing '=' in designator": "gnu-designator",
    "case range": "gnu-case-range",
    "conditional with omitted operand": "gnu-conditional-omitted-operand",
    "computed goto": "gnu-label-as-value",
    "label address": "gnu-label-as-value",
    "'_Alignof' applied to an expression": "gnu-alignof-expression",
    "type defined in __builtin_offsetof": "gnu-offsetof-extensions",
    "extra ';' inside a struct or union": "extra-semi",
    "label at end of compound statement": "c23-label",
    "__auto_type": "gnu-auto-type",
    "statement expression": "gnu-statement-expression",
    "plain '_Complex' requires a type specifier": "plain-complex",
    "binary integer literal": "gnu-binary-literal",
    "imaginary constant": "gnu-imaginary-constant",
}

# (pattern of the message, flag, default error?)  First match wins; a flag of "" has no group of its own.
DIAGNOSTICS = [(re.compile(p), f, d) for p, f, d in (
    (r"arithmetic on (?:a )?pointers? to (?:void|the function type)", "gnu-pointer-arith", False),
    (r"subscript of a pointer to void", "gnu-pointer-arith", False),
    (r"cast to smaller integer type .* from ", "pointer-to-int-cast", False),
    (r"variable length array used", "vla", False),
    (r"unused variable '", "unused-variable", False),
    (r"unused label '", "unused-label", False),
    (r"unused parameter '", "unused-parameter", False),
    (r"'/\*' within block comment", "comment", False),
    (r"multi-line // comment", "comment:multiline", False),
    (r"extra ';' outside of a function", "extra-semi", False),
    (r"no previous prototype for function", "missing-prototypes", False),
    (r"cast to .* from smaller integer type", "int-to-pointer-cast", False),
    (r"arithmetic on a null pointer treated as a cast from integer to pointer", "gnu-null-pointer-arithmetic", False),
    (r"invalid application of '.*' to a (?:void|function) type", "pointer-arith", False),
    (r"incompatible (?:integer to pointer|pointer to integer) conversion", "int-conversion", True),
    (r"incompatible function pointer types", "incompatible-function-pointer-types", True),
    (r".* discards qualifiers", "incompatible-pointer-types-discards-qualifiers", False),
    (r"incompatible pointer types", "incompatible-pointer-types", False),
    (r".* converts between pointers to integer types", "pointer-sign", False),
    (r"comparison of distinct pointer types", "compare-distinct-pointer-types", False),
    (r"ordered comparison of function pointers", "ordered-compare-function-pointers", False),
    (r"(?:ordered )?comparison between pointer and integer", "pointer-integer-compare", False),
    (r"ISO C does not allow indirection on operand", "void-ptr-dereference", False),
    (r"cast to union type", "gnu-union-cast", False),
    (r"ISO C does not support '\+\+'/'--' on complex integer type", "", False),     # (-Wpedantic only; not -Wgnu-complex-integer)
    (r"pointer type mismatch", "pointer-type-mismatch", False),
    (r"pointer/integer type mismatch in conditional", "conditional-type-mismatch", False),
    (r"initializer-string for char array is too long", "excess-initializers", False),
    (r"incompatible redeclaration of library function", "incompatible-library-redeclaration", False),
    (r"declaration of built-in function '.*' requires inclusion of the header", "builtin-requires-header", False),
    (r"type specifier missing, defaults to 'int'|parameter '.*' was not declared, defaults to 'int'",
     "implicit-int", True),
    (r"format specifies type 'void \*\*?' but the argument has type", "format-pedantic", False),
    (r"typedef requires a name|declaration does not declare anything",
     "missing-declarations", False),
    (r"excess elements in .* initializer", "excess-initializers", False),
    (r"too many braces around scalar initializer", "many-braces-around-scalar-init", False),
    (r"(?:struct|union) without named members is a GNU extension", "gnu-empty-struct", False),
    (r"promoted type .* of K&R function parameter", "knr-promoted-parameter", False),
    (r".*is used in an inline function with external linkage", "static-in-inline", False),
    (r"'main' is not allowed to be declared|'main' should not be declared static", "main", False),
    (r".*folding it to a constant is a GNU extension", "gnu-folding-constant", False),
    (r"variable length array folded to constant array", "gnu-folding-constant:vla", False),
    (r"GNU extension \((.*)\) outside GNU mode", None, False),     # (the parser's: see PARSER_FLAGS)
    # (the graph's words for the parser's extensions, in an attribute's argument: spec 12.22.23 K1)
    (r"zero size arrays are an extension", "zero-length-array", False),
    (r"binary integer literals are a GNU extension", "gnu-binary-literal", False),
    (r"'_Alignof' applied to an expression is a GNU extension", "gnu-alignof-expression", False),
    (r"use of GNU \?: conditional expression extension", "gnu-conditional-omitted-operand", False),
    (r"use of GNU statement expression extension", "gnu-statement-expression", False),
    (r"initialization of an array of type .* from a compound literal", "gnu-compound-literal-initializer", False),
    (r"flexible array initialization", "gnu-flexible-array-initializer", False),
    (r"field '.*' with variable sized type .* not at the end", "gnu-variable-sized-type-not-at-end", False),
    (r".*may not be (?:used as an array element|nested in a struct) due to flexible array member",
     "flexible-array-extensions", False),
    (r"non-void function '.*' should return a value", "return-type", True),
    (r"void function '.*' should not return a value", "return-type", True),
    (r"non-void function does not return a value", "return-type", False),
    (r"a function declaration without a prototype is deprecated", "strict-prototypes", False),
    (r"\[\[\]\] attributes are a C23 extension", "c23-extensions", False),
    (r"'_BitInt' suffix for literals is a C23 extension", "c23-label", False),
    (r"label followed by a declaration is a C23 extension", "c23-label", False),
    (r"'\$' in identifier", "dollar-in-identifier-extension", False),
    (r"use of non-standard escape character", "", False),
    (r"unknown escape sequence", "unknown-escape-sequence", False),
    (r"delimited escape sequences are a Clang extension", "delimited-escape-sequence-extension", False),
    (r"call to undeclared function", "implicit-function-declaration", True),
    (r"use of unknown builtin", "implicit-function-declaration", True),
    (r"division by zero is undefined|remainder by zero is undefined", "division-by-zero", False),
    (r"shift count >= width of type", "shift-count-overflow", False),
    (r"shift count is negative", "shift-count-negative", False),
)]


def classify(message, kind=None):
    """(flag, default_error) of the diagnostic ``message``; an unlisted extension has the flag "".  ``kind``
    "flag:NAME": the caller names the flag itself (one message, several flags)."""
    if kind and kind.startswith("flag:"):
        return kind[5:], False
    for pattern, flag, default in DIAGNOSTICS:
        found = pattern.match(message)
        if found:
            if flag is None:
                what = found[1]
                if what.startswith("duplicate '"):
                    return "duplicate-decl-specifier", False
                if what == "implicit int":
                    return "implicit-int", True
                return PARSER_FLAGS.get(what, ""), False
            return flag, default
    return ("", kind == "default") if kind in ("pedantic", "ext", "default") else (None, False)


def _targets(flag):
    """The pragma names that reach a diagnostic of ``flag``."""
    names = {flag, flag.split(":")[0], "everything", *GROUPS.get(flag, ())}
    if "c23-extensions" in names:
        names.add("c2x-extensions")
    if flag == "gnu-pointer-arith":
        names.add("pointer-arith")
    return names


class DiagPragmas:
    """The diagnostic-pragma timeline of a preprocessed source."""

    def __init__(self, source):
        self.offsets = []
        self.states = []                # (after the pragma at the same index) the mappings, oldest first
        current, stack = (), []
        for m in _PRAGMA.finditer(source or ""):
            op, name = m[1], m[2]
            if op == "push":
                stack.append(current)
            elif op == "pop":
                if not stack:
                    continue
                current = stack.pop()
            elif op in _SEVERITY and name is not None and name.startswith("-W") and len(name) > 2:
                current = current + ((name[2:], _SEVERITY[op]),)
            else:
                continue
            self.offsets.append(m.start())
            self.states.append((current, len(stack)))

    def __bool__(self):
        return bool(self.offsets)

    def severity(self, offset, flag, default_error=False):
        """The mapping of ``flag`` at ``offset`` after replaying the pragmas before it: "error" / "warning" /
        "ignored", or None (no pragma named it).  Clang: `error` and `ignored` always set; `warning` does not
        lower an error (one a pragma set, or a DefaultError diagnostic's own)."""
        if not self.offsets or offset is None or flag is None:
            return None
        i = bisect_right(self.offsets, offset)
        if not i:
            return None
        names = _targets(flag)
        state = None
        for target, severity in self.states[i - 1][0]:
            if target not in names:
                continue
            if severity == "warning" and (state == "error" or (state is None and default_error)):
                continue
            state = severity
        return state

    def override(self, offset, message, kind=None):
        """"error" (report it whatever the mode), "drop" (do not report it), or None (the pragmas do not matter)."""
        flag, default = classify(message, kind)
        severity = self.severity(offset, flag, default)
        if severity is None:
            return None
        return "error" if severity == "error" else "drop"
