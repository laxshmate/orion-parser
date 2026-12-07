"""CPython 3.13's tokenizer (Parser/lexer/lexer.c, lexer/state.c, tokenizer/helpers.c,
tokenizer/string_tokenizer.c, tokenizer/utf8_tokenizer.c) ported line by line.

It works on the UTF-8 bytes CPython tokenizes and keeps CPython's state (``buf`` / ``cur`` /
``inp`` / ``line_start`` / ``lineno`` / ``col_offset`` / the paren stack / the f-string mode
stack), because the parser's error positions are computed from that state at the moment an
error is raised (Parser/pegen_errors.c).  Columns are byte offsets, as in CPython.  Tokens are
produced one at a time (``get``), exactly when the parser asks for them.

Derived from CPython (Copyright (c) 2001 Python Software Foundation; All Rights Reserved),
licensed under the PSF License Agreement — see LICENSE-PSF.txt in this directory.
"""
from __future__ import annotations

import codecs
import token as _token

EOF = -1

E_OK, E_EOF, E_INTR, E_TOKEN, E_SYNTAX, E_NOMEM, E_DONE, E_ERROR = 10, 11, 12, 13, 14, 15, 16, 17
E_TABSPACE, E_OVERFLOW, E_TOODEEP, E_DEDENT, E_DECODE, E_EOFS, E_EOLS, E_LINECONT = 18, 19, 20, 21, 22, 23, 24, 25
E_BADSINGLE, E_INTERACT_STOP, E_COLUMNOVERFLOW = 27, 28, 29

MAXINDENT = 100
MAXLEVEL = 200
MAXFSTRINGLEVEL = 150
MAX_EXPR_NESTING = 3
TABSIZE = 8
ALTTABSIZE = 1
INT_MAX = 2 ** 31 - 1

STATE_INIT, STATE_SEEK_CODING, STATE_NORMAL = 0, 1, 2
TOK_REGULAR_MODE, TOK_FSTRING_MODE = 0, 1

ENDMARKER = _token.ENDMARKER
NAME = _token.NAME
NUMBER = _token.NUMBER
STRING = _token.STRING
NEWLINE = _token.NEWLINE
INDENT = _token.INDENT
DEDENT = _token.DEDENT
OP = _token.OP
TYPE_IGNORE = _token.TYPE_IGNORE
TYPE_COMMENT = _token.TYPE_COMMENT
FSTRING_START = _token.FSTRING_START
FSTRING_MIDDLE = _token.FSTRING_MIDDLE
FSTRING_END = _token.FSTRING_END
COMMENT = _token.COMMENT
NL = _token.NL
ERRORTOKEN = _token.ERRORTOKEN
ELLIPSIS = _token.ELLIPSIS
DOT = _token.DOT

# Parser/token.c (generated from Grammar/Tokens): _PyToken_OneChar / TwoChars / ThreeChars
_ONE = {ord(k): v for k, v in _token.EXACT_TOKEN_TYPES.items() if len(k) == 1}
_TWO = {(ord(k[0]), ord(k[1])): v for k, v in _token.EXACT_TOKEN_TYPES.items() if len(k) == 2}
_TWO[(ord("<"), ord(">"))] = _token.NOTEQUAL
_THREE = {(ord(k[0]), ord(k[1]), ord(k[2])): v for k, v in _token.EXACT_TOKEN_TYPES.items() if len(k) == 3}


def one_char(c):
    return _ONE.get(c, OP)


def two_chars(c1, c2):
    return _TWO.get((c1, c2), OP)


def three_chars(c1, c2, c3):
    return _THREE.get((c1, c2, c3), OP)


def _isdigit(c):
    return 48 <= c <= 57


def _isxdigit(c):
    return 48 <= c <= 57 or 97 <= c <= 102 or 65 <= c <= 70


def _isalnum(c):
    return 48 <= c <= 57 or 97 <= c <= 122 or 65 <= c <= 90


def is_potential_identifier_start(c):
    return 97 <= c <= 122 or 65 <= c <= 90 or c == 95 or c >= 128


def is_potential_identifier_char(c):
    return 97 <= c <= 122 or 65 <= c <= 90 or 48 <= c <= 57 or c == 95 or c >= 128


def _tolower(c):
    return c + 32 if 65 <= c <= 90 else c


class TokError(Exception):
    """A SyntaxError the tokenizer set (``PyErr_SetObject(PyExc_SyntaxError, …)``)."""

    def __init__(self, kind, msg, lineno, offset, text, end_lineno, end_offset):
        super().__init__(msg)
        self.kind = kind
        self.msg = msg
        self.lineno = lineno
        self.offset = offset
        self.text = text
        self.end_lineno = end_lineno
        self.end_offset = end_offset
        self.site = "lexer.c"


class DecodeFailure(Exception):
    """A UnicodeDecodeError / ValueError set while tokenizing (``E_DECODE``)."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind          # "unicode error" / "value error"
        self.text = text


class Token:
    __slots__ = ("type", "start", "end", "lineno", "col_offset", "end_lineno", "end_col_offset", "level",
                 "metadata")

    def __init__(self):
        self.metadata = None

    def __repr__(self):
        return f"<{_token.tok_name.get(self.type, self.type)} {self.lineno}:{self.col_offset}-{self.end_lineno}:{self.end_col_offset}>"


class Mode:
    __slots__ = ("kind", "curly_bracket_depth", "curly_bracket_expr_start_depth", "f_string_quote",
                 "f_string_quote_size", "f_string_raw", "f_string_start", "f_string_multi_line_start",
                 "f_string_line_start", "last_expr_size", "last_expr_end", "last_expr_buffer",
                 "f_string_debug", "in_format_spec")

    def __init__(self):
        self.kind = TOK_REGULAR_MODE
        self.curly_bracket_depth = 0
        self.curly_bracket_expr_start_depth = -1
        self.f_string_quote = 0
        self.f_string_quote_size = 0
        self.f_string_raw = 0
        self.f_string_start = None
        self.f_string_multi_line_start = None
        self.f_string_line_start = 0
        self.last_expr_size = 0
        self.last_expr_end = -1
        self.last_expr_buffer = None
        self.f_string_debug = 0
        self.in_format_spec = 0


def translate_newlines(data, exec_input):
    """_PyTokenizer_translate_newlines: \\r\\n / \\r -> \\n, a final newline for exec input; C strings
    stop at the first NUL byte."""
    nul = data.find(b"\0")
    if nul >= 0:
        data = data[:nul]
    if b"\r" in data:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if exec_input and data and not data.endswith(b"\n"):
        data += b"\n"
    return data


def _get_normal_name(s):
    buf = s[:12].lower().replace("_", "-")
    if buf == "utf-8" or buf.startswith("utf-8-"):
        return "utf-8"
    if buf in ("latin-1", "iso-8859-1", "iso-latin-1") or buf.startswith(("latin-1-", "iso-8859-1-",
                                                                        "iso-latin-1-")):
        return "iso-8859-1"
    return s


def _get_coding_spec(line):
    """(spec or None, is_code_line) — helpers.c get_coding_spec over one line (bytes incl. newline)."""
    size = len(line)
    i = 0
    while i < size - 6:
        ch = line[i]
        if ch == 35:   # '#'
            break
        if ch not in (32, 9, 12):
            return None
        i += 1
    while i < size - 6:
        if line[i:i + 6] == b"coding":
            t = i + 6
            if t >= size or line[t] not in (58, 61):     # ':' '='
                i += 1
                continue
            t += 1
            while t < size and line[t] in (32, 9):
                t += 1
            begin = t
            while t < size and (_isalnum(line[t]) or line[t] in (45, 95, 46)):
                t += 1
            if begin < t:
                return _get_normal_name(line[begin:t].decode("latin-1"))
        i += 1
    return None


class EncodingProblem(Exception):
    """A SyntaxError / LookupError raised while setting up the tokenizer (reported at line 0)."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def decode_bytes_source(data):
    """decode_str of tokenizer/string_tokenizer.c: (utf8 bytes to tokenize, raw bytes after the BOM as
    ``tok->str``, encoding).  Raises EncodingProblem."""
    s = translate_newlines(data, True)
    encoding = None
    state = STATE_SEEK_CODING
    if s.startswith(b"\xef\xbb\xbf"):
        s = s[3:]
        encoding = "utf-8"
    raw = s
    enc = None
    nl = []
    for idx, ch in enumerate(s):
        if ch == 10:
            nl.append(idx)
            if len(nl) == 2:
                break
    if nl:
        spec = _check_line(s[:nl[0]], )
        if spec is None and len(nl) > 1:
            first = s[:nl[0]]
            if not _is_code_line(first):
                spec = _check_line(s[nl[0] + 1:nl[1] + 1])
        if spec is not None:
            if encoding is None:
                if spec != "utf-8":
                    try:
                        codecs.lookup(spec)
                    except LookupError:
                        raise EncodingProblem(f"unknown encoding: {spec}") from None
                    enc = spec
                encoding = spec
            elif encoding != spec:
                raise EncodingProblem(f"encoding problem: {spec} with BOM")
    if enc is not None:
        try:
            text = s.decode(enc)
        except UnicodeDecodeError as error:
            raise EncodingProblem(str(error)) from None
        except LookupError as error:
            raise EncodingProblem(str(error)) from None
        utf8 = text.encode("utf-8", "surrogatepass")
        return utf8, raw, encoding
    return s, raw, encoding


def _check_line(line):
    return _get_coding_spec(line)


def _is_code_line(line):
    for ch in line:
        if ch in (35, 10, 13):
            return False
        if ch not in (32, 9, 12):
            return True
    return False


class Tokenizer:
    """struct tok_state with the string underflow."""

    def __init__(self, data, raw=None, filename="<file>"):
        # data: the (newline translated, NUL-free, UTF-8) buffer; raw: tok->str (for error lines)
        self.s = data
        self.n = len(data)
        self.str = raw if raw is not None else data
        self.buf = self.cur = self.inp = 0
        self.end = 0
        self.start = None
        self.done = E_OK
        self.tabsize = TABSIZE
        self.indent = 0
        self.indstack = [0] * MAXINDENT
        self.altindstack = [0] * MAXINDENT
        self.atbol = 1
        self.pendin = 0
        self.prompt = None
        self.lineno = 0
        self.first_lineno = 0
        self.starting_col_offset = -1
        self.col_offset = -1
        self.level = 0
        self.parenstack = [0] * MAXLEVEL
        self.parenlinenostack = [0] * MAXLEVEL
        self.parencolstack = [0] * MAXLEVEL
        self.filename = filename
        self.decoding_erred = 0
        self.cont_line = 0
        self.line_start = 0
        self.multi_line_start = 0
        self.type_comments = 0
        self.report_warnings = 1
        self.tok_mode_stack = [Mode()]
        self.tok_mode_stack_index = 0
        self.tok_extra_tokens = 0
        self.comment_newline = 0
        self.implicit_newline = 0
        self.warnings = []          # (category, message, lineno)
        self.error = None           # the TokError set (PyErr) by the tokenizer
        self.decode_error = None    # DecodeFailure (E_DECODE)

    # -- helpers.c ---------------------------------------------------------------------------
    def _decode_replace(self, a, b):
        return self.s[a:b].decode("utf-8", "replace")

    def syntaxerror_range(self, msg, col_offset=-1, end_col_offset=-1):
        if self.done == E_ERROR:
            return ERRORTOKEN
        errtext = self._decode_replace(self.line_start, self.cur)
        if col_offset == -1:
            col_offset = len(errtext)
        if end_col_offset == -1:
            end_col_offset = col_offset
        nlpos = self.s.find(b"\n", self.line_start)
        line_end = self.n if nlpos < 0 else nlpos
        if line_end - self.line_start != self.cur - self.line_start:
            errtext = self._decode_replace(self.line_start, line_end)
        if self.error is None:
            self.error = TokError("SyntaxError", msg, self.lineno, col_offset, errtext, self.lineno, end_col_offset)
            self.error.site = "lexer.c:" + _c_function()
        self.done = E_ERROR
        return ERRORTOKEN

    def syntaxerror(self, msg):
        return self.syntaxerror_range(msg, -1, -1)

    def indenterror(self):
        self.done = E_TABSPACE
        self.cur = self.inp
        return ERRORTOKEN

    def warn(self, category, message):
        self.warnings.append((category, message, self.lineno))

    def parser_warn(self, category, message):
        if not self.report_warnings:
            return 0
        self.warn(category, message)
        return 0

    def warn_invalid_escape_sequence(self, c):
        if not self.report_warnings:
            return 0
        self.warn("SyntaxWarning", "invalid escape sequence '\\%s'" % chr(c))
        return 0

    # -- underflow / nextc -------------------------------------------------------------------
    def underflow(self):
        s = self.s
        nl = s.find(b"\n", self.inp)
        if nl >= 0:
            end = nl + 1
        else:
            end = self.n
            if end == self.inp:
                self.done = E_EOF
                return 0
        if self.start is None:
            self.buf = self.cur
        self.line_start = self.cur
        self.lineno += 1
        self.col_offset = 0
        self.inp = end
        return 1

    def nextc(self):
        while True:
            if self.cur != self.inp:
                if self.col_offset >= INT_MAX:
                    self.done = E_COLUMNOVERFLOW
                    return EOF
                self.col_offset += 1
                c = self.s[self.cur]
                self.cur += 1
                return c
            if self.done != E_OK:
                return EOF
            rc = self.underflow()
            if not rc:
                self.cur = self.inp
                return EOF
            self.line_start = self.cur
            # (NUL bytes were cut off by translate_newlines: C strings end there)

    def backup(self, c):
        if c != EOF:
            self.cur -= 1
            if self.cur < self.buf and self.cur < 0:
                raise RuntimeError("tokenizer beginning of buffer")
            self.col_offset -= 1

    # -- f-string debug text ----------------------------------------------------------------
    def _strlen_from(self, pos):
        return self.n - pos

    def update_fstring_expr(self, cur):
        size = self.n - self.cur
        mode = self.tok_mode_stack[self.tok_mode_stack_index]
        if cur == 0:
            if mode.last_expr_buffer is None or mode.last_expr_end >= 0:
                return 1
            mode.last_expr_buffer = mode.last_expr_buffer + self.s[self.cur:self.cur + size]
            mode.last_expr_size += size
        elif cur == 123:   # '{'
            mode.last_expr_buffer = self.s[self.cur:self.cur + size]
            mode.last_expr_size = size
            mode.last_expr_end = -1
        else:              # '}' '!' ':'
            if mode.last_expr_end == -1:
                mode.last_expr_end = self.n - self.start
        return 1

    def set_fstring_expr(self, token, c):
        mode = self.tok_mode_stack[self.tok_mode_stack_index]
        if not mode.f_string_debug or token.metadata is not None:
            return 0
        length = mode.last_expr_size - mode.last_expr_end
        buf = mode.last_expr_buffer[:length] if mode.last_expr_buffer is not None else b""
        if b"#" in buf:
            out = bytearray()
            i = 0
            while i < length:
                if buf[i] == 35:
                    while i < length and buf[i] != 0:
                        if buf[i] == 10:
                            out.append(10)
                            break
                        i += 1
                else:
                    out.append(buf[i])
                i += 1
            buf = bytes(out)
        try:
            token.metadata = buf.decode("utf-8")
        except UnicodeDecodeError:
            return -1
        return 0

    # -- lexer.c helpers ---------------------------------------------------------------------
    def lookahead(self, test):
        k = 0
        res = 0
        while True:
            c = self.nextc()
            if k == len(test):
                res = not is_potential_identifier_char(c)
            elif c == ord(test[k]):
                k += 1
                continue
            self.backup(c)
            while k:
                k -= 1
                self.backup(ord(test[k]))
            return res

    def verify_end_of_number(self, c, kind):
        if self.tok_extra_tokens:
            return 1
        r = 0
        if c == 97:      # a
            r = self.lookahead("nd")
        elif c == 101:   # e
            r = self.lookahead("lse")
        elif c == 102:   # f
            r = self.lookahead("or")
        elif c == 105:   # i
            c2 = self.nextc()
            if c2 in (102, 110, 115):
                r = 1
            self.backup(c2)
        elif c == 111:   # o
            r = self.lookahead("r")
        elif c == 110:   # n
            r = self.lookahead("ot")
        if r:
            self.backup(c)
            if self.parser_warn("SyntaxWarning", "invalid %s literal" % kind):
                return 0
            self.nextc()
        elif c != EOF and c < 128 and is_potential_identifier_char(c):
            self.backup(c)
            self.syntaxerror("invalid %s literal" % kind)
            return 0
        return 1

    def verify_identifier(self):
        if self.tok_extra_tokens:
            return 1
        if self.decoding_erred:
            return 0
        raw = self.s[self.start:self.cur]
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            self.done = E_DECODE
            self.decode_error = DecodeFailure("unicode error", str(error))
            return 0
        invalid = _scan_identifier(s)
        if invalid < len(s):
            ch = s[invalid]
            if invalid + 1 < len(s):
                self.cur = self.start + len(s[:invalid + 1].encode("utf-8", "surrogatepass"))
            if ch.isprintable():
                self.syntaxerror("invalid character '%s' (U+%04X)" % (ch, ord(ch)))
            else:
                self.syntaxerror("invalid non-printable character U+%04X" % ord(ch))
            return 0
        return 1

    def decimal_tail(self):
        while True:
            while True:
                c = self.nextc()
                if not _isdigit(c):
                    break
            if c != 95:
                break
            c = self.nextc()
            if not _isdigit(c):
                self.backup(c)
                self.syntaxerror("invalid decimal literal")
                return 0
        return c

    def continuation_line(self):
        c = self.nextc()
        if c == 13:
            c = self.nextc()
        if c != 10:
            self.done = E_LINECONT
            return -1
        c = self.nextc()
        if c == EOF:
            self.done = E_EOF
            self.cur = self.inp
            return -1
        else:
            self.backup(c)
        return c

    # -- token construction ------------------------------------------------------------------
    def make(self, token, type_, p_start, p_end):
        token.level = self.level
        if type_ == STRING or type_ == FSTRING_MIDDLE:
            token.lineno = self.first_lineno
        else:
            token.lineno = self.lineno
        token.end_lineno = self.lineno
        token.col_offset = token.end_col_offset = -1
        token.start = p_start
        token.end = p_end
        if p_start is not None and p_end is not None:
            token.col_offset = self.starting_col_offset
            token.end_col_offset = self.col_offset
        token.type = type_
        return type_

    # -- the regular mode ----------------------------------------------------------------------
    def get_normal_mode(self, current_tok, token):
        p_start = None
        p_end = None
        while True:   # nextline:
            self.start = None
            self.starting_col_offset = -1
            blankline = 0
            if self.atbol:
                col = 0
                altcol = 0
                self.atbol = 0
                cont_line_col = 0
                while True:
                    c = self.nextc()
                    if c == 32:
                        col += 1
                        altcol += 1
                    elif c == 9:
                        col = (col // self.tabsize + 1) * self.tabsize
                        altcol = (altcol // ALTTABSIZE + 1) * ALTTABSIZE
                    elif c == 12:
                        col = altcol = 0
                    elif c == 92:    # '\\'
                        cont_line_col = cont_line_col if cont_line_col else col
                        c = self.continuation_line()
                        if c == -1:
                            return self.make(token, ERRORTOKEN, p_start, p_end)
                    else:
                        break
                self.backup(c)
                if c in (35, 10, 13):
                    if col == 0 and c == 10 and self.prompt is not None:
                        blankline = 0
                    elif self.prompt is not None and self.lineno == 1:
                        blankline = 0
                        col = altcol = 0
                    else:
                        blankline = 1
                if not blankline and self.level == 0:
                    col = cont_line_col if cont_line_col else col
                    altcol = cont_line_col if cont_line_col else altcol
                    if col == self.indstack[self.indent]:
                        if altcol != self.altindstack[self.indent]:
                            return self.make(token, self.indenterror(), p_start, p_end)
                    elif col > self.indstack[self.indent]:
                        if self.indent + 1 >= MAXINDENT:
                            self.done = E_TOODEEP
                            self.cur = self.inp
                            return self.make(token, ERRORTOKEN, p_start, p_end)
                        if altcol <= self.altindstack[self.indent]:
                            return self.make(token, self.indenterror(), p_start, p_end)
                        self.pendin += 1
                        self.indent += 1
                        self.indstack[self.indent] = col
                        self.altindstack[self.indent] = altcol
                    else:
                        while self.indent > 0 and col < self.indstack[self.indent]:
                            self.pendin -= 1
                            self.indent -= 1
                        if col != self.indstack[self.indent]:
                            self.done = E_DEDENT
                            self.cur = self.inp
                            return self.make(token, ERRORTOKEN, p_start, p_end)
                        if altcol != self.altindstack[self.indent]:
                            return self.make(token, self.indenterror(), p_start, p_end)

            self.start = self.cur
            self.starting_col_offset = self.col_offset

            if self.pendin != 0:
                if self.pendin < 0:
                    if self.tok_extra_tokens:
                        p_start = self.cur
                        p_end = self.cur
                    self.pendin += 1
                    return self.make(token, DEDENT, p_start, p_end)
                else:
                    if self.tok_extra_tokens:
                        p_start = self.buf
                        p_end = self.cur
                    self.pendin -= 1
                    return self.make(token, INDENT, p_start, p_end)

            c = self.nextc()
            self.backup(c)

            while True:   # again:
                self.start = None
                while True:
                    c = self.nextc()
                    if c not in (32, 9, 12):
                        break
                self.start = self.cur - 1
                self.starting_col_offset = self.col_offset - 1

                if c == 35:   # comment
                    while c != EOF and c != 10 and c != 13:
                        c = self.nextc()
                    # (no type comments, no extra tokens)

                if self.done == E_INTERACT_STOP:
                    return self.make(token, ENDMARKER, p_start, p_end)

                if c == EOF:
                    if self.level:
                        return self.make(token, ERRORTOKEN, p_start, p_end)
                    return self.make(token, ENDMARKER if self.done == E_EOF else ERRORTOKEN, p_start, p_end)

                nonascii = 0
                if is_potential_identifier_start(c):
                    saw_b = saw_r = saw_u = saw_f = 0
                    goto = None
                    while True:
                        if not (saw_b or saw_u or saw_f) and c in (98, 66):
                            saw_b = 1
                        elif not (saw_b or saw_u or saw_r or saw_f) and c in (117, 85):
                            saw_u = 1
                        elif not (saw_r or saw_u) and c in (114, 82):
                            saw_r = 1
                        elif not (saw_f or saw_b or saw_u) and c in (102, 70):
                            saw_f = 1
                        else:
                            break
                        c = self.nextc()
                        if c == 34 or c == 39:
                            goto = "f_string_quote" if saw_f else "letter_quote"
                            break
                    if goto is None:
                        while is_potential_identifier_char(c):
                            if c >= 128:
                                nonascii = 1
                            c = self.nextc()
                        self.backup(c)
                        if nonascii and not self.verify_identifier():
                            return self.make(token, ERRORTOKEN, p_start, p_end)
                        p_start = self.start
                        p_end = self.cur
                        return self.make(token, NAME, p_start, p_end)
                    if goto == "f_string_quote":
                        return self._f_string_quote(c, current_tok, token)
                    return self._letter_quote(c, token)

                if c == 13:
                    c = self.nextc()

                if c == 10:
                    self.atbol = 1
                    if blankline or self.level > 0:
                        break     # goto nextline
                    p_start = self.start
                    p_end = self.cur - 1
                    self.cont_line = 0
                    return self.make(token, NEWLINE, p_start, p_end)

                if c == 46:   # '.'
                    c = self.nextc()
                    if _isdigit(c):
                        return self._number(c, token, "fraction")
                    elif c == 46:
                        c = self.nextc()
                        if c == 46:
                            p_start = self.start
                            p_end = self.cur
                            return self.make(token, ELLIPSIS, p_start, p_end)
                        else:
                            self.backup(c)
                        self.backup(46)
                    else:
                        self.backup(c)
                    p_start = self.start
                    p_end = self.cur
                    return self.make(token, DOT, p_start, p_end)

                if _isdigit(c):
                    return self._number(c, token, None)

                # f_string_quote: (only reached through the prefix loop) / letter_quote
                if c == 39 or c == 34:
                    return self._letter_quote(c, token)

                if c == 92:   # line continuation
                    c = self.continuation_line()
                    if c == -1:
                        return self.make(token, ERRORTOKEN, p_start, p_end)
                    self.cont_line = 1
                    continue   # goto again

                return self._punctuation(c, current_tok, token)
            # goto nextline
            continue

    def _number(self, c, token, entry):
        p_start = None
        p_end = None
        if entry == "fraction":
            return self._fraction(c, token)
        if c == 48:   # '0'
            c = self.nextc()
            if c in (120, 88):   # x
                c = self.nextc()
                while True:
                    if c == 95:
                        c = self.nextc()
                    if not _isxdigit(c):
                        self.backup(c)
                        return self.make(token, self.syntaxerror("invalid hexadecimal literal"), p_start, p_end)
                    while True:
                        c = self.nextc()
                        if not _isxdigit(c):
                            break
                    if c != 95:
                        break
                if not self.verify_end_of_number(c, "hexadecimal"):
                    return self.make(token, ERRORTOKEN, p_start, p_end)
            elif c in (111, 79):   # o
                c = self.nextc()
                while True:
                    if c == 95:
                        c = self.nextc()
                    if c < 48 or c >= 56:
                        if _isdigit(c):
                            return self.make(token, self.syntaxerror("invalid digit '%s' in octal literal" % chr(c)),
                                             p_start, p_end)
                        else:
                            self.backup(c)
                            return self.make(token, self.syntaxerror("invalid octal literal"), p_start, p_end)
                    while True:
                        c = self.nextc()
                        if not (48 <= c < 56):
                            break
                    if c != 95:
                        break
                if _isdigit(c):
                    return self.make(token, self.syntaxerror("invalid digit '%s' in octal literal" % chr(c)),
                                     p_start, p_end)
                if not self.verify_end_of_number(c, "octal"):
                    return self.make(token, ERRORTOKEN, p_start, p_end)
            elif c in (98, 66):   # b
                c = self.nextc()
                while True:
                    if c == 95:
                        c = self.nextc()
                    if c != 48 and c != 49:
                        if _isdigit(c):
                            return self.make(token, self.syntaxerror("invalid digit '%s' in binary literal" % chr(c)),
                                             p_start, p_end)
                        else:
                            self.backup(c)
                            return self.make(token, self.syntaxerror("invalid binary literal"), p_start, p_end)
                    while True:
                        c = self.nextc()
                        if c != 48 and c != 49:
                            break
                    if c != 95:
                        break
                if _isdigit(c):
                    return self.make(token, self.syntaxerror("invalid digit '%s' in binary literal" % chr(c)),
                                     p_start, p_end)
                if not self.verify_end_of_number(c, "binary"):
                    return self.make(token, ERRORTOKEN, p_start, p_end)
            else:
                nonzero = 0
                while True:
                    if c == 95:
                        c = self.nextc()
                        if not _isdigit(c):
                            self.backup(c)
                            return self.make(token, self.syntaxerror("invalid decimal literal"), p_start, p_end)
                    if c != 48:
                        break
                    c = self.nextc()
                zeros_end = self.cur
                if _isdigit(c):
                    nonzero = 1
                    c = self.decimal_tail()
                    if c == 0:
                        return self.make(token, ERRORTOKEN, p_start, p_end)
                if c == 46:
                    c = self.nextc()
                    return self._fraction(c, token)
                elif c in (101, 69):
                    return self._exponent(c, token)
                elif c in (106, 74):
                    return self._imaginary(token)
                elif nonzero and not self.tok_extra_tokens:
                    self.backup(c)
                    return self.make(token, self.syntaxerror_range(
                        "leading zeros in decimal integer literals are not permitted; "
                        "use an 0o prefix for octal integers",
                        self.start + 1 - self.line_start, zeros_end - self.line_start), p_start, p_end)
                if not self.verify_end_of_number(c, "decimal"):
                    return self.make(token, ERRORTOKEN, p_start, p_end)
        else:
            c = self.decimal_tail()
            if c == 0:
                return self.make(token, ERRORTOKEN, p_start, p_end)
            if c == 46:
                c = self.nextc()
                return self._fraction(c, token)
            return self._after_fraction(c, token)
        self.backup(c)
        return self.make(token, NUMBER, self.start, self.cur)

    def _fraction(self, c, token):
        if _isdigit(c):
            c = self.decimal_tail()
            if c == 0:
                return self.make(token, ERRORTOKEN, None, None)
        return self._after_fraction(c, token)

    def _after_fraction(self, c, token):
        if c in (101, 69):
            return self._exponent(c, token)
        if c in (106, 74):
            return self._imaginary(token)
        if not self.verify_end_of_number(c, "decimal"):
            return self.make(token, ERRORTOKEN, None, None)
        self.backup(c)
        return self.make(token, NUMBER, self.start, self.cur)

    def _exponent(self, c, token):
        e = c
        c = self.nextc()
        if c in (43, 45):
            c = self.nextc()
            if not _isdigit(c):
                self.backup(c)
                return self.make(token, self.syntaxerror("invalid decimal literal"), None, None)
        elif not _isdigit(c):
            self.backup(c)
            if not self.verify_end_of_number(e, "decimal"):
                return self.make(token, ERRORTOKEN, None, None)
            self.backup(e)
            return self.make(token, NUMBER, self.start, self.cur)
        c = self.decimal_tail()
        if c == 0:
            return self.make(token, ERRORTOKEN, None, None)
        if c in (106, 74):
            return self._imaginary(token)
        if not self.verify_end_of_number(c, "decimal"):
            return self.make(token, ERRORTOKEN, None, None)
        self.backup(c)
        return self.make(token, NUMBER, self.start, self.cur)

    def _imaginary(self, token):
        c = self.nextc()
        if not self.verify_end_of_number(c, "imaginary"):
            return self.make(token, ERRORTOKEN, None, None)
        self.backup(c)
        return self.make(token, NUMBER, self.start, self.cur)

    def _f_string_quote(self, c, current_tok, token):
        s = self.s
        first = s[self.start]
        if not ((_tolower(first) == 102 or _tolower(first) == 114) and c in (39, 34)):
            return self._letter_quote(c, token)
        quote = c
        quote_size = 1
        self.first_lineno = self.lineno
        self.multi_line_start = self.line_start
        after_quote = self.nextc()
        if after_quote == quote:
            after_after_quote = self.nextc()
            if after_after_quote == quote:
                quote_size = 3
            else:
                self.backup(after_after_quote)
                self.backup(after_quote)
        if after_quote != quote:
            self.backup(after_quote)
        p_start = self.start
        p_end = self.cur
        if self.tok_mode_stack_index + 1 >= MAXFSTRINGLEVEL:
            return self.make(token, self.syntaxerror("too many nested f-strings"), p_start, p_end)
        self.tok_mode_stack_index += 1
        if len(self.tok_mode_stack) <= self.tok_mode_stack_index:
            self.tok_mode_stack.append(Mode())
        mode = self.tok_mode_stack[self.tok_mode_stack_index]
        mode.kind = TOK_FSTRING_MODE
        mode.f_string_quote = quote
        mode.f_string_quote_size = quote_size
        mode.f_string_start = self.start
        mode.f_string_multi_line_start = self.line_start
        mode.f_string_line_start = self.lineno
        mode.last_expr_buffer = None
        mode.last_expr_size = 0
        mode.last_expr_end = -1
        mode.in_format_spec = 0
        mode.f_string_debug = 0
        if first in (70, 102):
            mode.f_string_raw = 1 if _tolower(s[self.start + 1]) == 114 else 0
        else:
            mode.f_string_raw = 1
        mode.curly_bracket_depth = 0
        mode.curly_bracket_expr_start_depth = -1
        return self.make(token, FSTRING_START, p_start, p_end)

    def _letter_quote(self, c, token):
        if not (c == 39 or c == 34):
            # unreachable in practice: the prefix loop only jumps here on a quote
            return self._punctuation(c, self.tok_mode_stack[self.tok_mode_stack_index], token)
        quote = c
        quote_size = 1
        end_quote_size = 0
        has_escaped_quote = 0
        self.first_lineno = self.lineno
        self.multi_line_start = self.line_start
        c = self.nextc()
        if c == quote:
            c = self.nextc()
            if c == quote:
                quote_size = 3
            else:
                end_quote_size = 1
        if c != quote:
            self.backup(c)
        while end_quote_size != quote_size:
            c = self.nextc()
            if self.done == E_ERROR:
                return self.make(token, ERRORTOKEN, None, None)
            if self.done == E_DECODE:
                break
            if c == EOF or (quote_size == 1 and c == 10):
                self.cur = self.start
                self.cur += 1
                self.line_start = self.multi_line_start
                start = self.lineno
                self.lineno = self.first_lineno
                if self.tok_mode_stack_index > 0:
                    mode = self.tok_mode_stack[self.tok_mode_stack_index]
                    if mode.f_string_quote == quote and mode.f_string_quote_size == quote_size:
                        return self.make(token, self.syntaxerror("f-string: expecting '}'"), None, None)
                if quote_size == 3:
                    self.syntaxerror("unterminated triple-quoted string literal (detected at line %d)" % start)
                    if c != 10:
                        self.done = E_EOFS
                    return self.make(token, ERRORTOKEN, None, None)
                else:
                    if has_escaped_quote:
                        self.syntaxerror("unterminated string literal (detected at line %d); "
                                         "perhaps you escaped the end quote?" % start)
                    else:
                        self.syntaxerror("unterminated string literal (detected at line %d)" % start)
                    if c != 10:
                        self.done = E_EOLS
                    return self.make(token, ERRORTOKEN, None, None)
            if c == quote:
                end_quote_size += 1
            else:
                end_quote_size = 0
                if c == 92:
                    c = self.nextc()
                    if c == quote:
                        has_escaped_quote = 1
                    if c == 13:
                        c = self.nextc()
        return self.make(token, STRING, self.start, self.cur)

    def _punctuation(self, c, current_tok, token):
        p_start = None
        p_end = None
        is_punctuation = c in (58, 125, 33, 123)   # : } ! {
        if is_punctuation and self.tok_mode_stack_index > 0 and current_tok.curly_bracket_expr_start_depth >= 0:
            cursor = current_tok.curly_bracket_depth - (c != 123)
            in_format_spec = current_tok.in_format_spec
            cursor_in_format_with_debug = cursor == 1 and (current_tok.f_string_debug or in_format_spec)
            cursor_valid = cursor == 0 or cursor_in_format_with_debug
            if cursor_valid and not self.update_fstring_expr(c):
                return self.make(token, ENDMARKER, p_start, p_end)
            if cursor_valid and c != 123 and self.set_fstring_expr(token, c):
                return self.make(token, ERRORTOKEN, p_start, p_end)
            if c == 58 and cursor == current_tok.curly_bracket_expr_start_depth:
                current_tok.kind = TOK_FSTRING_MODE
                current_tok.in_format_spec = 1
                p_start = self.start
                p_end = self.cur
                return self.make(token, one_char(c), p_start, p_end)

        c2 = self.nextc()
        current_token = two_chars(c, c2)
        if current_token != OP:
            c3 = self.nextc()
            current_token3 = three_chars(c, c2, c3)
            if current_token3 != OP:
                current_token = current_token3
            else:
                self.backup(c3)
            p_start = self.start
            p_end = self.cur
            return self.make(token, current_token, p_start, p_end)
        self.backup(c2)

        if c in (40, 91, 123):     # ( [ {
            if self.level >= MAXLEVEL:
                return self.make(token, self.syntaxerror("too many nested parentheses"), p_start, p_end)
            self.parenstack[self.level] = c
            self.parenlinenostack[self.level] = self.lineno
            self.parencolstack[self.level] = self.start - self.line_start
            self.level += 1
            if self.tok_mode_stack_index > 0:
                current_tok.curly_bracket_depth += 1
        elif c in (41, 93, 125):   # ) ] }
            if self.tok_mode_stack_index > 0 and not current_tok.curly_bracket_depth and c == 125:
                return self.make(token, self.syntaxerror("f-string: single '}' is not allowed"), p_start, p_end)
            if not self.tok_extra_tokens and not self.level:
                return self.make(token, self.syntaxerror("unmatched '%s'" % chr(c)), p_start, p_end)
            if self.level > 0:
                self.level -= 1
                opening = self.parenstack[self.level]
                if not self.tok_extra_tokens and not ((opening == 40 and c == 41) or (opening == 91 and c == 93)
                                                      or (opening == 123 and c == 125)):
                    if self.tok_mode_stack_index > 0 and opening == 123:
                        previous_bracket = current_tok.curly_bracket_depth - 1
                        if previous_bracket == current_tok.curly_bracket_expr_start_depth:
                            return self.make(token, self.syntaxerror("f-string: unmatched '%s'" % chr(c)),
                                             p_start, p_end)
                    if self.parenlinenostack[self.level] != self.lineno:
                        return self.make(token, self.syntaxerror(
                            "closing parenthesis '%s' does not match opening parenthesis '%s' on line %d"
                            % (chr(c), chr(opening), self.parenlinenostack[self.level])), p_start, p_end)
                    else:
                        return self.make(token, self.syntaxerror(
                            "closing parenthesis '%s' does not match opening parenthesis '%s'"
                            % (chr(c), chr(opening))), p_start, p_end)
            if self.tok_mode_stack_index > 0:
                current_tok.curly_bracket_depth -= 1
                if current_tok.curly_bracket_depth < 0:
                    return self.make(token, self.syntaxerror("f-string: unmatched '%s'" % chr(c)), p_start, p_end)
                if c == 125 and current_tok.curly_bracket_depth == current_tok.curly_bracket_expr_start_depth:
                    current_tok.curly_bracket_expr_start_depth -= 1
                    current_tok.kind = TOK_FSTRING_MODE
                    current_tok.in_format_spec = 0
                    current_tok.f_string_debug = 0

        if not chr(c).isprintable():
            return self.make(token, self.syntaxerror("invalid non-printable character U+%04X" % c), p_start, p_end)

        if c == 61 and current_tok.curly_bracket_expr_start_depth >= 0:
            current_tok.f_string_debug = 1

        p_start = self.start
        p_end = self.cur
        return self.make(token, one_char(c), p_start, p_end)

    # -- the f-string mode ---------------------------------------------------------------------
    def get_fstring_mode(self, current_tok, token):
        p_start = None
        p_end = None
        end_quote_size = 0
        unicode_escape = 0
        self.start = self.cur
        self.first_lineno = self.lineno
        self.starting_col_offset = self.col_offset

        start_char = self.nextc()
        if start_char == 123:
            peek1 = self.nextc()
            self.backup(peek1)
            self.backup(start_char)
            if peek1 != 123:
                current_tok.curly_bracket_expr_start_depth += 1
                if current_tok.curly_bracket_expr_start_depth >= MAX_EXPR_NESTING:
                    return self.make(token, self.syntaxerror("f-string: expressions nested too deeply"), p_start, p_end)
                self.tok_mode_stack[self.tok_mode_stack_index].kind = TOK_REGULAR_MODE
                return self.get_normal_mode(current_tok, token)
        else:
            self.backup(start_char)

        at_end = True
        for _ in range(current_tok.f_string_quote_size):
            quote = self.nextc()
            if quote != current_tok.f_string_quote:
                self.backup(quote)
                at_end = False
                break
        if at_end:
            current_tok.last_expr_buffer = None
            current_tok.last_expr_size = 0
            current_tok.last_expr_end = -1
            p_start = self.start
            p_end = self.cur
            self.tok_mode_stack_index -= 1
            return self.make(token, FSTRING_END, p_start, p_end)

        # f_string_middle:
        self.multi_line_start = self.line_start
        while end_quote_size != current_tok.f_string_quote_size:
            c = self.nextc()
            if self.done == E_ERROR or self.done == E_DECODE:
                return self.make(token, ERRORTOKEN, p_start, p_end)
            in_format_spec = current_tok.in_format_spec and current_tok.curly_bracket_expr_start_depth >= 0
            if c == EOF or (current_tok.f_string_quote_size == 1 and c == 10):
                if self.decoding_erred:
                    return self.make(token, ERRORTOKEN, p_start, p_end)
                if in_format_spec and c == 10:
                    self.backup(c)
                    self.tok_mode_stack[self.tok_mode_stack_index].kind = TOK_REGULAR_MODE
                    current_tok.in_format_spec = 0
                    p_start = self.start
                    p_end = self.cur
                    return self.make(token, FSTRING_MIDDLE, p_start, p_end)
                self.cur = current_tok.f_string_start
                self.cur += 1
                self.line_start = current_tok.f_string_multi_line_start
                start = self.lineno
                the_current_tok = self.tok_mode_stack[self.tok_mode_stack_index]
                self.lineno = the_current_tok.f_string_line_start
                if current_tok.f_string_quote_size == 3:
                    self.syntaxerror("unterminated triple-quoted f-string literal (detected at line %d)" % start)
                    if c != 10:
                        self.done = E_EOFS
                    return self.make(token, ERRORTOKEN, p_start, p_end)
                else:
                    return self.make(token, self.syntaxerror(
                        "unterminated f-string literal (detected at line %d)" % start), p_start, p_end)
            if c == current_tok.f_string_quote:
                end_quote_size += 1
                continue
            else:
                end_quote_size = 0
            if c == 123:
                if not self.update_fstring_expr(c):
                    return self.make(token, ENDMARKER, p_start, p_end)
                peek = self.nextc()
                if peek != 123 or in_format_spec:
                    self.backup(peek)
                    self.backup(c)
                    current_tok.curly_bracket_expr_start_depth += 1
                    if current_tok.curly_bracket_expr_start_depth >= MAX_EXPR_NESTING:
                        return self.make(token, self.syntaxerror("f-string: expressions nested too deeply"),
                                         p_start, p_end)
                    self.tok_mode_stack[self.tok_mode_stack_index].kind = TOK_REGULAR_MODE
                    current_tok.in_format_spec = 0
                    p_start = self.start
                    p_end = self.cur
                else:
                    p_start = self.start
                    p_end = self.cur - 1
                return self.make(token, FSTRING_MIDDLE, p_start, p_end)
            elif c == 125:
                if unicode_escape:
                    p_start = self.start
                    p_end = self.cur
                    return self.make(token, FSTRING_MIDDLE, p_start, p_end)
                peek = self.nextc()
                cursor = current_tok.curly_bracket_depth
                if peek == 125 and not in_format_spec and cursor == 0:
                    p_start = self.start
                    p_end = self.cur - 1
                else:
                    self.backup(peek)
                    self.backup(c)
                    self.tok_mode_stack[self.tok_mode_stack_index].kind = TOK_REGULAR_MODE
                    current_tok.in_format_spec = 0
                    p_start = self.start
                    p_end = self.cur
                return self.make(token, FSTRING_MIDDLE, p_start, p_end)
            elif c == 92:
                peek = self.nextc()
                if peek == 13:
                    peek = self.nextc()
                if peek == 123 or peek == 125:
                    if not current_tok.f_string_raw:
                        if self.warn_invalid_escape_sequence(peek):
                            return self.make(token, ERRORTOKEN, p_start, p_end)
                    self.backup(peek)
                    continue
                if not current_tok.f_string_raw:
                    if peek == 78:   # 'N'
                        peek = self.nextc()
                        if peek == 123:
                            unicode_escape = 1
                        else:
                            self.backup(peek)
        for _ in range(current_tok.f_string_quote_size):
            self.backup(current_tok.f_string_quote)
        p_start = self.start
        p_end = self.cur
        return self.make(token, FSTRING_MIDDLE, p_start, p_end)

    def get(self, token):
        current_tok = self.tok_mode_stack[self.tok_mode_stack_index]
        if current_tok.kind == TOK_REGULAR_MODE:
            result = self.get_normal_mode(current_tok, token)
        else:
            result = self.get_fstring_mode(current_tok, token)
        if self.decoding_erred:
            result = ERRORTOKEN
            self.done = E_DECODE
        token.type = result
        return result


# the C function of lexer.c each method ports (for the error's site: list_cpython_syntax_errors.py)
_C_FUNCTIONS = {"verify_identifier": "verify_identifier", "decimal_tail": "tok_decimal_tail",
                "verify_end_of_number": "verify_end_of_number", "get_fstring_mode": "tok_get_fstring_mode",
                "nextc": "tok_nextc"}


def _c_function():
    import sys
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_name
        if name not in ("syntaxerror", "syntaxerror_range", "_c_function"):
            return _C_FUNCTIONS.get(name, "tok_get_normal_mode")
        frame = frame.f_back
    return "tok_get_normal_mode"


def _scan_identifier(s):
    """_PyUnicode_ScanIdentifier: index of the first character that cannot be in an identifier."""
    if not s:
        return 0
    first = s[0]
    if not (first == "_" or first.isidentifier()):
        return 0
    for i in range(1, len(s)):
        if not ("a" + s[i]).isidentifier():
            return i
    return len(s)
