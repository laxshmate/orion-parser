"""GNU attributes and pragmas that change the layout of C types (docs/specs/c-property-graph-spec.md §3.1, §12.15;
audit 6): ``__attribute__((packed))``, ``__attribute__((aligned(N)))`` on a struct / union / enum, a member or a
typedef, and ``#pragma pack`` — read as Clang 18 reads them for x86_64-linux-gnu (ItaniumRecordLayoutBuilder), the
ARM targets when ``ORION_CLANG_TARGET`` says so.

The lexer drops attributes (``systemHeaderExtensions`` keeps each with its offset); a struct / union / enum owns
the attributes written between its keyword and its ``{`` and those right after its ``}`` (Clang parses both as
the type's).  One before the keyword belongs to the declaration and is ignored for the type (Clang: "attribute
'packed' is ignored, place it after "struct""), as is ``packed`` on a typedef or an object.  A member's attributes
are those in its declaration (the specifiers' apply to every declarator, a declarator's own to it alone); a
typedef's ``aligned`` sets the alignment of the type it names (it may lower it).  Mixin of CGraphBuilder; the
layout itself is c_constant.Evaluator.record."""
from __future__ import annotations

from bisect import bisect_right
import re


_C23_GROUP = re.compile(r"(?:\[|<:)\s*(?:\[|<:)(.*)(?:\]|:>)\s*(?:\]|:>)$", re.S)
# the places of a C23 attribute list (pipeline.c23_attributes) where Clang applies a GNU declaration attribute to
# what is declared: the start of a declaration, after a declarator's name, an enumerator, a parameter, after the
# struct / union / enum keyword, and a declarator chunk (`int *[[gnu::aligned(16)]] p`: SemaType warns "ignored,
# because it cannot be applied to a type", ProcessDeclAttributes applies it to `p` all the same) - not after the
# specifiers ("type": Clang rejects a declaration attribute there and ignores a type one)
_C23_DECLARATION_PLACES = (None, "declaration", "tag", "chunk")


def c23_gnu_attributes(spelling, offset=0):
    """The attributes of a C23 list ``[[ … ]]`` that are GNU attributes for Clang 18 in C (audit9 D3): a ``gnu::``
    one (``__gnu__::``) Clang knows by that spelling (``__has_c_attribute(gnu::x)``), and a ``clang::`` one it
    knows (``clang::always_inline``, ``clang::noinline``, ``clang::no_sanitize`` …) - the same attribute as
    ``__attribute__((x))``, checked and applied by the same code.  [{"name" (without ``__`` wrapping), "written"
    (the name as written), "at" (the offset of its scope: where Clang reports), "name_at", "args": None or the
    argument text, "args_at" (the offset after the ``(``)}]; an unknown or standard one is not among them."""
    m = _C23_GROUP.match(spelling)
    if m is None:
        return []
    from orionparser.languages.c.cpp.clang_predefined import TABLES
    table = TABLES["x86_64-linux-gnu"]["has"]["c_attribute"]
    inner_at = m.start(1)
    inner = m[1]
    parts, depth, start = [], 0, 0
    position = 0
    while position <= len(inner):
        char = inner[position] if position < len(inner) else ","
        if char in "\"'" and position < len(inner):
            close = position + 1
            while close < len(inner) and inner[close] != char:
                close += 2 if inner[close] == "\\" else 1
            position = close + 1
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append((start, inner[start:position]))
            start = position + 1
        position += 1
    out = []
    for start, part in parts:
        match = re.match(r"\s*([A-Za-z_]\w*)\s*::\s*([A-Za-z_]\w*)\s*(?:(\()(.*)\))?\s*$", part, re.S)
        if not match:
            continue
        scope, written = match[1], match[2]
        name = written[2:-2] if len(written) > 4 and written.startswith("__") and written.endswith("__") else written
        plain_scope = scope[2:-2] if len(scope) > 4 and scope.startswith("__") and scope.endswith("__") else scope
        if plain_scope == "_Clang":
            plain_scope = "clang"
        if plain_scope not in ("gnu", "clang") or not table.get(f"{plain_scope}::{name}"):
            continue
        base = offset + inner_at + start
        out.append({"name": name, "written": written, "at": base + match.start(1), "name_at": base + match.start(2),
                    "args": match[4] if match[3] else None,
                    "args_at": base + match.start(4) if match[3] else None})
    return out


def attribute_list(spelling):
    """[(name, argument text or None)] of ``__attribute__((a, b(x)))``; names without their ``__`` wrapping.  A C23
    list ``[[ … ]]``: its GNU attributes (c23_gnu_attributes)."""
    if spelling.startswith(("[", "<:")):
        return [(item["name"], item["args"]) for item in c23_gnu_attributes(spelling)]
    first = spelling.find("(")
    last = spelling.rfind(")")
    if first < 0 or last < first:
        return []
    inner = spelling[first + 1:last].strip()
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1]
    parts, depth, start = [], 0, 0
    for position, char in enumerate(inner + ","):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(inner[start:position])
            start = position + 1
    out = []
    for part in parts:
        match = re.match(r"\s*([A-Za-z_]\w*)\s*(?:\((.*)\))?\s*$", part, re.S)
        if match:
            name = match[1]
            if name.startswith("__") and name.endswith("__") and len(name) > 4:
                name = name[2:-2]
            out.append((name, match[2]))
    return out


_VECTOR_KINDS = {"vector_size": "gcc", "ext_vector_type": "ext", "neon_vector_type": "neon",
                 "neon_polyvector_type": "neonpoly"}
_SIZE_ATTRIBUTES = ("mode",) + tuple(_VECTOR_KINDS)


def _integer(text):
    """The value of a small constant expression of integer literals (``16``, ``1 << 4``, ``2 * 8``), or None."""
    text = re.sub(r"(?<=[0-9a-fA-F])[uUlL]+\b", "", text.strip())
    if not text or not re.fullmatch(r"[0-9a-fA-FxX()+\-*/<>%&|^~ \t]+", text):
        return None
    text = re.sub(r"\b0([0-7]+)\b", r"0o\1", text).replace("/", "//")
    try:
        value = eval(text, {"__builtins__": {}}, {})       # noqa: S307 - digits and operators only (checked above)
    except Exception:                                        # noqa: BLE001
        return None
    return value if isinstance(value, int) else None


class LayoutAttributes:

    def layout_init(self, unit):
        self.record_attrs = {}          # struct / union / enum Type -> {"packed", "aligned", "pack"}
        self.field_packed = set()       # field Vars with their own `packed`
        self.typedef_aligns = {}        # typedef Type -> the alignment its `aligned` gives (bytes; None: unknown)
        self.var_aligns = {}            # Var -> its `_Alignas` / `aligned` alignment (bytes; None: unknown)
        self.vector_types = {}          # the base of a vector ctype -> (element type words, size in bytes)
        self.forward_attributes = {}    # struct / union / enum Type declared, not defined yet -> its attributes so far
        self.tag_references = set()     # ids of the specifiers without a body whose attributes were looked at
        self.owned_attributes = set()   # offsets of attributes a struct / union / enum took
        self.tag_attribute_groups = {}  # id(specifier) -> (groups before the body, groups after it)
        items = []
        self.c23_attribute_ends = {}    # offset of a C23 list read as GNU attributes -> the offset after its `]]`
        for item in (getattr(unit, "ast", None) or {}).get("systemHeaderExtensions") or ():
            spelling = item.get("spelling", "")
            if spelling.startswith("__attribute"):
                items.append((item["offset"], spelling))
            elif _C23_GROUP.match(spelling) and item.get("place") in _C23_DECLARATION_PLACES \
                    and c23_gnu_attributes(spelling):
                # (`[[gnu::aligned(16)]]`: the GNU attribute where Clang's declaration attributes appertain to the
                # declaration - read with the `__attribute__` groups, at the same places; audit9 D3)
                items.append((item["offset"], spelling))
                self.c23_attribute_ends[item["offset"]] = item["offset"] + len(spelling)
        items.sort()
        self.attribute_items = items
        self.attribute_offsets = [offset for offset, _ in items]
        # (attributes in the argument of an attribute, `aligned(sizeof(int __attribute__((vector_size(16)))))`: they are
        # written nowhere else, and only what stands in that argument has them; spec 12.22.24 L7)
        self.attribute_nesting = {offset: None for offset, spelling in items if spelling.count("__attribute") > 1}
        self.pack_states = self.pragma_pack_states()

    def offsets_at(self, at):
        """The offsets of the attributes that what is written at ``at`` can have: those outside every attribute's
        arguments, or those in the argument that holds ``at``."""
        offsets = self.attribute_offsets
        while self.attribute_nesting:
            i = bisect_right(offsets, at) - 1
            outer = offsets[i] if i >= 0 else None
            if outer not in self.attribute_nesting or not outer < at < self.attribute_end(outer):
                break
            if self.attribute_nesting[outer] is None:
                self.attribute_nesting[outer] = self.nested_offsets(outer)
            offsets = self.attribute_nesting[outer]
        return offsets

    def attribute_at(self, at):
        """An attribute is written at ``at``."""
        offsets = self.offsets_at(at)
        i = bisect_right(offsets, at - 1)
        return i < len(offsets) and offsets[i] == at

    def attribute_around_name(self, at):
        """The offset of the innermost attribute that holds ``at`` (its name), or None."""
        found, offsets = None, self.attribute_offsets
        while offsets:
            i = bisect_right(offsets, at) - 1
            if i < 0 or not offsets[i] <= at < self.attribute_end(offsets[i]):
                break
            found = offsets[i]
            if found not in self.attribute_nesting:
                break
            if self.attribute_nesting[found] is None:
                self.attribute_nesting[found] = self.nested_offsets(found)
            offsets = self.attribute_nesting[found]
        return found

    def nested_offsets(self, outer):
        """The offsets of the attributes written in the arguments of the one at ``outer`` (not those inside them)."""
        found, at, end = [], outer + 1, self.attribute_end(outer)
        for offset, word in self.words_in(outer + len("__attribute"), end):
            if word in ("__attribute__", "__attribute") and offset >= at:
                found.append(offset)
                at = self.attribute_end(offset)
                if "__attribute" in self.source[offset + 1:at]:
                    self.attribute_nesting[offset] = None
        return found

    # -- reading the attributes ------------------------------------------------------------------------------
    def declarator_begin(self, x):
        """Where a declarator (an init-declarator, a member's or a parameter's) begins: its span, or its name when
        that is before (an array or function declarator's span begins at its `[` / `(`: `int a [[gnu::x]] [2]` has
        the attribute list after the name, before the span)."""
        if x is None:
            return None
        found = [o for o in (self.start_of(x), self.name_offset(x)) if o is not None]
        return min(found) if found else None

    def item_begin(self, x):
        """Where a declarator that is not the first of its declaration begins, with the attributes after the `,`
        (`int a[-1], __attribute__((aligned(u))) (c)`: they are read with ``c``, once ``a`` is acted on)."""
        return self.opened_from(self.declarator_begin(x))

    def opened_from(self, at):
        """The start of the parentheses and attributes that stand right before ``at``."""
        while at is not None:
            before = self.leading_attributes(at)
            while before > 0 and (self.source[before - 1].isspace() or self.source[before - 1] == "("):
                before -= 1
            if before == at:
                break
            at = before
        return at

    def attributes_in(self, start, end):
        """[(offset, name, argument)] of the attributes written in [start, end) not owned by a nested type."""
        if start is None or end is None:
            return []
        out = []
        offsets = self.offsets_at(start)
        for i in range(bisect_right(offsets, start - 1), len(offsets)):
            offset = offsets[i]
            if offset >= end:
                break
            if offset not in self.owned_attributes:
                spelling = self.attribute_items[i][1] if offsets is self.attribute_offsets \
                    else self.source[offset:self.attribute_end(offset)]
                out.extend((offset, name, argument) for name, argument in attribute_list(spelling))
        return out

    def attribute_end(self, offset):
        """The offset just after the attribute written at ``offset`` (its parentheses balanced; a C23 list: its
        `]]`)."""
        found = getattr(self, "c23_attribute_ends", {}).get(offset)
        if found is not None:
            return found
        source = self.source
        at = source.find("(", offset)
        close = self.matching_paren(at) if at >= 0 else len(source)       # (a string's parentheses are not its own)
        if close < len(source):
            return close + 1
        depth = 0
        while 0 <= at < len(source):            # (a quote that is not closed: `aligned(3 ' )`)
            depth += {"(": 1, ")": -1}.get(source[at], 0)
            at += 1
            if not depth:
                return at
        return offset + 1

    def nested_attribute_spans(self, item):
        """[(start, end)] of the places in declarator ``item`` (an init-declarator, a member's field, a parameter, a
        type name or a bare declarator) whose attributes belong to something nested: the parameter lists of its
        function declarators, the brackets of its array declarators, its initializer, its bit-field width (Clang
        parses the attributes there with the parameter, the type name of the expression … they are in)."""
        if not isinstance(item, dict):
            return []
        spans = []
        for key in ("initializer", "width"):
            x = item.get(key)
            if isinstance(x, dict) and self.start_of(x) is not None and self.end_of(x) is not None:
                spans.append((self.start_of(x), self.end_of(x)))
        d = item.get("declarator") if item.get("type") in ("InitDeclarator", "Field", "Parameter", "TypeName") \
            else item
        spans += self.parameter_list_spans(d)
        depth = 0
        while isinstance(d, dict) and depth < 64:
            if d.get("type") == "ArrayDeclarator" and self.start_of(d) is not None and self.end_of(d) is not None:
                at = self.start_of(d)
                inner = d.get("declarator")
                if inner is not None and self.end_of(inner) is not None and self.end_of(inner) <= self.end_of(d):
                    at = self.chunk_opening(max(at, self.end_of(inner)), self.end_of(d), "[")
                spans.append((at, self.end_of(d)))
            d = d.get("declarator")
            depth += 1
        return spans

    def after_label(self, decl):
        """The attributes written before ``decl`` follow the `:` of a label (Parser::ParseLabeledStatement: they are the
        label's, not the declaration's; not those after `case 1:` or `default:`): the offset where they end, else 0;
        spec 12.22.22."""
        begin = self.leading_attributes(self.start_of(decl))
        if begin is None or not self.source.startswith("__attribute", begin):
            return 0
        found = re.search(r"(?:[;{}:)]|\belse|\bdo)\s*([A-Za-z_]\w*)\s*:\s*\Z", self.source[max(0, begin - 200):begin])
        if found is None or found[1] == "default":
            return 0
        while self.source.startswith("__attribute", begin):
            begin = max(self.attribute_end(begin), begin + 1)
            while self.source[begin:begin + 1].isspace():
                begin += 1
        return begin

    def declarator_attribute_split(self, holder, item, following=None):
        """(specifiers', own) attributes [(offset, name, argument)] of declarator ``item`` of ``holder`` — a
        Declaration (``item`` one of its init-declarators), a MemberDeclaration (one of its fields), a Parameter or
        a TypeName (``item`` the holder itself) — as Clang's parser takes them (audit9 X, R-C): the GNU attributes
        before the first declarator, among the specifiers, are the DeclSpec's (a type attribute applies to the
        specifier type, each declarator then derives from it: `__attribute__((vector_size(16))) long long *p, q`
        is a pointer to a vector and a vector); those of a declarator — before a later declarator, in its chunks,
        after it — are its own (a type attribute applies to the type at its place: `int *p __attribute__((
        vector_size(16)))` makes a vector of `int *`, an error).  Not those of a struct / union / enum body or a
        typeof / _Atomic / _Alignas operand among the specifiers, nor those in a parameter list, an array bound, an
        initializer or a bit-field width (they belong to the parameter, the type name … written there)."""
        kind = holder.get("type") if isinstance(holder, dict) else None
        if kind in ("Parameter", "TypeName"):
            d = holder.get("declarator")
            start = self.leading_attributes(self.start_of(holder))
            end = self.end_of(holder)
            if start is None or end is None:
                return [], []
            after = self.attributes_after(end)
            first_at = self.declarator_begin(d) if d is not None else None
            if first_at is None or first_at >= end:
                return self.outside_types(self.attributes_in(start, end), holder.get("specifiers")) + after, []
            spec = self.outside_types(self.attributes_in(start, first_at), holder.get("specifiers"))
            nested = self.nested_attribute_spans(holder)
            own = [f for f in self.attributes_in(first_at, end) if not any(a <= f[0] < b for a, b in nested)]
            return spec, own + after
        items = holder.get("declarators") if kind == "Declaration" else holder.get("members")
        if not items:
            return [], []
        first = items[0]
        first_at = self.declarator_begin(first)
        if first_at is None:
            return [], []
        spec = self.outside_types(self.attributes_in(self.declaration_begin(holder), first_at),
                                  holder.get("specifiers"))
        if spec:                    # (not the label's: they are looked at once the declaration is acted on)
            labelled = self.after_label(holder)
            spec = [f for f in spec if f[0] >= labelled]
        if item is None:
            return spec, []

        def begin(x):
            at = self.declarator_begin(x)
            return at if x is first or at is None else self.leading_attributes(at)
        start = begin(item)
        end = begin(following) if following is not None else self.end_of(holder)
        if start is None or end is None:
            return spec, []
        nested = self.nested_attribute_spans(item)
        return spec, [f for f in self.attributes_in(start, end) if not any(a <= f[0] < b for a, b in nested)]

    def declaration_begin(self, decl):
        """Where declaration ``decl`` begins with the attributes before it — not for the first old-style parameter
        declaration of a function definition: those are the function's (Clang reads them after its declarator)."""
        start = self.start_of(decl)
        definition = getattr(self, "cur_definition", None)
        declarations = definition.get("parameterDeclarations") if definition is not None else None
        return start if declarations and declarations[0] is decl else self.leading_attributes(start)

    def outside_types(self, found, specifiers):
        """``found`` without the attributes written inside a struct / union / enum specifier of ``specifiers`` (in its
        body, or before its tag: the tag's, `struct __attribute__((aligned(16))) s x;`)."""
        spans = [(self.start_of(spec), self.end_of(spec)) for spec in specifiers or ()
                 if isinstance(spec, dict) and spec.get("type") in ("GNUTypeof", "AtomicType", "AlignmentSpecifier",
                                                                    "StructSpecifier", "UnionSpecifier", "EnumSpecifier")]
        return [f for f in found if not any(a is not None and b is not None and a <= f[0] < b for a, b in spans)]

    def tag_reference_groups(self, spec):
        """The attributes between the keyword and the tag of ``spec``, a specifier without a body, the first time."""
        if not self.attribute_offsets or id(spec) in self.tag_references or getattr(self, "in_evaluator", 0):
            return []
        self.tag_references.add(id(spec))
        return self.group_offsets(self.start_of(spec), self.end_of(spec))

    def leading_attributes(self, offset):
        """``offset`` moved back over the attributes written right before it (the lexer dropped them, so a
        declaration's span starts after them)."""
        while offset is not None:
            at = offset
            while at > 0 and self.source[at - 1].isspace():
                at -= 1
            offsets = self.offsets_at(offset)
            i = bisect_right(offsets, at - 1) - 1
            if i >= 0 and self.attribute_end(offsets[i]) == at:
                offset = offsets[i]
                continue
            break
        return offset

    def default_aligned(self):
        """``aligned`` without an argument: the target's largest alignment (Clang's
        getDefaultAlignForAttributeAligned: 16 on x86-64 and AArch64, 8 on 32-bit ARM)."""
        from orionparser.languages.c.targets import target_arch
        return 8 if target_arch() == "arm" else 16

    def aligned_values(self, found):
        """The alignments (bytes; None: not known) of the ``aligned`` among the attributes ``found`` ([(offset, name,
        argument)]).  An argument that is not made of literals is evaluated as the integer constant expression it
        is (`aligned(sizeof(void *))`, an enumerator, a cast …; spec 12.22.21)."""
        out, seen = [], {}
        for offset, name, argument in found:
            if name != "aligned":
                continue
            index = seen[offset] = seen.get(offset, -1) + 1
            value = self.aligned_value(argument)
            if value is None or not 0 < value < 1 << 31:
                items = [i for i in self.attribute_group(offset) if i["name"] == "aligned"]
                if index < len(items):
                    value = self.layout_argument(items[index])
            out.append(self.kept_alignment(value))
        return out

    def declared_alignments(self, groups):
        """The alignments of the ``aligned`` in the attribute groups at ``groups`` that are known."""
        out = []
        for offset in groups:
            for item in self.attribute_group(offset):
                if item["name"] == "aligned":
                    value = self.layout_argument(item) if item["args"] else self.default_aligned()
                    if isinstance(value, int):
                        out.append(self.kept_alignment(value))
        return out

    @staticmethod
    def kept_alignment(value):
        """The alignment Clang's layout keeps of a requested one: its bits are an `unsigned`, so 2^29 bytes and more
        (also `1 << 33`, folded to the most negative int) wrap to 0: no effect."""
        return 0 if isinstance(value, int) and abs(value) >= 1 << 29 else value

    def aligned_value(self, argument):
        """The alignment of ``aligned(argument)`` in bytes, or None when it is not known."""
        if argument is None or not argument.strip():
            return self.default_aligned()

        def scalar(match):
            # `__alignof__(long long)`, `sizeof(double)` of a builtin type (Clang's stddef.h max_align_t)
            found = self.evaluator.scalar_layout(" ".join(match[2].split()))
            if found is None:
                return match[0]
            return str(found[0] if match[1] == "sizeof" else found[1])
        text = re.sub(r"\b(sizeof|__alignof__|__alignof|_Alignof|alignof)\s*\(\s*([A-Za-z_ ]+?)\s*\)", scalar,
                      argument)
        return _integer(text)

    def record_layout_attrs(self, node, spec):
        """The attributes of a struct / union / enum definition: between its keyword and `{`, right after `}`."""
        start, end = self.start_of(spec), self.end_of(spec)
        if start is None or end is None:
            return
        brace = self.source.find("{", start, end)
        found = self.forward_attributes.pop(node, []) + self.attributes_in(start, brace if brace >= 0 else end)
        head = [o for o in self.offsets_at(start) if start <= o < (brace if brace >= 0 else end)]
        tail = []
        at = end
        while True:
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            if self.attribute_at(at):
                found.extend(self.attributes_in(at, at + 1))
                tail.append(at)
                at = self.attribute_end(at)
                continue
            break
        self.tag_attribute_groups[id(spec)] = (head, tail)
        for offset, _, _ in found:
            self.owned_attributes.add(offset)
        packed = any(name == "packed" for _, name, _ in found)
        aligns = self.aligned_values(found)
        aligned = None if None in aligns else max(aligns, default=None)
        attrs = {"ms_struct": self.ms_struct_at(brace if brace >= 0 else start) or any(
                     name == "ms_struct" for _, name, _ in found), "packed": packed, "aligned": aligned, "aligned_unknown": None in aligns,
                 "pack": self.pack_at(brace if brace >= 0 else start)}
        self.record_attrs[node] = attrs

    def member_layout_attrs(self, var, member, field, following):
        """A member's `packed` / `aligned`: in its specifiers (before the first declarator) or its declarator
        (up to the next one)."""
        specifiers, own = self.declarator_attribute_split(member, field, following)
        found = specifiers + own
        if any(name == "packed" for _, name, _ in found):
            self.field_packed.add(var)
        if any(name in _SIZE_ATTRIBUTES for _, name, _ in found):
            _, chain = self.chain(field.get("declarator")) if field.get("declarator") is not None else (None, [])
            self.decl_chain = chain
            self.ctype[var] = self.typed_by_attributes(self.ctype.get(var), specifiers, own,
                                                       len(self.derivs(chain)),
                                                       self.spec_words(member["specifiers"]))
            self.decl_chain = None
        aligns = self.aligned_values(found)
        if aligns:
            if None in aligns:
                self.field_aligns[var] = "?"
            else:
                current = self.field_aligns.get(var)
                if current != "?":
                    self.field_aligns[var] = max([a for a in aligns + [current or 0] if a], default=None)

    def typedef_layout_attrs(self, node, item, following):
        """``aligned`` written in a typedef declaration (its specifiers, or this declarator)."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return
        specifiers, own = self.declarator_attribute_split(decl, item, following)
        found = specifiers + own
        if any(name in _SIZE_ATTRIBUTES for _, name, _ in found):
            info, chain = self.typedef_decl.get(node, (None, []))
            self.decl_chain = chain
            self.typedef_ct[node] = self.typed_by_attributes(
                self.typedef_ct.get(node), found[:len(found) - len(own)], own, len(self.derivs(chain)),
                info["words"] if info else "")
            self.decl_chain = None
        aligns = self.aligned_values(found)
        aligns = [a for a in aligns if a != 0]
        if aligns:
            self.typedef_aligns[node] = None if None in aligns else max(aligns)

    def var_layout_attrs(self, var, info, item, following):
        """``_Alignas`` and ``aligned`` of an object (GNU `__alignof__(object)` reads them)."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return
        aligns = [self.kept_alignment(self.alignment_value(a)) for a in info.get("align") or ()]
        specifiers, own = self.declarator_attribute_split(decl, item, following)
        found = specifiers + own
        if any(name in _SIZE_ATTRIBUTES for _, name, _ in found):
            _, chain = self.chain(item["declarator"]) if item.get("declarator") is not None else (None, [])
            self.decl_chain = chain
            self.ctype[var] = self.typed_by_attributes(self.ctype.get(var), found[:len(found) - len(own)], own,
                                                       len(self.derivs(chain)), info.get("words", ""))
            self.decl_chain = None
        aligns += self.aligned_values(found)
        aligns = [a for a in aligns if a != 0]          # (`_Alignas(0)` has no effect)
        if aligns:
            self.var_aligns[var] = None if None in aligns else max(aligns)

    def param_layout_attrs(self, var, param):
        """``aligned`` of a parameter of a definition (a parameter is a variable: getDeclAlign reads the attribute
        only, which may lower the alignment below its type's — audit9 O)."""
        if param.get("type") == "Identifier" or param.get("declarator") is None:
            return
        first = self.declarator_begin(param["declarator"])
        if first is None:
            return
        found = self.outside_types(self.attributes_in(self.leading_attributes(self.start_of(param)), first),
                                   param["specifiers"])
        end = self.end_of(param)
        if end is not None:
            found += self.attributes_in(first, end)
            at = end                    # (the attributes right after the declarator: the span ends before them)
            while True:
                while at < len(self.source) and self.source[at].isspace():
                    at += 1
                if self.attribute_at(at):
                    found.extend(self.attributes_in(at, at + 1))
                    at = self.attribute_end(at)
                    continue
                break
        aligns = [a for a in self.aligned_values(found) if a != 0]
        if aligns:
            self.var_aligns[var] = None if None in aligns else max(aligns)

    def made_type_errors(self, decl, item, following, info, chain, name_at):
        """The errors typed_by_attributes makes of declarator ``item`` of ``decl``, held where Clang makes them: (those
        of the vector sizes among the specifiers — with the specified type, before the declarator's chunks —, those
        of the vector sizes after the declarator — after its chunks —, those of `mode` — a declaration attribute,
        ProcessDeclAttributes); spec 12.22.22."""
        if not self.check_on or decl is None:
            return [], [], []
        specifiers, own = self.declarator_attribute_split(decl, item, following)
        if not any(name in _SIZE_ATTRIBUTES for _, name, _ in specifiers + own) or specifiers and any(
                offset < self.after_label(decl) for offset, _, _ in specifiers):
            return [], [], []
        derivs, base = self.derivs(chain), info["base"]
        self.decl_chain = chain
        self.about(None)
        held = self.hold(self.typed_by_attributes, (base[0], derivs + base[1]), specifiers, own, len(derivs),
                         info.get("words", ""))
        self.decl_chain = None
        first, last, modes = [], [], []
        for offset, message, node, acting, *kept in held:
            if "vector" not in message and "mode" not in message:       # (of a size, asked for here first: the chunk's)
                first.append((offset, message, node, name_at, *kept))
                continue
            place = modes if " mode" in message or "mode " in message else first if name_at is None or offset < name_at else last
            place.append((offset, message, node, ("specifiers" if place is first else "later", name_at), *kept))
        return first, last, modes

    @staticmethod
    def by_place(attributes, modes):
        """The held errors of the attributes of one declaration, those of `mode` where it is written."""
        for held in modes:
            at = next((i for i, other in enumerate(attributes) if other[0] > held[0]), len(attributes))
            attributes = attributes[:at] + [held] + attributes[at:]
        return attributes

    # -- mode / vector_size: the type a declaration gets (Clang's handleModeAttr, HandleVectorSizeAttr) ----------
    def typed_by_attributes(self, ct, specifiers, own, declarator_derivs, words):
        """The ctype ``vector_size(N)`` and ``mode(M)`` make of the declared type ``ct``, or ``ct``.  A
        ``vector_size`` is a type attribute: in the specifiers (``specifiers``) it makes a vector of the specifier
        type (``typedef __attribute__((vector_size(16))) int *p``: a pointer to a vector), after the declarator
        (``own``) of the declared type (HandleVectorSizeAttr / BuildVectorType: an integer or real floating
        element, a size that is an integer constant, not 0, a multiple of the element's size).  ``mode`` is a
        declaration attribute, of the declared type (Sema::AddModeAttr): an integer mode is the target's integer
        type of that width with the old type's signedness (getIntTypeForBitwidth: `int` + DI is `long` on LP64,
        `unsigned` + QI `unsigned char`); a floating mode the real type of that width (SF float, DF double, XF
        the x87 long double, TF / KF __float128 on x86-64).  ``declarator_derivs``: how many derivations of ``ct``
        its declarator writes; ``words``: the specifier type as written (for Clang's messages)."""
        for offset, name, argument in specifiers:
            if name in _VECTOR_KINDS and argument:
                base = (ct[0], tuple(ct[1][declarator_derivs:])) if ct is not None else None
                found = self.vector_type(base, argument, self.attribute_name_at(offset, name), words,
                                         _VECTOR_KINDS[name])
                if found is not None:
                    ct = (found[0], tuple(ct[1][:declarator_derivs]))
        for offset, name, argument in own:
            if name in _VECTOR_KINDS and argument:
                spelled = self.render(words, self.decl_chain) if getattr(self, "decl_chain", None) is not None \
                    else words
                ct = self.vector_type(ct, argument, self.attribute_name_at(offset, name), spelled,
                                      _VECTOR_KINDS[name]) or ct
        for offset, name, argument in specifiers + own:
            if name == "mode" and argument:
                ct = self.mode_type(ct, argument, self.attribute_name_at(offset, "mode")) or ct
        return ct

    def attribute_name_at(self, offset, name):
        """Where the attribute ``name`` of the ``__attribute__`` written at ``offset`` is (Clang's AttrLoc); in a C23
        list Clang reports at its scope (`gnu::mode(XX)`: at `gnu`)."""
        end = getattr(self, "c23_attribute_ends", {}).get(offset)
        if end is not None:
            found = next((item["at"] for item in c23_gnu_attributes(self.source[offset:end], offset)
                          if item["name"] == name), None)
            return offset if found is None else found
        match = re.compile(r"\b(?:__)?" + name + r"(?:__)?\s*\(").search(self.source, offset)
        return match.start() if match else offset

    def _int_words(self, ct):
        resolved = self.resolve(ct) if ct is not None else None
        if resolved is None or resolved[1] or not isinstance(resolved[0], str):
            return None
        return resolved[0]

    def mode_type(self, ct, written, at):
        """The ctype ``mode(written)`` makes of ``ct`` (Sema::AddModeAttr), or None; Clang's errors at ``at`` (the
        attribute's name): an unknown mode, a mode of the other kind than the type ("type of machine mode does not
        match type of base type"), a type that is not arithmetic, a width the target has no type of
        ("unsupported machine mode")."""
        mode = written.strip()
        if mode.startswith("__") and mode.endswith("__") and len(mode) > 4:
            mode = mode[2:-2]
        ev = self.evaluator
        layout = ev.layout
        target = self.builtin_target()
        pointer_bits = layout["pointer"][0] * 8
        vector = 0
        if len(mode) >= 4 and mode[0] == "V":
            digits = ""
            while len(digits) + 1 < len(mode) and mode[len(digits) + 1].isdigit():
                digits += mode[len(digits) + 1]
            if digits and int(digits) and int(digits) & (int(digits) - 1) == 0:
                vector, mode = int(digits), mode[len(digits) + 1:]
        width, integer, complex_, explicit = 0, True, False, None
        if len(mode) == 2:
            width = {"Q": 8, "H": 16, "S": 32, "D": 64, "X": 96, "T": 128}.get(mode[0], 0)
            if mode[0] == "K":
                explicit, width = "float128", (0 if mode[1] == "I" else 128)
            elif mode[0] == "T":
                explicit = "long double"
            elif mode[0] == "I":
                explicit, width = "ibm128", (0 if mode[1] == "I" else 128)
            if mode[1] == "F":
                integer = False
            elif mode[1] == "C":
                integer, complex_ = False, True
            elif mode[1] != "I":
                width = 0
        elif mode == "word":
            width = 64 if target == "x86" and pointer_bits == 64 else pointer_bits
        elif mode == "byte":
            width = 8
        elif mode == "pointer":
            width = pointer_bits
        elif mode == "unwind_word":
            width = 64 if target == "x86" and pointer_bits == 64 else pointer_bits
        if not width:
            self.type_reject(at, f"unknown machine mode '{written.strip()}'")
            return None
        resolved = self.resolve(ct) if ct is not None else None
        if resolved is None or isinstance(resolved[0], tuple):
            return None                     # (a type Orion does not know)
        words = resolved[0] if not resolved[1] and isinstance(resolved[0], str) else None
        if words is not None and words in getattr(self, "vector_types", {}):
            return None                     # (a vector of another mode: not followed)
        names = words.split() if words is not None else []
        is_int = words is not None and ev.int_type(words) is not None
        is_complex = "_Complex" in names
        is_float = not is_complex and any(w in names for w in ("float", "double", "_Float128", "__float128",
                                                                "_Float16", "__fp16", "__bf16"))
        if resolved[1] or (words is None and not (isinstance(resolved[0], int)
                                                   and self.nodes[resolved[0]].get("category") == "enum")):
            self.type_reject(at, "mode attribute only supported for integer and floating-point types")
            return None
        if words is None:
            return None                     # (an enumeration: its integer type is not followed)
        if (integer and not is_int) or (complex_ and not is_complex) or (not integer and not complex_
                                                                         and not is_float):
            self.type_reject(at, "type of machine mode does not match type of base type")
            return None
        new = None
        if integer:
            signed = ev.int_type(words)[1]
            for bytes_, name in ((layout["char"][0], "char"), (layout["short"][0], "short"),
                                 (layout["int"][0], "int"), (layout["long"][0], "long"),
                                 (layout["long long"][0], "long long")):
                if bytes_ * 8 == width:
                    new = ("signed char" if signed else "unsigned char") if name == "char" else \
                        (name if signed else "unsigned " + name)
                    break
            if new is None and width == 128:
                new = "__int128" if signed else "unsigned __int128"
        else:
            if width == 16:
                new = "__fp16"          # (HF: Clang's HalfTy, on every target)
            elif width == 32:
                new = "float"
            elif width == 64:
                new = "double" if layout["double"][0] == 8 else None
            elif width == 96:
                new = "long double" if target == "x86" else None     # (the x87 80-bit format)
            elif width == 128:
                if explicit == "float128":
                    new = "_Float128" if target == "x86" else None
                elif explicit == "ibm128":
                    new = None
                elif target == "aarch64":
                    new = "long double"     # (IEEE quad long double)
                elif target == "x86":
                    new = "_Float128"       # (hasFloat128Type: TF is __float128)
            if new is not None and complex_:
                new = "_Complex " + new
        if new is None:
            self.type_reject(at, f"unsupported machine mode '{written.strip()}'")
            return None
        if vector:
            element = ev.scalar_layout(new)
            return self.vector_type((new, ()), str(vector * element[0]), at, new) if element else None
        return new, ()

    def neon_checks(self, kind, words, argument, at):
        """Clang's HandleNeonVectorTypeAttr: the target must have NEON (neither x86-64 nor this ARM profile does: only
        AArch64), the length an integer constant, the element a permitted type (isPermittedNeonBaseType) and the vector
        64 or 128 bits wide.  True when an error was reported."""
        name = "neon_vector_type" if kind == "neon" else "neon_polyvector_type"
        if self.builtin_target() != "aarch64":
            where = "'neon', 'mve', 'sve' or 'sme'" if kind == "neon" else "'neon' or 'mve'"
            self.type_reject(at, f"'{name}' attribute is not supported on targets missing {where}; specify an "
                                 f"appropriate -march= or -mcpu=")
            return True
        n = _integer(argument)
        if n is None:
            n = self.size_argument(at)
        if not isinstance(n, int):
            return False
        if kind == "neonpoly":
            allowed = ("unsigned char", "unsigned short", "unsigned long", "unsigned long long")
        else:
            allowed = ("signed char", "unsigned char", "short", "unsigned short", "int", "unsigned int", "long",
                       "unsigned long", "long long", "unsigned long long", "float", "double", "__fp16", "__bf16")
        from .c_checks import _canonical_words
        canonical = _canonical_words(words)
        if (canonical or words) not in allowed:
            self.type_reject(at, f"invalid vector element type '{words}'")
            return True
        element = self.evaluator.scalar_layout(words)
        if element and n * element[0] * 8 not in (64, 128):
            self.type_reject(at, "Neon vector size must be 64 or 128 bits")
            return True
        return False

    def size_argument(self, at):
        """The value of the argument of the vector attribute whose name is at ``at`` (not one made of literals:
        `vector_size(sizeof(float) * 4)`): "error" for one that is no integer constant expression, None if not known."""
        offset = self.attribute_around_name(at)
        if offset is None:
            return None
        item = next((item for item in self.attribute_group(offset) if item["at"] == at), None)
        if item is None or not item["args"] or len(item["args"]) != 1:
            return None
        return self.attribute_ice(item, 0)

    def vector_type(self, ct, argument, at, spelled, kind="gcc"):
        """``vector_size(N)`` of ``ct``: the vector type of N bytes of its elements (``ext_vector_type`` /
        ``neon_vector_type`` / ``neon_polyvector_type``: of N elements), or None (Clang's errors at ``at``)."""
        resolved = self.resolve(ct) if ct is not None else None
        if resolved is None or isinstance(resolved[0], tuple):
            return None                     # (a type Orion does not know)
        ev = self.evaluator
        words = resolved[0] if not resolved[1] and isinstance(resolved[0], str) else None
        names = words.split() if words is not None else []
        arithmetic = words is not None and words not in self.vector_types and ("_Bool" not in names or kind == "ext") \
            and "_Complex" not in names and (ev.int_type(words) is not None or any(
                w in names for w in ("float", "double", "_Float128", "__float128", "_Float16", "__fp16", "__bf16")))
        if not arithmetic:
            # (Clang prints an array type without a space before its `[`: `int[2]`)
            self.type_reject(at, f"invalid vector element type '{spelled.replace(' [', '[', 1)}'")
            return None
        if kind in ("neon", "neonpoly") and self.neon_checks(kind, words, argument, at):
            return None
        n = _integer(argument)
        if n is None:
            name = argument.strip()
            if re.fullmatch(r"[A-Za-z_]\w*", name):
                target = self.lookup(name)
                if target is not None and self.nodes[target].get("role") == "enumerator":
                    n = self.nodes[target].get("value")
                elif target is not None:
                    self.type_reject(at, "vector_size attribute requires an integer constant")
                    return None
        if n is None:
            n = self.size_argument(at)
        if n == "error":
            name = {"gcc": "vector_size", "ext": "ext_vector_type", "neon": "neon_vector_type",
                    "neonpoly": "neon_polyvector_type"}[kind]
            self.type_reject(at, f"{name} attribute requires an integer constant")
            return None
        if n is None:
            return None                     # (an argument Orion does not evaluate)
        if n == 0:
            self.type_reject(at, "zero vector size")
            return None
        element = ev.scalar_layout(words)
        if element is None or not element[0]:
            return None
        if n < 0:
            return None
        if kind != "gcc":
            n *= element[0]                 # (a length in elements)
        elif n % element[0]:
            self.type_reject(at, "vector size not an integral multiple of component size")
            return None
        key = f"__vector_size_{n}_{words.replace(' ', '_')}"
        self.vector_types[key] = (words, n)
        return key, ()

    def vector_layout(self, n):
        """(size, alignment) of a vector of ``n`` bytes (ASTContext::getTypeInfoImpl, VectorType): the alignment
        is the size rounded up to a power of 2 (the size with it), capped by the target's largest vector
        alignment (x86-64 Linux: none; 32-bit ARM: 8 bytes; AArch64: 16)."""
        width = max(8, n * 8)
        align = width
        if align & (align - 1):
            align = 1 << (align - 1).bit_length()
            width = -(-width // align) * align
        cap = {"arm": 64, "aarch64": 128}.get(self.builtin_target())
        if cap and cap < align:
            align = cap
        return width // 8, align // 8

    def declaration_attributes(self, item, following):
        """[(offset, name, argument)] of the attributes of declarator ``item`` of the declaration being read:
        the specifiers' and its own."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return []
        specifiers, own = self.declarator_attribute_split(decl, item, following)
        return specifiers + own

    # -- #pragma pack ----------------------------------------------------------------------------------------
    def pragma_pack_states(self):
        """[(offset, maximum field alignment or 0)] after each `#pragma pack` of the source (Clang's
        PragmaPackStack: pack(N), pack(), pack(push[, id][, N]), pack(pop[, id][, N]))."""
        states = []
        current, stack = 0, []
        for match in re.finditer(r"^[ \t]*#[ \t]*pragma[ \t]+pack[ \t]*\(([^)\n]*)\)", self.source, re.M):
            args = [a.strip() for a in match[1].split(",") if a.strip()]
            if not args:
                current = 0
            elif args[0] == "push":
                stack.append((args[1] if len(args) > 1 and not args[1][:1].isdigit() else None, current))
                number = next((a for a in args[1:] if a[:1].isdigit()), None)
                if number is not None:
                    current = _pack_value(number, current)
            elif args[0] == "pop":
                name = args[1] if len(args) > 1 and not args[1][:1].isdigit() else None
                if name is not None:
                    names = [n for n, _ in stack]
                    if name in names:
                        index = len(names) - 1 - names[::-1].index(name)
                        current = stack[index][1]
                        del stack[index:]
                elif stack:
                    current = stack.pop()[1]
                number = next((a for a in args[1:] if a[:1].isdigit()), None)
                if number is not None:
                    current = _pack_value(number, current)
            elif args[0][:1].isdigit():
                current = _pack_value(args[0], current)
            else:
                continue                # (show, an identifier alone: no change)
            states.append((match.start(), current))
        return states

    def ms_struct_at(self, offset):
        """`#pragma ms_struct on` (`off`, `reset`) is in force at ``offset``."""
        if "ms_struct" not in self.source:
            return False
        state = False
        for match in re.finditer(r"^[ \t]*#[ \t]*pragma[ \t]+ms_struct[ \t]+(on|off|reset)\b", self.source, re.M):
            if match.start() >= (offset or 0):
                break
            state = match[1] == "on"
        return state

    def pack_at(self, offset):
        if not self.pack_states or offset is None:
            return 0
        i = bisect_right([s[0] for s in self.pack_states], offset)
        return self.pack_states[i - 1][1] if i else 0


def _pack_value(text, current):
    value = _integer(text)
    if value is None or value not in (0, 1, 2, 4, 8, 16):
        return current              # (Clang: "expected #pragma pack parameter to be '1', '2', '4', '8', or '16'")
    return value
