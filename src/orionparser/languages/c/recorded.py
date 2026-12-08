"""Origin of AST nodes from the records of the built-in preprocessor (spec §4, ``provenance: "recorded"``).

With ``orion-cpp`` the preprocessor reports, for every output token, where its characters are spelled
and the chain of macro expansions it went through (outermost first); for every file its conditionals
(evaluated, with the branch taken), its ``#include`` directives and the macro definitions in order.
:class:`Recorded` turns those records into what the graph needs, without the inference the external
preprocessors require (source_map.py keeps that for them and for ``.i`` input):

* the token range of a node: its first and last output token (the parser's offsets are offsets in the
  preprocessed text, and ``Result.offsets`` gives each token's offset there);
* ``file``/``line``/``col``: where the node is *seen* in the source — the name of the outermost macro
  invocation for a token produced by macro expansion (including a token written in a macro argument,
  as Clang's expansion location), the token itself otherwise;
* ``spelling_*``: where its first token is spelled (inside a ``#define`` or in an argument; a token made by
  ``##`` has the file ``<scratch space>`` and the place of its left operand);
* ``macro_stack`` / ``macro_calls``: the expansion chain of the first token (outermost first, with the place of
  each invocation); ``from_arg``: the last substitution that placed the first token was an argument
  substitution (Clang's ``isMacroArgExpansion``);
* ``src_text``: when the node's tokens are one contiguous stretch of the source (each next token right
  after the previous one, only white space and comments between, none of them produced by a macro
  body) that stretch, ``exact``; otherwise the source from the start of the outermost invocation (or
  the first token) to the end of the outermost invocation (or the last token), not exact;
* ``variants`` / inactive regions / includes / macros: from the conditionals, include and macro records.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
import os

from .cpp.tokens import PASTED, SYNTH, VIA_ARG

TEXT_LIMIT = 120


def _clip(text):
    text = " ".join(text.split())
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT - 1] + "…"


class Recorded:
    """Records of one preprocessing run, keyed the way the CUnit names files."""

    def __init__(self, result, tool, key_of_name):
        self.result = result
        self.tool = tool
        self.tokens = result.tokens
        self.offsets = result.offsets
        self._key_of_name = key_of_name          # name as the line markers print it -> CUnit file key
        self._keys = {}
        self._system = {}
        sysroot = tool.profile.sysroot
        self._sysroot = os.path.normcase(os.path.abspath(sysroot)) if sysroot else None
        self._sysroot_raw = os.path.abspath(sysroot) if sysroot else None
        self._ok = None
        self._breaks = None
        self._originals = None
        self._branches = None
        self._variant_cache = {}

    # -- files --------------------------------------------------------------------------------------
    def name_of_host(self, host):
        """The name line markers give a host path (sysroot files as /usr/include/..., others as is)."""
        if host is None or host.startswith("<"):
            return host
        if self._sysroot is not None:
            norm = os.path.normcase(host)
            if norm.startswith(self._sysroot + os.sep):
                return "/" + host[len(self._sysroot_raw) + 1:].replace("\\", "/")
        return host

    def key_of_host(self, host):
        found = self._keys.get(host)
        if found is None:
            name = self.name_of_host(host)
            found = self._keys[host] = name if name is None or name.startswith("<") else self._key_of_name(name)
        return found

    def key(self, ref):
        return self.key_of_host(ref.path) if ref is not None else None

    def is_system(self, ref):
        return ref is not None and ref.sysp > 0

    # -- token ranges -------------------------------------------------------------------------------------
    def first_at(self, start):
        """Index of the first token at or after offset ``start``."""
        return bisect_left(self.offsets, start)

    def last_before(self, end):
        """Index of the last token starting before offset ``end``."""
        return bisect_right(self.offsets, end - 1) - 1

    @staticmethod
    def visible_start(token):
        if token.expansion:
            e = token.expansion[0]
            return e.call_ref, e.call_line, e.call_col
        return token.ref, token.line, token.col

    @staticmethod
    def visible_end(token):
        if token.expansion:
            return token.expansion[0].end
        return token.ref, token.line, token.col + len(token.text) - 1

    # -- contiguity -------------------------------------------------------------------------------------------
    def _prepare(self, originals):
        """For every token: is it spelled in a readable user file, as is (``ok``); and between every two
        consecutive tokens: are they not one contiguous stretch of that file (``breaks``, prefix sums)."""
        self._originals = originals
        tokens = self.tokens
        n = len(tokens)
        ok = bytearray(n)
        where = [None] * n
        for i, t in enumerate(tokens):
            if t.ref is None or t.ref.sysp > 0 or t.flags & (PASTED | SYNTH) or                     any(not e.from_arg for e in t.expansion):
                continue
            key = self.key(t.ref)
            code = originals(key)
            if code is None or not 1 <= t.line <= len(code):
                continue
            line = code[t.line - 1]
            if line[t.col - 1:t.col - 1 + len(t.text)] != t.text:
                continue
            ok[i] = 1
            where[i] = (key, t.line, t.col, t.col - 1 + len(t.text))
        prefix = [0] * (n + 1)
        running = 0
        for i in range(n):
            if i + 1 < n:
                running += not (ok[i] and ok[i + 1] and self._adjacent(where[i], where[i + 1]))
            prefix[i + 1] = running
        self._ok = ok
        self._breaks = prefix

    def _adjacent(self, a, b):
        key, line, _, end = a
        key2, line2, col2, _ = b
        if key != key2 or (line2, col2) <= (line, end):
            return False
        code = self._originals(key)
        if line == line2:
            return not code[line - 1][end:col2 - 1].strip()
        if code[line - 1][end:].strip() or code[line2 - 1][:col2 - 1].strip():
            return False
        return all(not code[n - 1].strip() for n in range(line + 1, line2))

    def exact(self, i0, i1):
        return bool(self._ok[i0]) and self._breaks[i1] - self._breaks[i0] == 0

    # -- what a node gets -----------------------------------------------------------------------------------------
    def describe(self, i0, i1, originals):
        """(file, line, col, end_line, system, macro_stack, src_text, exact, extra) of the tokens i0..i1."""
        if self._ok is None:
            self._prepare(originals)
        first = self.tokens[i0]
        last = self.tokens[i1]
        ref, line, col = self.visible_start(first)
        line, col = self.lexer_place(self.key(ref), line, col)
        end_ref, end_line, end_col = self.visible_end(last)
        file = self.key(ref)
        system = self.is_system(ref)
        chain = first.expansion
        stack = [e.macro for e in chain]
        # a token made by ##, # or a built-in macro (__LINE__ …) is spelled nowhere: "<scratch space>" (as Clang)
        spelled_file = "<scratch space>" if first.flags & (PASTED | SYNTH) else self.key(first.ref)
        if first.flags & (PASTED | SYNTH):
            spelling_line, spelling_col = first.line, first.col
        else:
            spelling_line, spelling_col = self.lexer_place(self.key(first.ref), first.line, first.col)
        extra = {"spelling_file": spelled_file, "spelling_line": spelling_line, "spelling_col": spelling_col,
                 "macro_stack": stack,
                 "macro_calls": [[self.key(e.call_ref), e.call_line, e.call_col] for e in chain],
                 # reached the output as a macro argument (the innermost expansion; Clang's isMacroArgExpansion)
                 "from_arg": bool(first.flags & VIA_ARG), "provenance": "recorded"}
        src_text, exact = None, False
        if not system:
            if self.exact(i0, i1):
                code = originals(self.key(first.ref))
                s_line, s_col = first.line, first.col
                e_line, e_col = last.line, last.col + len(last.text) - 1
                src_text = self._slice(code, s_line, s_col, e_line, e_col)
                exact = src_text is not None
            elif self.key(end_ref) == file:
                src_text = self._slice(originals(file), line, col, end_line, end_col, self.skipped_lines(file))
        visible_end_line = end_line if self.key(end_ref) == file else line
        return file, line, col, max(line, visible_end_line), system, stack, src_text, exact, extra

    def lexer_place(self, key, line, col):
        """Where a token starts for Clang's lexer: a token whose first character comes right after a line
        splice (backslash-newline, with no whitespace after it) starts at that backslash — the lexer is at
        the backslash when it begins the token (several splices in a row: the first backslash).  GNU cpp
        gives the character itself; Clang's place is the one the graph reports (line/col and spelling)."""
        if col != 1 or line <= 1 or key is None:
            return line, col
        cache = self.__dict__.setdefault("_lexer_places", {})
        found = cache.get((key, line))
        if found is None:
            code = self._originals(key) if self._originals is not None else None
            found = (line, col)
            at = line
            while code is not None and at > 1 and at - 1 <= len(code):
                previous = code[at - 2].rstrip(" " + chr(9) + chr(12) + chr(11))
                if not previous.endswith("\\"):
                    break
                found = (at - 1, len(previous))
                if len(previous) != 1:
                    break
                at -= 1
            cache[(key, line)] = found
        return found

    def skipped_lines(self, file):
        """Lines of the file in branches no inclusion took (they are not part of any node's text)."""
        cache = self.__dict__.setdefault("_skipped", {})
        if file not in cache:
            cache[file] = {n for region in self.inactive_regions(file)
                           for n in range(region["start_line"], region["end_line"] + 1)}
        return cache[file]

    @staticmethod
    def _slice(code, line, col, end_line, end_col, skipped=frozenset()):
        if code is None or not (1 <= line <= end_line <= len(code)):
            return None
        if line == end_line:
            if end_col < col:
                return None
            return _clip(code[line - 1][col - 1:end_col])
        parts = [code[line - 1][col - 1:]]
        parts += [code[n - 1] for n in range(line + 1, end_line)
                  if not code[n - 1].lstrip().startswith("#") and n not in skipped]
        parts.append(code[end_line - 1][:end_col])
        return _clip(" ".join(parts))

    # -- conditionals ----------------------------------------------------------------------------------------
    def _walk(self):
        stack = list(self.result.conditionals)
        while stack:
            group = stack.pop()
            yield group
            for branch in group.branches:
                stack.extend(branch.children)

    def _index_branches(self):
        branches = defaultdict(set)
        groups = defaultdict(dict)
        for group in self._walk():
            key = self.key_of_host(group.file)
            if key is None or key.startswith("<"):
                continue
            record = groups[key].setdefault(group.start_line, {"group": group, "taken": [False] * len(group.branches),
                                                                "active": False})
            record["active"] = record["active"] or group.active
            for index, branch in enumerate(group.branches):
                if branch.end_line is None:
                    # an #if that is never closed (tolerant preprocessing): its branch runs to the end of the file
                    if group.end_line is None and index == len(group.branches) - 1:
                        branches[key].add((branch.start_line, 1 << 30, branch.normalized))
                    continue
                branches[key].add((branch.start_line, branch.end_line, branch.normalized))
                if branch.taken and group.active:
                    record["taken"][index] = True
        self._branches = {key: sorted(found) for key, found in branches.items()}
        self._groups = groups

    def variants_at(self, file, line, system=False):
        if system:
            return []
        cache_key = (file, line)
        found = self._variant_cache.get(cache_key)
        if found is None:
            if self._branches is None:
                self._index_branches()
            found = [cond for start, end, cond in self._branches.get(file, ()) if start < line < end]
            self._variant_cache[cache_key] = found
        return list(found)

    def inactive_regions(self, file):
        """Branches of the file's conditionals that no inclusion of it took (outermost only)."""
        if self._branches is None:
            self._index_branches()
        regions = []
        for record in self._groups.get(file, {}).values():
            if not record["active"]:
                continue
            group = record["group"]
            for branch, taken in zip(group.branches, record["taken"]):
                if not taken and branch.end_line is not None and branch.start_line + 1 <= branch.end_line - 1:
                    regions.append({"start_line": branch.start_line + 1, "end_line": branch.end_line - 1,
                                    "condition": branch.normalized})
        regions.sort(key=lambda r: (r["start_line"], -r["end_line"]))
        outermost = []
        for region in regions:
            if outermost and region["end_line"] <= outermost[-1]["end_line"]:
                continue
            outermost.append(region)
        return outermost

    # -- includes and macros -------------------------------------------------------------------------------------
    def includes(self):
        """{file key: [(line, included file key)]} of every #include that found its file."""
        found = defaultdict(list)
        for include in self.result.includes:
            if include.resolved is None or include.file is None or include.file.startswith("<"):
                continue
            found[self.key_of_host(include.file)].append((include.line, self.key_of_host(include.resolved)))
        return found

    def include_details(self):
        """{file key: {(line, included file key): {header, angled, skipped, directive, col}}}: the operand
        searched for, whether it was ``<...>``, whether the guard / #pragma once kept it from being entered."""
        found = defaultdict(dict)
        for include in self.result.includes:
            if include.resolved is None or include.file is None or include.file.startswith("<"):
                continue
            key = (include.line, self.key_of_host(include.resolved))
            places = found[self.key_of_host(include.file)]
            if key in places:           # a header read again (included from several places): entered if once was
                places[key]["skipped"] = places[key]["skipped"] and bool(include.skipped_by_guard)
                continue
            places[key] = {"header": include.header or include.spelling, "angled": bool(include.system),
                           "skipped": bool(include.skipped_by_guard), "directive": include.kind, "col": include.col}
        return found

    def macros(self, make):
        """Source-map MacroDef records (``make``) of every definition in order, with #undef / redefinition."""
        out = []
        for m in self.result.macros:
            if m.builtin is not None:
                continue
            body = ""
            for index, t in enumerate(m.body_tokens):
                body += (" " if index and t.prev_white else "") + t.text
            file = m.file if m.file and m.file.startswith("<") else self.key_of_host(m.file)
            definition = make(name=m.name, params=list(m.params) if m.params is not None else None, body=body,
                              function_like=m.function_like, file=file, line=m.line)
            definition.col = m.col
            definition.variadic = bool(m.variadic)
            definition.undef_at = [self.key_of_host(m.undef_at[0]) if not str(m.undef_at[0]).startswith("<")
                                   else m.undef_at[0], m.undef_at[1]] if m.undef_at else None
            redefined = getattr(m, "redefined_at", None)
            definition.redefined_at = [self.key_of_host(redefined[0]), redefined[1]] \
                if redefined and not str(redefined[0]).startswith("<") else None
            out.append(definition)
        return out

    def dependencies(self):
        """Every file read (host path) and the places a header was searched before it was found."""
        return [f.path for f in self.result.files]
