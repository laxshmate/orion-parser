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
import bisect
from collections import Counter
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
        # CPython's verdict on the parser stage (verdict.py; python-property-graph-spec.md §16): the exception
        # ``compile(source)`` raises while parsing ({"type", "msg", "lineno", "offset", "end_lineno",
        # "end_offset"}) or None, and the warnings it emits [(category, message, lineno)]; when there is an
        # error, ``errors[0]`` is it (line, offset - 1, msg) and the project's own errors follow
        self.syntax_error = None
        self.warnings = []
        self.escape_warning = False


class _Recorder:
    def __init__(self):
        self.positions = {}
        self.alive = []
        self.lines = None
        self.fixed = set()
        self.extra = {}       # (id(owner dict), key, index) -> span of a part that is not a dict
        self.scanned = {}     # id(list) -> (list, elements already scanned): lists grow in place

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
        if isinstance(value, list):
            # lists grow in place (``p[1].append(...)``): only the elements added since the last reduction
            # of this list are new; scanning the whole list each time made parsing quadratic (M6)
            seen = recorder.scanned.get(id(value))
            first = seen[1] if seen is not None and seen[0] is value else 0
            recorder.scanned[id(value)] = (value, len(value))
            children = _children(value[first:]) if first else _children(value)
        else:
            children = _children(value)
        for child in children:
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


CTX_TYPES = frozenset(("Name", "Attribute", "Subscript", "Starred", "List", "Tuple"))
_STORE_KEYS = {"Assign": ("target",), "AugAssign": ("target",), "AnnAssign": ("target",), "For": ("target",),
               "AsyncFor": ("target",), "NamedExpr": ("target",), "Delete": ("target",)}


def _set_ctx(node, ctx):
    """``ctx`` on a target and, through Tuple / List / Starred, on its elements (not inside a subscript
    or an attribute's value: those are loads)."""
    stack = [node]
    while stack:
        item = stack.pop()
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind in CTX_TYPES:
            item["ctx"] = ctx
        if kind in ("Tuple", "List"):
            stack.extend(item.get("elts") or ())
        elif kind == "Starred":
            stack.append(item.get("value"))


def _number_value(spelling):
    """A JSON-safe value of a number literal: int / float, ``{"real", "imag"}`` for an imaginary
    literal, a string for an int beyond 2**53 or a float that is not finite."""
    text = spelling.replace("_", "")
    low = text.lower()
    if low.endswith("j"):
        imag = float(text[:-1])
        return {"real": 0.0, "imag": imag if imag == imag and abs(imag) != float("inf") else str(imag)}
    if low.startswith(("0x", "0o", "0b")):
        value = int(text, 0)
    elif any(c in low for c in ".e"):
        value = float(text)
        return value if value == value and abs(value) != float("inf") else str(value)
    else:
        value = int(text)
    return value if abs(value) <= 2 ** 53 else str(value)


def _annotate(tree):
    """What the AST must say without looking at the context (audit L6): ``ctx`` (Load / Store / Del) on
    Name, Attribute, Subscript, Starred, List, Tuple; ``n`` (the value) on Num."""
    stores = []
    every = []
    stack = [tree]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
            continue
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        every.append(item)
        for key in _STORE_KEYS.get(kind, ()):
            target = item.get(key)
            if target is not None:
                stores.append((target, "Del" if kind == "Delete" else "Store"))
        if "iter" in item and "target" in item and kind is None:          # a comprehension clause
            stores.append((item["target"], "Store"))
        if kind in ("With", "AsyncWith"):
            for with_item in item.get("items") or ():
                if isinstance(with_item, dict) and with_item.get("alias") is not None:
                    stores.append((with_item["alias"], "Store"))
        for key, value in item.items():
            if not key.startswith("_") and isinstance(value, (dict, list)):
                stack.append(value)
    for target, ctx in stores:
        _set_ctx(target, ctx)
    for item in every:
        kind = item.get("type")
        if kind in CTX_TYPES and "ctx" not in item:
            item["ctx"] = "Load"
        elif kind == "Num" and "n" not in item and isinstance(item.get("value"), str):
            try:
                item["n"] = _number_value(item["value"])
            except ValueError:
                pass


def _specific_error(tokens, offset, text):
    """CPython's messages and positions for some generic parser errors (its ``invalid_*`` rules), from the
    tokens around the failing one: (offset, message) or None."""
    index = next((k for k, tok in enumerate(tokens) if tok.lexpos == offset and tok.type not in
                  ("NEWLINE", "INDENT", "DEDENT", "ENDMARKER")), None)
    if index is None:
        return None
    tok = tokens[index]
    # the logical line: back to the token after NEWLINE / INDENT / DEDENT
    start = index
    while start > 0 and tokens[start - 1].type not in ("NEWLINE", "INDENT", "DEDENT"):
        start -= 1
    first = tokens[start]
    previous = tokens[index - 1] if index > start else None
    # bracket context of the failing token
    stack = []
    for k in range(start, index):
        kind = tokens[k].type
        if kind in ("LPAR", "LSQB", "LBRACE", "WITH_LPAR"):
            stack.append(k)
        elif kind in ("RPAR", "RSQB", "RBRACE", "WITH_RPAR") and stack:
            stack.pop()
    depth = len(stack)
    # except A, B:
    if tok.type == "COMMA" and depth == 0 and first.type == "EXCEPT":
        k = start + 1
        if k < index and tokens[k].type == "STAR":
            k += 1
        return tokens[k].lexpos, "multiple exception types must be parenthesized"
    # import a from b
    if tok.type == "FROM" and depth == 0 and first.type == "IMPORT":
        return first.lexpos, "Did you mean to use 'from ... import ...' instead?"
    # if x = 3:
    if tok.type == "EQUAL" and depth == 0 and first.type in ("IF", "ELIF", "WHILE") and index > start + 1:
        target = tokens[start + 1:index]
        if target[-1].type in ("RSQB",):
            return target[0].lexpos, "cannot assign to subscript here. Maybe you meant '==' instead of '='?"
        if len(target) >= 3 and target[-2].type == "DOT" and target[-1].type == "NAME":
            return target[0].lexpos, "cannot assign to attribute here. Maybe you meant '==' instead of '='?"
        return target[0].lexpos, "invalid syntax. Maybe you meant '==' or ':=' instead of '='?"
    if previous is not None and depth:
        opener = tokens[stack[-1]]
        inside = tokens[stack[-1] + 1:index]
        # def f(a=,…) / f(a=)
        if previous.type == "EQUAL" and tok.type in ("COMMA", "RPAR"):
            if first.type in ("DEF", "ASYNC") and depth == 1:
                return previous.lexpos, "expected default value expression"
            if index >= 2 and tokens[index - 2].type == "NAME":
                return tokens[index - 2].lexpos, "expected argument value expression"
        if opener.type == "LBRACE" and tok.type in ("RBRACE", "COMMA"):
            level = 0
            items = [[]]
            for t in inside:
                if t.type in ("LPAR", "LSQB", "LBRACE"):
                    level += 1
                elif t.type in ("RPAR", "RSQB", "RBRACE"):
                    level -= 1
                elif t.type == "COMMA" and level == 0:
                    items.append([])
                    continue
                items[-1].append(t)
            current = items[-1]
            has_colon = [any(t.type == "COLON" for t in item) for item in items]
            # {1:}
            if current and current[-1].type == "COLON":
                return current[-1].lexpos, "expression expected after dictionary key and ':'"
            # {1:2, 3}
            if current and not has_colon[-1] and any(has_colon[:-1]) and current[0].type != "DOUBLESTAR":
                return current[0].lexpos, "':' expected after dictionary key"
    return None


_STARTS_EXPRESSION = frozenset(("NAME", "NUMBER", "STRING", "FSTRING_START", "LPAR", "LSQB", "LBRACE", "TILDE",
                                "NONE", "TRUE", "FALSE", "ELLIPSIS", "LAMBDA", "NOT", "AWAIT"))
_ENDS_EXPRESSION = frozenset(("NAME", "NUMBER", "STRING", "FSTRING_END", "RPAR", "RSQB", "RBRACE", "NONE", "TRUE",
                              "FALSE", "ELLIPSIS"))
_EXPRESSION_STOP = frozenset(("COMMA", "EQUAL", "COLON", "COLONEQUAL", "SEMI", "NEWLINE", "INDENT", "DEDENT", "FOR",
                              "IN", "IF", "ELSE", "RETURN", "YIELD", "LAMBDA", "DOUBLESTAR", "STAR", "RARROW", "AS",
                              "FROM", "WITH", "ASSERT", "DEL", "RAISE", "IMPORT", "WHILE", "ELIF", "CASE", "MATCH"))


def _comma_hint(tokens, offset):
    """CPython's "invalid syntax. Perhaps you forgot a comma?" (rule invalid_expression): inside brackets,
    an expression right after another one.  The offset of the first expression's start, or None."""
    index = next((k for k, tok in enumerate(tokens) if tok.lexpos == offset and tok.type not in
                  ("NEWLINE", "INDENT", "DEDENT", "ENDMARKER")), None)
    if index is None or index == 0:
        return None
    depth = 0
    for tok in tokens[:index]:
        if tok.type in ("LPAR", "LSQB", "LBRACE", "WITH_LPAR"):
            depth += 1
        elif tok.type in ("RPAR", "RSQB", "RBRACE", "WITH_RPAR"):
            depth -= 1
    if depth <= 0 or tokens[index].type not in _STARTS_EXPRESSION or tokens[index - 1].type not in _ENDS_EXPRESSION:
        return None
    if tokens[index - 1].type == "NAME" and tokens[index].type == "STRING":
        return None                     # CPython excludes NAME STRING (a string prefix typo)
    k = index - 1
    level = 0
    while k >= 0:
        kind = tokens[k].type
        if kind in ("RPAR", "RSQB", "RBRACE"):
            level += 1
        elif kind in ("LPAR", "LSQB", "LBRACE", "WITH_LPAR"):
            if level == 0:
                break
            level -= 1
        elif level == 0 and kind in _EXPRESSION_STOP:
            break
        k -= 1
    return tokens[k + 1].lexpos


def _previous_code_line_number(text, line_starts, line):
    lines = text.split("\n")
    for k in range(line - 2, -1, -1):
        stripped = lines[k].strip()
        if stripped and not stripped.startswith("#"):
            return k + 1
    return 0


def _previous_code_line(text, line_starts, line):
    number = _previous_code_line_number(text, line_starts, line)
    return text.split("\n")[number - 1] if number else ""


def _block_expected(text, line_starts, line, col):
    """The error token starts a line that should be indented below the header on the line before."""
    lines = text.split("\n")
    current = lines[line - 1] if 0 < line <= len(lines) else ""
    if current[:col].strip():
        return False                       # not the first token of its line
    previous = _previous_code_line(text, line_starts, line)
    if not previous.rstrip().endswith(":"):
        return False
    indent = len(previous) - len(previous.lstrip())
    return col <= indent


def error_kind(message):
    """The exception CPython raises for a syntax error message: SyntaxError / IndentationError / TabError."""
    if "inconsistent use of tabs and spaces" in message:
        return "TabError"
    if any(text in message for text in ("unindent does not match", "unexpected indent", "expected an indented block",
                                        "too many levels of indentation", "unexpected unindent")):
        return "IndentationError"
    return "SyntaxError"


RECOVERY_ATTEMPTS = 60
# each recovery attempt parses the whole text again: a long text with many errors gets fewer attempts (about
# RECOVERY_BUDGET characters parsed in all, at least RECOVERY_MIN attempts) so that the worst case stays bounded
RECOVERY_BUDGET = 600_000
RECOVERY_MIN = 3
_INDENT_ERRORS = ("unindent does not match", "unexpected indent", "inconsistent use of tabs")


def _indent_of(line):
    return line[:len(line) - len(line.lstrip(" \t"))]


def _valid_indents(lines, index):
    """The indentation levels open before ``lines[index]`` (a stack, as the tokenizer keeps it)."""
    stack = [""]
    for line in lines[:index]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent_of(line)
        if len(indent) > len(stack[-1]):
            stack.append(indent)
        else:
            while len(stack) > 1 and len(indent) < len(stack[-1]):
                stack.pop()
    return stack


def _same_length(new, old):
    return new + " " * (len(old) - len(new)) if len(new) < len(old) else new


def _recover(parser, first):
    """Patch the lines the errors point at and parse again (see ``parse_detailed``)."""
    lines = first.text.split("\n")
    errors = [first.errors[0]]   # the errors that made a patch (the rest of a failed parse are its echoes)
    placeholders = {}            # line index -> (message, original line)
    reindented = {}              # line index -> original line
    tried = {}
    outcome = first
    seen_errors = Counter()
    attempts = max(RECOVERY_MIN, min(RECOVERY_ATTEMPTS, RECOVERY_BUDGET // max(1, len(first.text))))
    for _ in range(attempts):
        if not outcome.errors:
            break
        line, _, message = outcome.errors[0]
        seen_errors[(line, message)] += 1
        if seen_errors[(line, message)] > 3 and outcome.tree is not None:
            break               # a patch does not remove it: keep the tree as it is
        index = min(max(line - 1, 0), len(lines) - 1)
        while index > 0 and (not lines[index].strip() or index in placeholders):
            index -= 1          # an error at a blank line / an already patched line: the code before it
        tried[index] = tried.get(index, 0) + 1
        original = lines[index]
        if "triple-quoted" in message:
            # the rest of the file is inside the string: one ErrorNode from here to the end
            for k in range(index, len(lines)):
                if lines[k].strip():
                    placeholders.setdefault(k, (message, lines[k]))
                    lines[k] = " " * len(lines[k]) if k > index else _same_length(_indent_of(lines[k]) + "0",
                                                                                   lines[k])
            placeholders[index] = (message, "\n".join(v[1] for k, v in sorted(placeholders.items()) if k >= index))
        elif any(text in message for text in _INDENT_ERRORS) and tried[index] == 1 and index not in placeholders:
            stack = _valid_indents(lines, index)
            current = len(_indent_of(original))
            level = max((ind for ind in stack if len(ind) <= current), key=len, default="")
            if "unexpected indent" in message:
                level = stack[-1]
            following = next((lines[k] for k in range(index + 1, len(lines))
                              if lines[k].strip() and not lines[k].strip().startswith("#")), None)
            if following is not None and _indent_of(following) in stack:
                level = _indent_of(following)     # the block the next lines continue
            reindented.setdefault(index, original)
            lines[index] = _same_length(level + original.lstrip(" \t"), original)
        else:
            stack = _valid_indents(lines, index)
            indent = _indent_of(original)
            previous = next((lines[k] for k in range(index - 1, -1, -1) if lines[k].strip()), "")
            if previous.rstrip().endswith(":"):
                # the block the previous header opens: deeper than the header
                if len(indent) <= len(_indent_of(previous)):
                    indent = _indent_of(previous) + "    "
            elif indent not in stack or tried[index] > 1:
                indent = stack[-1]
            stripped = original.strip()
            header = stripped.endswith(":") and not stripped.startswith(("#", "lambda"))
            if header:
                # a compound statement's header: a header of the same shape keeps the block structure
                word = stripped.split(None, 1)[0].rstrip(":")
                filler = {"except": "except 0:", "elif": "elif 0:", "else": "else:", "finally": "finally:",
                          "case": "case 0:", "try": "try:"}.get(word, "if 0:")
                if filler == stripped or tried[index] > 1:
                    filler = "if 0:"      # an orphaned clause (`finally:` without its `try`): a plain block
            else:
                filler = "0"
            placeholders.setdefault(index, (message, reindented.get(index, original)))
            lines[index] = _same_length(indent + filler, original)
        if (line, message) not in {(e[0], e[2]) for e in errors} and (line - 1) not in placeholders \
                and "NUMBER '0'" not in message:
            errors.append(outcome.errors[0])
        outcome = parser._parse_once("\n".join(lines))
    if outcome.tree is None:
        return ParseOutcome(None, first.positions, first.alive, errors, first.text, first.extra)
    _mark_error_nodes(outcome, placeholders)
    return ParseOutcome(outcome.tree, outcome.positions, outcome.alive, errors, outcome.text, outcome.extra)


def _mark_error_nodes(outcome, placeholders):
    """The statements standing for patched lines become ``ErrorNode``s (same dict, same position)."""
    if not placeholders:
        return
    starts = [0]
    for index, char in enumerate(outcome.text):
        if char == "\n":
            starts.append(index + 1)
    stack = [outcome.tree]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
            continue
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            if key in ("body", "orelse", "finalbody", "handlers", "cases") and isinstance(value, list):
                for stmt in value:
                    if isinstance(stmt, dict) and stmt.get("type") == "Expr":
                        span = outcome.positions.get(id(stmt))
                        if span is None:
                            continue
                        line = bisect.bisect_right(starts, span[0]) - 1
                        if line in placeholders and isinstance(stmt.get("value"), dict) and \
                                stmt["value"].get("type") == "Num" and stmt["value"].get("value") == "0":
                            message, source = placeholders[line]
                            stmt.clear()
                            stmt.update({"type": "ErrorNode", "message": message, "source": source,
                                         "_line": line + 1})
                            end = starts[line] + len(outcome.text.split("\n")[line].rstrip())
                            outcome.positions[id(stmt)] = (span[0], max(end, span[1]))
                    elif isinstance(stmt, dict):
                        span = outcome.positions.get(id(stmt))
                        line = bisect.bisect_right(starts, span[0]) - 1 if span else None
                        if line in placeholders and "error" not in stmt:
                            # a header standing in for a broken one (`if 0:`, `except 0:` ...): the block
                            # is kept, the header says it is not the source
                            stmt["error"], stmt["error_source"] = placeholders[line]
            if isinstance(value, (dict, list)):
                stack.append(value)


def _grammar_source():
    from pathlib import Path as _Path
    return _Path(grammar.__file__).read_text(encoding="utf-8")


class PythonParser:
    """LALR(1) parser for Python source code."""

    tokens = adapter.TOKENS

    def __init__(self) -> None:
        self._errors: list[Any] = []
        self._reset()

    def _reset(self) -> None:
        """A fresh LR parser on the shared tables (built once per process, cached on disk: tables.py)."""
        from orionparser.languages.python.tables import load_parser

        module = {name: getattr(grammar, name) for name in dir(grammar) if name.startswith("p_")}
        self._parser = load_parser("python", module, "file_input", adapter.TOKENS, [_grammar_source()])
        for production in self._parser.productions:
            if production.callable is not None:
                production.callable = _wrap(production.callable)

    def parse_detailed(self, source: str) -> ParseOutcome:
        """The tree, positions and errors of ``source``.  When the text has errors that leave no tree,
        the offending lines are patched and the text parsed again until a tree comes out (audit M5):
        a line with an indentation error is moved to the nearest valid indentation (its statement is
        kept); any other offending line becomes an ``ErrorNode`` statement (``message``, ``source`` =
        the line as written); an unterminated triple-quoted string turns the rest of the file into one
        ``ErrorNode``.  The errors are the ones met on the way (``success`` stays False)."""
        outcome = self._parse_once(source)
        if not outcome.errors:
            return outcome
        recovered = _recover(self, outcome)
        return recovered if recovered.tree is not None or outcome.tree is None else outcome

    def _parse_once(self, source: str) -> ParseOutcome:
        global _RECORDER
        tok_errors: list[Any] = []
        text = normalize_newlines(source[1:] if source.startswith("\ufeff") else source)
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
        grammar.STATE["escape_warning"] = False
        grammar.STATE["recorder"] = recorder
        stream = iter(plytokens)
        try:
            tree = self._parser.parse(lexer=_Stream(stream))
        except SyntaxError as error:      # a semantic check inside an action (e.g. `f(a.b=1)`)
            tree = None
            grammar.STATE["errors"].append((None, "SyntaxError", str(error)))
        # errors in the order CPython would raise them (audit L2): a tokenizer error when the token
        # stream reaches it ("… was never closed" only at the end of the input), a parser error at its
        # token; the first one is what CPython reports
        timed = []
        for line, col, message in tok_errors:
            offset = len(text) if message.endswith("was never closed") else \
                line_starts[min(line, len(line_starts)) - 1] + col
            timed.append((offset, 0, (line, col, message)))
        for offset, kind, value in grammar.STATE["errors"]:
            if offset is None:
                timed.append((len(text) + 1, 1, (len(line_starts), 0,
                                                 f"unexpected {kind}" if kind != "SyntaxError" else value)))
            else:
                line = line_of(offset)
                col = offset - line_starts[line - 1]
                message = value if kind == "SyntaxError" else f"unexpected {kind} {value!r}"
                if kind == "INDENT":
                    # CPython: an IndentationError at the first character of the indented line
                    end = text.find("\n", offset)
                    body = text[offset:len(text) if end < 0 else end]
                    col += max(0, len(body) - len(body.lstrip(" \t\x0c")) - 1)   # CPython: offset = width
                    message = "unexpected indent"
                elif kind == "DEDENT":
                    message = "unexpected unindent"
                elif kind != "SyntaxError" and (specific := _specific_error(plytokens, offset, text)) is not None:
                    offset, message = specific
                    line = line_of(offset)
                    col = offset - line_starts[line - 1]
                elif kind != "SyntaxError":
                    hint = _comma_hint(plytokens, offset)
                    if hint is not None:
                        line = line_of(hint)
                        col = hint - line_starts[line - 1]
                        offset = hint
                        message = "invalid syntax. Perhaps you forgot a comma?"
                if kind not in ("SyntaxError", "INDENT", "DEDENT") and _block_expected(text, line_starts, line, col):
                    previous = _previous_code_line(text, line_starts, line)
                    keyword = previous.strip().split(None, 1)[0].rstrip(":") if previous.strip() else ""
                    message = f"expected an indented block after '{keyword}' statement on line " \
                              f"{_previous_code_line_number(text, line_starts, line)}"
                timed.append((offset, 1, (line, col, message)))
        timed.sort(key=lambda item: (item[0], item[1]))
        # CPython (pegen _PyPegen_set_syntax_error): after a parser error other than an unexpected
        # INDENT / DEDENT, the rest of the input is tokenized; a tokenizer error found there replaces it,
        # and so does an unclosed bracket at the end when it opened on a line before the error's
        if timed and timed[0][1] == 1 and timed[0][2][2] not in ("unexpected indent", "unexpected unindent"):
            first_line = timed[0][2][0]
            later = next((item for item in timed if item[1] == 0 and not item[2][2].endswith("was never closed")),
                         None)
            if later is None:
                # CPython compares the bracket's line with the furthest token it read (past the error when the
                # bracket never closes); the error's own line is the closer approximation (measured: '<=' is worse)
                later = next((item for item in timed if item[1] == 0 and item[2][2].endswith("was never closed")
                              and item[2][0] < first_line), None)
            if later is not None:
                timed.remove(later)
                timed.insert(0, later)
        errors = [item[2] for item in timed]
        self._errors = errors
        if tree is not None:
            _annotate(tree)
        # "_line" (what the legacy analyses read) is the line of the node's start, as CPython's lineno;
        # the value a grammar action wrote may be the lookahead token's line (audit M1 / L8)
        for value in recorder.alive:
            span = recorder.positions.get(id(value))
            if span is not None and isinstance(value, dict):
                value["_line"] = line_of(span[0])
        if tree is None:
            self._reset()          # a fresh LR parser after a failure (the tables are shared, not rebuilt)
        outcome = ParseOutcome(tree, recorder.positions, recorder.alive, errors, text, recorder.extra)
        # an escape sequence CPython warns about was read (verdict.py runs CPython's parser for the warnings)
        outcome.escape_warning = bool(grammar.STATE.get("escape_warning"))
        return outcome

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


def parse_detailed(source: str | bytes) -> ParseOutcome:
    """Tree, positions and errors of ``source`` (``str``, or ``bytes`` read as CPython reads a file: BOM and
    coding declaration), with CPython's verdict on the parser stage (``syntax_error`` / ``warnings``)."""
    from orionparser.languages.python import verdict

    text = source
    if isinstance(source, (bytes, bytearray)):
        from orionparser.languages.python.source import decode_source
        text = decode_source(bytes(source))[0]
    with _lock:
        outcome = _parser().parse_detailed(text)
    verdict.parser_stage(outcome, source)
    return outcome


def last_errors() -> list[Any]:
    """The syntax errors of the last parse (empty when it was clean)."""
    return _parser().errors
