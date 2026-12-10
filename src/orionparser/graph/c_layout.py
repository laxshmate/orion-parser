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
import os
import re


def attribute_list(spelling):
    """[(name, argument text or None)] of ``__attribute__((a, b(x)))``; names without their ``__`` wrapping."""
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
        self.owned_attributes = set()   # offsets of attributes a struct / union / enum took
        items = []
        for item in (getattr(unit, "ast", None) or {}).get("systemHeaderExtensions") or ():
            spelling = item.get("spelling", "")
            if spelling.startswith("__attribute"):
                items.append((item["offset"], spelling))
        items.sort()
        self.attribute_items = items
        self.attribute_offsets = [offset for offset, _ in items]
        self.pack_states = self.pragma_pack_states()

    # -- reading the attributes ------------------------------------------------------------------------------
    def attributes_in(self, start, end):
        """[(offset, name, argument)] of the attributes written in [start, end) not owned by a nested type."""
        if start is None or end is None:
            return []
        out = []
        for i in range(bisect_right(self.attribute_offsets, start - 1), len(self.attribute_items)):
            offset, spelling = self.attribute_items[i]
            if offset >= end:
                break
            if offset not in self.owned_attributes:
                out.extend((offset, name, argument) for name, argument in attribute_list(spelling))
        return out

    def attribute_end(self, offset):
        """The offset just after the attribute written at ``offset`` (its parentheses balanced)."""
        source = self.source
        at = source.find("(", offset)
        depth = 0
        while 0 <= at < len(source):
            if source[at] == "(":
                depth += 1
            elif source[at] == ")":
                depth -= 1
                if depth == 0:
                    return at + 1
            at += 1
        return offset + 1

    def outside_types(self, found, specifiers):
        """``found`` without the attributes written inside a struct / union / enum body of ``specifiers``."""
        spans = [(self.start_of(spec), self.end_of(spec)) for spec in specifiers or ()
                 if isinstance(spec, dict) and spec.get("members") is not None]
        return [f for f in found if not any(a is not None and b is not None and a <= f[0] < b for a, b in spans)]

    def leading_attributes(self, offset):
        """``offset`` moved back over the attributes written right before it (the lexer dropped them, so a
        declaration's span starts after them)."""
        while offset is not None:
            at = offset
            while at > 0 and self.source[at - 1].isspace():
                at -= 1
            i = bisect_right(self.attribute_offsets, at - 1) - 1
            if i >= 0 and self.attribute_end(self.attribute_offsets[i]) == at:
                offset = self.attribute_offsets[i]
                continue
            break
        return offset

    def default_aligned(self):
        """``aligned`` without an argument: the target's largest alignment (Clang's
        getDefaultAlignForAttributeAligned: 16 on x86-64 and AArch64, 8 on 32-bit ARM)."""
        target = (os.environ.get("ORION_CLANG_TARGET") or "x86_64").lower()
        return 8 if target.startswith(("arm", "thumb")) and not target.startswith("arm64") else 16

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
        found = self.attributes_in(start, brace if brace >= 0 else end)
        at = end
        while True:
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            i = bisect_right(self.attribute_offsets, at - 1)
            if i < len(self.attribute_offsets) and self.attribute_offsets[i] == at:
                found.extend(self.attributes_in(at, at + 1))
                at = self.attribute_end(at)
                continue
            break
        for offset, _, _ in found:
            self.owned_attributes.add(offset)
        packed = any(name == "packed" for _, name, _ in found)
        aligns = [self.aligned_value(argument) for _, name, argument in found if name == "aligned"]
        aligned = None if None in aligns else max(aligns, default=None)
        attrs = {"packed": packed, "aligned": aligned, "aligned_unknown": None in aligns,
                 "pack": self.pack_at(brace if brace >= 0 else start)}
        self.record_attrs[node] = attrs

    def member_layout_attrs(self, var, member, field, following):
        """A member's `packed` / `aligned`: in its specifiers (before the first declarator) or its declarator
        (up to the next one)."""
        first = member["members"][0] if member.get("members") else None
        start = self.leading_attributes(self.start_of(member))
        first_at = self.start_of(first) if first is not None else None
        found = self.outside_types(self.attributes_in(start, first_at), member["specifiers"]) \
             if first_at is not None else []
        field_start = self.start_of(field)
        field_end = self.start_of(following) if following is not None else self.end_of(member)
        if field_start is not None and field_end is not None:
            found += self.attributes_in(field_start, field_end)
        if any(name == "packed" for _, name, _ in found):
            self.field_packed.add(var)
        aligns = [self.aligned_value(argument) for _, name, argument in found if name == "aligned"]
        if aligns:
            if None in aligns:
                self.field_aligns[var] = "?"
            else:
                current = self.field_aligns.get(var)
                if current != "?":
                    self.field_aligns[var] = max([a for a in aligns + [current or 0] if a]) or None

    def typedef_layout_attrs(self, node, item, following):
        """``aligned`` written in a typedef declaration (its specifiers, or this declarator)."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return
        first = decl["declarators"][0] if decl.get("declarators") else None
        found = self.outside_types(self.attributes_in(self.leading_attributes(self.start_of(decl)),
                                                      self.start_of(first)), decl["specifiers"]) \
             if first is not None else []
        end = self.start_of(following) if following is not None else self.end_of(decl)
        found += self.attributes_in(self.start_of(item), end)
        aligns = [self.aligned_value(argument) for _, name, argument in found if name == "aligned"]
        if aligns:
            self.typedef_aligns[node] = None if None in aligns else max(aligns)

    def var_layout_attrs(self, var, info, item, following):
        """``_Alignas`` and ``aligned`` of an object (GNU `__alignof__(object)` reads them)."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return
        aligns = [self.alignment_value(a) for a in info.get("align") or ()]
        first = decl["declarators"][0] if decl.get("declarators") else None
        found = self.outside_types(self.attributes_in(self.leading_attributes(self.start_of(decl)),
                                                      self.start_of(first)), decl["specifiers"]) \
             if first is not None else []
        end = self.start_of(following) if following is not None else self.end_of(decl)
        found += self.attributes_in(self.start_of(item), end)
        aligns += [self.aligned_value(argument) for _, name, argument in found if name == "aligned"]
        if aligns:
            self.var_aligns[var] = None if None in aligns else max(a for a in aligns) or None

    def declaration_attributes(self, item, following):
        """[(offset, name, argument)] of the attributes of declarator ``item`` of the declaration being read:
        the specifiers' and its own."""
        decl = getattr(self, "cur_decl", None)
        if decl is None:
            return []
        first = decl["declarators"][0] if decl.get("declarators") else None
        found = self.outside_types(self.attributes_in(self.leading_attributes(self.start_of(decl)),
                                                      self.start_of(first)), decl["specifiers"]) \
             if first is not None else []
        end = self.start_of(following) if following is not None else self.end_of(decl)
        return found + self.attributes_in(self.start_of(item), end)

    def check_cleanup_attribute(self, item, following):
        """``cleanup(f)``: ``f`` must name a function (Clang's handleCleanupAttr: "use of undeclared identifier",
        "'cleanup' argument 'x' is not a function"), at the argument."""
        if not self.check_on:
            return
        for offset, name, argument in self.declaration_attributes(item, following):
            if name != "cleanup" or argument is None:
                continue
            word = argument.strip()
            match = re.compile(r"\b(?:__)?cleanup(?:__)?\s*\(\s*").search(self.source, offset,
                                                                         self.attribute_end(offset))
            at = match.end() if match else offset
            if not re.fullmatch(r"[A-Za-z_]\w*", word):
                continue
            target = self.lookup(word)
            self.about(None)
            if target is None:
                self.reject(at, f"use of undeclared identifier '{word}'")
            elif self.nodes[target].get("kind") != "Func":
                self.reject(at, f"'cleanup' argument '{word}' is not a function")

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
