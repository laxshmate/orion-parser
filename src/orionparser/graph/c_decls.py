"""Declaration constraints of the C graph builder that need full types (docs/specs/c-property-graph-spec.md
§12.17.1, 2026-12-11; audit 5): Clang's errors for declarator shapes, incomplete types, bit-fields, duplicate
names, initializers that are not allowed or not constant, designators, `_Generic`, `_Atomic` and `_Alignas`.
Every one is an ``err_`` of Clang (an error in every mode) at Clang's place.  Mixin of CGraphBuilder, after
TypeChecks (c_types.py), whose full types it reads."""
from __future__ import annotations

import re

from .c_attributes import power_of_two
from .c_constant import Int, has_statement_expression
from .c_layout import _SIZE_ATTRIBUTES, _VECTOR_KINDS
from .c_types import B, atomic_of, quals_of, strip_cvr, unqual, with_quals, vector_shape, _INT_RANK, _QUALS

# (the parts of a type name around its expressions; the sets of what is looked at once)
_TYPE_PARTS = ("TypeName", "ArrayDeclarator", "PointerDeclarator", "GNUTypeof", "AtomicType", "AlignmentSpecifier",
               "TypedefName")
_READ_ONCE = ("typeof_checked", "vector_type_names", "target_type_reported", "type_attributes_done", "vla_memo",
              "tag_references")


class DeclChecks:

    def decls_init(self):
        self.tentative = []             # (node, name offset, name): file-scope definitions of incomplete type
        self.const_init = {}            # const scalar Var → its initializer (GNU folding of case values)
        self.switch_protected = []
        self.defining = set()           # struct / union Type nodes whose member list is being read
        self.flexible_records = set()   # struct Type nodes that end with a flexible array member
        self.field_offsets = {}         # field Var → offset of its name
        self.error_places = {}
        self.nameless_ends = {}         # where a parameter without a name begins -> its end
        self.fold_vla = set()           # id of array bounds Clang folds to a constant when it can (below)
        self.vla_memo = {}

    def check_enumerator_range(self, value, offset, about=None):
        """C17 6.7.2.2p2: an enumerator's value is representable as an int (Clang's ext_enum_value_not_int,
        pedantic: at the enumerator's name)."""
        self.about(about)
        if not isinstance(value, int) or -(1 << 31) <= value < (1 << 31):
            return
        self.reject(offset, f"ISO C restricts enumerator values to range of 'int' ({value} is too "
                            f"{'large' if value > 0 else 'small'})", pedantic=True)

    # -- initializers: Clang's ExtWarns of InitListChecker (errors under -pedantic-errors) ----------------------
    def init_extension(self, element, message):
        """``excess elements in … initializer``, ``too many braces around scalar initializer``: at the element."""
        self.about(element)
        self.type_reject(self.written_start(element), message, "ext")

    def check_flexible_init(self, element, top):
        """An initializer of a flexible array member (Clang's CheckFlexibleArrayInit): an empty list, or the
        top-level object of a variable of static storage — a GNU extension (pedantic); otherwise an error.  At
        the initializer."""
        self.about(element)
        if element.get("type") == "InitializerList" and not element.get("elements"):
            self.type_reject(self.written_start(element), "flexible array initialization is a GNU extension",
                             "pedantic")
        elif not top or getattr(self, "flex_entity", None) != "static":
            self.type_reject(self.written_start(element), "initialization of flexible array member is not allowed")
        else:
            self.type_reject(self.written_start(element), "flexible array initialization is a GNU extension",
                             "pedantic")

    def check_string_length(self, string, shape):
        """A string literal longer than the char array it initializes (its terminating 0 aside: C17 6.7.9p14)."""
        if string.get("type") != "StringLiteral" or shape is None or not isinstance(shape[1], int):
            return
        from .c_constant import _string_length
        length = _string_length(string["parts"])
        if length is not None and length - 1 > shape[1]:
            self.init_extension(string, "initializer-string for char array is too long")

    # -- variable length arrays folded to constant arrays (Clang's TryToFixInvalidVariablyModifiedType) ----------
    def vla_bound(self, size):
        """Array bound ``size`` is not an integer constant expression: the array is a VLA (C17 6.7.6.2p4)."""
        if size is None:
            return False
        key = id(size)
        found = self.vla_memo.get(key)
        if found is None and self.check_on:
            # (BuildArrayType: the size has an integer type, checked before anything else)
            made = self.rejects_made
            try:
                t = self.value_ft(size)
            except (KeyError, TypeError, AttributeError, ValueError, IndexError):
                t = None
            if t is not None and not self.is_integer(t) and t[0] in ("b", "p", "a", "f", "s"):
                self.about(size)
                self.size_expression_pedantic(size)
                self.about(size, written=True)
                self.type_reject(self.written_start(size), f"size of array has non-integer type {self.show(t)}")
        if found is None:
            saved = getattr(self, "ice_error_at", None)
            unsure = getattr(self.evaluator, "unsure", 0)
            found = not isinstance(self.constant(size), int) or self.ice_problem(size) is not None
            self.ice_error_at = saved
            if getattr(self, "in_evaluator", 0) and self.held_rejects is not None and self.check_on \
                    and self.rejects_made != made:
                return found                    # (of a type name read again there: its errors may be left out)
            if getattr(self.evaluator, "unsure", 0) == unsure:
                self.vla_memo[key] = found      # (not when a statement expression in it is not built yet)
        return found

    def size_expression_pedantic(self, e):
        """Before the type of an array size is checked, Clang's Sema has checked the size expression itself: its
        pedantic diagnostics come first (strict mode) — a conditional expression with one void side (at that
        side), arithmetic on a pointer to void or to a function (at the operator)."""
        if not self.check_on or not self.pedantic_on:
            return
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(reversed(x))
                continue
            if not isinstance(x, dict):
                continue
            kind = x.get("type")
            if kind == "UnaryExpression" and x.get("operator") in ("sizeof", "_Alignof", "__alignof__"):
                continue
            if kind == "ConditionalExpression" and x.get("consequent") is not None:
                sides = [x["consequent"], x["alternate"]]
                voids = [self.void_t(self.value_ft(side)) for side in sides]
                if voids[0] != voids[1]:
                    self.reject(self.written_start(sides[0] if voids[0] else sides[1]),
                                "C99 forbids conditional expressions with only one void side", pedantic=True)
            if kind == "BinaryExpression" and x.get("operator") in ("+", "-"):
                for side in (x["left"], x["right"]):
                    t = self.value_ft(side)
                    if t is not None and t[0] == "p" and t[1] is not None and (
                            self.void_t(t[1]) or t[1][0] == "f"):
                        what = "a pointer to void" if self.void_t(t[1]) else "a pointer to the function type"
                        self.reject(self.operator_after(x["left"], x["operator"]),
                                    f"arithmetic on {what} is a GNU extension", pedantic=True)
            stack.extend(reversed([v for v in x.values() if isinstance(v, (dict, list))]))

    def bound_value(self, size):
        """The length an array bound gives: an int, or "?" (a VLA).  A bound of a declaration Clang tries to fix
        (``fold_vla``: a file-scope object or typedef, a static or extern local, a member, an initialized local)
        is folded when its value is known and not negative."""
        if not self.vla_bound(size):
            return self.constant(size)
        if id(size) in self.fold_vla:
            value = self.vla_fold(size)
            if isinstance(value, int) and value >= 0:
                return value
        return "?"

    @staticmethod
    def vm_bounds(chain):
        """The bounds of a declarator's arrays, through pointers and arrays (not inside a function's)."""
        out = []
        for d in chain:
            if d["type"] == "FunctionDeclarator":
                break
            if d["type"] == "ArrayDeclarator" and d.get("size") is not None:
                out.append(d["size"])
        return out

    def specs_info_of(self, type_name):
        """{"base": (base, derivs)} of a type name's specifiers when they name a typedef (for typedef_chain),
        without reading them again (a tag defined there would be defined twice)."""
        for spec in type_name.get("specifiers") or ():
            if isinstance(spec, dict) and spec.get("type") == "TypedefName":
                found = self.lookup(spec["name"])
                if found is not None:
                    return {"base": (found, ())}
        return None

    def typedef_chain(self, info):
        """The declarator chains a typedef base type stands for (`typedef int T[n]; static T x;` is `x[n]`),
        through typedefs of typedefs."""
        out = []
        operand = next((spec["operand"] for spec in (info or {}).get("specifiers") or () if isinstance(spec, dict)
                        and spec.get("type") == "GNUTypeof" and spec["operand"].get("type") == "TypeName"), None)
        if operand is not None:         # (`__typeof__(int[n]) x;`: the type as written there, not folded either)
            return self.chain(operand.get("declarator"))[1] + self.typedef_chain(
                {**(self.specs_info_of(operand) or {}), "specifiers": operand.get("specifiers")})
        base = info["base"][0] if info and info.get("base") else None
        seen = 0
        while isinstance(base, int) and base in getattr(self, "typedef_decl", {}) and seen < 64:
            tinfo, tchain = self.typedef_decl[base]
            # (a file-scope typedef's bounds that Clang folded are constant: its type was fixed)
            out += [d for d in tchain if not (d.get("type") == "ArrayDeclarator" and d.get("size") is not None
                                             and id(d["size"]) in self.fold_vla)]
            base = tinfo["base"][0] if tinfo and tinfo.get("base") else None
            seen += 1
        return out

    def fix_variably_modified(self, chain, where, name_offset, initialized=False, info=None):
        """Clang's TryToFixInvalidVariablyModifiedType for a declaration that may not have a variably modified
        type: ``where`` "file" (a file-scope object), "typedef" (at file scope), "static" / "extern" (a block-
        scope object), "field", "init" (a block-scope VLA with an initializer).  Marks the bounds to fold and
        reports Clang's diagnostic: folded — "variable length array folded to constant array as an extension"
        (pedantic); not — the error of the context (at the name).  Clang does so once the declarator is read: after
        the diagnostics inside it (a statement expression in a bound, -pedantic-errors: audit9 U B3)."""
        ends = [d for d in chain if isinstance(d, dict) and self.end_of(d) is not None]
        last = self.about(max(ends, key=self.end_of) if ends else None)
        through_typedef = []
        if info is not None:
            through_typedef = self.typedef_chain(info)
            chain = list(chain) + through_typedef
        bounds = self.vm_bounds(chain)
        leading = chain[:1] and chain[0]["type"] == "ArrayDeclarator"
        if where in ("static", "init"):
            if not leading or where == "static" and chain[0].get("size") is None:
                return              # (`int[][n]` is an IncompleteArrayType, no VariableArrayType)
            bounds = self.vm_bounds(chain)
        if where == "init" and not initialized:
            return
        vla = [b for b in bounds if self.vla_bound(b)]
        if not vla:
            return
        # (TryToFixInvalidVariablyModifiedType folds only a VariableArrayType written in the declarator: one that
        # comes through a typedef is never folded)
        typedef_vla = any(self.vla_bound(b) for b in self.vm_bounds(through_typedef))
        if not typedef_vla:
            for b in bounds:
                self.fold_vla.add(id(b))
        values = [self.vla_fold(b) for b in vla]
        large = next((v for v in values if isinstance(v, int) and v.bit_length() > (32 if self.int_bits("long") == 32 else 61)),
                     None)
        if large is not None and where in ("field", "init"):
            self.about(last)
            self.reject(name_offset, f"array is too large ({large} elements)")
            return
        if large is None and not typedef_vla and all(isinstance(v, int) and v >= 0 for v in values):
            self.about(last)            # (the values were asked for)
            self.reject(name_offset, "variable length array folded to constant array as an extension",
                        pedantic=True)
            return
        if where == "init":
            return              # (check_vla_initializer: "variable-sized object may not be initialized")
        negative = any(isinstance(v, int) and v < 0 for v in values)
        if where == "field":
            message = "array size is negative" if negative else \
                 "fields must have a constant size: 'variable length array in structure' extension will never be supported"
        elif where == "typedef" and negative:
            message = "array size is negative"
        else:
            whole = "variable length array" if leading and self.vla_bound(chain[0].get("size")) \
                 else "variably modified type"
            message = {"file": f"{whole} declaration not allowed at file scope",
                       "typedef": f"{whole} declaration not allowed at file scope",
                       "static": f"{whole} declaration cannot have 'static' storage duration",
                       "extern": f"{whole} declaration cannot have 'extern' linkage"}[where]
        self.about(last)
        self.reject(name_offset, message)

    # -- helpers -----------------------------------------------------------------------------------------------
    def incomplete(self, t):
        """True if ``t`` is an incomplete object type now (void, an array without length, a struct / union not
        defined yet); None if not known."""
        if t is None:
            return None
        if self.void_t(t):
            return True
        if t[0] == "a":
            return t[2] is None or bool(self.incomplete(t[1]))
        if t[0] == "s":
            return not self.nodes[t[1]].get("is_complete") or t[1] in self.defining
        if t[0] == "e":         # (`enum E;` without its enumerators — a fixed enumeration is complete)
            return not self.nodes[t[1]].get("is_complete") or t[1] in self.defining
        return False

    def declarator_mark(self, d, opener):
        """Where the `[` / `(` of an array / function declarator node stands."""
        inner = d.get("declarator")
        if inner is None:
            at = self.start_of(d)
            return at if at is not None and self.source.startswith(opener, at) else self.next_op(at, opener)
        return self.next_op(self.end_of(inner), opener)

    def keyword_in(self, node, words, stop=None):
        """The offset of the first of ``words`` written in AST node ``node`` (before ``stop``), or None."""
        import re
        start = self.start_of(node) if isinstance(node, dict) else node
        if start is None:
            return None
        end = stop if stop is not None else self.end_of(node) if isinstance(node, dict) else None
        m = re.compile(r"\b(?:" + "|".join(words) + r")\b").search(self.source, start, end or len(self.source))
        return m.start() if m else None

    # -- declarator shapes (Clang's BuildArrayType / BuildFunctionType) ----------------------------------------
    def check_declarator_shape(self, base, chain, name=None, specifiers=None, held=()):
        """``held``: errors of the attributes in the chunks (and of the values of the bounds) of ``chain``: each is made
        with its chunk (chunk_errors)."""
        function = next((i for i, d in enumerate(chain) if d["type"] == "FunctionDeclarator"), None)
        # (`regparm` among the specifiers is the innermost function's: `sizeof(__attribute__((regparm())) int *(int, void))`)
        extras = [(function if function is not None and "'regparm'" in kept[1] and not self.chunk_attribute(kept[0], chain)
                   else self.chunk_of(kept[0], chain), kept) for kept in held]
        self.check_declarator_shape_types(base, chain, name, specifiers, extras)
        for index, kept in sorted(extras, key=lambda extra: -extra[0]):         # (of the last chunk)
            for outer in reversed(chain[index + 1:] if name else ()):
                size = outer.get("size") if outer["type"] == "ArrayDeclarator" else None
                if isinstance(size, dict) and not has_statement_expression(size):
                    self.check_bound(size, self.constant(size), name)
            self.release([kept])
        self.check_vla_used(chain)

    def chunk_of(self, offset, chain):
        """The index of the chunk of ``chain`` that what stands at ``offset`` is made with: an array for its bound, a
        pointer for the attributes after its `*`; the chunk outside a parenthesis for the attributes that begin it."""
        inside = [i for i, d in enumerate(chain) if d["type"] == "ArrayDeclarator" and isinstance(d.get("size"), dict)
                  and (self.written_start(d["size"]) or 0) <= offset < (self.end_of(d) or 0)]
        if inside:
            return inside[0]
        starts = {i: self.start_of(d) for i, d in enumerate(chain) if d["type"] == "PointerDeclarator"}
        group = self.attribute_around_name(offset)
        begin = self.leading_attributes(group) if group is not None else offset
        if self.source[max(0, begin - 80):begin].rstrip()[-1:] == "(":
            return max((i for i, at in starts.items() if at is not None and at > offset), default=-1)
        return min((i for i, at in starts.items() if at is not None and at < offset), default=0)

    @staticmethod
    def near_attributes(held, name_at):
        """(the errors of the type attributes written among the chunks of a declarator, those of the ones after it)."""
        if name_at is None:
            return [kept[:3] for kept in held], []
        return [kept[:3] for kept in held if kept[0] < name_at], [kept for kept in held if kept[0] >= name_at]

    def check_vla_used(self, chain):
        """-Wvla (Warning: an error only under a diagnostic pragma; audit9 W 7): "variable length array used" at the
        size of every array declarator that is not an integer constant expression (BuildArrayType, the last
        chunk first), at the `[` of `[*]`."""
        if not self.diag_pragmas or not self.check_on:
            return
        for d in reversed(chain):
            if not isinstance(d, dict) or d.get("type") != "ArrayDeclarator":
                continue
            if d.get("star"):
                self.type_reject(self.declarator_mark(d, "["), "variable length array used", "warning")
            elif d.get("size") is not None and self.vla_bound(d["size"]):
                self.type_reject(self.written_start(d["size"]), "variable length array used", "warning")

    def check_declarator_shape_types(self, base, chain, name=None, specifiers=None, extras=()):
        """An array of functions or of an incomplete type, a function returning an array or a function; an
        array whose element's size is not a multiple of its alignment (``specifiers``: those of ``base``, whose
        typedef may raise the alignment — audit8 R7)."""
        self.about(None)
        if not self.check_on or base is None:
            return
        t = base
        of_base = True              # (t is ``base`` or an array of it: its base element type is ``base``)
        for index in range(len(chain) - 1, -1, -1):
            for extra in sorted((e for e in extras if e[0] > index), key=lambda e: -e[0]):
                extras.remove(extra)
                for outer in reversed(chain[extra[0] + 1:]):        # (the values of the bounds of the chunks before it)
                    size = outer.get("size") if outer["type"] == "ArrayDeclarator" and name else None
                    if isinstance(size, dict) and not has_statement_expression(size):
                        self.check_bound(size, self.constant(size), name)
                if any(d["type"] == "FunctionDeclarator" for d in chain[:extra[0]]):
                    # (made before the function's chunk: `int * __attribute__((regparm(9))) f(void, int)`)
                    own = self.acting[1] if isinstance(self.acting, tuple) else self.acting
                    self.acting_on(("specifiers", own), self.release, [extra[1][:3]])
                self.release([extra[1]])
                self.about(None)
            d = chain[index]
            kind = d["type"]
            if kind == "ArrayDeclarator":
                if self.sizeless_t(t):
                    self.type_reject(self.declarator_mark(d, "["), f"array has sizeless element type {self.show(t)}")
                    return
                if t[0] == "f":
                    self.type_reject(self.declarator_mark(d, "["), f"'{name or 'type name'}' declared as array of "
                                                                   f"functions of type {self.show(t)}")
                    return
                if self.incomplete(t):
                    self.type_reject(self.declarator_mark(d, "["), f"array has incomplete element type "
                                                                   f"{self.show(t)}")
                    return
                if t[0] == "s" and t[1] in self.flexible_records:
                    self.type_reject(self.declarator_mark(d, "["), f"{self.show(t)} may not be used as an array "
                                                                   f"element due to flexible array member", "pedantic")
                    return
                if of_base and self.check_element_alignment(base, specifiers, self.declarator_mark(d, "[")):
                    return
            elif kind == "FunctionDeclarator":
                if t[0] in ("a", "f"):
                    for outer in reversed(chain[index + 1:]):       # (BuildArrayType of the chunks before: audit9 Zc)
                        size = outer.get("size") if outer["type"] == "ArrayDeclarator" else None
                        if size is not None and not has_statement_expression(size):
                            self.check_bound(size, self.constant(size), name)
                    self.about(None)
                    what = "array" if t[0] == "a" else "function"
                    self.type_reject(self.declarator_mark(d, "("), f"function cannot return {what} type "
                                                                   f"{self.show(t)}")
                    return
                if self.half_storage_only(t):
                    self.type_reject(self.identifier_place(chain),
                                     "function return value cannot have __fp16 type; did you forget * ?")
                    return
                for p in d.get("parameters") or ():
                    self.check_half_parameter(p)        # (after the return type: GetTypeForDeclarator's chunk)
            of_base = of_base and kind == "ArrayDeclarator"
            size = d.get("size") if kind == "ArrayDeclarator" and index + 1 < len(chain) else None
            if isinstance(size, dict) and not has_statement_expression(size) and not self.names_unresolved(size):
                sized = self.value_ft(size)
                if sized is not None and not self.is_integer(sized) and sized[0] in ("b", "p", "a", "f", "s"):
                    for outer in reversed(chain[index + 1:]):       # (`int a[1.5][-1]`: the values of the bounds before it)
                        inner = outer.get("size") if outer["type"] == "ArrayDeclarator" else None
                        if isinstance(inner, dict) and not has_statement_expression(inner):
                            self.check_bound(inner, self.constant(inner), name)
                    self.about(None)
            t = self.derive_ft(t, [d])
            if t is None:
                return

    @staticmethod
    def sizeless_t(t):
        """``t`` is a sizeless builtin type (an SVE type, AArch64 only: clang_builtins.AARCH64_TYPES)."""
        if t is None or t[0] != "b" or not t[1].startswith(("__SV", "__clang_sv")):
            return False
        from orionparser.languages.c.clang_builtins import AARCH64_TYPES
        return t[1] in AARCH64_TYPES

    # -- __fp16: storage only (Clang's err_parameters_retval_cannot_have_fp16_type) -------------------------------
    def half_storage_only(self, t):
        """``t`` is `__fp16` (qualified or not) on a target whose ABI does not pass it by value (x86-64: Clang's
        allowHalfArgsAndReturns is false; ARM and AArch64 allow it)."""
        return t is not None and t[0] == "b" and t[1] == "__fp16" and self.builtin_target() == "x86"

    def identifier_place(self, chain):
        """Clang's D.getIdentifierLoc() of a declarator written as ``chain``: the declared name, or where one would
        stand in an abstract declarator (after its `*`s, or after the `(` of a lone parameter list)."""
        at = self.name_offset(chain[0]) if chain else None
        if at is not None or not chain:
            return at
        node = chain[0]
        while node.get("declarator") is not None:
            node = node["declarator"]
        if node["type"] == "FunctionDeclarator":
            at = self.declarator_mark(node, "(")
            at = None if at is None else at + 1
        else:
            at = self.end_of(node)
        while at is not None and at < len(self.source) and self.source[at].isspace():
            at += 1
        return at

    def check_knr_types(self, definition):
        """The types of the old-style parameters, as the function's type is built from them (GetTypeForDeclarator,
        after the check of the return type), in the order of the identifier list: void (at the name in the
        list), __fp16 where the target does not pass it (at the name in the declaration)."""
        if not self.check_on or not definition.get("parameterDeclarations"):
            return
        declared = {}
        self.push()                             # (a tag a bound names first is the prototype's)
        for declaration in definition["parameterDeclarations"]:
            base = self.spec_ft(declaration["specifiers"])
            for item in declaration.get("declarators") or ():
                name, pchain = self.chain(item["declarator"])
                declared.setdefault(name, (self.derive_ft(base, pchain), item))
        self.pop()
        parameters = self.chain(definition["declarator"])[1][0]["parameters"]
        self.about(None)
        for p in parameters:
            t, item = declared.get(p.get("name"), (None, None))
            if t is not None and self.void_t(t):
                self.type_reject(self.start_of(p), "argument may not have 'void' type" if len(parameters) == 1 else
                                 "'void' must be the first and only parameter if specified")
            elif self.half_storage_only(t):
                self.type_reject(self.name_offset(item["declarator"]),
                                 "parameters cannot have __fp16 type; did you forget * ?")

    def check_knr_declarations(self, definition):
        """The old-style parameter declarations of a definition as Clang acts on them while it reads them
        (Parser::ParseKNRParamDeclarations: MaybeParseGNUAttributes, then ActOnParamDeclarator for each declarator)
        — before Sema sees the function's own declarator, its implicit int, return type and attributes (audit9
        Z).  (The parser itself reports a name that is no parameter, or declared twice, a storage class.)"""
        declarations = definition.get("parameterDeclarations") or ()
        names = {p.get("name") for p in self.chain(definition["declarator"])[1][0]["parameters"]} if declarations \
            else ()
        if declarations:
            self.after_bodies(self.knr_declarations_scope, declarations, names)

    def knr_declarations_scope(self, declarations, names):
        self.push()                             # (the prototype's scope: closed before the body)
        self.walked_tags.append((len(self.tags) - 1, {}))
        try:
            self.knr_declarations_errors(declarations, names)
        finally:
            self.walked_tags.pop()
            self.pop()

    def knr_declarations_errors(self, declarations, names):
        for declaration in declarations:
            items = declaration.get("declarators") or []
            specifiers = declaration["specifiers"]
            self.check_target_type(specifiers, items[0]["declarator"] if items else None)
            if not self.check_on:
                continue
            if not items:
                self.specifier_errors(specifiers, (), names)
            for position, item in enumerate(items):
                following = items[position + 1] if position + 1 < len(items) else None
                name, chain = self.chain(item["declarator"])
                groups = self.declarator_groups(declaration, item, following)
                leading, trailing = self.attributes_beside(groups, item["declarator"])
                self.specifier_errors(specifiers if not position else (), leading, names)
                self.check_parameter_shapes(chain, names=True)
                self.bound_errors(chain, names)
                self.check_attribute_parse(trailing)
                self.acting_on(self.name_offset(item["declarator"]), self.check_knr_parameter, declaration, item,
                               following, name, chain, groups, names)

    def check_knr_parameter(self, declaration, item, following, name, chain, groups, names):
        """ActOnParamDeclarator for one declarator of an old-style parameter declaration."""
        specifiers = declaration["specifiers"]
        base = self.spec_ft(specifiers)
        for spec in specifiers:             # (ConvertDeclSpecToType)
            if isinstance(spec, dict):
                self.acting_on(("specifiers", self.acting), self.check_made_specifier, spec)
        self.about(None)
        first, last = self.type_attribute_errors(groups, chain, self.name_offset(item["declarator"]), base)
        self.release(first)
        if chain:
            if base is None:
                self.check_new_tag_element(specifiers, chain)
            near, last = self.near_attributes(last, self.name_offset(item["declarator"]))
            self.check_declarator_shape(self.defined_base(base, specifiers), chain, name, specifiers, near)
            for d in reversed(chain):
                size = d.get("size") if d["type"] == "ArrayDeclarator" else None
                if size is None or has_statement_expression(size) or self.names_any(size, names):
                    continue            # (a bound with a parameter in it: it names no node yet)
                self.vla_bound(size)
                self.check_bound(size, self.constant(size), name)
        self.release(last)
        spec, own = self.declarator_attribute_split(declaration, item, following)
        made = self.hold(self.acting_on, ("later", self.acting), self.check_parameter_specifiers, declaration, specifiers,
                         chain, spec, own)
        attributes = self.hold(self.acting_on, ("later", self.acting), self.check_attribute_sema, groups, "param",
                               self.declared_shape(base, chain), name or "", declarator=item["declarator"],
                               spec_start=self.start_of(declaration))
        rest, modes, alignas = self.parameter_attributes(made)
        self.release(rest)
        self.release(self.attributes_as_written(self.by_place(attributes, modes), alignas))

    @staticmethod
    def parameter_attributes(made):
        """The errors of check_parameter_specifiers: (those of the type, of `mode`, of `_Alignas`): ProcessDeclAttributes
        takes the last two among the other attributes."""
        alignas = [kept for kept in made if kept[1].startswith("'_Alignas'")]
        modes = [kept for kept in made if "machine mode" in kept[1] or kept[1].startswith("mode attribute")]
        return [kept for kept in made if kept not in alignas and kept not in modes], modes, alignas

    def check_parameter_specifiers(self, declaration, specifiers, chain, spec, own):
        """What the specifiers of a parameter (``declaration``: a Parameter or an old-style Declaration) and its
        type attributes (``spec`` the specifiers', ``own`` the declarator's) allow: the element type and the
        size of a vector, a machine mode; no `_Alignas`.  (Also the specifiers of a function's declaration.)"""
        self.about(declaration if declaration is not None and declaration.get("type") == "Parameter" else None)
        spec, own = list(spec), list(own)
        if any(f[1] in _SIZE_ATTRIBUTES for f in spec + own):
            tagged = next((s for s in specifiers if isinstance(s, dict) and s.get("type") in (
                "StructSpecifier", "UnionSpecifier", "EnumSpecifier")), None)
            if tagged is not None:
                written = next((f for f in spec + ([] if chain else own) if f[1] in _VECTOR_KINDS), None)
                if written is not None:
                    self.type_reject(self.attribute_name_at(written[0], written[1]),
                                     f"invalid vector element type '{self.spec_words(specifiers)}'")
                for f in spec + own if not chain or not any(f[1] in _VECTOR_KINDS for f in own) else ():
                    if f[1] == "mode" and f[2]:     # (a vector of the declared type: reported with the declarator)
                        node, at = self.lookup_tag(tagged["tag"]) if tagged["tag"] else None, self.attribute_name_at(f[0], "mode")
                        before = self.rejects_made
                        self.mode_type((node, self.derivs(chain)) if node is not None else None, f[2], at)
                        if node is None and self.rejects_made == before and (chain or tagged["type"] != "EnumSpecifier"):
                            self.type_reject(at, "mode attribute only supported for integer and floating-point types")
            else:
                named = next((s for s in specifiers if isinstance(s, dict) and s.get("type") != "AlignmentSpecifier"), None)
                words = self.spec_words(specifiers)
                plain = " ".join(w for w in words.split() if w not in _QUALS) or "int"
                found = self.lookup(named["name"]) if named is not None and named.get("type") == "TypedefName" else None
                ct = (found, ()) if found is not None else (plain, ()) if named is None else None
                typed = self.typed_specifier(specifiers)
                if typed is not None and typed[0] == "b" and not atomic_of(typed):
                    ct = (typed[1], ())
                elif typed is not None or named is not None and (named.get("type") == "AtomicType" or named.get(
                        "type") == "GNUTypeof" and named["operand"].get("type") == "TypeName"
                        and self.defines_tag(named["operand"]["specifiers"])):
                    # (of an enumeration defined there too: `_Atomic(enum { A })`, its type not made yet)
                    written = next((f for f in spec + ([] if chain else own) if f[1] in _VECTOR_KINDS), None)
                    if written is not None:
                        shown = self.show(typed) if typed is not None else f"'{self.raw(named)}'"
                        self.type_reject(self.attribute_name_at(written[0], written[1]),
                                         f"invalid vector element type {shown}")
                mode = next((f for f in spec + own if f[1] == "mode" and f[2]), None)
                whole = self.derive_ft(typed, chain) if typed is not None and mode is not None else None
                if whole is not None and (whole[0] in ("p", "a", "s", "f") or atomic_of(whole)) and ct is None:
                    self.type_reject(self.attribute_name_at(mode[0], "mode"),
                                     "mode attribute only supported for integer and floating-point types")
                if ct is not None:
                    self.decl_chain = chain
                    self.typed_by_attributes((ct[0], self.derivs(chain) + ct[1]), spec, own, len(self.derivs(chain)),
                                             words)
                    self.decl_chain = None
        aligned = next((s for s in specifiers if isinstance(s, dict) and s.get("type") == "AlignmentSpecifier"), None)
        if aligned is not None and declaration is not None:
            at = self.keyword_in(self.start_of(declaration), ("_Alignas",), self.end_of(declaration))
            self.type_reject(at, "'_Alignas' attribute cannot be applied to a function parameter")

    def type_begin(self, type_name):
        """Where a type name begins for Clang (TypeLoc): at its type specifier, after the `_Alignas( )`, the qualifiers and
        the attributes before it."""
        at = self.start_of(type_name)
        for spec in type_name["specifiers"] if at is not None else ():
            if isinstance(spec, dict) and spec.get("type") == "AlignmentSpecifier" and self.end_of(spec) is not None:
                after = self.end_of(spec)
            elif spec in ("const", "volatile", "restrict") and self.source.startswith(spec, at):
                after = at + len(spec)
            else:
                break
            while self.source[after:after + 1].isspace() or self.attribute_at(after):
                after = after + 1 if self.source[after].isspace() else self.attribute_end(after)
            at = after
        return at

    def typed_specifier(self, specifiers):
        """The type of specifiers that name one in parentheses (`__typeof__( )`, `_Atomic( )`), else None."""
        return self.spec_ft(specifiers) if any(isinstance(s, dict) and s.get("type") in ("GNUTypeof", "AtomicType")
                                               for s in specifiers) else None

    def check_alignas_subject(self, specifiers, storage=()):
        """`_Alignas` in the specifiers of a function or a typedef, or of a `register` variable (Sema::
        ProcessDeclAttributes, before the redeclaration checks): at the `_Alignas`; audit9 Zc."""
        found = next((s for s in specifiers or () if isinstance(s, dict) and s.get("type") == "AlignmentSpecifier"),
                     None)
        if found is not None and self.check_on:
            self.about(None)
            self.type_reject(self.start_of(found), "'_Alignas' attribute cannot be applied to a variable with "
                             "'register' storage class" if "register" in storage else
                             "'_Alignas' attribute only applies to variables and fields")

    def names_any(self, e, names):
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get("type") == "Identifier" and x.get("name") in names:
                    return True
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
        return False

    def check_half_parameter(self, p):
        """A parameter of type `__fp16` (not a pointer; an array parameter is a pointer): Clang's CheckParameter."""
        if p.get("type") != "Parameter":
            return
        name, pchain = self.chain(p.get("declarator"))
        t = self.derive_ft(self.spec_ft(p["specifiers"]), pchain) if self.builtin_target() == "x86" else None
        if not self.half_storage_only(t):
            return
        at = self.name_offset(p["declarator"]) if p.get("declarator") is not None else None
        if at is None:
            at = self.identifier_place(pchain) if pchain else self.end_of(p)
            while at is not None and at < len(self.source) and self.source[at].isspace():
                at += 1
        self.type_reject(at, "parameters cannot have __fp16 type; did you forget * ?")

    # -- array elements: their size a multiple of their alignment (audit8 R7) --------------------------------
    def check_element_alignment(self, base, specifiers, at):
        """Clang's checkArrayElementAlignment (BuildArrayType, after the element's completeness): the size of the
        base element type of an array must be a multiple of its alignment — ``typedef char C8
        __attribute__((aligned(8))); C8 a[3];`` is "size of array element of type 'C8' (aka 'char') (1 bytes)
        isn't a multiple of its alignment (8 bytes)" at the ``[``.  True when it was reported."""
        found = self.specifier_layout(specifiers) if specifiers is not None else None
        spelled = found[2] if found is not None else None
        if found is None:
            found = self.ft_layout(base)
        if found is None:
            return False
        size, align = found[0], found[1]
        if not isinstance(size, int) or not isinstance(align, int) or not align or size % align == 0:
            return False
        shown = self.show(base)
        if spelled and f"'{spelled}'" != shown:
            shown = f"'{spelled}' (aka {shown})"
        self.type_reject(at, f"size of array element of type {shown} ({size} bytes) isn't a multiple of its "
                             f"alignment ({align} bytes)")
        return True

    def specifier_layout(self, specifiers, depth=0):
        """(size, alignment, spelling) of the type named by declaration specifiers when a typedef (or a typeof of
        one, or of an object declared with one) decides it — the alignment ``aligned`` gives a typedef is not in
        the full type — or None."""
        if not specifiers or depth > 8:
            return None
        quals = [s for s in specifiers if isinstance(s, str) and s == "_Atomic"]
        for spec in specifiers:
            if not isinstance(spec, dict):
                continue
            kind = spec.get("type")
            if kind == "TypedefName":
                node = self.lookup(spec["name"])
                if node is None or node not in self.typedef_ct:
                    return None
                found = self.evaluator.size_align((node, ()))
                if found is None:
                    return None
                if quals:
                    found = self.atomic_layout(found)
                return found[0], found[1], spec["name"]
            if kind == "GNUTypeof":
                operand = spec.get("operand")
                if not isinstance(operand, dict) or quals:
                    return None
                if operand.get("type") == "TypeName":
                    if self.chain(operand.get("declarator"))[1]:
                        return None
                    inner = self.specifier_layout(operand.get("specifiers"), depth + 1)
                    return None if inner is None else (inner[0], inner[1], f"typeof({inner[2]})")
                typed = self.evaluator.type_of(operand)
                if typed is None or typed[0] is None or typed[0][1] or not isinstance(typed[0][0], int) \
                        or typed[0][0] not in self.typedef_ct:
                    return None
                found = self.evaluator.size_align(*typed)
                return None if found is None else (found[0], found[1], None)
            if kind == "AtomicType":
                target = spec.get("target") or {}
                if self.chain(target.get("declarator"))[1]:
                    return None
                inner = self.specifier_layout(target.get("specifiers"), depth + 1)
                if inner is None:
                    return None
                found = self.atomic_layout(inner)
                return found[0], found[1], None
        return None

    def ft_layout(self, t):
        """(size, alignment) in bytes of a full type that is not an array or a function, or None."""
        if t is None:
            return None
        ev = self.evaluator
        if t[0] == "p":
            found = ev.layout["pointer"]
        elif t[0] == "b":
            found = ev.scalar_layout(t[1])
        elif t[0] in ("s", "e"):
            found = ev.size_align((t[1], ()))
        else:
            return None
        if found is not None and "_Atomic" in quals_of(t):
            found = self.atomic_layout(found)
        return found

    def atomic_layout(self, found):
        """Clang's ASTContext::getTypeInfo of an AtomicType: an empty type takes a byte; a type no wider than
        the target's MaxAtomicPromoteWidth has its size rounded up to a power of 2 and that as its alignment."""
        size, align = found[0], found[1]
        if not isinstance(size, int) or not isinstance(align, int):
            return found
        if not size:
            size = 1
        elif size <= self.max_atomic_promote():
            width = 1
            while width < size:
                width *= 2
            size = align = width
        return (size, align) + tuple(found[2:])

    @staticmethod
    def max_atomic_promote():
        """MaxAtomicPromoteWidth in bytes: 16 on x86-64 and AArch64, 8 on 32-bit ARM (clang 18 Targets)."""
        from orionparser.languages.c.targets import target_arch
        return 8 if target_arch() == "arm" else 16

    def check_parameter_shapes(self, chain, depth=0, names=False):
        """The parameters of the function declarators in ``chain`` (in the order they are written: from the name
        outwards), each as Clang's ActOnParamDeclarator builds its type — an array of an incomplete type (`struct
        S a[]` with S not defined, `void a[]`, `int a[][]`) is an error at its `[` though the parameter becomes a
        pointer (audit7 R8); the parameters of a function declarator inside a parameter first.  ``names``: the
        parameters of a declared function (``chain[0]``) are checked for a redefinition too, after each one's
        type ("redefinition of parameter")."""
        if not self.check_on or depth > 20:
            return
        if all(d["type"] in ("PointerDeclarator", "ArrayDeclarator") for d in chain):
            return
        self.after_bodies(self.parameter_lists_shapes, chain, depth, names)

    def after_bodies(self, check, *args):
        """Run ``check``, which looks at parameters before the builder makes their types; when it finds an error, those in
        the bodies of the tags defined before that place come first (`int f(enum { Q = 1 / 0 } x __attribute__((aligned(
        u))));`); spec 12.22.24 L5.  With ``define_bodies`` they are looked at though nothing else is wrong
        (build_c_graph: in a builder of its own, whose graph is not used)."""
        if self.walked_tags:
            check(*args)
            return
        once = [(name, self.__dict__[name].copy()) for name in _READ_ONCE if self.__dict__.get(name)]
        self.walked_bodies = []
        made = self.hold(check, *args)

        def again():                # (each operand built: what the first look does not know in them)
            for name in _READ_ONCE:
                if name in self.__dict__:
                    self.__dict__[name].clear()
            for name, before in once:
                self.__dict__[name].update(before)
            self.walked_bodies, self.whole_operands = [], True
            try:
                return self.hold(check, *args)
            finally:
                self.whole_operands = False
        if made and not self.whole_operands:
            made = again()          # (it may come before)
        bodies, self.walked_bodies = self.walked_bodies, []
        self.prototype_bodies |= bool(bodies)
        if made or bodies and self.define_bodies:
            # (an error of the declarator's Sema: the specifiers before its name are read)
            acting = made[0][3] if made and len(made[0]) > 3 else None
            named = acting[1] if isinstance(acting, tuple) else acting
            named = self.nameless_ends.get(named, named)        # (a parameter without a name: its specifiers are read)
            reached = max(made[0][0], named or 0) if made else 0
            def define():
                opened = []                         # (the parameter lists each stands in: their scopes)
                try:
                    for spec, lists in bodies:
                        if made and (self.start_of(spec) or 0) >= reached or id(spec) in self.defined_tags:
                            continue
                        while len(opened) > len(lists) or any(a is not b for a, b in zip(opened, lists)):
                            self.pop()
                            opened.pop()
                        for scope in lists[len(opened):]:
                            self.push()
                            opened.append(scope)
                        saved_scope, self.prototype_scope = self.prototype_scope, len(self.scopes) - 1
                        try:
                            self.acting_on(None, self.tag, spec)
                        finally:
                            self.prototype_scope = saved_scope
                finally:
                    for _ in opened:
                        self.pop()
            found = self.hold(define)
            if found and not made and not self.whole_operands:
                # (`int b[--ks % (enum { QA })1]`: what stands before that body, in the expression that holds it)
                self.release([kept for kept in again() if self.found_in(kept)[1] <= found[0][0]])
            self.release(found)
            self.release(made)

    def attributes_before_parameters(self, chain, groups):
        """Check the arguments of the attributes among ``groups`` written before the first parameter list of the declarator
        ``chain`` (`int * __attribute__((alias(1))) (*x)(int a, int a);`: read first); the others."""
        first = next((self.declarator_mark(d, "(") for d in chain if d["type"] == "FunctionDeclarator"), None)
        if first is None or not groups or groups[0] > first:
            return groups
        self.check_attribute_parse([g for g in groups if g < first])
        return [g for g in groups if g > first]

    def parameter_lists_shapes(self, chain, depth, names):
        for d in chain:
            if d["type"] in ("PointerDeclarator", "ArrayDeclarator"):
                continue
            seen = set()                        # (every parameter list: `int (*a)(int x, int x)`; audit9 Zc)
            # (in the prototype's scope, as function_ft reads them: a tag defined in a parameter is its own)
            self.push()
            self.walked_tags.append((len(self.tags) - 1, {}))
            try:
                if self.parameters_shapes(d, seen, depth) is False:
                    return
            finally:
                self.walked_tags.pop()
                self.pop()

    def parameters_shapes(self, d, seen, depth):
        """check_parameter_shapes for the parameters of one function declarator; False after a redefinition."""
        for p in d.get("parameters") or ():
            if p.get("type") == "Parameter":
                name, pchain = self.chain(p.get("declarator"))
                groups = self.parameter_groups(d, p)
                leading, trailing = self.attributes_beside(groups, p.get("declarator"))
                names = {self.chain(q.get("declarator"))[0] for q in d["parameters"] if q.get("type") == "Parameter"}
                self.specifier_errors(p["specifiers"], leading, names)
                trailing = self.attributes_before_parameters(pchain, trailing)
                self.check_parameter_shapes(pchain, depth=depth + 1)
                self.bound_errors(pchain, names)
                self.check_attribute_parse(trailing)
                at = self.name_offset(p["declarator"]) if p.get("declarator") is not None else None
                if at is None:
                    self.nameless_ends[self.start_of(p)] = self.end_of(p)
                self.acting_on(at if at is not None else self.start_of(p), self.check_parameter_declarator, p, name,
                               pchain, groups, names)
            elif p.get("type") == "Identifier":
                name, at = p["name"], self.start_of(p)
            else:
                continue
            if seen is not None and name is not None:
                if name in seen:
                    self.about(None)
                    self.acting_on(at, self.type_reject, at, f"redefinition of parameter '{name}'")
                    return False
                seen.add(name)
        return True

    def check_parameter_declarator(self, p, name, pchain, groups, names):
        """ActOnParamDeclarator for one parameter of a parameter type list: its type, specifiers, attributes."""
        for spec in p["specifiers"]:                    # (ConvertDeclSpecToType)
            if isinstance(spec, dict):
                self.acting_on(("specifiers", self.acting), self.check_made_specifier, spec)
        self.about(None)
        first, last = self.type_attribute_errors(groups, pchain, self.name_offset(p["declarator"])
                                                 if p.get("declarator") is not None else None,
                                                 self.spec_ft(p["specifiers"]) if groups else None)
        # (the specifiers' own: a vector of a wrong size is with the specified type, before the chunks)
        name_at = self.name_offset(p["declarator"]) if p.get("declarator") is not None else None
        made = self.hold(self.check_parameter_specifiers, p, p["specifiers"], pchain, *(
            self.declarator_attribute_split(p, p) if groups else ((), ())))
        begun = name_at
        if begun is None:               # (a parameter without a name: those before its declarator)
            begun = self.declarator_begin(p["declarator"]) if p.get("declarator") is not None else self.end_of(p)
        specified = [kept for kept in made if begun is not None and kept[0] < begun and "vector" in kept[1]]
        early, last = self.with_chunks(specified, last, pchain, name_at)
        for kept in self.in_place(first, early):
            if kept in first and name_at is not None:
                self.release([kept])
                continue
            self.acting_on(("specifiers", name_at if name_at is not None else self.start_of(p)), self.release, [kept[:3]])
        if pchain:
            base = self.spec_ft(p["specifiers"])
            if base is None:
                self.check_new_tag_element(p["specifiers"], pchain)
            near, last = self.near_attributes(last, name_at)
            if near:                    # (two attributes of one chunk: as written)
                vectors = [kept for kept in made if kept not in specified and "vector" in kept[1]
                           and self.chunk_attribute(kept[0], pchain)]
                near = self.in_place([kept[:3] for kept in vectors], near)
                specified += vectors
            self.check_declarator_shape(self.defined_base(base, p["specifiers"]), pchain, name, p["specifiers"], near)
            for d in reversed(pchain):
                size = d.get("size") if d["type"] == "ArrayDeclarator" else None
                if size is not None and not has_statement_expression(size) and not self.names_any(size, names):
                    self.vla_bound(size)
                    self.check_bound(size, self.constant(size), name)    # (before the function's own Sema: audit9 Zc)
        rest, modes, alignas = self.parameter_attributes([kept for kept in made if kept not in specified])
        if last:                        # (two attributes of the type after the name: as written)
            vectors = [kept for kept in rest if "vector" in kept[1]]
            rest = [kept for kept in rest if kept not in vectors]
            last = self.in_place(self.hold(self.type_attributes, name_at, self.release, vectors), list(last))
        self.release(last)
        # (the attributes after the name: once the declarator's type is made, `int f(int x(void a, int b)
        # __attribute__((aligned(3))));`; spec 12.22.22)
        self.abstract_end = self.end_of(p["declarator"]) if p.get("declarator") is not None else None
        self.type_attributes(name_at, self.release, rest)
        attributes = self.hold(self.type_attributes, name_at, self.check_attribute_sema, groups, "param",
                               self.declared_shape(self.spec_ft(p["specifiers"]), pchain), name or "",
                               declarator=p.get("declarator"), spec_start=self.start_of(p)) if groups else []
        attributes = self.by_place(attributes, self.hold(self.type_attributes, name_at, self.release, modes))
        self.release(self.attributes_as_written(attributes, self.hold(self.type_attributes, name_at, self.release, alignas)))

    def defined_base(self, base, specifiers):
        """``base``, or a complete type in place of the structure the specifiers define, which is not made yet."""
        if base is None and any(isinstance(s, dict) and s.get("type") in self._TAGGED and (
                s.get("members") is not None or s.get("enumerators") is not None) for s in specifiers):
            return B("int")
        return base

    def declared_shape(self, base, chain):
        """The type of a parameter for the checks of its attributes: a pointer or a function is one though the structure
        its specifiers define is not made yet (`int f(struct s { int m; } *x(void) __attribute__((nonnull(9))));`)."""
        if base is None and chain and chain[0]["type"] in ("PointerDeclarator", "FunctionDeclarator"):
            base = B("int")
        return self.derive_ft(base, chain)

    def check_new_tag_element(self, specifiers, chain):
        """`void f(struct S a[]);` with no `struct S` in scope: the parameter declares a new, incomplete
        `struct S` (prototype scope), and an array of it is Clang's "array has incomplete element type"."""
        spec = next((s for s in specifiers if isinstance(s, dict) and
                     s.get("type") in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier")), None)
        if spec is None or not spec.get("tag") or chain[-1]["type"] != "ArrayDeclarator":
            return
        body = spec.get("enumerators") if spec["type"] == "EnumSpecifier" else spec.get("members")
        if body is not None or spec.get("fixedType") is not None or not self.undefined_tag(spec["tag"]):
            return
        keyword = {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}[spec["type"]]
        self.about(None)
        self.type_reject(self.declarator_mark(chain[-1], "["),
                         f"array has incomplete element type '{keyword} {spec['tag']}'")

    def check_definition_parameter(self, var, param, src, name):
        """A parameter of a function definition whose type is an incomplete struct / union / enum (Clang's
        CheckParmsForFunctionDef: "variable has incomplete type", at the parameter's name, or where it would be)."""
        self.about(None)
        t = self.var_ft.get(var)
        if not self.check_on or t is None or t[0] not in ("s", "e") or not self.incomplete(t):
            return
        if param.get("type") == "Identifier":
            declarator = src.get("declarator") if src is not param else None
            at = self.name_offset(declarator) if isinstance(declarator, dict) else self.start_of(param)
        elif param.get("declarator") is not None and name is not None:
            at = self.name_offset(param["declarator"])
        else:
            at = self.end_of(param)
            while at is not None and at < len(self.source) and self.source[at].isspace():
                at += 1
        self.type_reject(at, f"variable has incomplete type {self.show(t)}")

    def check_definition_result(self, name, returned, definition):
        """The result type of a function definition is complete or void (C17 6.9.1p3, Clang's ActOnStartOfFunctionDef:
        after the redeclaration checks, before those of the parameters), at the function's name; audit9 Z."""
        self.about(None)
        if self.check_on and returned is not None and returned[0] in ("s", "e") and self.incomplete(returned):
            self.type_reject(self.name_offset(definition["declarator"]),
                             f"incomplete result type {self.show(returned)} in function definition")

    cast_types = None       # {id(type name): the cast expression it is the target of}

    def made_with(self, type_name):
        """The node a type name's type is made with: the cast (ActOnCastExpr, once the operand is read: `(int [-1])(y.m)
        5`), else the type name, once its `)` is read; spec 12.22.25 M2.  (A typo in the operand is corrected later.)"""
        cast = (self.cast_types or {}).get(id(type_name))
        if cast is None:
            return type_name
        operand = cast["operand"] if cast.get("type") == "CastExpression" else cast["arguments"][1]     # (`__builtin_bit_cast`)
        if operand.get("type") == "CallExpression" and operand["callee"].get("type") == "Identifier":
            operand = operand["arguments"]          # (a function that is not declared is no typo: reported at its `(`)
        return type_name if self.names_unresolved(operand) else cast

    def check_type_name(self, type_name, bounds=()):
        if not self.check_on or not isinstance(type_name, dict):
            return
        _, chain = self.chain(type_name.get("declarator"))
        leading, trailing = self.type_name_groups(type_name)
        self.check_attribute_parse(leading)
        later = self.attributes_before_parameters(chain, trailing)
        self.check_parameter_shapes(chain)
        self.check_attribute_parse(later)
        if self.start_of(type_name) in self.unmade_type_names:
            return
        end = self.end_of(type_name)
        begin = self.declarator_begin(type_name["declarator"]) if type_name.get("declarator") is not None else end
        first, last = self.type_attribute_errors(leading + trailing, chain, end if begin is None else begin,
                                                 self.spec_ft(type_name["specifiers"]), abstract=True) \
            if leading or trailing else ((), ())
        if leading:
            typed = self.typed_specifier(type_name["specifiers"])
            vector = next((f for f in self.type_name_attributes(type_name) if f[1] in _VECTOR_KINDS), None)
            if vector is not None and typed is not None and (typed[0] != "b" or atomic_of(typed)):
                first = [*first, *self.hold(self.type_reject, self.attribute_name_at(vector[0], vector[1]),
                                            f"invalid vector element type {self.show(typed)}")]
        made = self.__dict__.setdefault("vector_type_names", set())
        if any(f[1] in _VECTOR_KINDS for f in self.type_name_attributes(type_name)) and id(type_name) not in made \
                and not self.defines_tag(type_name):
            made.add(id(type_name))                     # (once: type names nest)
            self.type_name(type_name)                   # (the specified type: a vector of a wrong size)
        for spec in type_name["specifiers"]:            # (ConvertDeclSpecToType)
            if isinstance(spec, dict):
                self.release([(*kept[:2], self.made_with(type_name), *kept[3:]) if kept[2] is spec else kept
                              for kept in self.hold(self.check_made_specifier, spec)])
        self.release([(*kept[:2], self.made_with(type_name)) for kept in first])
        base, last = self.spec_ft(type_name["specifiers"]), list(last)
        if base is None and chain:              # (`sizeof(enum e [2])` in an attribute: the tag is not declared there)
            self.check_new_tag_element(type_name["specifiers"], chain)
        if (leading or trailing) and chain:
            for f in [f for found in self.type_name_attribute_split(type_name) for f in found if f[1] in _VECTOR_KINDS]:
                # (a vector attribute in a declarator chunk of the type name: a vector of the type there — Clang's
                # BuildVectorType, "invalid vector element type", at the attribute's name; audit9 X R-C)
                counts = [len(item["args"] or ()) for item in self.attribute_group(f[0]) if item["name"] == f[1]]
                index = self.chunk_of(f[0], chain) if self.chunk_attribute(f[0], chain) and counts[:1] == [1] else -1
                t = self.derive_ft(base, chain[index:]) if index >= 0 else None
                if t is not None and t[0] in ("p", "a", "f"):
                    last += self.hold(self.type_reject, self.attribute_name_at(f[0], f[1]),
                                      f"invalid vector element type {self.show(t)}")
                    last.sort(key=lambda kept: kept[0])
                    break
        if last and not bounds:             # (the builder's: it looks at them later)
            bounds = [kept for d in chain if d["type"] == "ArrayDeclarator" and isinstance(d.get("size"), dict)
                      and not has_statement_expression(d["size"]) for kept in self.hold(
                          self.check_bound, d["size"], self.constant(d["size"]), "")]
        made = self.hold(self.check_declarator_shape, base, chain, specifiers=type_name["specifiers"],
                         held=[*bounds, *last])
        for kept in made:                                               # (once its `)` is read)
            specified = isinstance(kept[3], tuple) and kept[3][0] == "specifiers"
            self.acting_on(kept[3] if specified else self.acting, self.release, [
                (*kept[:2], self.made_with(type_name))])

    # -- objects -----------------------------------------------------------------------------------------------
    def check_object_type(self, node, name, offset, t, storage, init, chain):
        """A variable of incomplete type (C17 6.7p7, 6.9.2p3): void; a struct / union not defined (a file-scope
        tentative definition: at the end of the unit, if it is still not defined); an array without length and
        without initializer in a block."""
        void = t is not None and self.void_t(t)
        self.about(None if void else init, written=True)          # (with an initializer: once it is read, audit9 Zg)
        if not self.check_on or t is None or offset is None:
            return
        extern = storage == "extern"
        if self.sizeless_t(t) and (self.fn is None or storage in ("static", "extern", "_Thread_local")):
            self.type_reject(offset, f"non-local variable with sizeless type {self.show(t)}")
            return
        if extern and init is None:
            return
        if self.void_t(t):
            self.type_reject(offset, f"variable has incomplete type {self.show(t)}")
            return
        if t[0] in ("s", "e") and not self.nodes[t[1]].get("is_complete"):
            if self.fn is None and init is None:
                self.tentative.append((t, name, offset))
            elif init is None or init.get("type") != "InitializerList" or t[0] == "e":
                self.reject_before_typos(offset, f"variable has incomplete type {self.show(t)}")
            return
        if t[0] == "a" and t[2] is None and init is None and self.fn is not None and not extern:
            self.type_reject(offset, "definition of variable with array type needs an explicit size or an "
                                     "initializer")

    def finish_checks(self):
        """Clang's ActOnEndOfTranslationUnit: tentative definitions whose type was never completed (after every
        syntax error: none when the errors before one are looked for — audit8 R20)."""
        if getattr(self.unit, "collected_semantic", None) is not None:
            return
        for t, name, offset in self.tentative:
            if not self.nodes[t[1]].get("is_complete"):
                self.about(None)
                self.type_reject(offset, f"tentative definition has type {self.show(t)} that is never completed")
        self.unused_file_scope()

    def check_vla_initializer(self, chain, init, name_at):
        """`int a[n] = {…}` (C17 6.7.9p3): "variable-sized object may not be initialized", at the length — without
        braces (`char s[n] = "ab";`) at the name."""
        self.about(init)
        if not self.check_on or init is None or init.get("type") == "InitializerList" and not init["elements"]:
            return                      # (`= {}`, of C23, is allowed)
        for d in chain:
            if d["type"] != "ArrayDeclarator":
                return
            size = d.get("size")
            if size is not None and not isinstance(self.constant(size), int) and self.ice_problem(size) == "error":
                self.type_reject(self.written_start(size) if init.get("type") == "InitializerList" else name_at,
                                 "variable-sized object may not be initialized")
                return

    def check_vla_compound_literal(self, e):
        self.about(e)
        if not self.check_on:
            return
        for d in self.chain(e["target"].get("declarator"))[1]:
            if d["type"] != "ArrayDeclarator":
                return
            size = d.get("size")
            if size is not None and not isinstance(self.constant(size), int) and self.ice_problem(size) == "error":
                self.type_reject(self.start_of(e), "variable-sized object may not be initialized")
                return

    def check_initializer_allowed(self, name, offset, what, init=None):
        """An initializer on a function or a typedef (Clang: "illegal initializer"), on a block-scope `extern`:
        once ``init`` is read (AddInitializerToDecl; audit9 Zg)."""
        if init is not None and what != "extern" and self.check_on:
            self.build_dropped_initializer(init)
        self.about(init, written=True)
        self.reject_before_typos(offset, "declaration of block scope identifier with linkage cannot have an initializer"
                                 if what == "extern" else "illegal initializer (only variables can be initialized)")

    def reject_before_typos(self, offset, message):
        """An error Clang makes with the initializer it is about read but its delayed typos not corrected yet
        (AddInitializerToDecl: `int x(void) = u;`, `struct q x = u;`; audit9 Zg)."""
        saved, self.before_typos = getattr(self, "before_typos", False), True
        try:
            self.type_reject(offset, message)
        finally:
            self.before_typos = saved

    def build_dropped_initializer(self, init):
        """The initializer of a function or a typedef is in no graph, but its own errors come before the one about it."""
        pending = [init]
        saved = self.owner
        if self.owner is None:
            self.owner = (self.placed(init)[0], "initializer")
        while pending:
            item = pending.pop(0)
            if item.get("type") == "InitializerList":
                pending[:0] = [e["value"] if e.get("type") == "DesignatedInitializer" else e for e in item["elements"]]
            else:
                self.acting_on(None, self.expr, item)
        self.owner = saved

    # -- parameters --------------------------------------------------------------------------------------------
    def check_parameter_names(self, function):
        """Two parameters of one function with the same name (Clang: "redefinition of parameter")."""
        self.about(None)
        if not self.check_on or function is None or function.get("type") != "FunctionDeclarator":
            return
        seen = set()
        for p in function.get("parameters") or ():
            if p.get("type") == "Identifier":
                name, at = p["name"], self.start_of(p)
            elif p.get("type") == "Parameter" and p.get("declarator") is not None:
                name, _ = self.chain(p["declarator"])
                at = self.name_offset(p["declarator"])
            else:
                continue
            if name is None:
                continue
            if name in seen:
                self.acting_on(at, self.type_reject, at, f"redefinition of parameter '{name}'")
                return
            seen.add(name)

    def check_void_variable(self, t, name_offset, storage, init):
        """A variable of type void (CheckVariableDeclarationType: before its initializer, unlike the other incomplete
        types; an `extern` one may be declared); audit9 Zg."""
        if self.check_on and t is not None and self.void_t(t) and "extern" not in storage:
            self.about(None)
            self.type_reject(name_offset, f"variable has incomplete type {self.show(t)}")

    def check_thread_local_function(self, decl, name_offset):
        self.about(None)
        at = self.keyword_in(decl, ("_Thread_local", "__thread"), name_offset)
        if at is not None:
            self.type_reject(at, f"'{self.source[at:at + (13 if self.source.startswith('_Thread', at) else 8)]}' "
                                 f"is only allowed on variable declarations")

    # -- members -----------------------------------------------------------------------------------------------
    def check_member(self, owner, name, t, offset, chain, width, width_value, member_offset, seen):
        """One member of a struct / union: a function, an incomplete type (a flexible array member is checked at
        the end), the type of a bit-field and its width, a duplicate name.  ``seen``: names so far."""
        self.about(None)
        if not self.check_on:
            return
        if name is not None and name in seen:
            self.type_reject(offset, f"duplicate member '{name}'")
            return
        if t is None:
            return
        if t[0] == "f" and width is None:
            return                      # (ActOnFields, at the end of the struct: check_flexible_members)
        if self.sizeless_t(t):
            self.type_reject(offset, f"field has sizeless type {self.show(t)}")
            return
        if t[0] != "a" and self.incomplete(t):
            self.type_reject(offset, f"field has incomplete type {self.show(t)}")
            return
        if width is not None:
            integer = self.integer_name(t) if not atomic_of(t) else None        # (`_Atomic(int) x : 2`)
            if integer is None and (t[0] != "e" or atomic_of(t)):
                if t[0] in ("e",) or t[0] in ("b", "p", "s", "a", "f"):
                    self.type_reject(offset if name else member_offset,
                                     f"bit-field '{name}' has non-integral type {self.show(t)}" if name else
                                     f"anonymous bit-field has non-integral type {self.show(t)}")
                return
            if width_value is not None:
                self.about(width)           # (a construct that holds the width: what Clang reports inside it comes first - audit9 T)
                self.check_bitfield_exceeds(name, t, width_value, offset, member_offset)

    def check_bitfield_exceeds(self, name, t, width_value, offset, member_offset):
        """VerifyBitField: a width wider than the bit-field's integer type."""
        if t is None or not self.check_on:
            return
        integer = self.integer_name(t)
        bits = 1 if integer == "_Bool" else self.int_bits(integer) if integer else None
        if isinstance(width_value, int) and bits is not None and width_value > bits:
            unit = "bit" if bits == 1 else "bits"
            self.type_reject(offset if name else member_offset,
                             f"width of bit-field '{name}' ({width_value} bits) exceeds the width of its type "
                             f"({bits} {unit})" if name else
                             f"width of anonymous bit-field ({width_value} bits) exceeds the width of its type "
                             f"({bits} {unit})")

    def check_flexible_members(self, owner, keyword, members):
        """At the end of a struct / union (Clang's ActOnFields): an array without length is allowed as the last
        member of a struct that has another named member."""
        self.about(self.member_spec)            # (once the `}` is read)
        if not self.check_on:
            return
        for index, (name, t, offset) in enumerate(members):
            if t is not None and t[0] == "f":
                self.type_reject(offset, f"field '{name}' declared as a function")
                return
            if t is not None and t[0] == "s" and t[1] in self.flexible_records:
                # (a member whose type has a flexible array member makes one of the record too: Clang's ActOnFields)
                self.flexible_records.add(owner)
                if keyword == "struct" and offset is not None:
                    if index != len(members) - 1:
                        self.type_reject(offset, f"field '{name}' with variable sized type {self.show(t)} not at the "
                                                 f"end of a struct or class is a GNU extension", "pedantic")
                    else:
                        self.type_reject(offset, f"'{name}' may not be nested in a struct due to flexible array "
                                                 f"member", "pedantic")
                    return
                continue
            if t is None or t[0] != "a" or t[2] is not None:
                continue
            if keyword == "struct" and index == len(members) - 1:
                self.flexible_records.add(owner)
            if keyword == "union":
                self.type_reject(offset, f"flexible array member '{name}' in a union is not allowed")
            elif index != len(members) - 1:
                self.type_reject(offset, f"flexible array member '{name}' with type {self.show(t)} is not at the "
                                         f"end of struct")
            elif not any(n for n, _, _ in members[:index]):
                self.type_reject(offset, f"flexible array member '{name}' not allowed in otherwise empty struct")
            return

    def check_anonymous_member(self, nested, seen):
        """A member of an anonymous struct / union named like an earlier member of the enclosing one."""
        self.about(None)
        if not self.check_on:
            return
        for inner_name, inner in self.fields.get(nested, ()):
            if inner_name is not None and inner_name in seen:
                self.type_reject(self.field_offsets.get(inner), f"member of anonymous "
                                                                f"{self.nodes[nested].get('category')} redeclares "
                                                                f"'{inner_name}'")
                return

    def check_enumerator_name(self, name, offset):
        self.about(None)
        if not self.check_on:
            return
        previous = self.scopes[-1].get(name)
        if previous is not None and self.nodes[previous].get("role") == "enumerator":
            self.type_reject(offset, f"redefinition of enumerator '{name}'")

    # -- tags --------------------------------------------------------------------------------------------------
    def tag_name_offset(self, spec):
        start = self.start_of(spec)
        if start is None or not spec.get("tag"):
            return start
        import re
        m = re.compile(r"\b" + re.escape(spec["tag"]) + r"\b").search(self.source, start)
        return m.start() if m else start

    def check_tag(self, spec, keyword, standalone):
        """`struct S` / `union S` / `enum S` again: a second definition in one scope, a different kind of tag."""
        self.about(None)
        tag = spec.get("tag")
        if not self.check_on or not tag:
            return
        body = spec.get("members") if keyword != "enum" else spec.get("enumerators")
        same_scope = self.tags[-1].get(tag)
        if same_scope is None and body is not None and self.param_scope is not None \
                and not (self.cur_definition or {}).get("parameterDeclarations") \
                and len(self.scopes) - 1 == self.param_scope + 1 and len(self.tags) > 1:
            same_scope = self.tags[-2].get(tag)     # (the outermost block of the body is the parameters' scope)
        found = same_scope if (body is not None or standalone) else self.lookup_tag(tag)
        if found is None:
            return
        data = self.nodes[found]
        if data.get("category") != keyword:
            if getattr(self, "in_evaluator", 0):
                return          # (a type name read again, out of its scope: `int f(enum t { A } x, int y[sizeof(enum t)]);`)
            # (as the specifiers are read, before the declarator: `int f(enum s x[*u]);`)
            self.acting_on(None, self.type_reject, self.start_of(spec), f"use of '{tag}' with tag type that does not "
                                                                        f"match previous declaration")
            return
        defined = found in self.enum_defined if keyword == "enum" else data.get("is_complete")
        if body is not None and defined and len(self.scopes) - 1 not in (self.param_scope, self.prototype_scope):
            # (in a function prototype's scope — the parameters of a definition — a tag may be defined again:
            # Sema::ActOnTag's isFunctionPrototypeScope; audit9 Z)
            self.type_reject(self.tag_name_offset(spec), f"redefinition of '{tag}'")

    # -- sizeof ------------------------------------------------------------------------------------------------
    def check_sizeof_complete(self, e, op, operand, operand_ct=None, at=None):
        self.about(e)
        if not self.check_on:
            return
        if operand.get("type") != "TypeName" and self.is_bitfield(self.strip_to_written(operand)):
            self.type_reject(self.expression_loc(operand, self.start_of(e) + len(op)),
                             f"invalid application of '{'sizeof' if op == 'sizeof' else 'alignof'}' to bit-field")
            return
        if operand.get("type") == "TypeName":
            t, at = self.type_name_ft(operand), self.start_of(e) if at is None else at
            sizeless = self.sve_type_name(operand_ct)        # (not type_name again: it would define a tag twice)
        else:
            t, at = self.expr_ft(operand), self.operand_start(e)
            sizeless = t[1] if self.sizeless_t(t) else None
        if sizeless is not None:
            what = "sizeof" if op == "sizeof" else "alignof"
            self.type_reject(at, f"invalid application of '{what}' to sizeless type '{sizeless}'")
            return
        if op != "sizeof":
            # (the alignment of an array is that of its elements: `_Alignof(int[])`; spec 12.22.23 K2)
            while t is not None and t[0] == "a":
                t = t[1]
        if t is None or self.void_t(t) or t[0] == "f":
            return
        if self.incomplete(t):
            what = "sizeof" if op == "sizeof" else "alignof"
            self.type_reject(at, f"invalid application of '{what}' to an incomplete type {self.show(t)}")

    # -- _Atomic, _Alignas -------------------------------------------------------------------------------------
    def check_atomic_specifier(self, spec):
        self.about(spec)        # (made when its `)` is read: `_Atomic(int [u])`; a syntax error inside, `_Atomic(const) a;`, first)
        if not self.check_on:
            return
        t = self.type_name_ft(spec["target"])
        at = self.start_of(spec)
        if t is None:
            tag = next((s for s in spec["target"]["specifiers"] if isinstance(s, dict) and s.get("tag")
                        and s.get("type") in self._TAGGED), None)
            if tag is not None and not getattr(self, "in_evaluator", 0) and self.undefined_tag(tag["tag"]) \
                    and spec["target"].get("declarator") is None and tag.get("members") is None \
                    and tag.get("enumerators") is None and tag.get("fixedType") is None:
                # (one that a parameter names first: not made yet)
                self.type_reject(at, f"_Atomic cannot be applied to incomplete type '{self._TAGGED[tag['type']]} "
                                     f"{tag['tag']}' ")
            return
        if t[0] == "a":
            self.type_reject(at, f"_Atomic cannot be applied to array type {self.show(t)}")
        elif t[0] == "f":
            self.type_reject(at, f"_Atomic cannot be applied to function type {self.show(t)}")
        elif quals_of(t):
            self.type_reject(at, f"_Atomic cannot be applied to qualified type {self.show(t)}")
        elif self.sizeless_t(t):
            self.type_reject(at, f"_Atomic cannot be applied to sizeless type {self.show(t)} ")
        elif self.incomplete(t):
            self.type_reject(at, f"_Atomic cannot be applied to incomplete type {self.show(t)}")

    def expression_loc(self, e, begin):
        """Expr::getExprLoc of the expression ``e``, the first thing written from ``begin`` on: its first parenthesis, the
        name of the member it names, its start."""
        while self.source[begin:begin + 1].isspace():
            begin += 1
        if self.source.startswith("(", begin) or e.get("type") != "MemberExpression":
            return begin
        name = re.compile(r"\s*(?:->|\.)\s*").match(self.source, self.end_of(e["base"]))
        return name.end() if name is not None else self.start_of(e)

    def check_typeof_specifier(self, spec):
        """BuildTypeofExprType, with the declarator's type: the operand of `__typeof__` names no bit-field."""
        operand = spec["operand"]
        if not self.check_on or operand.get("type") == "TypeName":
            return
        self.about(spec)
        if self.is_bitfield(self.strip_to_written(operand)):
            self.type_reject(self.source.index("(", self.start_of(spec)), "invalid application of 'typeof' to bit-field")

    def check_made_specifier(self, spec):
        """ConvertDeclSpecToType for the specifiers that name a type in parentheses."""
        if spec.get("type") == "AtomicType":
            self.check_atomic_specifier(spec)
        elif spec.get("type") == "GNUTypeof":
            self.check_typeof_specifier(spec)

    def check_alignas(self, info, ct, dims, t, groups=(), bitfield=False):
        """`_Alignas(n)`: a power of 2, not less than the type's own alignment (C17 6.7.5p4-5) — the strictest of
        them and of the ``aligned`` in the attribute ``groups`` (CheckAlignasUnderalignment)."""
        self.about(None)
        if not self.check_on:
            return
        specs = [s for s in info.get("specifiers") or () if isinstance(s, dict)
                 and s.get("type") == "AlignmentSpecifier"]
        if specs and bitfield:
            self.type_reject(self.start_of(specs[0]), "'_Alignas' attribute cannot be applied to a bit-field")
            return
        if specs and self.sizeless_t(t):
            self.type_reject(self.start_of(specs[0]), f"'_Alignas' attribute cannot be applied to sizeless type "
                                                      f"{self.show(t)}")
            return
        values = []
        for spec in specs:
            operand = spec["operand"]
            if operand.get("type") == "TypeName" and any(
                    isinstance(x, dict) and (x.get("members") is not None or x.get("enumerators") is not None)
                    for x in operand.get("specifiers") or ()):
                return          # (alignment_value reads the type name again: a tag defined there would be twice)
            if operand.get("type") != "TypeName":
                # (AddAlignedAttr: VerifyIntegerConstantExpression without folding — what is not an integer
                # constant expression is an error, at the place of the first note; audit9 O)
                problem = self.ice_problem(operand)
                if problem is not None:
                    self.about(operand)
                    at = self.fold_at if problem == "fold" else self.ice_error_at
                    before = self.source[:at].rstrip() if at else ""
                    if at is not None and self.source[at:at + 1] == "(" and before.endswith(("_Alignas", "alignas")):
                        at += 1             # (the parentheses of `_Alignas` are not a ParenExpr)
                        while self.source[at].isspace():
                            at += 1
                    self.reject(at, "'aligned' attribute requires integer constant")
                    return
            value = self.alignment_value(operand)
            if not isinstance(value, int):
                return
            if value and not power_of_two(value):
                self.type_reject(self.start_of(spec), "requested alignment is not a power of 2")
                return
            values.append(self.kept_alignment(value))
        if not values or t is None or self.incomplete(t) or dims and dims[0] is None:
            return                          # (nor of an incomplete type: `_Alignas(1) int a[] = { 1 };`)
        dims = [d if d is None or isinstance(d, int) else 1 for d in dims or ()]       # (a VLA: its element's)
        values += self.declared_alignments(groups)
        if not max(values):
            return
        element = t
        while element is not None and element[0] == "a":
            element = element[1]
        shape = vector_shape(element[1]) if element is not None and element[0] == "b" else None
        found = None
        if shape is not None:                   # (a vector its attribute makes)
            layout = self.evaluator.scalar_layout(shape[0])
            key = f"__vector_size_{shape[1] * layout[0]}_{shape[0].replace(' ', '_')}" if layout else None
            found = self.evaluator.size_align((key, ()), []) if key in self.vector_types else None
        found = found or self.evaluator.size_align(ct, dims)
        if found is None or not isinstance(found[1], int):
            return
        if max(values) < found[1]:
            self.type_reject(self.start_of(specs[0]), f"requested alignment is less than minimum alignment of "
                                                      f"{found[1]} for type {self.show(t)}")

    def operand_errors(self, e):
        """The errors of the operators in ``e``, an expression among the specifiers or in a declarator, as they are
        read: before what comes after it is acted on, though its nodes are built later (attribute_operands; spec
        12.22.22)."""
        if not self.check_on or has_statement_expression(e):
            return
        if self.defines_tag(e):
            if self.whole_operands and not self.names_unresolved(e):
                self.release(self.with_built(e, ()))        # (the tag is made once)
            return
        if self.names_unresolved(e):
            if e.get("type") == "TypeName":
                self.acting_on(None, self.unresolved_type_name, e)
            return
        made = self.hold(self.acting_on, None, self.attribute_operands, e)
        self.release(self.with_built(e, made) if made or self.whole_operands else made)
        if e.get("type") == "TypeName":         # (`_Alignas(type)`)
            self.acting_on(None, self.type_operand_errors, e, "_Alignof", e, self.start_of(e))

    whole_operands = False      # (an error is known after the operands: with_built looks at each)

    def with_built(self, e, made):
        """``made``, the errors attribute_operands found in ``e``, with those only the builder's own walk finds (the
        operands of `__builtin_convertvector`, an assignment's types …), each before the error of a construct around it:
        ``e`` is built here, its nodes in a graph an error discards; spec 12.22.25 M1."""
        if self.walked_tags and self.names_walked_tag(e):
            return list(made)
        built, stack = [], [e]
        saved_owner = self.owner
        if self.fn is None and self.owner is None:
            self.owner = ("", "#operands")
        self.unevaluated += 1
        try:
            while stack:
                x = stack.pop()
                if isinstance(x, list):
                    stack.extend(reversed(x))
                elif not isinstance(x, dict) or x.get("type") in ("FunctionDeclarator", "Identifier") \
                        or x.get("type") in self._TAGGED:
                    continue                # (a tag's body: after_bodies)
                elif x.get("type") in _TYPE_PARTS:
                    stack.extend(reversed([v for v in x.values() if isinstance(v, (dict, list))]))
                else:
                    built += self.hold(self.acting_on, None, self.expr, x)
        finally:
            self.unevaluated -= 1
            self.owner = saved_owner
        return self.with_inner(made, built)

    def names_walked_tag(self, e):
        """A tag that the parameters read so far define is named in ``e``: its node is not made yet (walk_tags)."""
        return self.names_tag(e, lambda tag: any(scope.get(tag, (None, False))[1] for _, scope in self.walked_tags))

    def names_tag(self, e, wanted=lambda tag: True):
        """A tag (one that is ``wanted``) is named in ``e``."""
        pending = [e]
        while pending:
            x = pending.pop()
            if isinstance(x, list):
                pending.extend(x)
            elif isinstance(x, dict):
                if x.get("tag") and x.get("type") in self._TAGGED and wanted(x["tag"]):
                    return True
                pending.extend(v for v in x.values() if isinstance(v, (dict, list)))
        return False

    def with_inner(self, made, built):
        """The held errors ``made`` with those of ``built`` that they lack, each before what is found after it."""
        made, low = list(made), 0
        for kept in built:
            same = next((i for i, other in enumerate(made) if other[:2] == kept[:2]), None)
            if same is not None:
                low = max(low, same + 1)
                continue
            start, end = self.found_in(kept)
            if kept[1].startswith("size of array has non-integer type"):
                # (BuildArrayType looks at the element type first: `struct q [*qp]`)
                low = max([low, *(i + 1 for i, other in enumerate(made)
                                  if other[1].startswith("array has") and "element type" in other[1]
                                  and self.found_in(other)[0] <= start and end <= self.found_in(other)[1])])
            at = next((i for i in range(low, len(made)) if self.made_before(start, end, made[i])), len(made))
            made.insert(at, kept)
            low = at + 1
        return made

    def found_in(self, kept):
        """(start, end) of the expression the held error ``kept`` is about (note_places), or its place twice."""
        if kept[2] is None and len(kept) > 5 and kept[5]:
            return kept[0], kept[0]             # (of an attribute's argument: found as it is read)
        node = kept[2] if kept[2] is not None else self.error_places.get(kept[:2])
        start, end = self.start_of(node), self.end_of(node)
        return (kept[0], kept[0]) if start is None or end is None else (start, end)

    error_places = {}           # (offset, message) of a held error about no node -> the expression whose check found it

    def note_places(self, e, count):
        """The errors held after the first ``count`` were found by the checks of the expression ``e`` or of a part of it."""
        for kept in (self.held_rejects or ())[count:]:
            if kept[2] is None:
                self.error_places.setdefault(kept[:2], e)

    def made_before(self, start, end, other):
        """What is wrong with the expression in [start, end) is found before the error ``other``: that is about what is
        written after it, or holds it."""
        first, last = self.found_in(other)
        return end <= first or first <= start and end <= last and (start, end) != (first, last)

    def read_at_once(self, e, assignments=False):
        """operand_errors knows all the checks of the expression ``e``: no assignment and no braces (a compound
        literal's initializers) in it, which are checked as the graph is built."""
        if assignments:             # (those are looked at too, not for all that is wrong: the builder does it again)
            return "{" not in self.source[self.start_of(e) or 0:self.end_of(e) or 0]
        return re.search(r"[{]|\+\+|--|(?<![=!<>])=(?!=)|<<=|>>=", self.source[self.start_of(e) or 0:self.end_of(e) or 0]) is None

    def unresolved_type_name(self, e):
        """The errors of what is written before a name that is not known in the type name ``e``: the attributes among its
        specifiers, the operands of its `__typeof__`, the attributes of its declarator."""
        self.type_name_beginning(e)
        for spec in e["specifiers"]:
            operand = (spec.get("operand") or spec.get("target")) if isinstance(spec, dict) \
                and spec.get("type") in ("GNUTypeof", "AtomicType") else None
            if isinstance(operand, dict):
                self.typeof_errors(operand)
        if not self.names_unresolved(e["specifiers"]):
            self.check_attribute_parse(self.type_name_groups(e)[0])
        self.check_attribute_parse(self.type_name_groups(e)[1])

    typeof_checked = frozenset()

    def typeof_errors(self, e):
        """operand_errors of the operand of a `__typeof__` among the specifiers (it is not evaluated).  Once: they
        nest, and the walk of the outer one goes through the inner."""
        if not self.check_on or id(e) in self.typeof_checked or getattr(self, "in_evaluator", 0):
            return
        self.typeof_checked.add(id(e))
        if not self.read_at_once(e, assignments=True):
            if self.whole_operands and not has_statement_expression(e) and not self.names_unresolved(e):
                self.unevaluated_operand += 1
                try:
                    self.release(self.with_built(e, ()))
                finally:
                    self.unevaluated_operand -= 1
            return
        if e.get("type") == "TypeName" and self.names_unresolved(e):
            self.unresolved_type_name(e)
        elif e.get("type") == "TypeName":
            if self.check_on and not has_statement_expression(e) and not self.names_unresolved(e) and not self.defines_tag(e):
                self.acting_on(None, self.attribute_operands, e)
            return
        self.unevaluated_operand += 1
        try:
            self.operand_errors(e)
        finally:
            self.unevaluated_operand -= 1

    def bound_errors(self, chain, names):
        """operand_errors of the array bounds in ``chain`` (a parameter's, read before the attributes after them) that
        name none of ``names``, the parameters, which are not in scope yet; spec 12.22.22.  In the order they are
        written (`int a[y.m][z.k]`): the parser reads them before the type is made, the last chunk first."""
        for d in sorted(chain, key=lambda d: (self.start_of(d["size"]) or 0) if isinstance(d.get("size"), dict) else 0):
            size = d.get("size") if d["type"] == "ArrayDeclarator" else None
            if self.walked_tags:
                self.walk_tags(size)
            if isinstance(size, dict) and not self.names_any(size, names):
                self.operand_errors(size)

    def specifier_errors(self, specifiers, groups, names):
        """What is wrong in the specifiers of a parameter as they are read, in the order they are written: the arguments
        of the attributes ``groups`` among them, the operands of `_Alignas`, `__typeof__` and `_Atomic( )` (but where they
        name one of ``names``, the parameters, which are not in scope yet), the tags; spec 12.22.24 L4."""
        steps = [(g, self.check_attribute_parse, [g]) for g in groups]
        for spec in specifiers:
            if isinstance(spec, dict):
                steps.append((self.start_of(spec) or 0, self.one_specifier_errors, spec, names))
        for _, check, *args in sorted(steps, key=lambda step: step[0]):
            check(*args)

    def one_specifier_errors(self, spec, names):
        kind = spec.get("type")
        operand = spec.get("target") if kind == "AtomicType" else spec.get("operand")
        self.walk_tags(spec)
        if isinstance(operand, dict) and self.names_any(operand, names):
            if kind == "GNUTypeof":
                self.typeof_checked.add(id(operand))        # (its names are not those visible outside)
        elif isinstance(operand, dict):
            if kind == "AlignmentSpecifier":
                self.operand_errors(operand)
            elif kind in ("GNUTypeof", "AtomicType"):
                self.typeof_errors(operand)

    _TAGGED = {"StructSpecifier": "struct", "UnionSpecifier": "union", "EnumSpecifier": "enum"}

    def walked_tag(self, tag):
        """(where the scope is in ``tags``, the kind, defined) of ``tag`` as the parameters read so far declare it
        (``walked_tags``: they are looked at before the builder makes them), or None."""
        return next(((at, *scope[tag]) for at, scope in reversed(self.walked_tags) if tag in scope), None)

    def visible_tag(self, tag):
        """"struct" / "union" / "enum": what ``tag`` names here, or None; spec 12.22.24 L2."""
        walked = self.walked_tag(tag)
        return walked[1] if walked is not None else self.nodes_category(self.lookup_tag(tag))

    def undefined_tag(self, tag):
        """``tag`` names no type that a declaration before has completed."""
        walked = self.walked_tag(tag)
        return self.lookup_tag(tag) is None and not (walked is not None and walked[2])

    def walk_tags(self, tree, member=False):
        """Read ``tree`` (a parameter's specifiers, a bound) for its tags, as written: one of another kind than the tag
        visible there (`enum s` for `struct s`) is an error, a definition or a name not visible yet declares it in the
        prototype (``walked_tags``).  Those of a parameter list in it are that list's.  ``member``: in the body of a
        structure, where a definition is one of the file (Sema::isDeclInScope: the scope is not the prototype's), so that
        the tag visible outside must be of its kind too."""
        if isinstance(tree, list):
            for x in tree:
                self.walk_tags(x, member)
            return
        if not isinstance(tree, dict):
            return
        keyword, tag = self._TAGGED.get(tree.get("type")), tree.get("tag")
        body = keyword is not None and not member and (tree.get("members") is not None
                                                       or tree.get("enumerators") is not None)
        if keyword is not None and tag:
            scope = self.walked_tags[-1][1]
            defined = tree.get("members") is not None or tree.get("enumerators") is not None \
                or tree.get("fixedType") is not None
            made = self.nodes_category(self.tags[-1].get(tag)) \
                if len(self.tags) - 1 == self.walked_tags[-1][0] else None       # (one an attribute's argument named)
            known = scope[tag][0] if tag in scope else made if defined and not member else self.visible_tag(tag)
            groups = self.tag_reference_groups(tree) if not defined else ()
            self.check_attribute_parse(groups)
            if groups and known in (None, keyword):
                self.acting_on(None, self.check_attribute_sema, groups, "enum" if keyword == "enum" else "tag", None, tag)
            if known not in (None, keyword):
                self.about(None)
                self.acting_on(None, self.type_reject, self.start_of(tree),
                               f"use of '{tag}' with tag type that does not match previous declaration")
            elif defined or known is None:
                scope[tag] = (keyword, defined or tag in scope and scope[tag][1])
        if body:
            self.walked_bodies.append((tree, [scope for _, scope in self.walked_tags]))
        if tree.get("type") == "FunctionDeclarator":
            self.walk_tags(tree.get("declarator"))
            self.walked_tags.append((self.walked_tags[-1][0], {}))
            self.walk_tags(tree.get("parameters"))
            self.walked_tags.pop()
            return
        for key, x in tree.items():
            if isinstance(x, (dict, list)):
                self.walk_tags(x, member or key == "members" and keyword is not None and self.fn is None)

    def forget_types(self, chain, parameters):
        """The types remembered for the bounds in ``chain`` (or the operands in specifiers) that name one of ``parameters``: they were asked for before
        the parameters were in scope (`char *n; int f(int n, int a[n * 2]);`; spec 12.22.22)."""
        names = None
        for d in chain:
            size = None if isinstance(d, str) else d.get("size") if d["type"] == "ArrayDeclarator" else d.get("operand")
            if not isinstance(size, dict):
                continue
            if names is None:
                names = {self.chain(q.get("declarator"))[0] for q in parameters if q.get("type") == "Parameter"}
            if not self.names_any(size, names):
                continue
            pending = [size]
            while pending:
                x = pending.pop()
                if isinstance(x, dict):
                    self.ft_memo.pop(id(x), None)
                    self.vla_memo.pop(id(x), None)
                    pending.extend(x.values())
                elif isinstance(x, list):
                    pending.extend(x)

    def unknown_tag(self, e):
        """``e`` names a tag no declaration has: the type is known once the builder has made it (`(struct q)y`)."""
        pending = [e]
        while pending:
            x = pending.pop()
            if isinstance(x, list):
                pending.extend(x)
            elif isinstance(x, dict):
                if x.get("type") in ("StructSpecifier", "UnionSpecifier", "EnumSpecifier") and x.get("tag") \
                        and self.lookup_tag(x["tag"]) is None:
                    return True
                pending.extend(v for v in x.values() if isinstance(v, (dict, list)))
        return False

    def attributes_read_before(self, spec, specs):
        """The errors of the attributes written before ``spec`` (an `_Alignas`) among the specifiers ``specs``: their
        arguments are read before its operand (`__attribute__((aligned(u))) _Alignas(y.z) int a;`)."""
        begin = self.start_of(spec)
        if not self.check_on or begin is None or not self.attribute_offsets:
            return
        at, words = begin, {s for s in specs if isinstance(s, str)}
        while True:
            at = self.leading_attributes(at)
            word = re.search(r"([A-Za-z_]\w*)\s*\Z", self.source[max(0, at - 60):at])
            if word is None or word[1] not in words:
                break
            at -= len(word[0])
        self.acting_on(None, self.check_attribute_parse, self.group_offsets(at, begin))

    @staticmethod
    def defines_tag(e):
        """A structure, union or enumeration is defined in ``e`` (a type name in it)."""
        pending = [e]
        while pending:
            x = pending.pop()
            if isinstance(x, list):
                pending.extend(x)
            elif isinstance(x, dict):
                if x.get("members") is not None or x.get("enumerators") is not None:
                    return True
                pending.extend(v for v in x.values() if isinstance(v, (dict, list)))
        return False

    @staticmethod
    def attributes_as_written(attributes, alignas):
        """The held errors of the attributes of a declaration (check_attribute_sema) and of its `_Alignas`
        (check_alignas) in the order Clang makes them: ProcessDeclAttributes takes a value of `_Alignas` where it is
        written among the attributes, CheckAlignasUnderalignment comes after all of them; spec 12.22.22."""
        if not attributes or not alignas or alignas[0][1].startswith("requested alignment is less than"):
            return attributes + alignas
        at = next((i for i, held in enumerate(attributes) if held[0] > alignas[0][0]), len(attributes))
        return attributes[:at] + alignas + attributes[at:]

    # -- _Generic ----------------------------------------------------------------------------------------------
    def check_generic(self, e):
        """C17 6.5.1.1p2: no two association types compatible; the controlling type compatible with one of
        them or a default (Clang's ActOnGenericSelectionExpr)."""
        self.about(e)
        if not self.check_on:
            return
        seen = []
        default = False
        for association in e["associations"]:
            target = association.get("target")
            if target is None:
                default = True
                continue
            tchain = self.chain(target["declarator"])[1] + self.typedef_chain(self.specs_info_of(target))
            if any(self.vla_bound(b) for b in self.vm_bounds(tchain)):
                t = self.type_name_ft(target)
                self.type_reject(self.start_of(target), f"type {self.show(t) if t is not None else ''} in generic "
                                                        f"association is a variably modified type")
                return
            t = self.type_name_ft(target)
            if t is None:
                return
            if self.void_t(t) or t[0] == "f" or t[0] in ("a", "s", "e") and self.incomplete(t):
                self.type_reject(self.type_begin(target), f"type {self.show(t)} in generic association "
                                                        f"{'not an object type' if t[0] == 'f' else 'incomplete'}")
                return
            for earlier in seen:
                if self.compatible(earlier, t):
                    self.type_reject(self.type_begin(target), f"type {self.show(t)} in generic association compatible "
                                                            f"with previously specified type {self.show(earlier)}")
                    return
            seen.append(t)
        if default:
            return
        controlling = self.value_ft(e["expression"])
        if not self.vk(controlling):
            return
        results = [self.compatible(controlling, t) for t in seen]
        if all(r is False for r in results):
            self.type_reject(self.written_start(e["expression"]),
                             f"controlling expression type {self.show(controlling)} not compatible with any generic "
                             f"association type")

    # -- designators -------------------------------------------------------------------------------------------
    def check_designation(self, item):
        """Clang's ActOnDesignatedInitializer, as each designated initializer is parsed (before the list is
        checked): every array index (and both ends of a GNU range) an integer constant expression —
        VerifyIntegerConstantExpression with GNU folding (a pedantic error then) — not negative (CheckArray-
        DesignatorExpr, at the index), and a range not empty (at its `...`)."""
        if not self.check_on:
            return
        self.before_typos = True
        try:
            self.designation_checks(item)
        finally:
            self.before_typos = False

    def wholly_known(self, t):
        """No part of the type ``t`` is one not known here (None)."""
        if t is None:
            return False
        if t[0] in ("p", "a"):
            return self.wholly_known(t[1])
        if t[0] == "f":
            return self.wholly_known(t[1]) and all(self.wholly_known(p) for p in t[2] or ())
        return self.vk(t) or t[0] in ("s", "e") or self.void_t(t)

    def check_va_arg(self, e):
        """Sema::BuildVAArgExpr, once the `)` is read: the first argument is a `va_list` (one of an arithmetic type never
        is), the type is complete (at the type name) and none a value cannot have."""
        self.about(e)
        if not self.check_on:
            return
        first, target = e["arguments"][:2]
        t = None if self.names_unresolved(first) else self.expr_ft(first)
        if t is not None and self.wholly_known(t) and self.builtin_target() != "x86" \
                and self.check_modifiable(first, self.start_of(e)):
            return              # (a `va_list` that is a structure is modified: an lvalue)
        if t is not None and (self.wholly_known(t) or self.is_complex(t)):          # (that of a `va_list` is not)
            self.type_reject(self.written_start(first), f"first argument to 'va_arg' is of type {self.show(t)} and not "
                                                        f"'va_list'")
            return
        t, at = self.type_name_ft(target), self.start_of(target)
        for offset, word in self.words_in(at, self.end_of(target)):         # (TypeLoc::getBeginLoc: past the qualifiers)
            if word not in ("const", "volatile", "restrict", "__const", "__volatile__"):
                at = self.source.index("(", offset) + 1 if word == "_Atomic" else offset
                break
        if t is not None and (self.incomplete(t) or self.void_t(t)):
            self.type_reject(at, f"second argument to 'va_arg' is of incomplete type {self.show(t)}")
        elif t is not None and (t[0] == "f" or atomic_of(t)):
            self.type_reject(at, f"second argument to 'va_arg' is of non-POD type {self.show(t)}",
                             "default")

    def check_offsetof(self, e, struct=None):
        """Sema::BuildBuiltinOffsetOf, as the `)` is read: a complete struct or union, its members one by one (an
        unknown one: at the builtin; of what is no struct: at the member's name), arrays under a subscript (at its
        `]`) of integer type (at the subscript); audit9 Zc."""
        if not self.check_on:
            return
        saved, self.before_typos = getattr(self, "before_typos", False), True
        self.about(e)
        try:
            path, node = [], e["arguments"][1]
            while node["type"] != "Identifier":
                path.append(node)
                node = node["base"]
            path = [node] + path[::-1]
            t, at = self.type_name_ft(e["arguments"][0]), self.start_of(e)
            if t is None and struct is not None:
                t = ("s", struct, frozenset())      # (one defined there without a tag)
            if t is not None and t[0] in ("s", "e") and self.incomplete(t):
                if t[0] == "s":
                    self.type_reject(at, f"offsetof of incomplete type {self.show(t)}")
                    return
            for part in path:
                if t is None:
                    return
                if part["type"] == "SubscriptExpression":
                    if t[0] != "a":
                        self.type_reject(self.end_of(part) - 1, f"offsetof requires array type, {self.show(t)} invalid")
                        return
                    index = None if self.names_unresolved(part["index"]) else self.value_ft(part["index"])
                    if index is not None and self.vk(index) and not self.is_integer(index):
                        self.type_reject(self.written_start(part["index"]), "array subscript is not an integer")
                        return
                    t = t[1]
                    continue
                name = part["name"] if part["type"] == "Identifier" else part["member"]
                place = at if part["type"] == "Identifier" else self.end_of(part) - len(name)
                if t[0] != "s":
                    if t[0] in ("b", "p", "e", "a", "f"):
                        self.type_reject(place, f"offsetof requires struct, union, or class type, {self.show(t)} invalid")
                    return
                if not self.fields_known(t[1]) or self.incomplete(t):
                    return
                field = self.find_field(t[1], name)
                if field is None:
                    self.type_reject(at, f"no member named '{name}' in {self.show(t)}")
                    return
                t = self.var_ft.get(field)
        finally:
            self.before_typos = saved

    def names_unresolved(self, e):
        """An identifier of ``e`` names nothing (kept only by the analyses that go on after an error)."""
        if getattr(self.unit, "collected_semantic", None) is None:
            return False
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if ("undeclared", id(x)) in self.positions:      # (noted by the parser: pipeline.p_primary)
                    return True
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
        return False

    def designation_checks(self, item):
        for designator in item["designators"]:
            if designator["type"] == "FieldDesignator":
                continue
            values = []
            for bound in (designator["index"], designator.get("last")):
                if bound is None:
                    continue
                self.check_ice(bound, "designator", about=item)
                self.about(item)        # (the designated initializer is acted on as a whole, after its value)
                value = self.constant(bound)
                if isinstance(value, int) and value < 0:
                    self.type_reject(self.written_start(bound), f"array designator value '{value}' is negative")
                values.append(value)
            if len(values) == 2 and all(isinstance(v, int) for v in values) and values[1] < values[0]:
                self.about(item)
                self.type_reject(self.next_op(self.end_of(designator["index"]), "..."),
                                 f"array designator range [{values[0]}, {values[1]}] is empty")

    def check_designators(self, item, t, report=True):
        """A field designator that names no member; an array index outside the array (Clang's
        CheckDesignatedInitializer).  Returns the type the value initializes, or None."""
        for designator in item["designators"]:
            if t is None:
                return None
            if designator["type"] == "FieldDesignator":
                if t[0] in ("b", "p", "e", "a"):
                    if report:
                        self.type_reject(self.next_op(self.start_of(designator), "."),
                                         f"field designator cannot initialize a non-struct, non-union type "
                                         f"{self.show(unqual(t))}")
                    return None
                if t[0] != "s" or not self.nodes[t[1]].get("is_complete"):
                    return None
                field = self.find_field(t[1], designator["name"])
                if field is None:
                    if report and self.fields_known(t[1]):
                        at = self.next_op(self.start_of(designator), ".")
                        at = at + 1 if at is not None else self.start_of(designator)
                        while at is not None and at < len(self.source) and self.source[at].isspace():
                            at += 1
                        self.type_reject(at, f"field designator '{designator['name']}' does not refer to any field "
                                             f"in type {self.show(unqual(t))}")
                    return None
                t = self.var_ft.get(field)
            else:
                if t[0] != "a":
                    if report and t[0] in ("b", "p", "e", "s"):
                        self.type_reject(self.start_of(designator), f"array designator cannot initialize "
                                                                    f"non-array type {self.show(unqual(t))}")
                    return None
                for bound in (designator["index"], designator.get("last")):
                    if bound is None:
                        continue
                    value = self.constant(bound)
                    if not isinstance(value, int):
                        continue
                    if value < 0:
                        if report:
                            self.type_reject(self.written_start(bound), f"array designator value '{value}' is negative")
                        return None
                    if isinstance(t[2], int) and value >= t[2]:
                        if report:
                            self.type_reject(self.written_start(bound), f"array designator index ({value}) exceeds "
                                                                    f"array bounds ({t[2]})")
                        return None
                t = t[1]
        return t

    # -- constant initializers (C17 6.7.9p4, Clang's Expr::isConstantInitializer) --------------------------------
    def expression_place(self, e):
        """Clang's Expr::getExprLoc: an operator's place, a member's name, else the start."""
        kind = e.get("type")
        if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression"):
            op = e.get("operator", ",")
            return self.op_after(e["left"], op) or self.start_of(e)
        if kind == "UnaryExpression" and not e.get("prefix", True):
            return self.op_after(e["operand"], e["operator"]) or self.start_of(e)
        if kind == "MemberExpression":
            end = self.end_of(e)
            return end - len(e["member"]) if end is not None else self.start_of(e)
        return self.start_of(e)

    def constant_culprit(self, e, depth=0, target=None):
        """The first part of an initializer that is not a constant expression Clang can evaluate, or None (Clang's
        Expr::isConstantInitializer on the semantic form: an element of a brace list that is excess or overridden is
        not in it — audit9 Q).  ``target``: the type the part initializes, when known (an implicit conversion of an
        address — `int v = (long)&g;` on LP64 — is not a constant; the culprit is then the conversion, at the
        start of the expression)."""
        if not isinstance(e, dict) or depth > 200:
            return None
        kind = e.get("type")
        if kind in ("InitializerList", "CompoundLiteral"):
            items = self.list_items.get(self.list_node_of.get(id(e)), ()) if kind == "InitializerList" else ()
            if kind == "CompoundLiteral" and self.literal_is_automatic() and (self.type_name_ft(
                    e["target"]) or ("",))[0] == "a":
                return ("start", e)         # (it decays to the address of an automatic object: not a constant)
            if kind == "CompoundLiteral" and self.is_scalar(self.type_name_ft(e["target"])):
                first = e["elements"][0] if e["elements"] else None
                first = first["value"] if isinstance(first, dict) and first.get("type") == "DesignatedInitializer" \
                    else first
                return ("brace", e) if first is not None and self.constant_culprit(first, depth + 1) \
                    is not None else None
            if kind == "InitializerList" and (id(e) in self.scalar_lists or self.is_scalar(target)):
                # (the braces around a scalar's value: an InitListExpr Clang evaluates whole — the culprit is the
                # list, at its `{`)
                first = e["elements"][0] if e["elements"] else None
                first = first["value"] if isinstance(first, dict) and first.get("type") == "DesignatedInitializer" \
                    else first
                return ("start", e) if first is not None and self.constant_culprit(first, depth + 1, target) \
                    is not None else None
            if id(e) in getattr(self, "vector_lists", ()) or (kind == "CompoundLiteral" and self.vector_of(
                    unqual(self.type_name_ft(e["target"]))) is not None):
                # (a vector's braces: Clang's evaluator makes the vector whole, of numbers only - an address in an
                # element, or an element that is no constant, makes the list the culprit, at its `{`; audit9 U QO)
                items = self.list_items.get(self.list_node_of.get(id(e)), ())
                for position, item in enumerate(e["elements"]):
                    if position < len(items) and (self.nodes[items[position]].get("excess")
                                                  or self.nodes[items[position]].get("overridden")):
                        continue        # (an excess element is never examined: audit9 X R-F)
                    value = item["value"] if item.get("type") == "DesignatedInitializer" else item
                    kind_of = self.constant_kind(value)
                    if kind_of is False or kind_of in ("addr", "iaddr", "naddr") or \
                            self.constant_culprit(value, depth + 1) is not None:
                        return ("brace", e)
                return None
            element_type = target[1] if target is not None and target[0] == "a" else None
            for position, item in enumerate(e["elements"]):
                if position < len(items) and (self.nodes[items[position]].get("excess")
                                              or self.nodes[items[position]].get("overridden")):
                    continue
                value = item["value"] if item.get("type") == "DesignatedInitializer" else item
                # (the element type only for a scalar element: brace elision, a string initializing a char array)
                scalar = kind == "InitializerList" and self.is_scalar(element_type) \
                    and value.get("type") != "StringLiteral"
                found = self.constant_culprit(value, depth + 1, element_type if scalar else None)
                if found is not None:
                    return found
            return None
        if kind == "UnaryExpression" and e.get("operator") == "__extension__":
            return self.constant_culprit(e["operand"], depth + 1, target)
        source = self.value_ft(e) if target is not None else None
        converted = target is not None and source is not None and unqual(source) != unqual(target)
        value = self.constant_kind(e)
        if value is False:
            if converted:
                return ("start", e)                 # (the implicit cast is the culprit: at its operand's start)
            if self.swizzle_expression(e):
                return ("begin", e)                 # (ExtVectorElementExpr: at its getBeginLoc; audit9 X VS)
            return self.noop_cast_culprit(e)
        if converted and value is not None and self.converted_kind(value, target) is False:
            return ("start", e)
        return None

    def brace_at(self, e):
        """The `{` of a brace list (of a compound literal: after its type name)."""
        if e.get("type") == "CompoundLiteral":
            end, stop = self.end_of(e["target"]), self.end_of(e)
            at = self.source.find("{", end, stop) if end is not None and stop is not None else -1
            return at if at >= 0 else self.start_of(e)
        return self.start_of(e)

    def noop_cast_culprit(self, e, depth=0):
        """Clang's isConstantInitializer looks through a cast to the same type (CK_NoOp): the culprit is inside."""
        while e.get("type") == "CastExpression" and depth < 50:
            to, of = self.type_name_ft(e["target"]), self.value_ft(e["operand"])
            if to is None or of is None or unqual(to) != unqual(of):
                break
            found = self.constant_culprit(e["operand"], depth + 1)
            return found if found is not None else e
        return e

    def static_object(self, target):
        data = self.nodes[target]
        if data.get("kind") == "Func":
            return True
        if data.get("kind") != "Var":
            return None
        if data.get("role") == "global":
            return True
        if data.get("role") == "local":
            return data.get("storage") in ("static", "extern")
        return False

    def address_kind(self, e, depth=0):
        """The operand of `&` (or an array that decays): "addr" if it designates an object of static storage
        duration (or a function), False if an automatic one, None if not known."""
        kind = e.get("type")
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                return None
            static = self.static_object(target)
            return "addr" if static else static
        if kind == "MemberExpression":
            if e["operator"] == ".":
                return self.address_kind(e["base"], depth + 1)
            return self.constant_kind(e["base"], depth + 1)
        if kind == "SubscriptExpression":
            for base, index in ((e["base"], e["index"]), (e["index"], e["base"])):
                bt = self.expr_ft(base)
                if bt is not None and bt[0] == "a":
                    inner = self.address_kind(base, depth + 1)
                    other = self.constant_kind(index, depth + 1)
                    return False if inner is False or other is False else inner if other else None
                if bt is not None and bt[0] == "p":
                    inner = self.constant_kind(base, depth + 1)
                    other = self.constant_kind(index, depth + 1)
                    return False if inner is False or other is False else None
            return None
        if kind == "UnaryExpression" and e.get("operator") == "*":
            return self.constant_kind(e["operand"], depth + 1)
        if kind in ("StringLiteral", "CompoundLiteral"):
            return "addr" if self.fn is None or kind == "StringLiteral" else None
        return None

    def string_based(self, e):
        while isinstance(e, dict) and e.get("type") in ("CastExpression", "BinaryExpression", "UnaryExpression"):
            e = e.get("operand") or e.get("left")
        return isinstance(e, dict) and e.get("type") == "StringLiteral"

    def reads_static_object(self, e):
        """The member / element chain ``e`` is rooted at a named object of static storage (not a literal, not a
        pointer dereference)."""
        while isinstance(e, dict):
            kind = e.get("type")
            if kind == "MemberExpression" and e.get("operator") == ".":
                e = e["base"]
            elif kind == "SubscriptExpression":
                base = e["base"]
                bt = self.expr_ft(base)
                if bt is None or bt[0] != "a":
                    return False
                e = base
            else:
                return kind == "Identifier"
        return False

    def literal_is_automatic(self):
        """A compound literal here has automatic storage duration (inside a function body, Clang's
        CurContext is a function)."""
        return self.fn is not None and not self.nonfn_ctx

    def automatic_literal_read(self, e, depth):
        """A member / element read (or address, dereference) of a compound literal of automatic storage duration
        in a constant initializer (audit9 W 1).  Clang's evaluator reads a member of a struct / union literal (and
        an element of an array member of it) when every element of the literal is a constant; it never reads an
        element of an array literal, nor takes or decays the address of a literal.  False when it fails, None
        when the rule does not apply."""
        if not self.literal_is_automatic():
            return None
        kind = e.get("type")
        if kind == "UnaryExpression":
            if e.get("operator") not in ("&", "*"):
                return None
            operand = e["operand"]
            if e["operator"] == "&":
                return False if self.literal_root(operand) is not None else None
            inner = operand
            return False if self.literal_root(inner) is not None and \
                (self.expr_ft(inner) or ("",))[0] == "a" else None
        root = self.literal_root(e)
        if root is None:
            return None
        literal, through_array = root
        result = self.expr_ft(e)
        if through_array or (result is not None and result[0] in ("a", "f")):
            return False            # (an array literal's element, or a decayed array: an address of a temporary)
        return False if self.constant_culprit(literal, depth + 1) is not None else None

    def literal_root(self, e):
        """For a chain of `.` members (and subscripts of array members) over a compound literal: (the literal,
        whether an array literal itself is subscripted); else None."""
        kind = e.get("type")
        if kind == "CompoundLiteral":
            return e, False
        if kind == "MemberExpression" and e.get("operator") == ".":
            return self.literal_root(e["base"])
        if kind == "SubscriptExpression":
            base = e["base"]
            bt = self.expr_ft(base)
            if bt is None or bt[0] != "a":
                return None
            if base.get("type") == "CompoundLiteral":
                return base, True
            inner = self.literal_root(base)
            return inner
        return None

    def converted_kind(self, inner, target):
        """The kind of a value of kind ``inner`` converted to ``target`` (Clang's evaluator, ExprConstant.cpp:
        CK_PointerToIntegral keeps an address only into an integer as wide as a pointer, CK_IntegralCast of such a
        value only to the same width; a conversion to _Bool of an address is true; one to a floating type is no
        constant; an integer becomes an address without a base)."""
        if inner is None or inner is False:
            return inner
        if target is None:
            return None
        if target[0] == "b" and target[1] == "_Bool":
            return "arith"
        if self.is_integer(target):
            if inner in ("arith", "naddr"):
                return "arith"
            name = self.integer_name(target)
            bits = self.int_bits(name) if name else None
            if bits is None:
                return None
            return "iaddr" if bits == (self.int_bits("long") or 64) else False
        if self.is_floating(target):
            return "arith" if inner == "arith" else False
        if self.is_pointer(target):
            return {"arith": "naddr", "iaddr": "addr"}.get(inner, inner)
        if self.vector_of(unqual(target)) is not None:
            return "arith" if inner == "arith" else False if inner in ("addr", "iaddr", "naddr") else None
        return inner if inner == "addr" else None

    def swizzle_expression(self, e):
        """``e`` is the component access of an ext vector (Clang's ExtVectorElementExpr)."""
        if not isinstance(e, dict) or e.get("type") != "MemberExpression" or e.get("operator") != "." \
                or not isinstance(e.get("base"), dict):
            return False
        t = self.value_ft(e["base"])
        return t is not None and self.vinfo(unqual(t)) is not None

    def constant_kind(self, e, depth=0):
        """The kind of a constant expression: "arith" (a number), "addr" (an address of an object of static storage,
        a pointer), "naddr" (a pointer without a base: an integer made a pointer, `&((struct S *)0)->b`), "iaddr" (an
        address in an integer: `(long)&g`, Clang's LValue in an integer type); False for one Clang cannot
        evaluate, None if not known."""
        if not isinstance(e, dict) or depth > 200:
            return None
        kind = e.get("type")
        if kind == "MemberExpression" and self.swizzle_expression(e):
            # (an ext vector's components, ExtVectorElementExpr, `.xyzw` included: of an lvalue Clang's evaluator
            # gives none, audit9 X VS; those of a vector value are evaluated, audit9 Z)
            found, effects = self.evaluator.fold(e)
            return "arith" if found is not None and not effects else False
        if kind in ("MemberExpression", "SubscriptExpression", "UnaryExpression"):
            read = self.automatic_literal_read(e, depth)
            if read is not None:
                return read
        if kind in ("NumericLiteral", "CharacterLiteral"):
            return "arith"
        if kind == "StringLiteral":
            return "addr"
        if kind == "Identifier":
            target = self.lookup(e["name"])
            if target is None:
                return None
            data = self.nodes[target]
            if data.get("role") == "enumerator":
                return "arith"
            t = self.var_ft.get(target)
            if data.get("kind") == "Func" or (t is not None and t[0] in ("a", "f")):
                return self.address_kind(e, depth + 1)
            if data.get("kind") != "Var" or t is None:
                return None
            if "const" in quals_of(t) and "volatile" not in quals_of(t):
                return None
            return False
        if kind == "UnaryExpression":
            op = e["operator"]
            if op in ("sizeof", "_Alignof", "__alignof__"):
                return False if op == "sizeof" and self.sizeof_vla(e["operand"]) else "arith"
            if op == "&":
                return self.address_kind(e["operand"], depth + 1)
            if op == "__extension__":
                return self.constant_kind(e["operand"], depth + 1)
            if op in ("++", "--"):
                return False
            inner = self.constant_kind(e["operand"], depth + 1)
            if inner is False:
                return False
            if op == "*":
                t = self.expr_ft(e)
                if inner in ("addr", "naddr") and t is not None and t[0] not in ("a", "f") \
                        and "const" not in quals_of(t) and not self.string_based(e["operand"]):
                    return False        # (a read through an address constant: not a constant — audit9 W 1)
                return None
            if inner == "iaddr":       # (only `+` keeps the address, `!` tests it: `-`, `~` need a number)
                return "iaddr" if op == "+" else "arith" if op == "!" else False
            return "arith" if inner == "arith" else None
        if kind == "BinaryExpression":
            op = e["operator"]
            left = self.constant_kind(e["left"], depth + 1)
            if op in ("&&", "||") and left == "arith":
                value = self.constant(e["left"])
                if isinstance(value, int) and bool(value) == (op == "||"):
                    return "arith"
            if op == "||" and left in ("iaddr", "addr"):
                return "arith"         # (an address is true: the right operand is not evaluated)
            right = self.constant_kind(e["right"], depth + 1)
            if left is False or right is False:
                return False
            if op in ("/", "%") and left == "arith" and right == "arith" and self.is_integer(self.value_ft(e)) \
                    and self.constant(e["right"]) == 0:
                return False
            if op in ("/", "%"):
                info = self.vinfo(unqual(self.value_ft(e)) if self.value_ft(e) is not None else None)
                if info is not None and info[1] in _INT_RANK:
                    divisor, _ = self.evaluator.fold(e["right"])
                    if any(isinstance(v, Int) and v.value == 0
                           for v in (divisor if isinstance(divisor, list) else [divisor])):
                        return False    # (an element divided by zero: the vector is not a constant; audit9 X VS)
            if left == "arith" and right == "arith":
                return "arith"
            if "iaddr" in (left, right):
                # (IntExprEvaluator::VisitBinOp: an address in an integer plus / minus a number stays one; `&&`
                # tests it; any other operator needs two numbers)
                if op not in ("&&", "||") and self.is_floating(self.value_ft(e)):
                    return False        # (converted to a floating type first: no number - audit9 U QO)
                if op == "&&":
                    return "arith" if left and right else None
                if op == "+" and {left, right} <= {"iaddr", "arith", None} and right != left:
                    return "iaddr" if None not in (left, right) else None
                if op == "-" and left == "iaddr" and right in ("arith", None):
                    return "iaddr" if right else None
                return False
            if op in ("+", "-") and "arith" in (left, right) and ({"addr", "naddr"} & {left, right}):
                return left if left != "arith" else right if op == "+" else None
            if op in ("<", ">", "<=", ">=") and left in ("addr", "naddr") and right in ("addr", "naddr"):
                # (pointers to different objects — two functions, two variables, two string literals — have no
                # order Clang's evaluator knows: note_constexpr_pointer_comparison_unspecified; audit9 Y)
                found, _ = self.evaluator.fold(e)
                if found is None and self.evaluator.last_notes:
                    return False
                return "arith" if found is not None else None
            return None
        if kind == "ConditionalExpression":
            test = self.constant_kind(e["test"], depth + 1)
            if test is False:
                return False
            if test in ("iaddr", "addr") and e.get("consequent") is not None:
                return self.constant_kind(e["consequent"], depth + 1)     # (a static object's address is true)
            value = self.constant(e["test"])
            if isinstance(value, int) and e.get("consequent") is not None:
                return self.constant_kind(e["consequent"] if value else e["alternate"], depth + 1)
            return None
        if kind == "SubscriptExpression":
            typed = self.evaluator.type_of(e["base"])
            shape = self.shape(typed[0], list(typed[1])) if typed is not None and typed[0] is not None else None
            if shape is not None and shape[0] == "vector":
                return False        # (an element of a GNU vector: Clang 18's evaluator does not read it, R11)
        if kind == "CommaExpression":
            parts = [self.constant_kind(e["left"], depth + 1), self.constant_kind(e["right"], depth + 1)]
            return False if False in parts else parts[1] if parts[0] else None
        if kind == "CastExpression":
            inner = self.constant_kind(e["operand"], depth + 1)
            if inner is False:
                return False
            return self.converted_kind(inner, self.type_name_ft(e["target"]))
        if kind in ("CallExpression",):
            callee = e.get("callee") or {}
            name = callee.get("name", "") if callee.get("type") == "Identifier" else ""
            arguments = e.get("arguments") or []
            if name in ("__builtin_expect", "__builtin_expect_with_probability") and arguments:
                # (Clang evaluates the value: a constant only when the first argument is one)
                parts = [self.constant_kind(a, depth + 1) for a in arguments]
                return False if False in parts else "arith" if parts[0] == "arith" else None
            if name in ("__builtin_object_size", "__builtin_dynamic_object_size") and arguments:
                # (Clang's evaluator: -1 / 0 when the pointer has side effects; the size of the object it points
                # to when that is known; otherwise not a constant — a null or integer pointer included)
                from .c_constant import Ptr, _has_side_effects
                if _has_side_effects(arguments[0]):
                    return "arith"
                found, _ = self.evaluator.fold(arguments[0])
                if isinstance(found, Ptr) and found.base is not None:
                    return "arith"
                return False if isinstance(found, Ptr) or self.constant_kind(arguments[0], depth + 1) is False \
                     else None
            if name == "__builtin_shufflevector" or name.startswith(("__builtin_reduce_", "__builtin_elementwise_")):
                return False        # (Clang 18's evaluator has none of them: ShuffleVectorExpr, the elementwise
                #                    and reduction builtins - constant only from Clang 19; audit9 X VS)
            if name.startswith("__builtin"):
                return None
            return False
        if kind == "GNUStatementExpression":
            # (Clang's evaluator runs its statements: `static int a = ({ int k = 1; 3; });`; spec 12.22.17 D2)
            found, _ = self.evaluator.fold(e)
            return False if found is None else "arith" if isinstance(found, (Int, float)) else None
        if kind == "AssignmentExpression":
            return False
        if kind in ("MemberExpression", "SubscriptExpression"):
            t = self.expr_ft(e)
            if t is not None and t[0] in ("a", "f"):
                return self.address_kind(e, depth + 1)
            inner = self.address_kind(e, depth + 1)
            if inner is False:
                return False
            if inner == "addr" and t is not None and "const" not in quals_of(t) and self.reads_static_object(e):
                return False        # (the value of a static object is read: not a constant — audit9 W 1)
            return None
        if kind == "BuiltinExpression":
            if e.get("name") == "__builtin_convertvector":
                return False        # (ConvertVectorExpr: not evaluated by Clang 18; audit9 X VS)
            return "arith" if e.get("name") in ("__builtin_offsetof", "offsetof", "__builtin_vectorelements") \
                else None
        return None

    def check_constant_initializer(self, init, target=None):
        """An object of static storage duration is initialized with constant expressions (C17 6.7.9p4): Clang's
        "initializer element is not a compile-time constant", at the part that is not."""
        self.about(init, written=isinstance(init, dict) and init.get("type") != "CompoundLiteral")
        if not self.check_on or init is None:
            return
        culprit = self.constant_culprit(init, target=target)
        if culprit is not None:
            at = self.brace_at(culprit[1]) if isinstance(culprit, tuple) and culprit[0] == "brace" else \
                self.written_start(culprit[1], begin=True) if isinstance(culprit, tuple) and culprit[0] == "begin" \
                else \
                self.written_start(culprit[1]) if isinstance(culprit, tuple) else self.expression_place(culprit)
            self.type_reject(at, "initializer element is not a compile-time constant")

    # -- case values (GNU folding of a const object) -------------------------------------------------------------
    def folded_case_value(self, e, value):
        """The value Clang folds a case label to in GNU mode when it reads a const object (not an integer constant
        expression: an extension), for the duplicate check; ``value`` otherwise."""
        if value is not None or self.strict or e is None or e.get("type") != "Identifier":
            return value
        target = self.lookup(e["name"])
        init = self.const_init.get(target)
        if init is None:
            return value
        folded = self.constant(init)
        return folded if isinstance(folded, int) else value

    # -- constant arguments of builtins (Clang's CheckBuiltinFunctionCall, c_builtin_args.py) ---------------------
    _GENERIC_CHECKS = {"__builtin_prefetch": [("range", 1, 0, 1), ("range", 2, 0, 3)],
                       "__builtin_object_size": [("range", 1, 0, 3)],
                       "__builtin_dynamic_object_size": [("range", 1, 0, 3)],
                       "__builtin_return_address": [("range", 0, 0, 0xFFFF)],
                       "__builtin_frame_address": [("range", 0, 0, 0xFFFF)],
                       "__builtin_alloca_with_align": [("alloca_align", 1)],
                       "__builtin_alloca_with_align_uninitialized": [("alloca_align", 1)],
                       "__builtin_assume_aligned": [("constant", 1), ("power2_alignment", 1)]}

    @staticmethod
    def builtin_target():
        from orionparser.languages.c.targets import target_arch
        arch = target_arch()
        return "x86" if arch == "x86_64" else arch

    @staticmethod
    def arm_hard_float():
        """The ARM target has fp registers the ABI may use, so `__bf16` is a type (ARMTargetInfo::hasBFloat16Type:
        any FPU and not -mfloat-abi=soft — `__ARM_FP` among the profile's macros; spec 12.22.10, 12.22.13)."""
        from orionparser.languages.c.targets import arm_fp_registers
        return arm_fp_registers()

    @staticmethod
    def neon_lanes(tv, shift, force_quad):
        """Clang's RFT: the highest lane (or shift) of a NEON type code."""
        quad = True if force_quad else bool(tv & 0x20)
        element = tv & 0xF
        if element in (0, 4):
            return 7 if shift else (8 << quad) - 1
        if element in (1, 5):
            return 15 if shift else (4 << quad) - 1
        if element == 2:
            return 31 if shift else (2 << quad) - 1
        if element in (3, 6):
            return 63 if shift else (1 << quad) - 1
        if element == 7:
            return 127 if shift else (1 << quad) - 1
        return {8: (4 << quad) - 1, 9: (2 << quad) - 1, 10: (1 << quad) - 1, 11: (4 << quad) - 1}.get(element)

    @staticmethod
    def shifted_byte(value):
        if value < 0:
            return False
        while value >= 0x100:
            if value & 0xFF:
                return False
            value >>= 8
        return True

    def check_builtin_arguments(self, e):
        """The arguments of a builtin that Clang checks (constant, range, multiple, power of 2, NEON type code,
        rounding mode, gather scale, AMX tiles, alignment …), at the call; the tables are Clang 18's
        (c_builtin_args.py) for the target of ``ORION_CLANG_TARGET`` (x86-64 by default)."""
        if any(self.names_unresolved(a) for a in e.get("arguments") or () if a.get("type") != "BuiltinExpression"):
            return                      # (a typo in it: a dependent call, not checked; one in `__builtin_convertvector(u, V)`
            #                              is corrected as that is read)
        self.about(e)
        callee = e.get("callee") or {}
        if not self.check_on or callee.get("type") != "Identifier":
            return
        name = callee["name"]
        if name == "__arithmetic_fence":
            found = self.lookup(name)
            if found is None or self.nodes[found].get("builtin"):
                self.check_arithmetic_fence(e)
            return
        if name == "__builtin_vectorelements":
            found = self.lookup(name)
            if found is None or self.nodes[found].get("builtin"):
                self.check_vectorelements(e)
            return
        if name.startswith(("__builtin_elementwise_", "__builtin_reduce_")):
            found = self.lookup(name)
            if (found is None or self.nodes[found].get("builtin")) and self.check_vector_builtin(e, name):
                return
        if name in self._FILE_BUILTINS and self.lookup("FILE") is None:
            # (ASTContext::GetBuiltinType: GE_Missing_stdio — no `FILE` declared yet, so it is no builtin; audit9 P)
            found = self.lookup(name)
            if found is None or self.nodes[found].get("builtin"):
                self.type_reject(self.start_of(e), f"use of unknown builtin '{name}'")
                return
        if not name.startswith("__") and not name.startswith("_"):
            return
        found = self.lookup(name)
        if found is not None and not self.nodes[found].get("builtin"):
            return
        from . import c_builtin_args as tables
        target = self.builtin_target()
        ice = tables.GENERIC_ICE.get(name) or {"x86": tables.X86_ICE, "arm": tables.ARM_ICE,
                                               "aarch64": tables.AARCH64_ICE}[target].get(name) or ()
        checks = list(self._GENERIC_CHECKS.get(name, ())) + list(
            {"x86": tables.X86_CHECKS, "arm": tables.ARM_CHECKS, "aarch64": tables.AARCH64_CHECKS}[target].get(name, ()))
        family = {"x86": tables.X86_ARITY, "arm": tables.ARM_ARITY, "aarch64": tables.AARCH64_ARITY}[target]
        prototype = tables.GENERIC_ARITY.get(name) or family.get(name)
        at = self.start_of(e)
        arguments = e["arguments"]
        open_at = self.op_after(e["callee"], "(")
        if prototype is not None:
            # (the builtin's prototype, from its type string: Clang checks the call like any other)
            count, variadic, signature = prototype
            if not self.check_argument_count(e, arguments, count, variadic, open_at):
                return
            parameters = self.builtin_signature_types(signature, target)
            vectors = self.builtin_signature_types(signature, target, declared=True)
            for index, argument in enumerate(arguments[:count]):
                parameter = parameters[index + 1] if parameters is not None and index + 1 < len(parameters) else None
                if parameter is None and vectors is not None and index + 1 < len(vectors) \
                        and self.check_scalar_to_vector(vectors[index + 1], argument,
                                                        self.argument_start(argument, open_at)):
                    return
                made = self.rejects_made
                if parameter is not None and self.check_conversion(parameter, argument,
                                                                   self.argument_start(argument, open_at), "pass") \
                        and self.rejects_made != made:      # (a dropped warning does not stop the checks)
                    return
        if prototype is None and (self.check_atomic_builtin(e, name, arguments, at, open_at)
                                  or self.check_sync_builtin(e, name, arguments, at, open_at)):
            return
        if self.check_special_builtin(e, name, target, arguments, at, open_at):
            return
        if not ice and not checks:
            return

        def constant(index):
            """The value of argument ``index``: an int, None (not known), or False after reporting it."""
            if index >= len(arguments):
                return None
            if self.ice_problem(arguments[index]) == "error":
                self.type_reject(at, f"argument to '{name}' must be a constant integer")
                return False
            value = self.constant(arguments[index])
            return value if isinstance(value, int) else None

        for index in ice:
            if constant(index) is False:
                return
        type_code = 0
        for check in checks:
            kind = check[0]
            if kind == "x86_32_only":
                self.type_reject(at, "this builtin is only available on 32-bit targets")
                return
            if kind == "distinct":
                values = [constant(i) for i in check[1]]
                if any(v is False for v in values):     # (not `False in`: 0 == False)
                    return
                known = [v for v in values if isinstance(v, int)]
                if len(known) != len(set(known)):
                    self.type_reject(at, "tile arguments must refer to different tiles")
                    return
                continue
            if kind == "neon_pointer":
                if check[1] < len(arguments) and type_code is not None:
                    element = self.neon_element(type_code, target)
                    if element is not None:
                        pointer = ("p", with_quals(element, {"const"} if check[2] else ()), frozenset())
                        argument = arguments[check[1]]
                        if self.check_conversion(pointer, argument, self.argument_start(argument, open_at),
                                                 "assign"):
                            return
                continue
            if kind == "neon_type":
                if not arguments:
                    continue
                value = constant(len(arguments) - 1)
                if value is False:
                    return
                if value is None:
                    type_code = None
                    continue
                type_code = min(value, 64)
                if type_code > 63 or not (check[1] >> type_code) & 1:
                    self.type_reject(at, "incompatible constant for this __builtin_neon function")
                    return
                continue
            value = constant(check[1])
            if value is False:
                return
            if value is None:
                continue
            if kind in ("range", "warn_range", "neon_range"):
                low, high = check[2], check[3]
                if kind == "neon_range":
                    if isinstance(high, tuple):
                        if type_code is None:
                            continue
                        high = self.neon_lanes(type_code, high[1], high[2])
                        if high is None:
                            continue
                    high = high + low
                if low <= value <= high:
                    continue
                if kind == "warn_range":     # (DiagRuntimeBehavior: not in unevaluated / unreachable code, not
                    loc = self.loc_at(at, at + 1) if at is not None else None     # in a system header)
                    if self.unevaluated or self.dead_depth or (loc is not None
                                                               and getattr(loc, "in_system_header", False)):
                        continue
                self.type_reject(at, f"argument value {value} is outside the valid range [{low}, {high}]")
                return
            message = None
            if kind == "multiple" and value % check[2]:
                message = f"argument should be a multiple of {check[2]}"
            elif kind == "power2" and not (value > 0 and value & (value - 1) == 0):
                message = "argument should be a power of 2"
            elif kind in ("shifted_byte", "shifted_byte_xxff"):
                low_bits = value & ((1 << check[2]) - 1)
                if not self.shifted_byte(low_bits) and not (kind == "shifted_byte_xxff" and 0 < low_bits < 0x10000
                                                            and low_bits & 0xFF == 0xFF):
                    message = "argument should be an 8-bit value shifted by a multiple of 8 bits" + (
                        ", or in the form 0x??FF" if kind == "shifted_byte_xxff" else "")
            elif kind == "set" and value not in check[2]:
                message = check[3]
            elif kind == "rounding":
                if not (value in (4, 8) or (not check[2] and value == 12) or (check[2] and 8 <= value <= 11)):
                    message = "invalid rounding argument"
            elif kind == "scale" and value not in (1, 2, 4, 8):
                message = "scale argument must be 1, 2, 4, or 8"
            elif kind == "cde_coproc":
                self.type_reject(self.written_start(arguments[check[1]]), f"coprocessor {value} must be configured as "
                                                                          f"CDE")
                return
            elif kind == "alloca_align":
                if not (value > 0 and value & (value - 1) == 0):
                    message = "requested alignment is not a power of 2"
                elif value < 8:
                    message = "requested alignment must be 8 or greater"
                elif value > 2147483647:
                    message = "requested alignment must be 2147483647 or smaller"
            elif kind == "power2_alignment" and not (value > 0 and value & (value - 1) == 0):
                message = "requested alignment is not a power of 2"
            if message is not None:
                self.type_reject(at, message)
                return

    # -- SVE types on an AArch64 target without SVE (Clang's checkTypeSupport, the default -march) ---------------
    def sve_type_name(self, ct):
        """The SVE type ``ct`` is (directly, through typedefs), or None (only on an AArch64 target)."""
        if self.builtin_target() != "aarch64":
            return None
        resolved = self.resolve(ct)
        if resolved is None or resolved[1] or not isinstance(resolved[0], str):
            return None
        from orionparser.languages.c.clang_builtins import AARCH64_TYPES
        words = [w for w in resolved[0].split() if w not in ("const", "volatile", "restrict", "_Atomic")]
        return words[0] if len(words) == 1 and words[0] in AARCH64_TYPES else None

    def check_sizeless_specifiers(self, info, ct):
        """A block-scope object of an SVE sizeless type: `_Atomic`, `_Alignas` and the `aligned` attribute cannot be
        applied to it (Clang's SemaType / AddAlignedAttr, before the target-support check)."""
        self.about(None)
        name = self.sve_type_name(ct)
        decl = getattr(self, "cur_decl", None)
        if name is None or not self.check_on or not isinstance(decl, dict):
            return
        import re
        start, end = self.start_of(decl), self.end_of(decl)
        if start is None or end is None:
            return
        text = self.source[start:end]
        found = re.search(r"\b_Atomic\b", text)
        if found is not None:
            self.type_reject(start + found.start(), f"_Atomic cannot be applied to sizeless type '{name}' ")
            return
        found = re.search(r"\b_Alignas\b|\balignas\b", text)
        if found is not None:
            self.type_reject(start + found.start(), f"'_Alignas' attribute cannot be applied to sizeless type "
                                                    f"'{name}'")
            return
        found = re.search(r"__attribute__\s*\(\(.*?\b(aligned)\b", text, re.S)
        if found is not None:
            self.type_reject(start + found.start(1), f"'aligned' attribute cannot be applied to sizeless type "
                                                     f"'{name}'")

    def check_sve_local(self, ct, offset):
        self.about(None)
        name = self.sve_type_name(ct)
        if name is not None and self.check_on:
            self.type_reject(offset, f"SVE vector type '{name}' cannot be used in a target without sve")

    def check_sve_function(self, node, parameter_cts, offset, definition=None):
        """At the end of a definition: a parameter or the result of an SVE type (at the function's name)."""
        self.about(definition)
        if not self.check_on:
            return
        function = self.resolve(self.ctype.get(node))
        returned = (function[0], function[1][1:]) if function is not None and function[1][:1] == ("func",) else None
        for ct in list(parameter_cts) + [returned]:
            name = self.sve_type_name(ct) if ct is not None else None
            if name is not None:
                self.type_reject(offset, f"SVE vector type '{name}' cannot be used in a target without sve")
                return

    # -- the builtins Clang checks by hand (SemaChecking.cpp) ---------------------------------------------------
    def check_argument_count(self, e, arguments, count, variadic, open_at):
        """Clang's checkArgCount / the prototype: too few at the `)`, too many at the first extra argument.
        False if an error was reported."""
        if len(arguments) < count:
            end = self.end_of(e)
            self.type_reject(end - 1 if end is not None and self.source[end - 1] == ")" else None,
                             f"too few arguments to function call, expected {'at least ' if variadic else ''}"
                             f"{count}, have {len(arguments)}")
            return False
        if len(arguments) > count and not variadic:
            self.type_reject(self.argument_start(arguments[count], open_at),
                             f"too many arguments to function call, expected {count}, have {len(arguments)}")
            return False
        return True

    # -- declarations named like a builtin (audit9 D6, spec §12.17.1) ------------------------------------------------
    _BUILTIN_CLASSES = {}

    def builtin_name_class(self, name):
        """How Clang treats a declaration of ``name`` on this target: None (no builtin), "library" (printf, memcpy ...:
        any type, a definition are fine), "cannot" (a builtin with a type of its own: "cannot redeclare builtin
        function") or "typed" (a prototype: a definition is an error, another type conflicts)."""
        target = self.builtin_target()
        table = self._BUILTIN_CLASSES.get(target)
        if table is None:
            from orionparser.languages.c import clang_builtin_decls as D
            from orionparser.languages.c.pipeline import _IMPLICIT_PREFIXES, _known_builtins
            up = target.upper()
            library = D.LIBRARY_COMMON | getattr(D, "LIBRARY_" + up)
            cannot = (D.NO_REDECLARE_COMMON | getattr(D, "NO_REDECLARE_" + up)) - library
            absent = D.ABSENT_COMMON | getattr(D, "ABSENT_" + up)
            extra = D.EXTRA_COMMON | getattr(D, "EXTRA_" + up)
            header = getattr(D, "HEADER_COMMON", frozenset()) | getattr(D, "HEADER_" + up, frozenset())
            typed = {n for n in _known_builtins() if n.startswith(_IMPLICIT_PREFIXES)} | set(extra) | set(header)
            typed -= library | cannot | absent
            table = self._BUILTIN_CLASSES[target] = (library, cannot, typed)
        library, cannot, typed = table
        if name in library:
            # (-ffreestanding, the lenient tier: no library function is a builtin; the other builtins stay)
            return None if getattr(self.unit, "lenient", False) else "library"
        if name in self._FILE_BUILTINS:
            # (ASTContext::GetBuiltinType: a builtin of `FILE *` is one once a `FILE` is declared — Sema's
            # setFILEDecl, by a typedef or a tag of that name; audit9 Q)
            return "typed" if self.file_type() is not None else None
        return "cannot" if name in cannot else "typed" if name in typed else None

    def file_type(self):
        """The type `FILE` stands for in the builtins' types (the last typedef or tag named so), or None."""
        found = self.lookup("FILE")
        if found is not None and found in self.typedef_ct:
            return self.typedef_ft.get(found) or ("b", "FILE", frozenset())
        found = self.lookup_tag("FILE")
        return self.tag_ft(found) if found is not None else None

    def runtime_builtin(self, name):
        """A runtime function (the attribute `i` of Builtins*.def: ``__clear_cache``): it may be defined."""
        from orionparser.languages.c import clang_builtin_decls as D
        return name in getattr(D, "RUNTIME_COMMON", ()) or name in getattr(D, "RUNTIME_" + self.builtin_target().upper(),
                                                                          ())

    def builtin_prototype(self, name, target):
        """(parameters, variadic, type string) of a builtin with a prototype, or None."""
        from . import c_builtin_args as tables
        family = {"x86": tables.X86_ARITY, "arm": tables.ARM_ARITY, "aarch64": tables.AARCH64_ARITY}[target]
        prototype = tables.GENERIC_ARITY.get(name) or family.get(name)
        if prototype is None:
            from orionparser.languages.c.clang_builtins import EXTRA_SIGNATURES
            signature = EXTRA_SIGNATURES.get(target, {}).get(name) or EXTRA_SIGNATURES.get("generic", {}).get(name)
            if signature is not None:
                types = self.builtin_signature_types(signature, target, declared=True)
                prototype = (len(types) - 1, signature.endswith("."), signature) if types else None
        return prototype

    def builtin_declared_type(self, name):
        """The type of Clang's implicit declaration of the builtin ``name`` (ASTContext::GetBuiltinType: its type
        string, Builtins*.def), for a redeclaration: the types Orion does not model otherwise (vectors, SVE types,
        __fp16, _Float16, __bf16 …) are opaque ``("b", spelling)`` — no type Orion gives a declaration is one of
        them, so a declaration of a modelled type conflicts, one of an unmodelled type (None) is not known; a
        va_list is not known.  None if the builtin has no prototype."""
        target = self.builtin_target()
        prototype = self.builtin_prototype(name, target)
        if prototype is None:
            return None
        count, variadic, signature = prototype
        types = self.builtin_signature_types(signature, target, declared=True)
        if types is None or len(types) != count + 1:
            return None
        if count == 0 and variadic:
            return ("f", types[0], None, False, None)       # ("v.": Clang makes a function without a prototype)
        return ("f", types[0], tuple(types[1:]), bool(variadic), None)

    def builtin_function_type(self, name):
        """The full function type of a builtin with a prototype (its type string, Builtins.def), or None where Orion
        does not model a type of it (vectors, va_list ...)."""
        from . import c_builtin_args as tables
        target = self.builtin_target()
        family = {"x86": tables.X86_ARITY, "arm": tables.ARM_ARITY, "aarch64": tables.AARCH64_ARITY}[target]
        prototype = tables.GENERIC_ARITY.get(name) or family.get(name)
        if prototype is None:
            return None
        count, variadic, signature = prototype
        types = self.builtin_signature_types(signature, target)
        if types is None or len(types) != count + 1 or any(t is None for t in types):
            return None
        if any(t == B("void") for t in types[1:]):
            return None
        return ("f", types[0], tuple(types[1:]), bool(variadic), None)

    def library_declared_type(self, name):
        """The type of Clang's implicit declaration of the library function ``name`` (its `__builtin_` twin's, or a
        LIBBUILTIN's of its own: ``LIBRARY_SIGNATURES``), or None where Orion does not know it."""
        expected = self.builtin_declared_type("__builtin_" + name)
        if expected is not None:
            return expected
        from orionparser.languages.c.clang_builtins import LIBRARY_SIGNATURES
        signature = LIBRARY_SIGNATURES.get(name)
        if signature is None:
            return None
        types = self.builtin_signature_types(signature, self.builtin_target(), declared=True)
        if types is None or any(t is None for t in types):
            return None
        variadic = signature.endswith(".")
        return ("f", types[0], tuple(types[1:]), variadic, None)

    def check_library_redeclaration(self, name, offset, new):
        """Clang's MergeFunctionDecl: a library function (printf, strlen ...) redeclared or defined with a type that is
        not compatible with its builtin type is a warning (-Wincompatible-library-redeclaration; an error only
        where a pragma makes it one: spec 12.22.10)."""
        if not self.diag_pragmas:
            return                  # (nothing can make it an error: do not work out the types)
        expected = self.library_declared_type(name)
        if expected is not None and new is not None and new[0] == "f" \
                and self.redeclared_function_compatible(expected, new) is False:
            self.type_reject(offset, f"incompatible redeclaration of library function '{name}'", "warning")

    def check_builtin_function_declaration(self, name, offset, new, static, definition, overloadable=False,
                                           fresh=True):
        """A function declared or defined with the name of a builtin of the target (Clang's MergeFunctionDecl and
        ActOnStartOfFunctionDef): "cannot redeclare builtin function", a type that conflicts with the builtin's
        prototype, "definition of builtin function".  A ``static`` function or an ``overloadable`` one is another
        function; a library function (printf ...) may be redeclared and defined."""
        self.about(None)
        if not self.check_on or offset is None or static or overloadable:
            return
        kind = self.builtin_name_class(name)
        from orionparser.languages.c.clang_builtins import STDIO_FILE_LIBRARY
        if fresh and self.diag_pragmas and (name in STDIO_FILE_LIBRARY or name in self._FILE_BUILTINS):
            # (LazilyCreateBuiltin: the type of a builtin of `FILE *` is not known before a `FILE` is declared —
            # -Wbuiltin-requires-header; after it, a library function like the others)
            if self.file_type() is None:
                self.type_reject(offset, f"declaration of built-in function '{name}' requires inclusion of the "
                                         f"header <stdio.h>", "warning")
                return
            if name in STDIO_FILE_LIBRARY:
                self.check_library_redeclaration(name, offset, new)
                return
        if kind == "library":
            if fresh:
                self.check_library_redeclaration(name, offset, new)
            return
        if kind is None:
            return
        if kind == "cannot":
            self.type_reject(offset, f"cannot redeclare builtin function '{name}'")
            return
        expected = self.builtin_declared_type(name)
        if expected is not None and new is not None and new[0] == "f" \
                and self.redeclared_function_compatible(expected, new) is False:
            self.type_reject(offset, f"conflicting types for '{name}'")
            return
        if definition and not self.runtime_builtin(name):
            self.type_reject(offset, f"definition of builtin function '{name}'")

    def check_builtin_use(self, name, e):
        """A builtin the program names but does not call (``p = __builtin_abs``, ``sizeof __builtin_trap``, the
        operand of a comma that is called): Clang's "builtin functions must be directly called", at the name (a
        callee in parentheses is a call).  Only a name nothing declared: a declaration of the program is a function."""
        self.about(None)
        if not self.check_on or self.builtin_name_class(name) not in ("typed", "cannot"):
            return
        self.type_reject(self.parenthesized_start(e), "builtin functions must be directly called")

    _PAREN_WORDS = frozenset({"sizeof", "_Alignof", "__alignof", "__alignof__", "return", "case", "else", "do"})

    def parenthesized_start(self, e):
        """Where ``e`` starts as written with the parentheses that are a ParenExpr around it (not a call's, not an
        ``if (…)``'s: Clang points at the outermost one)."""
        start, end, source = self.start_of(e), self.end_of(e), self.source
        if start is None or end is None:
            return start
        while True:
            before = start - 1
            while before >= 0 and source[before].isspace():
                before -= 1
            after = end
            while after < len(source) and source[after].isspace():
                after += 1
            if not (before >= 0 and source[before] == "(" and after < len(source) and source[after] == ")"):
                return start
            prior = before - 1
            while prior >= 0 and source[prior].isspace():
                prior -= 1
            if prior >= 0 and (source[prior] in ")]" or source[prior].isalnum() or source[prior] == "_"):
                word_start = prior
                while word_start > 0 and (source[word_start - 1].isalnum() or source[word_start - 1] == "_"):
                    word_start -= 1
                if source[prior] in ")]" or source[word_start:prior + 1] not in self._PAREN_WORDS:
                    return start
            start, end = before, after + 1

    _PREDECLARED_TYPEDEFS = {"__NSConstantString": "__NSConstantString", "__int128_t": "__int128",
                             "__uint128_t": "unsigned __int128"}

    def check_predeclared_typedef(self, name, offset, node=None, enumerator=False):
        """A file-scope declaration of one of the typedef names Clang predeclares (``__NSConstantString``,
        ``__int128_t``, ``__uint128_t``): a typedef of another type is a "typedef redefinition with different
        types", anything else "redefinition as different kind of symbol" — at the name (audit9 T)."""
        self.about(None)
        wanted = self._PREDECLARED_TYPEDEFS.get(name)
        if wanted is None or not self.check_on or offset is None or self.fn is not None or len(self.scopes) != 1:
            return
        from orionparser.languages.c.system_headers import SOFT_TYPEDEFS
        if name not in SOFT_TYPEDEFS:
            return
        previous = self.scopes[-1].get(name)
        if previous is not None and previous != node:
            return                      # (the program's own earlier declaration reports it)
        if node is None:
            self.type_reject(offset, f"redefinition of '{name}'" if enumerator else
                                     f"redefinition of '{name}' as different kind of symbol")
            return
        new = self.canonical_type(self.typedef_ct.get(node), self.typedef_dims.get(node, ()))
        if new is None:
            return
        same = new == (("builtin", wanted), (), ())
        if not same:
            self.type_reject(offset, "typedef redefinition with different types")

    def check_builtin_object_declaration(self, name, offset, static):
        """A file-scope object (or a block-scope ``extern``) named like a builtin: a different kind of symbol."""
        self.about(None)
        if not self.check_on or offset is None or static:
            return
        if self.builtin_name_class(name) is not None:
            self.type_reject(offset, f"redefinition of '{name}' as different kind of symbol")

    def builtin_signature_types(self, signature, target, declared=False):
        """The full types of a builtin type string (Builtins.def's grammar, ASTContext's DecodeTypeFromStr):
        [returned, parameters …]; None for a type Orion does not model (vectors, half, va_list, FILE …).
        ``declared``: the types of the implicit declaration (builtin_declared_type) — the vectors, the SVE types,
        __fp16 / _Float16 / __bf16 / __float128, an address space are opaque ("b", Clang's spelling); FILE is the
        declared one; arrays decay."""
        lp64 = target in ("x86", "aarch64")
        out, i, n = [], 0, len(signature)
        try:
            while i < n and signature[i] != ".":
                prefixes = ""
                while i < n and signature[i] in "LZWNOSUI" and not (signature[i] == "S" and signature[i + 1:i + 2] == "J"):
                    prefixes += signature[i]
                    i += 1
                c = signature[i]
                t = None
                if c in "VqE":
                    i += 1
                    digits = i
                    while signature[i].isdigit():
                        i += 1
                    count = int(signature[digits:i])
                    inner = ""
                    while signature[i] in "LZWNOSUI":
                        inner += signature[i]
                        i += 1
                    if declared:
                        t = self.builtin_vector_type(c, count, signature[i], inner, target, lp64)
                    i += 1
                elif c == "X":
                    i += 1
                    inner = ""
                    while signature[i] in "LZWNOSUI":
                        inner += signature[i]
                        i += 1
                    base = signature[i]
                    # (`XLd`: _Complex long double; `XLLd` is no type)
                    t = B("_Complex " + ("float" if base == "f" else "long double" if "L" in inner else "double")) \
                        if base in "fd" and "L" not in prefixes and inner in ("", "L") and (base == "d" or not inner) \
                        else None
                    i += 1
                elif c == "Q":
                    if declared:
                        t = {"a": B("__SVCount_t"), "b": B("__externref_t")}.get(signature[i + 1])
                    i += 2
                elif c == "S" and signature[i + 1:i + 2] == "J":
                    i += 2
                else:
                    t = self.builtin_base_type(c, prefixes, target, lp64)
                    if (declared or c == "F") and t is None:        # (`F`: the type of a NSString literal, modelled)
                        t = self.builtin_declared_base(c, prefixes)
                    i += 1
                while i < n and signature[i] in "*&CDR":
                    m = signature[i]
                    i += 1
                    if m in "*&":
                        digits = i
                        while i < n and signature[i].isdigit():
                            i += 1
                        if i > digits and t is not None and declared:     # (an address space of the pointee)
                            t = B(f"__attribute__((address_space({signature[digits:i]}))) {self.builtin_spelling(t)}")
                    if m == "*":
                        t = ("p", t, frozenset()) if t is not None else None
                    elif m == "&":
                        t = None
                    elif m in "CDR" and t is not None:
                        t = with_quals(t, {{"C": "const", "D": "volatile", "R": "restrict"}[m]})
                if declared and len(out) and t is not None and t[0] == "a":
                    t = ("p", t[1], frozenset())
                out.append(t)
        except IndexError:
            return None
        return out

    def builtin_declared_base(self, c, prefixes):
        """The base types of builtin_signature_types(declared=True) Orion does not model otherwise."""
        if c == "h":
            return B("__fp16")
        if c == "x":
            return B("_Float16")
        if c == "y":
            return B("__bf16")
        if c == "d" and prefixes.count("L") == 2:
            return B("__float128")
        if c == "F":
            return B("__NSConstantString")
        if c == "P":
            return self.file_type()
        if c == "a" or (c == "A" and self.builtin_target() == "x86"):
            # (__builtin_va_list: on x86-64 an array of one `struct __va_list_tag`, as a parameter a pointer; a
            # struct passed by value on ARM / AArch64 — `A` there is a reference)
            return ("p", B("struct __va_list_tag"), frozenset()) if self.builtin_target() == "x86" \
                else B("__builtin_va_list")
        return None

    @staticmethod
    def builtin_spelling(t):
        """Clang's spelling of an opaque / builtin type of builtin_declared_type (its qualifiers after a vector)."""
        if t[0] == "p":
            return DeclChecks.builtin_spelling(t[1]) + " *" + "".join(" " + q for q in sorted(t[2]))
        quals = " ".join(q for q in ("const", "volatile", "restrict") if q in t[2])
        if not quals:
            return t[1]
        return f"{t[1]} {quals}" if t[1].startswith("__attribute__") else f"{quals} {t[1]}"

    def builtin_vector_type(self, kind, count, c, prefixes, target, lp64):
        """`V`/`E` (GNU / ext vectors) and `q` (SVE scalable vectors) of a builtin type string: opaque types named as
        Clang spells them (ASTContext::getVectorType, getScalableVectorType: AArch64SVEACLETypes.def)."""
        element = self.builtin_base_type(c, prefixes, target, lp64) or self.builtin_declared_base(c, prefixes)
        if element is None:
            return None
        name = element[1]
        if kind == "V":
            return B(f"__attribute__((__vector_size__({count} * sizeof({name})))) {name}")
        if kind == "E":
            return B(f"__attribute__((ext_vector_type({count}))) {name}")
        if name == "_Bool":
            return B("__SVBool_t") if count == 16 else B(f"__clang_svboolx{count // 16}_t")
        bits = {"char": 8, "signed char": 8, "unsigned char": 8, "short": 16, "unsigned short": 16, "int": 32,
                "unsigned int": 32, "long": 64 if lp64 else 32, "unsigned long": 64 if lp64 else 32,
                "long long": 64, "unsigned long long": 64, "__fp16": 16, "_Float16": 16, "float": 32,
                "double": 64, "__bf16": 16}.get(name)
        if bits is None:
            return None
        if name == "__bf16":
            family = "bfloat"
        elif name in ("__fp16", "_Float16", "float", "double"):
            family = "float"
        elif name.startswith("unsigned") or (name == "char" and target != "x86"):
            family = "uint"
        else:
            family = "int"
        tuple_size = count * bits // 128
        if tuple_size == 1:
            return B(f"__SV{family.capitalize()}{bits}_t")
        return B(f"__clang_sv{family}{bits}x{tuple_size}_t")

    @staticmethod
    def builtin_base_type(c, prefixes, target, lp64):
        unsigned = "U" in prefixes
        longs = prefixes.count("L")
        if c == "v":
            return B("void")
        if c == "b":
            return B("_Bool")
        if c == "c":
            return B("unsigned char" if unsigned else "signed char" if "S" in prefixes else "char")
        if c == "s":
            return B("unsigned short" if unsigned else "short")
        if c == "i":
            if "Z" in prefixes:
                name = "int"
            elif "W" in prefixes:
                name = "long" if lp64 else "long long"
            elif "N" in prefixes:
                name = "int" if lp64 else "long"
            elif "O" in prefixes:
                name = "long long"
            else:
                name = {0: "int", 1: "long", 2: "long long", 3: "__int128"}[longs]
            return B(("unsigned " + name) if unsigned else name)
        if c == "f":
            return B("float")
        if c == "d":
            return B("long double") if longs == 1 else None if longs else B("double")
        if c == "z":
            return B("unsigned long" if lp64 else "unsigned int")
        if c == "Y":
            return B("long" if lp64 else "int")
        if c == "w":
            return B("int" if target == "x86" else "unsigned int")
        if c == "p":
            return B("int")
        return None

    def neon_element(self, type_code, target):
        """Clang's getNeonEltType: the element type a NEON type code stands for (the pointer argument)."""
        element, unsigned = type_code & 0xF, bool(type_code & 0x10)
        aarch64 = target == "aarch64"
        int64 = "long" if aarch64 else "long long"
        if element == 0:
            return B("unsigned char" if unsigned else "signed char")
        if element == 1:
            return B("unsigned short" if unsigned else "short")
        if element == 2:
            return B("unsigned int" if unsigned else "int")
        if element == 3:
            return B(("unsigned " if unsigned else "") + int64)
        if element == 4:
            return B("unsigned char" if aarch64 else "signed char")
        if element == 5:
            return B("unsigned short" if aarch64 else "short")
        if element == 6:
            return B("unsigned " + int64)
        if element == 9:
            return B("float")
        if element == 10:
            return B("double")
        return None

    def string_literal_value(self, e):
        """The characters of a string literal argument (its parts joined), or None if it is not one (Clang's
        IgnoreParenImpCasts: parentheses are not nodes)."""
        if not isinstance(e, dict) or e.get("type") != "StringLiteral":
            return None
        out = []
        for part in e.get("parts") or ():
            if '"' not in part:
                return None
            body = part[part.index('"') + 1:part.rindex('"')]
            out.append(body.replace('\\\\', '\\'))
        return "".join(out)

    _EXCLUSIVE = ("__builtin_arm_ldrex", "__builtin_arm_ldaex", "__builtin_arm_strex", "__builtin_arm_stlex")
    _PSTATE = {"spsel": 15, "daifclr": 15, "daifset": 15, "pan": 15, "uao": 15, "dit": 15, "ssbs": 15, "tco": 15,
               "allint": 1, "pm": 1}

    _FILE_BUILTINS = frozenset({"__builtin___fprintf_chk", "__builtin___vfprintf_chk", "__builtin_fprintf",
                                "__builtin_fscanf", "__builtin_vfprintf", "__builtin_vfscanf"})

    def vector_elements(self, e):
        """The number of elements of the fixed-size vector type ``__builtin_vectorelements(…)`` is given (a type name
        or an expression), or None (not a vector, a sizeless one, not known)."""
        operand = e["arguments"][0]
        t = self.type_name_ft(operand) if operand.get("type") == "TypeName" else self.value_ft(operand)
        if t is None or t[0] != "b":
            return None
        shape = vector_shape(t[1])
        return None if shape is None else shape[1]

    def check_vectorelements_operand(self, e):
        """`__builtin_vectorelements(x)`: its operand must be a vector (Clang's err_builtin_non_vector_type: at the
        keyword for a type name, at the `(` for an expression); only a type known to be no vector is reported."""
        self.about(e)
        if not self.check_on:
            return
        operand = e["arguments"][0]
        if operand.get("type") == "TypeName":
            if self.attribute_in((self.leading_attributes(self.start_of(operand)), self.end_of(operand))):
                return                  # (`__attribute__((vector_size(8))) int`: the type is not modelled here)
            t = self.type_name_ft(operand)
            at = self.start_of(e)
        else:
            t = self.value_ft(operand)
            at = self.next_op(self.start_of(e) + len(e["name"]), "(")
        if t is None:
            return
        if t[0] == "b" and not (self.known_kind(t) or t[1] == "_Bool" or t[1].startswith("_Complex")):
            return                      # (a vector, an SVE type, a type Orion does not know)
        if t[0] == "s" and not self.known_kind(t):
            return
        self.type_reject(at, " argument to __builtin_vectorelements must be of vector type")

    def check_vectorelements(self, e):
        """`__builtin_vectorelements(v)` (Clang 18's VectorElementsExpr, a keyword-like builtin): an operand is
        required ("expected expression" at the `)`) and must be a vector (at the `(`); vectors are not modelled, so
        only a type Orion knows to be no vector is reported."""
        arguments = e["arguments"]
        end = self.end_of(e)
        if not arguments:
            self.type_reject(end - 1 if end is not None and self.source[end - 1] == ")" else None,
                             "expected expression")
            return
        t = self.value_ft(arguments[0])
        if (t is not None and self.known_kind(t)) or len(arguments) > 1:
            self.type_reject(self.op_after(e["callee"], "("), " argument to __builtin_vectorelements must be of "
                                                              "vector type")

    def check_arithmetic_fence(self, e):
        """Clang's SemaBuiltinArithmeticFence (audit9 P): not on ARM ("builtin is not supported on this target", at
        the call), else one argument of a floating, complex or vector-of-floating type (at the `)`)."""
        arguments = e["arguments"]
        if self.builtin_target() == "arm":
            self.type_reject(self.start_of(e), "builtin is not supported on this target")
            return
        if not self.check_argument_count(e, arguments, 1, False, self.op_after(e["callee"], "(")):
            return
        t = self.value_ft(arguments[0])
        if t is not None and self.known_kind(t) and not self.is_floating(t):
            end = self.end_of(e)
            self.type_reject(end - 1 if end is not None and self.source[end - 1] == ")" else None,
                             f"invalid operand of type {self.show(t)} where floating, complex or a vector of such "
                             f"types is required")

    def check_scalar_to_vector(self, parameter, argument, offset):
        """A scalar (arithmetic or pointer) argument for a vector parameter of a builtin (Clang's
        CheckSingleAssignmentConstraints: "passing 'int' to parameter of incompatible type '…' (vector of 8 'signed
        char' values)"; a vector argument is the vector rules': audit9 W 2).  True if reported."""
        if parameter is None or parameter[0] != "b":
            return False
        shape = vector_shape(parameter[1])
        if shape is None:
            return False
        source = self.value_ft(argument)
        if source is None or not (self.is_arithmetic(source) or self.is_pointer(source)):
            return False
        element, count = shape
        made = self.rejects_made
        self.type_reject(offset, f"passing {self.show(source)} to parameter of incompatible type "
                                 f"'{parameter[1]}' (vector of {count} '{element}' values)")
        return self.rejects_made != made

    def check_special_builtin(self, e, name, target, arguments, at, open_at):
        """The builtins Clang checks by hand: __builtin_cpu_supports / __builtin_cpu_is (x86), the ARM special
        registers (rsr / wsr), the exclusive loads and stores, the AArch64 memory tagging builtins.  True if an
        error was reported."""
        from . import c_builtin_args as tables
        classification = {"__builtin_isfinite": 0, "__builtin_isinf": 0, "__builtin_isinf_sign": 0,
                          "__builtin_isnan": 0, "__builtin_isnormal": 0, "__builtin_issubnormal": 0,
                          "__builtin_iszero": 0, "__builtin_issignaling": 0, "__builtin_isfpclass": 0,
                          "__builtin_fpclassify": 5}
        if name in classification and len(arguments) > classification[name]:
            # (SemaBuiltinFPClassification: a real floating argument, at its start)
            argument = arguments[classification[name]]
            t = self.value_ft(argument)
            vector = self.vector_of(unqual(t)) if name == "__builtin_isfpclass" else None
            if vector is not None and self.is_real_floating(B(vector[0])):
                t = None                # (__builtin_isfpclass: a vector of real floating elements too, Clang 18)
            if t is not None and not self.is_real_floating(t):
                self.type_reject(self.argument_start(argument, open_at),
                                 f"floating point classification requires argument of floating point type "
                                 f"(passed in {self.show(t)})")
                return True
        if name == "__builtin___CFStringMakeConstantString" and arguments:
            # (Sema::CheckObjCString: after IgnoreParenCasts, an ordinary string literal)
            inner = arguments[0]
            while isinstance(inner, dict) and inner.get("type") == "CastExpression":
                inner = inner["operand"]
            from .c_constant import string_prefix
            if inner.get("type") != "StringLiteral" or string_prefix(inner.get("parts") or ()) not in ("",):
                self.type_reject(self.argument_start(inner, open_at), "CFString literal is not a string constant")
                return True
            return False
        if name == "__builtin_expect_with_probability" and len(arguments) == 3:
            # (SemaBuiltinExpectWithProbability: the probability is a constant floating-point value in [0.0, 1.0])
            found, _ = self.evaluator.fold(arguments[2], constant=True)
            found = found.value if isinstance(found, Int) else found
            where = self.argument_start(arguments[2], open_at)
            if isinstance(found, complex) or not isinstance(found, (int, float)):
                self.type_reject(where, "probability argument to __builtin_expect_with_probability must be "
                                        "constant floating-point expression")
                return True
            if not (0.0 <= float(found) <= 1.0):
                self.type_reject(where, "probability argument to __builtin_expect_with_probability is outside the "
                                        "range [0.0, 1.0]")
                return True
            return False
        if name == "__builtin_function_start":
            # (SemaBuiltinFunctionStart: the address of a function, at the start of the call)
            if not self.check_argument_count(e, arguments, 1, False, open_at):
                return True
            from .c_constant import Ptr
            found, _ = self.evaluator.fold(arguments[0], constant=True)
            if not (isinstance(found, Ptr) and isinstance(found.base, tuple) and found.base[0] == "func"
                    and not found.nbytes):
                self.type_reject(at, "argument must be a function")
                return True
            return False
        if name in ("__builtin_setjmp", "__builtin_longjmp"):
            # (SemaBuiltinSetjmp / SemaBuiltinLongjmp: not on a target without SjLj lowering — AArch64; the
            # second argument of longjmp is the constant 1)
            if target == "aarch64":
                self.type_reject(at, f"{name} is not supported for the current target")
                return True
            if name == "__builtin_longjmp" and len(arguments) == 2:
                if self.ice_problem(arguments[1]) == "error":
                    self.type_reject(at, f"argument to '{name}' must be a constant integer")
                    return True
                value = self.constant(arguments[1])
                if isinstance(value, int) and value != 1:
                    self.type_reject(at, f"argument to {name} must be a constant 1")
                    return True
            return False
        if target == "x86" and name in ("__builtin_cpu_supports", "__builtin_cpu_is"):
            if not arguments:
                return False
            value = self.string_literal_value(arguments[0])
            if value is None:
                self.type_reject(at, "expression is not a string literal")
                return True
            if name == "__builtin_cpu_supports" and value not in tables.X86_CPU_SUPPORTS:
                self.type_reject(at, "invalid cpu feature string for builtin")
                return True
            if name == "__builtin_cpu_is" and value not in tables.X86_CPU_IS:
                self.type_reject(at, "invalid cpu name for builtin")
                return True
            return False
        if target not in ("arm", "aarch64"):
            return False
        if name in self._EXCLUSIVE:
            return self.check_exclusive(name, target, arguments, at, open_at, e)
        registers = ("__builtin_arm_rsr", "__builtin_arm_rsrp", "__builtin_arm_wsr", "__builtin_arm_wsrp",
                     "__builtin_arm_rsr64", "__builtin_arm_wsr64") + (
            ("__builtin_arm_rsr128", "__builtin_arm_wsr128") if target == "aarch64" else ())
        if name in registers:
            fields, allow_name = (3, False) if target == "arm" and name.endswith("64") else (5, True)
            return self.check_special_register(name, target, arguments, at, fields, allow_name)
        if target == "aarch64" and name in ("__builtin_arm_irg", "__builtin_arm_addg", "__builtin_arm_gmi",
                                            "__builtin_arm_ldg", "__builtin_arm_stg", "__builtin_arm_subp"):
            return self.check_memory_tagging(name, arguments, at, open_at, e)
        return False

    def check_special_register(self, name, target, arguments, at, expected, allow_name):
        """Clang's SemaBuiltinARMSpecialReg: "cp<n>:<opc1>:c<CRn>:c<CRm>:<opc2>" (ARM) or "o0:op1:CRn:CRm:op2"
        (AArch64), three fields for the ARM 64-bit forms, or a register name; an AArch64 PSTATE write takes an
        immediate in its range."""
        if not arguments:
            return False
        register = self.string_literal_value(arguments[0])
        if register is None:
            self.type_reject(at, "expression is not a string literal")
            return True
        fields = register.split(":")
        if len(fields) != expected and not (allow_name and len(fields) == 1):
            self.type_reject(at, "invalid special register for builtin")
            return True
        if len(fields) > 1:
            valid = True
            if target == "arm":
                first = fields[0].lower()
                valid = first.startswith("cp") or first.startswith("p")
                if valid:
                    fields[0] = fields[0][2:] if first.startswith("cp") else fields[0][1:]
                valid = valid and fields[2].lower().startswith("c")
                if valid:
                    fields[2] = fields[2][1:]
                if len(fields) == 5:
                    valid = valid and fields[3].lower().startswith("c")
                    if valid:
                        fields[3] = fields[3][1:]
            ranges = [1 if target == "aarch64" else 15, 7, 15, 15, 7] if len(fields) == 5 else [15, 7, 15]
            for field, high in zip(fields, ranges):
                if not re.fullmatch(r"-?[0-9]+", field) or not 0 <= int(field) <= high:
                    valid = False
            if not valid:
                self.type_reject(at, "invalid special register for builtin")
                return True
            return False
        if target == "aarch64" and len(arguments) == 2 and name not in ("__builtin_arm_rsr128",
                                                                       "__builtin_arm_wsr128"):
            limit = self._PSTATE.get(register.lower())
            if limit is not None:
                if self.ice_problem(arguments[1]) == "error":
                    self.type_reject(at, f"argument to '{name}' must be a constant integer")
                    return True
                value = self.constant(arguments[1])
                if isinstance(value, int) and not 0 <= value <= limit:
                    self.type_reject(at, f"argument value {value} is outside the valid range [0, {limit}]")
                    return True
        return False

    def type_bits(self, t, target):
        if t is None:
            return None
        if t[0] == "p":
            return 32 if target == "arm" else 64
        name = self.integer_name(t) if t[0] in ("b", "e") else None
        if t[0] == "b" and t[1] in ("float", "double", "long double"):
            return {"float": 32, "double": 64, "long double": 64 if target == "arm" else 128}[t[1]]
        if name is None:
            return None
        plain = name.replace("unsigned ", "").replace("signed ", "")
        return {"_Bool": 8, "char": 8, "short": 16, "int": 32, "long": 32 if target == "arm" else 64,
                "long long": 64, "__int128": 128}.get(plain)

    def check_exclusive(self, name, target, arguments, at, open_at, e):
        """Clang's CheckARMBuiltinExclusiveCall."""
        load = name in ("__builtin_arm_ldrex", "__builtin_arm_ldaex")
        if not self.check_argument_count(e, arguments, 1 if load else 2, False, open_at):
            return True
        pointer = self.value_ft(arguments[0 if load else 1])
        if pointer is None or not self.judged(pointer):
            return False
        if pointer[0] != "p":
            self.type_reject(at, f"address argument to atomic builtin must be a pointer ({self.show(pointer)} invalid)")
            return True
        value = pointer[1]
        if value is None:
            return False
        allowed = {"volatile", "const"} if load else {"volatile"}
        if not quals_of(value) <= allowed:
            address = ("p", with_quals(unqual(value), allowed), frozenset())
            self.type_reject(at, f"passing {self.show(pointer)} to parameter of type {self.show(address)} discards "
                                 f"qualifiers", "ext")
            return True
        if not (self.is_integer(value) or self.is_pointer(value) or self.is_real_floating(value)):
            if self.known_kind(value) or value[0] in ("s", "a", "f"):
                self.type_reject(at, f"address argument to atomic builtin must be a pointer to integer, "
                                     f"floating-point or pointer ({self.show(pointer)} invalid)")
                return True
            return False
        bits = self.type_bits(value, target)
        if bits is not None and bits > (64 if target == "arm" else 128):
            self.type_reject(at, f"address argument to load or store exclusive builtin must be a pointer to 1,2,4 or "
                                 f"8 byte type ({self.show(pointer)} invalid)")
            return True
        if not load:
            return self.check_conversion(unqual(value), arguments[0], self.argument_start(arguments[0], open_at),
                                         "pass")
        return False

    def check_memory_tagging(self, name, arguments, at, open_at, e):
        """Clang's SemaBuiltinARMMemoryTaggingCall (AArch64 MTE)."""
        counts = {"__builtin_arm_irg": 2, "__builtin_arm_addg": 2, "__builtin_arm_gmi": 2, "__builtin_arm_ldg": 1,
                  "__builtin_arm_stg": 1}
        if name in counts and not self.check_argument_count(e, arguments, counts[name], False, open_at):
            return True
        if name == "__builtin_arm_subp":
            if len(arguments) < 2:
                return False
            types = [self.value_ft(a) for a in arguments[:2]]
            nulls = [self.null_constant(a) for a in arguments[:2]]
            for word, t, null in zip(("first", "second"), types, nulls):
                if t is not None and self.known_kind(t) and t[0] != "p" and null is False:
                    self.type_reject(at, f"{word} argument of MTE builtin function must be a null or a pointer "
                                         f"({self.show(t)} invalid)")
                    return True
            a, b = types
            if self.is_pointer(a) and self.is_pointer(b) and nulls[0] is False and nulls[1] is False \
                    and a[1] is not None and b[1] is not None \
                    and self.compatible(strip_cvr(a[1]), strip_cvr(b[1]), quals=False) is False:
                self.type_reject(at, f"{self.show(a)} and {self.show(b)} are not pointers to compatible types")
                return True
            if a is not None and b is not None and self.known_kind(a) and self.known_kind(b) \
                    and not self.is_pointer(a) and not self.is_pointer(b):
                self.type_reject(at, f"at least one argument of MTE builtin function must be a pointer "
                                     f"({self.show(a)}, {self.show(b)} invalid)")
                return True
            return False
        first = self.value_ft(arguments[0])
        if first is not None and self.known_kind(first) and first[0] != "p":
            self.type_reject(at, f"first argument of MTE builtin function must be a pointer ({self.show(first)} "
                                 f"invalid)")
            return True
        if name in ("__builtin_arm_irg", "__builtin_arm_gmi"):
            second = self.value_ft(arguments[1]) if name == "__builtin_arm_irg" else self.expr_ft(arguments[1])
            if second is not None and self.known_kind(second) and not self.is_integer(second):
                self.type_reject(at, f"second argument of MTE builtin function must be an integer type "
                                     f"({self.show(unqual(second))} invalid)")
                return True
        if name == "__builtin_arm_addg":
            if self.ice_problem(arguments[1]) == "error":
                self.type_reject(at, f"argument to '{name}' must be a constant integer")
                return True
            value = self.constant(arguments[1])
            if isinstance(value, int) and not 0 <= value <= 15:
                self.type_reject(at, f"argument value {value} is outside the valid range [0, 15]")
                return True
        return False
