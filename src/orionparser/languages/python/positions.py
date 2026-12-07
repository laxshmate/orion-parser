"""Positioned parse of Python source (python-property-graph-spec.md §12.1, §13).

``parse_with_positions(source)`` returns the same tree as ``parser.parse_source(source)``
plus a position table kept outside the AST:

    positions[id(node)] = (start, end)   offsets into ``text`` (the source with its line
                                         endings normalised, as CPython reads it; end exclusive)
    extra[(id(owner), key, index)]       spans of f-string literal parts / format specs
    map.span(start, end)                 (line, col, end_line, end_col): 1-based line, 1-based
                                         character column, ``end_col`` = column of the last character

Offsets come straight from the tokenizer, which reads the original text (comments,
``\\`` continuations, BOM, ``\\r\\n``), so lines are CPython's.
"""
from __future__ import annotations

from bisect import bisect_right

from orionparser.languages.python.parser import parse_detailed


class PositionMapError(Exception):
    """Kept for compatibility (the replay of the preprocessing it reported is gone)."""


class PositionMap:
    """Offsets of ``text`` → (line, col)."""

    def __init__(self, text):
        self.text = text
        self.line_starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self.line_starts.append(index + 1)

    def origin(self, offset):
        """(line, col), both 1-based."""
        offset = max(0, min(offset, len(self.text)))
        line = bisect_right(self.line_starts, offset)
        return line, offset - self.line_starts[line - 1] + 1

    def span(self, start, end):
        line, col = self.origin(start)
        end_line, end_col = self.origin(max(start, end - 1))
        return line, col, end_line, end_col

    def slice(self, start, end):
        return self.text[start:end]


class PositionedParse:
    """Result of :func:`parse_with_positions`."""

    def __init__(self, outcome):
        self.tree = outcome.tree
        self.positions = outcome.positions
        self.alive = outcome.alive
        self.extra = outcome.extra
        self.errors = outcome.errors
        self.text = outcome.text
        self.map = PositionMap(outcome.text)

    def span(self, node):
        known = self.positions.get(id(node))
        if known is None:
            return None
        return self.map.span(*known)


def parse_with_positions(source):
    """Parse ``source`` → :class:`PositionedParse` (tree equal to ``parse_source(source)``)."""
    return PositionedParse(parse_detailed(source))
