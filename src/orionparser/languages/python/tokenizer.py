"""Python tokenizer following CPython 3.13 (Parser/lexer, Lib/tokenize.py).

``generate(source)`` yields :class:`Token` with the same ``type`` names, strings and
positions as ``tokenize.generate_tokens`` (NAME, NUMBER, STRING, OP, NEWLINE, NL,
COMMENT, INDENT, DEDENT, FSTRING_START, FSTRING_MIDDLE, FSTRING_END, ENDMARKER):
PEP 701 f-strings (nested quotes, ``=``, format specs with nested fields,
multi-line expressions), every string prefix, ``\\`` continuation, implicit line
joining, tabs / form feed in indentation (``TabError`` like CPython), non-ASCII
identifiers.  Positions are (line, col) with 1-based lines and 0-based character
columns, plus ``offset`` / ``end_offset`` into the (newline-normalised) text.

Errors raise :class:`PyTokenizeError` (a ``SyntaxError``) unless ``errors`` is a list,
in which case the error is recorded, an ``ERRORTOKEN`` is produced and tokenizing
continues (the parser recovers).
"""
from __future__ import annotations

import re
import unicodedata

KEYWORDS = frozenset((
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del",
    "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal",
    "not", "or", "pass", "raise", "return", "try", "while", "with", "yield"))

OPERATORS = sorted((
    "**=", "//=", ">>=", "<<=", "...", "!=", "%=", "&=", "**", "*=", "+=", "-=", "->", "//", "/=", ":=", "<<", "<=",
    "==", ">=", ">>", "@=", "^=", "|=", "~", "%", "&", "(", ")", "*", "+", ",", "-", ".", "/", ":", ";", "<", "=",
    ">", "@", "[", "]", "^", "{", "|", "}", "!"), key=len, reverse=True)
_OP3 = {op for op in OPERATORS if len(op) == 3}
_OP2 = {op for op in OPERATORS if len(op) == 2}
_OP1 = {op for op in OPERATORS if len(op) == 1}

_DIGITS = r"[0-9](?:_?[0-9])*"
_EXPONENT = r"[eE][-+]?" + _DIGITS
_POINTFLOAT = r"(?:" + _DIGITS + r"\.(?:" + _DIGITS + r")?|\." + _DIGITS + r")(?:" + _EXPONENT + r")?"
_EXPFLOAT = _DIGITS + _EXPONENT
_FLOAT = r"(?:" + _POINTFLOAT + "|" + _EXPFLOAT + ")"
_NUMBER = re.compile(
    r"(?:" + _DIGITS + r"[jJ]|" + _FLOAT + r"[jJ]"                      # imaginary
    r"|" + _FLOAT +                                                      # float
    r"|0[xX](?:_?[0-9a-fA-F])+|0[bB](?:_?[01])+|0[oO](?:_?[0-7])+"       # int
    r"|(?:0(?:_?0)*|[1-9](?:_?[0-9])*))")
_PREFIX = re.compile(r"([A-Za-z]{0,2})('''|\"\"\"|'|\")")
_VALID_PREFIX = frozenset(("", "r", "u", "b", "br", "rb", "f", "fr", "rf"))


class PyTokenizeError(SyntaxError):
    def __init__(self, message, line, col):
        super().__init__(message)
        self.msg = message
        self.lineno = line
        self.offset = col + 1


class Token:
    __slots__ = ("type", "string", "start", "end", "offset", "end_offset")

    def __init__(self, kind, string, start, end, offset, end_offset):
        self.type = kind
        self.string = string
        self.start = start
        self.end = end
        self.offset = offset
        self.end_offset = end_offset

    def __repr__(self):
        return f"Token({self.type}, {self.string!r}, {self.start}, {self.end})"


def normalize_newlines(source):
    """CPython reads source with universal newlines: ``\\r\\n`` and ``\\r`` become ``\\n``."""
    if "\r" in source:
        source = source.replace("\r\n", "\n").replace("\r", "\n")
    return source


def is_id_start(c):
    return c == "_" or ("a" <= c <= "z") or ("A" <= c <= "Z") or (c >= "\x80" and c.isidentifier())


def is_id_continue(c):
    return c == "_" or c.isalnum() and c < "\x80" or (c >= "\x80" and ("a" + c).isidentifier())


def normalize_name(name):
    return name if name.isascii() else unicodedata.normalize("NFKC", name)


class _FString:
    """One f-string being read: its quote and the stack of modes inside it."""

    __slots__ = ("quote", "raw", "modes")

    def __init__(self, quote, raw):
        self.quote = quote
        self.raw = raw
        # each mode: ["middle"] or ["expr", paren depth at '{'] or ["spec", paren depth at '{', after_field]
        self.modes = [["middle"]]


_CLOSER = {"(": ")", "[": "]", "{": "}"}
MAX_INDENT = 100      # CPython Parser/tokenizer.h MAXINDENT
MAX_PAREN = 200       # CPython Parser/tokenizer.h MAXLEVEL
MAX_FSTRING_LEVEL = 150   # CPython MAXFSTRINGLEVEL: 150 nested f-strings are refused
MAX_SPEC_NESTING = 2      # CPython: a format spec inside a format spec inside a format spec is refused


class _Lexer:
    def __init__(self, source, errors=None):
        if source.startswith("\ufeff"):
            source = source[1:]
        self.text = normalize_newlines(source)
        self.errors = errors
        self.out = []
        self.line_starts = [0]
        for index, char in enumerate(self.text):
            if char == "\n":
                self.line_starts.append(index + 1)

    def pos(self, offset):
        # binary search on line starts
        starts = self.line_starts
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return (lo + 1, offset - starts[lo])

    def emit(self, kind, start, end, string=None):
        if string is None:
            string = self.text[start:end]
        begin = self.pos(start)
        if kind in ("NEWLINE", "NL"):
            finish = (begin[0], begin[1] + 1)
        else:
            finish = self.pos(end)
        self.out.append(Token(kind, string, begin, finish, start, end))

    def error(self, message, offset):
        line, col = self.pos(offset)
        if self.errors is None:
            raise PyTokenizeError(message, line, col)
        self.errors.append((line, col, message))

    # -- main loop --------------------------------------------------------------------------
    def run(self):
        text = self.text
        n = len(text)
        i = 0
        indents = [0]
        altindents = [0]
        parens = []                    # bracket stack: (char, offset)
        fstrings = []
        at_line_start = True
        continued = False
        line_has_tokens = False
        while True:
            if fstrings and fstrings[-1].modes[-1][0] in ("middle", "spec"):
                i = self.fstring_text(i, fstrings, parens)
                continue
            if at_line_start and not parens and not continued:
                at_line_start = False
                col = alt = 0
                cont_col = 0               # CPython: the first backslash continuation fixes the indentation
                line_begin = i             # the INDENT token starts on the line its text is on
                j = i
                while j < n:
                    c = text[j]
                    if c == " ":
                        col += 1
                        alt += 1
                    elif c == "\t":
                        col = (col // 8 + 1) * 8
                        alt += 1
                    elif c == "\x0c":
                        col = alt = 0
                    elif c == "\\" and j + 1 < n and text[j + 1] == "\n":
                        # indentation cannot be split over lines with backslashes (lexer.c): the column at the
                        # first one counts, and the scan goes on on the next line
                        cont_col = cont_col or col
                        j += 2
                        line_begin = j
                        if j >= n:
                            self.error("unexpected EOF while parsing", j - 1)
                        continue
                    else:
                        break
                    j += 1
                if cont_col:
                    col = alt = cont_col
                if j >= n:
                    i = j
                    break
                c = text[j]
                if c == "#" or c == "\n":
                    # blank or comment-only line: no indentation change
                    if c == "#":
                        end = text.find("\n", j)
                        end = n if end < 0 else end
                        self.emit("COMMENT", j, end)
                        j = end
                    if j < n:
                        self.emit("NL", j, j + 1)
                        j += 1
                        at_line_start = True
                    i = j
                    continue
                if col > indents[-1]:
                    if alt <= altindents[-1]:
                        self.error("inconsistent use of tabs and spaces in indentation", j)
                    if len(indents) >= MAX_INDENT:      # CPython's MAXINDENT (audit L1)
                        self.error("too many levels of indentation", i)
                    indents.append(col)
                    altindents.append(alt)
                    self.emit("INDENT", line_begin, j)
                elif col < indents[-1]:
                    while col < indents[-1]:
                        indents.pop()
                        altindents.pop()
                        self.emit("DEDENT", j, j, "")
                    if col != indents[-1]:
                        # CPython reports it at the end of the line
                        line_end = text.find("\n", j)
                        self.error("unindent does not match any outer indentation level",
                                   n if line_end < 0 else line_end)
                    elif alt != altindents[-1]:
                        self.error("inconsistent use of tabs and spaces in indentation", j)
                elif alt != altindents[-1]:
                    self.error("inconsistent use of tabs and spaces in indentation", j)
                i = j
            continued = False
            # skip whitespace
            while i < n and text[i] in " \t\x0c":
                i += 1
            if i >= n:
                break
            c = text[i]
            if c == "#":
                end = text.find("\n", i)
                end = n if end < 0 else end
                self.emit("COMMENT", i, end)
                i = end
                continue
            if c == "\n":
                if parens or (fstrings and fstrings[-1].modes[-1][0] == "expr"):
                    self.emit("NL", i, i + 1)
                elif line_has_tokens:
                    self.emit("NEWLINE", i, i + 1)
                    line_has_tokens = False
                else:
                    self.emit("NL", i, i + 1)
                i += 1
                if not parens and not (fstrings and fstrings[-1].modes[-1][0] == "expr"):
                    at_line_start = True
                continue
            if c == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    i += 2
                    continued = True
                    if i >= n:
                        self.error("unexpected EOF while parsing", i - 1)
                    continue
                self.error("unexpected character after line continuation character", i + 1)   # CPython: after the \\
                self.emit("ERRORTOKEN", i, i + 1)
                i += 1
                continue
            line_has_tokens = True
            # numbers
            if "0" <= c <= "9" or (c == "." and i + 1 < n and "0" <= text[i + 1] <= "9"):
                # ASCII digits only: "²" / "١" are not numbers (CPython: invalid character)
                match = _NUMBER.match(text, i)
                end = match.end()
                self.emit("NUMBER", i, end)
                i = end
                continue
            # strings and names
            if is_id_start(c):
                if c in "rRbBuUfF":
                    match = _PREFIX.match(text, i)
                    if match is not None and match.group(1).lower() in _VALID_PREFIX:
                        i = self.string(i, match, fstrings, parens)
                        continue
                j = i + 1
                while j < n and is_id_continue(text[j]):
                    j += 1
                self.emit("NAME", i, j)
                i = j
                continue
            if c in "'\"":
                match = _PREFIX.match(text, i)
                i = self.string(i, match, fstrings, parens)
                continue
            # operators
            op = text[i:i + 3]
            if op not in _OP3:
                op = text[i:i + 2]
                if op not in _OP2:
                    op = c
                    if op not in _OP1:
                        self.error(f"invalid character '{c}' (U+{ord(c):04X})", i)
                        self.emit("ERRORTOKEN", i, i + 1)
                        i += 1
                        continue
            if fstrings and fstrings[-1].modes[-1][0] == "expr":
                frame = fstrings[-1]
                mode = frame.modes[-1]
                if len(parens) == mode[1]:
                    if op == "}":
                        self.emit("OP", i, i + 1)
                        parens.pop()
                        frame.modes.pop()
                        if frame.modes and frame.modes[-1][0] == "spec":
                            frame.modes[-1][2] = True
                        i += 1
                        continue
                    if c == ":":   # also `{x:=10}`: the format spec is "=10"
                        self.emit("OP", i, i + 1)
                        if sum(1 for m in frame.modes if m[0] == "spec") >= MAX_SPEC_NESTING:
                            self.error("f-string: expressions nested too deeply", i)   # audit L1
                        mode[0] = "spec"
                        mode.append(False)
                        i += 1
                        continue
                    if op == "!":
                        self.emit("OP", i, i + 1)
                        i += 1
                        continue
            if op in ("(", "[", "{"):
                if len(parens) >= MAX_PAREN:         # CPython's MAXLEVEL (audit L1)
                    self.error("too many nested parentheses", i)
                parens.append((op, i))
            elif op in (")", "]", "}"):
                if parens:
                    opener, where = parens[-1]
                    if _CLOSER[opener] != op:
                        # CPython: at the closer (audit L2)
                        opener_line = self.pos(where)[0]
                        here = self.pos(i)[0]
                        self.error(f"closing parenthesis '{op}' does not match opening parenthesis '{opener}'"
                                   + (f" on line {opener_line}" if opener_line != here else ""), i)
                    parens.pop()
                else:
                    self.error(f"unmatched '{op}'", i)
            elif op == "!":
                self.error("invalid syntax", i)
            self.emit("OP", i, i + len(op))
            i += len(op)
        # end of input
        if fstrings:
            self.error("unterminated f-string literal", n)
        if parens:
            self.error(f"'{parens[-1][0]}' was never closed", parens[-1][1])
        if line_has_tokens:
            line, col = self.pos(n)
            self.out.append(Token("NEWLINE", "", (line, col), (line, col + 1), n, n))
        line = len(self.line_starts) if self.text.endswith("\n") or not self.text else len(self.line_starts) + 1
        endpos = (line, 0)
        for _ in indents[1:]:
            self.out.append(Token("DEDENT", "", endpos, endpos, n, n))
        self.out.append(Token("ENDMARKER", "", endpos, endpos, n, n))
        return self.out

    # -- strings ----------------------------------------------------------------------------
    def string(self, i, match, fstrings, parens):
        text = self.text
        n = len(text)
        prefix, quote = match.group(1), match.group(2)
        body = match.end()
        if "f" in prefix.lower():
            if len(fstrings) + 1 >= MAX_FSTRING_LEVEL:          # CPython's MAXFSTRINGLEVEL (audit L1)
                self.error("too many nested f-strings", i + len(prefix))
            self.emit("FSTRING_START", i, body)
            fstrings.append(_FString(quote, "r" in prefix.lower()))
            return body
        j = body
        while True:
            if j >= n:
                self.error("unterminated triple-quoted string literal" if len(quote) == 3
                           else "unterminated string literal", i)
                self.emit("ERRORTOKEN", i, n)
                return n
            c = text[j]
            if c == "\\":
                j += 2
                continue
            if c == "\n" and len(quote) == 1:
                self.error("unterminated string literal", i)
                self.emit("ERRORTOKEN", i, j)
                return j
            if text.startswith(quote, j):
                j += len(quote)
                break
            j += 1
        self.emit("STRING", i, j)
        return j

    def fstring_text(self, i, fstrings, parens):
        """Literal text of an f-string (``middle``) or of a format spec (``spec``)."""
        text = self.text
        n = len(text)
        frame = fstrings[-1]
        mode = frame.modes[-1]
        quote = frame.quote
        start = i
        j = i
        while True:
            if j >= n:
                self.error("unterminated f-string literal", start)
                fstrings.pop()
                return n
            c = text[j]
            if mode[0] == "middle" and text.startswith(quote, j):
                if j > start:
                    self.emit("FSTRING_MIDDLE", start, j)
                self.emit("FSTRING_END", j, j + len(quote))
                fstrings.pop()
                return j + len(quote)
            if c == "\n" and len(quote) == 1:
                if mode[0] == "spec" and not mode[2]:
                    # a newline ends a format spec (lexer.c) — not after a nested field, which ends the spec
                    # state there: back to the replacement field's expression
                    if j > start:
                        self.emit("FSTRING_MIDDLE", start, j)
                    mode[0] = "expr"
                    del mode[2:]
                    return j
                self.error("unterminated f-string literal", start)
                if j > start:
                    self.emit("FSTRING_MIDDLE", start, j)
                fstrings.pop()
                return j
            if c == "\\":
                if not frame.raw and text.startswith("N{", j + 1):
                    close = text.find("}", j)
                    j = n if close < 0 else close + 1
                    # like tokenize: the literal is split after a named escape
                    self.emit("FSTRING_MIDDLE", start, j)
                    start = j
                    continue
                # the escaped character never ends the literal, but a brace still opens / closes a field
                j += 1 if j + 1 < n and text[j + 1] in "{}" else 2
                continue
            if c == "{":
                if mode[0] == "middle" and j + 1 < n and text[j + 1] == "{":
                    # "{{": tokenize ends the middle after the first brace and skips the second
                    self.emit("FSTRING_MIDDLE", start, j + 1, text[start:j + 1])
                    j += 2
                    start = j
                    continue
                if j > start or (mode[0] == "spec" and j + 1 < n and text[j + 1] == "{"):
                    # tokenize ends the spec's text before a "{{" even when it is empty (audit L5)
                    self.emit("FSTRING_MIDDLE", start, j)
                if mode[0] == "spec":
                    mode[2] = False
                self.emit("OP", j, j + 1)
                parens.append(("{", j))
                frame.modes.append(["expr", len(parens)])
                return j + 1
            if c == "}":
                if mode[0] == "middle":
                    if j + 1 < n and text[j + 1] == "}":
                        self.emit("FSTRING_MIDDLE", start, j + 1, text[start:j + 1])
                        j += 2
                        start = j
                        continue
                    self.error("f-string: single '}' is not allowed", j)
                    j += 1
                    continue
                # end of a format spec: the field closes
                self.emit("FSTRING_MIDDLE", start, j)   # tokenize emits the spec's text even when empty
                frame.modes.pop()          # the spec
                self.emit("OP", j, j + 1)
                if parens:
                    parens.pop()
                if frame.modes and frame.modes[-1][0] == "spec":
                    frame.modes[-1][2] = True
                return j + 1
            j += 1


def generate(source, errors=None):
    """All tokens of ``source`` (a list)."""
    return _Lexer(source, errors).run()

