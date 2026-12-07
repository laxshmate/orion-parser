"""Python lexer — token dicts for ``PythonPipeline.tokenize`` (``ParseResult.tokens``).

A thin view over ``tokenizer.py`` (the CPython-compatible tokenizer the parser uses):
each token is ``{"type", "value", "line", "col"}`` with the long-standing type names
(``NAME``, ``NUMBER``, ``STRING``, ``IF`` …, ``LPAREN``, ``EQEQUAL`` …, ``INDENT`` /
``DEDENT`` / ``NEWLINE`` / ``ENDMARKER``; soft keywords ``MATCH_KW`` / ``CASE_KW`` /
``TYPE_KW``).  Comments and blank lines produce no token; an f-string is one
``STRING`` token (its whole spelling).
"""
from __future__ import annotations

from typing import Any

from orionparser.languages.python import adapter
from orionparser.languages.python.tokenizer import generate, normalize_newlines

# Names the old lexer used where the parser's names differ.
_LEGACY = {"LPAR": "LPAREN", "RPAR": "RPAREN", "LEFTSHIFT": "LSHIFT", "RIGHTSHIFT": "RSHIFT",
           "LEFTSHIFTEQUAL": "LSHIFTEQUAL", "RIGHTSHIFTEQUAL": "RSHIFTEQUAL", "RARROW": "ARROW",
           "MATCH": "MATCH_KW", "CASE": "CASE_KW", "TYPE": "TYPE_KW", "WITH_LPAR": "LPAREN",
           "WITH_RPAR": "RPAREN"}


class PythonLexer:
    """Lexical analyzer for Python source code."""

    def tokenize(self, source: str) -> list[dict[str, Any]]:
        """Tokens of ``source`` (errors are skipped, never raised)."""
        errors: list[Any] = []
        text = normalize_newlines(source[1:] if source.startswith("\ufeff") else source)
        tokens = adapter.convert(generate(text, errors))
        out: list[dict[str, Any]] = []
        depth = 0
        start = None
        for tok in tokens:
            kind = tok.type
            if kind == "FSTRING_START":
                if depth == 0:
                    start = tok
                depth += 1
                continue
            if depth:
                if kind == "FSTRING_END":
                    depth -= 1
                    if depth == 0:
                        out.append({"type": "STRING", "value": text[start.lexpos:tok.endlexpos],
                                    "line": start.lineno, "col": start.col})
                continue
            out.append({"type": _LEGACY.get(kind, kind), "value": tok.value, "line": tok.lineno, "col": tok.col})
        return out
