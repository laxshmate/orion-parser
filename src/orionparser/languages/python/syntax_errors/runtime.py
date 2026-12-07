"""The run-time half of the PEG parser: Parser/pegen.c, Parser/pegen_errors.c,
Parser/action_helpers.c and Parser/string_parser.c of CPython 3.13, ported to Python.

``generated_parser.GeneratedParser`` (made by ``_build.py`` from ``Grammar/python.gram``) calls
the functions here with the names the C actions use.  An error is raised as :class:`Abort` after
the exception CPython would set is recorded in ``p.err`` (CPython keeps going with
``p->error_indicator`` set; every rule then returns NULL at once, so the first error raised is the
one reported — unwinding with a Python exception gives the same result).

Derived from CPython (Copyright (c) 2001 Python Software Foundation; All Rights Reserved),
licensed under the PSF License Agreement — see LICENSE-PSF.txt in this directory.
"""
from __future__ import annotations

import codecs
import token as _token
import unicodedata
import warnings as _warnings

from orionparser.languages.python.syntax_errors import lexer as L
from orionparser.languages.python.syntax_errors.asdl import NODES

MAXSTACK = 6000
CURRENT_POS = -5

ENDMARKER, NAME, NUMBER, STRING = _token.ENDMARKER, _token.NAME, _token.NUMBER, _token.STRING
NEWLINE, INDENT, DEDENT = _token.NEWLINE, _token.INDENT, _token.DEDENT
ERRORTOKEN, FSTRING_MIDDLE, FSTRING_END = _token.ERRORTOKEN, _token.FSTRING_MIDDLE, _token.FSTRING_END
ELLIPSIS, DOT, NOTEQUAL = _token.ELLIPSIS, _token.DOT, _token.NOTEQUAL

SYNTAX_ERROR_FAMILY = ("SyntaxError", "IndentationError", "TabError")


class Abort(Exception):
    """Unwinds the parser after ``p.err`` was set."""


class Err:
    """The exception CPython would raise: type name and SyntaxError's fields."""

    __slots__ = ("type", "msg", "lineno", "offset", "end_lineno", "end_offset", "text", "site")

    def __init__(self, type_, msg, lineno=None, offset=None, end_lineno=None, end_offset=None, text=None):
        self.type = type_
        self.msg = msg
        self.lineno = lineno
        self.offset = offset
        self.end_lineno = end_lineno
        self.end_offset = end_offset
        self.text = text
        self.site = None          # where CPython raises it (list_cpython_syntax_errors.py)

    def as_dict(self):
        return {"type": self.type, "msg": self.msg, "lineno": self.lineno, "offset": self.offset,
                "end_lineno": self.end_lineno, "end_offset": self.end_offset, "site": self.site}

    def __repr__(self):
        return f"Err({self.as_dict()})"


# ---------------------------------------------------------------------------------------------
# AST nodes
# ---------------------------------------------------------------------------------------------
class Node:
    __slots__ = ()
    kind = None
    _fields = ()

    def __repr__(self):
        return f"{self.kind}({', '.join(f'{f}={getattr(self, f)!r}' for f in self._fields)})"


_CLASSES = {}


def _make_classes():
    g = globals()
    for name, (fields, located) in NODES.items():
        slots = tuple(fields) + (("lineno", "col_offset", "end_lineno", "end_col_offset") if located else ())
        if name == "TypeIgnore":
            slots = ("lineno", "tag")
        if name == "Constant":
            # the field "kind" would hide Node.kind (the class name): it is stored as kind_field
            slots = ("value", "kind_field", "lineno", "col_offset", "end_lineno", "end_col_offset")
        cls = type(name, (Node,), {"__slots__": slots, "kind": name, "_fields": tuple(fields)})
        _CLASSES[name] = cls
        nfields = len(fields)

        if name == "Constant":
            fields = ("value", "kind_field")
        def ctor(*args, _cls=cls, _fields=fields, _n=nfields, _located=located):
            node = _cls.__new__(_cls)
            for f, v in zip(_fields, args):
                setattr(node, f, v)
            if _located:
                node.lineno, node.col_offset, node.end_lineno, node.end_col_offset = args[_n:_n + 4]
            return node
        g["_PyAST_" + name] = ctor


_make_classes()


class _Pair:
    """The small structs of pegen.h (CmpopExprPair, KeyValuePair, ...)."""

    __slots__ = ("__dict__",)

    def __init__(self, **kw):
        self.__dict__.update(kw)


class _Dummy:
    """_PyRuntime.parser.dummy_name: a Name expression; C code that reads another node kind's fields from it
    gets non-NULL garbage (e.g. ``_PyPegen_function_def_decorators`` on the default result of
    ``invalid_def_raw``), which no later step looks at: any other attribute is the dummy itself."""
    kind = "Name"
    id = "dummy"
    ctx = "Load"
    lineno = 1
    col_offset = 0
    end_lineno = 1
    end_col_offset = 0

    def __getattr__(self, name):
        return self


DUMMY_NAME = _Dummy()


def truth(v):
    if v is None or v is False:
        return False
    if isinstance(v, int):
        return v != 0
    return True


class PToken:
    """Token of pegen.h (the parser's view)."""

    __slots__ = ("type", "bytes", "level", "lineno", "col_offset", "end_lineno", "end_col_offset", "metadata")

    def __repr__(self):
        return f"<{_token.tok_name.get(self.type, self.type)} {self.bytes!r} {self.lineno}:{self.col_offset}>"


def bytes_as_string(raw):
    """PyBytes_AS_STRING(t->bytes) as text for %s."""
    return raw.decode("utf-8", "surrogateescape")


def cformat(fmt, args):
    """PyUnicode_FromFormat for the conversions the parser uses."""
    out = []
    i = 0
    k = 0
    n = len(fmt)
    while i < n:
        c = fmt[i]
        if c != "%":
            out.append(c)
            i += 1
            continue
        j = i + 1
        precision = None
        if fmt[j] == ".":
            j += 1
            start = j
            while fmt[j].isdigit():
                j += 1
            precision = int(fmt[start:j])
        conv = fmt[j]
        i = j + 1
        if conv == "%":
            out.append("%")
            continue
        arg = args[k]
        k += 1
        if conv in "sUS":
            text = arg.decode("utf-8", "replace") if isinstance(arg, (bytes, bytearray)) else str(arg)
            if precision is not None:
                text = text[:precision]
            out.append(text)
        elif conv == "R":
            out.append(repr(arg))
        elif conv in "di":
            out.append(str(int(arg)))
        elif conv == "c":
            out.append(chr(arg) if isinstance(arg, int) else arg)
        else:
            raise ValueError(conv)
    return "".join(out)


# ---------------------------------------------------------------------------------------------
# the parser
# ---------------------------------------------------------------------------------------------
class ParserBase:
    KEYWORDS: dict = {}
    SOFT_KEYWORDS: list = []

    def __init__(self, tok, flags=0, feature_version=13, filename="<file>"):
        self.tok = tok
        self.tokens = []
        self.mark = 0
        self.fill = 0
        self.level = 0
        self.error_indicator = 0
        self.call_invalid_rules = 0
        self.known_err_token = None
        self.memo = {}
        self.flags = flags
        self.feature_version = feature_version
        self.filename = filename
        self.err = None
        self.action_site = None    # the grammar alternative whose action is running (set by the generated code)
        self.site_hint = None      # the C function about to raise (set by the run-time functions)
        self.warnings = tok.warnings
        self.starting_lineno = 0
        self.starting_col_offset = 0

    # -- errors ----------------------------------------------------------------------------
    def set_err(self, err):
        if err.site is None:
            err.site = self.site_hint or self.action_site
        self.site_hint = None
        self.err = err
        self.error_indicator = 1
        raise Abort()

    def _take_tok_error(self):
        e = self.tok.error
        err = Err(e.kind, e.msg, e.lineno, e.offset, e.end_lineno, e.end_offset, e.text)
        err.site = getattr(e, "site", None)
        return err

    def enter(self):
        if self.level == MAXSTACK:
            self.level += 1
            self.err = Err("MemoryError", "Parser stack overflowed - Python source too complex to parse")
            self.error_indicator = 1
            raise Abort()
        self.level += 1

    # -- tokens (pegen.c) ------------------------------------------------------------------
    def fill_token(self):
        new = L.Token()
        type_ = self.tok.get(new)
        t = PToken()
        tok = self.tok
        if type_ == NAME:
            raw = tok.s[new.start:new.end]
            type_ = self.KEYWORDS.get(raw.decode("utf-8", "surrogateescape"), NAME) if raw.isascii() else NAME
        t.type = type_
        t.bytes = tok.s[new.start:new.end] if new.start is not None and new.end is not None else b""
        t.metadata = new.metadata
        t.level = new.level
        t.lineno = new.lineno
        if tok.lineno == self.starting_lineno:
            t.col_offset = self.starting_col_offset + new.col_offset
            t.end_col_offset = self.starting_col_offset + new.end_col_offset
        else:
            t.col_offset = new.col_offset
            t.end_col_offset = new.end_col_offset
        t.end_lineno = new.end_lineno
        self.tokens.append(t)
        self.fill += 1
        if type_ == ERRORTOKEN and tok.done == L.E_DECODE:
            return self.raise_decode_error()
        if type_ == ERRORTOKEN:
            return self.tokenizer_error()
        return 0

    def expect_token(self, type_):
        if self.mark == self.fill:
            self.fill_token()
        t = self.tokens[self.mark]
        if t.type != type_:
            return None
        self.mark += 1
        return t

    def expect_forced_token(self, type_, expected, site=None):
        if self.mark == self.fill:
            self.fill_token()
        t = self.tokens[self.mark]
        if t.type != type_:
            self.site_hint = site
            return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(self, t, "expected '%s'", expected)
        self.mark += 1
        return t

    def expect_forced_result(self, result, expected, site=None):
        if result is None:
            self.site_hint = site
            return RAISE_SYNTAX_ERROR(self, "expected (%s)", expected)
        return result

    def expect_soft_keyword(self, keyword):
        if self.mark == self.fill:
            self.fill_token()
        t = self.tokens[self.mark]
        if t.type != NAME:
            return None
        if t.bytes != keyword.encode("ascii"):
            return None
        return self.name_token()

    def get_last_nonwhitespace_token(self):
        token = None
        for m in range(self.mark - 1, -1, -1):
            token = self.tokens[m]
            if token.type != ENDMARKER and (token.type < NEWLINE or token.type > DEDENT):
                break
        return token

    def lookahead(self, positive, func, *args):
        mark = self.mark
        res = func(*args)
        self.mark = mark
        return (res is not None) == bool(positive)

    def name_from_token(self, t):
        if t is None:
            return None
        ident = new_identifier(t.bytes)
        return _PyAST_Name(ident, "Load", t.lineno, t.col_offset, t.end_lineno, t.end_col_offset)

    def name_token(self):
        return self.name_from_token(self.expect_token(NAME))

    def string_token(self):
        return self.expect_token(STRING)

    def soft_keyword_token(self):
        t = self.expect_token(NAME)
        if t is None:
            return None
        the_token = t.bytes
        size = len(the_token)
        for keyword in self.SOFT_KEYWORDS:
            # strncmp(*keyword, the_token, size) == 0
            kb = keyword.encode("ascii")
            if _strncmp_eq(kb, the_token, size):
                return self.name_from_token(t)
        return None

    def number_token(self):
        t = self.expect_token(NUMBER)
        if t is None:
            return None
        num_raw = t.bytes.decode("ascii")
        try:
            c = parsenumber(num_raw)
        except ValueError as exc:
            self.site_hint = "pegen.c:_PyPegen_number_token"
            return RAISE_ERROR_KNOWN_LOCATION(
                self, "SyntaxError", t.lineno, -1, t.end_lineno, -1,
                "%S - Consider hexadecimal for huge integer literals to avoid decimal conversion limits.", exc)
        return _PyAST_Constant(c, None, t.lineno, t.col_offset, t.end_lineno, t.end_col_offset)

    # -- memo -------------------------------------------------------------------------------
    def is_memoized(self, type_):
        if self.mark == self.fill:
            self.fill_token()
        entry = self.memo.get((self.mark, type_))
        if entry is None:
            return False, None
        self.mark = entry[1]
        return True, entry[0]

    def insert_memo(self, mark, type_, node):
        self.memo[(mark, type_)] = (node, self.mark)

    update_memo = insert_memo

    # -- pegen_errors.c ---------------------------------------------------------------------
    def raise_error(self, errtype, use_mark, errmsg, *args):
        if self.error_indicator and self.err is not None:
            raise Abort()
        if self.fill == 0:
            return self.raise_error_known_location(errtype, 0, 0, 0, -1, errmsg, *args)
        if use_mark and self.mark == self.fill:
            self.fill_token()
        if self.known_err_token is not None:
            t = self.known_err_token
        else:
            t = self.tokens[self.mark if use_mark else self.fill - 1]
        tok = self.tok
        if t.col_offset == -1:
            if tok.cur == tok.buf:
                col_offset = 0
            else:
                col_offset = tok.cur - tok.line_start
        else:
            col_offset = t.col_offset + 1
        end_col_offset = -1
        if t.end_col_offset != -1:
            end_col_offset = t.end_col_offset + 1
        return self.raise_error_known_location(errtype, t.lineno, col_offset, t.end_lineno, end_col_offset,
                                               errmsg, *args)

    def error_line_for(self, lineno):
        tok = self.tok
        if tok.lineno <= lineno and tok.inp > tok.buf:
            return tok.s[tok.buf:tok.inp].decode("utf-8", "replace")
        return self.error_line_from_tokenizer_buffers(lineno)

    def error_line_from_tokenizer_buffers(self, lineno):
        tok = self.tok
        s = tok.str
        cur = 0
        relative_lineno = lineno - self.starting_lineno + 1 if self.starting_lineno else lineno
        buf_end = tok.inp if tok.str is tok.s else len(s)
        if buf_end < cur:
            buf_end = len(s)
        for _ in range(relative_lineno - 1):
            nl = s.find(b"\n", cur)
            if nl < 0 or nl + 1 > buf_end:
                break
            cur = nl + 1
        nl = s.find(b"\n", cur)
        if nl < 0:
            nl = len(s)
        return s[cur:nl].decode("utf-8", "replace")

    def raise_error_known_location(self, errtype, lineno, col_offset, end_lineno, end_col_offset, errmsg, *args):
        if self.error_indicator and self.err is not None:
            raise Abort()
        tok = self.tok
        if end_lineno == CURRENT_POS:
            end_lineno = tok.lineno
        if end_col_offset == CURRENT_POS:
            end_col_offset = tok.cur - tok.line_start
        msg = cformat(errmsg, args)
        error_line = self.error_line_for(lineno)
        col_number = byte_offset_to_character_offset(error_line, col_offset)
        end_col_number = end_col_offset
        if end_col_offset > 0:
            end_col_number = byte_offset_to_character_offset(error_line, end_col_offset)
        return self.set_err(Err(errtype, msg, lineno, col_number, end_lineno, end_col_number, error_line))

    def raise_unclosed_parentheses_error(self):
        tok = self.tok
        self.site_hint = "pegen_errors.c:raise_unclosed_parentheses_error"
        error_lineno = tok.parenlinenostack[tok.level - 1]
        error_col = tok.parencolstack[tok.level - 1]
        return RAISE_ERROR_KNOWN_LOCATION(self, "SyntaxError", error_lineno, error_col, error_lineno, -1,
                                          "'%c' was never closed", tok.parenstack[tok.level - 1])

    def tokenizer_error(self):
        tok = self.tok
        if tok.error is not None:
            self.site_hint = "lexer.c"
            return self.set_err(self._take_tok_error())
        self.site_hint = "pegen_errors.c:_Pypegen_tokenizer_error"
        msg = None
        errtype = "SyntaxError"
        col_offset = -1
        self.error_indicator = 1
        done = tok.done
        if done == L.E_TOKEN:
            msg = "invalid token"
        elif done == L.E_EOF:
            if tok.level:
                return self.raise_unclosed_parentheses_error()
            return RAISE_SYNTAX_ERROR(self, "unexpected EOF while parsing")
        elif done == L.E_DEDENT:
            return RAISE_INDENTATION_ERROR(self, "unindent does not match any outer indentation level")
        elif done == L.E_TABSPACE:
            errtype = "TabError"
            msg = "inconsistent use of tabs and spaces in indentation"
        elif done == L.E_TOODEEP:
            errtype = "IndentationError"
            msg = "too many levels of indentation"
        elif done == L.E_LINECONT:
            col_offset = tok.cur - tok.buf - 1
            msg = "unexpected character after line continuation character"
        elif done == L.E_COLUMNOVERFLOW:
            return self.set_err(Err("OverflowError", "Parser column offset overflow - source line is too big"))
        else:
            msg = "unknown parsing error"
        self.error_indicator = 0      # the raise below sets it (no exception is pending yet)
        return RAISE_ERROR_KNOWN_LOCATION(self, errtype, tok.lineno, col_offset if col_offset >= 0 else 0,
                                          tok.lineno, -1, msg)

    def raise_decode_error(self):
        failure = self.tok.decode_error
        kind = failure.kind if failure is not None else "unicode error"
        text = failure.text if failure is not None else "unknown error"
        self.error_indicator = 0
        self.site_hint = "pegen_errors.c:_Pypegen_raise_decode_error"
        return RAISE_SYNTAX_ERROR(self, "(%s) %U", kind, text)

    def tokenize_full_source_to_check_for_errors(self):
        tok = self.tok
        if tok.prompt is not None:
            return 0
        saved = self.err
        self.err = None
        current_token = self.known_err_token if self.known_err_token is not None else self.tokens[self.fill - 1]
        current_err_line = current_token.lineno
        try:
            while True:
                new = L.Token()
                type_ = tok.get(new)
                if type_ == ERRORTOKEN:
                    if tok.error is not None:
                        self.err = self._take_tok_error()
                        break
                    if tok.done == L.E_DECODE:
                        failure = tok.decode_error
                        self.err = Err("UnicodeDecodeError", failure.text if failure else "")
                        self.err.site = "lexer.c:verify_identifier"
                        break
                    if tok.level != 0:
                        error_lineno = tok.parenlinenostack[tok.level - 1]
                        if current_err_line > error_lineno:
                            self.error_indicator = 0
                            try:
                                self.raise_unclosed_parentheses_error()
                            except Abort:
                                pass
                            break
                    break
                elif type_ == ENDMARKER:
                    break
        finally:
            if self.err is not None and tok.tok_mode_stack_index <= 0:
                pass
            else:
                self.err = saved
        self.error_indicator = 1
        return 0

    def set_syntax_error(self, last_token):
        tok = self.tok
        if self.err is not None:
            is_tok_ok = tok.done == L.E_DONE or tok.done == L.E_OK
            if is_tok_ok and self.err.type in SYNTAX_ERROR_FAMILY:
                self.tokenize_full_source_to_check_for_errors()
            return
        self.action_site = None
        try:
            self.site_hint = "pegen_errors.c:_Pypegen_set_syntax_error"
            if self.fill == 0:
                RAISE_SYNTAX_ERROR(self, "error at start before reading any input")
            if last_token.type == ERRORTOKEN and tok.done == L.E_EOF:
                if tok.level:
                    self.raise_unclosed_parentheses_error()
                else:
                    RAISE_SYNTAX_ERROR(self, "unexpected EOF while parsing")
                return
            self.site_hint = "pegen_errors.c:_Pypegen_set_syntax_error"
            if last_token.type == INDENT or last_token.type == DEDENT:
                RAISE_INDENTATION_ERROR(self, "unexpected indent" if last_token.type == INDENT
                                        else "unexpected unindent")
                return
            self.site_hint = "pegen_errors.c:_Pypegen_set_syntax_error"
            RAISE_SYNTAX_ERROR_KNOWN_LOCATION(self, last_token, "invalid syntax")
        except Abort:
            pass
        else:
            return
        if self.err is not None and self.err.msg == "invalid syntax" and last_token is not None:
            self.tokenize_full_source_to_check_for_errors()

    # -- pegen.c: _PyPegen_run_parser --------------------------------------------------------
    def run(self):
        res = None
        try:
            res = self.r_file()
        except Abort:
            res = None
        if res is not None:
            return res
        if self.err is not None and self.err.type not in SYNTAX_ERROR_FAMILY:
            return None
        self.action_site = None
        last_token = self.tokens[self.fill - 1]
        # reset_parser_state_for_error_pass
        self.memo = {}
        self.mark = 0
        self.call_invalid_rules = 1
        self.level = 0
        if not self.error_indicator:
            try:
                self.r_file()
            except Abort:
                pass
        self.set_syntax_error(last_token)
        return None


def _strncmp_eq(a, b, size):
    """strncmp(a, b, size) == 0 for NUL-terminated a and b (b's bytes object holds no NUL)."""
    for i in range(size):
        ca = a[i] if i < len(a) else 0
        cb = b[i] if i < len(b) else 0
        if ca != cb:
            return False
        if ca == 0:
            return True
    return True


def byte_offset_to_character_offset(line, col_offset):
    data = line.encode("utf-8", "surrogatepass")
    nul = data.find(b"\0")
    length = nul if nul >= 0 else len(data)
    if col_offset > length + 1:
        col_offset = length + 1
    if col_offset < 0:
        col_offset = 0
    # PyUnicode_DecodeUTF8(str, col_offset): the C string's terminating NUL counts when col_offset = len + 1
    return len((data[:length] + bytes(1))[:col_offset].decode("utf-8", "replace"))


def new_identifier(raw):
    ident = raw.decode("utf-8", "surrogateescape")
    if not ident.isascii():
        ident = unicodedata.normalize("NFKC", ident)
    return ident


def parsenumber(s):
    s = s.replace("_", "")
    low = s.lower()
    if s[0] == "0" and len(s) > 1 and low[1] in "xob":
        return int(s, 0)
    if s.isdigit():
        return int(s, 10)
    if low.endswith("j"):
        return complex(0.0, float(s[:-1]))
    return float(s)


# ---------------------------------------------------------------------------------------------
# RAISE_* macros (pegen.h)
# ---------------------------------------------------------------------------------------------
def RAISE_ERROR_KNOWN_LOCATION(p, errtype, lineno, col_offset, end_lineno, end_col_offset, errmsg, *args):
    _col = CURRENT_POS if col_offset == CURRENT_POS else col_offset + 1
    _end = CURRENT_POS if end_col_offset == CURRENT_POS else end_col_offset + 1
    return p.raise_error_known_location(errtype, lineno, _col, end_lineno, _end, errmsg, *args)


def RAISE_SYNTAX_ERROR(p, msg, *args):
    return p.raise_error("SyntaxError", 0, msg, *args)


def RAISE_INDENTATION_ERROR(p, msg, *args):
    return p.raise_error("IndentationError", 0, msg, *args)


def RAISE_SYNTAX_ERROR_ON_NEXT_TOKEN(p, msg, *args):
    return p.raise_error("SyntaxError", 1, msg, *args)


def RAISE_SYNTAX_ERROR_KNOWN_RANGE(p, a, b, msg, *args):
    return RAISE_ERROR_KNOWN_LOCATION(p, "SyntaxError", a.lineno, a.col_offset, b.end_lineno, b.end_col_offset,
                                      msg, *args)


def RAISE_SYNTAX_ERROR_KNOWN_LOCATION(p, a, msg, *args):
    return RAISE_ERROR_KNOWN_LOCATION(p, "SyntaxError", a.lineno, a.col_offset, a.end_lineno, a.end_col_offset,
                                      msg, *args)


def RAISE_SYNTAX_ERROR_STARTING_FROM(p, a, msg, *args):
    return RAISE_ERROR_KNOWN_LOCATION(p, "SyntaxError", a.lineno, a.col_offset, CURRENT_POS, CURRENT_POS, msg, *args)


def RAISE_SYNTAX_ERROR_INVALID_TARGET(p, type_, e):
    invalid_target = _PyPegen_get_invalid_target(e, type_)
    if invalid_target is not None:
        if type_ in ("STAR_TARGETS", "FOR_TARGETS"):
            msg = "cannot assign to %s"
        else:
            msg = "cannot delete %s"
        return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(p, invalid_target, msg, _PyPegen_get_expr_name(invalid_target))
    return None


def CHECK_VERSION(p, node):
    return node


def PyErr_Occurred(p):
    return p.err is not None


# ---------------------------------------------------------------------------------------------
# action_helpers.c
# ---------------------------------------------------------------------------------------------
def _PyPegen_dummy_name(p, *args):
    return DUMMY_NAME


def _PyPegen_singleton_seq(p, a):
    return [a]


def _PyPegen_seq_insert_in_front(p, a, seq):
    if seq is None:
        return [a]
    return [a] + list(seq)


def _PyPegen_seq_append_to_end(p, seq, a):
    if seq is None:
        return [a]
    return list(seq) + [a]


def _PyPegen_seq_flatten(p, seqs):
    out = []
    for inner in seqs:
        out.extend(inner)
    return out


def _PyPegen_join_names_with_dot(p, first_name, second_name):
    return _PyAST_Name(f"{first_name.id}.{second_name.id}", "Load", first_name.lineno, first_name.col_offset,
                       second_name.end_lineno, second_name.end_col_offset)


def _PyPegen_seq_count_dots(seq):
    n = 0
    for t in seq:
        n += 3 if t.type == ELLIPSIS else 1
    return n


def _PyPegen_alias_for_star(p, lineno, col_offset, end_lineno, end_col_offset, arena):
    return _PyAST_alias("*", None, lineno, col_offset, end_lineno, end_col_offset)


def _PyPegen_map_names_to_ids(p, seq):
    return [e.id for e in seq]


def _PyPegen_cmpop_expr_pair(p, cmpop, expr):
    return _Pair(cmpop=cmpop, expr=expr)


def _PyPegen_get_cmpops(p, seq):
    return [pair.cmpop for pair in seq]


def _PyPegen_get_exprs(p, seq):
    return [pair.expr for pair in seq]


def _set_seq_context(p, seq, ctx):
    if not seq:
        return None
    return [_PyPegen_set_expr_context(p, e, ctx) for e in seq]


def _PyPegen_set_expr_context(p, expr, ctx):
    k = expr.kind
    if k == "Name":
        return _PyAST_Name(expr.id, ctx, expr.lineno, expr.col_offset, expr.end_lineno, expr.end_col_offset)
    if k == "Tuple":
        return _PyAST_Tuple(_set_seq_context(p, expr.elts, ctx), ctx, expr.lineno, expr.col_offset, expr.end_lineno,
                            expr.end_col_offset)
    if k == "List":
        return _PyAST_List(_set_seq_context(p, expr.elts, ctx), ctx, expr.lineno, expr.col_offset, expr.end_lineno,
                           expr.end_col_offset)
    if k == "Subscript":
        return _PyAST_Subscript(expr.value, expr.slice, ctx, expr.lineno, expr.col_offset, expr.end_lineno,
                                expr.end_col_offset)
    if k == "Attribute":
        return _PyAST_Attribute(expr.value, expr.attr, ctx, expr.lineno, expr.col_offset, expr.end_lineno,
                                expr.end_col_offset)
    if k == "Starred":
        return _PyAST_Starred(_PyPegen_set_expr_context(p, expr.value, ctx), ctx, expr.lineno, expr.col_offset,
                              expr.end_lineno, expr.end_col_offset)
    return expr


def _PyPegen_key_value_pair(p, key, value):
    return _Pair(key=key, value=value)


def _PyPegen_get_keys(p, seq):
    return [pair.key for pair in (seq or ())]


def _PyPegen_get_values(p, seq):
    return [pair.value for pair in (seq or ())]


def _PyPegen_key_pattern_pair(p, key, pattern):
    return _Pair(key=key, pattern=pattern)


def _PyPegen_get_pattern_keys(p, seq):
    return [pair.key for pair in seq]


def _PyPegen_get_patterns(p, seq):
    return [pair.pattern for pair in seq]


def _PyPegen_name_default_pair(p, arg, value, tc):
    return _Pair(arg=_PyPegen_add_type_comment_to_arg(p, arg, tc), value=value)


def _PyPegen_slash_with_default(p, plain_names, names_with_defaults):
    return _Pair(plain_names=plain_names, names_with_defaults=names_with_defaults)


def _PyPegen_star_etc(p, vararg, kwonlyargs, kwarg):
    return _Pair(vararg=vararg, kwonlyargs=kwonlyargs, kwarg=kwarg)


def _PyPegen_join_sequences(p, a, b):
    return list(a) + list(b)


def _PyPegen_make_arguments(p, slash_without_default, slash_with_default, plain_names, names_with_default, star_etc):
    if slash_without_default is not None:
        posonlyargs = slash_without_default
    elif slash_with_default is not None:
        posonlyargs = list(slash_with_default.plain_names) + [x.arg for x in slash_with_default.names_with_defaults]
    else:
        posonlyargs = []
    if plain_names is not None and names_with_default is not None:
        posargs = list(plain_names) + [x.arg for x in names_with_default]
    elif plain_names is None and names_with_default is not None:
        posargs = [x.arg for x in names_with_default]
    elif plain_names is not None:
        posargs = plain_names
    else:
        posargs = []
    if slash_with_default is not None and names_with_default is not None:
        posdefaults = [x.value for x in slash_with_default.names_with_defaults] + [x.value for x in names_with_default]
    elif slash_with_default is None and names_with_default is not None:
        posdefaults = [x.value for x in names_with_default]
    elif slash_with_default is not None:
        posdefaults = [x.value for x in slash_with_default.names_with_defaults]
    else:
        posdefaults = []
    vararg = star_etc.vararg if star_etc is not None else None
    if star_etc is not None and star_etc.kwonlyargs is not None:
        kwonlyargs = [x.arg for x in star_etc.kwonlyargs]
        kwdefaults = [x.value for x in star_etc.kwonlyargs]
    else:
        kwonlyargs, kwdefaults = [], []
    kwarg = star_etc.kwarg if star_etc is not None else None
    return _PyAST_arguments(posonlyargs, posargs, vararg, kwonlyargs, kwdefaults, kwarg, posdefaults)


def _PyPegen_empty_arguments(p):
    return _PyAST_arguments([], [], None, [], [], None, [])


def _PyPegen_augoperator(p, kind):
    return _Pair(kind=kind)


def _PyPegen_function_def_decorators(p, decorators, f):
    ctor = _PyAST_AsyncFunctionDef if f.kind == "AsyncFunctionDef" else _PyAST_FunctionDef
    return ctor(f.name, f.args, f.body, decorators, f.returns, f.type_comment, f.type_params,
                f.lineno, f.col_offset, f.end_lineno, f.end_col_offset)


def _PyPegen_class_def_decorators(p, decorators, c):
    return _PyAST_ClassDef(c.name, c.bases, c.keywords, c.body, decorators, c.type_params,
                           c.lineno, c.col_offset, c.end_lineno, c.end_col_offset)


def _PyPegen_keyword_or_starred(p, element, is_keyword):
    return _Pair(element=element, is_keyword=is_keyword)


def _PyPegen_seq_extract_starred_exprs(p, kwargs):
    out = [k.element for k in kwargs if not k.is_keyword]
    return out or None


def _PyPegen_seq_delete_starred_exprs(p, kwargs):
    out = [k.element for k in kwargs if k.is_keyword]
    return out or None


def _PyPegen_ensure_imaginary(p, exp):
    if exp.kind != "Constant" or type(exp.value) is not complex:
        p.site_hint = "action_helpers.c:_PyPegen_ensure_imaginary"
        return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(p, exp, "imaginary number required in complex literal")
    return exp


def _PyPegen_ensure_real(p, exp):
    if exp.kind != "Constant" or type(exp.value) is complex:
        p.site_hint = "action_helpers.c:_PyPegen_ensure_real"
        return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(p, exp, "real number required in complex literal")
    return exp


def _PyPegen_make_module(p, a):
    return _PyAST_Module(a, None)


def _PyPegen_add_type_comment_to_arg(p, a, tc):
    if tc is None:
        return a
    return _PyAST_arg(a.arg, a.annotation, tc.bytes.decode("utf-8"), a.lineno, a.col_offset, a.end_lineno,
                      a.end_col_offset)


def _PyPegen_check_barry_as_flufl(p, t):
    tok_str = t.bytes
    if p.flags & 0x0020 and tok_str != b"<>":
        p.site_hint = "action_helpers.c:_PyPegen_check_barry_as_flufl"
        RAISE_SYNTAX_ERROR(p, "with Barry as BDFL, use '<>' instead of '!='")
        return -1
    if not p.flags & 0x0020:
        return 0 if tok_str == b"!=" else 1
    return 0


def _PyPegen_check_legacy_stmt(p, name):
    if name.kind != "Name":
        return 0
    return 1 if name.id in ("print", "exec") else 0


def _result_token_with_metadata(p, result, metadata):
    return _Pair(result=result, metadata=metadata)


def _PyPegen_check_fstring_conversion(p, conv_token, conv):
    if conv_token.lineno != conv.lineno or conv_token.end_col_offset != conv.col_offset:
        p.site_hint = "action_helpers.c:_PyPegen_check_fstring_conversion"
        return RAISE_SYNTAX_ERROR_KNOWN_RANGE(
            p, conv_token, conv, "f-string: conversion type must come right after the exclamanation mark")
    return _result_token_with_metadata(p, conv, conv_token.metadata)


def _is_empty_str_constant(item):
    return item.kind == "Constant" and type(item.value) is str and len(item.value) == 0


def _PyPegen_setup_full_format_spec(p, colon, spec, lineno, col_offset, end_lineno, end_col_offset, arena):
    if spec is None:
        return None
    spec = [item for item in spec if not _is_empty_str_constant(item)]
    if len(spec) == 0 or (len(spec) == 1 and spec[0].kind == "Constant"):
        res = _PyAST_JoinedStr(spec, lineno, col_offset, end_lineno, end_col_offset)
    else:
        res = _PyPegen_concatenate_strings(p, spec, lineno, col_offset, end_lineno, end_col_offset, arena)
    if res is None:
        return None
    return _result_token_with_metadata(p, res, colon.metadata)


_EXPR_NAMES = {
    "Attribute": "attribute", "Subscript": "subscript", "Starred": "starred", "Name": "name", "List": "list",
    "Tuple": "tuple", "Lambda": "lambda", "Call": "function call", "BoolOp": "expression", "BinOp": "expression",
    "UnaryOp": "expression", "GeneratorExp": "generator expression", "Yield": "yield expression",
    "YieldFrom": "yield expression", "Await": "await expression", "ListComp": "list comprehension",
    "SetComp": "set comprehension", "DictComp": "dict comprehension", "Dict": "dict literal", "Set": "set display",
    "JoinedStr": "f-string expression", "FormattedValue": "f-string expression", "Compare": "comparison",
    "IfExp": "conditional expression", "NamedExpr": "named expression",
}


def _PyPegen_get_expr_name(e):
    if e.kind == "Constant":
        value = e.value
        if value is None:
            return "None"
        if value is False:
            return "False"
        if value is True:
            return "True"
        if value is Ellipsis:
            return "ellipsis"
        return "literal"
    name = _EXPR_NAMES.get(e.kind)
    if name is None:
        raise SystemError("unexpected expression in assignment %s (line %d)" % (e.kind, e.lineno))
    return name


def _PyPegen_get_last_comprehension_item(comprehension):
    if not comprehension.ifs:
        return comprehension.iter
    return comprehension.ifs[-1]


def _PyPegen_collect_call_seqs(p, a, b, lineno, col_offset, end_lineno, end_col_offset, arena):
    if b is None:
        return _PyAST_Call(DUMMY_NAME, a, None, lineno, col_offset, end_lineno, end_col_offset)
    starreds = _PyPegen_seq_extract_starred_exprs(p, b)
    keywords = _PyPegen_seq_delete_starred_exprs(p, b)
    args = list(a) + list(starreds or ())
    return _PyAST_Call(DUMMY_NAME, args, keywords, lineno, col_offset, end_lineno, end_col_offset)


def _PyPegen_get_invalid_target(e, targets_type):
    if e is None:
        return None
    k = e.kind
    if k in ("List", "Tuple"):
        for other in e.elts or ():
            child = _PyPegen_get_invalid_target(other, targets_type)
            if child is not None:
                return child
        return None
    if k == "Starred":
        if targets_type == "DEL_TARGETS":
            return e
        return _PyPegen_get_invalid_target(e.value, targets_type)
    if k == "Compare":
        if targets_type == "FOR_TARGETS":
            if e.ops[0] == "In":
                return _PyPegen_get_invalid_target(e.left, targets_type)
            return None
        return e
    if k in ("Name", "Subscript", "Attribute"):
        return None
    return e


def _PyPegen_arguments_parsing_error(p, e):
    kwarg_unpacking = any(kw.arg is None for kw in (e.keywords or ()))
    if kwarg_unpacking:
        msg = "positional argument follows keyword argument unpacking"
    else:
        msg = "positional argument follows keyword argument"
    p.site_hint = "action_helpers.c:_PyPegen_arguments_parsing_error"
    return RAISE_SYNTAX_ERROR(p, msg)


def _PyPegen_nonparen_genexp_in_call(p, args, comprehensions):
    n = len(args.args or ())
    if n <= 1:
        return None
    last = comprehensions[-1]
    p.site_hint = "action_helpers.c:_PyPegen_nonparen_genexp_in_call"
    return RAISE_SYNTAX_ERROR_KNOWN_RANGE(p, args.args[n - 1], _PyPegen_get_last_comprehension_item(last),
                                          "Generator expression must be parenthesized")


def _PyPegen_interactive_exit(p):
    return None


# -- f-strings ------------------------------------------------------------------------------
def _PyPegen_decode_fstring_part(p, is_raw, constant, token):
    bstr = constant.value.encode("utf-8", "surrogatepass")
    if bstr == b"{{" or bstr == b"}}":
        bstr = bstr[:1]
    is_raw = is_raw or b"\\" not in bstr
    s = decode_string(p, is_raw, bstr, token)
    if s is None:
        p.raise_decode_error_from(p.pending_decode)
        return None
    return _PyAST_Constant(s, None, constant.lineno, constant.col_offset, constant.end_lineno,
                           constant.end_col_offset)


def _unpack_top_level_joined_strs(p, raw_expressions):
    out = []
    for expr in raw_expressions:
        if expr.kind == "JoinedStr":
            out.extend(expr.values)
        else:
            out.append(expr)
    return out


def _PyPegen_joined_str(p, a, raw_expressions, b):
    exprs = _unpack_top_level_joined_strs(p, raw_expressions)
    is_raw = b"r" in a.bytes or b"R" in a.bytes
    seq = []
    for item in exprs:
        if item.kind == "Constant":
            item = _PyPegen_decode_fstring_part(p, is_raw, item, b)
            if item is None:
                return None
            if type(item.value) is str and len(item.value) == 0:
                continue
        seq.append(item)
    return _PyAST_JoinedStr(seq, a.lineno, a.col_offset, b.end_lineno, b.end_col_offset)


def _PyPegen_decoded_constant_from_token(p, tok):
    s = decode_string(p, 0, tok.bytes, tok)
    if s is None:
        return _raise_pending_as_is(p, p.pending_decode)
    return _PyAST_Constant(s, None, tok.lineno, tok.col_offset, tok.end_lineno, tok.end_col_offset)


def _PyPegen_constant_from_token(p, tok):
    try:
        s = tok.bytes.decode("utf-8")          # PyUnicode_FromString: strict
    except UnicodeDecodeError as error:
        p.site_hint = "action_helpers.c:_PyPegen_constant_from_token"
        return p.set_err(Err("UnicodeDecodeError", str(error)))
    return _PyAST_Constant(s, None, tok.lineno, tok.col_offset, tok.end_lineno, tok.end_col_offset)


def _PyPegen_constant_from_string(p, tok):
    s = parse_string(p, tok)
    if s is None:
        p.raise_decode_error_from(p.pending_decode)
        return None
    kind = "u" if tok.bytes[:1] == b"u" else None
    return _PyAST_Constant(s, kind, tok.lineno, tok.col_offset, tok.end_lineno, tok.end_col_offset)


def _PyPegen_formatted_value(p, expression, debug, conversion, format_, closing_brace, lineno, col_offset,
                             end_lineno, end_col_offset, arena):
    conversion_val = -1
    if conversion is not None:
        conversion_expr = conversion.result
        first = conversion_expr.id[0]
        if len(conversion_expr.id) > 1 or first not in "sra":
            p.site_hint = "action_helpers.c:_PyPegen_formatted_value"
            return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(
                p, conversion_expr, "f-string: invalid conversion character %R: expected 's', 'r', or 'a'",
                conversion_expr.id)
        conversion_val = ord(first)
    elif debug is not None and format_ is None:
        conversion_val = ord("r")
    formatted_value = _PyAST_FormattedValue(expression, conversion_val,
                                            format_.result if format_ is not None else None,
                                            lineno, col_offset, end_lineno, end_col_offset)
    if debug is not None:
        if conversion is not None:
            debug_end_line = conversion.result.lineno
            debug_end_offset = conversion.result.col_offset
            debug_metadata = conversion.metadata
        elif format_ is not None:
            debug_end_line = format_.result.lineno
            debug_end_offset = format_.result.col_offset + 1
            debug_metadata = format_.metadata
        else:
            debug_end_line = end_lineno
            debug_end_offset = end_col_offset
            debug_metadata = closing_brace.metadata
        debug_text = _PyAST_Constant(debug_metadata, None, lineno, col_offset + 1, debug_end_line,
                                     debug_end_offset - 1)
        return _PyAST_JoinedStr([debug_text, formatted_value], lineno, col_offset, debug_end_line,
                                debug_end_offset)
    return formatted_value


def _PyPegen_concatenate_strings(p, strings, lineno, col_offset, end_lineno, end_col_offset, arena):
    f_string_found = unicode_string_found = bytes_found = 0
    flattened = []
    for elem in strings:
        if elem.kind == "Constant":
            if type(elem.value) is bytes:
                bytes_found = 1
            else:
                unicode_string_found = 1
            flattened.append(elem)
        elif elem.kind == "JoinedStr":
            flattened.extend(elem.values)
            f_string_found = 1
        else:
            flattened.append(elem)
            f_string_found = 1
    if (unicode_string_found or f_string_found) and bytes_found:
        p.site_hint = "action_helpers.c:_PyPegen_concatenate_strings"
        return RAISE_SYNTAX_ERROR(p, "cannot mix bytes and nonbytes literals")
    if bytes_found:
        res = b"".join(elem.value for elem in strings)
        return _PyAST_Constant(res, strings[0].kind_field, lineno, col_offset, end_lineno, end_col_offset)
    if not f_string_found and len(strings) == 1:
        return strings[0]
    values = []
    i = 0
    n = len(flattened)
    while i < n:
        elem = flattened[i]
        if elem.kind == "Constant":
            if i + 1 < n and flattened[i + 1].kind == "Constant":
                first_elem = elem
                kind = elem.kind_field
                parts = []
                last_elem = elem
                j = i
                while j < n:
                    cur = flattened[j]
                    if cur.kind == "Constant":
                        parts.append(cur.value)
                        last_elem = cur
                    else:
                        break
                    j += 1
                i = j - 1
                elem = _PyAST_Constant("".join(parts), kind, first_elem.lineno, first_elem.col_offset,
                                       last_elem.end_lineno, last_elem.end_col_offset)
            if f_string_found and type(elem.value) is str and len(elem.value) == 0:
                i += 1
                continue
        values.append(elem)
        i += 1
    if not f_string_found:
        return values[0]
    return _PyAST_JoinedStr(values, lineno, col_offset, end_lineno, end_col_offset)


# ---------------------------------------------------------------------------------------------
# string_parser.c
# ---------------------------------------------------------------------------------------------
class _Pending:
    __slots__ = ("kind", "text", "exc")

    def __init__(self, kind, text, exc="UnicodeDecodeError"):
        self.kind = kind
        self.text = text
        self.exc = exc


def _raise_decode_error_from(p, pending):
    """_Pypegen_raise_decode_error: a UnicodeError / ValueError becomes a SyntaxError at the last token."""
    if pending is None:
        return None
    p.site_hint = "pegen_errors.c:_Pypegen_raise_decode_error"
    return RAISE_SYNTAX_ERROR(p, "(%s) %U", pending.kind, pending.text)


def _raise_pending_as_is(p, pending):
    """The decoding exception itself propagates (an action returned NULL with it set)."""
    p.site_hint = "action_helpers.c:_PyPegen_decoded_constant_from_token"
    return p.set_err(Err(pending.exc, pending.text))


ParserBase.raise_decode_error_from = _raise_decode_error_from
ParserBase.pending_decode = None


def warn_invalid_escape_sequence(p, first_invalid_escape, t):
    if p.call_invalid_rules:
        return 0
    c = first_invalid_escape[0]
    if (t.type == FSTRING_MIDDLE or t.type == FSTRING_END) and c in (0x7B, 0x7D):
        return 0
    octal = 0x34 <= c <= 0x37
    if octal:
        msg = "invalid octal escape sequence '\\%s'" % first_invalid_escape[:3].decode("latin-1")
    else:
        msg = "invalid escape sequence '\\%s'" % chr(c)
    category = "SyntaxWarning" if p.feature_version >= 12 else "DeprecationWarning"
    p.warnings.append((category, msg, t.lineno))
    return 0


def _first_invalid_unicode_escape(buf):
    """The byte string from the first invalid escape (_PyUnicode_DecodeUnicodeEscapeInternal), or None."""
    i = 0
    n = len(buf)
    while i < n:
        if buf[i] != 0x5C:
            i += 1
            continue
        i += 1
        if i >= n:
            return None
        c = buf[i]
        i += 1
        if c in b"\n\\'\"abfnrtv":
            continue
        if 0x30 <= c <= 0x37:
            ch = c - 0x30
            start = i - 1
            if i < n and 0x30 <= buf[i] <= 0x37:
                ch = (ch << 3) + buf[i] - 0x30
                i += 1
                if i < n and 0x30 <= buf[i] <= 0x37:
                    ch = (ch << 3) + buf[i] - 0x30
                    i += 1
            if ch > 0o377:
                return buf[i - 3:]
            continue
        if c == 0x78:      # x
            i += 2
            continue
        if c == 0x75:      # u
            i += 4
            continue
        if c == 0x55:      # U
            i += 8
            continue
        if c == 0x4E:      # N{...}
            close = buf.find(b"}", i)
            i = n if close < 0 else close + 1
            continue
        return buf[i - 1:]
    return None


def _first_invalid_bytes_escape(buf):
    i = 0
    n = len(buf)
    while i < n:
        if buf[i] != 0x5C:
            i += 1
            continue
        i += 1
        if i >= n:
            return None
        c = buf[i]
        i += 1
        if c in b"\n\\'\"abfnrtv":
            continue
        if 0x30 <= c <= 0x37:
            ch = c - 0x30
            if i < n and 0x30 <= buf[i] <= 0x37:
                ch = (ch << 3) + buf[i] - 0x30
                i += 1
                if i < n and 0x30 <= buf[i] <= 0x37:
                    ch = (ch << 3) + buf[i] - 0x30
                    i += 1
            if ch > 0o377:
                return buf[i - 3:]
            continue
        if c == 0x78:
            i += 2
            continue
        return buf[i - 1:]
    return None


def decode_unicode_with_escapes(p, s, t):
    # "\\" + non-ASCII -> "\\u005c", non-ASCII -> "\\U%08x"
    out = bytearray()
    i = 0
    n = len(s)
    while i < n:
        if s[i] == 0x5C:
            out.append(0x5C)
            i += 1
            if i >= n or s[i] & 0x80:
                out += b"u005c"
                if i >= n:
                    break
        if s[i] & 0x80:
            j = i
            while j < n and s[j] & 0x80:
                j += 1
            try:
                w = s[i:j].decode("utf-8")
            except UnicodeDecodeError as error:
                p.pending_decode = _Pending("unicode error", str(error))
                return None
            for ch in w:
                out += b"\\U%08x" % ord(ch)
            i = j
        else:
            out.append(s[i])
            i += 1
    buf = bytes(out)
    try:
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            v = codecs.unicode_escape_decode(buf)[0]
    except UnicodeDecodeError as error:
        p.pending_decode = _Pending("unicode error", str(error))
        return None
    if t is not None:
        first = _first_invalid_unicode_escape(buf)
        if first is not None:
            warn_invalid_escape_sequence(p, first, t)
    return v


def decode_bytes_with_escapes(p, s, t):
    try:
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            result = codecs.escape_decode(s)[0]
    except ValueError as error:
        p.pending_decode = _Pending("value error", str(error), "ValueError")
        return None
    first = _first_invalid_bytes_escape(s)
    if first is not None:
        warn_invalid_escape_sequence(p, first, t)
    return result


def decode_string(p, raw, s, t):
    if raw:
        try:
            return s.decode("utf-8")
        except UnicodeDecodeError as error:
            p.pending_decode = _Pending("unicode error", str(error))
            return None
    return decode_unicode_with_escapes(p, s, t)


def parse_string(p, t):
    s = t.bytes
    i = 0
    quote = s[0]
    bytesmode = rawmode = 0
    if chr(quote).isalpha():
        while not bytesmode or not rawmode:
            if quote in (0x62, 0x42):
                i += 1
                quote = s[i]
                bytesmode = 1
            elif quote in (0x75, 0x55):
                i += 1
                quote = s[i]
            elif quote in (0x72, 0x52):
                i += 1
                quote = s[i]
                rawmode = 1
            else:
                break
    i += 1
    body = s[i:]
    length = len(body) - 1
    if length >= 4 and body[0] == quote and body[1] == quote:
        body = body[2:]
        length -= 2
        length -= 2
    body = body[:length]
    rawmode = rawmode or b"\\" not in body
    if bytesmode:
        for ch in body:
            if ch >= 0x80:
                p.site_hint = "string_parser.c:_PyPegen_parse_string"
                return RAISE_SYNTAX_ERROR_KNOWN_LOCATION(p, t, "bytes can only contain ASCII literal characters")
        if rawmode:
            return bytes(body)
        return decode_bytes_with_escapes(p, body, t)
    return decode_string(p, rawmode, body, t)
