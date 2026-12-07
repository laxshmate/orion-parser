"""Translation phases 1-3 of C17 (GNU cpp flavour): trigraphs, line splicing, comments, pp-tokens.

``lex_text`` turns the contents of a file into logical lines of raw tokens
``(kind, text, line, col, flags, offset)`` where ``line``/``col`` are physical (the position of the
first character in the file as written, before splicing and trigraph replacement) and ``offset``
indexes the logical text (after phases 1-2), which is kept for header names and directive text.
"""
from __future__ import annotations

from bisect import bisect_right
import re

from .tokens import BOL, CHAR, DIGRAPH, IDENT, NUMBER, OTHER, PREV_WHITE, PUNCT, STRING

TRIGRAPHS = {"=": "#", "(": "[", "/": "\\", ")": "]", "'": "^", "<": "{", "!": "|", ">": "}", "-": "~"}
_TRIGRAPH = re.compile(r"\?\?([=(/)'<!>-])")
_SPLICE = re.compile(r"\\[ \t\f\v]*\n")

_PUNCT = (r"%:%:|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\#\#|<:|:>|<%|%>|%:"
          r"|[\[\](){}.&*+\-~!/%<>^|?:;=,\#]")
_IDCHARS = r"\w$\x80-\U0010FFFF"
# Literals before identifiers (L"x", u8"x"), comments before punctuators, numbers before ".".
_LEX = re.compile(
    r'(?P<str>(?:u8|[uUL])?"(?:[^"\\\n]|\\.)*")'
    r"|(?P<chr>[uUL]?'(?:[^'\\\n]|\\.)*')"
    r'|(?P<ustr>(?:u8|[uUL])?"[^\n]*|[uUL]?' + r"'[^\n]*)"
    r"|(?P<id>[A-Za-z_$\x80-\U0010FFFF][" + _IDCHARS + r"]*)"
    r"|(?P<ws>[ \t\f\v\x00]+)"
    r"|(?P<nl>\n)"
    r"|(?P<bc>/\*(?s:.*?)\*/)"
    r"|(?P<lc>//[^\n]*)"
    r"|(?P<ubc>/\*(?s:.*))"
    r"|(?P<num>\.?[0-9](?:[eEpP][+-]|[" + _IDCHARS + r".])*)"
    r"|(?P<pun>" + _PUNCT + r")"
    r"|(?P<oth>.)")
_DIGRAPHS = frozenset(("<:", ":>", "<%", "%>", "%:", "%:%:"))
_KINDS = {"id": IDENT, "pun": PUNCT, "num": NUMBER, "str": STRING, "chr": CHAR}


class LexedFile:
    """Raw tokens of one file, by logical line (cached per file contents)."""
    __slots__ = ("text", "lines", "ends", "pends", "diags", "directives", "nphys", "guard")

    def __init__(self, text, lines, ends, pends, diags, directives, nphys):
        self.text = text
        self.lines = lines
        self.ends = ends
        self.pends = pends    # physical line on which each logical line ends
        self.diags = diags
        self.directives = directives
        self.nphys = nphys
        self.guard = None     # cached include-guard analysis


def _clean(raw):
    """Phases 1-2. Returns (logical text, line map or None, diagnostics, physical line count)."""
    if raw.startswith("﻿"):
        raw = raw[1:]
    if "\r" in raw:
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    diags = []
    if raw and not raw.endswith("\n"):
        raw += "\n"
    nphys = raw.count("\n")
    has_tri = "??" in raw and _TRIGRAPH.search(raw) is not None
    if not has_tri and ("\\" not in raw or _SPLICE.search(raw) is None):
        return raw, None, diags, nphys
    phys = raw.split("\n")
    if phys and phys[-1] == "":
        phys.pop()
    out = []
    first_phys = [0]          # logical line (1-based) -> physical line of its first character
    segs = {}                 # logical line -> [(logical col0, physical line, physical col0), ...]
    cur = []                  # segments of the logical line being built
    lcol = 0                  # logical column (0-based) inside the current logical line
    anomalous = False
    line_anom = False         # the current logical line has a splice or a trigraph
    open_line = False         # a logical line is in progress (continued by a splice)
    for index, line in enumerate(phys):
        pline = index + 1
        if not open_line:
            first_phys.append(pline)
            open_line = True
        cur.append((lcol, pline, 0))
        if has_tri and "??" in line:
            pieces = []
            last = 0
            for m in _TRIGRAPH.finditer(line):
                pieces.append(line[last:m.start()])
                pieces.append(TRIGRAPHS[m.group(1)])
                lcol += m.start() - last + 1
                cur.append((lcol, pline, m.end()))
                last = m.end()
                anomalous = line_anom = True
            if pieces:
                pieces.append(line[last:])
                lcol += len(line) - last
                line = "".join(pieces)
            else:
                lcol += len(line)
        else:
            lcol += len(line)
        stripped = line.rstrip(" \t\f\v")
        if stripped.endswith("\\"):
            if len(stripped) != len(line):
                diags.append((pline, len(stripped), "warning", "backslash and newline separated by space"))
            removed = len(line) - len(stripped) + 1
            out.append(stripped[:-1])
            lcol -= removed
            anomalous = line_anom = True
            while len(cur) > 1 and cur[-1][1] == pline and cur[-1][0] >= lcol:
                cur.pop()          # segments that began inside the removed backslash(-space)
            if pline == len(phys):
                diags.append((pline, len(stripped), "warning", "backslash-newline at end of file"))
                out.append("\n")
                segs[len(first_phys) - 1] = cur
                cur = []
                lcol = 0
                open_line = line_anom = False
            continue
        out.append(line)
        out.append("\n")
        if line_anom or len(cur) > 1:
            segs[len(first_phys) - 1] = cur
        cur = []
        lcol = 0
        open_line = line_anom = False
    if not anomalous:
        return raw, None, diags, nphys
    return "".join(out), (first_phys, segs), diags, nphys


def _mapper(fix):
    first_phys, segs = fix

    def where(lline, lcol0):
        seg = segs.get(lline)
        if seg is None:
            return first_phys[lline], lcol0 + 1
        keys = [s[0] for s in seg]
        s = seg[bisect_right(keys, lcol0) - 1]
        return s[1], s[2] + (lcol0 - s[0]) + 1
    return where


def lex_text(raw):
    """Lex a whole file (``str``; undecodable bytes are expected as surrogate escapes)."""
    text, fix, diags, nphys = _clean(raw)
    where = _mapper(fix) if fix is not None else None
    lines = []
    ends = []
    pends = []
    directives = []
    cur = []
    line = 1                  # logical line
    line_start = 0
    white = False
    bol = True
    append = cur.append
    for m in _LEX.finditer(text):
        k = m.lastgroup
        if k == "id":
            kind = IDENT
        elif k == "ws":
            white = True
            continue
        elif k == "pun":
            kind = PUNCT
        elif k == "nl":
            lines.append(cur)
            ends.append(m.start())
            pends.append(where(line, m.start() - line_start)[0] if where else line)
            if cur and (cur[0][1] == "#" or cur[0][1] == "%:"):
                directives.append(len(lines) - 1)
            cur = []
            append = cur.append
            line += 1
            line_start = m.end()
            white = False
            bol = True
            continue
        elif k == "num":
            kind = NUMBER
        elif k == "str":
            kind = STRING
        elif k == "chr":
            kind = CHAR
        elif k == "bc" or k == "lc" or k == "ubc":
            s, e = m.span()
            if k == "ubc":
                ln, col = where(line, s - line_start) if where else (line, s - line_start + 1)
                diags.append((ln, col, "error", "unterminated comment"))
            n = text.count("\n", s, e)
            if n:
                line += n
                line_start = text.rfind("\n", s, e) + 1
            white = True
            continue
        elif k == "ustr":
            kind = OTHER
            s = m.start()
            ln, col = where(line, s - line_start) if where else (line, s - line_start + 1)
            q = m.group()
            term = q.lstrip("uUL8")[0]
            diags.append((ln, col, "pedwarn", "missing terminating %s character" % term))
        else:
            kind = OTHER
        s = m.start()
        t = m.group()
        flags = (PREV_WHITE if white else 0) | (BOL if bol else 0)
        if kind == PUNCT and t in _DIGRAPHS:
            flags |= DIGRAPH
        if where is None:
            append((kind, t, line, s - line_start + 1, flags, s))
        else:
            ln, col = where(line, s - line_start)
            append((kind, t, ln, col, flags, s))
        white = False
        bol = False
    if cur:
        lines.append(cur)
        ends.append(len(text))
        pends.append(nphys)
        if cur[0][1] == "#" or cur[0][1] == "%:":
            directives.append(len(lines) - 1)
    return LexedFile(text, lines, ends, pends, diags, directives, nphys)


def lex_string(text):
    """Lex ``text`` as pp-tokens; returns [(kind, text, flags, start, end)] (used by _Pragma)."""
    out = []
    white = False
    for m in _LEX.finditer(text):
        k = m.lastgroup
        if k in ("ws", "bc", "lc", "ubc", "nl"):
            white = True
            continue
        kind = _KINDS.get(k, OTHER)
        t = m.group()
        flags = PREV_WHITE if white else 0
        if kind == PUNCT and t in _DIGRAPHS:
            flags |= DIGRAPH
        out.append((kind, t, flags, m.start(), m.end()))
        white = False
    return out


def paste_lex(text):
    """The single token ``text`` lexes to, as (kind, flags), or None if it is not exactly one token."""
    m = _LEX.match(text)
    if m is None or m.end() != len(text):
        return None
    k = m.lastgroup
    if k in ("ws", "bc", "lc", "ubc", "nl", "ustr"):
        return None
    kind = _KINDS.get(k, OTHER)
    return kind, (DIGRAPH if kind == PUNCT and text in _DIGRAPHS else 0)
