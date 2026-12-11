"""Text output compatible with ``cpp -E`` of GCC 11 (a port of the logic of gcc/c-family/c-ppoutput.c).

The printer receives the token stream of the preprocessor (including cpplib-style padding tokens),
the ``line_change`` callback for the first token of each source line, and file changes.  It decides
spaces, newlines and line markers (``# 12 "file" 1 3 4``) the way GCC does, so that the line on which
each token lands — and the text as a whole — matches GNU cpp.
"""
from __future__ import annotations

from .tokens import CHAR, IDENT, NUMBER, OTHER, PREV_WHITE, PUNCT, STRING

_EQ_FAMILY = frozenset(("=", "!", ">", "<", "+", "-", "*", "/", "%", "&", "|", "^", ">>", "<<"))


def quote(text):
    """cpp_quote_string: escape \\ and \" (and a naked newline)."""
    if "\\" in text or '"' in text or "\n" in text:
        text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return text


def avoid_paste(a, b):
    """cpp_avoid_paste: would printing ``b`` right after ``a`` change the tokens?"""
    bk = b.kind
    c = b.text[0] if bk == PUNCT else None
    ak = a.kind
    if ak == PUNCT:
        at = a.canon
        if c == "=" and at in _EQ_FAMILY:
            return True
        if at == ">":
            return c == ">"
        if at == "<":
            return c is not None and c in "<%:"
        if at == "+":
            return c == "+"
        if at == "-":
            return c is not None and c in "->"
        if at == "/":
            return c is not None and c in "/*"
        if at == "%":
            return c is not None and c in ":%"
        if at == "&":
            return c == "&"
        if at == "|":
            return c == "|"
        if at == ":":
            return c is not None and c in ":>"
        if at == "->":
            return c == "*"
        if at == ".":
            return (c is not None and c in ".%") or bk == NUMBER
        if at == "#":
            return c is not None and c in "#%"
        if at == "<=":
            return c == ">"
        return False
    if ak == IDENT:
        return bk == IDENT or bk == CHAR or bk == STRING or (bk == NUMBER and _name_p(b.text))
    if ak == NUMBER:
        return bk == NUMBER or bk == IDENT or bk == CHAR or (c is not None and c in ".+-")
    if ak == OTHER:
        return a.text[0] == "\\" and bk == IDENT
    return False


def _name_p(text):
    return text[:1].isalpha() or text[:1] == "_"


class Printer:
    __slots__ = ("chunks", "length", "offsets", "tokens", "src_line", "src_file", "printed", "prev", "source",
                 "avoid", "prev_sys", "in_pragma", "record", "line_markers")

    def __init__(self, line_markers=True):
        self.chunks = []
        self.length = 0
        self.offsets = []
        self.tokens = []
        self.src_line = 0
        self.src_file = None
        self.printed = False
        self.prev = None
        self.source = None
        self.avoid = False
        self.prev_sys = False
        self.in_pragma = False
        self.record = True
        self.line_markers = line_markers

    # -- low level ---------------------------------------------------------------
    def write(self, s):
        self.chunks.append(s)
        self.length += len(s)

    def text(self):
        if self.printed:
            self.write("\n")
            self.printed = False
        return "".join(self.chunks)

    def print_line(self, name, line, flags="", sysp=0):
        """print_line_1: a line marker on a line of its own."""
        if self.printed:
            self.write("\n")
        self.printed = False
        self.src_line = line
        self.src_file = name
        if self.line_markers:
            tail = " 3 4" if sysp == 2 else " 3" if sysp == 1 else ""
            self.write('# %d "%s"%s%s\n' % (line, quote(name), flags, tail))
        return True

    def maybe_print_line(self, name, line, sysp):
        """maybe_print_line_1: reach ``line`` with newlines (up to 7) or a line marker."""
        if self.printed:
            self.write("\n")
            self.src_line += 1
            self.printed = False
        if self.src_line <= line < self.src_line + 8 and name == self.src_file:
            if line > self.src_line:
                self.write("\n" * (line - self.src_line))
                self.src_line = line
            return False
        return self.print_line(name, line, "", sysp)

    def do_line_change(self, name, line, col, sysp):
        lm = self.maybe_print_line(name, line, sysp)
        self.prev = None
        self.source = None
        if col > 2:
            self.write(" " * (col - 2))
        self.printed = True
        return lm

    # -- callbacks -----------------------------------------------------------------
    def line_change(self, tok):
        ref = tok.ref
        self.do_line_change(ref.presumed, tok.line + ref.delta, tok.col, max(ref.sysp, 0))

    def padding(self, tok):
        self.avoid = True
        src = self.source
        if src is None or (not (src.flags & PREV_WHITE) and tok.src is None):
            self.source = tok.src

    def token(self, tok):
        """One token.  File/line/column come from the expansion point, system-ness from the spelling
        (GCC: LOCATION_LINE of the virtual location vs. in_system_include_at); tokens spelled in
        <built-in> (sysp < 0) never change the system-ness."""
        e = tok.expansion
        sref = tok.ref
        if e:
            x = e[0]
            ref, line, col = x.call_ref, x.call_line, x.call_col
        else:
            ref, line, col = sref, tok.line, tok.col
        ss = sref.sysp
        sysp = ss if ss >= 0 else ref.sysp
        line += ref.delta
        lm = False
        if self.avoid:
            if self.source is None:
                self.source = tok
            if line != self.src_line and not self.in_pragma:
                lm = self.do_line_change(ref.presumed, line, col, sysp)
                self.write(" ")
                self.printed = True
            elif self.source.flags & PREV_WHITE or (self.prev is not None and avoid_paste(self.prev, tok)) or (
                    self.prev is None and tok.kind == PUNCT and tok.canon == "#"):
                self.write(" ")
                self.printed = True
        elif tok.flags & PREV_WHITE:
            if line != self.src_line and not self.in_pragma:
                lm = self.do_line_change(ref.presumed, line, col, sysp)
            self.write(" ")
            self.printed = True
        self.avoid = False
        self.source = None
        self.prev = tok
        if ss >= 0 and not self.in_pragma and not lm and self.prev_sys != (ss > 0):
            self.do_line_change(ref.presumed, line, col, sysp)
            self.prev_sys = ss > 0
        if self.record:
            self.offsets.append(self.length)
            self.tokens.append(tok)
        self.chunks.append(tok.text)
        self.length += len(tok.text)
        self.printed = True
        if "\n" in tok.text:
            # (a raw string over several lines: the output is that many lines further, as GNU cpp counts)
            self.src_line += tok.text.count("\n")

    def enter(self, ref, include_ref, include_line):
        """LC_ENTER: bring the includer to the #include line, then ``# 1 "file" 1``."""
        self.maybe_print_line(include_ref.presumed, include_line + include_ref.delta, include_ref.sysp)
        self.print_line(ref.presumed, 1, " 1", ref.sysp)

    def leave(self, ref, line):
        """LC_LEAVE: ``# N "includer" 2``."""
        self.print_line(ref.presumed, line + ref.delta, " 2", ref.sysp)

    def rename(self, ref, line):
        self.print_line(ref.presumed, line + ref.delta, "", ref.sysp)

    def def_pragma(self, ref, line, text):
        """An unknown #pragma, printed as written (cb_def_pragma)."""
        self.maybe_print_line(ref.presumed, line + ref.delta, ref.sysp)
        self.write("#pragma " + text + "\n")
        self.printed = False
        self.src_line += 1

    def ident(self, ref, line, text):
        self.maybe_print_line(ref.presumed, line + ref.delta, ref.sysp)
        self.write("#ident " + text + "\n")
        self.src_line += 1
