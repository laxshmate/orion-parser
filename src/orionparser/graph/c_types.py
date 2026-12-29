"""Type compatibility checks of the C graph builder (docs/specs/c-property-graph-spec.md §12.17.1, 2026-12-11).

Orion rejects what Clang 18 rejects for the types of declarations and expressions, where its type information
decides it.  The types here are complete C types ("full types"), separate from the builder's ``ctype`` (which
drops qualifiers, parameter types and array lengths):

    ("b", name, quals)                    a builtin type, ``name`` canonical (``unsigned int``, ``signed char`` …)
    ("s", node, quals)                    a struct / union (the Type node)
    ("e", node, quals)                    an enum (compatible with its underlying type: unsigned int when no
                                          enumerator is negative, else int — Clang)
    ("p", pointee, quals)                 a pointer
    ("a", element, length)                an array (int, None for ``[]``, "?" for a VLA); qualifiers on the element
    ("f", returned, params, variadic, knr) a function: ``params`` None without a prototype; ``knr`` the parameter
                                          types of an old-style definition (C17 6.7.6.3p15), else None
    ("f", returned, params, variadic, knr, True)
                                          a noreturn function type (Clang's FunctionType::ExtInfo noreturn: a GNU
                                          ``noreturn`` attribute, distributed as Clang's SemaType does; audit7 R4)

``None`` is a type not known well enough (``typeof`` of something unknown, a GNU attribute that changes
the type: ``vector_size``, ``mode``, ``transparent_union`` …), and every check is silent on it.

Every diagnostic has Clang's level (DiagnosticSemaKinds.td): an ``err_`` is always an error; a DefaultError warning
(-Wint-conversion, -Wincompatible-function-pointer-types) is an error but not in the lenient tier nor in a system
header; an ExtWarn (incompatible pointer types, discarded qualifiers, pointer sign, comparisons of distinct
pointers …) and an Extension are errors only under -pedantic-errors (the strict mode).  Places are Clang's.
"""
from __future__ import annotations

import re
from bisect import bisect_left

from .c_checks import _canonical_words

_QUALS = ("const", "volatile", "restrict", "_Atomic")      # (`_Atomic`: Clang's AtomicType, kept as a qualifier)
_INT_RANK = {"_Bool": 0, "char": 1, "signed char": 1, "unsigned char": 1, "short": 2, "unsigned short": 2,
             "int": 3, "unsigned int": 3, "long": 4, "unsigned long": 4, "long long": 5, "unsigned long long": 5,
             "__int128": 6, "unsigned __int128": 6}
_SIGNED_OF = {"unsigned char": "signed char", "unsigned short": "short", "unsigned int": "int",
              "unsigned long": "long", "unsigned long long": "long long", "unsigned __int128": "__int128"}
_UNSIGNED_OF = {v: k for k, v in _SIGNED_OF.items()}
_FLOATS = {"__bf16": -1, "_Float16": 0, "__fp16": 1, "float": 2, "double": 3, "long double": 4, "__float128": 5}    # (Clang's FloatingRank: __float128 above)
_TYPE_ATTRIBUTES = ("vector_size", "ext_vector_type", "mode", "transparent_union", "address_space",
                    "neon_vector_type", "neon_polyvector_type", "matrix_type", "btf_type_tag", "noderef")
_NO_QUALS = frozenset()


def B(name, quals=_NO_QUALS):
    return ("b", name, frozenset(quals))


_VECTOR_ATTRIBUTES = {"vector_size": "gcc", "ext_vector_type": "ext", "neon_vector_type": "neon",
                      "neon_polyvector_type": "neonpoly"}
# (the other attributes that leave the type of a declaration alone)
_BENIGN_ATTRIBUTES = frozenset({"aligned", "may_alias", "unused", "used", "deprecated", "weak", "visibility",
                                "alias", "section", "nodebug", "always_inline", "noinline", "cold", "hot"})
_VECTOR_NAME = None


def vector_name(element, count, kind="gcc"):
    """The name of a vector type as Clang spells it (a ("b", name) type: its element type and length are in it)."""
    if kind == "gcc":
        return f"__attribute__((__vector_size__({count} * sizeof({element})))) {element}"
    return f"__attribute__(({'ext_vector_type' if kind == 'ext' else 'neon_vector_type' if kind == 'neon' else 'neon_polyvector_type'}({count}))) {element}"


def vector_shape(name):
    """(element, count) of the name of a vector type (vector_name, spelled by Clang's ASTContext), or None."""
    import re
    global _VECTOR_NAME
    if _VECTOR_NAME is None:
        _VECTOR_NAME = re.compile(r"__attribute__\(\((?:__vector_size__\((\d+) \* sizeof\(.*?\)\)|"
                                  r"(?:ext_vector_type|neon_vector_type|neon_polyvector_type)\((\d+)\))\)\) (.*)$")
    m = _VECTOR_NAME.match(name)
    return None if m is None else (m[3], int(m[1] or m[2]))


def _asm_register_target():
    """The register table of the target (targets.target_arch: AArch64, 32-bit ARM, else x86-64)."""
    from orionparser.languages.c.targets import target_arch
    return target_arch()


def _valid_clobber(name, target=None):
    """Clang's TargetInfo::isValidClobber: "memory", "cc", "unwind", a register name of the target (after one `%`
    or `#`: removeGCCRegisterPrefix), or a number below the count of its GCCRegNames (StringRef::getAsInteger with
    radix 0); the names are clang 18's (c_asm_registers.py, made from clang)."""
    import re
    from .c_asm_registers import COUNT, NAMES
    target = target or _asm_register_target()
    if name in ("memory", "cc", "unwind"):
        return True
    if name[:1] in ("%", "#"):
        name = name[1:]
    if name[:1].isdigit() and re.fullmatch(r"0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+", name):
        text = name.lower()
        if text.startswith("0x"):
            number = int(text[2:], 16)
        elif text.startswith("0b"):
            number = int(text[2:], 2)
        elif text.startswith("0") and len(text) > 1:
            number = int(text[1:], 8)
        else:
            number = int(text, 10)
        return number < COUNT[target]
    return name in NAMES[target]


def fn_noreturn(t):
    """``t`` is a noreturn function type."""
    return t is not None and t[0] == "f" and len(t) > 5 and bool(t[5])


def set_noreturn(t, flag=True):
    """The function type ``t`` with (``flag``) or without the noreturn bit."""
    if t is None or t[0] != "f":
        return t
    return t[:5] + ((True,) if flag else ())


def _rebuild(t, steps, target):
    """``t`` with ``target`` applied to the type ``steps`` derivations inside it (a pointer's pointee, an array's
    element, a function's returned type); ``t`` itself when nothing changes."""
    if t is None:
        return None
    if steps == 0:
        return target(t)
    if t[0] not in ("p", "a", "f"):
        return t
    inner = _rebuild(t[1], steps - 1, target)
    return t if inner is t[1] else (t[0], inner) + t[2:]


def _unwrap_noreturn(t):
    """Clang's handleFunctionTypeAttr on a type: through pointers (FunctionTypeUnwrapper; not arrays) to a
    function type, made noreturn; ``t`` unchanged without one."""
    if t is None:
        return None
    if t[0] == "f":
        return set_noreturn(t)
    if t[0] == "p":
        inner = _unwrap_noreturn(t[1])
        return t if inner is t[1] else ("p", inner, t[2])
    return t


def mark_noreturn(t, chain):
    """``t`` (declared by the declarator nodes ``chain``, from the name outwards) with a GNU ``noreturn`` attribute
    of its declaration: Clang's distributeFunctionTypeAttrToInnermost puts it on the innermost function declarator
    chunk (the first from the name), else on the specifiers' type through pointers."""
    index = next((i for i, d in enumerate(chain) if d["type"] not in ("PointerDeclarator", "ArrayDeclarator")),
                 None)
    if index is not None:
        return _rebuild(t, index, set_noreturn)
    return _rebuild(t, len(chain), _unwrap_noreturn)


def quals_of(t):
    if t is None:
        return _NO_QUALS
    if t[0] == "a":
        return quals_of(t[1])
    if t[0] == "f":
        return _NO_QUALS
    return t[2]


def with_quals(t, quals):
    """``t`` with the qualifiers ``quals`` added (on the element of an array; none on a function)."""
    if t is None or not quals:
        return t
    if t[0] == "a":
        return ("a", with_quals(t[1], quals), t[2])
    if t[0] == "f":
        return t
    return (t[0], t[1], t[2] | frozenset(quals))


def unqual(t):
    if t is None or t[0] in ("a", "f") or not t[2]:
        return t
    return (t[0], t[1], _NO_QUALS)


def unqual_array(t):
    """``t`` without qualifiers, those of an array's element included."""
    if t is not None and t[0] == "a":
        return ("a", unqual_array(t[1]), t[2])
    return unqual(t)


_CVR = frozenset({"const", "volatile", "restrict"})


def strip_cvr(t):
    """``t`` without const / volatile / restrict, an array's element's included — Clang's getUnqualifiedType:
    ``_Atomic`` is a type there (AtomicType), not a qualifier, and stays (audit8 R10)."""
    if t is None:
        return None
    if t[0] == "a":
        return ("a", strip_cvr(t[1]), t[2])
    if t[0] == "f" or not (t[2] & _CVR):
        return t
    return (t[0], t[1], t[2] - _CVR)


def atomic_of(t):
    """``t`` is an _Atomic type (its array's element: never, an array cannot be atomic)."""
    return t is not None and t[0] not in ("a", "f") and "_Atomic" in t[2]


def _combine(results):
    """All True → True; any False → False; otherwise None (not known)."""
    out = True
    for r in results:
        if r is False:
            return False
        if r is None:
            out = None
    return out


class TypeChecks:
    """Mixin of CGraphBuilder (after SemanticChecks): full types of declarations and expressions, and the checks."""

    def types_init(self, unit):
        self.typeof_checked = set()     # ids of the operands of `__typeof__` / `_Atomic( )` typeof_errors went through
        self.unmade_type_names = set()
        self.evaluated_names = []   # (scope, tag, keyword, node) of those
        self.evaluated_tags = {}    # id of a specifier that names a tag first, in a type name evaluated before it is built
        self.prototype_bodies = self.define_bodies = False      # (a parameter of a prototype defines a tag: after_bodies)
        self.walked_bodies = []     # the tag specifiers with a body among them (c_decls.after_bodies)
        self.walked_tags = []       # per open parameter list looked at: tag → the kind it declares (c_decls.walk_tags)
        self.knr_merged = {}        # Func node last declared by an old-style definition → its merged prototype
        self.declared_quals = {}    # Func node → parameter_use of the parameters of its last declaration
        self.inherited_prototypes = set()   # Funcs whose last declaration `int f();` took an earlier prototype
        self.parameter_quals = {}   # id of a FunctionDeclarator → parameter_use of its parameters (function_ft)
        self.var_ft = {}            # Var / Func node → its full type (a global's: the composite so far)
        self.typedef_ft = {}        # typedef Type node → full type
        self.ft_memo = {}
        self.cur_decl = None        # the AST node of the declaration being built (its span: GNU type attributes)
        self.cur_item = None        # its declarator being built, and the one after it (audit9 T: per-declarator attributes)
        self.cur_following = None
        self.cur_param = None       # the parameter being built (its own attributes)
        self.declared_parameters = {}   # Func -> the parameters of its last prototype as written
        self.cur_member = None      # (member declaration, field, the field after it)
        self.linkage_static = {}    # Func / global Var node → its first file-scope declaration had `static`
        self.initialized = set()    # global Vars with an initializer
        self.extern_locals = set()  # block-scope `extern` declarations: (scope id, name)
        self.prototype_scope = None     # (the same for the parameters of a prototype: c_builder.prototype_bounds)
        self.param_scope = None
        self.init_ft = {}           # id(InitializerList / CompoundLiteral) → the full type it initializes
        self.pending_init = []
        self.excess_ids = set()       # ids of the AST nodes of the initializer elements that initialize nothing
        self.after_amp = set()      # id of a `*` expression that is the operand of `&`
        self.no_decay = set()       # id of an expression whose array does not decay (sizeof, typeof operands)
        self.paren_owned = {}       # id of an expression → parentheses around it that belong to its parent
        offsets = []
        ast = getattr(unit, "ast", None) or {}
        import re
        pattern = re.compile(r"\b(?:__)?(?:" + "|".join(_TYPE_ATTRIBUTES) + r")(?:__)?\b")
        from .c_layout import c23_gnu_attributes, _C23_DECLARATION_PLACES
        for item in ast.get("systemHeaderExtensions") or ():
            spelling = item.get("spelling", "")
            if spelling.startswith("__attribute") and pattern.search(spelling):
                offsets.append(item["offset"])
            elif spelling.startswith(("[", "<:")) and item.get("place") in _C23_DECLARATION_PLACES and any(
                    a["name"] in _TYPE_ATTRIBUTES for a in c23_gnu_attributes(spelling)):
                offsets.append(item["offset"])     # (`[[gnu::vector_size(16)]]`: as `__attribute__`; audit9 D3)
        self.type_attribute_offsets = sorted(offsets)

    # -- reporting ---------------------------------------------------------------------------------------------
    def type_reject(self, offset, message, level="error", flag=None):
        """``level``: "error" (Clang's err_), "default" (a DefaultError warning: -Wno-error in the lenient tier,
        not reported in a system header), "ext" (an ExtWarn: an error with -pedantic-errors only, not in a system
        header, also under ``__extension__``), "pedantic" (an Extension: as "ext", silenced by ``__extension__``)."""
        if not self.check_on or offset is None:
            return
        if level == "pedantic":
            self.reject(offset, message, pedantic=True)
            return
        if level == "warning":
            # (a plain Warning: no oracle mode makes it an error, only a `#pragma clang diagnostic error` before it;
            # spec 12.22.10)
            if self.diag_override(offset, message, level if flag is None else "flag:" + flag) != "error":
                return
            loc = self.loc_at(offset, offset + 1)
            if loc is not None and getattr(loc, "in_system_header", False):
                return
            self.reject(offset, message, forced=True)
            return
        if level in ("default", "ext"):
            # (a `#pragma GCC|clang diagnostic` before the place decides first: spec 12.22.5)
            override = self.diag_override(offset, message, level)
            if override == "drop":
                return
            if override is None:
                if level == "ext" and not self.strict:
                    return
                if level == "default" and getattr(self.unit, "lenient", False) and not self.strict:
                    return
            loc = self.loc_at(offset, offset + 1)
            if loc is not None and getattr(loc, "in_system_header", False):
                return
        self.reject(offset, message, forced=True)

    # -- declared types ----------------------------------------------------------------------------------------
    def attribute_in(self, node):
        """A GNU attribute that changes types is written in the AST node ``node``."""
        span = node if isinstance(node, tuple) else self.positions.get(id(node)) if isinstance(node, dict) else None
        if span is None or not self.type_attribute_offsets:
            return False
        offsets = self.offsets_at(span[0])
        if offsets is self.attribute_offsets:
            offsets = self.type_attribute_offsets
        i = bisect_left(offsets, span[0])
        return i < len(offsets) and offsets[i] < span[1]

    def attribute_around(self, node):
        """attribute_in ``node`` with the attributes right before and after it (the lexer dropped them: its span
        does not hold them)."""
        start, end = node if isinstance(node, tuple) else (self.start_of(node), self.end_of(node))
        if start is None or end is None:
            return False
        return self.attribute_in((self.leading_attributes(start), self.trailing_attrs(end)))

    def builtin_ft(self, words, quals):
        parts = words.split()
        if "_Complex" in parts and not ({"float", "double", "_Float16", "__float128"} & set(parts)):
            return None
        name = _canonical_words(" ".join(parts) if parts else "int")
        return None if name is None else B(name, quals)

    def tag_ft(self, node, quals=()):
        data = self.nodes[node] if isinstance(node, int) and 0 <= node < len(self.nodes) else None
        if data is None:
            return None
        if node in self.typedef_ct:
            return with_quals(self.typedef_ft.get(node), quals)
        category = data.get("category")
        if category in ("struct", "union"):
            return ("s", node, frozenset(quals))
        if category == "enum":
            return ("e", node, frozenset(quals))
        return None

    def info_ft(self, info, specifiers=None):
        """The full type of the specifiers of a declaration (``info``: CGraphBuilder.specs)."""
        quals = set(info.get("quals") or ())
        if specifiers is None:
            specifiers = info.get("specifiers")
        if specifiers is not None:
            for spec in specifiers:
                if isinstance(spec, dict) and spec.get("type") in ("GNUTypeof", "AtomicType"):
                    return with_quals(self.typeof_ft(spec) if spec["type"] == "GNUTypeof" else
                                      self.atomic_ft(spec), quals)
        base = info.get("base")
        if base is None or base[1]:
            return None
        if isinstance(base[0], int):
            return self.tag_ft(base[0], quals)
        if isinstance(base[0], str):
            return self.builtin_ft(base[0], quals)
        return None

    def atomic_ft(self, spec):
        """`_Atomic(T)`: T with the `_Atomic` qualifier (not an array, a function or a qualified type)."""
        t = self.type_name_ft(spec["target"])
        if t is None or t[0] in ("a", "f") or quals_of(t):
            return None
        return with_quals(t, {"_Atomic"})

    def typeof_ft(self, spec):
        operand = spec.get("operand")
        if not isinstance(operand, dict):
            return None
        if operand.get("type") == "TypeName":
            return self.type_name_ft(operand)
        return self.expr_ft(operand)

    def spec_ft(self, specifiers):
        """The full type of specifiers seen again (a parameter, a type name): no node is made; a tag or typedef
        name is looked up as it is in scope now."""
        quals, words, base = set(), [], None
        for spec in specifiers:
            if isinstance(spec, str):
                if spec in _QUALS:
                    quals.add(spec)
                elif spec not in ("typedef", "extern", "static", "auto", "register", "_Thread_local", "inline",
                                  "_Noreturn"):
                    words.append(spec)
                continue
            kind = spec.get("type")
            if kind == "TypedefName":
                found = self.lookup(spec["name"])
                if found is None or found not in self.typedef_ct:
                    return None
                base = self.typedef_ft.get(found)
                if base is None:
                    return None
            elif kind in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier"):
                tag = spec.get("tag")
                body = spec.get("members") if kind != "EnumSpecifier" else spec.get("enumerators")
                # (a definition seen again is the type it made, tagless ones included: 12.22.17 F2)
                found = self.defined_tags.get(id(spec)) if body is not None else None
                if found is None:
                    found = self.lookup_tag(tag) if tag else None
                if found is None:
                    return None
                if body is not None and not self.nodes[found].get("is_complete"):
                    return None
                base = self.tag_ft(found)
            elif kind == "GNUTypeof":
                base = self.typeof_ft(spec)
                if base is None:
                    return None
            elif kind == "AtomicType":
                base = self.atomic_ft(spec)
                if base is None:
                    return None
            elif kind == "AlignmentSpecifier":
                continue
            else:
                return None
        if base is None:
            return self.builtin_ft(" ".join(words), quals)
        if words:
            return None
        return with_quals(base, quals)

    def type_name_attribute_split(self, type_name):
        """(specifiers', own) GNU attributes of a type name, those right before and after it included
        (declarator_attribute_split), or ([], []) when none changes a type."""
        start, end = self.start_of(type_name), self.end_of(type_name)
        if start is None or end is None or not self.type_attribute_offsets:
            return [], []
        lead = self.leading_attributes(start)
        if not self.attribute_in((lead, end)) and not self.attributes_after(end):
            return [], []
        # (`mode` is a declaration attribute: Clang ignores it in a type name, `sizeof(int __attribute__((mode(DI))))`
        # is 4; spec 12.22.17)
        return tuple([f for f in found if f[1] != "mode"]
                     for found in self.declarator_attribute_split(type_name, type_name))

    def type_name_attributes(self, type_name):
        """The GNU attributes of the specifiers of a type name that change a type (a vector_size there makes a
        vector of the specifier type: `(__attribute__((vector_size(16))) int *)` is a pointer to a vector)."""
        return [f for f in self.type_name_attribute_split(type_name)[0] if f[1] in _TYPE_ATTRIBUTES]

    def type_name_ft(self, type_name):
        about = self.check_node, self.check_written
        try:
            return self.acting_on(None, self.named_ft, type_name)       # (a type name is made as it is read)
        finally:
            self.check_node, self.check_written = about

    def named_ft(self, type_name):
        declarator = type_name.get("declarator")
        _, chain = self.chain(declarator)
        spec, own = self.type_name_attribute_split(type_name)
        t = self.attributed_ft(self.spec_ft(type_name["specifiers"]), chain, spec, own) if spec or own else False
        if t is False:
            t = self.derive_ft(self.spec_ft(type_name["specifiers"]), chain)
        elif t is None:
            return None
        if self.noreturn_attrs:
            start = self.start_of(type_name)
            marks, _ = self.noreturn_marks(start, declarator, self.trailing_attrs(self.end_of(type_name)),
                                           type_name.get("specifiers"))
            t = self.apply_noreturn(t, chain, marks)
        return t

    def derive_ft(self, base, chain, definition=None):
        """``base`` derived by the declarator nodes ``chain`` (from the name outwards).  ``definition``: the
        FunctionDefinition whose declarator this is (its old-style parameter declarations)."""
        t = base
        for index in range(len(chain) - 1, -1, -1):
            if t is None:
                return None
            d = chain[index]
            kind = d["type"]
            if kind == "PointerDeclarator":
                quals = d.get("qualifiers") or ()
                t = ("p", t, frozenset(q for q in quals if q in _QUALS))
            elif kind == "ArrayDeclarator":
                size = d.get("size")
                if size is None:
                    length = None if not d.get("star") else "?"
                else:
                    value = self.bound_value(size)
                    length = value if isinstance(value, int) else "?"
                t = ("a", t, length)
            else:
                t = self.function_ft(t, d, definition if index == 0 else None)
        return t

    def function_ft(self, returned, d, definition=None):
        parameters = d.get("parameters") or []
        if not parameters:
            return ("f", returned, None, False, None)
        if parameters[0].get("type") == "Identifier":
            knr = None
            if definition is not None:
                declared, quals = {}, {}
                self.push()                     # (a tag a bound names first is the prototype's)
                for declaration in definition.get("parameterDeclarations") or ():
                    base = self.spec_ft(declaration["specifiers"])
                    for position, item in enumerate(declaration["declarators"]):
                        name, chain = self.chain(item["declarator"])
                        marks, declared_at = self.knr_parameter_noreturn(definition, declaration, position)
                        self.check_noreturn_appertains(declared_at)
                        t = self.apply_noreturn(self.derive_ft(base, chain), chain, marks)
                        if self.attribute_around(declaration):
                            items = declaration["declarators"]
                            following = items[position + 1] if position + 1 < len(items) else None
                            spec, own = self.declarator_attribute_split(declaration, item, following)
                            typed = self.attributed_ft(base, chain, spec, own)
                            if typed is not False:
                                t = self.apply_noreturn(typed, chain, marks) if typed is not None else None
                        declared[name] = self.adjust_parameter(t)
                        quals[name] = self.parameter_use(t, declaration["specifiers"], chain)
                self.pop()
                self.parameter_quals[id(d)] = tuple(quals.get(p.get("name"), (frozenset(), None)) for p in parameters)
                knr = tuple(declared.get(p["name"], B("int")) if p.get("type") == "Identifier" else None
                            for p in parameters)
            return ("f", returned, None, False, knr)
        params, variadic, quals = [], False, []
        # (the parameters are read in the prototype's scope: a tag declared there — `int a[sizeof(struct S
        # {…})]` — is the prototype's, not the enclosing scope's: Clang's function prototype scope)
        self.push()
        try:
            for p in parameters:
                if p.get("type") == "Ellipsis":
                    variadic = True
                    continue
                if p.get("type") != "Parameter":
                    return None
                if p.get("declarator") is None and len(parameters) == 1 and self.is_void(p):
                    break
                base = self.spec_ft(p["specifiers"])
                _, chain = self.chain(p.get("declarator"))
                marks, declared = self.parameter_noreturn(p)
                self.check_noreturn_appertains(declared)
                t = self.apply_noreturn(self.derive_ft(base, chain), chain, marks)
                if self.attribute_around(p):
                    spec, own = self.declarator_attribute_split(p, p)
                    typed = self.attributed_ft(base, chain, spec, own)
                    if typed is not False:
                        t = self.apply_noreturn(typed, chain, marks) if typed is not None else None
                params.append(self.adjust_parameter(t))
                quals.append(self.parameter_use(t, p["specifiers"], chain))
        finally:
            self.pop()
        self.parameter_quals[id(d)] = tuple(quals)
        return ("f", returned, tuple(params), variadic, None)

    def parameter_use(self, t, specifiers, chain):
        """(the qualifiers of a parameter itself; its type without those written on a typedef of an array, or None)
        — `const A *` with `typedef int A[3]`: the qualifier is the use's (QualType::getUnqualifiedType removes it),
        unlike that of `const int (*)[3]`, the element's."""
        use = None
        if any(isinstance(s, str) and s in _CVR for s in specifiers) and any(isinstance(s, dict) for s in specifiers):
            base = self.spec_ft([s for s in specifiers if not (isinstance(s, str) and s in _CVR)])
            if base is not None and base[0] == "a":
                use = self.adjust_parameter(self.derive_ft(base, chain))
        return self.own_quals(t, chain), use

    @staticmethod
    def own_quals(t, chain):
        """The const / volatile / restrict of a parameter itself (`char *const p`, `int a[const]`)."""
        if t is not None and t[0] == "a":
            return frozenset(chain[0].get("qualifiers") or () if chain else ()) & _CVR
        return frozenset() if t is None or t[0] == "f" else frozenset(t[2]) & _CVR

    @staticmethod
    def adjust_parameter(t, keep_quals=False):
        """C17 6.7.6.3p7-8: an array parameter is a pointer to its element, a function one a pointer to it; the
        type of a function's parameter is the unqualified one (6.7.6.3p15)."""
        if t is None:
            return None
        if t[0] == "a":
            return ("p", t[1], _NO_QUALS)
        if t[0] == "f":
            return ("p", t, _NO_QUALS)
        return t if keep_quals else strip_cvr(t)     # (`_Atomic` stays: a type, audit8 R10)

    def declaration_ft(self, info, chain, specifiers=None, definition=None, marks=None):
        """The full type a declarator declares (None if not known).  ``marks``: the GNU noreturn attributes written
        for it (``noreturn_marks``)."""
        if self.cur_decl is not None and self.attribute_around(self.cur_decl):
            typed = self.vector_declaration_ft(info, chain, specifiers, definition)
            if typed is not False:
                return self.apply_noreturn(typed, chain, marks) if marks and typed is not None else typed
        t = self.derive_ft(self.info_ft(info, specifiers), chain, definition)
        return self.apply_noreturn(t, chain, marks) if marks else t

    def vector_declaration_ft(self, info, chain, specifiers=None, definition=None):
        """The type a declarator gets with the type attributes that apply to it (vector_attribute_scope), False
        when none does, None when not known (Audit9 S, T; X: per place)."""
        found = self.vector_attribute_scope()
        if found is None:
            return None
        return self.attributed_ft(self.info_ft(info, specifiers), chain, found[0], found[1], definition)

    def attributed_ft(self, base, chain, spec, own, definition=None):
        """``base`` derived by ``chain`` with the vector type attributes ``spec`` (of the specifiers: they make a
        vector of ``base``) and ``own`` (of the declarator: of the declared type — a vector of a pointer, an array
        or a function is an error, reported by the layout, the type stays as derived); False when no attribute
        changes the type, None when not known (another type attribute: mode, address_space …)."""
        spec = [f for f in spec if f[1] in _TYPE_ATTRIBUTES or f[1] not in _BENIGN_ATTRIBUTES]
        own = [f for f in own if f[1] in _TYPE_ATTRIBUTES or f[1] not in _BENIGN_ATTRIBUTES]
        if not any(f[1] in _TYPE_ATTRIBUTES for f in spec + own):
            return False
        if any(f[1] in _TYPE_ATTRIBUTES and f[1] not in _VECTOR_ATTRIBUTES for f in spec + own):
            return None
        t = base
        if any(f[1] in _VECTOR_ATTRIBUTES for f in spec):
            t = self.declared_vector_of(spec, base)
            if t is None:
                return None
        t = self.derive_ft(t, chain, definition)
        if any(f[1] in _VECTOR_ATTRIBUTES for f in own):
            if chain:
                return t
            t = self.declared_vector_of(own, t) if not any(f[1] in _VECTOR_ATTRIBUTES for f in spec) else None
        return t

    def declared_vector_of(self, found, element):  # (audit9 T; renamed at the merge with U's vector_of(t))
        """The vector type the attributes ``found`` of one declarator make of the element type ``element``."""
        kinds = [f for f in found if f[1] in _VECTOR_ATTRIBUTES]
        if len(kinds) != 1 or any(f[1] not in _VECTOR_ATTRIBUTES and f[1] not in _BENIGN_ATTRIBUTES for f in found):
            return None
        if element is None or element[0] != "b" or not (element[1] in _INT_RANK or element[1] in _FLOATS) \
                or element[1] == "_Bool" and kinds[0][1] != "ext_vector_type":
            return None
        _, name, argument = kinds[0]
        try:
            n = int(str(argument).strip(), 0)
        except (TypeError, ValueError):
            return None
        kind = _VECTOR_ATTRIBUTES[name]
        if kind == "gcc":
            size = self.evaluator.scalar_layout(element[1])
            if size is None or not size[0] or n <= 0 or n % size[0]:
                return None
            n //= size[0]
        elif n <= 0:
            return None
        return B(vector_name(element[1], n, kind), element[2])

    def attributes_after(self, end):
        """The attributes written right after ``end`` (a span ends before the attributes that follow it)."""
        found, at = [], end
        while True:
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            if self.attribute_at(at):
                found.extend(self.attributes_in(at, at + 1))
                at = self.attribute_end(at)
                continue
            break
        return found

    cur_definition = None       # (the FunctionDefinition being read)

    def attributes_around(self, node):
        """The attributes in ``node`` and right before and after it."""
        start, end = self.start_of(node), self.end_of(node)
        return [] if start is None or end is None else self.attributes_in(self.leading_attributes(start), end) + \
            self.attributes_after(end)

    def definition_attribute_split(self, definition):
        """(specifiers', own) GNU attributes of a function definition's declarator, as declarator_attribute_split:
        up to its body, or its old-style parameter declarations (audit9 Z)."""
        declarator = definition["declarator"]
        first = self.declarator_begin(declarator)
        end = self.start_of(definition.get("body"))
        declarations = definition.get("parameterDeclarations") or ()
        if declarations and self.start_of(declarations[0]) is not None:
            end = self.start_of(declarations[0])
        if first is None or end is None:
            return [], []
        while first > 0 and self.source[first - 1] in "*( \t\r\n" and self.start_of(definition) < first:
            first -= 1                  # (the `*`s and parentheses before the name are the declarator's)
        spec = self.outside_types(self.attributes_in(self.leading_attributes(self.start_of(definition)), first),
                                  definition.get("specifiers"))
        nested = self.nested_attribute_spans(declarator)
        return spec, [f for f in self.attributes_in(first, end) if not any(a <= f[0] < b for a, b in nested)]

    def vector_attribute_scope(self):
        """(specifiers', own) GNU attributes of the declarator being built — a declaration's, a member's, a
        parameter's (declarator_attribute_split) — or None when not known."""
        member = self.cur_member
        if member is not None:
            decl, field, following = member
            return self.declarator_attribute_split(decl, field, following)
        param = self.cur_param
        if param is not None:
            return self.declarator_attribute_split(param, param)
        decl, item = self.cur_decl, self.cur_item
        if isinstance(decl, tuple) and self.cur_definition is not None:
            return self.definition_attribute_split(self.cur_definition)
        if not isinstance(decl, dict) or not decl.get("declarators"):
            return None
        if item is None:
            if len(decl["declarators"]) != 1:
                return None
            item = decl["declarators"][0]
        return self.declarator_attribute_split(decl, item, self.cur_following)

    # -- noreturn attributes (audit7 R4) ---------------------------------------------------------------------
    def noreturn_init(self):
        """The written attributes: ``attr_spans`` [(offset, end)] of every GNU / C23 attribute (the lexer dropped
        them), ``noreturn_attrs`` [(offset, end, kind)] of the noreturn ones — kind "gnu" (``__attribute__``: a
        function type attribute, Clang's SemaType distributes it), "cgnu" (``[[gnu::noreturn]]``: the same where it
        appertains to the declaration, ignored on a declarator chunk) or "std" (``[[noreturn]]``, ``[[_Noreturn]]``:
        a declaration attribute, not on the type)."""
        import re
        from .c_layout import attribute_list
        spans, found = [], []
        for item in (getattr(self.unit, "ast", None) or {}).get("systemHeaderExtensions") or ():
            spelling, offset = item.get("spelling", ""), item.get("offset")
            if offset is None:
                continue
            c23 = re.match(r"(?:\[|<:)\s*(?:\[|<:)(.*)(?:\]|:>)\s*(?:\]|:>)$", spelling, re.S)
            if spelling.startswith("__attribute"):
                end = self.attribute_end(offset) if self.source.startswith("__attribute", offset) else \
                    offset + len(spelling)
                spans.append((offset, end))
                if any(name == "noreturn" for name, _ in attribute_list(spelling)):
                    found.append((offset, end, "gnu"))
            elif c23:
                end = offset + len(spelling)
                spans.append((offset, end))
                for part in c23[1].split(","):
                    m = re.match(r"\s*(?:(\w+)\s*::\s*)?(\w+)\s*$", part)
                    if not m:
                        continue
                    scope, name = m[1], m[2]
                    plain = name[2:-2] if len(name) > 4 and name.startswith("__") and name.endswith("__") else name
                    if scope in ("gnu", "__gnu__") and plain == "noreturn":
                        found.append((offset, end, "cgnu"))
                    elif scope is None and plain in ("noreturn", "_Noreturn"):
                        found.append((offset, end, "std"))
        self.attr_spans = sorted(spans)
        self.attr_span_offsets = [o for o, _ in self.attr_spans]
        self.noreturn_attrs = sorted(found)
        self.noreturn_offsets = [o for o, _, _ in self.noreturn_attrs]

    def leading_attrs(self, offset):
        """``offset`` moved back over the attributes (GNU or C23) written right before it."""
        while offset is not None:
            at = offset
            while at > 0 and self.source[at - 1].isspace():
                at -= 1
            i = bisect_left(self.attr_span_offsets, at) - 1
            found = next((s for s, e in self.attr_spans[max(i - 2, 0):i + 1] if e == at), None)
            if found is None:
                return offset
            offset = found
        return offset

    def trailing_attrs(self, offset):
        """``offset`` moved over the spaces and attributes written right after it."""
        while offset is not None:
            at = offset
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            i = bisect_left(self.attr_span_offsets, at)
            if i < len(self.attr_spans) and self.attr_spans[i][0] == at:
                offset = self.attr_spans[i][1]
                continue
            return offset
        return offset

    def noreturn_marks(self, start, declarator, end, specifiers=None, first=None):
        """(marks, declared) of the noreturn attributes of one declarator: ``marks`` the GNU type attributes
        ("decl": one of the declaration, put on the innermost function chunk; ("fn", k): one after the parameter
        list of the function chunk k; ("ptr", k): one on the pointer chunk k), ``declared`` where the name of a C23
        [[noreturn]] / [[_Noreturn]] on the declaration (a declaration attribute) stands, or None.  The specifiers' attributes are those from ``start`` up to ``first`` (the first
        declarator's start, ``declarator``'s by default; struct / union / enum bodies and typeof operands
        skipped), the declarator's own those from its start up to ``end``."""
        marks, declared = [], None
        if not self.noreturn_attrs or start is None:
            return marks, declared
        d_start = self.start_of(declarator) if declarator is not None else None
        if first is None:
            first = d_start if d_start is not None else end
        skip = [(self.start_of(s), self.end_of(s)) for s in specifiers or ()
                if isinstance(s, dict) and (s.get("members") is not None or s.get("enumerators") is not None or
                                            s.get("type") in ("GNUTypeof", "AtomicType", "AlignmentSpecifier"))]
        skip = [(a, b) for a, b in skip if a is not None and b is not None]
        for offset, _, kind in self.noreturn_between(start, first):
            if any(a <= offset < b for a, b in skip):
                continue
            if kind == "std":
                declared = self.noreturn_name_at(offset) if declared is None else declared
            else:
                marks.append("decl")
        if declarator is None or d_start is None or end is None:
            return marks, declared
        name, chain = self.chain(declarator)
        d_end = self.end_of(declarator)
        inner_skip = []
        for d in chain:
            if d["type"] == "ArrayDeclarator" and isinstance(d.get("size"), dict):
                inner_skip.append((self.start_of(d["size"]), self.end_of(d["size"])))
            elif d["type"] not in ("PointerDeclarator", "ArrayDeclarator"):
                # (the parameter list: from its `(` — after the inner declarator, its closing parentheses and the
                # attributes written there)
                inner = d.get("declarator")
                at = self.end_of(inner) if isinstance(inner, dict) else self.start_of(d)
                while at is not None:
                    after = self.trailing_attrs(at)
                    if after < len(self.source) and self.source[after] == ")":
                        at = after + 1
                        continue
                    at = after
                    break
                inner_skip.append((at, self.end_of(d)))
        inner_skip = [(a, b) for a, b in inner_skip if a is not None and b is not None]
        name_at = self.name_offset(declarator) if name is not None else None
        name_end = name_at + len(name) if name_at is not None else None
        for offset, _, kind in self.noreturn_between(d_start, end):
            if any(a <= offset < b for a, b in inner_skip):
                continue
            right_after_name = name_end is not None and name_end <= offset < self.trailing_attrs(name_end)
            if kind in ("std", "cgnu"):
                if right_after_name:
                    if kind == "std":
                        declared = self.noreturn_name_at(offset) if declared is None else declared
                    else:
                        marks.append("decl")
                continue                    # ([[gnu::noreturn]] on a declarator chunk: Clang ignores it)
            if d_end is None or offset >= d_end or right_after_name:
                marks.append("decl")
                continue
            mark = "decl"
            for k, d in enumerate(chain):
                if d["type"] == "PointerDeclarator":
                    inner = d.get("declarator")
                    stop = self.start_of(inner) if isinstance(inner, dict) else self.end_of(d)
                    if self.start_of(d) is not None and stop is not None and self.start_of(d) <= offset < stop:
                        mark = ("ptr", k)
                elif d["type"] != "ArrayDeclarator":
                    after = self.end_of(d)
                    if after is not None and after <= offset and self.trailing_attrs(after) > offset:
                        mark = ("fn", k)
            marks.append(mark)
        return marks, declared

    def noreturn_name_at(self, offset):
        """Where the name of the C23 noreturn attribute written at ``offset`` stands (Clang's place for it)."""
        import re
        found = re.compile(r"\b(?:__noreturn__|_Noreturn|noreturn)\b").search(self.source, offset)
        return found.start() if found else offset

    def check_noreturn_appertains(self, at, function=False):
        """A C23 `[[noreturn]]` / `[[_Noreturn]]` (its name at ``at``) on what is not a function (Clang's
        appertainment check: "'noreturn' attribute only applies to functions", at the attribute's name)."""
        if at is None or function:
            return
        import re
        word = re.match(r"\w+", self.source[at:])
        self.type_reject(at, f"'{word[0] if word else 'noreturn'}' attribute only applies to functions")

    def noreturn_between(self, start, end):
        if start is None or end is None:
            return []
        i = bisect_left(self.noreturn_offsets, start)
        out = []
        while i < len(self.noreturn_attrs) and self.noreturn_attrs[i][0] < end:
            out.append(self.noreturn_attrs[i])
            i += 1
        return out

    def apply_noreturn(self, t, chain, marks):
        """``t`` with the GNU noreturn ``marks`` (``noreturn_marks``) applied as Clang's SemaType does."""
        for mark in marks or ():
            if t is None:
                return None
            if mark == "decl":
                t = mark_noreturn(t, chain)
            elif mark[0] == "fn":
                t = _rebuild(t, mark[1], set_noreturn)
            else:
                # (on a pointer chunk: Clang's handleFunctionTypeAttr through the pointers to a function type, else
                # distributeFunctionTypeAttr to the nearest function chunk closer to the name)
                k = mark[1]
                found = []

                def unwrap(x):
                    y = x
                    while y is not None and y[0] == "p":
                        y = y[1]
                    if y is not None and y[0] == "f":
                        found.append(True)
                        return _unwrap_noreturn(x)
                    return x
                new = _rebuild(t, k, unwrap)
                if found:
                    t = new
                else:
                    j = next((i for i in range(k - 1, -1, -1)
                              if chain[i]["type"] not in ("PointerDeclarator", "ArrayDeclarator")), None)
                    if j is not None:
                        t = _rebuild(t, j, set_noreturn)
        return t

    def item_noreturn(self, item):
        """noreturn_marks of declarator ``item`` (an init-declarator) of the Declaration being built."""
        decl = self.cur_decl if isinstance(self.cur_decl, dict) else None
        if decl is None or not self.noreturn_attrs:
            return [], None
        declarators = decl.get("declarators") or []
        first = self.start_of(declarators[0]["declarator"]) if declarators and \
            isinstance(declarators[0].get("declarator"), dict) else None
        declarator = item.get("declarator")
        return self.noreturn_marks(self.leading_attrs(self.start_of(decl)), declarator,
                                   self.trailing_attrs(self.end_of(declarator)), decl.get("specifiers"), first)

    def parameter_noreturn(self, p):
        """noreturn_marks of a prototype's parameter ``p``."""
        if not self.noreturn_attrs:
            return [], None
        declarator = p.get("declarator")
        end = self.trailing_attrs(self.end_of(declarator) if isinstance(declarator, dict) else self.end_of(p))
        return self.noreturn_marks(self.leading_attrs(self.start_of(p)), declarator, end, p.get("specifiers"))

    def knr_parameter_noreturn(self, definition, declaration, position):
        """noreturn_marks of declarator ``position`` of an old-style parameter declaration (the first one's
        leading attributes belong to the function's declarator: Clang parses them after its parameter list)."""
        if not self.noreturn_attrs:
            return [], None
        declarations = definition.get("parameterDeclarations") or []
        start = self.start_of(declaration)
        start = self.leading_attrs(start) if declarations and declaration is not declarations[0] else \
            self.trailing_attrs(start)
        items = declaration.get("declarators") or []
        first = self.start_of(items[0]["declarator"]) if items else None
        declarator = items[position]["declarator"]
        return self.noreturn_marks(start, declarator, self.trailing_attrs(self.end_of(declarator)),
                                   declaration.get("specifiers"), first)

    # -- predicates --------------------------------------------------------------------------------------------
    def underlying(self, node):
        """The integer type an enum is compatible with (Clang: its fixed underlying type; else unsigned int if no
        enumerator is negative, else int; wider when the values need it), or None."""
        if node in self.enum_fixed:
            return self.enum_fixed[node]
        values = []
        for var in self.enum_members.get(node, ()):
            value = self.nodes[var].get("value")
            if not isinstance(value, int):
                return None
            values.append(value)
        if not self.nodes[node].get("is_complete"):
            return None
        low, high = min(values, default=0), max(values, default=0)
        if low < 0:
            return "int" if low >= -(1 << 31) and high < (1 << 31) else "long"
        return "unsigned int" if high < (1 << 32) else "unsigned long"

    def integer_name(self, t):
        if t is None:
            return None
        if t[0] == "b" and t[1] in _INT_RANK:
            return t[1]
        if t[0] == "e":
            return self.underlying(t[1])
        return None

    def is_integer(self, t):
        return t is not None and ((t[0] == "b" and t[1] in _INT_RANK) or t[0] == "e")

    def is_floating(self, t):
        return t is not None and t[0] == "b" and (t[1] in _FLOATS or t[1].startswith("_Complex"))

    @staticmethod
    def is_complex(t):
        return t is not None and t[0] == "b" and t[1].startswith("_Complex")

    def is_real_floating(self, t):
        return t is not None and t[0] == "b" and t[1] in _FLOATS

    def is_arithmetic(self, t):
        return self.is_integer(t) or self.is_floating(t)

    @staticmethod
    def is_pointer(t):
        return t is not None and t[0] == "p"

    def is_scalar(self, t):
        return self.is_arithmetic(t) or self.is_pointer(t)

    @staticmethod
    def is_record(t):
        return t is not None and t[0] == "s"

    @staticmethod
    def void_t(t):
        return t is not None and t[0] == "b" and t[1] == "void"

    def known_kind(self, t):
        """The value types every check may judge: a builtin (not complex), pointer, struct/union, enum."""
        return t is not None and (t[0] in ("p", "s") or (t[0] == "e" and self.underlying(t[1]) is not None) or
                                  (t[0] == "b" and (t[1] in _INT_RANK or t[1] in _FLOATS or t[1] == "void")))

    def judged(self, t):
        """``t`` is a type whose use where a pointer is wanted may be judged: known_kind, a vector or a complex number."""
        return self.known_kind(t) or self.vecish(t) or self.is_complex(t)

    def decay(self, t):
        """The type of the value of an expression of type ``t`` (C17 6.3.2.1): arrays and functions become
        pointers, the qualifiers go."""
        if t is None:
            return None
        if t[0] == "a":
            return ("p", t[1], _NO_QUALS)
        if t[0] == "f":
            return ("p", t, _NO_QUALS)
        return unqual(t)

    def promote(self, t):
        """The default argument promotions (C17 6.5.2.2p6)."""
        t = unqual(t)
        if t is None:
            return None
        if t[0] == "e":
            name = self.underlying(t[1])
            return None if name is None else self.promote(B(name))
        if t[0] == "b":
            if t[1] in ("_Bool", "char", "signed char", "unsigned char", "short", "unsigned short"):
                return B("int")
            if t[1] in ("float", "__fp16"):
                return B("double")        # (`__fp16` is promoted to float by the unary conversions, then to double)
        return t

    @staticmethod
    def unary_conversion(t):
        """The usual unary conversions of a real floating operand: `__fp16` (Clang's Half) is promoted to float."""
        if t is not None and t[0] == "b" and t[1] == "__fp16":
            return B("float", t[2])
        return t

    def int_bits(self, name):
        layout = getattr(self.evaluator, "layout", None) or {}
        plain = _SIGNED_OF.get(name, name)
        key = {"signed char": "char", "_Bool": "_Bool"}.get(plain, plain)
        found = layout.get(key)
        if found:
            return found[0] * 8
        return {"_Bool": 8, "char": 8, "short": 16, "int": 32, "long": 64, "long long": 64, "__int128": 128}.get(key)

    def arithmetic_result(self, a, b):
        """The usual arithmetic conversions (C17 6.3.1.8) of two arithmetic types, or None."""
        a, b = unqual(a), unqual(b)
        if not (self.is_arithmetic(a) and self.is_arithmetic(b)):
            return None
        if self.is_floating(a) or self.is_floating(b):
            if (a[0] == "b" and a[1].startswith("_Complex")) or (b[0] == "b" and b[1].startswith("_Complex")):
                return None
            a, b = self.unary_conversion(a), self.unary_conversion(b)
            ranks = [_FLOATS.get(t[1], -2) if t[0] == "b" else -2 for t in (a, b)]
            return a if ranks[0] >= ranks[1] else b
        a, b = self.promote(a), self.promote(b)
        if a is None or b is None:
            return None
        x, y = a[1], b[1]
        if x == y:
            return a
        ux, uy = x in _SIGNED_OF, y in _SIGNED_OF
        if ux == uy:
            return a if _INT_RANK[x] >= _INT_RANK[y] else b
        unsigned, signed = (x, y) if ux else (y, x)
        if _INT_RANK[unsigned] >= _INT_RANK[signed]:
            return B(unsigned)
        bits_u, bits_s = self.int_bits(unsigned), self.int_bits(signed)
        if bits_u is not None and bits_s is not None and bits_s > bits_u:
            return B(signed)
        return B(_UNSIGNED_OF.get(signed, signed))

    # -- compatibility (C17 6.2.7) -----------------------------------------------------------------------------
    def compatible(self, a, b, quals=True, depth=0):
        """True / False / None (not known)."""
        if a is None or b is None or depth > 40 or a[0] == "?" or b[0] == "?":
            return None
        if quals and a[0] not in ("a", "f") and b[0] not in ("a", "f") and a[2] != b[2]:
            return False
        if atomic_of(a) != atomic_of(b):
            return False                # (an AtomicType and a non-atomic one: never compatible)
        ka, kb = a[0], b[0]
        if {ka, kb} == {"e", "b"}:
            enum, other = (a, b) if ka == "e" else (b, a)
            name = self.underlying(enum[1])
            return None if name is None else name == other[1]
        if ka != kb:
            return False
        if ka == "b":
            if a[1] != b[1] and a[1].startswith("__attribute__") and b[1].startswith("__attribute__"):
                shape = vector_shape(a[1])
                return shape is not None and shape == vector_shape(b[1])   # (areCompatVectorTypes: kinds apart)
            return a[1] == b[1]
        if ka in ("s", "e"):
            return a[1] == b[1]
        if ka == "p":
            return self.compatible(a[1], b[1], True, depth + 1)
        if ka == "a":
            inner = self.compatible(a[1], b[1], True, depth + 1)
            if inner is False:
                return False
            if isinstance(a[2], int) and isinstance(b[2], int) and a[2] != b[2]:
                return False
            return inner
        return self.functions_compatible(a, b, depth)

    def functions_compatible(self, a, b, depth=0):
        returned = self.compatible(a[1], b[1], True, depth + 1)
        if returned is False:
            return False
        pa, pb = a[2], b[2]
        if pa is None and pb is None:
            return returned
        if pa is not None and pb is not None:
            if len(pa) != len(pb) or a[3] != b[3]:
                return False
            return _combine([returned] + [self.compatible(strip_cvr(x), strip_cvr(y), True, depth + 1)
                                          for x, y in zip(pa, pb)])
        proto, other = (a, b) if pa is not None else (b, a)
        knr = other[4]
        if knr is None:
            # C17 6.7.6.3p15: no ellipsis, each parameter compatible with its promoted type
            if proto[3]:
                return False
            return _combine([returned] + [self.compatible(strip_cvr(p), strip_cvr(self.knr_promoted(p)), True,
                                                          depth + 1) for p in proto[2]])
        if len(knr) != len(proto[2]) or proto[3]:
            return False
        return _combine([returned] + [self.compatible(strip_cvr(p), strip_cvr(self.knr_promoted(k)), True, depth + 1)
                                      for p, k in zip(proto[2], knr)])

    def composite(self, old, new, conditional=False):
        """The composite type of two compatible types (C17 6.2.7p3), as far as the checks need it.  A function
        type is noreturn when either is (Clang's mergeFunctionTypes), when both are for the conditional operator
        (``conditional``: its IsConditionalOperator)."""
        if old is None or new is None:
            return new if old is None else old
        if old[0] == "a" and new[0] == "a":
            length = old[2] if isinstance(old[2], int) or new[2] is None else new[2]
            return ("a", self.composite(old[1], new[1], conditional), length)
        if old[0] == "p" and new[0] == "p":
            return ("p", self.composite(old[1], new[1], conditional), old[2])
        if old[0] == "f" and new[0] == "f":
            noreturn = (fn_noreturn(old) and fn_noreturn(new)) if conditional else \
                (fn_noreturn(old) or fn_noreturn(new))
            returned = self.composite(old[1], new[1], conditional)
            if old[2] is None and new[2] is None:
                return set_noreturn(("f", returned, None, False, old[4] or new[4]), noreturn)
            if old[2] is None or new[2] is None:
                proto = old if old[2] is not None else new
                return set_noreturn(("f", returned, proto[2], proto[3], None), noreturn)
            params = tuple(self.composite(x, y, conditional) for x, y in zip(old[2], new[2])) \
                if len(old[2]) == len(new[2]) else old[2]
            return set_noreturn(("f", returned, params, old[3], None), noreturn)
        return old

    # -- spelling (Clang's) ------------------------------------------------------------------------------------
    def type_spelling(self, t, inner=""):
        if t is None:
            return "?"
        if t[0] in ("b", "s", "e", "p") and "_Atomic" in t[2]:
            inner_t = (t[0], t[1], t[2] - {"_Atomic"})
            text = "_Atomic(" + self.type_spelling(inner_t) + ")"
            return text + (" " + inner if inner else "")
        quals = " ".join(q for q in _QUALS if q in quals_of(t)) if t[0] in ("b", "s", "e", "p") else ""
        kind = t[0]
        if kind in ("b", "s", "e"):
            if kind == "b":
                name = t[1]
            else:
                data = self.nodes[t[1]] if isinstance(t[1], int) else {}
                name = f"{data.get('category', 'struct')} {data.get('name') or '(unnamed)'}"
            text = (quals + " " if quals else "") + name
            # (Clang: 'int[4]', 'int (*)[4]', 'void (void)')
            return text + ((inner if inner.startswith("[") else " " + inner) if inner else "")
        if kind == "p":
            star = "*" + (" " + quals if quals else "")
            if inner:
                star += (" " if quals else "") + inner
            if t[1] is not None and t[1][0] in ("a", "f"):
                star = "(" + star + ")"
            return self.type_spelling(t[1], star)
        if kind == "a":
            length = "" if t[2] is None or t[2] == "?" else str(t[2])
            return self.type_spelling(t[1], inner + f"[{length}]")
        params = t[2]
        if params is None:
            text = "()"
        else:
            items = [self.type_spelling(p) for p in params] + (["..."] if t[3] else [])
            text = "(" + (", ".join(items) if items else "void") + ")"
        if fn_noreturn(t):
            text += " __attribute__((noreturn))"       # (Clang's FunctionType printing)
        return self.type_spelling(t[1], inner + text if inner else text)

    def spell(self, t):
        return self.type_spelling(t).replace(" (", " (").strip()

    # -- expression types --------------------------------------------------------------------------------------
    def expr_ft(self, e):
        """The type of expression ``e`` (not converted: an array stays an array), or None."""
        if not isinstance(e, dict):
            return None
        key = id(e)
        if key in self.ft_memo:
            return self.ft_memo[key]
        self.ft_memo[key] = None        # (no recursion through itself)
        saved, self.ft_unsure = getattr(self, "ft_unsure", False), False
        about = self.check_node, self.check_written     # (what the check that asks is about stays: a tag in ``e`` is checked)
        try:
            t = self._expr_ft(e)
        except (KeyError, TypeError, AttributeError, IndexError, ValueError, RecursionError):
            t = None
        self.check_node, self.check_written = about
        unsure = self.ft_unsure
        self.ft_unsure = saved or unsure
        if unsure:
            del self.ft_memo[key]       # (audit9 N: a statement expression not built yet - asked again later)
        else:
            self.ft_memo[key] = t
        return t

    def value_ft(self, e):
        return self.decay(self.expr_ft(e))

    def arith_ft(self, e):
        """value_ft of an operand of an arithmetic conversion: a bit-field is promoted by its width (Clang's
        ASTContext::isPromotableBitField: narrower than int -> int, as wide as int -> int / unsigned int by the
        type's sign, wider: its type)."""
        t = self.value_ft(e)
        if t is None or not isinstance(e, dict) or e.get("type") != "MemberExpression" or not self.is_integer(t):
            return t
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        else:
            record = self.expr_ft(e["base"])
        if not self.is_record(record):
            return t
        field = self.find_field(record[1], e["member"])
        width = self.nodes[field].get("bit_width") if field is not None else None
        if not isinstance(width, int) or field not in self.bitfield_vars:
            return t
        int_bits = self.int_bits("int") or 32
        if width < int_bits:
            return B("int")
        if width == int_bits:
            name = self.integer_name(t)
            return B("unsigned int") if name is not None and name in _SIGNED_OF else B("int")
        return t

    def type_made_after(self, e, target):
        """The type of the type name ``target`` of a cast or a `__builtin_bit_cast`: what is wrong with it is found once the
        operand of ``e`` is read (made_after)."""
        made = []
        if self.cast_types is None:
            self.cast_types = {}
        self.cast_types[id(target)] = e
        self.release(self.made_after(e, target, self.hold(lambda: made.append(self.type_name_ft(target)))))
        return unqual(made[0])

    def _expr_ft(self, e):
        kind = e.get("type")
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                if self.fn is not None and e["name"] in ("__func__", "__FUNCTION__", "__PRETTY_FUNCTION__"):
                    return ("a", B("char", ("const",)), len(self.fn.name) + 1)
                # (not declared yet: a parameter of a prototype whose bounds are read before its Var is made — asked
                # again then, `int f(int a[3][4], int b[sizeof(a[0])]);`; audit9 integration)
                self.ft_unsure = True
                return None
            data = self.nodes[target]
            if data.get("implicit") and data.get("kind") == "Var":
                return ("a", B("char", ("const",)), None)        # __func__ & co.
            if data.get("role") == "enumerator":
                return B(self.enum_const_type.get(target, "int"))
            return self.var_ft.get(target)
        if kind == "NumericLiteral":
            raw = e["raw"].lower()
            if any(c in raw for c in "ij") or raw.endswith("bf16") or "wb" in raw:    # (i / j: imaginary)
                return None
            found = self.evaluator.integer_literal(e["raw"])
            if found is not None:
                return B(found[1]) if found[1] in _INT_RANK else None
            if self.evaluator.number(e["raw"]) is None:
                return None
            return B("float" if raw.endswith("f") else "long double" if raw.endswith("l") else
                     "__float128" if raw.endswith("q") else "_Float16" if raw.endswith("f16") else "double")
        if kind == "CharacterLiteral":
            raw = e["raw"]
            prefix = raw[:raw.index("'")] if "'" in raw else ""
            return B({"": "int", "L": self.evaluator.wchar_type(), "u": "unsigned short", "U": "unsigned int",
                      "u8": "unsigned char"}.get(prefix, "int"))
        if kind == "StringLiteral":
            from .c_constant import _string_length, string_prefix
            parts = e.get("parts") or [""]
            # (C17 6.4.5p5: concatenated with one wide / Unicode literal, the whole literal has its prefix)
            element = {"": "char", "u8": "char", "u": "unsigned short", "U": "unsigned int",
                       "L": self.evaluator.wchar_type()}.get(string_prefix(parts))
            return None if element is None else ("a", B(element), _string_length(parts))
        if kind == "BinaryExpression":
            op = e["operator"]
            left, right = self.arith_ft(e["left"]), self.arith_ft(e["right"])
            if self.vecish(left) or self.vecish(right):
                return self.vector_quiet(lambda: self.vector_binary(op, left, right, e["left"], e["right"], None)[0])
            if op in ("<", ">", "<=", ">=", "==", "!=", "&&", "||"):
                return B("int")
            if op in ("<<", ">>"):
                return self.promote(left) if self.is_integer(left) else None
            if op in ("+", "-"):
                if self.is_pointer(left) and self.is_integer(right):
                    return left
                if op == "+" and self.is_integer(left) and self.is_pointer(right):
                    return right
                if op == "-" and self.is_pointer(left) and self.is_pointer(right):
                    return B(self.evaluator.ptrdiff_type())
            return self.arithmetic_result(left, right)
        if kind == "AssignmentExpression":
            return unqual(self.expr_ft(e["left"]))
        if kind == "CommaExpression":
            return self.value_ft(e["right"])
        if kind == "ConditionalExpression":
            return self.conditional_ft(e)
        if kind == "UnaryExpression":
            op = e["operator"]
            operand = e["operand"]
            if op in ("sizeof", "_Alignof", "__alignof__"):
                return B(self.evaluator.size_type())
            if op == "__extension__":
                return self.expr_ft(operand)
            if op == "&":
                t = self.expr_ft(operand)
                return None if t is None else ("p", t, _NO_QUALS)
            if op == "*":
                t = self.value_ft(operand)
                return t[1] if self.is_pointer(t) else None
            if op in ("+", "-", "~", "!") and self.vecish(self.value_ft(operand)):
                return self.vector_unary_ft(op, self.value_ft(operand))
            if op in ("+", "-", "~"):
                t = self.arith_ft(operand)
                if self.is_floating(t):
                    return self.unary_conversion(unqual(t))
                return self.promote(t) if self.is_arithmetic(t) else None
            if op == "!":
                return B("int")
            if op in ("++", "--"):
                return unqual(self.expr_ft(operand))
            if op in ("__real__", "__imag__"):
                return self.real_imag_ft(operand)
            return None
        if kind == "CastExpression":
            return self.type_made_after(e, e["target"])
        if kind == "SubscriptExpression":
            base, index = self.value_ft(e["base"]), self.value_ft(e["index"])
            if self.vecish(base):
                element = self.vector_element_type(base)
                return None if element is None else with_quals(element, quals_of(self.expr_ft(e["base"])))
            if self.is_pointer(base):
                return base[1]
            if self.is_pointer(index):
                return index[1]
            found = self.vector_of(unqual(self.expr_ft(e["base"])))
            if found is not None and self.is_integer(index):
                return B(found[0], quals_of(self.expr_ft(e["base"])) - {"_Atomic"})    # (an element of a vector)
            return None
        if kind == "MemberExpression":
            return self.member_ft(e)
        if kind == "CallExpression":
            name = e["callee"].get("name") if isinstance(e.get("callee"), dict) and                 e["callee"].get("type") == "Identifier" else None
            if name == "__builtin_choose_expr" and len(e.get("arguments") or ()) == 3:
                found = self.lookup(name)
                if found is None or self.nodes[found].get("builtin"):
                    # (Clang's ChooseExpr: the chosen arm's type, as it is - an array stays one; audit9 D1)
                    chosen = self.constant(e["arguments"][0])
                    return self.expr_ft(e["arguments"][1 if chosen else 2]) if isinstance(chosen, int) else None
            if name == "__arithmetic_fence" and len(e.get("arguments") or ()) == 1:
                found = self.lookup(name)
                if found is None or self.nodes[found].get("builtin"):
                    # (the result has the type of its argument, as an rvalue: BuiltinArithmeticFence; audit9 P)
                    typed = self.value_ft(e["arguments"][0])
                    return unqual(typed) if typed is not None else None
            if name == "__builtin___NSStringMakeConstantString":
                found = self.lookup(name)
                if found is None or self.nodes[found].get("builtin"):
                    return ("p", B("__NSConstantString", ("const",)), _NO_QUALS)    # (`const NSString *`)
            if name is not None and name.startswith(("__atomic_", "__c11_atomic_", "__sync_", "__scoped_atomic_")):
                found = self.lookup(name)
                if found is None or self.nodes[found].get("builtin"):
                    typed = self.atomic_result_ft(name, e.get("arguments") or [])
                    if typed is not None:
                        return typed
            if name is not None and self.lookup(name) is None and self.builtin_name_class(name) in ("typed", "cannot"):
                # (a builtin: the type of its call — audit9 U F1)
                return self.builtin_call_ft(name, e.get("arguments") or [])
            callee = self.value_ft(e["callee"])
            if self.is_pointer(callee) and callee[1] is not None and callee[1][0] == "f":
                return unqual(callee[1][1])
            return None
        if kind == "CompoundLiteral":
            t = self.type_name_ft(e["target"])
            if t is not None and t[0] == "a" and t[2] is None:
                # (`(int[]){1, 2}`: its length comes from the initializer, C17 6.7.9p22)
                typed = self.evaluator.literal_type(e)
                length = typed[1][0] if typed is not None and typed[1] and isinstance(typed[1][0], int) else "?"
                return ("a", t[1], length)
            return t
        if kind == "BuiltinExpression":
            name = e.get("name")
            if name == "__builtin_va_arg":
                return self.type_name_ft(e["arguments"][1])
            if name == "__builtin_types_compatible_p":
                return B("int")
            if name in ("__builtin_offsetof", "offsetof", "__builtin_vectorelements"):
                return B(self.evaluator.size_type())
            if name == "__builtin_convertvector":
                return unqual(self.type_name_ft(e["arguments"][1]))
            if name == "__builtin_bit_cast":
                return self.type_made_after(e, e["arguments"][0])
            return None
        if kind == "GNULabelAddress":
            return ("p", B("void"), _NO_QUALS)
        if kind == "GenericSelection":
            # (the selected association's type, as it is: an array stays one; audit9 D1)
            selected = self.generic_selected(e)
            return None if selected is None else self.expr_ft(e["associations"][selected]["expression"])
        if kind == "GNUStatementExpression":
            # (GNU: its last expression statement's value after lvalue conversion, Clang's StmtExpr; audit9 D1)
            items = (e.get("body") or {}).get("items") or []
            last = items[-1] if items else None
            while last is not None and last.get("type") == "LabeledStatement":     # (ValueStmt::getExprStmt)
                last = last.get("body")
            if last is None or last.get("type") != "ExpressionStatement" or last.get("expression") is None:
                return B("void")
            # (with the names declared in it, audit9 N: before the builder built it they are not known - no type)
            with self.evaluator._scope_of(e.get("body") or {}) as ok:
                if not ok:
                    self.ft_unsure = True
                    return None
                return unqual(self.value_ft(last["expression"]))
        return None

    # -- the types of builtin calls and of vector expressions (audit9 U F1) -------------------------------------
    @staticmethod
    def vector_of(t):
        """(element, count, kind) of a vector full type (kind "gcc", "ext", "neon" or "neonpoly"), or None."""
        if t is None or t[0] != "b" or not t[1].startswith("__attribute__"):
            return None
        shape = vector_shape(t[1])
        if shape is None:
            return None
        kind = "gcc" if t[1].startswith("__attribute__((__vector_size__") else "ext" if "ext_vector_type(" in t[1] \
            else "neonpoly" if "neon_polyvector_type(" in t[1] else "neon"
        return shape[0], shape[1], kind

    def signed_vector_ft(self, t):
        """Sema::GetSignedVectorType: the vector of signed integers of the element size of vector ``t`` (the
        result of a comparison of vectors, `!` of an ext vector).  The order the sizes are tried in differs: an ext
        vector tries char, short, int, __int128, long, long long; another one __int128, long long, long, int,
        short, char (32-bit ARM: a vector of 4-byte floats compares to a vector of `long`)."""
        found = self.vector_of(t)
        if found is None:
            return None
        element, count, kind = found
        if kind == "ext" and element == "_Bool":
            return B(vector_name("_Bool", count, "ext"))
        size = self.evaluator.scalar_layout(element)
        if size is None:
            return None
        order = ("char", "short", "int", "__int128", "long", "long long") if kind == "ext" else \
            ("__int128", "long long", "long", "int", "short", "char")
        for name in order:
            layout = self.evaluator.scalar_layout(name)
            if layout is not None and layout[0] == size[0]:
                return B(vector_name(name, count, "ext" if kind == "ext" else "gcc"))
        return None

    _SWIZZLE_SETS = ("xyzw", "rgba")

    def swizzle_ft(self, base, member):
        """The type of an ext vector's component access `e.xy` / `e.s01` / `e.hi` (Sema's CheckExtVectorComponent):
        one component is the element type, several a vector of them (`hi`, `lo`, `even`, `odd`: half the length,
        rounded up); None when ``member`` is not one."""
        found = self.vector_of(base)
        if found is None or found[2] != "ext":
            return None
        element, count, _ = found
        quals = base[2] - {"_Atomic"}
        if member in ("hi", "lo", "even", "odd"):
            n = (count + 1) // 2
        elif member[:1] in ("s", "S") and len(member) > 1 and all(c in "0123456789abcdefABCDEF" for c in member[1:]):
            if any(int(c, 16) >= count for c in member[1:]):
                return None
            n = len(member) - 1
        else:
            sets = [s for s in self._SWIZZLE_SETS if member and all(c in s for c in member)]
            if not sets or any(sets[0].index(c) >= count for c in member):
                return None
            n = len(member)
        if n == 1:
            return B(element, quals)
        return B(vector_name(element, n, "ext"), quals)

    # (Clang's builtins with custom type checking (Builtins.def's `t`): their result types, Sema::CheckBuiltinFunctionCall)
    _INT_RESULT = frozenset({
        "__builtin_classify_type", "__builtin_constant_p", "__builtin_isfinite", "__builtin_isinf", "__builtin_isnan",
        "__builtin_isnormal", "__builtin_issubnormal", "__builtin_iszero", "__builtin_issignaling",
        "__builtin_isgreater", "__builtin_isgreaterequal", "__builtin_isless", "__builtin_islessequal",
        "__builtin_islessgreater", "__builtin_isunordered", "__builtin_fpclassify", "__builtin_isinf_sign",
        "__builtin_signbit", "__builtin_dump_struct", "__builtin_arm_strex", "__builtin_arm_stlex"})
    _BOOL_RESULT = frozenset({"__builtin_add_overflow", "__builtin_sub_overflow", "__builtin_mul_overflow",
                              "__builtin_is_aligned"})
    _VOID_RESULT = frozenset({"__builtin_va_start", "__builtin_stdarg_start", "__builtin_ms_va_start",
                              "__builtin_nontemporal_store", "__builtin_arm_stg"})
    _ARGUMENT_RESULT = frozenset({"__builtin_launder", "__builtin_align_up", "__builtin_align_down",
                                  "__builtin_annotation", "__builtin_nondeterministic_value",
                                  "__builtin_preserve_access_index", "__builtin_arm_irg", "__builtin_arm_addg",
                                  "__builtin_arm_ldg"})
    _SOURCE_LOCATION = {"__builtin_LINE": B("unsigned int"), "__builtin_COLUMN": B("unsigned int"),
                        "__builtin_FILE": ("p", B("char"), _NO_QUALS), "__builtin_FILE_NAME": ("p", B("char"), _NO_QUALS),
                        "__builtin_FUNCTION": ("p", B("char"), _NO_QUALS)}

    def builtin_call_ft(self, name, arguments):
        """The type of a call of the builtin ``name`` (no declaration of the program names it), or None: the
        builtins Clang type-checks by hand by their rules, the others by the type of their implicit declaration
        (ASTContext::GetBuiltinType of their Builtins*.def type string — vectors, _Float16 … included)."""
        if name in self._SOURCE_LOCATION:
            return self._SOURCE_LOCATION[name] if not arguments else None
        if name in self._INT_RESULT:
            return B("int")
        if name == "__builtin_isfpclass":
            t = unqual(self.value_ft(arguments[0])) if arguments else None
            return self.signed_vector_ft(t) if self.vector_of(t) is not None else B("int")
        if name in self._BOOL_RESULT:
            return B("_Bool")
        if name in self._VOID_RESULT:
            return B("void")
        first = unqual(self.value_ft(arguments[0])) if arguments else None
        if name in self._ARGUMENT_RESULT:
            return first
        if name in ("__builtin_addressof",):
            t = self.expr_ft(arguments[0]) if arguments else None
            return None if t is None else ("p", t, _NO_QUALS)
        if name == "__builtin_call_with_static_chain":
            return self.expr_ft(arguments[0]) if arguments else None
        if name == "__builtin_complex":
            return B("_Complex " + first[1]) if first is not None and first[0] == "b" and first[1] in _FLOATS \
                else None
        if name in ("__builtin_function_start", "__builtin_os_log_format"):
            return ("p", B("void"), _NO_QUALS)
        if name == "__builtin_os_log_format_buffer_size":
            return B(self.evaluator.size_type())
        if name in ("__builtin_nontemporal_load", "__builtin_arm_ldrex", "__builtin_arm_ldaex"):
            return unqual(first[1]) if self.is_pointer(first) and first[1] is not None and first[1][0] != "f" \
                else None
        if name == "__builtin_arm_gmi":
            return B("int")             # (SemaBuiltinARMMemoryTaggingCall: int; subp: long long)
        if name == "__builtin_arm_subp":
            return B("long long")
        if name.startswith("__builtin_elementwise_"):
            # (the arguments after the usual unary conversions - integers promoted, __fp16 as float; two of them
            # after the usual arithmetic conversions: PrepareBuiltinElementwiseMathOneArgCall / TwoArgCall)
            types = [unqual(self.value_ft(a)) for a in arguments]
            if not types or any(t is None for t in types):
                return None
            if self.vector_of(types[0]) is not None:
                return types[0]
            converted = [self.unary_conversion(t) if self.is_floating(t) else self.promote(t) if self.is_integer(t)
                         else None for t in types]
            if any(t is None for t in converted):
                return None
            if len(converted) == 2:
                return self.arithmetic_result(*converted)
            return converted[0]
        if name.startswith("__builtin_reduce_"):
            found = self.vector_of(first)
            return B(found[0]) if found is not None else None
        if name == "__builtin_shufflevector":
            return self.shuffled_ft(arguments)
        prototype = self.builtin_declared_type(name)
        if prototype is None or prototype[0] != "f" or prototype[1] is None:
            return None
        return unqual(prototype[1])

    def shuffled_ft(self, arguments):
        """The type of `__builtin_shufflevector(a, b, i...)` (SemaBuiltinShuffleVector): the type of ``a`` when it
        has as many elements as there are indices, else a GNU vector of its element type."""
        if len(arguments) < 2:
            return None
        first = unqual(self.value_ft(arguments[0]))
        found = self.vector_of(first)
        if found is None:
            return None
        if len(arguments) == 2:
            mask = self.vector_of(unqual(self.value_ft(arguments[1])))
            if mask is None:
                return None
            count = mask[1]
        else:
            count = len(arguments) - 2
        if count == found[1]:
            return first
        return B(vector_name(found[0], count))

    def real_imag_ft(self, operand):
        """The type of GNU `__real__` / `__imag__` of ``operand``: the element type of a complex operand, else the
        operand's own type — no promotion: `__imag__ (char)1` is a char, `__imag__ 7` an int (Sema::CheckRealImagOperand);
        None when not known."""
        t = self.value_ft(operand)
        if t is not None and t[0] == "b" and t[1].startswith("_Complex "):
            return B(t[1][len("_Complex "):])
        if t is None:
            # (a GNU complex integer, which the full types do not name: its element type)
            try:
                typed = self.evaluator.type_of(operand)
            except (KeyError, TypeError, AttributeError, ValueError):
                typed = None
            if typed is not None and typed[0] is not None and not typed[0][1] and isinstance(typed[0][0], str) \
                    and "_Complex" in typed[0][0].split():
                rest = " ".join(w for w in typed[0][0].split() if w != "_Complex")
                name = _canonical_words(rest) if self.evaluator.int_type(rest) else None
                return B(name) if name is not None else None
        return t if self.is_arithmetic(t) else None

    def member_ft(self, e):
        swizzled = self.swizzle_of(e)
        if swizzled is not None:
            if swizzled[1] is not None or swizzled[2] is None:
                return None
            if e["operator"] == "->":
                holder = self.value_ft(e["base"])
                holder = holder[1] if self.is_pointer(holder) else None
            else:
                holder = self.expr_ft(e["base"])
            return with_quals(swizzled[2], quals_of(holder))
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        else:
            record = self.expr_ft(e["base"])
            if self.vector_of(record) is not None:
                return self.swizzle_ft(record, e["member"])
        if not self.is_record(record):
            return None
        field = self.find_field(record[1], e["member"])
        if field is None:
            return None
        return with_quals(self.var_ft.get(field), record[2])

    def null_constant(self, e):
        """``e`` is a null pointer constant (C17 6.3.2.3p3) as Clang's Expr::isNullPointerConstant finds it: an
        integer constant expression of value 0, or one cast once to `void *` (the pointer itself may be qualified,
        the `void` not: `(void * const)0` is one, `(const void *)0` and `(void *)(void *)0` are not), through the
        selected `_Generic` association and the chosen arm of `__builtin_choose_expr`; no other operator is looked
        through (`__extension__ (void *)0`, `(0, (void *)0)` are none).  None: not known.  Spec 12.22.17 D1."""
        kind = e.get("type")
        if kind in ("GenericSelection", "CallExpression"):
            chosen = self.selected_operand(e)
            if chosen is not None:
                return self.null_constant(chosen)
        if kind == "CastExpression":
            target = self.type_name_ft(e["target"])
            if target is None:
                return None
            if target[0] == "p" and target[1] == B("void"):
                operand = self.value_ft(e["operand"])
                if operand is None:
                    return None
                return self.null_constant(e["operand"]) if self.is_integer(operand) else False
        t = self.value_ft(e)
        if not self.is_integer(t):
            return False if t is not None else None
        problem = self.ice_problem(e)
        if problem is not None:
            return False
        value = self.constant(e)
        if value is None:
            return None
        return value == 0

    def conditional_ft(self, e):
        then_e = e["test"] if e.get("consequent") is None else e["consequent"]
        then = self.arith_ft(then_e)
        other = self.arith_ft(e["alternate"])
        if then is None or other is None:
            return None
        if self.vecish(then) or self.vecish(other):
            return self.vector_quiet(lambda: self.vector_conditional_ft(None, then, other, e))
        if self.is_arithmetic(then) and self.is_arithmetic(other):
            return self.arithmetic_result(then, other)
        if self.void_t(then) or self.void_t(other):
            return B("void")
        if self.is_record(then) and self.is_record(other):
            return then if then[1] == other[1] else None
        if self.is_pointer(then) and self.is_pointer(other):
            # (C17 6.5.15p6: a null pointer constant takes the other operand's type — Clang checks it first)
            if self.null_constant(e["alternate"]) is True:
                return then
            if self.null_constant(then_e) is True:
                return other
            if self.void_t(then[1]) or self.void_t(other[1]):
                void = then if self.void_t(then[1]) else other
                rest = other if void is then else then
                # (a function pointer and a `void *` that is no null pointer constant: incompatible, `void *`)
                return ("p", with_quals(B("void"), quals_of(then[1]) | quals_of(other[1])), _NO_QUALS) \
                    if not (rest[1] is not None and rest[1][0] == "f") else ("p", B("void"), _NO_QUALS)
            if self.compatible(then[1], other[1], quals=False):
                return ("p", with_quals(self.composite(unqual(then[1]), unqual(other[1]), conditional=True),
                                        quals_of(then[1]) | quals_of(other[1])), _NO_QUALS)
            return ("p", B("void"), _NO_QUALS)
        if self.is_pointer(then) and self.is_integer(other):
            return then
        if self.is_pointer(other) and self.is_integer(then):
            return other
        return None

    # -- lvalues -----------------------------------------------------------------------------------------------
    def lvalue_kind(self, e):
        """"var" / "member" / "deref" / "literal" (an lvalue: which kind) / "rvalue" / None (not known)."""
        kind = e.get("type")
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                return None
            data = self.nodes[target]
            if data.get("role") == "enumerator":
                return "rvalue"
            if data.get("kind") in ("Var", "Func"):
                return "var"
            return None
        if kind == "UnaryExpression":
            op = e["operator"]
            if op == "*":
                return "deref"
            if op == "__extension__":
                return self.lvalue_kind(e["operand"])
            if op in ("__real__", "__imag__"):
                return "rvalue" if self.lvalue_kind(e["operand"]) == "rvalue" else None
            return "rvalue"
        if kind == "SubscriptExpression":
            if self.vecish(unqual(self.value_ft(e["base"]))):
                return self.lvalue_kind(e["base"])
            return "deref"
        if kind == "MemberExpression":
            if self.vector_duplicates(e):
                return "rvalue"
            if e["operator"] == "->":
                return "member"
            inner = self.lvalue_kind(e["base"])
            return None if inner is None else "member" if inner != "rvalue" else "rvalue"
        if kind in ("CompoundLiteral", "StringLiteral"):
            return "literal"
        if kind == "CallExpression" and isinstance(e.get("callee"), dict) \
                and e["callee"].get("name") == "__builtin_choose_expr":
            if len(e.get("arguments") or ()) != 3:
                return None
            return self.asm_lvalue(e)[0]            # (the expression chosen, an lvalue if it is one)
        if kind == "BuiltinExpression":
            return "rvalue"
        if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression", "ConditionalExpression",
                    "CastExpression", "NumericLiteral", "CharacterLiteral", "CallExpression"):
            return "rvalue"
        return None

    def const_member(self, t, depth=0):
        """The name of a const-qualified member of struct/union type ``t`` (also in a nested one), or None."""
        if not self.is_record(t) or depth > 16:
            return None
        for name, field in self.fields.get(t[1], ()):
            ft = self.var_ft.get(field)
            if ft is None:
                continue
            if "const" in quals_of(ft):
                return name
            if self.is_record(ft):
                found = self.const_member(ft, depth + 1)
                if found:
                    return found
            if ft[0] == "a":
                element = ft[1]
                while element is not None and element[0] == "a":
                    element = element[1]
                found = self.const_member(element, depth + 1)
                if found:
                    return found
        return None

    def asm_lvalue(self, e):
        """lvalue_kind through what Clang's isLValue sees through: the selected `_Generic` association and
        `__builtin_choose_expr` arm, `__real__` / `__imag__` (an lvalue of a complex lvalue only)."""
        for _ in range(100):
            kind = e.get("type")
            if kind == "GenericSelection":
                selected = self.generic_selected(e)
                if selected is None:
                    return None, e
                e = e["associations"][selected]["expression"]
                continue
            if kind == "CallExpression" and isinstance(e.get("callee"), dict) and \
                    e["callee"].get("name") == "__builtin_choose_expr" and len(e.get("arguments") or ()) == 3:
                chosen = self.constant(e["arguments"][0])
                if not isinstance(chosen, int):
                    return None, e
                e = e["arguments"][1 if chosen else 2]
                continue
            if kind == "UnaryExpression" and e.get("operator") in ("__real__", "__imag__"):
                t = self.expr_ft(e["operand"])
                if t is None:
                    return None, e
                if not self.is_complex(t):
                    return "rvalue", e
                inner, _ = self.asm_lvalue(e["operand"])
                return inner, e
            return self.lvalue_kind(e), e
        return None, e

    def asm_operand_start(self, e):
        """Where an asm operand's expression begins (Clang's getBeginLoc): its own parentheses inside the
        operand's `( )` included."""
        start, end = self.start_of(e), self.end_of(e)
        if start is None or end is None:
            return start
        levels = [start]
        while True:
            before = start - 1
            while before >= 0 and self.source[before].isspace():
                before -= 1
            after = end
            while after < len(self.source) and self.source[after].isspace():
                after += 1
            if before >= 0 and self.source[before] == "(" and after < len(self.source) and self.source[after] == ")":
                start, end = before, after + 1
                levels.append(start)
            else:
                break
        return levels[-2] if len(levels) > 1 else levels[-1]

    def check_asm(self, s):
        """Sema::ActOnGCCAsmStmt, when the `)` is read, in its order (spec 12.22.21): the outputs one by one (the
        constraint, then the expression), the inputs one by one, the clobbers, the template (GCCAsmStmt::
        AnalyzeAsmString), the number of alternatives and the tied operands, the names used twice.  The first error
        ends it."""
        spots = self.positions.get(("asm", id(s)))
        if not self.check_on or spots is None:
            return
        from orionparser.languages.c.pipeline import (_asm_template_problem, _constraint_text, _input_constraint,
                                                      _literal_chars, _output_constraint)
        place = {"type": "GNUAsmStatement"}         # (the statement without its `;`; its labels are used, not checked)
        self.keep(place, self.start_of(s), min(spots["labels"], default=spots["end"]))
        self.about(place)
        if spots["missing"] is not None:
            self.type_reject(spots["missing"], "expected ':'")
            return
        outputs, inputs, labels = s.get("outputs") or [], s.get("inputs") or [], s.get("labels") or []
        operands = outputs + inputs
        infos = []
        for operand, (at, _) in zip(outputs, spots["operands"]):
            constraint = _constraint_text(operand["constraint"])
            info = _output_constraint(constraint)
            if info is None:
                self.type_reject(at, f"invalid output constraint '{constraint}' in asm")
                return
            infos.append(info)
            if self.check_asm_output(operand["expression"], constraint):
                return
        names = [o["name"] for o in outputs]
        ties = []
        for operand, (at, _) in zip(inputs, spots["operands"][len(outputs):]):
            constraint = _constraint_text(operand["constraint"])
            tied = _input_constraint(constraint, infos, names)
            if tied is False:
                self.type_reject(at, f"invalid input constraint '{constraint}' in asm")
                return
            ties.append(tied)
            if self.check_asm_input(operand["expression"], constraint, infos[tied] if tied is not None else None):
                return
        for clobber, at in zip(s.get("clobbers") or (), spots["clobbers"]):
            # (isValidClobber: _valid_clobber, for x86-64, ARM and AArch64)
            name = _constraint_text(clobber)
            if not name or not _valid_clobber(name):
                self.type_reject(at, f"unknown register name '{name}' in asm")
                return
        mentioned = ()
        if not s.get("basic", True):
            count = len(operands) + len(labels) + sum(1 for info in infos if info["readwrite"])
            chars, offsets = _literal_chars(s["template"], spots["template"])
            known = {o["name"] for o in operands if o["name"] is not None} | set(labels)
            problem = _asm_template_problem(chars, count, known)
            if problem is not None:
                self.type_reject(offsets[min(problem[1], len(offsets) - 1)] if offsets else self.start_of(s),
                                 problem[0])
                return
            mentioned = self.asm_mentioned(chars, [o["name"] for o in operands], infos)
        if self.check_asm_ties(outputs, inputs, infos, ties, mentioned):
            return
        found = [(o["name"], self.asm_operand_start(o["expression"])) for o in operands if o["name"] is not None]
        found += list(zip(labels, spots["labels"]))
        found.sort(key=lambda pair: pair[0])
        for (earlier, _), (name, at) in zip(found, found[1:]):
            if earlier == name:
                self.type_reject(at, f'duplicate use of asm operand name "{name}"')
                return

    @staticmethod
    def asm_mentioned(template, names, infos):
        """The operands (outputs, then inputs) the template refers to; `+` outputs count once more after them."""
        out = set()
        for m in re.finditer(r"%(?:[%={}]|[A-Za-z]?(?:(\d+)|\[([^\]]*)\]))", template):
            if m[1]:
                index = int(m[1])
                # (the inputs follow the outputs; the read half of a `+` output is numbered after the inputs)
                out.add(index)
            elif m[2] and m[2] in names:
                out.add(names.index(m[2]))
        return out

    def check_asm_output(self, e, constraint):
        """An output expression: no bit-field with a memory constraint, a modifiable lvalue; True if reported."""
        at = self.asm_operand_start(e)
        inside = e
        while inside.get("type") == "UnaryExpression" and inside.get("operator") == "__extension__":
            inside = inside["operand"]
        if inside.get("type") == "CastExpression" and self.lvalue_kind(inside["operand"]) not in (None, "rvalue") \
                and not self.void_t(self.type_name_ft(inside["target"]) or ("?",)):
            # (MLV_LValueCast, at IgnoreParenNoopCasts: past a cast that changes nothing of the lvalue — the same
            # type, or integers or pointers of one size)
            operand = inside["operand"]
            same = self.type_name_ft(inside["target"]), self.expr_ft(operand)
            noop = self.noop_cast(inside) or None not in same and unqual(same[0]) == unqual(same[1])
            at = self.start_of(operand if noop else inside)
            self.type_reject(at, "invalid use of a cast in a inline asm context requiring an lvalue: remove the cast or "
                                 "build with -fheinous-gnu-extensions")
            return True
        from orionparser.languages.c.pipeline import _lvalue_shape
        kind, inner = self.asm_lvalue(e)
        if kind == "rvalue" or kind is None and not _lvalue_shape(e):
            self.type_reject(at, "invalid lvalue in asm output")
            return True
        if kind is None:
            return False
        if self.memory_constraint(constraint) and self.is_bitfield(inner):
            self.type_reject(at, f"reference to a bit-field in asm input with a memory constraint '{constraint}'")
            return True
        t = self.expr_ft(inner)
        if t is None:
            return False
        if t[0] == "f" or "const" in quals_of(t) or (t[0] != "a" and self.const_member(t) is not None):
            self.type_reject(at, "invalid lvalue in asm output")
            return True
        if self.void_t(t) or t[0] in ("s", "e") and self.incomplete(t):
            self.type_reject(at, f"dereference of pointer to incomplete type {self.show(unqual(t))}")
            return True
        return False

    def check_asm_input(self, e, constraint, tied):
        """An input expression: an lvalue for a memory-only constraint, an immediate in the constraint's range, not
        void in a register, a complete type; ``tied``: the output it is tied to.  True if reported."""
        memory = self.memory_constraint(constraint) or bool(tied and tied["memory"])
        register = tied["register"] if tied else self.register_constraint(constraint)
        at = self.asm_operand_start(e)
        kind = inner = None
        if self.memory_constraint(constraint) or tied and memory and not register:
            kind, inner = self.asm_lvalue(e)
            if kind not in (None, "rvalue") and self.is_bitfield(inner):
                # (Clang's err_asm_non_addr_value_in_memory_constraint says "output" for an input, "input" for an
                # output)
                self.type_reject(at, f"reference to a bit-field in asm output with a memory constraint "
                                     f"'{constraint}'")
                return True
            t = self.expr_ft(e)
            if t is not None and (self.void_t(t) and not quals_of(t) or t[0] == "f"):
                kind = "rvalue"         # (C: an expression of type void is no lvalue, `*vp`; nor a function)
            if kind == "rvalue" and not register:
                if e.get("type") == "CastExpression" and self.noop_cast(e) \
                        and self.lvalue_kind(e["operand"]) not in (None, "rvalue"):
                    self.type_reject(self.start_of(e["operand"]),
                                     "invalid use of a cast in a inline asm context requiring an lvalue: remove the "
                                     "cast or build with -fheinous-gnu-extensions")
                else:
                    self.type_reject(at, f"invalid lvalue in asm input for constraint '{constraint}'")
                return True
        if self.check_asm_immediate(constraint, e):
            return True
        if memory and not register:
            whole = self.expr_ft(self.without_parens(e))        # (in memory: an array does not decay)
            if whole is not None and whole[0] == "a" and whole[2] is None:
                self.type_reject(at, f"dereference of pointer to incomplete type {self.show(unqual(whole))}")
                return True
        t = self.value_ft(e)
        if t is None:
            return False
        if self.void_t(t):
            from orionparser.languages.c.pipeline import _constraint_kinds
            if "register" in _constraint_kinds(constraint)[0]:
                self.type_reject(at, f"invalid type {self.show(unqual(t))} in asm input for constraint "
                                     f"'{constraint}'")
                return True
            if memory:
                return False
            self.type_reject(at, f"dereference of pointer to incomplete type {self.show(unqual(t))}")
            return True
        if t[0] in ("s", "e") and self.incomplete(t):
            self.type_reject(at, f"dereference of pointer to incomplete type {self.show(unqual(t))}")
            return True
        return False

    def check_asm_ties(self, outputs, inputs, infos, ties, mentioned):
        """The number of alternatives of every operand, one input for each tied output, and the types of a tied
        pair: the same, or of one domain (integers and pointers, real floating types) and one size, or the
        smaller one not named in the template of a register output.  True if reported."""
        from orionparser.languages.c.pipeline import _constraint_text
        alternatives, matched = None, set()
        for index, operand in enumerate(outputs + inputs):
            count = _constraint_text(operand["constraint"]).count(",") + 1
            at = self.asm_operand_start(operand["expression"])
            if alternatives is None:
                alternatives = count
            elif count != alternatives:
                self.type_reject(at, f"asm constraint has an unexpected number of alternatives: {alternatives} vs "
                                     f"{count}")
                return True
            tied = ties[index - len(outputs)] if index >= len(outputs) else None
            if tied is None:
                continue
            if tied in matched:
                self.type_reject(at, f"more than one input constraint matches the same output '{tied}'")
                return True
            matched.add(tied)
            given, wanted = self.value_ft(operand["expression"]), self.expr_ft(outputs[tied]["expression"])
            if given is None or wanted is None or self.compatible(unqual(given), unqual(wanted)) is not False:
                continue
            sizes = [self.ft_layout(t) for t in (given, wanted)]
            if None in sizes:
                continue
            sizes = [size[0] for size in sizes]
            domains = ["int" if self.is_integer(t) or t[0] == "p" else "float" if self.is_real_floating(t) else "other"
                       for t in (given, wanted)]
            if sizes[0] == sizes[1] and domains[0] == domains[1] != "other":
                continue
            smaller = index in mentioned and sizes[0] < sizes[1] or tied in mentioned and sizes[1] < sizes[0]
            if not smaller and domains[0] != "other" and infos[tied]["register"]:
                continue
            if domains == ["int", "int"] and index not in mentioned \
                    and self.evaluator.fold(operand["expression"])[0] is not None:
                continue
            self.type_reject(at, f"unsupported inline asm: input with type {self.show(given)} matching output with "
                                 f"type {self.show(wanted)}")
            return True
        return False

    def noop_cast(self, e):
        """Clang's IgnoreParenNoopCasts step: the cast keeps the bits — integers or pointers of one size, or
        only qualifiers added."""
        dst = unqual(self.type_name_ft(e["target"]))
        src = self.value_ft(e["operand"])
        if dst is None or src is None:
            return False

        def bits(t):
            if self.is_pointer(t):
                return self.int_bits("long")
            name = self.integer_name(t)
            return self.int_bits(name) if name is not None and name != "_Bool" else None
        return bits(dst) is not None and bits(dst) == bits(src)

    @staticmethod
    def memory_constraint(constraint):
        """The constraint allows memory (Clang's ConstraintInfo::allowsMemory: m o V < > g X, the target's own)."""
        from orionparser.languages.c.pipeline import _constraint_kinds
        return "memory" in _constraint_kinds(constraint)[0]

    @staticmethod
    def register_constraint(constraint):
        """The constraint also allows a register (then an input need not be an lvalue; an immediate is not enough: `"im"`
        wants one as `"m"` does, spec 12.22.24 L6)."""
        from orionparser.languages.c.pipeline import _constraint_kinds
        return "register" in _constraint_kinds(constraint)[0]

    def check_asm_immediate(self, constraint, e):
        """An operand that is an integer constant, for a constraint that takes only certain immediates and neither a
        register nor memory: "value '64' out of range for constraint 'I'"; spec 12.22.17.  True if reported."""
        from orionparser.languages.c.pipeline import _constraint_kinds
        kinds, taken = _constraint_kinds(constraint)
        if taken is None or kinds != {"other"}:
            return False
        value = self.evaluator.fold_int(e)
        if value is None or (taken[0] <= value <= taken[1] if len(taken) == 2 else value in taken):
            return False
        self.type_reject(self.asm_operand_start(e), f"value '{value}' out of range for constraint '{constraint}'")
        return True

    def is_bitfield(self, e):
        if not isinstance(e, dict) or e.get("type") != "MemberExpression":
            return False
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        else:
            record = self.expr_ft(e["base"])
        if not self.is_record(record):
            return False
        field = self.find_field(record[1], e["member"])
        return field is not None and field in self.bitfield_vars

    def check_modifiable(self, target, offset, increment=None):
        """C17 6.5.16p2 / 6.5.2.4p1: the left operand of an assignment (``increment``: of ++ / --) is a modifiable
        lvalue (Clang's CheckForModifiableLvalue, at the operator).  True if an error was reported."""
        kind = self.lvalue_kind(target)
        if target.get("type") == "Identifier" and target["name"] in ("__func__", "__FUNCTION__", "__PRETTY_FUNCTION__") \
                and self.lookup(target["name"]) is None:
            self.type_reject(offset, "read-only variable is not assignable")       # (a PredefinedExpr; audit9 Zg)
            return True
        if kind is None:
            return False
        if self.vector_duplicates(target):
            self.type_reject(offset, "vector is not assignable (contains duplicate components)")
            return True
        if kind == "rvalue":
            inner = target["operand"] if target.get("type") == "CastExpression" else {}
            if inner and self.lvalue_kind(inner) != "rvalue" and inner.get("type") != "GNUStatementExpression" \
                    and (self.expr_ft(inner) or ("?",))[0] != "f":
                # (Clang's MLV_LValueCast: GCC's lvalue casts are not supported; at the cast)
                self.type_reject(self.start_of(target),
                                 "assignment to cast is illegal, lvalue casts are not supported")
                return True
            self.type_reject(offset, "expression is not assignable")
            return True
        t = self.expr_ft(target)
        if t is None:
            return False
        if t[0] == "f":
            self.type_reject(offset, f"non-object type '{self.spell(t)}' is not assignable")
            return True
        if t[0] == "a":
            self.type_reject(offset, f"array type '{self.spell(t)}' is not assignable")
            return True
        if self.void_t(t) and increment is None:
            self.type_reject(offset, "incomplete type 'void' is not assignable")
            return True
        if t[0] == "s" and self.incomplete(t):
            self.type_reject(offset, f"incomplete type {self.show(unqual(t))} is not assignable")
            return True
        name = self.target_name(target)
        if "const" in quals_of(t):
            if kind == "var" and name:
                self.type_reject(offset, f"cannot assign to variable '{name}' with const-qualified type "
                                         f"'{self.spell(t)}'")
            elif kind == "member" and self.const_written_on_member(target):
                self.type_reject(offset, f"cannot assign to non-static data member '{target['member']}' with "
                                         f"const-qualified type '{self.spell(t)}'")
            else:
                self.type_reject(offset, "read-only variable is not assignable")
            return True
        member = self.const_member(t)
        if member is not None and increment is None:
            self.type_reject(offset, f"cannot assign to variable '{name or '?'}' with const-qualified data member "
                                     f"'{member}'")
            return True
        return False

    def const_written_on_member(self, e):
        if e.get("type") != "MemberExpression":     # (an element of a vector member: `x.xy[1]`)
            return False
        record = self.expr_ft(e["base"]) if e["operator"] == "." else None
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        if not self.is_record(record):
            return True
        field = self.find_field(record[1], e["member"])
        return field is not None and "const" in quals_of(self.var_ft.get(field))

    def target_name(self, e):
        while e.get("type") == "MemberExpression" and e["operator"] == ".":
            e = e["base"]
        return e.get("name") if e.get("type") == "Identifier" else None

    # -- conversions as if by assignment (C17 6.5.16.1, Clang's CheckAssignmentConstraints) ---------------------
    _ACTIONS = {"assign": ("assigning to {d} from {s}", "assigning to {d} from incompatible type {s}"),
                "pass": ("passing {s} to parameter of type {d}", "passing {s} to parameter of incompatible type {d}"),
                "return": ("returning {s} from a function with result type {d}",
                           "returning {s} from a function with incompatible result type {d}"),
                "init": ("initializing {d} with an expression of type {s}",
                         "initializing {d} with an expression of incompatible type {s}")}

    def check_conversion(self, dst, value, offset, action, warn=True):
        """The value of expression ``value`` converted to type ``dst`` as by assignment; the diagnostic at
        ``offset``.  True if an error was reported."""
        if not self.check_on or dst is None or value is None or offset is None:
            return False
        src = self.value_ft(value)
        dst = unqual(dst)
        if src is not None and self.is_record(src) and self.is_record(dst) and src[1] == dst[1] \
                and self.check_value_complete(value):
            return True
        complex_src, complex_dst = self.is_complex(src), self.is_complex(dst)
        if (complex_src and (self.is_pointer(dst) or self.is_record(dst))) or \
                 (complex_dst and (self.is_pointer(src) or self.is_record(src))):
            names = dict(d=f"'{self.spell(dst)}'", s=f"'{self.spell(src)}'")
            self.type_reject(offset, self._ACTIONS[action][1].format(**names))
            return True
        if (self.vecish(src) or self.vecish(dst)) and self.vk(src) and self.vk(dst) \
                and not self.void_t(src) and not self.void_t(dst):
            written = self.expr_ft(value)
            if not (written is not None and written[0] in ("a", "f")):
                self.vector_conversion(dst, src, value, offset, action, warn)
                return True
        if action == "pass" and src is not None and self.void_t(src) and self.known_kind(dst) \
                and not self.void_t(dst):
            # (`f((void)0)`; the void operand of the other conversions is c_checks')
            self.type_reject(offset, self._ACTIONS[action][1].format(d=f"'{self.spell(dst)}'",
                                                                     s=f"'{self.spell(unqual(src))}'"))
            return True
        if src is None or not self.known_kind(src) or not self.known_kind(dst) or self.void_t(src) \
                or self.void_t(dst):
            return False
        plain, incompatible = self._ACTIONS[action]
        written = self.expr_ft(value)
        # (Clang names an array or function operand by its own type, before the decay: 'unsigned int[4]')
        shown = written if written is not None and written[0] in ("a", "f") else src
        names = dict(d=f"'{self.spell(dst)}'", s=f"'{self.spell(shown)}'")
        if self.is_arithmetic(dst):
            if self.is_arithmetic(src):
                return False
            if self.is_pointer(src):
                if dst[0] == "b" and dst[1] == "_Bool":
                    return False
                if self.is_integer(dst):
                    self.type_reject(offset, "incompatible pointer to integer conversion " + plain.format(**names),
                                     "default")
                    return True
            self.type_reject(offset, incompatible.format(**names))
            return True
        if self.is_pointer(dst):
            if self.is_pointer(src):
                if self.null_constant(value):
                    return False
                return self.check_pointer_conversion(dst, src, offset, plain.format(**names))
            if self.is_integer(src):
                null = self.null_constant(value)
                if null is None or null:
                    return False
                self.type_reject(offset, "incompatible integer to pointer conversion " + plain.format(**names),
                                 "default")
                return True
            self.type_reject(offset, incompatible.format(**names))
            return True
        if self.is_record(dst):
            if action == "pass" and self.nodes[dst[1]].get("category") == "union":
                return False        # (a GNU transparent union parameter takes its members' types)
            if self.is_record(src) and src[1] == dst[1]:
                return False
            self.type_reject(offset, incompatible.format(**names))
            return True
        return False

    def check_pointer_conversion(self, dst, src, offset, what):
        """Clang's checkPointerTypesForAssignment (C)."""
        lp, rp = dst[1], src[1]
        if lp is None or rp is None:
            return False
        # (`_Atomic` is part of the pointee type in Clang, not one of its qualifiers: `_Atomic(T) *` to
        # `volatile void *` keeps every qualifier — audit8 R10)
        lq, rq = quals_of(lp) - {"_Atomic"}, quals_of(rp) - {"_Atomic"}
        discards = not (rq <= lq)
        if self.void_t(lp) or self.void_t(rp):
            other = rp if self.void_t(lp) else lp
            if other[0] == "f":
                self.type_reject(offset, f"{what} converts between void pointer and function pointer", "pedantic")
                return True
            if discards:
                self.type_reject(offset, f"{what} discards qualifiers", "ext")
                return True
            return False
        # (Clang's checkPointerTypesForAssignment compares the pointees without their qualifiers, an array's
        # element's included: ASTContext::getUnqualifiedArrayType — `int (*)[3]` to `const int (*)[3]` is fine)
        same = self.compatible(strip_cvr(lp), strip_cvr(rp), quals=lp[0] == "a" or rp[0] == "a")
        if same is None:
            return False
        if not same:
            lt, rt = self.sign_free(lp), self.sign_free(rp)
            if lt is not None and lt == rt and not atomic_of(lp) and not atomic_of(rp):
                if discards:
                    self.type_reject(offset, f"{what} discards qualifiers", "ext")
                else:
                    plain = (lp[0] == "b" and lp[1] == "char") != (rp[0] == "b" and rp[1] == "char")
                    how = "where one is of the unique plain 'char' type and the other is not" if plain                         else "with different sign"
                    self.type_reject(offset, f"{what} converts between pointers to integer types {how}", "ext")
                return True
            if lp[0] == "p" and rp[0] == "p":
                a, b = lp, rp
                while a is not None and b is not None and a[0] == "p" and b[0] == "p":
                    a, b = a[1], b[1]
                if a is not None and b is not None and strip_cvr(a) == strip_cvr(b) and a[0] != "f":
                    self.type_reject(offset, f"{what} discards qualifiers in nested pointer types", "ext")
                    return True
            if lp[0] == "f" and rp[0] == "f":
                self.type_reject(offset, f"incompatible function pointer types {what}", "default")
                return True
            self.type_reject(offset, f"incompatible pointer types {what}", "ext")
            return True
        if discards:
            self.type_reject(offset, f"{what} discards qualifiers", "ext")
            return True
        if self.drops_noreturn(lp, rp):
            # (Clang's checkPointerTypesForAssignment: Sema::IsFunctionConversion from the target's pointee to the
            # value's — a noreturn function type wanted, an otherwise identical one given — is an
            # IncompatibleFunctionPointer)
            self.type_reject(offset, f"incompatible function pointer types {what}", "default")
            return True
        return False

    @staticmethod
    def drops_noreturn(lp, rp):
        """Clang's Sema::IsFunctionConversion(lp, rp) in C: ``lp`` and ``rp`` (or the pointees of both, one
        pointer level) are function types of one class (both with or both without a prototype), ``lp`` noreturn
        and ``rp`` not, and ``lp`` without noreturn is ``rp`` itself (canonical types; False when a part is not
        known)."""
        if lp is None or rp is None:
            return False
        if lp[0] == "p" and rp[0] == "p":
            lp, rp = lp[1], rp[1]
            if lp is None or rp is None:
                return False
        if lp[0] != "f" or rp[0] != "f" or not fn_noreturn(lp) or fn_noreturn(rp):
            return False
        if (lp[2] is None) != (rp[2] is None):
            return False

        def known(t):
            if t is None:
                return False
            if t[0] in ("p", "a"):
                return known(t[1])
            if t[0] == "f":
                return known(t[1]) and (t[2] is None or all(known(x) for x in t[2])) and \
                    (t[4] is None or all(known(x) for x in t[4]))
            return True
        return known(lp) and known(rp) and set_noreturn(lp, False) == rp

    def sign_free(self, t):
        """The pointee type with the sign taken away when it is an integer type (Clang: plain char as unsigned
        char), for the -Wpointer-sign test; None otherwise."""
        if t is not None and t[0] == "b" and isinstance(t[1], str) and t[1].startswith("__attribute__"):
            # (a vector: hasSignedIntegerRepresentation, ASTContext::getCorrespondingUnsignedType — the vector of
            # the unsigned elements; only the elements' sign tells it from the other: audit9 V S1)
            shape = vector_shape(t[1])
            if shape is None or shape[0] in ("_Bool", "float", "double", "long double", "__bf16", "_Float16", "__fp16",
                                              "__float128"):
                return None
            element, count = shape
            if element == "char" and not self.evaluator.char_signed:
                unsigned = element
            elif element in ("char", "signed char"):
                unsigned = "unsigned char"
            else:
                unsigned = _UNSIGNED_OF.get(element, element)
            kind = "gcc" if "__vector_size__" in t[1] else "ext" if "ext_vector_type" in t[1] else \
                "neon" if "neon_vector_type" in t[1] else "neonpoly"
            if kind == "ext" and unsigned != element:
                kind = "gcc"                # (getVectorType makes a plain vector: an ext_vector_type is not what it returns)
            return vector_name(unsigned, count, kind)
        name = self.integer_name(t)
        if name is None or name == "_Bool":
            return None
        if t[0] == "e" and name not in _UNSIGNED_OF and not (name == "char" and self.evaluator.char_signed):
            return None                     # (an enum of unsigned elements is no type with a signed representation)
        if name in ("char", "signed char"):
            return "unsigned char"
        return _UNSIGNED_OF.get(name, name)

    # -- places ------------------------------------------------------------------------------------------------
    def next_op(self, offset, op):
        """The offset of operator ``op`` after ``offset``, closing parentheses, attributes and spaces skipped, or None."""
        if offset is None:
            return None
        at = offset
        while at < len(self.source):
            if self.source[at].isspace() or self.source[at] == ")":
                at += 1
            elif self.source.startswith("__attribute", at) or at in getattr(self, "c23_attribute_ends", ()):
                at = self.attribute_end(at)     # (`(* __attribute__((x)))[2]`)
            else:
                break
        return at if self.source.startswith(op, at) else None

    def op_after(self, e, op):
        return self.next_op(self.end_of(e), op)

    def unary_op_at(self, e, op):
        if e.get("prefix", True):
            return self.start_of(e)
        return self.op_after(e["operand"], op)

    def show(self, t):
        return f"'{self.spell(t)}'"

    def vector_operands_known(self, left, right):
        """The checks of a vector operator may judge ``left`` and ``right``: also a complex number and an ext_vector_type
        (with a GNU vector of its size it is no error: the lax conversion)."""
        return all(self.vk(t) for t in (left, right)) or any(
            self.is_complex(a) and (self.vinfo(unqual(b)) or ("",))[0] == "ext" for a, b in ((left, right), (right, left)))

    # -- operators ---------------------------------------------------------------------------------------------
    def check_binary_types(self, e):
        """C17 6.5.5-6.5.14: the operand types of a binary operator (Clang's Check*Operands)."""
        self.about(e)
        if not self.check_on:
            return
        op = e["operator"]
        left, right = self.value_ft(e["left"]), self.value_ft(e["right"])
        if self.vecish(left) or self.vecish(right):
            if self.vector_operands_known(left, right):
                self.vector_binary(op, left, right, e["left"], e["right"], self.op_after(e["left"], op))
            return
        if not (self.known_kind(left) and self.known_kind(right)):
            return
        at = self.op_after(e["left"], op)
        if self.incomplete_arithmetic(op, left, right, at):
            return
        self.operand_types(op, left, right, at, e["left"], e["right"])

    def operand_types(self, op, left, right, at, left_e, right_e, compound=False):
        """True if an error was reported."""
        invalid = f"invalid operands to binary expression ({self.show(left)} and {self.show(right)})"
        integer = self.is_integer(left) and self.is_integer(right)
        arithmetic = self.is_arithmetic(left) and self.is_arithmetic(right)
        if (self.void_t(left) or self.void_t(right)) and compound:
            return False                    # (the void checks of c_checks)
        if op in ("*", "/"):
            ok = arithmetic
        elif op == "%" or op in ("<<", ">>", "&", "^", "|"):
            ok = integer
        elif op == "+":
            ok = arithmetic or (self.is_pointer(left) and self.is_integer(right)) or \
                (not compound and self.is_integer(left) and self.is_pointer(right))
        elif op == "-":
            if self.is_pointer(left) and self.is_pointer(right) and not compound:
                same = self.compatible(strip_cvr(left[1]), strip_cvr(right[1]), quals=False) \
                    if left[1] is not None and right[1] is not None else None
                if same is False:
                    self.type_reject(at, f"{self.show(left)} and {self.show(right)} are not pointers to compatible "
                                         f"types")
                    return True
                return False
            ok = arithmetic or (self.is_pointer(left) and self.is_integer(right))
        elif op in ("<", ">", "<=", ">=", "==", "!=") and (self.void_t(left) or self.void_t(right)):
            ok = False
        elif op in ("<", ">", "<=", ">=", "==", "!="):
            return self.comparison_types(op, left, right, at, left_e, right_e, invalid)
        elif op in ("&&", "||"):
            ok = self.is_scalar(left) and self.is_scalar(right)
        else:
            return False
        if not ok:
            self.type_reject(at, invalid)
            return True
        return False

    def incomplete_arithmetic(self, op, left, right, at):
        """`p + n`, `p - q`, `p++` with `p` a pointer to an incomplete struct / union (an error, not GNU's void)."""
        if op not in ("+", "-"):
            return False
        for side in (left, right):
            if self.is_pointer(side) and self.sizeless_t(side[1]):
                other = right if side is left else left
                if self.is_integer(other) or self.is_pointer(other):
                    self.type_reject(at, f"arithmetic on a pointer to sizeless type {self.show(unqual(side[1]))}")
                    return True
            if self.is_pointer(side) and side[1] is not None and side[1][0] == "s" and self.incomplete(side[1]):
                other = right if side is left else left
                if self.is_integer(other) or self.is_pointer(other):
                    self.type_reject(at, f"arithmetic on a pointer to an incomplete type {self.show(unqual(side[1]))}")
                    return True
        return False

    def check_value_complete(self, e, at=None):
        """An lvalue of incomplete struct / union type used for its value (Clang's DefaultLvalueConversion:
        "incomplete type … where a complete type is required", at the expression).  True if reported."""
        if not self.check_on or not isinstance(e, dict):
            return False
        t = self.expr_ft(e)
        if t is None or t[0] != "s" or not self.incomplete(t) or self.lvalue_kind(e) in (None, "rvalue", "literal"):
            return False
        self.type_reject(self.expression_place(e) if at is None else at,
                         f"incomplete type {self.show(unqual(t))} where a complete type is required")
        return True

    def check_comma_operands(self, e):
        """CheckCommaOperands: the left operand is ignored (IgnoredValueConversions: at it, its parentheses included), the
        value of the right one has a complete type (at the `,`; at the `(` of a cast's operand, whose list is read as a
        whole: `(int)(1, *qp)`)."""
        self.about(e)
        at = self.comma_places.get(id(e))
        if not self.check_value_complete(e["left"], self.written_start(e["left"])):
            self.check_value_complete(e["right"], self.op_after(e["left"], ",") if at is None else at)

    def comparison_types(self, op, left, right, at, left_e, right_e, invalid):
        if self.is_arithmetic(left) and self.is_arithmetic(right):
            return False
        both = f"({self.show(left)} and {self.show(right)})"
        equality = op in ("==", "!=")
        if self.is_pointer(left) and self.is_pointer(right):
            lp, rp = left[1], right[1]
            if lp is None or rp is None:
                return False
            if not equality and lp[0] == "f" and rp[0] == "f":
                # (Sema::CheckCompareOperands looks at this first, whatever the function types)
                self.type_reject(at, f"ordered comparison of function pointers {both}", "ext")
                return True
            if self.compatible(strip_cvr(lp), strip_cvr(rp), quals=False) is not False:
                return False
            if equality and (self.void_t(lp) or self.void_t(rp)):
                # (C17 6.5.9p2: a pointer to an object type against `void *`, or a null pointer constant)
                if "f" not in (lp[0], rp[0]) or self.null_constant(left_e) is not False or \
                        self.null_constant(right_e) is not False:
                    return False
                self.type_reject(at, f"equality comparison between function pointer and void pointer {both}",
                                 "pedantic")
                return True
            self.type_reject(at, f"comparison of distinct pointer types {both}", "ext")
            return True
        if (self.is_pointer(left) and self.is_integer(right)) or (self.is_integer(left) and self.is_pointer(right)):
            number = right_e if self.is_integer(right) else left_e
            null = self.null_constant(number)
            if null is None:
                return False
            if null:
                if not equality:
                    self.type_reject(at, f"ordered comparison between pointer and zero {both} is an extension",
                                     "pedantic")
                    return True
                return False
            self.type_reject(at, f"{'' if equality else 'ordered '}comparison between pointer and integer {both}",
                             "ext")
            return True
        self.type_reject(at, invalid)
        return True

    def check_assignment_types(self, e):
        """C17 6.5.16: `=` — a modifiable lvalue, then the conversion; `op=` — the operands, then the lvalue."""
        self.about(e)
        if not self.check_on:
            return
        op = e["operator"]
        at = self.op_after(e["left"], op)
        if op == "=":
            if self.check_modifiable(e["left"], at):
                return
            target = self.expr_ft(e["left"])
            if target is not None and target[0] not in ("a", "f"):
                if self.check_conversion(target, e["right"], at, "assign"):
                    return
            field = self.member_bitfield(e["left"]) if self.diag_pragmas else None
            if field is not None:
                self.check_bitfield_constant(field, e["right"], at)
            return
        left, right = self.value_ft(e["left"]), self.value_ft(e["right"])
        if self.vecish(left) or self.vecish(right):
            if self.vector_operands_known(left, right):
                result, _ = self.vector_binary(op[:-1], left, right, e["left"], e["right"], at, compound=True)
                if result is None:
                    return
                if not self.vecish(unqual(left)):
                    # (a scalar target: the vector result is assigned to it)
                    self.vector_conversion(unqual(self.expr_ft(e["left"])), unqual(result), e["right"], at, "assign")
                    return
                self.check_modifiable(e["left"], at)
            return
        if self.known_kind(left) and self.known_kind(right):
            if self.incomplete_arithmetic(op[:-1], left, right, at):
                return
            if self.operand_types(op[:-1], left, right, at, e["left"], e["right"], compound=True):
                return
        self.check_modifiable(e["left"], at)

    def check_unary_types(self, e):
        self.about(e)
        if not self.check_on:
            return
        op = e["operator"]
        operand = e["operand"]
        at = self.unary_op_at(e, op)
        if op in ("++", "--"):
            pointer = self.value_ft(operand)
            if self.is_pointer(pointer) and self.incomplete_arithmetic("+", pointer, B("int"), at):
                return
        if op in ("+", "-", "~", "!", "*", "++", "--") and \
                self.vector_unary(op, self.value_ft(operand) if op != "++" and op != "--" else self.expr_ft(operand),
                                  at):
            return
        if op in ("__real__", "__imag__"):
            t = self.expr_ft(operand)
            if t is not None and (t[0] in ("a", "f") or self.known_kind(t) or self.vecish(unqual(t))) and not self.is_arithmetic(t) \
                    and not (t[0] == "b" and "_Complex" in t[1]):       # (CheckRealImagOperand)
                self.type_reject(at, f"invalid type {self.show(t)} to {op[:6]} operator")
        elif op in ("+", "-", "~", "!"):
            t = self.value_ft(operand)
            if op == "~" and self.is_complex(t):
                self.type_reject(at, f"ISO C does not support '~' for complex conjugation of {self.show(t)}", "pedantic")
                return
            if not self.known_kind(t):
                return
            ok = self.is_arithmetic(t) if op in ("+", "-") else self.is_integer(t) if op == "~" else \
                self.is_scalar(t)
            if not ok:
                self.type_reject(at, f"invalid argument type {self.show(self.unary_conversion(t) if op == '~' else t)} "
                                     f"to unary expression")
        elif op == "*":
            t = self.value_ft(operand)
            if not self.known_kind(t) and not self.is_complex(t):
                return
            if not self.is_pointer(t):
                self.type_reject(at, f"indirection requires pointer operand ({self.show(t)} invalid)")
            elif self.void_t(t[1]) and id(e) not in self.after_amp and not self.unevaluated_operand:
                # (not in the operand of `sizeof`, `__typeof__` …: isUnevaluatedContext)
                self.type_reject(at, f"ISO C does not allow indirection on operand of type {self.show(t)}", "ext")
        elif op == "&":
            kind = self.lvalue_kind(operand)
            inner = operand
            while inner.get("type") == "UnaryExpression" and inner.get("operator") == "__extension__":
                inner = inner["operand"]
            if self.vector_element(inner):
                self.type_reject(at, "address of vector element requested")
                return
            if kind == "rvalue":
                t = self.value_ft(operand)
                if t is not None:
                    self.type_reject(at, f"cannot take the address of an rvalue of type {self.show(t)}")
                return
            if inner.get("type") == "Identifier":
                target = self.lookup(inner["name"])
                if target is not None and self.nodes[target].get("storage") == "register" \
                        and self.nodes[target].get("kind") == "Var":
                    self.type_reject(at, "address of register variable requested")
            elif inner.get("type") == "MemberExpression":
                field = self.member_field(inner)
                if field is not None and field in self.bitfield_vars:
                    self.type_reject(at, "address of bit-field requested")
        elif op in ("++", "--"):
            t = self.expr_ft(operand)
            if t is None:
                if self.complex_integer_operand(operand) == (True, 0):
                    # (the type of a GNU complex integer is not modelled: audit9 W 6)
                    self.type_reject(at, "ISO C does not support '++'/'--' on complex integer type", "pedantic")
                return
            word = "increment" if op == "++" else "decrement"
            if t[0] in ("a", "s") or self.void_t(t):
                self.type_reject(at, f"cannot {word} value of type {self.show(t)}")
                return
            if self.is_complex(t):
                self.type_reject(at, f"ISO C does not support '++'/'--' on complex integer type "
                                     f"{self.show(unqual(t))}", "pedantic")
            if not self.known_kind(t) and t[0] != "f" and not self.is_complex(t):
                return
            self.check_modifiable(operand, at, increment=True)

    def check_register_array(self, e, target):
        """An array declared `register` that decays to a pointer (written as the identifier itself, not in
        parentheses): Clang's "address of register variable requested", at the identifier."""
        self.about(e)
        data = self.nodes[target]
        if not self.check_on or data.get("kind") != "Var" or data.get("storage") != "register" \
                 or id(e) in self.no_decay:
            return
        t = self.var_ft.get(target)
        if t is None or t[0] != "a" or self.wrapped(e, self.paren_owned.get(id(e), 0)):
            return
        self.type_reject(self.start_of(e), "address of register variable requested")

    def complex_integer_operand(self, e):
        """(``e`` is a GNU complex integer, derivation levels left): an object declared `_Complex int *p`, `_Complex
        short c[2]` … read through the declared type text (Orion folds `_Complex int` into `int`); (False, 0) when
        not known."""
        kind = e.get("type")
        if kind == "Identifier":
            target = self.lookup(e["name"])
            data = self.nodes[target] if target is not None else None
            return self.declared_complex_integer(target, data)
        if kind == "MemberExpression":
            field = self.member_field(e)
            return self.declared_complex_integer(field, self.nodes[field] if field is not None else None)
        if kind == "SubscriptExpression" or (kind == "UnaryExpression" and e.get("operator") == "*"):
            inner = self.complex_integer_operand(e["base"] if kind == "SubscriptExpression" else e["operand"])
            return (inner[0], inner[1] - 1) if inner[0] and inner[1] > 0 else (False, 0)
        return (False, 0)

    def declared_complex_integer(self, target, data):
        if data is None or data.get("kind") != "Var":
            return (False, 0)
        words = set((data.get("type") or "").replace("*", " ").replace("[", " ").replace("]", " ").split())
        if "_Complex" not in words or words & {"float", "double", "_Float16", "__float128"}:
            return (False, 0)
        levels = (data.get("pointer_depth") or 0) + len(data.get("array_dims") or ())
        return (True, levels)

    def member_field(self, e):
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        else:
            record = self.expr_ft(e["base"])
        if not self.is_record(record):
            return None
        return self.find_field(record[1], e["member"])

    def check_subscript_types(self, e):
        self.about(e)
        if not self.check_on:
            return
        base, index = self.value_ft(e["base"]), self.value_ft(e["index"])
        if not (self.vk(base) and self.vk(index)):
            return
        at = self.op_after(e["base"], "[")
        if self.vector_subscript(base, index, at):
            return
        if self.is_pointer(base):
            pointer, other = base, index
        elif self.is_pointer(index):
            pointer, other = index, base
        else:
            self.type_reject(at, "subscripted value is not an array, pointer, or vector")
            return
        if not self.is_integer(other):
            self.type_reject(at, "array subscript is not an integer")
            return
        pointee = pointer[1]
        if self.sizeless_t(pointee):
            self.type_reject(at, f"subscript of pointer to sizeless type {self.show(unqual(pointee))}")
            return
        if pointee is not None and pointee[0] == "s" and self.incomplete(pointee):
            self.type_reject(at, f"subscript of pointer to incomplete type {self.show(unqual(pointee))}")
            return
        if pointee is not None and pointee[0] == "f":
            self.type_reject(self.written_start(e["base"] if pointer is base else e["index"]),
                             f"subscript of pointer to function type {self.show(pointee)}")
        elif self.void_t(pointee):
            self.type_reject(at, "subscript of a pointer to void is a GNU extension", "pedantic")

    def check_member_types(self, e):
        """`.` / `->` (Clang's LookupMemberExpr): the operand's type, a complete struct / union, the member."""
        self.about(e)
        if not self.check_on:
            return
        op = e["operator"]
        at = self.op_after(e["base"], op)
        end = self.end_of(e)
        name_at = end - len(e["member"]) if end is not None and self.source[end - len(e["member"]):end] == \
            e["member"] else None
        # (Clang's predeclared `__NSConstantString`: struct __NSConstantString_tag { isa; flags; str; length })
        holder = self.expr_ft(e["base"]) if op == "." else self.value_ft(e["base"])
        if op == "->" and self.is_pointer(holder):
            holder = holder[1]
        if holder is not None and holder[0] == "b" and holder[1] == "__NSConstantString" and \
                (op == "." or self.is_pointer(self.value_ft(e["base"]))):
            if e["member"] not in ("isa", "flags", "str", "length"):
                self.type_reject(name_at, f"no member named '{e['member']}' in 'struct __NSConstantString_tag'")
            return
        if op == ".":
            t = self.expr_ft(e["base"])
            if self.vecish(t):
                self.vector_member(e, t, at)
                return
            if not self.known_kind(t):
                return
            if self.is_pointer(t) and self.is_record(t[1]):
                self.type_reject(at, f"member reference type {self.show(t)} is a pointer; did you mean to use "
                                     f"'->'?")
                return
            record = t
        else:
            t = self.value_ft(e["base"])
            if not self.vk(t):
                return
            if not self.is_pointer(t):
                if self.is_record(t):
                    self.type_reject(at, f"member reference type {self.show(t)} is not a pointer; did you mean to "
                                         f"use '.'?")
                else:
                    self.type_reject(name_at, f"member reference type {self.show(t)} is not a pointer")
                return
            record = t[1]
            if record is not None and self.vecish(record):
                self.vector_member(e, record, at)
                return
            if record is None or not self.known_kind(record):
                return
        if not self.is_record(record):
            self.type_reject(at, f"member reference base type {self.show(record)} is not a structure or union")
            return
        if "_Atomic" in record[2]:
            # (Clang's warn_atomic_member_access: DefaultError, not demoted by the lenient tier's flags)
            loc = self.loc_at(at, at + 1) if at is not None else None
            if loc is None or not getattr(loc, "in_system_header", False):
                self.type_reject(at, "accessing a member of an atomic structure or union is undefined behavior")
            return
        if not self.nodes[record[1]].get("is_complete"):
            self.type_reject(at, f"incomplete definition of type {self.show(unqual(record))}")
            return
        if self.find_field(record[1], e["member"]) is None and self.fields_known(record[1]):
            self.type_reject(name_at, f"no member named '{e['member']}' in {self.show(unqual(record))}")

    def fields_known(self, node, depth=0):
        """Every member of the struct / union is known (none from a type the builder could not read)."""
        return depth < 16 and all(name is not None or (self.var_ft.get(var) is not None and self.fields_known(
            self.var_ft[var][1], depth + 1) if self.is_record(self.var_ft.get(var)) else False)
            for name, var in self.fields.get(node, ()))

    def check_call_types(self, e):
        """C17 6.5.2.2: a function (pointer) is called; with a prototype, the number of arguments and their
        conversions (Clang's ConvertArgumentsForCall)."""
        self.about(e)
        if not self.check_on or self.names_unresolved(e):
            return                      # (a typo in it: a dependent call, not checked; audit9 Zc)
        if e["callee"].get("name") in self._OVERFLOW and self.lookup(e["callee"]["name"]) is None:
            self.check_overflow_types(e)
            return
        callee = self.value_ft(e["callee"])
        if not self.known_kind(callee):
            return
        open_at = self.op_after(e["callee"], "(")
        if not (self.is_pointer(callee) and callee[1] is not None and callee[1][0] == "f"):
            if self.is_pointer(callee) and callee[1] is None:
                return
            self.type_reject(open_at, f"called object type {self.show(self.expr_ft(e['callee']) or callee)} is not "
                                      f"a function or function pointer")
            return
        function = callee[1]
        params = function[2]
        arguments = e["arguments"]
        if function[1] is not None and function[1][0] in ("s", "e") and self.incomplete(function[1]):
            # (CheckCallReturnType, before the arguments are converted)
            named = self.called_function(e["callee"])
            self.type_reject(self.written_start(e["callee"], begin=True), (
                f"calling '{self.nodes[named]['name']}' with" if named is not None else "calling function with")
                + f" incomplete return type {self.show(function[1])}")
            return
        if params is None:
            # (a direct call of an old-style definition: its arguments are converted to its parameters, their
            # number is not checked — BuildResolvedCallExpr; audit9 Z)
            merged = self.knr_merged.get(self.called_function(e["callee"]))
            known = merged[2] if merged is not None else ()
            for param, argument in zip(known, arguments):
                self.check_conversion(param, argument, self.argument_start(argument, open_at), "pass")
            self.check_promoted_arguments(arguments[len(known):], open_at)
            return
        end = self.end_of(e)
        if len(arguments) < len(params):
            close_at = end - 1 if end is not None and self.source[end - 1] == ")" else None
            if function[3]:
                text = f"expected at least {len(params)}, have {len(arguments)}"
            else:
                text = f"expected {len(params)}, have {len(arguments)}"
            self.type_reject(close_at, f"too few arguments to function call, {text}")
            return
        if len(arguments) > len(params) and not function[3]:
            self.type_reject(self.argument_start(arguments[len(params)], open_at),
                             f"too many arguments to function call, expected {len(params)}, have {len(arguments)}")
            return
        for index, (param, argument) in enumerate(zip(params, arguments)):
            at = self.argument_start(argument, open_at)
            if param is None and self.void_t(self.value_ft(argument)):
                self.reject_void_argument(e["callee"], index, at)
            self.check_conversion(param, argument, at, "pass")
        self.check_promoted_arguments(arguments[len(params):], open_at)

    _OVERFLOW = frozenset({"__builtin_add_overflow", "__builtin_sub_overflow", "__builtin_mul_overflow"})

    def check_overflow_types(self, e):
        """Sema's BuiltinOverflow: three arguments, two integers and a pointer to an integer that is not const."""
        arguments, open_at, end = e["arguments"], self.op_after(e["callee"], "("), self.end_of(e)
        if len(arguments) != 3:
            few = len(arguments) < 3
            at = (end - 1 if end is not None and self.source[end - 1] == ")" else None) if few else \
                self.argument_start(arguments[3], open_at)
            self.type_reject(at, f"too {'few' if few else 'many'} arguments to function call, expected 3, have "
                                 f"{len(arguments)}")
            return
        for index, argument in enumerate(arguments):
            t = self.value_ft(argument)
            if not self.known_kind(t):
                return
            if index < 2 and not self.is_integer(t):
                self.type_reject(self.argument_start(argument, open_at), f"operand argument to overflow builtin must be "
                                                                         f"an integer type ({self.show(t)} invalid)")
                return
            if index == 2 and not (self.is_pointer(t) and (t[1] is None or self.is_integer(t[1])
                                                           and "const" not in quals_of(t[1]))):
                self.type_reject(self.argument_start(argument, open_at),
                                 f"result argument to overflow builtin must be a pointer to a non-const integer type "
                                 f"({self.show(t)} invalid)")

    def reject_void_argument(self, callee, index, at):
        """A `void` argument for a parameter whose type has a tag of the prototype's own scope (`void g(struct z *);
        g((void)0)`: the type is not known outside, but it is not void; audit9 Zg)."""
        declared = self.declared_parameters.get(self.called_function(callee)) or ()
        p = declared[index] if index < len(declared) else None
        if p is None or p.get("type") != "Parameter":
            return
        tag = next((s for s in p["specifiers"] if isinstance(s, dict) and s.get("type") in (
            "StructSpecifier", "UnionSpecifier", "EnumSpecifier")), None)
        if tag is None or not tag.get("tag"):
            return
        _, chain = self.chain(p.get("declarator"))
        shown = self.render(f"{self.nodes_keyword(tag)} {tag['tag']}", chain)
        if not chain and not tag.get("members") and not tag.get("enumerators"):
            self.type_reject(at, f"argument type '{shown}' is incomplete")
        else:
            self.type_reject(at, f"passing 'void' to parameter of incompatible type '{shown}'")

    @staticmethod
    def nodes_keyword(spec):
        return {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}[spec["type"]]

    def check_promoted_arguments(self, arguments, open_at):
        """The arguments no parameter type converts (`...`, a call without a prototype): of complete types."""
        for argument in arguments:
            t = self.expr_ft(argument)
            if t is not None and (self.void_t(t) or t[0] == "s" and self.incomplete(t)):
                self.type_reject(self.argument_start(argument, open_at), f"argument type {self.show(unqual(t))} is "
                                                                         f"incomplete")
                return

    def called_function(self, callee):
        """The Func a call names directly, `f(…)` or `(&f)(…)`, else None."""
        if callee.get("type") == "UnaryExpression" and callee.get("operator") == "&":
            callee = callee["operand"]
        node = self.lookup(callee["name"]) if callee.get("type") == "Identifier" else None
        return node if node is not None and self.nodes[node]["kind"] == "Func" else None

    def argument_start(self, e, open_at):
        """Where an argument starts as written, its own parentheses included (not those of the call)."""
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
            if before >= 0 and (open_at is None or before > open_at) and self.source[before] == "("                     and after < len(self.source) and self.source[after] == ")":
                start, end = before, after + 1
            else:
                return start

    def check_cast_size(self, e, target, source):
        """-Wpointer-to-int-cast / -Wint-to-pointer-cast (Warning, only an error under a diagnostic pragma;
        audit9 W 7): a pointer cast to an integer type narrower than a pointer (not `_Bool`), an integer that is no
        constant cast to a pointer when narrower than it (not `_Bool`, not an enumeration)."""
        if not self.diag_pragmas:
            return
        pointer_bits = self.int_bits("long")
        if pointer_bits is None:
            return
        if self.is_integer(target) and self.is_pointer(source):
            name = self.integer_name(unqual(target))
            bits = self.int_bits(name) if name else None
            if bits is not None and name != "_Bool" and bits < pointer_bits:
                self.type_reject(self.start_of(e), f"cast to smaller integer type {self.show(target)} from "
                                                   f"{self.show(source)}", "warning")
        elif self.is_pointer(target) and self.is_integer(source):
            unq = unqual(source)
            if unq[0] == "e":
                return
            name = self.integer_name(unq)
            bits = self.int_bits(name) if name else None
            if bits is not None and name != "_Bool" and bits < pointer_bits \
                    and not isinstance(self.constant(e["operand"]), int):
                self.type_reject(self.start_of(e), f"cast to {self.show(target)} from smaller integer type "
                                                   f"{self.show(source)}", "warning")

    def check_cast_types(self, e):
        self.about(e)
        if not self.check_on:
            return
        target = self.type_name_ft(e["target"])
        if target is None or self.void_t(target):
            self.check_value_complete(e["operand"], self.written_start(e["operand"]))
            return
        if target[0] in ("a", "f"):             # (CheckCStyleCast: at the `(`)
            self.type_reject(self.start_of(e), f"cast to incomplete type {self.show(target)}"
                             if target[0] == "a" and self.incomplete(target) else
                             f"used type {self.show(target)} where arithmetic or pointer type is required")
            return
        if target[0] == "e" and self.incomplete(target):        # (in its own enumerators, or never defined)
            self.type_reject(self.start_of(e), f"cast to incomplete type {self.show(target)}")
            return
        source = self.value_ft(e["operand"])
        if (self.vecish(target) or self.vecish(source)) and \
                (self.vk(target) or self.is_complex(target)) and (self.vk(source) or self.is_complex(source)):
            if self.vector_cast(e, target, source):
                return
        if target is not None and source is not None and (self.is_complex(target) or self.is_complex(source)):
            # (a complex type on one side: pointers and records have no conversion to or from it)
            at = self.written_start(e["operand"])
            if self.is_complex(source) and self.is_pointer(target):
                self.type_reject(at, f"operand of type {self.show(source)} cannot be cast to a pointer type")
            elif self.is_complex(target) and self.is_pointer(source):
                self.type_reject(at, f"pointer cannot be cast to type {self.show(unqual(target))}")
            elif self.is_complex(target) and self.is_record(source):
                self.type_reject(at, f"operand of type {self.show(source)} where arithmetic or pointer type is "
                                     f"required")
            elif self.is_record(target) and self.is_complex(source) and \
                    self.nodes[target[1]].get("category") in ("struct", "union"):
                self.type_reject(self.start_of(e), f"used type {self.show(unqual(target))} where arithmetic or "
                                                   f"pointer type is required")
            return
        if not (self.known_kind(target) and self.vk(source)) or self.void_t(source):
            return
        at = self.written_start(e["operand"])
        if self.is_scalar(target):
            if self.is_record(source):
                self.type_reject(at, f"operand of type {self.show(source)} where arithmetic or pointer type is "
                                     f"required")
            elif self.is_pointer(target) and self.is_floating(source):
                self.type_reject(at, f"operand of type {self.show(source)} cannot be cast to a pointer type")
            elif self.is_floating(target) and self.is_pointer(source):
                self.type_reject(at, f"pointer cannot be cast to type {self.show(unqual(target))}")
            else:
                self.check_cast_size(e, target, source)
            return
        if self.is_record(target) and self.nodes[target[1]].get("category") == "union" and not (
                self.is_record(source) and source[1] == target[1]):
            # GNU cast to a union from the type of one of its members (Clang's CheckCStyleCast), at the `(`
            members = [self.var_ft.get(var) for _, var in self.fields.get(target[1], ())]
            if any(m is None for m in members):
                return
            if any(unqual_array(m) == unqual_array(source) for m in members):
                self.type_reject(self.start_of(e), "cast to union type is a GNU extension", "pedantic")
            else:
                self.type_reject(self.start_of(e), f"cast to union type from type {self.show(source)} not present "
                                                   f"in union")
            return
        if self.is_record(target) and self.nodes[target[1]].get("category") in ("struct", "union"):
            if self.is_record(source) and source[1] == target[1]:
                self.type_reject(self.start_of(e), f"C99 forbids casting nonscalar type {self.show(unqual(target))} "
                                                   f"to the same type", "pedantic")
            else:
                self.type_reject(self.start_of(e), f"used type {self.show(unqual(target))} where arithmetic or "
                                                   f"pointer type is required")

    def check_condition_types(self, s, expression, switch=False):
        """The controlling expression of if / while / do / for (scalar) and switch (integer), at the keyword (once it
        is read, before the body)."""
        self.about(expression if expression is not None else s, written=expression is not None)
        if not self.check_on or expression is None:
            return
        t = self.value_ft(expression)
        if not self.vk(t):
            return
        if switch and not self.is_integer(t):
            self.type_reject(self.start_of(s), f"statement requires expression of integer type ({self.show(t)} "
                                               f"invalid)")
        elif not switch and not self.is_scalar(t):
            self.type_reject(self.start_of(s), f"statement requires expression of scalar type ({self.show(t)} "
                                               f"invalid)")

    def check_conditional_types(self, e):
        self.about(e)
        if not self.check_on:
            return
        at = self.op_after(e["test"], "?")
        test = self.value_ft(e["test"])
        arm_a = self.value_ft(e["consequent"] if e.get("consequent") is not None else e["test"])
        arm_b = self.value_ft(e["alternate"])
        if (self.vecish(test) or self.vecish(arm_a) or self.vecish(arm_b)) and \
                (self.vk(test) or test is None) and self.vector_conditional(e, test, arm_a, arm_b, at):
            return
        if self.known_kind(test) and not self.is_scalar(test):
            self.type_reject(at, f"used type {self.show(test)} where arithmetic or pointer type is required")
            return
        middle = e["consequent"] if e.get("consequent") is not None else e["test"]
        a, b = self.value_ft(middle), self.value_ft(e["alternate"])
        if e.get("consequent") is None and not (self.is_record(b) and self.known_kind(a)):
            return
        if not (self.known_kind(a) and self.known_kind(b)) or self.void_t(a) or self.void_t(b):
            return
        both = f"({self.show(a)} and {self.show(b)})"
        if self.is_arithmetic(a) and self.is_arithmetic(b):
            return
        if self.is_record(a) and self.is_record(b) and a[1] == b[1]:
            if not self.check_value_complete(middle):      # (the result has a type of its own: complete)
                self.check_value_complete(e["alternate"])
            return
        if self.is_pointer(a) and self.is_pointer(b):
            if a[1] is None or b[1] is None:
                return
            if self.void_t(a[1]) or self.void_t(b[1]):
                # (a `void *` goes with a pointer to an object type; a function pointer only with a null pointer
                # constant, which C17 6.5.15p6 looks at first)
                if "f" not in (a[1][0], b[1][0]) or self.null_constant(e["alternate"]) is not False \
                        or self.null_constant(e["consequent"]) is not False:
                    return
                self.type_reject(at, f"pointer type mismatch {both}", "ext")
                return
            if self.compatible(strip_cvr(a[1]), strip_cvr(b[1]), quals=False) is False:
                self.type_reject(at, f"pointer type mismatch {both}", "ext")
            return
        if (self.is_pointer(a) and self.is_integer(b)) or (self.is_integer(a) and self.is_pointer(b)):
            null = self.null_constant(e["alternate"] if self.is_integer(b) else e["consequent"])
            if null is False:
                self.type_reject(at, f"pointer/integer type mismatch in conditional expression {both}", "ext")
            return
        self.type_reject(at, f"incompatible operand types {both}")

    def check_return_types(self, s, returned):
        expression = s.get("expression")
        if expression is None or returned is None or self.void_t(returned):
            return
        self.about(expression, written=True)
        self.check_conversion(returned, expression, self.written_start(expression), "return")

    # -- initializers ------------------------------------------------------------------------------------------
    def check_scalar_init(self, var, init, offset):
        """`T x = expr;`: the conversion, at the declared name."""
        if not self.check_on:
            return
        self.about(init, written=True)
        target = self.var_ft.get(var)
        if target is None or target[0] in ("a", "f"):
            return
        self.check_conversion(target, init, offset, "init")

    def init_list_targets(self, src, elements, fields):
        """The full type each element of a brace-enclosed initializer initializes, where brace elision does
        not make it unsure (a sub-list keeps its type for its own elements): [(element, type)].  Positional
        elements only; the walk stops at a designator or at the first elided brace."""
        t = self.init_ft.get(id(src))
        if t is None:
            return []
        out = []
        if t[0] == "a":
            element = t[1]
            if elements and elements[0].get("type") == "StringLiteral" \
                    and self.string_init_kind(element, elements[0]) in ("none", None):
                return out                  # (`char s[] = {"abc"}`: C17 6.7.9p14, the braces are optional)
            position = 0
            for item in elements:
                if item.get("type") == "DesignatedInitializer":
                    # (the next element follows the one designated: `[2] = x, y` initializes [3])
                    designators = item["designators"]
                    if len(designators) != 1 or designators[0]["type"] != "IndexDesignator":
                        break
                    last = self.constant(designators[0].get("last") or designators[0]["index"])
                    if not isinstance(last, int) or last < 0:
                        break
                    position = last + 1
                    continue
                if isinstance(t[2], int) and position >= t[2]:
                    break
                position += 1
                if not self.place_init_item(item, element, out):
                    break
            return out
        if t[0] == "s":
            category = self.nodes[t[1]].get("category")
            if category not in ("struct", "union") or not self.fields_known(t[1]):
                return out
            index = 0
            skipped = set()             # (items the walk after a designator has placed)
            for position, item in enumerate(elements):
                if id(item) in skipped:
                    continue
                if item.get("type") == "DesignatedInitializer":
                    designators = item["designators"]
                    if category == "union" or designators[0]["type"] != "FieldDesignator":
                        break
                    names = [name for name, _ in fields]
                    if designators[0]["name"] not in names:
                        break
                    index = names.index(designators[0]["name"]) + 1     # (the next element follows the member)
                    # (`.x[1] = v, w`: w initializes what follows the element designated: the rest of the array,
                    # then the member after it; a string literal first after an index designator is the string
                    # initializer of that array — InitListChecker's CheckArrayType on the remaining elements)
                    member = with_quals(self.var_ft.get(fields[index - 1][1]), t[2])
                    frames = self.designation_frames(member, designators[1:])
                    if frames is None:
                        break
                    absorbs = bool(frames) and designators[-1]["type"] == "IndexDesignator"
                    cursor = position + 1
                    while frames:
                        if absorbs:
                            absorbs = False
                            array = frames[-1][1]
                            if cursor < len(elements) and elements[cursor].get("type") == "StringLiteral" \
                                    and self.string_init_kind(array[1], elements[cursor]) in ("none", None):
                                frames[-1][2] = frames[-1][3]       # (the array is complete)
                                skipped.add(id(elements[cursor]))
                                cursor += 1
                        while frames and frames[-1][2] >= frames[-1][3]:
                            frames.pop()            # (the outer frame's index is already past the one it holds)
                        if not frames:
                            break
                        # the rest of the arrays and structures: the next elements are their elements
                        target = self.frame_target(frames[-1])
                        if cursor >= len(elements) or elements[cursor].get("type") == "DesignatedInitializer" \
                                or target is None or not self.is_scalar(target) \
                                or not self.place_init_item(elements[cursor], target, out):
                            frames = None
                            break
                        skipped.add(id(elements[cursor]))
                        cursor += 1
                        frames[-1][2] += 1
                    if frames is None:
                        break
                    continue
                if index >= len(fields) or (category == "union" and index):  # (a union's list: its first member only)
                    break
                name, field = fields[index]
                index += 1
                if name is None:
                    break
                if not self.place_init_item(item, with_quals(self.var_ft.get(field), t[2]), out):
                    break
            return out
        if self.is_scalar(t) and elements and elements[0].get("type") != "DesignatedInitializer":
            self.place_init_item(elements[0], t, out)
        return out

    def designation_frames(self, member, more):
        """The frames [kind, type, next index, length] of the arrays ("a") and structures ("s": a union is
        complete) the designators ``more`` go into, from the member ``member`` they start at (the outermost first;
        what follows the designated element initializes the rest of each); None when one is not known."""
        frames = []
        for designator in more:
            if member is None:
                return None
            if designator["type"] == "IndexDesignator":
                last = self.constant(designator.get("last") or designator["index"])
                if member[0] != "a" or not isinstance(member[2], int) or not isinstance(last, int) or last < 0:
                    return None
                frames.append(["a", member, last + 1, member[2]])
                member = with_quals(member[1], ()) if member[1] is not None else None
                continue
            if member[0] != "s" or self.nodes[member[1]].get("category") not in ("struct", "union") \
                    or not self.fields_known(member[1]):
                return None
            listed = self.fields.get(member[1], ())
            names = [name for name, _ in listed]
            if designator["name"] not in names:
                return None
            at = names.index(designator["name"])
            union = self.nodes[member[1]].get("category") == "union"
            frames.append(["s", member, at + 1, 0 if union else len(listed)])
            member = with_quals(self.var_ft.get(listed[at][1]), member[2])
        return frames

    def frame_target(self, frame):
        """The full type the next element of the frame ``frame`` initializes, or None."""
        if frame[0] == "a":
            return frame[1][1]
        name, field = self.fields[frame[1][1]][frame[2]]
        return None if name is None else with_quals(self.var_ft.get(field), frame[1][2])

    def place_init_item(self, item, target, out):
        """False when the item does not initialize ``target`` as a whole (brace elision): the walk stops."""
        if target is None:
            return False
        if item.get("type") == "InitializerList":
            self.init_ft[id(item)] = target
            return True
        if target[0] == "s" and "_Atomic" in target[2]:
            # (an _Atomic struct is not an aggregate to Clang's InitListChecker: no brace elision into it, the
            # expression initializes it as a whole — audit8 R10)
            out.append((item, target))
            return True
        if target[0] == "a":
            if item.get("type") != "StringLiteral":
                return False
            if self.string_init_kind(target[1], item) in ("none", None):
                return True
            if self.is_scalar(target[1]):           # (not a string initializer: the first element, braces elided)
                out.append((item, target[1]))
            return False
        if target[0] == "s":
            value = self.value_ft(item)
            return self.is_record(value) and value[1] == target[1]
        out.append((item, target))
        return True

    def wide_types(self):
        """wchar_t, char16_t, char32_t of the target (profile "types": wchar_signed — Linux: wchar_t is int on
        x86-64, unsigned int on ARM and AArch64)."""
        return {"L": B(self.evaluator.wchar_type()), "u": B("unsigned short"), "U": B("unsigned int")}

    def string_init_kind(self, element, string):
        """Clang's IsStringInit for an array of ``element`` initialized by the string literal ``string``: "none"
        (a string initializer), "narrow_into_wide", "wide_into_char", "incompatible_wide", "other", or None (not
        known)."""
        if element is None:
            return None
        element = unqual(element)
        parts = string.get("parts") or [""]
        prefixes = [part[:part.index('"')] for part in parts if '"' in part]
        prefix = next((x for x in prefixes if x not in ("", "u8")), prefixes[0] if prefixes else "")
        wide = self.wide_types()
        is_char = element[0] == "b" and element[1] in ("char", "signed char", "unsigned char")
        wide_compatible = any(self.compatible(w, element) for w in wide.values())
        if prefix in ("", "u8"):
            return "none" if is_char else "narrow_into_wide" if wide_compatible else "other"
        if prefix not in wide:
            return None
        if self.compatible(wide[prefix], element):
            return "none"
        return "wide_into_char" if is_char else "incompatible_wide" if wide_compatible else "other"

    def without_parens(self, e):
        """Expr::IgnoreParens: also `__extension__`, the selected arm of a `_Generic` and of a
        `__builtin_choose_expr`."""
        return self.stripped_format(e, casts=False)

    def plain_initializer(self, e):
        """An initializer (each element of a list) that is a string literal inside `__extension__`, a `_Generic` or a
        `__builtin_choose_expr` initializes an array as the literal does (IsStringInit looks through them; spec
        12.22.21): its AST node becomes the string literal for the checks, the expression as written is kept for
        the graph (``written_inits``)."""
        kind = e.get("type")
        if kind in ("InitializerList", "CompoundLiteral"):
            if id(e) not in self.plain_lists:
                self.plain_lists.add(id(e))
                for x in e.get("elements") or ():
                    if x["type"] not in ("NumericLiteral", "StringLiteral", "Identifier", "BinaryExpression"):
                        self.plain_initializer(x)
        elif kind == "DesignatedInitializer":
            self.plain_initializer(e["value"])
        elif kind == "UnaryExpression" and e.get("operator") == "__extension__" or kind == "GenericSelection" \
                or kind == "CallExpression" and isinstance(e.get("callee"), dict) \
                and e["callee"].get("name") == "__builtin_choose_expr":
            if not self.may_be_string(e):
                return
            literal = self.without_parens(e)
            span = self.positions.get(id(e))
            if literal.get("type") != "StringLiteral" or span is None:
                return
            written = self.keep(dict(e), *span)
            self.written_inits[id(e)] = written
            e.clear()
            e.update(literal)

    def may_be_string(self, e, depth=0):
        """A string literal is one of the operands `without_parens` may choose (no type is looked at)."""
        kind = e.get("type")
        if kind == "StringLiteral":
            return True
        if depth > 20:
            return False
        if kind == "UnaryExpression" and e.get("operator") == "__extension__":
            return self.may_be_string(e["operand"], depth + 1)
        if kind == "GenericSelection":
            return any(self.may_be_string(a["expression"], depth + 1) for a in e["associations"])
        if kind == "CallExpression" and isinstance(e.get("callee"), dict) \
                and e["callee"].get("name") == "__builtin_choose_expr":
            return any(self.may_be_string(a, depth + 1) for a in (e.get("arguments") or ())[1:])
        return False

    def literal_length(self, e):
        """The number of elements of a compound literal of an array type (GNU: it initializes an array), or None."""
        if e.get("type") != "CompoundLiteral":
            return None
        found = self.evaluator.literal_type(e)
        return found[1][0] if found is not None and found[1] and isinstance(found[1][0], int) else None

    def check_array_init(self, var, init, offset):
        """`T a[] = "…"` and other initializers of an array that are not a brace-enclosed list (Clang's
        InitializationSequence for an array: IsStringInit, FK_ArrayNeedsInitList), at the declared name."""
        if not self.check_on or init is None or init.get("type") == "InitializerList":
            return
        self.about(init, written=True)
        target = self.var_ft.get(var)
        if target is None or target[0] != "a":
            return
        element = unqual(target[1])
        if init.get("type") == "StringLiteral":
            kind = self.string_init_kind(element, init)
            message = {"narrow_into_wide": "initializing wide char array with non-wide string literal",
                       "wide_into_char": "initializing char array with wide string literal",
                       "incompatible_wide": "initializing wide char array with incompatible wide string literal"
                       }.get(kind)
            if message is not None:
                self.type_reject(offset, message)
                return
            if kind == "none" and isinstance(target[2], int):
                from .c_constant import _string_length
                length = _string_length(init["parts"])
                if length is not None and length - 1 > target[2]:
                    self.type_reject(self.written_start(init), "initializer-string for char array is too long",
                                     "ext")
            if kind != "other":
                return
        elif self.without_parens(init).get("type") == "CompoundLiteral":
            # (GNU: an array from a compound literal of the same type)
            source = self.expr_ft(self.without_parens(init))
            if source is None or source[0] != "a":
                return
            if source[1] is None or target[1] is None or self.vecish(element):
                return
            if self.compatible(source[1], target[1]) is False or isinstance(target[2], int) \
                    and isinstance(source[2], int) and source[2] != target[2]:
                self.type_reject(offset, f"cannot initialize array of type {self.show(target)} with array of type "
                                         f"{self.show(source)}")
                return
            if self.compatible(source[1], target[1]):
                self.type_reject(offset, f"initialization of an array of type {self.show(target)} from a compound "
                                         f"literal of type {self.show(source)} is a GNU extension", "pedantic")
                return
        is_char = element[0] == "b" and element[1] in ("char", "signed char", "unsigned char")
        wide_compatible = any(self.compatible(w, element) for w in self.wide_types().values())
        self.type_reject(offset, "array initializer must be an initializer list" + (
            " or string literal" if is_char else " or wide string literal" if wide_compatible else ""))

    def check_init_list(self, src, elements, fields, ct=None, dims=None):
        if not self.check_on:
            return
        t = self.init_ft.get(id(src))
        if t is not None and (t[0] in ("b", "s", "e", "p") and "_Atomic" in t[2] or t[0] == "f"):
            # (Clang's CheckListElementTypes: an AtomicType is not a scalar, a vector, a record or an array —
            # "illegal initializer type", at the `{`; the list's elements initialize nothing — audit8 R10)
            self.pending_init.append(("illegal", src, t))
            return
        whole = None
        if t is not None and t[0] == "b" and vector_shape(t[1]) is not None:
            whole, t = t, None  # (a vector: its elements are checked from its ctype below)
        if t is not None:
            for item in elements:
                if item.get("type") != "DesignatedInitializer":
                    continue
                self.pending_init.append(("designators", item, t))
                target = self.check_designators(item, t, report=False)
                value = item["value"]
                if target is None:
                    continue
                if value.get("type") == "InitializerList":
                    self.init_ft[id(value)] = target
                elif self.is_scalar(target):
                    self.pending_init.append((value, target))
        for item, target in self.init_list_targets(src, elements, fields):
            self.pending_init.append((item, target))
        if t is None and ct is not None and elements:
            shape = self.shape(ct, list(dims or []))
            if shape is not None and shape[0] == "vector":
                # (a vector's elements, converted to its element type — the full type of a vector is not modelled;
                # a vector expression first initializes it whole: CheckVectorType, audit8 R11)
                element = self.builtin_ft(shape[2][0], ())
                for index, item in enumerate(elements[:shape[1]]):
                    if item.get("type") in ("DesignatedInitializer", "InitializerList"):
                        break
                    if index == 0 and self.vector_valued(item):
                        if whole is not None and self.vecish(self.value_ft(item)):
                            # (CheckVectorType: a vector expression copy-initializes the vector — the conversion
                            # as by assignment, -Wvector-conversion included; audit9 X VW)
                            self.pending_init.append(("vinit", item, whole))
                        break
                    self.pending_init.append((item, element))

    def member_bitfield(self, e):
        """The bit-field Var a member access ``e`` names (Clang's getSourceBitField), else None."""
        if not isinstance(e, dict) or e.get("type") != "MemberExpression":
            return None
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            record = base[1] if self.is_pointer(base) else None
        else:
            record = self.expr_ft(e["base"])
        if not self.is_record(record):
            return None
        field = self.find_field(record[1], e["member"])
        return field if field is not None and field in self.bitfield_vars else None

    def check_bitfield_constant(self, field, value, at):
        """Clang's AnalyzeBitFieldAssignment (SemaChecking): an integer constant stored in the bit-field ``field``
        (an assignment, at its `=`; an initializer, at the value) that its width changes — "implicit truncation from
        T to bit-field changes value from V to W" (-Wbitfield-constant-conversion; a 1 stored in a one-bit wide
        signed field: -Wsingle-bit-bitfield-constant-conversion).  A warning: an error only by a `#pragma clang
        diagnostic` (audit9 X VW).  Not a `_Bool` field; the value's own width, or for a negative (or unsigned)
        value of a unary `-` / `~` its significant bits, has to exceed the field's."""
        width = self.nodes[field].get("bit_width")
        ftype = unqual(self.var_ft.get(field)) if self.var_ft.get(field) is not None else None
        if not isinstance(width, int) or width <= 0 or ftype is None or not self.is_integer(ftype) \
                or (ftype[0] == "b" and ftype[1] == "_Bool"):
            return
        original = value
        while isinstance(original, dict) and original.get("type") == "ParenthesizedExpression":
            original = original.get("expression")
        vtype = self.value_ft(original)
        if vtype is None or not self.is_integer(unqual(vtype)):
            return
        v = self.evaluator.fold_int(original)
        if not isinstance(v, int) or isinstance(v, bool):
            return
        vt = unqual(vtype)
        name = vt[1] if vt[0] == "b" else self.underlying(vt[1]) if vt[0] == "e" else None
        found = self.evaluator.int_type(name) if name is not None and name != "_Bool" else (8, False) \
            if name == "_Bool" else None
        if found is None:
            return
        bits, signed = found
        mask = (1 << bits) - 1
        raw = v & mask
        number = raw - (1 << bits) if signed and raw >> (bits - 1) else raw
        original_width = bits
        if (not signed or number < 0) and isinstance(original, dict) and original.get("type") == "UnaryExpression" \
                and original.get("operator") in ("-", "~"):
            top = (raw >> (bits - 1)) & 1
            same = 0
            for i in range(bits - 1, -1, -1):
                if (raw >> i) & 1 != top:
                    break
                same += 1
            original_width = bits - same + 1
        if original_width <= width:
            return
        fname = ftype[1] if ftype[0] == "b" else self.underlying(ftype[1]) if ftype[0] == "e" else None
        fsigned = self.evaluator.int_type(fname) if fname is not None else None
        if fsigned is None:
            return
        truncated = raw & ((1 << width) - 1)
        if fsigned[1] and truncated >> (width - 1):
            truncated -= 1 << width
        if truncated == number:
            return
        shown = self.show(vtype)
        if width == 1 and number == 1:
            self.type_reject(at, f"implicit truncation from {shown} to a one-bit wide bit-field changes value from "
                                 f"{number} to {truncated}", "warning",
                             flag="single-bit-bitfield-constant-conversion")
        else:
            self.type_reject(at, f"implicit truncation from {shown} to bit-field changes value from {number} to "
                                 f"{truncated}", "warning", flag="bitfield-constant-conversion")

    def flush_init_checks(self, start=0):
        pending = self.pending_init[start:]
        del self.pending_init[start:]
        for entry in pending:
            if id(entry[1] if entry[0] in ("designators", "nonaggregate", "illegal", "bitfield", "vinit") else entry[0]) \
                    in self.excess_ids:
                continue                # (never examined by Clang: it is, or follows, an excess element)
            if entry[0] == "designators":
                self.about(entry[1])
                self.check_designators(entry[1], entry[2])
                continue
            if entry[0] == "nonaggregate":
                self.about(entry[1])
                self.type_reject(entry[2], f"initialization of non-aggregate type {entry[3]} with a designated "
                                           f"initializer list")
                continue
            if entry[0] == "vinit":
                self.about(entry[1])
                self.check_conversion(entry[2], entry[1], self.written_start(entry[1]), "init")
                continue
            if entry[0] == "bitfield":
                self.about(entry[1])
                self.check_bitfield_constant(entry[2], entry[1], self.written_start(entry[1]))
                continue
            if entry[0] == "illegal":
                self.about(entry[1])
                self.type_reject(self.init_list_start(entry[1]), f"illegal initializer type {self.show(entry[2])}")
                continue
            item, target = entry
            self.about(item)
            if self.vinfo(target) is not None and not self.vecish(self.value_ft(item)):
                # (a vector the braces of its list are elided around takes its elements one by one: each is
                # converted to the element type — a vector expression initializes it whole; audit9 T)
                target = B(self.vinfo(target)[1])
            self.check_conversion(target, item, self.written_start(item), "init", warn=False)

    def check_nonaggregate_designation(self, src, elements, ct, dims):
        """A brace-enclosed list with a designator that initializes a scalar, a vector or an _Atomic object
        (Clang's TryListInitialization / InitListChecker: FK_DesignatedInitForNonAggregate) — at the declared name
        for a declaration's own list, at the `(` of a compound literal, else at the list's `{`; in the order of
        the other initializer checks (audit8 R11)."""
        if not self.check_on or not any(e.get("type") == "DesignatedInitializer" for e in elements):
            return
        shape = self.shape(ct, list(dims or []))
        t = self.init_ft.get(id(src))
        atomic = t is not None and t[0] not in ("a", "f") and "_Atomic" in t[2]
        if not atomic and (shape is None or shape[0] not in ("scalar", "vector")):
            return
        if src.get("type") == "CompoundLiteral":
            at = self.start_of(src)
        elif self.init_depth == 1:
            at = getattr(self, "declaring_offset", None)
        else:
            at = self.start_of(src)
        spelled = self.show(t) if t is not None else f"'{self.render_ct(ct)}'"
        self.pending_init.append(("nonaggregate", src, at, spelled))

    def vector_valued(self, e):
        """Expression ``e`` has a GNU vector type (its ctype), or its type is not known."""
        try:
            typed = self.evaluator.type_of(e)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return True
        if typed is None:
            return self.value_ft(e) is None
        shape = self.shape(typed[0], list(typed[1]))
        return shape is None or shape[0] == "vector"

    def render_ct(self, ct):
        """A ctype spelled for a message (the typedef's name, else its words)."""
        if ct is None:
            return "?"
        base, derivs = ct
        name = self.nodes[base].get("name") if isinstance(base, int) else base
        return f"{name}{' *' * len(derivs)}" if name else "?"

    def init_list_start(self, src):
        """The `{` of a brace-enclosed list (a compound literal's is after its type name)."""
        if src.get("type") == "CompoundLiteral":
            target = self.end_of(src.get("target"))
            at = self.source.find("{", target) if target is not None else -1
            return at if at >= 0 else self.start_of(src)
        return self.start_of(src)

    # -- redeclarations ----------------------------------------------------------------------------------------
    def check_kind_redefinition(self, name, offset, function, linked=False):
        """A function named like an object of the same scope, or the other way round (Clang's
        "redefinition of 'x' as different kind of symbol", at the new name).  ``linked``: the new declaration has
        linkage — one with linkage in another scope counts too (`void f(void) { int x(void); } int x;`)."""
        self.about(None)
        if not self.check_on or offset is None:
            return
        previous = self.scopes[-1].get(name)
        if previous is None and linked:
            previous = self.linkage.get(name)
        if previous is None:
            return
        data = self.nodes[previous]
        other = data.get("kind") == "Var" and data.get("role") in ("global", "local") if function else             data.get("kind") == "Func"
        if other:
            self.type_reject(offset, f"redefinition of '{name}' as different kind of symbol")

    def knr_promoted(self, t):
        """The type an old-style parameter declared ``t`` has in the function's type (GetFullTypeForDeclarator): an
        integer type of low rank and float are promoted, anything else (an atomic type too) stays as declared."""
        if t is None or t[0] in ("a", "f") or atomic_of(t):
            return t
        promoted = self.promote(t)
        return t if promoted == unqual(t) else promoted

    def loosely_compatible(self, a, b, canonical=False, depth=0):
        """The types are compatible once const / volatile / restrict of every level are ignored, as Clang's
        mergeTypes(..., Unqualified) compares them, level by level: two parts that are compatible as they are need
        no more; the pointee, the result and the parameters of a function lose their qualifiers, not an array's
        element, which the array type keeps as it is written (`const int (*)[3]`; but see use_type).  ``canonical``:
        ``a`` is of the prototype `int f();` took from the declaration before it — its canonical parameter types,
        where an array has its element's qualifiers itself: dropped too (audit9 Z, Zc)."""
        same = self.compatible(a, b)
        if same is not False or a is None or b is None or depth > 40:
            return same
        if a[0] != b[0] or a[0] != "a":
            a, b = strip_cvr(a), strip_cvr(b)       # (of an array: its element's, below)
        if a[0] != b[0]:
            return self.compatible(a, b)
        if a[0] == "p":
            return self.loosely_compatible(a[1], b[1], canonical, depth + 1)
        if a[0] == "f":
            if (a[2] is None) != (b[2] is None) or a[3] != b[3]:
                # (one without a prototype: its result as it is compared above, the parameters as they are)
                return _combine([self.loosely_compatible(a[1], b[1], canonical, depth + 1),
                                 self.compatible(a, (b[0], a[1]) + tuple(b[2:]))])
            pairs = [(a[1], b[1])] + list(zip(a[2] or (), b[2] or ())) + list(zip(a[4] or (), b[4] or ()))
            if len(a[2] or ()) != len(b[2] or ()):
                return False
            return _combine([self.loosely_compatible(x, y, canonical, depth + 1) for x, y in pairs])
        if a[0] == "a":
            if isinstance(a[2], int) and isinstance(b[2], int) and a[2] != b[2]:
                return False
            quals = [t[1][2] & _CVR if t[1] is not None and t[1][0] not in ("a", "f") else frozenset() for t in (a, b)]
            if (frozenset() if canonical else quals[0]) != quals[1]:
                return False
            return self.loosely_compatible(a[1], b[1], canonical, depth + 1) if quals[0] == quals[1] else \
                self.loosely_compatible(strip_cvr(a[1]), b[1], canonical, depth + 1)
        return self.compatible(a, b)

    def merge_function(self, old, new, old_style=False, old_quals=None, new_quals=None, inherited=False):
        """Clang's MergeFunctionDecl on the types: (compatible, the type of the later declaration, the positions of
        the parameters only the GNU extension accepts).  ``old``: the earlier declaration's type — of an
        old-style definition the prototype made of it, with ``old_style``.  The types are compatible (C17 6.2.7; an
        old-style definition has the prototype of its promoted parameters), or — GNU C — an old-style definition
        follows a prototype with as many parameters whose *declared* types match once the qualifiers of every
        level are ignored; it then has the declared types and may follow a variadic prototype.  ``…_quals``: what
        the function types do not hold of the parameters (parameter_use).  ``inherited``: the earlier declaration
        is `int f();` with the prototype of the one before it (loosely_compatible).  (audit9 Z, Zc)"""
        definition = new[2] is None and new[4] is not None
        if not definition:
            same = self.compatible(old, new)
            return same, self.composite(old, new) if same is not False else new, []
        declared = new[4]
        promoted = tuple(self.knr_promoted(t) for t in declared)
        proto = set_noreturn(("f", new[1], tuple(strip_cvr(t) for t in promoted), False, None), fn_noreturn(new))
        same = self.compatible(old, proto)
        if same is not False:
            return same, self.composite(old, proto), []
        returned = self.compatible(old[1], new[1])
        if old_style or old[2] is None or len(old[2]) != len(declared) or returned is False:
            return False, proto, []
        results, warned = [returned], []
        for index, (p, k, up) in enumerate(zip(old[2], declared, promoted)):
            before, p_use = old_quals[index] if old_quals and index < len(old_quals) else (frozenset(), None)
            after, k_use = new_quals[index] if new_quals and index < len(new_quals) else (frozenset(), None)
            if up is not k and up != k:
                after = frozenset()         # (a promoted type is unqualified)
            direct = self.compatible(strip_cvr(p), strip_cvr(up)) if before == after else False
            if direct is False:
                direct = self.loosely_compatible(p if inherited else p_use or p, k_use or k, inherited)
                if direct is False:
                    return False, proto, []
                warned.append(index)
            results.append(direct)
        merged = ("f", self.composite(old[1], new[1]), tuple(strip_cvr(t) for t in declared), old[3], None)
        return _combine(results), set_noreturn(merged, fn_noreturn(old) or fn_noreturn(new)), warned

    def function_type_so_far(self, node):
        """(the type of the last declaration of Func ``node``, whether that is an old-style definition)."""
        merged = self.knr_merged.get(node)
        return (merged, True) if merged is not None else (self.var_ft.get(node), False)

    def declare_function_type(self, node, name, new, chain, first, static):
        """The type of Func ``node`` after a declaration of type ``new`` (declarator ``chain``).
        An expression that names an old-style definition has a type without a prototype (BuildDeclarationNameExpr:
        FunctionDecl::hasPrototype is false, whatever was declared before); its merged prototype is kept
        (``knr_merged``) for later declarations and the arguments of direct calls (audit9 Z)."""
        old, old_style = self.function_type_so_far(node) if not first else (None, False)
        inherited = node in self.inherited_prototypes
        definition = new is not None and new[2] is None and new[4] is not None
        empty = new is not None and new[0] == "f" and new[2] is None and not definition     # (`int f();`)
        if first and (definition or empty) and not static and self.check_on:
            old = self.builtin_function_expected(name)
        quals = self.function_parameter_quals(chain)
        before = self.declared_quals.get(node) if not first else None
        self.declared_quals[node] = quals if not empty else before
        self.knr_merged.pop(node, None)
        # (MergeFunctionDecl: a declaration without a prototype after one with it takes that prototype — a builtin
        # library function's too: `int strcmp(); int strcmp(a) char *a; {…}` conflicts; audit9 Zc)
        self.inherited_prototypes.discard(node)
        if empty and self.fn is None and old is not None and old[0] == "f" and old[2] is not None:
            self.inherited_prototypes.add(node)
        elif empty and first and old is not None:
            # (`int abs();` in a block: the builtin's prototype is this declaration's only)
            self.scope_restores.setdefault(id(self.scopes[-1]), []).append(
                lambda: self.var_ft.update({node: None}))        # (a later one is the builtin's: no conflict)
        if new is None:
            self.var_ft[node] = None
            return
        merged = new
        if old is not None and old[0] == "f" and new[0] == "f":
            same, result, _ = self.merge_function(old, new, old_style, before, quals, inherited)
            if same is not False:
                merged = result
            elif definition:
                merged = result             # (the prototype of the definition alone)
        elif definition:
            merged = set_noreturn(("f", new[1], tuple(strip_cvr(self.knr_promoted(t)) for t in new[4]), False, None),
                                  fn_noreturn(new))
        if definition:
            self.knr_merged[node] = merged
            merged = set_noreturn(("f", merged[1], None, False, None), fn_noreturn(merged))
        self.var_ft[node] = merged

    def builtin_function_expected(self, name):
        """The type of Clang's builtin declaration of ``name`` that a first declaration is merged with, or None."""
        kind = self.builtin_name_class(name)
        try:
            return self.library_declared_type(name) if kind == "library" else \
                self.builtin_declared_type(name) if kind == "typed" else None
        except (KeyError, TypeError, AttributeError, ValueError, IndexError):
            return None

    def function_parameter_quals(self, chain):
        """The parameter_use of the parameters written in the function declarator ``chain[0]`` (function_ft notes
        them), or None."""
        return self.parameter_quals.get(id(chain[0])) if chain else None

    def knr_promotions(self, old, new, definition, old_quals=None, inherited=False):
        """A prototype then an old-style definition with a parameter only GNU C accepts (merge_function): Clang's
        ext_param_promoted_not_compatible_with_prototype, an ExtWarn at the parameter's name."""
        if old is None or new is None or old[2] is None or new[2] is not None or new[4] is None \
                or definition is None:
            return
        chain = self.chain(definition["declarator"])[1]
        same, _, warned = self.merge_function(old, new, False, old_quals, self.function_parameter_quals(chain),
                                              inherited)
        if same is False or not warned:
            return
        offsets = {}
        for declaration in definition.get("parameterDeclarations") or ():
            for item in declaration["declarators"]:
                pname, _ = self.chain(item["declarator"])
                offsets[pname] = self.name_offset(item["declarator"])
        names = [p.get("name") for p in chain[0]["parameters"]]
        index = warned[0]
        self.type_reject(offsets.get(names[index]),
                         f"promoted type {self.show(self.knr_promoted(new[4][index]))} of K&R function parameter is "
                         f"not compatible with the parameter type {self.show(old[2][index])} declared in a previous "
                         f"prototype", "ext")

    def check_function_redeclaration(self, name, new, previous, offset, static, definition, defined_before,
                                     inline, ast=None):
        """A function declared again (C17 6.2.2, 6.2.7, 6.9p3, Clang's MergeFunctionDecl): `static` after a
        declaration with external linkage, a type not compatible, a second body.  ``new``: this declaration's
        full type; ``previous``: the Func node or None."""
        self.about(None)
        if not self.check_on or offset is None:
            return
        if previous is None:
            return
        if static and not self.linkage_static.get(previous, False):
            self.type_reject(offset, f"static declaration of '{name}' follows non-static declaration")
            return
        old, old_style = self.function_type_so_far(previous)
        if old is not None and new is not None and old[0] == "f" and new[0] == "f":
            quals = self.declared_quals.get(previous)
            same = self.merge_function(old, new, old_style, quals, self.function_parameter_quals(
                self.chain(ast["declarator"])[1]) if ast is not None and definition else None,
                previous in self.inherited_prototypes)[0]
            if same is not False and definition and ast is not None and old[2] is not None and new[2] is None \
                    and new[4] is None and not (self.chain(ast["declarator"])[1][0].get("parameters") or []):
                # (a definition `f() {}` is an old-style one with no parameter: it conflicts with a prototype of
                # parameters or a variadic one — MergeFunctionDecl; the converse, a later prototype, merges)
                same = False if old[2] or old[3] else same
            if same is False:
                self.type_reject(offset, f"conflicting types for '{name}'")
                return
            if not old_style:
                self.knr_promotions(old, new, ast if definition else None, quals,
                                    previous in self.inherited_prototypes)
        aliased = bool({"alias", "ifunc"} & getattr(self, "function_attributes", {}).get(name, set()))
        if definition and (defined_before or aliased) and not inline and not self.nodes[previous].get("inline") \
                and not self.nodes[previous].get("builtin"):
            self.type_reject(offset, f"redefinition of '{name}'")

    def check_implicit_redeclaration(self, name, offset, new, static, function):
        """A declaration with linkage of a name a call declared implicitly before (C89, the lenient tier): Clang's
        implicit FunctionDecl `int ()` is its previous declaration (MergeFunctionDecl / MergeVarDecl) — an object
        is a different kind of symbol, `static` follows a non-static declaration, an incompatible function type
        conflicts; at the new name (audit7 K1)."""
        self.about(None)
        if not self.check_on or offset is None or name not in getattr(self, "implicit_names", ()):
            return
        if not function:
            self.type_reject(offset, f"redefinition of '{name}' as different kind of symbol")
            return
        if static:
            self.type_reject(offset, f"static declaration of '{name}' follows non-static declaration")
            return
        implicit = ("f", B("int"), None, False, None)
        if new is not None and new[0] == "f" and self.redeclared_function_compatible(implicit, new) is False:
            self.type_reject(offset, f"conflicting types for '{name}'")

    def redeclared_function_compatible(self, old, new):
        """Like ``compatible``, with Clang's merge of a prototype and a later old-style definition."""
        return self.merge_function(old, new)[0]

    def check_variable_redeclaration(self, name, new, previous, offset, storage, definition):
        """A file-scope object (or a block-scope `extern`) declared again: `static` / non-static, the type."""
        self.about(None)
        if not self.check_on or offset is None or previous is None:
            return False
        if self.nodes[previous].get("kind") != "Var":
            return False
        file_scope = self.fn is None
        if file_scope and storage == "static" and not self.linkage_static.get(previous, False):
            self.type_reject(offset, f"static declaration of '{name}' follows non-static declaration")
            return True
        if file_scope and storage not in ("static", "extern") and self.linkage_static.get(previous, False):
            self.type_reject(offset, f"non-static declaration of '{name}' follows static declaration")
            return True
        old = self.var_ft.get(previous)
        if old is None:
            old = getattr(self, "hidden_ft", {}).get(previous)
        if old is not None and new is not None and self.compatible(old, new) is False:
            word = "redefinition" if definition else "redeclaration"
            self.type_reject(offset, f"{word} of '{name}' with a different type: {self.show(new)} vs "
                                     f"{self.show(old)}")
            return True
        return False

    def check_local_redeclaration(self, name, offset, extern, static):
        """Two declarations of one name in one block scope (C17 6.7p3): at most one may have no linkage."""
        self.about(None)
        if not self.check_on or offset is None or self.fn is None:
            return False
        previous = self.scopes[-1].get(name)
        in_parameters = False
        if previous is None and self.param_scope is not None and len(self.scopes) - 1 == self.param_scope + 1:
            previous = self.scopes[self.param_scope].get(name)
            in_parameters = previous is not None
        if previous is None or self.nodes[previous].get("kind") != "Var" \
                or self.nodes[previous].get("role") == "enumerator":
            return False
        old_extern = (id(self.scopes[-1]), name) in self.extern_locals and not in_parameters
        old_static = not in_parameters and self.nodes[previous].get("storage") == "static" \
            and self.nodes[previous].get("role") == "local"
        if extern and old_extern:
            return False
        if extern:
            if old_static:
                self.type_reject(offset, f"non-static declaration of '{name}' follows static declaration")
            else:
                self.type_reject(offset, f"extern declaration of '{name}' follows non-extern declaration")
            return True
        if old_extern:
            self.type_reject(offset, f"non-extern declaration of '{name}' follows extern declaration")
            return True
        self.type_reject(offset, f"redefinition of '{name}'")
        return True
