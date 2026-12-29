"""The GNU attributes of declarations, checked as Clang 18.1.8 checks them (docs/specs/c-property-graph-spec.md
§12.21.2, audit 8 R16 / R17).

The lexer drops ``__attribute__((…))`` (``systemHeaderExtensions`` keeps each group with its offset); this module
reads a group again from the text: every attribute's name (its place: where Clang reports), and its arguments —
a string literal, an identifier (the first argument of ``format`` / ``mode`` / ``visibility`` …: Clang's
attributeHasIdentifierArg, not looked up) or an expression, parsed here into the parser's AST dicts (identifiers,
literals, the unary / binary / conditional operators, calls, subscripts, members, ``sizeof`` / ``_Alignof``;
a type name, `_Generic (…)` and `__builtin_offsetof (…)` are read by the C parser itself (``parsed_operand``),
what it does not take is kept as a node the evaluator does not know).

Two steps, in Clang's order:

* when the declaration is parsed (``check_attribute_parse``): an argument that must be a string literal
  (ParseUnevaluatedStringInAttribute: "expected string literal as argument of 'x' attribute"), a type name where an
  expression is wanted ("expected expression"), an undeclared identifier in an expression;
* when the declaration is acted on (``check_attribute_sema``, after its type, before its redeclaration checks:
  ProcessDeclAttributes): Clang's checkCommonAttributeFeatures — the subject (a warning that drops the attribute
  for most, an error for ``section``, ``alias``, ``weakref``, ``mode``, ``tls_model``, ``error`` / ``warning``,
  ``flatten``, ``target``, ``target_clones``, ``no_sanitize``, ``zero_call_used_regs``, ``overloadable``), the
  mutual exclusion of ``hot`` / ``cold``, the number of arguments — then the handler's own errors (SemaDeclAttr.cpp):
  parameter indexes of ``format``, ``format_arg``, ``nonnull``, ``alloc_size``, ``alloc_align``; integer constants
  of ``aligned``, ``assume_aligned``, ``sentinel``, ``constructor`` / ``destructor``; ``cleanup``'s function and its
  parameter type; ``visibility`` / ``zero_call_used_regs`` / ``pcs`` strings; ``tls_model``; an alias that is a
  definition; ``weakref``; ``regparm`` per target; ``target_clones`` without "default".

Warnings (a wrong subject, an unknown attribute, an unsupported value) drop the attribute and are not errors.
Mixin of CGraphBuilder, after TypeChecks and DeclChecks."""
from __future__ import annotations

import re
from bisect import bisect_left

from .c_builtin_args import GENERIC_ARITY
from .c_constant import has_statement_expression
from .c_types import B, quals_of, strip_cvr, unqual

# name -> (min, max or None, subjects, subjects are an error)
#   subjects: a set of "function" (any function), "proto" (a function type with a prototype, through pointers),
#   "var" (any variable, parameters too), "global" (a variable of static storage), "local" (an auto / register
#   local, not a parameter), "nonlocal" (a variable that is not a local), "param", "field", "typedef", "enum",
#   "tls" (a thread-local variable), "inline" (an inline function), "tag" — None: no subject list
_UNBOUNDED = None
_ATTRIBUTES = {
    "format": (3, 3, {"proto"}, False), "format_arg": (1, 1, {"proto"}, False),
    "nonnull": (0, _UNBOUNDED, {"proto", "param"}, False), "returns_nonnull": (0, 0, {"function"}, False),
    "alloc_size": (1, 2, {"proto"}, False), "alloc_align": (1, 1, {"proto"}, False),
    "assume_aligned": (1, 2, {"function"}, False), "sentinel": (0, 2, None, False),
    "section": (1, 1, {"function", "global"}, True), "alias": (1, 1, {"function", "global"}, True),
    "weakref": (0, 1, {"var", "function"}, True), "weak": (0, 0, {"var", "function"}, False),
    "visibility": (1, 1, None, False), "aligned": (0, 1, None, False), "packed": (0, 0, None, False),
    "mode": (1, 1, {"var", "enum", "typedef", "field"}, True), "vector_size": (1, 1, None, False),
    "ext_vector_type": (1, 1, {"typedef"}, True), "neon_vector_type": (1, 1, None, False),
    "neon_polyvector_type": (1, 1, None, False),
    "cleanup": (1, 1, {"local"}, False), "constructor": (0, 1, {"function"}, False),
    "destructor": (0, 1, {"function"}, False), "noreturn": (0, 0, None, False), "const": (0, 0, None, False),
    "pure": (0, 0, None, False), "malloc": (0, 0, {"function"}, False),
    "used": (0, 0, {"nonlocal", "function"}, False), "unused": (0, 0, None, False),
    "deprecated": (0, 2, None, False), "unavailable": (0, 1, None, False),
    "warn_unused_result": (0, 1, {"function", "proto", "typedef", "tag", "enum"}, False),
    "always_inline": (0, 0, {"function"}, False), "noinline": (0, 0, {"function"}, False),
    "cold": (0, 0, {"function"}, False), "hot": (0, 0, {"function"}, False), "leaf": (0, 0, {"function"}, False),
    "returns_twice": (0, 0, {"function"}, False), "flatten": (0, 0, {"function"}, True),
    "artificial": (0, 0, {"inline"}, False), "gnu_inline": (0, 0, {"function"}, False),
    "nothrow": (0, 0, {"function", "proto"}, False), "naked": (0, 0, {"function"}, False),
    "no_instrument_function": (0, 0, {"function"}, False), "common": (0, 0, {"var"}, False),
    "nocommon": (0, 0, {"var"}, False), "may_alias": (0, 0, None, False), "transparent_union": (0, 0, None, False),
    "error": (1, 1, {"function"}, True), "warning": (1, 1, {"function"}, True), "tls_model": (1, 1, {"tls"}, True),
    "ifunc": (1, 1, {"function"}, False), "target": (1, 1, {"function"}, True),
    "target_clones": (0, _UNBOUNDED, {"function"}, True), "no_sanitize": (0, _UNBOUNDED, {"function", "global"}, True),
    "zero_call_used_regs": (1, 1, {"function"}, True), "regparm": (1, 1, None, False),
    "cdecl": (0, 0, None, False), "stdcall": (0, 0, None, False), "fastcall": (0, 0, None, False),
    "ms_abi": (0, 0, None, False), "sysv_abi": (0, 0, None, False), "pcs": (1, 1, None, False),
    "overloadable": (0, 0, {"function"}, True), "enable_if": (2, 2, {"function"}, False),
}
# the arguments Clang parses as unevaluated string literals (Attr.td StringArgument): name -> positions (None: all)
_STRING_ARGS = {"section": (0,), "alias": (0,), "ifunc": (0,), "tls_model": (0,), "error": (0,), "warning": (0,),
                "target": (0,), "deprecated": (0, 1), "warn_unused_result": (0,), "unavailable": (0,),
                "weakref": (0,), "target_clones": None, "no_sanitize": None, "enable_if": (1,)}
# attributes whose first argument is an identifier when written as one (attributeHasIdentifierArg)
_IDENTIFIER_FIRST = {"format", "mode", "visibility", "pcs", "zero_call_used_regs", "counted_by", "interrupt"}
# attributes whose arguments Clang's parser reads its own way (ParseGNUAttributeArgs): not checked here
_CUSTOM_PARSING = {"availability", "external_source_symbol", "objc_bridge_related", "swift_newtype",
                   "type_tag_for_datatype", "argument_with_type_tag", "pointer_with_type_tag"}
_FORMAT_KINDS = {"NSString", "CFString", "strftime", "scanf", "printf", "printf0", "strfmon", "cmn_err", "vcmn_err",
                 "zcmn_err", "kprintf", "freebsd_kprintf", "os_trace", "os_log"}
_FORMAT_IGNORED = {"gcc_diag", "gcc_cdiag", "gcc_cxxdiag", "gcc_tdiag"}
_TYPE_WORDS = {"void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool", "_Complex",
               "struct", "union", "enum", "const", "volatile", "restrict", "_Atomic", "__int128", "_Float128",
               "__float128", "_Float16", "__fp16", "__bf16", "__NSConstantString", "__typeof__", "__typeof", "typeof",
               "__const", "__const__", "__volatile", "__volatile__", "__restrict", "__restrict__", "__signed",
               "__signed__", "__complex", "__complex__"}
_OPERATOR_WORDS = {"sizeof", "_Alignof", "__alignof__", "__alignof", "__extension__", "_Generic", "__func__",
                   "__FUNCTION__", "__PRETTY_FUNCTION__", "__real__", "__imag__", "__real", "__imag", "_Static_assert"}
# the checks of the operand types of an argument's expression (c_types)
_TYPE_CHECKS = {"BinaryExpression": "check_binary_types", "UnaryExpression": "check_unary_types",
                "SubscriptExpression": "check_subscript_types", "MemberExpression": "check_member_types",
                "CallExpression": "check_call_types", "CastExpression": "check_cast_types",
                "ConditionalExpression": "check_conditional_types"}
_TOKEN = re.compile(r"""\s*(?:
    (?P<string>(?:u8|[uUL])?"(?:[^"\\\n]|\\.)*")|
    (?P<char>(?:u8|[uUL])?'(?:[^'\\\n]|\\.)*')|
    (?P<number>\.?[0-9](?:[eEpP][+-]|[0-9A-Za-z_.])*)|
    (?P<name>[A-Za-z_$][A-Za-z_0-9$]*)|
    (?P<punct>->|<<=|>>=|[-+*/%&|^]=|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^~!<>?:,()\[\].=])
)""", re.X)
_BINARY = [("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", ">", "<=", ">="), ("<<", ">>"), ("+", "-"),
           ("*", "/", "%")]


class _Syntax(Exception):
    """``partial``: the AST of what stands before an error the C parser found (parsed_operand), else None."""

    def __init__(self, offset, message, partial=None):
        super().__init__(message)
        self.offset, self.message, self.partial = offset, message, partial


def _normal(name):
    """Clang's normalizeAttrName: ``__x__`` is ``x`` (four characters or more)."""
    if len(name) >= 4 and name.startswith("__") and name.endswith("__"):
        return name[2:-2]
    return name


def power_of_two(value):
    """APSInt::isPowerOf2 of the value of an alignment: one bit set — the most negative value of its type too
    (`aligned(1 << 33)`: Clang folds the overflowing shift to `1 << 31`)."""
    return value > 0 and value & (value - 1) == 0 or value in (-1 << 31, -1 << 63, -1 << 127)


# the type attributes whose errors come with the declarator's type (type_attribute_errors)
_TYPE_STAGE = {"vector_size", "ext_vector_type", "neon_vector_type", "neon_polyvector_type", "regparm"}


class AttributeChecks:

    # -- reading a group again ----------------------------------------------------------------------------------
    def attribute_group(self, offset):
        """[{"name", "written", "at", "args": None | [(start, end)]}] of the ``__attribute__((…))`` at ``offset``."""
        cache = self.__dict__.setdefault("_attribute_groups", {})
        if offset in cache:
            return cache[offset]
        source = self.source
        out = []
        at = offset
        if source.startswith(("[", "<:"), offset):
            # a C23 list: its `gnu::` / `clang::` attributes, the same as `__attribute__((…))` (audit9 D3); Clang
            # reports at the attribute's scope (its source range begins there)
            from .c_layout import c23_gnu_attributes
            end = self.attribute_end(offset)
            for found in c23_gnu_attributes(source[offset:end], offset):
                item = {"written": found["written"], "name": found["name"], "at": found["at"], "args": None}
                if found["args_at"] is not None:
                    close = self.matching_paren(found["args_at"] - 1)
                    item["args"] = self.split_arguments(found["args_at"], close)
                    item["close"] = close
                out.append(item)
            cache[offset] = out
            return out
        m = re.compile(r"__attribute(?:__)?\s*\(\s*\(").match(source, at)
        if m is None:
            cache[offset] = out
            return out
        at = m.end()
        end = self.attribute_end(offset)
        inner_end = end - 1                         # (the inner `)`: `((packed) )`)
        while inner_end > at and source[inner_end - 1].isspace():
            inner_end -= 1
        inner_end = max(inner_end - 1, at)
        while at < inner_end:
            while at < inner_end and (source[at].isspace() or source[at] == ","):
                at += 1
            name = re.compile(r"[A-Za-z_][A-Za-z_0-9]*").match(source, at)
            if name is None or name.start() >= inner_end:
                break
            item = {"written": name[0], "name": _normal(name[0]), "at": name.start(), "args": None}
            at = name.end()
            while at < inner_end and source[at].isspace():
                at += 1
            if at < inner_end and source[at] == "(":
                close = self.matching_paren(at)
                item["args"] = self.split_arguments(at + 1, close)
                item["close"] = close
                at = close + 1
            following = at
            while following < inner_end and source[following].isspace():
                following += 1
            if following < inner_end and source[following] != ",":
                item["junk"] = at if item["args"] is not None else name.end()     # (`aligned(4) unused`)
            out.append(item)
        cache[offset] = out
        return out

    def words_in(self, start, end):
        """[(offset, word)] of the names and keywords among the tokens of [start, end)."""
        found = []
        while start < end:
            m = _TOKEN.match(self.source, start, end)
            if m is None or m.end() == start:
                rest = self.source[start:end]
                start += len(rest) - len(rest.lstrip()) + 1         # (a brace, …: no word)
                continue
            if m.lastgroup == "name":
                found.append((m.start("name"), m["name"]))
            start = m.end()
        return found

    def matching_paren(self, at):
        source, depth = self.source, 0
        while at < len(source):
            c = source[at]
            if c in "\"'":
                close = at + 1
                while close < len(source) and source[close] != c:
                    close += 2 if source[close] == "\\" else 1
                at = close + 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return at
            at += 1
        return len(source)

    def split_arguments(self, start, end):
        """[(start, end)] of the comma-separated arguments in [start, end) (empty parentheses: [])."""
        source, out, depth, at, first = self.source, [], 0, start, start
        if not source[start:end].strip():
            return []
        while at < end:
            c = source[at]
            if c in "\"'":
                close = at + 1
                while close < end and source[close] != c:
                    close += 2 if source[close] == "\\" else 1
                at = close + 1
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c == "," and depth == 0:
                out.append((first, at))
                first = at + 1
            at += 1
        out.append((first, end))
        return out

    # -- an argument as an expression -------------------------------------------------------------------------
    def attribute_expression(self, start, end):
        """The AST of the expression in [start, end) (positions in ``self.positions``), or raises _Syntax."""
        cache = self.__dict__.setdefault("_attribute_exprs", {})
        if (start, end) in cache:
            found = cache[(start, end)]
            if isinstance(found, _Syntax):
                raise found
            return found
        tokens, at = [], start
        while at < end:
            m = _TOKEN.match(self.source, at, end)
            if m is None or m.end() == at:
                if self.source[at:end].strip():
                    tokens.append(("bad", self.source[at:end].lstrip()[0], at + len(self.source[at:end]) - len(
                        self.source[at:end].lstrip()), at + 1))
                break
            kind = m.lastgroup
            tokens.append((kind, m[kind], m.start(kind), m.end(kind)))
            at = m.end()
        try:
            parser = _ExpressionParser(self, tokens, end)
            e = parser.expression()
            if parser.at < len(tokens):
                # (ExpectAndConsume of the `)` of the arguments: at the end of the token before)
                following = tokens[parser.at]
                if self.strict and self.source[following[2]:following[2] + 1] in ("'", '"') and following[0] == "bad":
                    # (a literal that is not closed: the preprocessor's error, an extension, comes first)
                    raise _Syntax(following[2], "expected ')'")
                self.end_of_previous(tokens[parser.at - 1][3], following[2])
                raise _Syntax(tokens[parser.at - 1][3], "expected ')'")
        except _Syntax as error:
            # (what this small parser does not know — a compound literal — is read by the C parser)
            e = _ExpressionParser(self, [], end).parsed_operand("", start, end, whole=True) if tokens and tokens[-1][0] == "bad" \
                and "statement expression" not in error.message else None
            if e is None:
                # (an identifier read before a missing token that names nothing: Clang reports the typo first; an
                # extension, a statement expression at file scope as they are read)
                # (`u + )`: "expected expression" at once, the typo is not corrected)
                own = self.attribute_around_name(start)
                error = error if error.message not in ("expected ')'", "type name does not allow storage class to be specified") \
                    or error.partial is not None else next((_Syntax(t[2], f"use of undeclared identifier '{t[1]}'") for i, t in enumerate(tokens)
                              if t[0] == "name" and t[2] < error.offset and self.lookup(t[1]) is None
                              and self.attribute_around_name(t[2]) == own and not t[1].startswith("__attribute")
                              and t[1] not in _TYPE_WORDS and t[1] not in _OPERATOR_WORDS
                              and not t[1].startswith("__builtin_")
                              and not (i and tokens[i - 1][1] in (".", "->", "struct", "union", "enum"))), error)
                cache[(start, end)] = error
                raise error
        cache[(start, end)] = e
        return e

    def keep(self, node, start, end):
        self.positions[id(node)] = (start, end)
        self.__dict__.setdefault("_attribute_alive", []).append(node)
        return node

    # -- which attributes a declaration has ---------------------------------------------------------------------
    def attributes_of(self, groups):
        """The attributes of the groups at ``groups`` (offsets), in order — not those of a system header: GCC 11's
        glibc writes forms Clang 18 does not take (`__malloc__ (fclose, 1)`), which Clang never sees there (its
        `__GNUC__` is 4: the headers' other branch; the GNU mode reads GCC's, spec §3)."""
        out = []
        for offset in groups:
            loc = self.loc_at(offset, offset + 1)
            if loc is not None and getattr(loc, "in_system_header", False):
                continue
            out.extend(self.attribute_group(offset))
        return out

    def group_offsets(self, start, end):
        """The offsets of the attribute groups written in [start, end) that no struct / union / enum took."""
        from bisect import bisect_right
        out = []
        if start is None or end is None:
            return out
        offsets = self.offsets_at(start)
        for i in range(bisect_right(offsets, start - 1), len(offsets)):
            offset = offsets[i]
            if offset >= end:
                break
            if offset not in self.owned_attributes:
                out.append(offset)
        return out

    def declarator_groups(self, decl, item, following):
        """The groups of declarator ``item`` of declaration ``decl``: the specifiers' (not those inside a struct /
        union / enum body) and its own (up to the next declarator)."""
        first = decl["declarators"][0] if decl.get("declarators") else None
        groups = []
        if first is not None:
            start = self.declaration_begin(decl)
            spans = [(self.start_of(s), self.end_of(s)) for s in decl.get("specifiers") or ()
                     if isinstance(s, dict) and s.get("type") in self._TAGGED]
            groups = [g for g in self.group_offsets(start, self.declarator_begin(first))
                      if not any(a is not None and b is not None and a <= g < b for a, b in spans)]
        end = self.item_begin(following) if following is not None else self.end_of(decl)
        init = item.get("initializer") if isinstance(item, dict) else None
        if init is not None and self.start_of(init) is not None:
            end = min(end, self.start_of(init))
        own = self.group_offsets(self.declarator_begin(item) if item is first else self.item_begin(item), end)
        return self.outside_type_names(groups, decl) + self.outside_brackets(own, item)

    def outside_type_names(self, groups, holder):
        """``groups`` without those in the operands of the `__typeof__`, `_Atomic( )` and `_Alignas` among the specifiers
        of ``holder``: a type name's own (check_type_name; spec 12.22.23 K5)."""
        kept = {f[0] for f in self.outside_types([(g,) for g in groups], holder.get("specifiers"))} if groups else ()
        return [g for g in groups if g in kept]

    def outside_brackets(self, groups, item):
        """``groups`` without those in the parameter lists, the array bounds and the bit-field width of ``item``."""
        nested = self.nested_attribute_spans(item) if groups else ()
        return [g for g in groups if not any(a <= g < b for a, b in nested)]

    def parameter_list_spans(self, declarator, depth=0):
        """[(start, end)] of the parameter lists of the function declarators in ``declarator`` (their attributes
        are the parameters')."""
        out = []
        while isinstance(declarator, dict) and depth < 64:
            if declarator.get("type") == "FunctionDeclarator":
                inner = declarator.get("declarator")
                start = self.end_of(inner) if inner is not None else self.start_of(declarator)
                end = self.end_of(declarator)
                start = self.chunk_opening(start, end, "(")
                if start is not None and end is not None:
                    out.append((start, end))
            declarator = declarator.get("declarator")
            depth += 1
        return out

    def chunk_opening(self, start, end, bracket):
        """The ``bracket`` that opens the parameter list or the bound of a declarator chunk whose inner declarator ends at
        ``start``: past the attributes of that one and its `)` (`f [[gnu::nonnull(1)]] (int *)`, `(* __attribute__((x)))
        (void)`: they are not the parameters')."""
        while start is not None and end is not None and start < end and self.source[start] != bracket \
                and not (bracket == "[" and self.source.startswith("<:", start)
                         and start not in getattr(self, "c23_attribute_ends", {})):
            start = self.attribute_end(start) if self.source.startswith("__attribute", start) \
                or start in getattr(self, "c23_attribute_ends", {}) else start + 1
        return start

    def parameter_groups(self, d, p):
        """The groups of parameter ``p`` of function declarator ``d``: up to the next parameter (or the `)`)."""
        parameters = d.get("parameters") or []
        position = next((i for i, q in enumerate(parameters) if q is p), None)
        following = parameters[position + 1] if position is not None and position + 1 < len(parameters) else None
        end = self.leading_attributes(self.start_of(following)) if following is not None else self.end_of(d)
        groups = self.group_offsets(self.leading_attributes(self.start_of(p)), end)
        return self.outside_type_names(self.outside_brackets(groups, p), p)

    def item_attribute_groups(self, item):
        """The groups of declarator ``item`` of the declaration being read (``cur_decl``)."""
        decl = getattr(self, "cur_decl", None)
        if decl is None or not decl.get("declarators"):
            return []
        declarators = decl["declarators"]
        position = next((i for i, d in enumerate(declarators) if d is item), None)
        if position is None:
            return []
        following = declarators[position + 1] if position + 1 < len(declarators) else None
        return self.declarator_groups(decl, item, following)

    def definition_attribute_groups(self, definition):
        """The groups of a function definition: before its body (or its old-style parameter declarations)."""
        end = self.start_of(definition.get("body"))
        for declaration in definition.get("parameterDeclarations") or ():
            start = self.start_of(declaration)
            if start is not None and (end is None or start < end):
                end = start
        groups = self.group_offsets(self.leading_attributes(self.start_of(definition)), end)
        spans = [(self.start_of(s), self.end_of(s)) for s in definition.get("specifiers") or ()
                 if isinstance(s, dict) and s.get("type") in self._TAGGED]
        # (not those of its parameters: in its parameter lists; audit9 X)
        spans += self.parameter_list_spans(definition.get("declarator"))
        return [g for g in groups if not any(a is not None and b is not None and a <= g < b for a, b in spans)]

    def member_attribute_groups(self, member, field):
        """The groups of a member declarator: its declaration's specifiers' and its own."""
        fields = member.get("members") or []
        first = fields[0] if fields else None
        groups = []
        if first is not None and self.declarator_begin(first) is not None:
            spans = [(self.start_of(s), self.end_of(s)) for s in member.get("specifiers") or ()
                     if isinstance(s, dict) and s.get("type") in self._TAGGED]
            groups = [g for g in self.group_offsets(self.leading_attributes(self.start_of(member)), self.declarator_begin(first))
                      if not any(a is not None and b is not None and a <= g < b for a, b in spans)]
        position = next((i for i, f in enumerate(fields) if f is field), None)
        following = fields[position + 1] if position is not None and position + 1 < len(fields) else None
        end = self.item_begin(following) if following is not None else self.end_of(member)
        own = self.group_offsets(self.declarator_begin(field) if field is first else self.item_begin(field), end)
        return self.outside_type_names(groups, member) + self.outside_brackets(own, field)

    # -- when the declaration is parsed -------------------------------------------------------------------------
    def check_attribute_parse(self, groups):
        """Clang's parse-time errors of the attributes in ``groups`` (in the order written)."""
        if not self.check_on or not groups:
            return
        saved, self.attribute_errors = self.attribute_errors, True
        try:
            self.attribute_parse_errors(groups)
        finally:
            self.attribute_errors = saved

    def attribute_parse_errors(self, groups):
        previous = None
        for item in self.attributes_of(groups):
            self.about(None)
            if previous is not None:
                break
            previous = item.get("junk")         # (reported after this one's own errors)
            args = item["args"]
            if not args:
                continue
            name = item["name"]
            if name in _CUSTOM_PARSING:
                continue
            strings = _STRING_ARGS.get(name, ())
            for index, (start, end) in enumerate(args):
                text = self.source[start:end].strip()
                at = start + len(self.source[start:end]) - len(self.source[start:end].lstrip())
                if not text:
                    self.type_reject(at if at < end else end, "expected expression")
                    return
                if index == 0 and re.fullmatch(r"[A-Za-z_]\w*", text) and (
                        name in _IDENTIFIER_FIRST or name not in _ATTRIBUTES):
                    continue        # (an identifier argument: not looked up; an unknown attribute's first too)
                if strings is None or index in strings:
                    inner = text
                    while inner.startswith("(") and inner.endswith(")"):
                        inner = inner[1:-1].strip()
                    whole = re.match(r'(?:(?:u8|[uUL])?"(?:[^"\\\n]|\\.)*"\s*)+', inner)
                    if whole is not None and whole.end() < len(inner) and inner is text:
                        self.type_reject(at + len(whole[0].rstrip()), "expected ')'")
                        return
                    if whole is None or whole.end() < len(inner):
                        self.type_reject(at, f"expected string literal as argument of '{item['written']}' "
                                             f"attribute")
                        return
                    bad = self.unevaluated_escape(inner, at)
                    if bad is not None:
                        self.type_reject(bad[0], bad[1])
                        return
                    continue
                try:
                    e = self.attribute_expression(start, end)
                except _Syntax as error:
                    if error.partial is not None:
                        # (what stands before a syntax error in a type name: `sizeof(__typeof__(int[-1]) (*)(void) 4)`)
                        # (a name that is not declared: once its full expression is read, after an extension in it)
                        made = self.hold(self.attribute_undeclared, error.partial) if "extension" not in error.message else []
                        made += self.hold(self.attribute_operands, error.partial)
                        self.release([kept for kept in made if kept[0] < error.offset and not (
                            isinstance(kept[2], dict) and (self.end_of(kept[2]) or 0) >= error.offset + (
                                error.message in ("expected ','", "expected ':'", "expected ')'")))][:1])       # (at the end of a token)
                    self.type_reject(error.offset, error.message)
                    return
                self.define_tags(e)
                self.about(self.argument_place(start, end))
                typos = self.hold(self.attribute_undeclared, e)
                if typos and typos[0][1].startswith("use of undeclared identifier"):
                    # (a typo is corrected once its full expression is read: what is wrong before it comes first)
                    self.release([kept for kept in self.hold(self.attribute_operands, e)
                                  if self.found_in(kept)[1] <= typos[0][0]][:1])
                    self.about(self.argument_place(start, end))
                self.release(typos)
                self.attribute_operands(e)
                self.about(self.argument_place(start, end))
                self.size_expression_pedantic(e)
        if previous is not None:
            self.type_reject(previous, "expected ')'")

    def end_of_previous(self, end, following):
        """`expected ')'` at ``end``, the end of the token before the one at ``following``: its place in a macro's
        expansion is that of ExpectAndConsume (source_map._recorded_error_message; spec 12.22.23 K9)."""
        if hasattr(self.unit, "preprocess_result"):
            self.unit.__dict__.setdefault("following", {})[(end, "expected ')'")] = following

    def argument_place(self, start, end):
        """A node for the errors about the argument in [start, end) as a whole: made once it is read."""
        return self.keep({"type": "AttributeArgument"}, start, end)

    def type_name_groups(self, type_name):
        """(the groups among the specifiers of a type name, those of its declarator)."""
        if not self.attribute_offsets:
            return [], []
        return tuple(sorted({f[0] for f in found if f[0] not in self.owned_attributes})
                     for found in self.declarator_attribute_split(type_name, type_name))

    def type_name_beginning(self, type_name):
        """The arguments of the attributes among the specifiers of a type name, but where an operand among those comes
        first (`__typeof__(int[-1]) __attribute__((section(1)))`: check_type_name)."""
        begin = next((self.start_of(s) for s in type_name["specifiers"] if isinstance(s, dict)
                      and s.get("type") in ("GNUTypeof", "AtomicType")), None)
        groups = [g for g in self.type_name_groups(type_name)[0] if begin is None or g < begin]
        tag = next((self.start_of(s) or 0 for s in type_name["specifiers"] if isinstance(s, dict) and s.get("tag")), 0)
        self.check_attribute_parse([g for g in groups if g < tag])
        self.type_name_tags(type_name)
        self.check_attribute_parse([g for g in groups if g >= tag])

    def type_name_tags(self, type_name):
        """The tags a type name names, of the kind declared (`_Atomic(union s [1.5])`: before its bounds)."""
        for spec in type_name["specifiers"] if not self.walked_tags else ():        # (walk_tags looks at those itself)
            if isinstance(spec, dict) and spec.get("tag") and spec.get("type") in self._TAGGED \
                    and spec.get("members") is None and spec.get("enumerators") is None:
                self.check_tag(spec, self._TAGGED[spec["type"]], False)

    unmade_type_names = frozenset()     # (starts of type names whose `)` is missing: their types are not made)
    type_name_bounds = None     # (the errors of the values of the bounds of the type name that is read)

    def type_name_read(self, type_name):
        """What Clang finds as it reads a type name (a cast's: before its operand): the arguments of its attributes, the operands of its
        `__typeof__` and `_Atomic( )`, the bounds; its type is made in ActOnCastExpr, once the operand is read."""
        self.type_name_beginning(type_name)
        if self.defines_tag(type_name):
            return                      # (its body comes before the bounds: the builder's order)
        for spec in type_name["specifiers"]:
            operand = (spec.get("operand") or spec.get("target")) if isinstance(spec, dict) \
                and spec.get("type") in ("GNUTypeof", "AtomicType") else None
            if isinstance(operand, dict):
                self.typeof_errors(operand)
        self.check_attribute_parse(self.type_name_groups(type_name)[0])     # (those after an operand among the specifiers)
        chain = self.chain(type_name.get("declarator"))[1]
        trailing = self.type_name_groups(type_name)[1]
        first = min((self.start_of(d["size"]) or 0 for d in chain if isinstance(d.get("size"), dict)), default=None)
        self.check_attribute_parse([g for g in trailing if first is None or g < first])
        self.bound_errors(chain, ())
        self.check_attribute_parse([g for g in trailing if first is not None and g > first])

    def known_builtin(self, name):
        """``name`` is a builtin function that takes its arguments as a prototype has them (`__builtin_abs`)."""
        return isinstance(name, str) and name.startswith("__builtin_") and name in GENERIC_ARITY \
            and self.lookup(name) is None

    def void_arithmetic(self, e):
        """Arithmetic on a pointer to void or to a function in ``e`` (pedantic), as check_pointer_arithmetic and
        check_increment word it of a built node."""
        if not self.check_on or not self.pedantic_on:
            return
        operands = [e[name] for name in ("left", "right", "operand") if isinstance(e.get(name), dict)]
        kinds = ["void" if self.void_t(t[1]) else "function" for t in map(self.value_ft, operands)
                 if t is not None and t[0] == "p" and t[1] is not None and (self.void_t(t[1]) or t[1][0] == "f")]
        if not kinds or e["type"] == "UnaryExpression" and e["operator"] in ("+", "-"):
            return
        at = self.op_after(e["left"], e["operator"]) if len(operands) == 2 else self.start_of(e) \
            if e.get("prefix", True) else self.op_after(operands[0], e["operator"])
        self.about(e)
        self.type_reject(at, "arithmetic on pointers to void is a GNU extension" if len(kinds) == 2 else
                         f"arithmetic on a pointer to {'void' if kinds[0] == 'void' else 'the function type'} is a GNU "
                         f"extension", "pedantic")

    def attribute_operands(self, e):
        """The errors Clang makes as it reads the operators of an attribute's argument that take a type:
        `sizeof` / `_Alignof` of an incomplete type (void and function types: extensions), an array bound that is
        negative (0: an extension), an offsetof member, a `_Generic` without a match; `_Alignof` of an expression
        and binary literals (extensions).  Spec 12.22.21."""
        if isinstance(e, list):
            for x in e:
                self.attribute_operands(x)
            return
        if not isinstance(e, dict):
            return
        kind = e.get("type")
        if kind in ("GNUTypeof", "AtomicType") and isinstance(e.get("operand") or e.get("target"), dict):
            self.typeof_checked.add(id(e.get("operand") or e.get("target")))
        if (kind == "AssignmentExpression" or kind == "CompoundLiteral" and (self.fn is None or self.nonfn_ctx)
                or kind == "CallExpression" and isinstance(e["callee"], dict) and self.known_builtin(e["callee"].get("name"))
                or kind == "BuiltinExpression" and e.get("name") in ("__builtin_bit_cast", "__builtin_offsetof")) \
                and not has_statement_expression(e) and not self.names_unresolved(e) and not self.defines_tag(e):
            self.release(self.with_built(e, ()))    # (in the order of the builder's walk)
            return
        if kind == "BuiltinExpression":
            if e.get("name") == "__builtin_offsetof":
                self.attribute_operands(e["arguments"][0])      # (the type name is read, and made, first)
                self.check_offsetof(e)
            else:
                self.attribute_operands([x for x in e.get("arguments") or () if isinstance(x, dict)
                                         and x.get("type") == "TypeName"])
            return
        if kind == "CastExpression":
            self.cast_types[id(e["target"])] = e
            self.type_name_read(e["target"])
            self.attribute_operands(e["operand"])
        operator = e.get("operator") if kind == "UnaryExpression" else None
        if operator == "&" and isinstance(e.get("operand"), dict) and e["operand"].get("operator") == "*":
            self.after_amp.add(id(e["operand"]))        # (as the builder notes it: `&*vp`)
        # (the operands that are not evaluated: `sizeof(*vp)` has the error of sizeof, not that of `*`)
        unevaluated = e.get("operand") if operator in ("sizeof", "_Alignof", "__alignof__", "__alignof") \
            or kind == "GNUTypeof" else e.get("expression") if kind == "GenericSelection" else None
        saved_bounds = self.type_name_bounds
        if kind == "TypeName":
            self.type_name_beginning(e)
            self.type_name_bounds = []
        self.extension_depth += operator == "__extension__"
        for key, x in e.items():
            if kind == "CastExpression" and key == "operand":
                continue
            if key == "parameters":             # (acted on as they are read)
                outer, self.type_name_bounds = self.type_name_bounds, None
            self.unevaluated_operand += x is unevaluated and x is not None
            self.attribute_operands(x)
            self.unevaluated_operand -= x is unevaluated and x is not None
            if key == "parameters":
                self.type_name_bounds = outer
        self.extension_depth -= operator == "__extension__"
        if kind == "TypeName":
            bounds, self.type_name_bounds = self.type_name_bounds, saved_bounds
            self.check_type_name(e, bounds)
        if kind == "CastExpression":
            tag = next((x for x in e["target"].get("specifiers") or () if isinstance(x, dict) and x.get("tag")
                        and x.get("type") in ("StructSpecifier", "UnionSpecifier")), None)
            if tag is not None and self.undefined_tag(tag["tag"]) and not self.chain(e["target"].get("declarator"))[1]:
                self.about(e)
                self.type_reject(self.start_of(e), f"cast to incomplete type '{self.nodes_keyword(tag)} {tag['tag']}'")
        if kind in _TYPE_CHECKS and not (kind == "UnaryExpression" and e.get("operator") in (
                "sizeof", "_Alignof", "__alignof__", "__alignof", "__extension__")):
            count = len(self.held_rejects or ())
            getattr(self, _TYPE_CHECKS[kind])(e)
            if e.get("operator") in ("+", "-", "++", "--"):
                self.void_arithmetic(e)
            self.note_places(e, count)
            if kind == "CallExpression" and e["callee"].get("name") == "__builtin_choose_expr" \
                    and self.lookup("__builtin_choose_expr") is None:
                self.about(e)
                self.check_choose_conditions(e)
        elif kind == "AssignmentExpression":
            self.about(e)
            self.check_modifiable(e["left"], self.op_after(e["left"], e["operator"]))
        elif kind == "GenericSelection":
            self.check_generic(e)
        elif kind == "ArrayDeclarator" and isinstance(e.get("size"), dict):
            held = self.hold(self.vla_bound, e["size"])         # (BuildArrayType: a size of a type that is no integer)
            if held and self.type_name_bounds is None:
                self.release(held)
            elif held:
                self.type_name_bounds += held
            bound = self.constant(e["size"])
            if isinstance(bound, int) and bound <= 0:
                self.about(None)
                held = self.hold(self.type_reject, self.written_start(e["size"]), *(
                    ("array size is negative",) if bound else ("zero size arrays are an extension", "pedantic")))
                if self.type_name_bounds is None:
                    self.release(held)
                else:
                    self.type_name_bounds += held       # (with the type, once its `)` is read)
        elif kind == "NumericLiteral" and e.get("raw", "")[:2] in ("0b", "0B"):
            self.about(None)
            self.type_reject(self.start_of(e), "binary integer literals are a GNU extension", "pedantic")
        elif kind == "UnaryExpression" and e.get("operator") in ("sizeof", "_Alignof", "__alignof__", "__alignof"):
            op, operand = e["operator"], e["operand"]
            if operand.get("type") != "TypeName":
                if op == "_Alignof":
                    self.about(e)
                    self.type_reject(self.start_of(e), "'_Alignof' applied to an expression is a GNU extension",
                                     "pedantic")
                t = self.expr_ft(operand)
                if t is not None and (self.void_t(t) or t[0] == "f"):
                    self.about(e)
                    self.type_reject(self.operand_start(e), f"invalid application of '{'sizeof' if op == 'sizeof' else 'alignof'}'"
                                                            f" to a {'function' if t[0] == 'f' else 'void'} type", "pedantic")
                self.check_sizeof_complete(e, op, operand)
                return
            self.type_operand_errors(e, op, operand, self.start_of(e))

    def type_operand_errors(self, e, op, operand, at):
        """The errors at ``at`` of `sizeof` / `_Alignof` (``op``) of the type name ``operand``; `_Alignas(type)` too, at
        the type (Sema::CheckUnaryExprOrTypeTraitOperand; spec 12.22.23 K2)."""
        what = "sizeof" if op == "sizeof" else "alignof"
        t = self.type_name_ft(operand)
        if t is not None and (self.void_t(t) or t[0] == "f"):
            self.about(e)
            self.type_reject(at, f"invalid application of '{what}' to a {'function' if t[0] == 'f' else 'void'} type",
                             "pedantic")
        elif t is not None:
            self.check_sizeof_complete(e, op, operand, at=at)
        else:
            tag = next((s for s in operand.get("specifiers") or () if isinstance(s, dict) and s.get("tag")
                        and s.get("type") in ("StructSpecifier", "UnionSpecifier", "AggregateSpecifier", "EnumSpecifier")), None)
            if tag is not None and self.undefined_tag(tag["tag"]) and not self.chain(operand.get("declarator"))[1]:
                words = self.source[self.start_of(tag):self.end_of(tag)].split()
                self.about(e)
                self.type_reject(at, f"invalid application of '{what}' to an incomplete type '{' '.join(words)}'")

    def unevaluated_escape(self, text, at):
        """An escape sequence an unevaluated string literal does not take (Clang 18: only the simple ones):
        (offset, message), or None."""
        m = re.search(r"\\(?:([\"'?\\abfnrtv])|(.))", text)
        while m is not None:
            if m.group(2) is not None:
                offset = at + m.start()
                return offset, f"invalid escape sequence '\\{m.group(2)}' in an unevaluated string literal"
            m = re.compile(r"\\(?:([\"'?\\abfnrtv])|(.))").search(text, m.end())
        return None

    def define_tags(self, e):
        """The structures, unions and enumerations defined in the argument ``e``, in the scope the attribute stands in."""
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(reversed(x))
            elif isinstance(x, dict):
                if x.get("type") in self._TAGGED and (x.get("members") is not None or x.get("enumerators") is not None):
                    self.tag(x)
                    continue
                stack.extend(reversed([v for v in x.values() if isinstance(v, (dict, list))]))

    def attribute_undeclared(self, e):
        """An identifier of an attribute's expression that names nothing: Clang's parse-time error — for a function
        called as the call is read, for another name once the argument is (a delayed typo)."""
        saved, stack = self.check_node, [e]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                callee = x.get("callee")
                if x.get("type") == "CallExpression" and isinstance(callee, dict) and callee.get("type") == "Identifier" \
                        and self.lookup(callee["name"]) is None and not callee["name"].startswith("__builtin_") \
                        and not self.wrapped(callee):
                    self.about(callee)              # (as its `(` is read)
                    self.type_reject(self.start_of(callee), f"call to undeclared function '{callee['name']}'; ISO C99 "
                                                            f"and later do not support implicit function declarations")
                    self.check_node = saved
                stack.extend(reversed([v for v in x.values() if isinstance(v, (dict, list))]))
            elif isinstance(x, list):
                stack.extend(reversed(x))
        stack, declared = [e], set()
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(reversed(x))
                continue
            if not isinstance(x, dict):
                continue
            if x.get("type") == "Parameter":        # (of a type name, `int (*)(int n, int a[n])`: its name is declared)
                name, chain = self.chain(x.get("declarator"))
                declared.add(name)
                stack.extend(d["size"] for d in chain if isinstance(d.get("size"), dict))
                stack.extend(d["parameters"] for d in chain if d.get("parameters"))
                stack.append(x["specifiers"])
                continue
            if x.get("type") == "Identifier":
                if x["name"] not in declared and self.lookup(x["name"]) is None and not x["name"].startswith("__builtin_"):
                    self.type_reject(self.start_of(x), f"use of undeclared identifier '{x['name']}'")
                    return
                continue
            if x.get("type") == "MemberExpression":
                stack.append(x["base"])
                continue
            if x.get("type") == "AttributeTypeName":
                continue
            if x.get("type") == "BuiltinExpression":
                # (its type names, the subscripts of an offsetof's designation: not the members)
                parts = [a for a in x.get("arguments") or () if isinstance(a, dict)]
                found = [a for a in parts if a.get("type") == "TypeName"]
                member = parts[1] if x.get("name") == "__builtin_offsetof" and len(parts) > 1 else None
                while isinstance(member, dict) and member.get("type") != "Identifier":
                    if member.get("type") == "SubscriptExpression":
                        found.insert(1, member["index"])
                    member = member.get("base")
                stack.extend(reversed(found))
                continue
            if x.get("members") is not None or x.get("enumerators") is not None:
                continue                # (a tag's body: define_tags)
            stack.extend(reversed([v for k, v in x.items() if isinstance(v, (dict, list))]))

    # -- when the declaration is acted on -----------------------------------------------------------------------
    def sema_order(self, groups, declarator=None, spec_start=None):
        """``groups`` (the offsets of a declaration's attribute groups, in the order written) in the order Clang's
        ProcessDeclAttributes takes them (audit9 D3; clang 18 Parser / SemaDeclAttr): the C23 lists before the
        declaration's specifiers (its declaration attributes), then the GNU groups there and among the specifiers
        (the DeclSpec's), then those of the declarator's chunks from the innermost (`int *A *B p`: B, then A),
        then the declarator's own - Declarator::takeAttributes puts what it parses later first: the GNU groups after
        the whole declarator, then the C23 lists right after its name.  ``spec_start``: where the specifiers begin
        (the groups before it lead the declaration); ``declarator``: the declarator dict (None: the groups after
        the specifiers keep their order)."""
        if len(groups) < 2:
            return list(groups)
        source = self.source

        def c23(g):
            return source.startswith(("[", "<:"), g)
        first_at = None
        name_at = None
        chain = []
        if declarator is not None:
            name, chain = self.chain(declarator)
            first_at = self.declarator_begin(declarator)
            name_at = self.name_offset(declarator)
        lead_c23, lead_gnu, specs, chunks, trailing, named, rest = [], [], [], [], [], [], []
        end_of_declarator = self.end_of(declarator) if declarator is not None else None
        for g in groups:
            if spec_start is not None and g < spec_start:
                (lead_c23 if c23(g) else lead_gnu).append(g)
            elif first_at is None or g < first_at:
                specs.append(g)
            elif name_at is not None and g > name_at and c23(g) and not self.chunk_group(g, chain):
                named.append(g)
            elif end_of_declarator is not None and g >= end_of_declarator and not c23(g):
                trailing.append(g)
            else:
                chunks.append(g)
        if chunks and chain:
            chunks.sort(key=lambda g: (self.chunk_group(g, chain) or (len(chain), 0)))
        return lead_c23 + lead_gnu + specs + chunks + trailing + named + rest

    def chunk_group(self, g, chain):
        """(the index of the declarator chunk of ``chain`` (from the name outward) the group at ``g`` is written on,
        its place) or None: a pointer's group stands between its `*` and what it points to, an array's or a
        function's right after its `]` / `)`."""
        source = self.source
        for index, d in enumerate(chain):
            start, end = self.start_of(d), self.end_of(d)
            if start is None or end is None:
                continue
            if d.get("type") == "PointerDeclarator":
                inner = d.get("declarator")
                inner_start = self.start_of(inner) if inner is not None else end
                if start <= g < (inner_start if inner_start is not None else end):
                    return index, g
            else:
                at = end
                while at < g:
                    while at < g and source[at].isspace():
                        at += 1
                    if at == g:
                        return index, g
                    if self.attribute_at(at):
                        at = self.attribute_end(at)
                        continue
                    break
                if at == g:
                    return index, g
        return None

    def chunk_attribute(self, at, chain):
        """The attribute named at ``at`` is one of a declarator chunk: after a `*`, or at the start of a parenthesis."""
        begin = self.leading_attributes(self.attribute_around_name(at))
        before = self.source[max(0, begin - 80):begin].rstrip()
        if before[-1:] == "(" and any(start is not None and start > at and self.opened_from(start) < begin for start in (
                self.name_offset(chain[0]) if chain else None, *map(self.start_of, chain))):
            return True                     # (the `(` is the declarator's own, not that of a parameter list)
        return any(self.start_of(d) is not None and self.start_of(d) < at for d in chain if d["type"] == "PointerDeclarator")

    def type_attribute_errors(self, groups, chain, name_at, base=None, abstract=False):
        """The errors of the type attributes in ``groups``, of the declarator ``chain`` whose name is at ``name_at``, that
        Clang makes with the declarator's type and not with the declaration's attributes (spec 12.22.23 K4), held:
        (with the specified type, before the declarator's chunks; after its chunks).  The number of arguments of a
        vector size: with the attribute's place; `regparm`: the innermost function chunk takes it, if there is one
        (distributeFunctionTypeAttrToInnermost), so that its error follows those of the chunks made before that one (of the
        type ``base``), else the specifiers do."""
        first, last = [], []
        if not self.check_on:
            return first, last
        done = self.__dict__.setdefault("type_attributes_done", set())
        function = next((i for i, d in enumerate(chain) if d["type"] == "FunctionDeclarator"), None)
        for item in self.attributes_of(groups):
            name, leading = item["name"], name_at is None or item["at"] < name_at
            if name not in _TYPE_STAGE or item["at"] in done:
                continue
            count = len(item["args"] or ())
            self.about(None)
            held = self.hold(self.check_attribute_count, item, count, 1, 1)
            in_chunk = (name_at is None or item["at"] < name_at or abstract) \
                and self.chunk_attribute(item["at"], chain)
            if name == "regparm":
                held = held or self.hold(self.attribute_regparm, item, None, None)
                if in_chunk:                # (looked at where it is written, before it goes to the function's chunk)
                    leading = False
                elif function is not None:
                    if not held:
                        continue
                    leading = bool(function) and not self.hold(self.check_declarator_shape, base, chain[function:]) \
                        and not any(isinstance(d.get("size"), dict) and self.hold(
                            self.check_bound, d["size"], self.constant(d["size"]), "") for d in chain[function + 1:])
            elif in_chunk:                  # (the attributes of a chunk are made with it, in their order)
                leading = False
            done.add(item["at"])
            place = first if leading or name == "regparm" and function is None and not in_chunk else last
            place += [(*kept[:3], ("specifiers" if place is first and function is None or name != "regparm" and leading
                                   else "later", name_at), *kept[4:]) for kept in held]
        return first, last

    def check_attribute_sema(self, groups, kind, t, decl=None, storage=(), definition=False, init=None,
                             local=False, inline=False, declarator=None, spec_start=None):
        """ProcessDeclAttributes for a declaration of ``kind`` ("function", "var", "param", "field", "typedef")
        whose full type is ``t``; ``storage``: its storage class words; ``local``: declared in a block.  The groups
        are taken in Clang's order (sema_order, with ``declarator`` and ``spec_start``)."""
        if not self.check_on:
            return
        if kind in ("var", "function", "typedef") and groups:
            # (those of a label before the declaration: ProcessDeclAttributes of the label, once its statement is read)
            own = self.unlabelled(groups)
            if len(own) < len(groups):
                self.label_groups = [g for g in groups if g not in own]
                groups = own
        items = self.attributes_of(self.sema_order(groups, declarator, spec_start))
        if not items:
            return
        self.attr_declarator_at = self.declarator_begin(declarator) if declarator is not None else None
        subjects = self.attribute_subjects(kind, t, storage, local, inline)
        seen = []
        # (the attributes of the earlier declarations of a function: Clang's mergeDeclAttributes — `hot` after a
        # `cold` declaration; an `alias` / `ifunc` declaration defines it)
        earlier = self.__dict__.setdefault("function_attributes", {}).setdefault(decl, set())             if kind == "function" and isinstance(decl, str) else set()
        weakref_at = None
        alias = False
        for item in items:
            name = item["name"]
            known = _ATTRIBUTES.get(name)
            if known is None:
                continue
            low, high, wanted, error = known
            labelled = kind == "label"
            if labelled and wanted is not None and not error:
                continue                    # (a label is no subject of it: ignored)
            self.label_statement = declarator if labelled else None
            self.about(self.label_statement)
            if wanted is not None and not (wanted & subjects):
                if error:
                    at = getattr(self, "attr_declarator_at", None)
                    if name == "ext_vector_type" and t is not None and t[0] in ("p", "a", "f") \
                            and not (at is not None and item["at"] < at):
                        # (of the declarator: the vector type is made first, BuildExtVectorType; audit9 Zc)
                        self.type_reject(item["at"], f"invalid vector element type {self.show(t)}")
                        continue
                    self.type_reject(item["at"], f"'{item['written']}' attribute only applies to "
                                                 f"{self.subject_text(name)}")
                continue
            if name in ("hot", "cold"):
                other = next((s for s in seen if s["name"] == ("cold" if name == "hot" else "hot")), None)
                if other is None and ("cold" if name == "hot" else "hot") in earlier:
                    other = {"written": "cold" if name == "hot" else "hot"}
                if other is not None:
                    self.type_reject(item["at"], f"'{item['written']}' and '{other['written']}' attributes are not "
                                                 f"compatible")
            if name in ("error", "warning"):
                other = next((s for s in seen if s["name"] == ("warning" if name == "error" else "error")), None)
                if other is not None:
                    self.type_reject(other["at"], f"'{item['written']}' and '{other['written']}' attributes are not "
                                                  f"compatible")
            count = len(item["args"] or ())
            if count and not labelled:
                self.about(self.argument_place(item["args"][0][0], item["args"][-1][1]))
            if item["at"] in self.__dict__.get("type_attributes_done", ()):
                if name == "regparm" or count != 1:
                    continue            # (reported with the declarator's type: type_attribute_errors)
            elif name == "regparm" and labelled:
                self.check_attribute_count(item, count, low, high)
                continue                    # (a label's: no type, only the number of the arguments is looked at)
            elif self.check_attribute_count(item, count, low, high):
                continue
            if name == "regparm" and kind in ("tag", "enum"):
                continue                    # (a type attribute: a tag has no use of it, only the number is looked at)
            seen.append(item)
            handler = getattr(self, "attribute_" + name, None)
            if handler is not None:
                handler(item, kind, t, decl, storage, definition, init, local)
            if name == "weakref":
                weakref_at = weakref_at or item
                alias = alias or bool(item["args"])
            if name == "alias":
                alias = True
            if kind == "function":
                earlier.add(name)
        if weakref_at is not None and not alias:
            first = items[0]
            self.type_reject(first["at"], f"weakref declaration of '{self.declared_name(decl)}' must also have an "
                                          f"alias attribute")

    def attribute_vector_size(self, item, kind, t, decl, storage, definition, init, local):
        """`vector_size` (and the ext / neon ones) of a function: a vector of a function type (Clang's
        BuildVectorType: "invalid vector element type", at the attribute's name; audit9 T)."""
        at = getattr(self, "attr_declarator_at", None)
        if at is not None and item["at"] < at:
            return              # (of the specifiers: a vector of the return type; audit9 X R-C)
        if kind == "param" and t is not None and t[0] in ("p", "a", "f"):
            self.type_reject(item["at"], f"invalid vector element type {self.show(t)}")
            return              # (of the declarator: a vector of the parameter's declared type)
        if kind == "function" and t is not None and t[0] == "f":
            self.type_reject(item["at"], f"invalid vector element type {self.show(t)}")

    attribute_ext_vector_type = attribute_neon_vector_type = attribute_neon_polyvector_type = attribute_vector_size

    def declared_name(self, decl):
        return decl if isinstance(decl, str) else ""

    def check_attribute_count(self, item, count, low, high):
        """checkCommonAttributeFeatures' argument count, at the attribute's name: True if reported."""
        name = f"'{item['written']}'"
        message = None
        if low == high:
            if count != low:
                message = f"{name} attribute " + ("takes no arguments" if low == 0 else "takes one argument"
                                                  if low == 1 else f"requires exactly {low} arguments")
        elif low and count < low:
            message = f"{name} attribute takes at least {low} argument{'s' if low != 1 else ''}"
        elif high is not None and count > high:
            message = f"{name} attribute takes no more than {high} argument{'s' if high != 1 else ''}"
        if message is not None:
            self.type_reject(item["at"], message)
            return True
        return False

    def attribute_subjects(self, kind, t, storage, local, inline):
        out = set()
        if kind == "function":
            out.add("function")
            if inline:
                out.add("inline")
        if kind in ("var", "param"):
            out.add("var")
            if kind == "param":
                out.add("param")
            elif not local or set(storage) & {"static", "extern"}:
                out.add("global")
                out.add("nonlocal")
            else:
                out.add("local")
            if "_Thread_local" in storage:
                out.add("tls")
        if kind == "field":
            out.add("field")
        if kind == "typedef":
            out.add("typedef")
        if kind in ("tag", "enum"):
            out.add("tag")
            if kind == "enum":
                out.add("enum")
        x = t
        while x is not None and x[0] == "p":
            x = x[1]
        # (a K&R definition's type is a prototype by the time its attributes are processed; audit9 Z)
        if x is not None and x[0] == "f" and (x[2] is not None or x[4] is not None) \
                and kind in ("function", "var", "param", "field",
                                                                          "typedef"):
            out.add("proto")
        return out

    @staticmethod
    def subject_text(name):
        return {"section": "functions, global variables, Objective-C methods, and Objective-C properties",
                "alias": "functions and global variables", "weakref": "variables and functions",
                "mode": "variables, enums, typedefs, and non-static data members", "flatten": "functions",
                "error": "functions", "warning": "functions", "tls_model": "thread-local variables",
                "target": "functions", "target_clones": "functions",
                "no_sanitize": "functions, Objective-C methods, and global variables",
                "zero_call_used_regs": "functions", "overloadable": "functions",
                "ext_vector_type": "typedefs"}.get(name, "functions")

    def layout_argument(self, item):
        """The integer an attribute that lays out a type (`aligned`, `vector_size` …) has for argument, evaluated as
        an expression; None: not known, or no integer constant expression (an error of its own)."""
        if item is None or not item["args"] or len(item["args"]) != 1:
            return None
        value = self.attribute_ice(item, 0)
        return value if isinstance(value, int) else None

    # -- helpers of the handlers -------------------------------------------------------------------------------
    def attribute_arg(self, item, index):
        start, end = item["args"][index]
        return self.attribute_expression(start, end)

    def attribute_arg_start(self, item, index):
        start, end = item["args"][index]
        text = self.source[start:end]
        return start + len(text) - len(text.lstrip())

    def attribute_ice(self, item, index):
        """The value of argument ``index`` if it is an integer constant expression; "error" if it is not one;
        None if not known."""
        try:
            e = self.attribute_arg(item, index)
        except _Syntax:
            return None
        if self.attribute_unknown(e):
            return None
        t = self.value_ft(e)
        if t is not None and not self.is_integer(t) and t[0] in ("b", "p", "a", "f"):
            return "error"
        if t is None and isinstance(e, dict) and e.get("type") == "CastExpression":
            chain = self.chain(e["target"].get("declarator"))[1]
            if chain and chain[0]["type"] == "PointerDeclarator":
                return "error"              # (a pointer to a tag named here first: `aligned((struct q *)8)`)
        problem = self.ice_problem(e)
        if problem is not None:
            return "error"
        value = self.constant(e)
        return value if isinstance(value, int) else None

    def attribute_unknown(self, e):
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if x.get("type") == "AttributeTypeName":
                    return True
                stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
            elif isinstance(x, list):
                stack.extend(x)
        return False

    def function_parameters(self, t):
        """(parameter types or None without a prototype, variadic) of the function type ``t`` (through
        pointers), or None."""
        while t is not None and t[0] == "p":
            t = t[1]
        if t is None or t[0] != "f":
            return None
        if t[2] is None and t[4] is not None:
            return t[4], False          # (a K&R definition's own attributes: its declared parameters; audit9 Z)
        return t[2], bool(t[3])

    def parameter_index(self, item, index, t, number=None):
        """checkFunctionOrMethodParameterIndex: the parameter (1-based) argument ``index`` names, False after an
        error, None when not known."""
        number = index + 1 if number is None else number
        value = self.attribute_ice(item, index)
        name = f"'{item['written']}'"
        if value == "error":
            self.type_reject(item["at"], f"{name} attribute requires parameter {number} to be an integer constant")
            return False
        if value is None:
            return None
        found = self.function_parameters(t)
        if found is None:
            return None
        params, variadic = found
        count = len(params) if params is not None else 0
        variadic = variadic and params is not None
        clamped = value if 0 <= value <= 0xFFFFFFFF else 0xFFFFFFFF
        if clamped < 1 or (not variadic and clamped > count):
            self.type_reject(item["at"], f"{name} attribute parameter {number} is out of bounds")
            return False
        return clamped

    def string_pointer(self, t):
        """A pointer to a character type (Clang's isNSStringType / char pointer test of format)."""
        t = unqual(t)
        return t is not None and t[0] == "p" and t[1] is not None and t[1][0] == "b" and \
            t[1][1] in ("char", "signed char", "unsigned char")

    def uint32_argument(self, item, index, numbered):
        """checkUInt32Argument: the value, False after an error, None when not known."""
        value = self.attribute_ice(item, index)
        name = f"'{item['written']}'"
        if value == "error":
            self.type_reject(item["at"], f"{name} attribute requires parameter {index + 1} to be an integer constant"
                             if numbered else f"{name} attribute requires an integer constant")
            return False
        if value is None:
            return None
        if not -(1 << 31) <= value < (1 << 32):
            self.type_reject(self.expression_place(self.attribute_arg(item, index)),
                             f"integer constant expression evaluates to value {value} that cannot be represented in "
                             f"a 32-bit unsigned integer type")
            return False
        return value & 0xFFFFFFFF

    # -- the handlers (SemaDeclAttr.cpp) -----------------------------------------------------------------------
    def attribute_format(self, item, kind, t, *rest):
        name = f"'{item['written']}'"
        first = self.source[slice(*item["args"][0])].strip()
        if not re.fullmatch(r"[A-Za-z_]\w*", first):
            self.type_reject(item["at"], f"{name} attribute requires parameter 1 to be an identifier")
            return
        style = _normal(first)
        if style in _FORMAT_IGNORED or style not in _FORMAT_KINDS:
            return                      # (ignored, or a warning: "argument not supported")
        found = self.function_parameters(t)
        if found is None or found[0] is None:
            return
        params, variadic = found
        index = self.uint32_argument(item, 1, True)
        if index is False or index is None:
            return
        if index < 1 or index > len(params):
            self.type_reject(item["at"], f"{name} attribute parameter 2 is out of bounds")
            return
        parameter = params[index - 1]
        if style not in ("NSString", "CFString") and parameter is not None and self.known_kind(parameter) \
                and not self.string_pointer(parameter):
            self.type_reject(item["at"], "format argument not a string type")
            return
        first_arg = self.uint32_argument(item, 2, True)
        if first_arg is False or first_arg is None or first_arg == 0:
            return
        if style == "strftime":
            self.type_reject(item["at"], "strftime format attribute requires 3rd parameter to be 0")
        elif variadic:
            if first_arg != len(params) + 1:
                self.type_reject(item["at"], f"{name} attribute parameter 3 is out of bounds")
        elif first_arg <= index:
            self.type_reject(item["at"], f"{name} attribute parameter 3 is out of bounds")

    def attribute_format_arg(self, item, kind, t, *rest):
        index = self.parameter_index(item, 0, t)
        if not index:
            return
        params = self.function_parameters(t)[0]
        parameter = params[index - 1] if params is not None and index <= len(params) else None
        if parameter is not None and self.known_kind(parameter) and not self.string_pointer(parameter):
            self.type_reject(item["at"], "format argument not a string type")
            return
        function = t
        while function is not None and function[0] == "p":
            function = function[1]
        returned = function[1] if function is not None else None
        if returned is not None and self.known_kind(returned) and not self.string_pointer(returned):
            self.type_reject(item["at"], "function does not return string type")

    def attribute_nonnull(self, item, kind, t, *rest):
        if kind == "param" and self.function_parameters(t) is None:
            return                      # (on a parameter: a warning when it has arguments)
        for index in range(len(item["args"] or ())):
            if self.parameter_index(item, index, t) is False:
                return

    def attribute_alloc_size(self, item, kind, t, *rest):
        function = self.function_parameters(t)
        returned = self.function_returned(t)
        if returned is not None and self.known_kind(returned) and returned[0] != "p":
            return                      # (a warning: only for functions returning pointers)
        for index in range(len(item["args"])):
            value = self.attribute_ice(item, index)
            name = f"'{item['written']}'"
            if value == "error":
                self.type_reject(item["at"], f"{name} attribute requires parameter {index + 1} to be an integer "
                                             f"constant")
                return
            if value is None:
                continue
            if not -(1 << 31) <= value < (1 << 32):
                self.type_reject(self.expression_place(self.attribute_arg(item, index)),
                                 f"integer constant expression evaluates to value {value} that cannot be represented "
                                 f"in a 32-bit unsigned integer type")
                return
            if (value & 0xFFFFFFFF) > 0x7FFFFFFF:
                self.type_reject(self.expression_place(self.attribute_arg(item, index)),
                                 f"integer constant expression evaluates to value {value & 0xFFFFFFFF} that cannot "
                                 f"be represented in a 32-bit signed integer type")
                return
            position = self.parameter_index(item, index, t)
            if position is False:
                return
            if position is None or function is None or function[0] is None or position > len(function[0]):
                continue
            parameter = function[0][position - 1]
            if parameter is not None and self.known_kind(parameter) and not self.is_integer(parameter):
                self.type_reject(self.attribute_arg_start(item, index),
                                 f"{name} attribute argument may only refer to a function parameter of integer type")
                return

    def function_returned(self, t):
        while t is not None and t[0] == "p":
            t = t[1]
        return t[1] if t is not None and t[0] == "f" else None

    def attribute_alloc_align(self, item, kind, t, *rest):
        returned = self.function_returned(t)
        if returned is not None and self.known_kind(returned) and returned[0] != "p":
            return
        position = self.parameter_index(item, 0, t)
        if not position:
            return
        params = self.function_parameters(t)[0]
        parameter = params[position - 1] if params is not None and position <= len(params) else None
        if parameter is not None and self.known_kind(parameter) and not self.is_integer(parameter):
            self.type_reject(self.attribute_arg_start(item, 0), f"'{item['written']}' attribute argument may only "
                                                                f"refer to a function parameter of integer type")

    def attribute_assume_aligned(self, item, kind, t, *rest):
        returned = self.function_returned(t)
        if returned is not None and self.known_kind(returned) and returned[0] != "p":
            return
        numbered = len(item["args"]) > 1
        value = self.attribute_ice(item, 0)
        if value == "error":
            self.type_reject(item["at"], f"'{item['written']}' attribute requires parameter 1 to be an integer "
                                         f"constant" if numbered else
                             f"'{item['written']}' attribute requires an integer constant")
            return
        if isinstance(value, int) and not (value > 0 and value & (value - 1) == 0):
            self.type_reject(item["at"], "requested alignment is not a power of 2")
            return
        if numbered and self.attribute_ice(item, 1) == "error":
            self.type_reject(item["at"], f"'{item['written']}' attribute requires parameter 2 to be an integer "
                                         f"constant")

    def attribute_sentinel(self, item, *rest):
        args = item["args"] or ()
        if len(args) > 0:
            value = self.attribute_ice(item, 0)
            if value == "error":
                self.type_reject(item["at"], f"'{item['written']}' attribute requires parameter 1 to be an integer "
                                             f"constant")
                return
            if isinstance(value, int) and value < 0:
                self.type_reject(item["at"], "'sentinel' parameter 1 less than zero")
                return
        if len(args) > 1:
            value = self.attribute_ice(item, 1)
            if value == "error":
                self.type_reject(item["at"], f"'{item['written']}' attribute requires parameter 2 to be an integer "
                                             f"constant")
                return
            if isinstance(value, int) and (value & 0xFFFFFFFF) > 1:
                self.type_reject(item["at"], "'sentinel' parameter 2 not 0 or 1")

    def attribute_aligned(self, item, *rest):
        if not item["args"]:
            return
        value = self.attribute_ice(item, 0)
        if value == "error":
            # (VerifyIntegerConstantExpression, as for `_Alignas`: at the place of its note, else the start)
            e = self.attribute_arg(item, 0)
            at, low, high = self.attribute_arg_start(item, 0), *item["args"][0]
            self.about(getattr(self, "label_statement", None) or self.argument_place(low, high))
            t = self.value_ft(e)
            if t is None or self.is_integer(t):
                problem = self.ice_problem(e)
                notes = self.evaluator.last_notes
                found = self.fold_at if problem == "fold" else self.ice_error_at if problem else None
                if found is not None and low <= found < high and len(notes) == 1 and notes[0][0] in ("sub", "read"):
                    at = found
            self.type_reject(at, "'aligned' attribute requires integer constant")
            return
        if not isinstance(value, int):
            return
        if value > (1 << 32):
            self.type_reject(item["at"], "requested alignment must be 4294967296 bytes or smaller")
        elif not power_of_two(value):
            self.type_reject(item["at"], "requested alignment is not a power of 2")

    def attribute_constructor(self, item, *rest):
        if item["args"]:
            self.uint32_argument(item, 0, False)

    attribute_destructor = attribute_constructor

    def attribute_visibility(self, item, kind, *rest):
        if kind == "typedef":
            return                      # (a warning: ignored on a typedef, before its argument)
        self.string_argument(item)

    def attribute_zero_call_used_regs(self, item, *rest):
        self.string_argument(item)

    def attribute_pcs(self, item, *rest):
        value = self.string_argument(item)
        if value is not None and value not in ("aapcs", "aapcs-vfp"):
            self.type_reject(item["at"], "invalid PCS type")

    def string_argument(self, item):
        """Sema::checkStringLiteralArgumentAttr: the string, or None after "requires a string" (an identifier
        is reported and taken as its text)."""
        start = self.attribute_arg_start(item, 0)
        text = self.source[slice(*item["args"][0])].strip()
        if re.fullmatch(r"[A-Za-z_]\w*", text):
            self.type_reject(start, f"'{item['written']}' attribute requires a string")
            return text
        inner = text
        while inner.startswith("(") and inner.endswith(")"):
            inner = inner[1:-1].strip()
        if not re.fullmatch(r'"(?:[^"\\\n]|\\.)*"', inner):
            self.type_reject(start, f"'{item['written']}' attribute requires a string")
            return None
        return inner[1:-1]

    def attribute_tls_model(self, item, *rest):
        value = self.source[slice(*item["args"][0])].strip()
        while value.startswith("(") and value.endswith(")"):
            value = value[1:-1].strip()
        if value[1:-1] not in ("global-dynamic", "local-dynamic", "initial-exec", "local-exec"):
            self.type_reject(self.attribute_arg_start(item, 0),
                             'tls_model must be "global-dynamic", "local-dynamic", "initial-exec" or "local-exec"')

    def attribute_alias(self, item, kind, t, decl, storage, definition, init, local):
        name = self.declared_name(decl)
        if kind == "function" and definition:
            self.type_reject(item["at"], f"definition '{name}' cannot also be an alias")
        elif kind == "var" and (init is not None or (not local and not set(storage) & {"extern", "static"})):
            self.type_reject(item["at"], f"definition '{name}' cannot also be an alias")

    def attribute_ifunc(self, item, kind, t, decl, storage, definition, *rest):
        if kind == "function" and definition:
            self.type_reject(item["at"], f"definition '{self.declared_name(decl)}' cannot also be an ifunc")

    def attribute_weakref(self, item, kind, t, decl, storage, definition, init, local):
        if local:
            self.type_reject(item["at"], f"weakref declaration of '{self.declared_name(decl)}' must be in a global "
                                         f"context")
            return
        if item["args"]:
            self.attribute_alias(item, kind, t, decl, storage, definition, init, local)

    def attribute_regparm(self, item, kind, t, *rest):
        value = self.uint32_argument(item, 0, False)
        if value is False:
            return
        if self.builtin_target() != "x86":
            self.type_reject(item["at"], "'regparm' is not valid on this platform")
            return
        if value is not None and value > 6:
            self.type_reject(item["at"], "'regparm' parameter must be between 0 and 6 inclusive")

    def attribute_target_clones(self, item, *rest):
        target = self.builtin_target()
        if target == "aarch64":
            return                      # (AArch64 without the 'fmv' feature: ignored)
        values = []
        for start, end in item["args"] or ():
            text = self.source[start:end].strip()
            values.extend(part.strip() for part in re.findall(r'"((?:[^"\\]|\\.)*)"', text) for part in
                          part.split(","))
        if "default" not in values:
            self.type_reject(item["at"], "'target_clones' multiversioning requires a default target")
        elif target == "arm":
            self.type_reject(getattr(self, "attribute_decl_at", None) or item["at"],
                             "function multiversioning is not supported on the current target")

    def attribute_no_sanitize(self, item, *rest):
        if not item["args"]:
            self.type_reject(item["at"], f"'{item['written']}' attribute takes at least 1 argument")

    def attribute_cleanup(self, item, kind, t, decl, *rest):
        """handleCleanupAttr: the argument names a function (else "'cleanup' argument [x] is not a function"), of
        one parameter ("must take 1 parameter"), to which a pointer to the variable converts as by assignment,
        compatibly ("parameter has type … which is incompatible with type …"); at the argument (getExprLoc)."""
        try:
            e = self.attribute_arg(item, 0)
        except _Syntax:
            return
        start, end = item["args"][0]
        outer = self.written_start(e, start, end)       # (a ParenExpr: Clang's getExprLoc is its `(`)
        at = outer if outer is not None and outer < self.start_of(e) else self.expression_place(e)
        if e.get("type") != "Identifier" or at != self.start_of(e):
            self.type_reject(at, "'cleanup' argument is not a function")
            return
        target = self.lookup(e["name"])
        if target is None:
            return
        if self.nodes[target].get("kind") != "Func":
            self.type_reject(at, f"'cleanup' argument '{e['name']}' is not a function")
            return
        function = self.function_type_so_far(target)[0]
        if function is None or function[0] != "f":
            return
        params = function[2] if function[2] is not None else function[4]
        if params is None or len(params) != 1:
            if params is None and function[2] is None and function[4] is None or params is not None:
                self.type_reject(at, f"'cleanup' function '{e['name']}' must take 1 parameter")
            return
        parameter, wanted = params[0], ("p", t, frozenset()) if t is not None else None
        if parameter is None or wanted is None or not self.known_kind(parameter):
            return
        if not self.assignment_compatible(strip_cvr(parameter), wanted):
            self.type_reject(at, f"'cleanup' function '{e['name']}' parameter has type {self.show(parameter)} which "
                                 f"is incompatible with type {self.show(wanted)}")

    def assignment_compatible(self, dst, src):
        """Clang's CheckAssignmentConstraints(dst, src) == Compatible for a pointer ``src`` (None: not known)."""
        dst = unqual(dst)
        if dst[0] == "b" and dst[1] == "_Bool":
            return True
        if dst[0] != "p":
            return False
        reported = []
        original = self.type_reject
        self.type_reject = lambda *a, **k: reported.append(a)
        try:
            self.check_pointer_conversion(dst, src, 0, "")
        finally:
            del self.type_reject
        return not reported


_ASSIGNMENTS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "^=", "|="})


class _ExpressionParser:
    """A small recursive-descent parser for an attribute's argument, making the C parser's AST dicts."""

    def __init__(self, builder, tokens, end):
        self.b, self.tokens, self.at, self.end = builder, tokens, 0, end

    silent = 0          # (inside `__extension__`)

    def extension(self, offset, message):
        """Is the extension ``message`` (as the parser words it) at ``offset`` an error?"""
        override = self.b.diag_override(offset, message)
        if any(start <= offset < end for start, end in self.b.extension_spans):
            return False                # (`__extension__ int x __attribute__((aligned(1 ?: 8)));`; spec 12.22.22)
        return not self.silent and override != "drop" and (self.b.strict or override == "error")

    def peek(self, value=None):
        if self.at >= len(self.tokens):
            return None
        token = self.tokens[self.at]
        return token if value is None or token[1] == value else None

    def take(self):
        token = self.tokens[self.at]
        self.at += 1
        return token

    def expect(self, value):
        token = self.peek()
        if token is None or token[1] != value:
            raise _Syntax(token[2] if token else self.end, f"expected '{value}'")
        return self.take()

    def node(self, data, start, end):
        return self.b.keep(data, start, end)

    def span(self, e):
        return self.b.positions[id(e)]

    def done(self):
        """The end of the token read last (a `)` around the last operand included)."""
        return self.tokens[self.at - 1][3]

    def expression(self):
        e = self.assignment()
        while self.peek(","):
            self.take()
            right = self.assignment()
            e = self.node({"type": "CommaExpression", "left": e, "right": right}, self.span(e)[0], self.done())
        return e

    def assignment(self):
        left = self.conditional()
        if self.peek() is not None and self.peek()[0] == "punct" and self.peek()[1] in _ASSIGNMENTS:
            op = self.take()
            right = self.assignment()
            if left["type"] in ("NumericLiteral", "CharacterLiteral", "BinaryExpression", "CallExpression",
                                "ConditionalExpression", "AssignmentExpression") and not (
                                    right["type"] == "Identifier" and self.b.lookup(right["name"]) is None):
                raise _Syntax(op[2], "expression is not assignable")
            return self.node({"type": "AssignmentExpression", "operator": op[1], "left": left, "right": right},
                             self.span(left)[0], self.done())
        return left

    def conditional(self):
        test = self.binary(0)
        if self.peek("?"):
            self.take()
            if self.peek(":"):
                if self.extension(self.peek()[2], "GNU extension (conditional with omitted operand) outside GNU mode"):
                    raise _Syntax(self.peek()[2], "use of GNU ?: conditional expression extension, omitting middle "
                                                  "operand", test)
                self.take()
                other = self.conditional()
                return self.node({"type": "ConditionalExpression", "test": test, "consequent": None,
                                  "alternate": other}, self.span(test)[0], self.done())
            then = self.expression()
            self.expect(":")
            other = self.conditional()
            return self.node({"type": "ConditionalExpression", "test": test, "consequent": then, "alternate": other},
                             self.span(test)[0], self.done())
        return test

    def binary(self, level):
        if level >= len(_BINARY):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() is not None and self.peek()[0] == "punct" and self.peek()[1] in _BINARY[level]:
            op = self.take()[1]
            right = self.binary(level + 1)
            left = self.node({"type": "BinaryExpression", "operator": op, "left": left, "right": right},
                             self.span(left)[0], self.done())
        return left

    def unary(self):
        token = self.peek()
        if token is None:
            raise _Syntax(self.end, "expected expression")
        if token[0] == "punct" and token[1] in ("-", "+", "~", "!", "*", "&", "++", "--"):
            self.take()
            operand = self.unary()
            return self.node({"type": "UnaryExpression", "operator": token[1], "operand": operand, "prefix": True},
                             token[2], self.done())
        if token[0] == "name" and token[1] in ("sizeof", "_Alignof", "__alignof__", "__alignof"):
            self.take()
            if self.peek("(") and self.type_follows(self.at + 1):
                start = self.take()[2]
                close = self.skip_to_close()
                found = self.parsed_operand("sizeof ", start, close)
                operand = found["operand"] if found is not None and found.get("type") == "UnaryExpression" else \
                    self.node({"type": "AttributeTypeName"}, start, close)
                following = self.peek()
                if following is not None and following[1] in ("(", "[", ".", "->", "++", "--"):
                    # (Parser::ParseUnaryExprOrTypeTraitExpression's operand is no postfix expression)
                    raise _Syntax(following[2], f"expression cannot be followed by a postfix '{following[1]}' operator; "
                                                f"add parentheses")
            else:
                operand = self.unary()
            return self.node({"type": "UnaryExpression", "operator": token[1], "operand": operand, "prefix": True},
                             token[2], self.done())
        if token[0] == "name" and token[1].rstrip("_") in ("__real", "__imag"):
            self.take()
            operand = self.unary()
            return self.node({"type": "UnaryExpression", "operator": token[1].rstrip("_") + "__", "operand": operand,
                              "prefix": True}, token[2], self.done())
        if token[0] == "name" and token[1] == "__extension__":
            self.take()
            self.silent += 1
            try:
                operand = self.unary()
            finally:
                self.silent -= 1
            return self.node({"type": "UnaryExpression", "operator": "__extension__", "operand": operand,
                              "prefix": True}, token[2], self.done())
        if token[0] == "punct" and token[1] == "(" and self.type_follows(self.at + 1):
            start = self.take()[2]
            close = self.skip_to_close()
            if self.peek("{"):
                self.parsed_operand("", start, close, " 0")         # (what is wrong in the type name comes first)
                raise _Syntax(self.peek()[2], "expected expression")
            operand = self.unary()
            found = self.parsed_operand("", start, close, " 0")
            if found is not None and found.get("type") == "CastExpression":
                return self.node({"type": "CastExpression", "target": found["target"], "operand": operand}, start,
                                 self.done())
            return self.node({"type": "AttributeTypeName", "operand": operand}, start, self.done())
        return self.postfix(self.primary())

    def parsed_operand(self, before, start, end, after="", whole=False):
        """The AST of the text ``before [start, end) after`` read by the C parser as an expression, its positions
        those of the unit, or None: a type name that defines a tag, unless the text is the ``whole`` argument (it would
        be defined each time it is read), and what the parser rejects.  The typedef names of the text are declared
        before it."""
        source = self.b.source[start:end]
        # (its tokens: what a string literal holds is no name — `_Generic("struct b", …)`; spec 12.22.24 L3)
        words = self.words(start, end)
        uses = [(at, kind, words[i + 1][1]) for i, (at, kind) in enumerate(words)
                if kind in ("struct", "union", "enum") and words[i + 1:]]
        if any(self.opens_body(at) for at, _, _ in uses):
            if not whole:
                return None
        names = sorted({name for _, name in words if name not in _TYPE_WORDS
                        and self.b.lookup(name) in self.b.typedef_ct})
        uses = [(at, kind, tag) for at, kind, tag in uses if tag not in _TYPE_WORDS and not tag.startswith("__attribute")]
        for at, kind, tag in uses:
            if self.b.visible_tag(tag) not in (None, kind):
                raise _Syntax(at, f"use of '{tag}' with tag type that does not match previous declaration")
        # (the enumerations known here: `enum e` is no forward reference; one still being defined, `enum e { … }`, too.
        # A typedef of the same name is no matter: the tags have their own name space)
        tags = sorted({tag for _, kind, tag in uses if kind == "enum" and self.b.visible_tag(tag) == "enum"})
        head = "".join(f"typedef int {name}; " for name in names) + "".join(
            f"enum {tag} {{ orion_enumerator_{tag} }}; " for tag in tags) + "int orion_attribute_operand = " + before
        from orionparser.languages.c_family import CParseError
        from orionparser.languages.c.pipeline import CPipeline
        from .c_diag_pragmas import classify
        delta = start - len(head)
        text = head + source + after + ";\n"

        def override(offset, message):
            # (an extension of the text: as the unit has it there, its pragmas and `__extension__` seen)
            if classify(message)[1]:            # (a DefaultError warning)
                return self.b.diag_override(offset + delta, message)
            return "error" if offset >= len(head) - len(before) and self.extension(offset + delta, message) else "drop"
        try:
            try:
                tree, positions, alive = CPipeline().parse_with_positions(text, gnu_extensions=not self.b.strict,
                                                                          keep_undeclared=True, override=override)
            except CParseError as error:
                message = error.message.replace("GNU extension (conditional with omitted operand) outside GNU mode",
                                                "use of GNU ?: conditional expression extension, omitting middle operand")
                self.refused_number(text, len(head), max(error.offset, getattr(error, "raised_at", 0)), delta)
                # (an error of the type name itself: `sizeof(int 4)`, `sizeof(__restrict int *)`)
                if not getattr(error, "pedantic", False) and not (
                        (before == "sizeof " or after == " 0" or whole is None) and len(head) < error.offset < len(head) + len(source)):
                    return None
                raise _Syntax(error.offset + delta, message, self.partial_operand(
                    text, error, head, before, delta, start, end, override)) from error
            found = tree["declarations"][-1]["declarators"][0]["initializer"]
        except (CParseError, KeyError, IndexError, TypeError):
            return None
        self.keep_all(positions, alive, len(head) - len(before), delta, start, end)
        return found

    @staticmethod
    def refused_number(text, begin, end, delta):
        """A number before ``end`` that the lexer rejects (`08`) comes before the error there."""
        from orionparser.languages.c.lexer import numeric_literal
        while begin < end:
            m = _TOKEN.match(text, begin)
            if m is None or m.end() == begin:
                begin += 1
                continue
            begin = m.end()
            if m.lastgroup == "number" and m.end() <= end + 1:
                problem = numeric_literal(m["number"])[0]
                if problem is not None:
                    raise _Syntax(m.start("number") + problem[0] + delta, problem[1])

    def keep_all(self, positions, alive, begin, delta, start, end):
        for node in alive:
            span = positions.get(id(node))
            if span is not None and span[1] > begin:
                self.b.keep(node, max(span[0] + delta, start), min(span[1] + delta, end))

    def partial_operand(self, text, error, head, before, delta, start, end, override):
        """The AST of ``text`` up to the syntax error ``error``, completed as source_map does, or None: what is wrong
        before the error is reported first."""
        from orionparser.languages.c_family import CParseError
        from orionparser.languages.c.pipeline import CPipeline
        cut, completion = getattr(error, "cut", None), getattr(error, "completion", None)
        if getattr(error, "pedantic", False):
            # (an extension: the text can be read on past it, `(V){ d } ?: 1`)
            cut, completion, override = len(text), "", lambda offset, message: "drop"
            if "omitted operand" in str(error) or "omitting middle" in str(error):       # (what follows may be an error of its own)
                at, opened = len(head), []
                while at < error.offset:
                    token = _TOKEN.match(text, at)
                    if token is None:           # (`{`: its brackets are closed in it)
                        break
                    at = token.end()
                    if token["punct"] in ("(", "["):
                        opened.append(")" if token["punct"] == "(" else "]")
                    elif token["punct"] in (")", "]") and opened:
                        opened.pop()
                cut, completion = error.offset, "1 : 1 " + " ".join(reversed(opened)) + " ;"
        if cut is None or completion is None:
            return None
        try:
            tree, positions, alive = CPipeline().parse_with_positions(text[:cut] + " " + completion, gnu_extensions=True,
                                                                      keep_undeclared=True, override=override)
            found = tree["declarations"][-1]["declarators"][0]["initializer"]
        except (CParseError, KeyError, IndexError, TypeError):
            return None
        self.keep_all(positions, alive, len(head) - len(before), delta, start, min(end, cut + delta + 1))
        if getattr(error, "type_name", None) is not None:
            self.b.unmade_type_names.add(getattr(error, "type_name")[1] + delta)
        return found

    def words(self, start, end):
        return self.b.words_in(start, end)

    def opens_body(self, at):
        """The `struct` / `union` / `enum` at ``at`` has a body: after its attributes and its tag."""
        source = self.b.source
        at = re.compile(r"\w+").match(source, at).end()
        while True:
            m = re.compile(r"\s*([A-Za-z_$][\w$]*)").match(source, at)
            if m is None:
                return re.compile(r"\s*(?:\{|<%)").match(source, at) is not None
            at = m.end()
            if m[1] in ("__attribute__", "__attribute"):
                at = self.b.matching_paren(source.index("(", at)) + 1 if "(" in source[at:] else len(source)

    def type_follows(self, index):
        if index >= len(self.tokens):
            return False
        kind, value = self.tokens[index][0], self.tokens[index][1]
        if kind != "name":
            return False
        if value in _TYPE_WORDS or value in ("__attribute__", "__attribute",
                                             "__builtin_va_list"):   # (`sizeof(__attribute__((unused)) int)`)
            return True
        found = self.b.lookup(value)
        return found is not None and found in self.b.typedef_ct

    def skip_to_close(self):
        depth = 1
        while self.at < len(self.tokens):
            token = self.take()
            if token[1] == "(":
                depth += 1
            elif token[1] == ")":
                depth -= 1
                if depth == 0:
                    return token[3]
        raise _Syntax(self.end, "expected ')'")

    def primary(self):
        token = self.peek()
        if token is None:
            raise _Syntax(self.end, "expected expression")
        kind, value, start, end = token
        if kind == "name":
            if value == "_Alignas":
                raise _Syntax(start, "expected expression")
            if value in _TYPE_WORDS or (self.b.lookup(value) is not None and self.b.lookup(value) in self.b.typedef_ct):
                if value in _TYPE_WORDS:
                    raise _Syntax(start, "expected expression")
                raise _Syntax(start, f"unexpected type name '{value}': expected expression")
            self.take()
            if value in ("_Generic", "__builtin_offsetof", "__builtin_types_compatible_p") and self.peek("("):
                at = self.at
                self.take()
                try:
                    close = self.skip_to_close()
                except _Syntax:
                    close = None
                found = self.parsed_operand("", start, close, whole=None) if close is not None else None
                if found is not None:
                    return found
                self.at = at            # (read on as a call: the error is in its arguments)
            return self.node({"type": "Identifier", "name": value}, start, end)
        if kind == "number":
            self.take()
            return self.node({"type": "NumericLiteral", "raw": value}, start, end)
        if kind == "char":
            self.take()
            return self.node({"type": "CharacterLiteral", "raw": value}, start, end)
        if kind == "string":
            parts = []
            first = start
            while self.peek() is not None and self.peek()[0] == "string":
                token = self.take()
                parts.append(token[1])
                end = token[3]
            return self.node({"type": "StringLiteral", "parts": parts}, first, end)
        if kind == "punct" and value == "(":
            self.take()
            if self.peek("{"):
                # (Parser::ParseParenExpression: the extension at the `{`, then no function to be in; audit9 Zc)
                if self.extension(self.peek()[2], "GNU extension (statement expression) outside GNU mode"):
                    raise _Syntax(self.peek()[2], "use of GNU statement expression extension")
                if self.b.fn is None:
                    raise _Syntax(start, "statement expression not allowed at file scope")
                close = self.b.matching_paren(start) + 1        # (its body is not read: no constant)
                self.at = len(self.tokens)
                return self.node({"type": "GNUStatementExpression", "body": {"type": "CompoundStatement", "items": []}},
                                 start, close)
            inner = self.expression()
            self.expect(")")
            return inner
        raise _Syntax(start, "expected expression")

    def postfix(self, e):
        while True:
            token = self.peek()
            if token is None or token[0] != "punct":
                return e
            if token[1] == "(":
                self.take()
                args = []
                if not self.peek(")"):
                    args.append(self.assignment())
                    while self.peek(","):
                        self.take()
                        args.append(self.assignment())
                close = self.expect(")")
                e = self.node({"type": "CallExpression", "callee": e, "arguments": args}, self.span(e)[0], close[3])
            elif token[1] == "[":
                self.take()
                index = self.expression()
                close = self.expect("]")
                e = self.node({"type": "SubscriptExpression", "base": e, "index": index}, self.span(e)[0], close[3])
            elif token[1] in (".", "->"):
                self.take()
                member = self.peek()
                if member is None or member[0] != "name":
                    raise _Syntax(member[2] if member else self.end, "expected identifier")
                self.take()
                e = self.node({"type": "MemberExpression", "base": e, "member": member[1], "operator": token[1]},
                              self.span(e)[0], member[3])
            elif token[1] in ("++", "--"):
                self.take()
                e = self.node({"type": "UnaryExpression", "operator": token[1], "operand": e, "prefix": False},
                              self.span(e)[0], token[3])
            else:
                return e
