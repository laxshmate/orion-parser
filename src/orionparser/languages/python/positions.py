"""Positioned parse of Python source (docs/specs/python-property-graph-spec.md §1-4).

``parse_with_positions(source)`` returns the *same* AST as
``parser.parse_source(run_pipeline(source)[0])`` plus a position table kept
outside the AST:

    positions[id(node)] = (start, end)   offsets into the preprocessed text
                                         (end exclusive), for every dict the
                                         grammar actions reduce
    origin(offset) -> (line, col)        the original line (1-based) and the
                                         1-based character column of a
                                         preprocessed offset

The AST dicts are not touched: the parse runs on a dedicated parser instance
whose production actions are wrapped (the shared singleton is not changed),
and token values handed to the actions are plain ``str``.  ``alive`` keeps
every positioned dict referenced so that ``id()`` values stay unique.

The preprocessing stages (BOM, CRLF, encoding line, backslash merge, comment
stripping) are replayed with an origin index per character, so that a token
after a backslash continuation or a form feed maps back to the line CPython
reports.  The replay is checked against ``run_pipeline``; if they ever differ,
``PositionMapError`` is raised (never a silent wrong position).
"""
from __future__ import annotations

from bisect import bisect_right
import re

import ply.yacc as yacc

from orionparser.languages.python.lexer import PythonLexer
from orionparser.languages.python.preprocess import run_pipeline
from orionparser.languages.python.preprocess.extract_comments import extract_comments
from orionparser.languages.python.preprocess.merge_backslash_lines import comment_start

_ENCODING_RE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", re.ASCII)
_LINE_BREAKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"   # str.splitlines boundaries
_NO_SPAN = frozenset(("NEWLINE", "INDENT", "DEDENT", "ENDMARKER"))


class PositionMapError(Exception):
    """The replayed preprocessing differs from ``run_pipeline`` (should not happen)."""


class _PosStr(str):
    """A token value that remembers its span in the preprocessed text."""

    __slots__ = ("span",)


# -- preprocessing replay with origins ---------------------------------------------------
def _split_keep(text, origins, sep_positions):
    """Split ``text`` at the given separator positions; returns [(segment, origins)]."""
    pieces = []
    start = 0
    for pos in sep_positions:
        pieces.append((text[start:pos], origins[start:pos], pos))
        start = pos + 1
    pieces.append((text[start:], origins[start:], None))
    return pieces


def _replay(source):
    """(preprocessed text, origin index into ``source`` per character)."""
    text = source
    origins = list(range(len(source)))
    # remove_bom
    if text.startswith("﻿"):
        text, origins = text[1:], origins[1:]
    # normalize_lines: CRLF -> LF, CR -> LF, trailing LF
    if "\r" in text:
        out, outo = [], []
        i = 0
        n = len(text)
        while i < n:
            c = text[i]
            if c == "\r":
                if i + 1 < n and text[i + 1] == "\n":
                    out.append("\n")
                    outo.append(origins[i])
                    i += 2
                    continue
                out.append("\n")
                outo.append(origins[i])
                i += 1
                continue
            out.append(c)
            outo.append(origins[i])
            i += 1
        text, origins = "".join(out), outo
    if text and not text.endswith("\n"):
        text = text + "\n"
        origins = origins + [len(source)]
    # remove_encoding_declaration: lines = split("\n", 2); blank matching lines among the first two
    seps = [i for i, c in enumerate(text) if c == "\n"][:2]
    pieces = _split_keep(text, origins, seps)
    changed = False
    for k in range(min(2, len(pieces))):
        if _ENCODING_RE.match(pieces[k][0]):
            pieces[k] = ("", [], pieces[k][2])
            changed = True
    if changed:
        new_text, new_orig = [], []
        for seg, orig, sep in pieces:
            new_text.append(seg)
            new_orig.extend(orig)
            if sep is not None:
                new_text.append("\n")
                new_orig.append(origins[sep])
        text, origins = "".join(new_text), new_orig
    # merge_backslash_lines: splitlines() then join with "\n" (+ "\n")
    lines = []          # (line text, origins, origin of the separator after it)
    pos = 0
    for piece in text.splitlines(keepends=True):
        # splitlines removes exactly one line boundary (\r\n counts as one; none here after normalize)
        cut = len(piece)
        if piece and piece[-1] in _LINE_BREAKS:
            cut = len(piece) - 1
        body = piece[:cut]
        sep_origin = origins[pos + cut] if cut < len(piece) else None
        lines.append((body, origins[pos:pos + cut], sep_origin))
        pos += len(piece)
    merged = []
    buffer, buffer_o = "", []
    merging = False
    in_triple = None
    for body, orig, sep_origin in lines:
        stripped = body.rstrip()
        comment, in_triple = comment_start(body, in_triple)
        if stripped.endswith("\\") and comment is None:
            merging = True
            buffer += stripped[:-1]
            buffer_o += orig[:len(stripped) - 1]
        elif merging:
            merged.append((buffer + body, buffer_o + orig, sep_origin))
            buffer, buffer_o, merging = "", [], False
        else:
            merged.append((body, orig, sep_origin))
    if merging:
        merged.append((buffer, buffer_o, None))
    if merged:
        out, outo = [], []
        last = len(source)
        for body, orig, sep_origin in merged:
            out.append(body)
            outo.extend(orig)
            out.append("\n")
            outo.append(sep_origin if sep_origin is not None else (orig[-1] + 1 if orig else last))
        # "\n".join(merged) + "\n": the separators between lines and one at the end
        text, origins = "".join(out), outo
    else:
        text, origins = "", []
    # extract_comments: every output line is a prefix of the input line
    cleaned, _comments = extract_comments(text)
    in_lines = text.split("\n")
    out_lines = cleaned.split("\n")
    if len(in_lines) != len(out_lines):
        raise PositionMapError("comment stripping changed the number of lines")
    final_o = []
    pos = 0
    for k, (src_line, out_line) in enumerate(zip(in_lines, out_lines)):
        if not src_line.startswith(out_line):
            raise PositionMapError(f"comment stripping is not a prefix on line {k + 1}")
        final_o.extend(origins[pos:pos + len(out_line)])
        pos += len(src_line)
        if k < len(in_lines) - 1:
            final_o.append(origins[pos])
            pos += 1
    return cleaned, final_o


class PositionMap:
    """Offsets of the preprocessed text -> (line, col) of the original source."""

    def __init__(self, source):
        self.source = source
        self.text, self.origins = _replay(source)
        expected = run_pipeline(source)[0]
        if expected != self.text:
            raise PositionMapError("replayed preprocessing differs from run_pipeline")
        starts = [0]
        i = 0
        n = len(source)
        while i < n:
            c = source[i]
            if c == "\r":
                if i + 1 < n and source[i + 1] == "\n":
                    i += 1
                starts.append(i + 1)
            elif c == "\n":
                starts.append(i + 1)
            i += 1
        self.line_starts = starts

    def original(self, index):
        """Original source index -> (line, col), both 1-based (col counts characters)."""
        line = bisect_right(self.line_starts, index)
        col = index - self.line_starts[line - 1] + 1
        if self.source.startswith("﻿") and line == 1:
            col -= 1
        return line, col

    def origin(self, offset):
        """Preprocessed offset -> (line, col) in the original source."""
        if not self.origins:
            return 1, 1
        if offset >= len(self.origins):
            offset = len(self.origins) - 1
        if offset < 0:
            offset = 0
        return self.original(self.origins[offset])

    def span(self, start, end):
        """(line, col, end_line, end_col): end_col is the 1-based column of the last character."""
        line, col = self.origin(start)
        end_line, end_col = self.origin(max(start, end - 1))
        return line, col, end_line, end_col


# -- positioned lexer -----------------------------------------------------------------------
class _PositionedLexer(PythonLexer):
    """The same token stream as PythonLexer; values are _PosStr carrying their span."""

    def _collect_raw_tokens(self, source):
        self.lexer.input(source)
        self.lexer.lineno = 1
        tokens = []
        for tok in self.lexer:
            value = _PosStr(tok.value)
            value.span = (tok.lexpos, tok.lexpos + len(tok.value))
            tokens.append({"type": tok.type, "value": value, "line": tok.lineno})
        return tokens

    @staticmethod
    def _merge_adjacent_strings(tokens):
        merged = PythonLexer._merge_adjacent_strings(tokens)
        # Re-attach spans: each output STRING made from a run of input STRING tokens spans the run.
        out_index = 0
        i = 0
        n = len(tokens)
        while i < n:
            tok = tokens[i]
            if tok["type"] == "STRING":
                j = i
                while j + 1 < n and tokens[j + 1]["type"] == "STRING":
                    j += 1
                if j > i:
                    out = merged[out_index]
                    value = _PosStr(out["value"])
                    first = getattr(tokens[i]["value"], "span", None)
                    last = getattr(tokens[j]["value"], "span", None)
                    if first is not None and last is not None:
                        value.span = (first[0], last[1])
                    merged[out_index] = {"type": "STRING", "value": value, "line": out["line"]}
                i = j + 1
            else:
                i += 1
            out_index += 1
        return merged


class _Adapter:
    def __init__(self, tokens):
        self._tokens = tokens
        self._pos = 0

    def token(self):
        if self._pos >= len(self._tokens):
            return None
        tok_dict = self._tokens[self._pos]
        self._pos += 1
        tok = yacc.YaccSymbol()
        tok.type = tok_dict["type"]
        value = tok_dict["value"]
        span = getattr(value, "span", None)
        tok.value = str(value) if isinstance(value, str) else value
        tok.lineno = tok_dict.get("line", 0)
        tok.lexpos = span[0] if span is not None else 0
        if span is not None and tok.type not in _NO_SPAN:
            tok.span = span
        return tok


# -- positioned parser -----------------------------------------------------------------------
def _sub_dicts(value, depth=0):
    """Dicts directly inside a reduced value (one level into lists / dict fields)."""
    if depth > 2:
        return
    if isinstance(value, dict):
        for item in value.values():
            if isinstance(item, dict):
                yield item
            elif isinstance(item, list):
                for element in item:
                    if isinstance(element, dict):
                        yield element
                    elif isinstance(element, tuple):
                        for part in element:
                            if isinstance(part, dict):
                                yield part
    elif isinstance(value, list):
        for element in value:
            if isinstance(element, dict):
                yield element


class _Recorder:
    def __init__(self):
        self.positions = {}
        self.alive = []

    def record(self, value, start, end):
        key = id(value)
        known = self.positions.get(key)
        if known is None:
            self.positions[key] = (start, end)
            self.alive.append(value)
        elif known[0] == start and end > known[1]:
            self.positions[key] = (start, end)

    def cover(self, value, depth=0):
        """Span of an unrecorded dict built inside an action: the union of its children."""
        if depth > 40:
            return None
        known = self.positions.get(id(value))
        if known is not None:
            return known
        lo = hi = None
        children = value.values() if isinstance(value, dict) else value
        for item in children:
            parts = item if isinstance(item, (list, tuple)) else (item,)
            for part in parts:
                if isinstance(part, (dict, list)):
                    span = self.cover(part, depth + 1)
                    if span is not None:
                        lo = span[0] if lo is None else min(lo, span[0])
                        hi = span[1] if hi is None else max(hi, span[1])
        if lo is not None and isinstance(value, dict):
            self.record(value, lo, hi)
            return (lo, hi)
        return None if lo is None else (lo, hi)


def _wrap(action, recorder, text):
    def reduce(p):
        action(p)
        symbols = p.slice
        count = len(symbols)
        start = end = None
        first = None
        for k in range(1, count):
            span = getattr(symbols[k], "span", None)
            if span is not None:
                start = span[0]
                first = k
                break
        if start is None:
            return
        for k in range(count - 1, 0, -1):
            span = getattr(symbols[k], "span", None)
            if span is not None:
                end = span[1]
                break
        result = symbols[0]
        result.span = (start, end)
        value = result.value
        if isinstance(value, dict):
            recorder.record(value, start, end)
        # dicts made inside the action without their own reduction (Starred, Tuple, clauses ...)
        if isinstance(value, list) and value and isinstance(value[0], dict) and id(value[0]) not in recorder.positions:
            # `[new] + rest` (elif chains, comprehension clauses, `*x` items): the new dict starts the production
            head = value[0]
            if head.get("type") not in ("Name",):
                inner = recorder.cover(head)
                if id(head) in recorder.positions:
                    del recorder.positions[id(head)]
                recorder.record(head, start, inner[1] if inner else end)
        for child in _sub_dicts(value):
            if id(child) in recorder.positions:
                continue
            if child.get("type") == "Starred" or child.get("type") == "Name":
                _record_from_tokens(child, symbols, recorder, text)
            if id(child) not in recorder.positions:
                if "target" in child and "iter" in child and "ifs" in child:
                    # comprehension clause: starts at its COMP_FOR token
                    for k in range(1, count):
                        if symbols[k].type == "COMP_FOR":
                            span = getattr(symbols[k], "span", None)
                            inner = recorder.cover(child)
                            if span is not None:
                                recorder.record(child, span[0], inner[1] if inner else span[1])
                            break
            if id(child) not in recorder.positions:
                recorder.cover(child)
    return reduce


def _record_from_tokens(child, symbols, recorder, text):
    kind = child.get("type")
    if kind == "Name":
        for symbol in symbols[1:]:
            if symbol.type == "NAME" and symbol.value == child.get("id") and getattr(symbol, "span", None):
                recorder.record(child, *symbol.span)
                return
        return
    # Starred: from the '*' before the value to the value's end
    inner = recorder.cover(child["value"]) if isinstance(child.get("value"), dict) else None
    if inner is None:
        return
    k = inner[0] - 1
    while k >= 0 and text[k] in " \t\n\\":
        k -= 1
    if k >= 0 and text[k] == "*":
        recorder.record(child, k, inner[1])
    else:
        recorder.record(child, inner[0], inner[1])


class PositionedParse:
    """Result of :func:`parse_with_positions`."""

    def __init__(self, tree, positions, alive, posmap, text, errors=()):
        self.tree = tree
        self.errors = list(errors)  # [(offset or None, token type, value)] of the syntax errors met
        self.positions = positions
        self.alive = alive
        self.map = posmap
        self.text = text            # preprocessed text the offsets refer to

    def span(self, node):
        """(line, col, end_line, end_col) of an AST dict, or None."""
        known = self.positions.get(id(node))
        if known is None:
            return None
        return self.map.span(*known)


_PARSER = None


def _parser():
    global _PARSER
    if _PARSER is None:
        from orionparser.languages.python.parser import PythonParser

        holder = PythonParser()
        _PARSER = holder
    return _PARSER


def parse_with_positions(source):
    """Parse ``source`` (original text) → :class:`PositionedParse`.

    ``tree`` is equal (``==``) to ``parse_source(run_pipeline(source)[0])``.
    """
    posmap = PositionMap(source)
    text = posmap.text
    holder = _parser()
    recorder = _Recorder()
    lr = holder._parser
    originals = [production.callable for production in lr.productions]
    original_error = lr.errorfunc
    errors = []

    def on_error(token):
        if token is None:
            errors.append((None, "EOF", ""))
        else:
            span = getattr(token, "span", None)
            errors.append((span[0] if span else token.lexpos, token.type, token.value))
        if original_error is not None:
            return original_error(token)
        return None

    lr.errorfunc = on_error
    try:
        for production in lr.productions:
            if production.callable is not None:
                production.callable = _wrap(production.callable, recorder, text)
        lexer = _PositionedLexer()
        tokens = lexer.tokenize(text)
        tree = lr.parse(lexer=_Adapter(tokens))
    finally:
        for production, original in zip(lr.productions, originals):
            production.callable = original
        lr.errorfunc = original_error
    if tree is None:
        global _PARSER
        _PARSER = None
    return PositionedParse(tree, recorder.positions, recorder.alive, posmap, text, errors)
