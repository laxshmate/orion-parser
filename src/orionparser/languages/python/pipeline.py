"""Python analysis pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from orionparser.core.pipeline import BasePipeline, ParseResult


class PythonPipeline(BasePipeline):
    """Pipeline for Python source code analysis."""

    def preprocess(self, source: str) -> str:
        from orionparser.languages.python.preprocess import run_pipeline

        processed, _logs, _comments = run_pipeline(source)
        return processed

    def tokenize(self, source: str) -> list[dict[str, Any]]:
        from orionparser.languages.python.lexer import PythonLexer

        lexer = PythonLexer()
        return lexer.tokenize(source)

    def parse(self, source: str) -> dict[str, Any] | None:
        from orionparser.languages.python.parser import parse_source

        return parse_source(source)

    def analyze_file(self, path: Path) -> ParseResult:
        """Full pipeline with comment attachment.

        The original text is parsed (lines are CPython's even after ``\\`` continuations);
        comments come from the tokenizer.  ``success`` is False when the parser had to
        recover from a syntax error (the tree then holds ``ErrorNode`` statements) —
        ``errors`` lists them as ``line:col: message``.
        """
        from orionparser.core.encoding import read_file
        from orionparser.languages.python.comment_attacher import attach_comments
        from orionparser.languages.python.docstring_attacher import attach_docstrings
        from orionparser.languages.python.parser import parse_detailed
        from orionparser.languages.python.preprocess.extract_comments import Comment
        from orionparser.languages.python.tokenizer import generate, normalize_newlines

        source = read_file(path)
        errors: list[str] = []

        tokens: list[dict[str, Any]] = []
        try:
            tokens = self.tokenize(source)
        except Exception as e:  # noqa: BLE001 - reported in ParseResult.errors
            errors.extend([f"Lexer error: {e}"])

        ast = None
        try:
            outcome = parse_detailed(source)
            ast = outcome.tree
            errors.extend([f"Syntax error: {line}:{col + 1}: {message}" for line, col, message in outcome.errors])
        except Exception as e:  # noqa: BLE001 - reported in ParseResult.errors
            errors.extend([f"Parser error: {e}"])

        comments = []
        text = normalize_newlines(source[1:] if source.startswith("﻿") else source)
        raw = generate(text, [])
        last_code_line = 0
        for tok in raw:
            if tok.type == "COMMENT":
                comments.append(Comment(line=tok.start[0], col=tok.start[1], text=tok.string,
                                        is_inline=last_code_line == tok.start[0]))
            elif tok.type not in ("NL", "NEWLINE", "INDENT", "DEDENT", "ENDMARKER"):
                last_code_line = tok.end[0]
        if ast and comments:
            attach_comments(ast, comments)
        if ast:
            attach_docstrings(ast)

        return ParseResult(
            file_path=str(path),
            success=ast is not None and len(errors) == 0,
            ast=ast,
            errors=errors,
            tokens=tokens,
        )
