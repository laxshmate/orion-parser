"""Clang 18's lexer diagnostics of a file's comments (the strict analysis, Clang -std=c17 -pedantic-errors; C spec
§12.1, §12.21.3).

GCC's lexer (lexer.py) decides the tokens; Clang's reports some things GCC does not, and they are errors under
-pedantic-errors.  ``comment_diagnostics(raw, trigraphs)`` scans the text of a file the way Clang's ``Lexer`` skips
comments and literals (clang/lib/Lex/Lexer.cpp: ``getCharAndSizeSlow`` with trigraphs and escaped newlines,
``SkipLineComment``, ``SkipBlockComment``, ``LexStringLiteral`` / ``LexCharConstant``, ``LexAngledStringLiteral``
for the header name of an ``#include``, ``ReadToEndOfLine`` for ``#error`` / ``#warning``) and returns
``[(line, col, message, comment_line, comment_col)]`` in the order of the text:

* ``multi-line // comment`` (-Wcomment, an extension): a ``//`` comment whose newline is escaped (a backslash, or the
  trigraph ``??/`` when trigraphs are on, with optional white space before the newline), unless the character after
  the escaped newline(s) is ``/``, the one after it is ``/``, or it is white space and the next non-white characters
  are ``//`` — at the character before the newline (``SkipLineComment``).
* ``'/*' within block comment`` (-Wcomment, a plain warning: reported only where a diagnostic pragma made it an
  error): a ``/*`` inside a block comment that is not ``/*/`` (``SkipBlockComment``), at its slash.
* ``invalid UTF-8 in comment`` (-Winvalid-utf8, an extension): the first byte of an ill-formed UTF-8 subsequence in a
  comment.  In a ``//`` comment every run of invalid bytes is reported (a valid character or an ASCII byte ends the
  run).  In a ``/* */`` comment only the first is certain: Clang's block-comment scanner skips ASCII in 16-byte
  aligned blocks without ending the run, so whether a later run is reported depends on where the buffer lies in
  memory; the first run of each comment always is (and only the first error of a file is compared).

``comment_line`` / ``comment_col`` is where the comment begins: in a skipped group Clang lexes in raw mode and reports
none of these, except on the directive that ends the skipping (``#elif`` / ``#else`` / ``#endif`` of the outermost
skipped conditional, after its name: Clang lexes the rest of that line in normal mode).

The text is the file decoded as UTF-8 with surrogate escapes: an undecodable byte is one character U+DC80..U+DCFF
(Orion's column unit: one invalid byte is one column, as Clang counts it).
"""
from __future__ import annotations

TRIGRAPHS = {"=": "#", "(": "[", "/": "\\", ")": "]", "'": "^", "<": "{", "!": "|", ">": "}", "-": "~"}
_HWS = " \t\f\v"
_WS = " \t\f\v\n\r"


def _invalid(ch):
    return "\udc80" <= ch <= "\udcff"


class _Scan:
    def __init__(self, raw, trigraphs):
        if raw.startswith("﻿"):
            raw = raw[1:]
        self.t = raw + "\0\0\0"          # (Clang's buffer ends with a NUL: BufferEnd points at it)
        self.n = len(raw)
        self.tri = trigraphs
        starts = [0]
        i, n = 0, len(raw)
        while i < n:
            c = raw[i]
            if c == "\n":
                starts.append(i + 1)
            elif c == "\r":
                if i + 1 < n and raw[i + 1] == "\n":
                    i += 1
                starts.append(i + 1)
            i += 1
        self.starts = starts

    def place(self, p):
        from bisect import bisect_right
        k = bisect_right(self.starts, p) - 1
        return k + 1, p - self.starts[k] + 1

    def newline_size(self, p):
        """Lexer::getEscapedNewLineSize: white space then a newline (\\r\\n or \\n\\r as one) at ``p``; 0 if none."""
        t = self.t
        size = 0
        while t[p + size] in _WS:
            size += 1
            if t[p + size - 1] not in "\n\r":
                continue
            if t[p + size] in "\r\n" and t[p + size - 1] != t[p + size]:
                size += 1
            return size
        return 0

    def get(self, p):
        """Lexer::getCharAndSizeSlow: (the character at ``p`` with escaped newlines and trigraphs applied, the
        position after it)."""
        t = self.t
        while True:
            c = t[p]
            if c == "\\":
                p += 1
            elif c == "?" and self.tri and t[p + 1] == "?" and t[p + 2] in TRIGRAPHS:
                c = TRIGRAPHS[t[p + 2]]
                p += 3
                if c != "\\":
                    return c, p
            else:
                return c, p + 1
            # (a backslash, written or a trigraph: an escaped newline?)
            if t[p] not in _WS:
                return "\\", p
            size = self.newline_size(p)
            if not size:
                return "\\", p
            p += size

    def scan(self):
        out = []
        t, n = self.t, self.n
        p = 0
        bol = True              # no token yet on this line
        hashed = False          # the line began with `#` (a directive) and its name is next
        directive = None
        while p < n:
            start = p
            c, q = self.get(p)
            if c in "\n\r":
                p, bol, hashed, directive = q, True, False, None
                continue
            if c in _HWS or c == "\0":
                p = q
                continue
            if c == "/":
                c2, q2 = self.get(q)
                if c2 == "/":
                    p = self.line_comment(q2, start, out)
                    continue
                if c2 == "*":
                    p = self.block_comment(q2, start, out)
                    continue
            if c in "\"'":
                p = self.literal(q, c)
                bol = hashed = False
                continue
            if c == "#" and bol:
                bol, hashed = False, True
                p = q
                continue
            if c == "<" and directive in ("include", "include_next", "import"):
                p = self.until(q, ">")
                directive = None
                continue
            if c.isalnum() or c in "_$" or c >= "\x80":
                word = []
                while c.isalnum() or c in "_$" or (c >= "\x80" and not _invalid(c)):
                    word.append(c)
                    p = q
                    c, q = self.get(p)
                if not word:            # (an invalid byte alone)
                    p = q
                if hashed:
                    directive = "".join(word)
                    if directive in ("error", "warning"):
                        p = self.until(p, None)          # (ReadToEndOfLine: no comment is lexed)
                bol = hashed = False
                continue
            p = q
            bol = hashed = False
        return out

    def until(self, p, close):
        """The characters up to ``close`` (included) or the newline (not included)."""
        while True:
            c, q = self.get(p)
            if c in "\n\r" or (c == "\0" and p >= self.n):
                return p
            p = q
            if c == close:
                return p

    def literal(self, p, quote):
        """Lexer::LexStringLiteral / LexCharConstant from after the opening quote: the position after the token
        (an unterminated one ends before the newline)."""
        while True:
            c, q = self.get(p)
            if c == "\\":
                p = q
                c, q = self.get(p)
            if c in "\n\r" or (c == "\0" and p >= self.n):
                return p
            p = q
            if c == quote:
                return p

    def line_comment(self, p, start, out):
        """Lexer::SkipLineComment from after the `//`: the position of the newline that ends the comment."""
        t, n = self.t, self.n
        where = self.place(start)
        reported = False         # UnicodeDecodingAlreadyDiagnosed
        while True:
            c = t[p]
            while c < "\x80" and c != "\0" and c not in "\n\r":
                p += 1
                c = t[p]
                reported = False
            if c >= "\x80":
                if _invalid(c):
                    if not reported:
                        out.append((*self.place(p), "invalid UTF-8 in comment", *where))
                    reported = True
                else:
                    reported = False
                p += 1
                continue
            next_line = p
            if c != "\0":
                # a newline: escaped?
                e = p - 1
                while e >= 0 and t[e] in _HWS:
                    e -= 1
                if e >= 0 and t[e] == "\\":
                    p = e
                elif self.tri and e >= 2 and t[e] == "/" and t[e - 1] == "?" and t[e - 2] == "?":
                    p = e - 2
                else:
                    break
            old = p
            c, p = self.get(p)
            if c != "\0" and p == old + 1:
                p = next_line
                break
            if p != old + 1 and c != "/" and (p == n + 1 or t[p] != "/"):
                for k in range(old, p):
                    if t[k] in "\n\r":
                        quiet = False
                        if c in _WS:
                            f = p
                            while t[f] in _WS:
                                f += 1
                            quiet = t[f] == "/" and t[f + 1] == "/"
                        if not quiet:
                            out.append((*self.place(k - 1), "multi-line // comment", *where, k - 1))
                        break
            if c in "\n\r" or p == n + 1:
                p -= 1
                break
        return p

    def block_comment(self, p, start, out):
        """Lexer::SkipBlockComment from after the `/*`: the position after the comment."""
        t, n = self.t, self.n
        where = self.place(start)
        reported = False
        c, p = self.get(p)
        if c == "\0" and p == n + 1:
            return n
        if c == "/":
            c = t[p]
            p += 1
        while True:
            while c != "/" and c != "\0":
                if c >= "\x80":
                    if _invalid(c):
                        if not reported:
                            out.append((*self.place(p - 1), "invalid UTF-8 in comment", *where))
                        reported = True   # (Clang's aligned fast path may not end the run: see the module doc)
                    else:
                        reported = False
                c = t[p]
                p += 1
            if c == "/":
                if t[p - 2] == "*":
                    return p
                if t[p - 2] in "\n\r" and self.escaped_end(p - 2):
                    return p
                if t[p] == "*" and t[p + 1] != "/":
                    # (a `/*` inside the comment, not `/*/`: -Wcomment, a warning; audit9 W 7)
                    out.append((*self.place(p - 1), "'/*' within block comment", *where, p - 1))
            elif c == "\0" and p == n + 1:
                return n
            c = t[p]
            p += 1

    def escaped_end(self, p):
        """isEndOfBlockCommentWithEscapedNewLine: the newline at ``p`` (before a `/`) is escaped and a `*` is
        before the escape (``*\\<newline>/``, ``*??/<newline>/``, several escaped newlines in a row)."""
        t = self.t
        while True:
            # skip the newline (\r\n / \n\r as one) backwards
            if t[p] == "\n" or t[p] == "\r":
                if p > 0 and t[p - 1] in "\n\r" and t[p - 1] != t[p]:
                    p -= 1
            p -= 1
            while p >= 0 and t[p] in _HWS:
                p -= 1
            if p >= 0 and t[p] == "\\":
                p -= 1
            elif self.tri and p >= 2 and t[p] == "/" and t[p - 1] == "?" and t[p - 2] == "?":
                p -= 3
            else:
                return False
            if p < 0:
                return False
            if t[p] == "*":
                return True
            if t[p] not in "\n\r":
                return False


def comment_diagnostics(raw, trigraphs=True):
    return _Scan(raw, trigraphs).scan()
