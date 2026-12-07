"""Python parser — PLY yacc over ``grammar.py`` (Python 3.13, CPython's grammar in LALR(1) form).

``parse_source(source)`` returns the AST dict (``{"type": "Module", "body": [...]}``).
A statement the parser cannot read becomes ``{"type": "ErrorNode"}`` and parsing
goes on (error tolerance); ``errors`` / :func:`parse_detailed` tell a recovered tree
from a clean one.  ``source`` may be the original text or the preprocessed one
(``preprocess.run_pipeline``): the tokenizer reads comments, ``\\`` continuations,
BOM and any line ending itself.
"""
from __future__ import annotations

import logging
from threading import Lock
from typing import Any

import ply.yacc as yacc

from orionparser.languages.python import adapter, grammar
from orionparser.languages.python.tokenizer import generate, normalize_newlines

logger = logging.getLogger(__name__)

_singleton: PythonParser | None = None
_lock = Lock()


class ParseOutcome:
    """Tree, position table and the syntax errors met (empty for a clean parse)."""

    def __init__(self, tree, positions, alive, errors, text, extra=None):
        self.extra = extra or {}       # spans of f-string literal parts and format specs
        self.tree = tree
        self.positions = positions     # id(dict) -> (start, end) offsets into ``text`` (end exclusive)
        self.alive = alive             # keeps the positioned dicts referenced (ids stay unique)
        self.errors = errors           # [(line, col, message)]
        self.text = text               # the newline-normalised text the offsets refer to


class _Recorder:
    def __init__(self):
        self.positions = {}
        self.alive = []
        self.lines = None
        self.fixed = set()
        self.extra = {}       # (id(owner dict), key, index) -> span of a part that is not a dict

    def fix(self, value, start, end):
        """A span set by a grammar action (CPython's convention differs from the production's)."""
        key = id(value)
        if key not in self.positions:
            self.alive.append(value)
        self.positions[key] = (start, end)
        self.fixed.add(key)
        if not value.get("_line") and self.lines is not None:
            value["_line"] = self.lines(start)

    def record(self, value, start, end):
        key = id(value)
        if key in self.fixed:
            return
        known = self.positions.get(key)
        if known is None:
            self.positions[key] = (start, end)
            self.alive.append(value)
            if not value.get("_line") and self.lines is not None:
                value["_line"] = self.lines(start)
        elif known[0] == start and end > known[1]:
            self.positions[key] = (start, end)

    def cover(self, value, depth=0):
        """Span of a dict made inside an action without a reduction of its own: its children's."""
        if depth > 60:
            return None
        if isinstance(value, dict):
            known = self.positions.get(id(value))
            if known is not None:
                return known
            children = value.values()
        else:
            children = value
        lo = hi = None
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
        return None if lo is None else (lo, hi)


_RECORDER = None


def _children(value):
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
            elif isinstance(element, tuple):
                for part in element:
                    if isinstance(part, dict):
                        yield part


def _wrap(action):
    """Record the source span of every dict a production builds (and give it a ``_line``)."""

    def reduce(p):
        action(p)
        symbols = p.slice
        count = len(symbols)
        start = end = None
        for k in range(1, count):
            span = getattr(symbols[k], "span", None)
            if span is not None:
                start = span[0]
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
        recorder = _RECORDER
        if isinstance(value, dict):
            recorder.record(value, start, end)
        elif isinstance(value, list) and value and isinstance(value[0], dict) \
                and id(value[0]) not in recorder.positions and "type" not in value[0] and "iter" in value[0]:
            # a comprehension clause starts at its "for" / "async"
            inner = recorder.cover(value[0])
            recorder.record(value[0], start, inner[1] if inner else end)
        for child in _children(value):
            if id(child) not in recorder.positions:
                _place(child, symbols, recorder)
    return reduce


def _place(child, symbols, recorder):
    kind = child.get("type")
    if kind == "Name":
        for symbol in symbols[1:]:
            if symbol.type == "NAME" and symbol.value == child.get("id") and getattr(symbol, "span", None):
                recorder.record(child, *symbol.span)
                return
    if kind == "Starred":
        inner = recorder.cover(child["value"]) if isinstance(child.get("value"), dict) else None
        for symbol in symbols[1:]:
            if symbol.type == "STAR" and getattr(symbol, "span", None) and inner and symbol.span[0] <= inner[0]:
                recorder.record(child, symbol.span[0], inner[1])
                return
    if kind == "Num":
        for symbol in symbols[1:]:
            if symbol.type == "NUMBER" and symbol.value == child.get("value") and getattr(symbol, "span", None):
                recorder.record(child, *symbol.span)
                return
    recorder.cover(child)


class PythonParser:
    """LALR(1) parser for Python source code."""

    tokens = adapter.TOKENS

    def __init__(self) -> None:
        self._errors: list[Any] = []
        module = {name: getattr(grammar, name) for name in dir(grammar) if name.startswith("p_")}
        module["tokens"] = adapter.TOKENS
        self._parser = yacc.yacc(module=_Module(module), start="file_input", debug=False, write_tables=False,
                                 errorlog=yacc.NullLogger())
        for production in self._parser.productions:
            if production.callable is not None:
                production.callable = _wrap(production.callable)

    def parse_detailed(self, source: str) -> ParseOutcome:
        global _RECORDER
        tok_errors: list[Any] = []
        text = normalize_newlines(source[1:] if source.startswith("﻿") else source)
        raw = generate(text, tok_errors)
        plytokens = adapter.convert(raw)
        line_starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                line_starts.append(index + 1)

        def line_of(offset):
            lo, hi = 0, len(line_starts) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if line_starts[mid] <= offset:
                    lo = mid
                else:
                    hi = mid - 1
            return lo + 1

        recorder = _Recorder()
        recorder.lines = line_of
        _RECORDER = recorder
        grammar.STATE["text"] = text
        grammar.STATE["errors"] = []
        grammar.STATE["recorder"] = recorder
        stream = iter(plytokens)
        try:
            tree = self._parser.parse(lexer=_Stream(stream))
        except SyntaxError as error:      # a semantic check inside an action (e.g. `f(a.b=1)`)
            tree = None
            grammar.STATE["errors"].append((None, "SyntaxError", str(error)))
        errors = [(line, col, message) for line, col, message in tok_errors]
        for offset, kind, value in grammar.STATE["errors"]:
            if offset is None:
                errors.append((len(line_starts), 0, f"unexpected {kind}" if kind != "SyntaxError" else value))
            else:
                line = line_of(offset)
                message = value if kind == "SyntaxError" else f"unexpected {kind} {value!r}"
                errors.append((line, offset - line_starts[line - 1], message))
        self._errors = errors
        if tree is None:
            self.__init__()        # PLY state may be corrupted after a failure: rebuild
        return ParseOutcome(tree, recorder.positions, recorder.alive, errors, text, recorder.extra)

    def parse(self, source: str) -> dict[str, Any] | None:
        """Parse Python source into AST dict."""
        return self.parse_detailed(source).tree

    @property
    def errors(self) -> list[Any]:
        return list(self._errors)


class _Module:
    def __init__(self, names):
        self.__dict__.update(names)


class _Stream:
    def __init__(self, iterator):
        self._iterator = iterator

    def token(self):
        return next(self._iterator, None)


def _parser() -> PythonParser:
    global _singleton
    if _singleton is None:
        _singleton = PythonParser()
    return _singleton


def parse_source(source: str) -> dict[str, Any] | None:
    """Parse source with the shared parser (None only if nothing could be recovered)."""
    with _lock:
        return _parser().parse(source)


def parse_detailed(source: str) -> ParseOutcome:
    """Tree, positions and errors of ``source``."""
    with _lock:
        return _parser().parse_detailed(source)


def last_errors() -> list[Any]:
    """The syntax errors of the last parse (empty when it was clean)."""
    return _parser().errors
