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
        self.vector_types = {}          # the base of a vector ctype -> (element type words, size in bytes)
        self.owned_attributes = set()   # offsets of attributes a struct / union / enum took
        self.tag_attribute_groups = {}  # id(specifier) -> (groups before the body, groups after it)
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
        head = [o for o in self.attribute_offsets if start <= o < (brace if brace >= 0 else end)]
        tail = []
        at = end
        while True:
            while at < len(self.source) and self.source[at].isspace():
                at += 1
            i = bisect_right(self.attribute_offsets, at - 1)
            if i < len(self.attribute_offsets) and self.attribute_offsets[i] == at:
                found.extend(self.attributes_in(at, at + 1))
                tail.append(at)
                at = self.attribute_end(at)
                continue
            break
        self.tag_attribute_groups[id(spec)] = (head, tail)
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
        if any(name in ("mode", "vector_size") for _, name, _ in found):
            own = self.attributes_in(field_start, field_end) if field_start is not None and field_end is not None \
                else []
            specifiers = [f for f in found if f not in own]
            _, chain = self.chain(field.get("declarator")) if field.get("declarator") is not None else (None, [])
            self.decl_chain = chain
            self.ctype[var] = self.typed_by_attributes(self.ctype.get(var), specifiers, own,
                                                       len(self.derivs(chain)),
                                                       self.spec_words(member["specifiers"]))
            self.decl_chain = None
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
        own = self.attributes_in(self.start_of(item), end)
        found += own
        if any(name in ("mode", "vector_size") for _, name, _ in found):
            info, chain = self.typedef_decl.get(node, (None, []))
            self.decl_chain = chain
            self.typedef_ct[node] = self.typed_by_attributes(
                self.typedef_ct.get(node), found[:len(found) - len(own)], own, len(self.derivs(chain)),
                info["words"] if info else "")
            self.decl_chain = None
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
        own = self.attributes_in(self.start_of(item), end)
        found += own
        if any(name in ("mode", "vector_size") for _, name, _ in found):
            _, chain = self.chain(item["declarator"]) if item.get("declarator") is not None else (None, [])
            self.decl_chain = chain
            self.ctype[var] = self.typed_by_attributes(self.ctype.get(var), found[:len(found) - len(own)], own,
                                                       len(self.derivs(chain)), info.get("words", ""))
            self.decl_chain = None
        aligns += [self.aligned_value(argument) for _, name, argument in found if name == "aligned"]
        if aligns:
            self.var_aligns[var] = None if None in aligns else max(a for a in aligns) or None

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
            if name == "vector_size" and argument:
                base = (ct[0], tuple(ct[1][declarator_derivs:])) if ct is not None else None
                found = self.vector_type(base, argument, self.attribute_name_at(offset, "vector_size"), words)
                if found is not None:
                    ct = (found[0], tuple(ct[1][:declarator_derivs]))
        for offset, name, argument in own:
            if name == "vector_size" and argument:
                spelled = self.render(words, self.decl_chain) if getattr(self, "decl_chain", None) is not None \
                    else words
                ct = self.vector_type(ct, argument, self.attribute_name_at(offset, "vector_size"), spelled) or ct
        for offset, name, argument in specifiers + own:
            if name == "mode" and argument:
                ct = self.mode_type(ct, argument, self.attribute_name_at(offset, "mode")) or ct
        return ct

    def attribute_name_at(self, offset, name):
        """Where the attribute ``name`` of the ``__attribute__`` written at ``offset`` is (Clang's AttrLoc)."""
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
        is_float = not is_complex and any(w in names for w in ("float", "double", "_Float128", "__float128"))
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
            if width == 32:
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

    def vector_type(self, ct, argument, at, spelled):
        """``vector_size(N)`` of ``ct``: the vector type of N bytes of its elements, or None (Clang's errors at
        ``at``)."""
        resolved = self.resolve(ct) if ct is not None else None
        if resolved is None or isinstance(resolved[0], tuple):
            return None                     # (a type Orion does not know)
        ev = self.evaluator
        words = resolved[0] if not resolved[1] and isinstance(resolved[0], str) else None
        names = words.split() if words is not None else []
        arithmetic = words is not None and words not in self.vector_types and "_Bool" not in names \
            and "_Complex" not in names and (ev.int_type(words) is not None or any(
                w in names for w in ("float", "double", "_Float128", "__float128")))
        if not arithmetic:
            self.type_reject(at, f"invalid vector element type '{spelled}'")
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
            return None                     # (an argument Orion does not evaluate)
        if n == 0:
            self.type_reject(at, "zero vector size")
            return None
        element = ev.scalar_layout(words)
        if element is None or not element[0]:
            return None
        if n < 0:
            return None
        if n % element[0]:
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
