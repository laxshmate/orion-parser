"""Translation phases 1-3 of C (GNU cpp flavour): trigraphs, line splicing, comments, pp-tokens.

``lex_text`` turns the contents of a file into logical lines of raw tokens
``(kind, text, line, col, flags, offset)`` where ``line``/``col`` are physical (the position of the
first character in the file as written, before splicing and trigraph replacement) and ``offset``
indexes the logical text (after phases 1-2), which is kept for header names and directive text.

What is lexed depends on the language standard (:class:`LexOptions`, see std.py): trigraphs, ``//``
comments in C90, digraphs, ``p+`` in pp-numbers, extended identifiers (UCNs and UTF-8), ``u""``/``u8''``
prefixes and GNU raw strings.  The ``text`` of an identifier is the spelling GNU cpp prints: every
non-ASCII character as ``\\UXXXXXXXX`` (``\\u0024`` is ``$``); the original spelling is kept in
``LexedFile.spellings`` (by offset) when it differs.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import re
from typing import NamedTuple
import unicodedata

from .tokens import BOL, CHAR, DIGRAPH, IDENT, NUMBER, OTHER, PREV_WHITE, PUNCT, STRING

TRIGRAPHS = {"=": "#", "(": "[", "/": "\\", ")": "]", "'": "^", "<": "{", "!": "|", ">": "}", "-": "~"}
_TRIGRAPH = re.compile(r"\?\?([=(/)'<!>-])")
_SPLICE = re.compile(r"\\[ \t\f\v]*\n")


class LexOptions(NamedTuple):
    """What the lexer accepts (cpplib's per-language options; see std.py).  The default is ``-std=c17``."""
    trigraphs: bool = True            # ??= -> # (ISO modes); otherwise kept, with a warning
    c90_comments: bool = False        # // is an error (C90/C94); two '/' in a directive or before '*'
    track_cxx_comments: bool = False  # record where // comments are (C90, C94, gnu89 -pedantic)
    digraphs: bool = True             # <: :> <% %> %: %:%:
    xnum: bool = True                 # p+ / P- inside pp-numbers (C99 hexadecimal floats)
    xid: bool = True                  # extended identifiers: UCNs and UTF-8 letters
    uliterals: bool = True            # u"" U"" u8"" u'' U''
    u8char: bool = False              # u8'' (C2X)
    raw: bool = False                 # R"delim(...)delim" (GNU C99 and later)
    id_ranges: str = "c11"            # letters allowed in identifiers: "c11" (C11 Annex D; also GCC's union
                                      # of all sets without -pedantic) or "c99" (C99 Annex D: -pedantic C99)
    id_start: str = "c11"             # not as first character: "c11" (D.2 combining marks) / "c99" (digits)


DEFAULT = LexOptions()

# C11 Annex D (GCC accepts the union of the C99/C11/C++ sets without -pedantic; for C it is this one):
# D.1 may appear in identifiers, D.2 not as the first character.
_ID_RANGES = (
    (0xA8, 0xA8), (0xAA, 0xAA), (0xAD, 0xAD), (0xAF, 0xAF), (0xB2, 0xB5), (0xB7, 0xBA),
    (0xBC, 0xBE), (0xC0, 0xD6), (0xD8, 0xF6), (0xF8, 0x167F), (0x1681, 0x180D), (0x180F, 0x1FFF),
    (0x200B, 0x200D), (0x202A, 0x202E), (0x203F, 0x2040), (0x2054, 0x2054), (0x2060, 0x206F),
    (0x2070, 0x218F), (0x2460, 0x24FF), (0x2776, 0x2793), (0x2C00, 0x2DFF), (0x2E80, 0x2FFF),
    (0x3004, 0x3007), (0x3021, 0x302F), (0x3031, 0x303F), (0x3040, 0xD7FF),
    (0xF900, 0xFD3D), (0xFD40, 0xFDCF), (0xFDF0, 0xFE44), (0xFE47, 0xFFFD),
) + tuple((p << 16, (p << 16) | 0xFFFD) for p in range(1, 15))
_NONINITIAL = ((0x300, 0x36F), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF), (0xFE20, 0xFE2F))


def _ranges(text):
    out = []
    for item in text.split():
        lo, _, hi = item.partition("-")
        out.append((int(lo, 16), int(hi or lo, 16)))
    return tuple(out)


# C99 Annex D (GCC with -pedantic in C99 / gnu99); the digits may not begin an identifier.
_C99_DIGITS = _ranges("""0660-0669 06F0-06F9 0966-096F 09E6-09EF 0A66-0A6F 0AE6-0AEF 0B66-0B6F 0BE7-0BEF 0C66-0C6F
0CE6-0CEF 0D66-0D6F 0E50-0E59 0ED0-0ED9 0F20-0F33""")
_C99_RANGES = _ranges("""00AA 00BA 00C0-00D6 00D8-00F6 00F8-01F5 01FA-0217 0250-02A8 1E00-1E9B 1EA0-1EF9 207F
0386 0388-038A 038C 038E-03A1 03A3-03CE 03D0-03D6 03DA 03DC 03DE 03E0 03E2-03F3 1F00-1F15 1F18-1F1D 1F20-1F45
1F48-1F4D 1F50-1F57 1F59 1F5B 1F5D 1F5F-1F7D 1F80-1FB4 1FB6-1FBC 1FC2-1FC4 1FC6-1FCC 1FD0-1FD3 1FD6-1FDB
1FE0-1FEC 1FF2-1FF4 1FF6-1FFC 0401-040C 040E-044F 0451-045C 045E-0481 0490-04C4 04C7-04C8 04CB-04CC 04D0-04EB
04EE-04F5 04F8-04F9 0531-0556 0561-0587 05B0-05B9 05BB-05BD 05BF 05C1-05C2 05D0-05EA 05F0-05F2 0621-063A
0640-0652 0670-06B7 06BA-06BE 06C0-06CE 06D0-06DC 06E5-06E8 06EA-06ED 0901-0903 0905-0939 093E-094D 0950-0952
0958-0963 0981-0983 0985-098C 098F-0990 0993-09A8 09AA-09B0 09B2 09B6-09B9 09BE-09C4 09C7-09C8 09CB-09CD
09DC-09DD 09DF-09E3 09F0-09F1 0A02 0A05-0A0A 0A0F-0A10 0A13-0A28 0A2A-0A30 0A32-0A33 0A35-0A36 0A38-0A39
0A3E-0A42 0A47-0A48 0A4B-0A4D 0A59-0A5C 0A5E 0A74 0A81-0A83 0A85-0A8B 0A8D 0A8F-0A91 0A93-0AA8 0AAA-0AB0
0AB2-0AB3 0AB5-0AB9 0ABD-0AC5 0AC7-0AC9 0ACB-0ACD 0AD0 0AE0 0B01-0B03 0B05-0B0C 0B0F-0B10 0B13-0B28 0B2A-0B30
0B32-0B33 0B36-0B39 0B3E-0B43 0B47-0B48 0B4B-0B4D 0B5C-0B5D 0B5F-0B61 0B82-0B83 0B85-0B8A 0B8E-0B90 0B92-0B95
0B99-0B9A 0B9C 0B9E-0B9F 0BA3-0BA4 0BA8-0BAA 0BAE-0BB5 0BB7-0BB9 0BBE-0BC2 0BC6-0BC8 0BCA-0BCD 0C01-0C03
0C05-0C0C 0C0E-0C10 0C12-0C28 0C2A-0C33 0C35-0C39 0C3E-0C44 0C46-0C48 0C4A-0C4D 0C60-0C61 0C82-0C83 0C85-0C8C
0C8E-0C90 0C92-0CA8 0CAA-0CB3 0CB5-0CB9 0CBE-0CC4 0CC6-0CC8 0CCA-0CCD 0CDE 0CE0-0CE1 0D02-0D03 0D05-0D0C
0D0E-0D10 0D12-0D28 0D2A-0D39 0D3E-0D43 0D46-0D48 0D4A-0D4D 0D60-0D61 0E01-0E3A 0E40-0E5B 0E81-0E82 0E84
0E87-0E88 0E8A 0E8D 0E94-0E97 0E99-0E9F 0EA1-0EA3 0EA5 0EA7 0EAA-0EAB 0EAD-0EAE 0EB0-0EB9 0EBB-0EBD 0EC0-0EC4
0EC6 0EC8-0ECD 0EDC-0EDD 0F00 0F18-0F19 0F35 0F37 0F39 0F3E-0F47 0F49-0F69 0F71-0F84 0F86-0F8B 0F90-0F95 0F97
0F99-0FAD 0FB1-0FB7 0FB9 10A0-10C5 10D0-10F6 3041-3093 309B-309C 30A1-30F6 30FB-30FC 3105-312C 4E00-9FA5
AC00-D7A3 00B5 00B7 02B0-02B8 02BB 02BD-02C1 02D0-02D1 02E0-02E4 037A 0559 093D 0B3D 1FBE 203F-2040 2102 2107
210A-2113 2115 2118-211D 2124 2126 2128 212A-2131 2133-2138 2160-2182 3005-3007 3021-3029""") + _C99_DIGITS
_TABLES = {"c11": _ID_RANGES, "c99": _C99_RANGES}
_STARTS = {"c11": _NONINITIAL, "c99": _C99_DIGITS}


def _class(ranges):
    return "".join("\\U%08x" % lo if lo == hi else "\\U%08x-\\U%08x" % (lo, hi) for lo, hi in ranges)


_ID_CLASS = _class(_ID_RANGES)
_UCN_RE = r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}"
_UCN = re.compile(_UCN_RE)


def id_valid(cp, opts=None):
    """0: not allowed in an identifier, 1: allowed, 2: allowed but not as the first character."""
    ranges = _TABLES[opts.id_ranges] if opts is not None else _ID_RANGES
    if not any(lo <= cp <= hi for lo, hi in ranges):
        return 0
    start = _STARTS[opts.id_start] if opts is not None else _NONINITIAL
    return 2 if any(lo <= cp <= hi for lo, hi in start) else 1


def ucn_spelling(name):
    """How GNU cpp prints an identifier: every non-ASCII character as \\UXXXXXXXX (cpp_output_token)."""
    if name.isascii():
        return name
    return "".join(c if c < "\x80" else "\\U%08x" % ord(c) for c in name)


def identifier_name(text):
    """The identifier as UTF-8 text (``\\U000000e9`` -> ``é``)."""
    if "\\" not in text:
        return text
    return _UCN.sub(lambda m: chr(int(m.group()[2:], 16)), text)


_PUNCT_ALL = (r"%:%:|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\#\#|<:|:>|<%|%>|%:"
              r"|[\[\](){}.&*+\-~!/%<>^|?:;=,\#]")
_PUNCT_NODIGRAPH = (r"\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\#\#"
                    r"|[\[\](){}.&*+\-~!/%<>^|?:;=,\#]")


def _build(opts):
    """The token regex of one set of options (literals before identifiers, comments before punctuators,
    numbers before ".")."""
    if opts.xid:
        cls = _ID_CLASS if opts.id_ranges == "c11" else _class(_C99_RANGES)
        idstart = r"[A-Za-z_$" + cls + r"]|" + _UCN_RE
        idcont = r"[A-Za-z0-9_$" + cls + r"]|" + _UCN_RE
        numcont = r"[A-Za-z0-9_.$" + cls + r"]|" + _UCN_RE
    else:
        idstart = r"[A-Za-z_$]"
        idcont = r"[A-Za-z0-9_$]"
        numcont = r"[A-Za-z0-9_.$]"
    sprefix = r"(?:u8|[uUL])?" if opts.uliterals else r"L?"
    cprefix = (r"(?:u8|[uUL])?" if opts.u8char else r"[uUL]?") if opts.uliterals else r"L?"
    exp = r"[eEpP][+-]" if opts.xnum else r"[eE][+-]"
    parts = []
    if opts.raw:
        parts.append(r'(?P<raw>(?:u8|[uUL])?R"(?P<rd>[^ ()\\\t\v\f\n]{0,16})\((?s:.*?)\)(?P=rd)")')
    parts += [
        r'(?P<str>' + sprefix + r'"(?:[^"\\\n]|\\.)*")',
        r"(?P<chr>" + cprefix + r"'(?:[^'\\\n]|\\.)*')",
        r'(?P<ustr>' + sprefix + r'"[^\n]*|' + cprefix + r"'[^\n]*)",
        r"(?P<id>(?:" + idstart + r")(?:" + idcont + r")*)",
        r"(?P<ws>[ \t\f\v\x00]+)",
        r"(?P<nl>\n)",
        r"(?P<bc>/\*(?s:.*?)\*/)",
        r"(?P<lc>//[^\n]*)",
        r"(?P<ubc>/\*(?s:.*))",
        r"(?P<num>\.?[0-9](?:" + exp + r"|" + numcont + r")*)",
        r"(?P<pun>" + (_PUNCT_ALL if opts.digraphs else _PUNCT_NODIGRAPH) + r")",
        r"(?P<oth>.)",
    ]
    return re.compile("|".join(parts))


_REGEXES = {}


def _regex(opts):
    rx = _REGEXES.get(opts)
    if rx is None:
        rx = _REGEXES[opts] = _build(opts)
    return rx


_LEX = _regex(DEFAULT)
_DIGRAPHS = frozenset(("<:", ":>", "<%", "%>", "%:", "%:%:"))
_KINDS = {"id": IDENT, "pun": PUNCT, "num": NUMBER, "str": STRING, "chr": CHAR, "raw": STRING}


class LexedFile:
    """Raw tokens of one file, by logical line (cached per file contents and options).

    ``diags``: (line, col, severity, message) reported whenever the file is read (even in skipped groups,
    like cpplib's lexer); ``line_diags``: {logical line index: [...]} reported only when that line is not
    skipped (``\\`x' is not in NFC``); ``cxx_comments``: {logical line index: (line, col)} of the first
    ``//`` comment of the line (only with ``track_cxx_comments``); ``spellings``: {offset: spelling as
    written} of the identifiers whose ``text`` differs from it (UCNs, UTF-8).
    """
    __slots__ = ("text", "lines", "ends", "pends", "diags", "directives", "nphys", "guard", "line_diags",
                 "cxx_comments", "spellings", "ecols", "c90_skip", "fix")

    def __init__(self, text, lines, ends, pends, diags, directives, nphys):
        self.text = text
        self.lines = lines
        self.ends = ends
        self.pends = pends    # physical line on which each logical line ends
        self.diags = diags
        self.directives = directives
        self.nphys = nphys
        self.guard = None     # cached include-guard analysis
        self.c90_skip = None  # C90: {logical line index: what its `//` is when the line is skipped} (see lex_text)
        self.line_diags = None
        self.cxx_comments = None
        self.spellings = None
        self.ecols = None     # physical column of the newline that ends each logical line (cpplib's EOF token)
        self.fix = None       # where the logical text's characters are written, when splices / trigraphs move them

    def place(self, offset):
        """(physical line, column) of the character at ``offset`` of the logical text (after line splices and
        trigraphs): a place inside a token that a splice or a trigraph moved (spec §12.21.3)."""
        text = self.text
        line = text.count("\n", 0, offset) + 1
        col0 = offset - (text.rfind("\n", 0, offset) + 1)
        if self.fix is None:
            return line, col0 + 1
        return _mapper(self.fix)(line, col0)


def _clean(raw, trigraphs=True):
    """Phases 1-2. Returns (logical text, line map or None, diagnostics, physical line count, spaces): ``spaces`` =
    [(offset in the logical text, diagnostic)] of the "backslash and newline separated by space" warnings, which
    cpplib gives only outside comments (_cpp_process_line_notes with in_comment: lex_text drops those in one)."""
    if raw.startswith("﻿"):
        raw = raw[1:]
    if "\r" in raw:
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    diags = []
    appended = False
    if raw and not raw.endswith("\n"):
        raw += "\n"
        appended = True
    nphys = raw.count("\n")
    has_tri = trigraphs and "??" in raw and _TRIGRAPH.search(raw) is not None
    if not has_tri and ("\\" not in raw or _SPLICE.search(raw) is None):
        return raw, None, diags, nphys, ()
    phys = raw.split("\n")
    if phys and phys[-1] == "":
        phys.pop()
    out = []
    olen = 0                  # length of the logical text so far
    spaces = []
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
        if stripped.endswith("\\") and not (appended and pline == len(phys)):
            # (a backslash that is the very last character of the file splices nothing: GCC keeps it)
            if len(stripped) != len(line):
                diags.append((pline, len(stripped), "warning", "backslash and newline separated by space"))
                spaces.append((olen + len(stripped) - 1, diags[-1]))
            removed = len(line) - len(stripped) + 1
            out.append(stripped[:-1])
            olen += len(stripped) - 1
            lcol -= removed
            anomalous = line_anom = True
            while len(cur) > 1 and cur[-1][1] == pline and cur[-1][0] >= lcol:
                cur.pop()          # segments that began inside the removed backslash(-space)
            if pline == len(phys):
                # GCC 11 warns only when the file really ends with backslash-newline (not when the
                # backslash is its last character)
                if not appended:
                    diags.append((pline, len(stripped), "pedwarn", "backslash-newline at end of file"))
                out.append("\n")
                olen += 1
                segs[len(first_phys) - 1] = cur
                cur = []
                lcol = 0
                open_line = line_anom = False
            continue
        out.append(line)
        out.append("\n")
        olen += len(line) + 1
        if line_anom or len(cur) > 1:
            segs[len(first_phys) - 1] = cur
        cur = []
        lcol = 0
        open_line = line_anom = False
    if not anomalous:
        return raw, None, diags, nphys, spaces
    return "".join(out), (first_phys, segs), diags, nphys, spaces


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


def _identifier(t, pos, diags, opts=None):
    """Canonical text of an identifier with UCNs or UTF-8 (GCC's node name, printed with \\U escapes).
    ``pos(i)`` -> (line, col) of character ``i`` of the spelling; errors go to ``diags``, at the start of the
    identifier (the place cpplib gives the token being lexed)."""
    chars = []
    i, n = 0, len(t)
    while i < n:
        c = t[i]
        if c == "\\":
            m = _UCN.match(t, i)
            ucn = m.group()
            v = int(ucn[2:], 16)
            if (v < 0xA0 and v not in (0x24, 0x40, 0x60)) or 0xD800 <= v <= 0xDFFF or v > 0x10FFFF:
                diags.append((*pos(0), "error", "%s is not a valid universal character" % ucn))
                if v > 0x10FFFF:
                    v = 1
            elif v != 0x24:
                valid = id_valid(v, opts)
                if valid == 0:
                    diags.append((*pos(0), "error", "universal character %s is not valid in an identifier" % ucn))
                elif valid == 2 and not chars:
                    diags.append((*pos(0), "error",
                                  "universal character %s is not valid at the start of an identifier" % ucn))
            chars.append(chr(v))
            i = m.end()
            continue
        if c >= "\x80" and not chars and id_valid(ord(c), opts) == 2:
            diags.append((*pos(0), "error", "extended character %s is not valid at the start of an identifier" % c))
        chars.append(c)
        i += 1
    return "".join(chars)


def lex_text(raw, opts=DEFAULT):
    """Lex a whole file (``str``; undecodable bytes are expected as surrogate escapes)."""
    text, fix, diags, nphys, spaces = _clean(raw, opts.trigraphs)
    where = _mapper(fix) if fix is not None else None
    match = _regex(opts).match
    c90 = opts.c90_comments
    track = opts.track_cxx_comments
    lines = []
    ends = []
    pends = []
    ecols = []
    directives = []
    cur = []
    line = 1                  # logical line
    line_start = 0
    white = False
    bol = True
    append = cur.append
    comments = [] if not opts.trigraphs and "??" in text else None
    raw_spans = []            # GNU raw strings: no trigraph warning inside (cpplib)
    line_diags = None
    cxx = None
    c90_skip = None
    spellings = None
    pos = 0
    end = len(text)
    while pos < end:
        m = match(text, pos)
        pos = m.end()
        k = m.lastgroup
        if k == "id":
            kind = IDENT
        elif k == "ws":
            white = True
            if "\x00" in m.group():
                s = m.start()
                diags.append((*(where(line, s - line_start) if where else (line, s - line_start + 1)), "warning",
                              "null character(s) ignored"))
            continue
        elif k == "pun":
            kind = PUNCT
        elif k == "nl":
            lines.append(cur)
            ends.append(m.start())
            if where:
                pl, pc = where(line, m.start() - line_start)
            else:
                pl, pc = line, m.start() - line_start + 1
            pends.append(pl)
            ecols.append(pc)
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
        elif k == "str" or k == "raw":
            kind = STRING
            if "\x00" in m.group():
                line_diags = _nul_in_literal(line_diags, len(lines), where, line, line_start, m.start())
        elif k == "chr":
            kind = CHAR
            if "\x00" in m.group():
                line_diags = _nul_in_literal(line_diags, len(lines), where, line, line_start, m.start())
        elif k == "bc" or k == "lc" or k == "ubc":
            s, e = m.span()
            if k == "lc" and (c90 or track):
                if c90 and (text.startswith("*", s + 2) or (cur and cur[0][1] == "#")):
                    # C90: not a comment in a directive or before '*' (cpplib lexes a '/')
                    pos = s + 1
                    flags = (PREV_WHITE if white else 0) | (BOL if bol else 0)
                    ln, col = where(line, s - line_start) if where else (line, s - line_start + 1)
                    append((PUNCT, "/", ln, col, flags, s))
                    white = False
                    bol = False
                    continue
                if cxx is None:
                    cxx = {}
                index = len(lines)
                if index not in cxx:
                    cxx[index] = where(line, s - line_start) if where else (line, s - line_start + 1)
                if c90 and index not in (c90_skip or {}):
                    # cpplib in C90 / C94 reads `//` in a skipped group as two `/`: what follows is lexed — a `"`
                    # or `'` starts a literal, a `/*` a comment that may run over the next lines (the next
                    # directive is then not seen); recorded here, used when the line is skipped
                    found = _c90_skipped_comment(text, s + 1, e)
                    if found is not None:
                        if c90_skip is None:
                            c90_skip = {}
                        kind_, at, stop = found
                        place = where(line, at - line_start) if where else (line, at - line_start + 1)
                        c90_skip[index] = [kind_, place, stop, text[at]]
            if k == "ubc":
                ln, col = where(line, s - line_start) if where else (line, s - line_start + 1)
                diags.append((ln, col, "error", "unterminated comment"))
            if comments is not None:
                comments.append((s, e))
            if spaces:
                # (cpplib: no "backslash and newline separated by space" for a splice inside a comment)
                drop = [d for o, d in spaces if s < o <= e]
                if drop:
                    diags[:] = [d for d in diags if not any(d is x for x in drop)]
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
            ln, col = line, s - line_start + 1
        else:
            ln, col = where(line, s - line_start)
        if kind == IDENT and not (t.isascii() and "\\" not in t):
            ls = line_start
            lno = line

            def at(i, _s=s, _ls=ls, _l=lno):
                return where(_l, _s + i - _ls) if where else (_l, _s + i - _ls + 1)
            name = _identifier(t, at, diags, opts)
            canon = ucn_spelling(name)
            if not unicodedata.is_normalized("NFC", name):
                if line_diags is None:
                    line_diags = {}
                line_diags.setdefault(len(lines), []).append((ln, col, "warning", "`%s' is not in NFC" % canon))
            if canon != t:
                if spellings is None:
                    spellings = {}
                spellings[s] = t
                t = canon
        if k == "raw":
            if where is not None:
                t = _raw_string_as_written(raw, where, line, line_start, text, s, pos) or t
            if comments is not None:
                raw_spans.append((s, pos))
        append((kind, t, ln, col, flags, s))
        if k == "raw":
            n = text.count("\n", s, pos)
            if n:
                line += n
                line_start = text.rfind("\n", s, pos) + 1
        white = False
        bol = False
    if cur:
        lines.append(cur)
        ends.append(len(text))
        pends.append(nphys)
        ecols.append(1)
        if cur[0][1] == "#" or cur[0][1] == "%:":
            directives.append(len(lines) - 1)
    if comments is not None:
        _trigraph_warnings(text, comments, where, diags, raw_spans)
    diags.sort(key=lambda d: (d[0], d[1]))
    lx = LexedFile(text, lines, ends, pends, diags, directives, nphys)
    lx.ecols = ecols
    lx.fix = fix
    lx.line_diags = line_diags
    lx.cxx_comments = cxx
    lx.spellings = spellings
    if c90_skip:
        for record in c90_skip.values():
            if record[0] == "comment" and record[2] is not None:
                record[2] = bisect_left(ends, record[2] - 1)        # (the logical line of its `*/`)
        lx.c90_skip = c90_skip
    return lx


def _raw_string_as_written(raw, where, line, line_start, text, s, pos):
    """A GNU raw string's spelling with the line splices and trigraphs inside it put back (cpplib's
    lex_raw_string undoes phases 1 and 2 there): the physical text from its first to its last character."""
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    physical = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    l1, c1 = where(line, s - line_start)
    n = text.count("\n", s, pos - 1)
    end_line = line + n
    end_start = text.rfind("\n", s, pos - 1) + 1 if n else line_start
    l2, c2 = where(end_line, pos - 1 - end_start)
    if not (1 <= l1 <= l2 <= len(physical)):
        return None
    if l1 == l2:
        return physical[l1 - 1][c1 - 1:c2]
    return "\n".join([physical[l1 - 1][c1 - 1:]] + physical[l1:l2 - 1] + [physical[l2 - 1][:c2]])


def _c90_skipped_comment(text, i, end):
    """cpplib's lexing of a line's rest from ``i`` (after a `/`) up to ``end`` in a skipped group: ("comment",
    offset of `/*`, offset after its `*/` or None) when a comment begins there and does not end on the line,
    ("literal", offset, None) for an unterminated `"` / `'` (a warning), else None."""
    while i < end:
        c = text[i]
        if text.startswith("/*", i):
            close = text.find("*/", i + 2)
            if close < 0 or close + 2 > end:
                return "comment", i, (close + 2 if close >= 0 else None)
            i = close + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < end and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            if j >= end:
                return "literal", i, None
            i = j + 1
            continue
        i += 1
    return None


def _nul_in_literal(line_diags, index, where, line, line_start, s):
    """cpplib warns about a NUL inside a literal only outside skipped groups."""
    if line_diags is None:
        line_diags = {}
    pos = where(line, s - line_start) if where else (line, s - line_start + 1)
    line_diags.setdefault(index, []).append((*pos, "warning", "null character(s) preserved in literal"))
    return line_diags


def _trigraph_warnings(text, comments, where, diags, raw_spans=()):
    """GNU modes: ``trigraph ??X ignored`` for every trigraph outside comments and raw strings, and inside a
    comment for a ``??/`` that would have spliced the line (cpplib's warn_in_comment)."""
    starts = [c[0] for c in comments]
    line_starts = None
    for m in _TRIGRAPH.finditer(text):
        s = m.start()
        if any(a <= s < b for a, b in raw_spans):
            continue
        k = bisect_right(starts, s) - 1
        if k >= 0 and s < comments[k][1]:
            if m.group(1) != "/" or re.match(r"[ \t\f\v]*\n", text[m.end():m.end() + 64]) is None:
                continue
        if line_starts is None:
            line_starts = [0] + [x.end() for x in re.finditer("\n", text)]
        lline = bisect_right(line_starts, s)
        lcol0 = s - line_starts[lline - 1]
        ln, col = where(lline, lcol0) if where else (lline, lcol0 + 1)
        diags.append((ln, col, "warning", "trigraph ??%s ignored, use -trigraphs to enable" % m.group(1)))


def lex_string(text, opts=DEFAULT):
    """Lex ``text`` as pp-tokens; returns [(kind, text, flags, start, end)] (used by _Pragma)."""
    out = []
    white = False
    for m in _regex(opts).finditer(text):
        k = m.lastgroup
        if k in ("ws", "bc", "lc", "ubc", "nl"):
            white = True
            continue
        kind = _KINDS.get(k, OTHER)
        t = m.group()
        flags = PREV_WHITE if white else 0
        if kind == PUNCT and t in _DIGRAPHS:
            flags |= DIGRAPH
        if kind == IDENT and not (t.isascii() and "\\" not in t):
            t = ucn_spelling(identifier_name(t))
        out.append((kind, t, flags, m.start(), m.end()))
        white = False
    return out


def paste_lex(text, opts=DEFAULT):
    """The single token ``text`` lexes to, as (kind, flags, text), or None if it is not exactly one token."""
    m = _regex(opts).match(text)
    if m is None or m.end() != len(text):
        return None
    k = m.lastgroup
    if k in ("ws", "bc", "lc", "ubc", "nl", "ustr"):
        return None
    kind = _KINDS.get(k, OTHER)
    if kind == IDENT and not (text.isascii() and "\\" not in text):
        text = ucn_spelling(identifier_name(text))
    return kind, (DIGRAPH if kind == PUNCT and text in _DIGRAPHS else 0), text
