"""CPython's verdict on a parse (python-property-graph-spec.md §16).

The project's parser (PLY, ``parser.py``) builds the tree; when it meets a syntax error — or when the
text holds something only CPython's parser judges exactly (escape sequences, number literals glued to
a name, huge integer literals, ...) — ``syntax_errors.diagnose`` runs CPython's own grammar and error
reporting (a port of pegen) on the same text, and its result becomes ``outcome.syntax_error`` (the
exception ``compile()`` raises while parsing) and ``outcome.warnings`` (the SyntaxWarnings it emits).
``errors[0]`` is then that error; the project's own errors (its recovery) follow.

The later stages (future imports, symtable, compiler) are ``compile_stage.check``; ``cpython_view``
combines both: the exception ``compile(source, "<file>", "exec")`` raises (or None) and all its warnings.
"""
from __future__ import annotations

import re

# What the PLY parser accepts but only CPython's parser judges exactly — besides what the PLY grammar flags
# itself (``outcome.escape_warning``: an escape sequence CPython warns about):
_RISKY = re.compile(
    r"[0-9][0-9_]{4299,}"                     # an integer literal over the int max str digits limit
    # a number literal glued to a keyword: "invalid decimal literal" & co. (lexer.c verify_end_of_number warns)
    r"|(?<![\w.])(?>0[xX][0-9a-fA-F_]*|0[oObB][0-9_]*|[0-9][0-9_]*(?:[.][0-9_]*)?(?:[eE][+-]?[0-9][0-9_]*)?"
    r"|[.][0-9][0-9_]*(?:[eE][+-]?[0-9][0-9_]*)?)[jJ]?(?:(?:and|else|for|or|not)(?![A-Za-z0-9_\x80-\U0010ffff])"
    r"|i[fns])"
    r"|[{][^{}\n]*![ \t\n\\]+[A-Za-z_]"        # an f-string conversion after a space: CPython's parser rejects it
    r"|\x00"                                  # NUL: compile() refuses the text
)


def format_error(error):
    """``ParseResult.errors[0]`` for CPython's error: its six items (type, line, column, end line, end column,
    message), e.g. ``SyntaxError: 3:5-3:9: invalid syntax``."""
    return (f"{error.get('type')}: {error.get('lineno')}:{error.get('offset')}-{error.get('end_lineno')}:"
            f"{error.get('end_offset')}: {error.get('msg')}")


def _as_error_triple(error):
    line = error.get("lineno") or 1
    offset = error.get("offset")
    col = offset - 1 if isinstance(offset, int) and offset > 0 else 0
    return (line, col, error.get("msg") or "")


def needs_cpython_parser(source, outcome=None):
    """True when a text the PLY parser accepted needs CPython's parser for the exact verdict (warnings,
    errors raised in the actions of CPython's grammar, the reading of bytes)."""
    if outcome is not None and getattr(outcome, "escape_warning", False):
        return True
    if isinstance(source, (bytes, bytearray)):
        from orionparser.languages.python.syntax_errors import lexer

        data = bytes(source)
        try:
            utf8, _raw, _encoding = lexer.decode_bytes_source(data)
            text = utf8.decode("utf-8")
        except (lexer.EncodingProblem, UnicodeDecodeError):
            return True
        if bytes(1) in data:
            return True
        return _RISKY.search(text) is not None
    if source.startswith(chr(0xFEFF)):
        return True              # compile(str) does not skip a BOM: "invalid non-printable character U+FEFF"
    return _RISKY.search(source) is not None


def parser_stage(outcome, source):
    """Fill ``outcome.syntax_error`` / ``outcome.warnings`` (and put CPython's error first in ``errors``)."""
    from orionparser.languages.python.syntax_errors import diagnose

    outcome.syntax_error = None
    outcome.warnings = []
    if not outcome.errors and not needs_cpython_parser(source, outcome):
        return outcome
    diagnosis = diagnose(source)
    outcome.warnings = [tuple(w) for w in diagnosis.warnings]
    if diagnosis.error is not None:
        error = diagnosis.error.as_dict()
        outcome.syntax_error = error
        outcome.errors = [_as_error_triple(error)] + list(outcome.errors)
    return outcome


# A tree nested deeper than this may overflow CPython's parser stack (MAXSTACK = 6000 rule calls; one level
# of statement or expression nesting costs at most about 30 of them): such a text gets CPython's parser too.
DEEP = 150


def later_stages(outcome, source):
    """(error dict or None, warnings) of the stages after parsing (through ``semantic.check``)."""
    from orionparser.languages.python import semantic

    return semantic.check(outcome.tree, outcome.positions, outcome.text, outcome=outcome, source=source,
                          detailed=True)


def compile_stages(outcome, source):
    """(error dict or None, warnings) of the stages after parsing, for an outcome without parser errors.

    The project's tree is converted to CPython's AST (``to_cpython_ast``) and ``compile_stage`` runs on it.  A
    tree too deep to be sure CPython's parser stack holds it is parsed by CPython's parser as well: its
    MemoryError ("Parser stack overflowed") is the verdict then, else its tree is used."""
    from orionparser.graph.py_deep import TooDeepError
    from orionparser.languages.python import compile_stage
    from orionparser.languages.python.to_cpython_ast import convert

    try:
        mod, depth = convert(outcome, with_depth=True)
    except (TooDeepError, RecursionError):
        mod, depth = None, DEEP + 1
    if depth > DEEP:
        from orionparser.languages.python.syntax_errors import diagnose

        diagnosis = diagnose(source, keep_tree=True)
        if diagnosis.error is not None:
            return diagnosis.error.as_dict(), [tuple(w) for w in diagnosis.warnings]
        mod = diagnosis.tree
    return compile_stage.check_module(mod)


def cpython_view(source):
    """(error dict or None, warnings) for ``compile(source, "<file>", "exec")``, and the outcome."""
    from orionparser.languages.python.parser import parse_detailed

    outcome = parse_detailed(source)
    if outcome.syntax_error is not None:
        return outcome.syntax_error, list(outcome.warnings), outcome
    if outcome.errors:
        # the PLY parser rejected what CPython's parser accepts: reported as the PLY error (a mismatch)
        line, col, message = outcome.errors[0]
        return {"type": "SyntaxError", "msg": message, "lineno": line, "offset": col + 1, "end_lineno": None,
                "end_offset": None, "project_only": True}, list(outcome.warnings), outcome
    error, warnings = later_stages(outcome, source)
    return error, list(outcome.warnings) + warnings, outcome
