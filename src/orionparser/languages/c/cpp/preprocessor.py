"""The C preprocessor proper: directives, macro expansion, includes (GNU cpp 11 compatible).

Macro expansion follows cpplib's model, which is what GNU cpp does and what this module must
reproduce token for token: a stack of expansion contexts, a macro is disabled while its context is
live, and a name that refers to a disabled macro is painted blue (``NO_EXPAND``) for good.  Padding
tokens are produced at the same places cpplib produces them, so that the printer can place spaces
and line breaks exactly like ``cpp -E``.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
import hashlib
import os
import re
import time
from typing import NamedTuple

from . import expr as _expr
from .lexer import lex_string, lex_text, paste_lex
from .output import Printer, quote
from .target import TargetProfile
from .tokens import (AVOID_PASTE, BOL, CHAR, EOF, IDENT, NO_EXPAND, NUMBER, OTHER, PADDING, PARAM,
                     PASTE_LEFT, PREV_WHITE, PUNCT, STRING, STRINGIFY, VIA_ARG, PASTED, Expansion, SourceRef, Token, padding)

MAX_INCLUDE_DEPTH = 200
STD_MODE = True          # -std=c17 (not gnu17): affects ", ## __VA_ARGS__" with a lone variadic parameter


# ---------------------------------------------------------------------------------------------------------
# public records
class PreprocessError(Exception):
    """A preprocessing error with its position; ``str()`` is ``file:line:col: message``."""

    def __init__(self, file, line, col, message):
        super().__init__("%s:%s:%s: %s" % (file, line, col, message))
        self.file = file
        self.line = line
        self.col = col
        self.message = message


@dataclass
class Diagnostic:
    file: str | None
    line: int
    col: int
    severity: str        # "warning" | "pedwarn" | "error" | "note"
    message: str

    def __str__(self):
        return "%s:%s:%s: %s: %s" % (self.file, self.line, self.col, self.severity, self.message)


class MacroDef:
    """One ``#define`` (or a predefined / command-line / built-in macro).

    ``params`` is None for object-like macros, else the parameter names (``__VA_ARGS__`` for ``...``);
    ``body_tokens`` the replacement list as written; ``undef_at`` = (file, line) of the ``#undef``
    that ended it (None while it is live or when it was replaced by a redefinition).
    """
    __slots__ = ("name", "params", "variadic", "body_tokens", "file", "line", "col", "function_like", "undef_at",
                 "body", "nparams", "builtin", "disabled", "ref", "used", "redefined_at")

    def __init__(self, name, params, variadic, body_tokens, file, line, col, ref=None, builtin=None):
        self.name = name
        self.params = tuple(params) if params is not None else None
        self.variadic = variadic
        self.body_tokens = body_tokens
        self.file = file
        self.line = line
        self.col = col
        self.function_like = params is not None
        self.undef_at = None
        self.redefined_at = None
        self.body = []
        self.nparams = len(params) if params is not None else 0
        self.builtin = builtin
        self.disabled = False
        self.ref = ref
        self.used = False

    def __repr__(self):
        params = "(%s)" % ", ".join(self.params) if self.params is not None else ""
        return "MacroDef(%s%s = %r @%s:%s)" % (self.name, params, " ".join(t.text for t in self.body_tokens),
                                              self.file, self.line)


@dataclass
class Branch:
    kind: str                     # if / ifdef / ifndef / elif / else
    condition_text: str           # as written (after the directive name), comments included
    normalized: str               # source_map-compatible normalized condition of this branch
    start_line: int
    end_line: int | None          # line of the next #elif/#else/#endif
    taken: bool
    value: int | None             # value of the condition when it was evaluated
    forced: bool = False
    children: list = field(default_factory=list)


@dataclass
class Conditional:
    file: str
    branches: list
    start_line: int
    end_line: int | None = None
    include_stack: tuple = ()
    active: bool = True           # False when the whole group is inside a skipped region

    @property
    def children(self):
        return [c for b in self.branches for c in b.children]


class Include(NamedTuple):
    file: str                     # the file containing the directive
    line: int
    spelling: str                 # the operand as written (after the directive name)
    resolved: str | None          # native path of the file found (None: not found)
    system: bool                  # <...> form
    skipped_by_guard: bool        # not entered: include guard macro defined, or #pragma once
    kind: str = "include"         # include / include_next / import
    col: int = 1
    system_header: bool = False   # the file found is a system header
    header: str = ""              # the header name searched for (after macro expansion)


class FileRecord(NamedTuple):
    path: str
    sha256: str


@dataclass
class Result:
    tokens: list
    text: str
    offsets: list
    macros: list
    conditionals: list
    includes: list
    diagnostics: list
    files: list
    main: str = ""


# ---------------------------------------------------------------------------------------------------------
# helpers shared with source_map.py (same normalization rules; kept in sync by a test)
_BARE = re.compile(r"[A-Za-z_$][\w$]*")
_DEFINED = re.compile(r"defined\s*\(?\s*([A-Za-z_$][\w$]*)\s*\)?")


def normalize_condition(text):
    return re.sub(r"\s+", " ", text).strip()


def _wrapped(text):
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth = 0
    for index, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if depth == 0 and index < len(text) - 1:
            return False
    return True


def negate(cond):
    if cond.startswith("!") and _wrapped(cond[1:]):
        return cond[2:-1]
    if _BARE.fullmatch(cond):
        return "!" + cond
    if cond.startswith("!") and _BARE.fullmatch(cond[1:]):
        return cond[1:]
    return f"!({cond})"


def if_condition(rest):
    match = _DEFINED.fullmatch(rest)
    return match[1] if match else rest


# ---------------------------------------------------------------------------------------------------------
_CACHE = {}          # normcase(host) -> (sha256, LexedFile)


def _load(host):
    """The lexed file, reused while its content is the same (the bytes are read and hashed every time:
    an edit that keeps the size and the modification time must not reuse the old tokens)."""
    with open(host, "rb") as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()
    key = os.path.normcase(host)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == digest:
        return digest, hit[1]
    lx = lex_text(data.decode("utf-8", "surrogateescape"))
    _CACHE[key] = (digest, lx)
    return digest, lx


def clear_cache():
    _CACHE.clear()


class _Ctx:
    __slots__ = ("toks", "pos", "n", "macro")

    def __init__(self, toks, macro):
        self.toks = toks
        self.pos = 0
        self.n = len(toks)
        self.macro = macro


class _Arg:
    __slots__ = ("first", "omitted", "expanded")

    def __init__(self, first, omitted=False):
        self.first = first
        self.omitted = omitted
        self.expanded = None


class _Dir:
    __slots__ = ("host", "spelled", "sysp", "index", "exact")

    def __init__(self, host, spelled, sysp, index, exact=False):
        self.host = host
        self.spelled = spelled
        self.sysp = sysp
        self.index = index        # position in the bracket chain; -1 = directory of the includer
        self.exact = exact        # Linux semantics: file names are case-sensitive (sysroot)


class _If:
    __slots__ = ("line", "skip_elses", "was_skipping", "type", "mi_cmacro", "cond", "branch", "forced", "index",
                 "prior")

    def __init__(self, line, skip_elses, was_skipping, type_, mi_cmacro):
        self.line = line
        self.skip_elses = skip_elses
        self.was_skipping = was_skipping
        self.type = type_
        self.mi_cmacro = mi_cmacro
        self.cond = None
        self.branch = None
        self.forced = None
        self.index = 0
        self.prior = []


class _Buffer:
    __slots__ = ("ref", "lx", "li", "cur", "pos", "cur_index", "ifs", "key", "host", "dir", "is_include")

    def __init__(self, ref, lx, key, host, dir_, is_include):
        self.ref = ref
        self.lx = lx
        self.li = 0
        self.cur = []
        self.pos = 0
        self.cur_index = -1
        self.ifs = []
        self.key = key
        self.host = host
        self.dir = dir_
        self.is_include = is_include


_EOF_ARG = Token("", EOF, None, 0, 0)
_EOF_DIR = Token("", EOF, None, 0, 0)
_EOF_FILE = Token("", EOF, None, 0, 0)
_EOF_BUF = Token("", EOF, None, 0, 0)     # end of one file while collecting macro arguments

_BUILTINS = ("__FILE__", "__LINE__", "__DATE__", "__TIME__", "__TIMESTAMP__", "__COUNTER__", "__INCLUDE_LEVEL__",
             "__BASE_FILE__", "_Pragma")
_HAS = {"__has_include": "include", "__has_include_next": "include_next", "__has_attribute": "attribute",
        "__has_cpp_attribute": "cpp_attribute", "__has_c_attribute": "c_attribute", "__has_builtin": "builtin"}
_INTERNAL_PRAGMAS = {"once", "push_macro", "pop_macro"}
_INTERNAL_GCC_PRAGMAS = {"poison", "system_header", "dependency", "warning", "error"}
_DEFERRED_PRAGMAS = {"message", "redefine_extname", "scalar_storage_order"}
_DIRECTIVES = {"define", "include", "endif", "ifdef", "if", "else", "ifndef", "undef", "line", "elif", "error",
               "pragma", "warning", "include_next", "ident", "import", "assert", "unassert", "sccs"}
_IF_DIRECTIVES = {"if", "ifdef", "ifndef"}
_COND_DIRECTIVES = {"if", "ifdef", "ifndef", "elif", "else", "endif"}


def _wsl_path(native):
    p = native.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/?(.*)$", p)
    return "/mnt/" + m.group(1).lower() + ("/" + m.group(2) if m.group(2) else "") if m else p


def _end_of(close):
    """Where an invocation ends, from its closing parenthesis: the parenthesis itself when it is spelled
    in a file, else the end of the outermost invocation it came from."""
    if close is None:
        return None
    if close.expansion:
        return close.expansion[0].end
    return close.ref, close.line, close.col


def _parse_cmdline_define(text):
    """-D argument -> (name, params or None, body)."""
    if "=" in text:
        head, body = text.split("=", 1)
    else:
        head, body = text, "1"
    return head, body


# ---------------------------------------------------------------------------------------------------------
class Preprocessor:
    """Configuration of a preprocessing run (reusable for many files).

    ``include_dirs`` = -I, ``defines`` = -D (``NAME`` or ``NAME=VALUE`` or ``NAME(args)=BODY``),
    ``undefines`` = -U (applied before the -D's), ``forced_includes`` = -include,
    ``system_dirs`` = -isystem (searched before the profile's system directories).
    ``path_style="posix-mnt"`` spells paths in line markers and ``__FILE__`` like WSL GNU cpp
    (``/mnt/c/...``; files of the sysroot as ``/usr/include/...``); ``"native"`` uses Windows paths.
    ``strict=True`` raises :class:`PreprocessError` on the first error; ``strict=False`` records errors
    in ``Result.diagnostics`` and goes on like GNU cpp (``#error`` and missing headers always raise).
    """

    def __init__(self, profile=None, include_dirs=(), defines=(), undefines=(), forced_includes=(),
                 system_dirs=(), path_style="native", strict=True, line_markers=True, options=None):
        if path_style not in ("native", "posix-mnt"):
            raise ValueError("path_style must be 'native' or 'posix-mnt'")
        self.profile = profile if profile is not None else TargetProfile.minimal()
        self.include_dirs = [str(d) for d in include_dirs]
        self.defines = list(defines)
        self.undefines = list(undefines)
        # ``options``: the -D / -U of a command line in their order, [("D", "X=1"), ("U", "Y"), ...]
        # (GCC applies them in that order); without it every -U comes before every -D.
        if options is not None:
            options = [(kind, value) for kind, value in options]
            bad = [kind for kind, _ in options if kind not in ("D", "U")]
            if bad:
                raise ValueError("options: kind must be 'D' or 'U', not %r" % bad[0])
        self.options = options
        self.forced_includes = [str(f) for f in forced_includes]
        self.system_dirs = [str(d) for d in system_dirs]
        self.path_style = path_style
        self.strict = strict
        self.line_markers = line_markers

    def preprocess(self, path, force=None):
        """Preprocess ``path``.  ``force={(file, line): branch_index}`` selects a branch of the
        conditional whose ``#if``/``#ifdef``/``#ifndef`` is at that place, whatever its condition says
        (``branch_index`` counts the #if as 0, then each #elif / #else; ``len(branches)`` = none)."""
        return _Run(self, force or {}).run(str(path))


# ---------------------------------------------------------------------------------------------------------
class _Run:
    def __init__(self, cfg, force):
        self.cfg = cfg
        self.profile = cfg.profile
        self.posix = cfg.path_style == "posix-mnt"
        self.strict = cfg.strict
        self.force = {}
        for (f, line), k in force.items():
            self.force[(os.path.normcase(os.path.abspath(str(f))), int(line))] = k
        self.printer = Printer(cfg.line_markers)
        self.macros = {}
        self.history = []
        self.ctx = []
        self.lookahead = []
        self.buffers = []
        self.buf = None
        self.in_directive = False
        self.dtoks = ()
        self.dpos = 0
        self.prevent_expansion = 0
        self.parsing_args = 0
        self.skipping = False
        self.mi_valid = False
        self.mi_cmacro = None
        self.file_state = {}     # normalized file -> {"once": bool, "imported": bool} (content-based in GCC)
        self.mi_state = {}       # path as spelled -> controlling macro of the include guard (or None)
        self.includes = []
        self.conditionals = []
        self.diagnostics = []
        self.files = {}
        self.counter = 0
        self.poisoned = set()
        self.pushed = {}
        self.pre_depth = 0
        self.last_close = None
        self.exists_cache = {}
        self.list_cache = {}
        now = time.localtime()
        self.date = '"%s %2d %d"' % (time.strftime("%b", now), now.tm_mday, now.tm_year)
        self.time = time.strftime('"%H:%M:%S"', now)
        sysroot = self.profile.sysroot
        self.sysroot = os.path.normcase(os.path.abspath(sysroot)) if sysroot else None
        self.sysroot_raw = os.path.abspath(sysroot) if sysroot else None
        self.builtin_ref = SourceRef("<built-in>", "<built-in>", -1)
        self.cmdline_ref = SourceRef("<command-line>", "<command-line>")
        self.main_ref = None
        self._setup_chain()

    # -- paths ---------------------------------------------------------------------------------------
    def spell(self, host):
        """How a host path is printed (line markers, __FILE__)."""
        if self.posix:
            if self.sysroot_raw:
                norm = os.path.normcase(host)
                if norm.startswith(self.sysroot + os.sep) or norm.startswith(self.sysroot + "/"):
                    return "/" + host[len(self.sysroot_raw) + 1:].replace("\\", "/")
            return _wsl_path(host)
        return host.replace("/", "\\")

    def host_of_spelled(self, name):
        """An absolute #include name -> host path."""
        if self.posix and name.startswith("/"):
            m = re.match(r"^/mnt/([a-zA-Z])(/.*)?$", name)
            if m:
                return m.group(1).upper() + ":" + (m.group(2) or "/")
            if self.sysroot_raw:
                return os.path.join(self.sysroot_raw, *name.strip("/").split("/"))
        return name

    def _setup_chain(self):
        cfg = self.cfg
        chain = []
        seen = set()
        system = []
        for d in cfg.system_dirs:
            system.append((os.path.abspath(d), 2, False))      # -isystem: "3 4" in C, like the defaults
        for sd in self.profile.system_dirs:
            system.append((sd.host, sd.sysp, True))
        sys_keys = {os.path.normcase(os.path.normpath(h)) for h, _, _ in system}
        for d in cfg.include_dirs:
            host = os.path.abspath(d).rstrip("\\/") or os.path.abspath(d)
            key = os.path.normcase(os.path.normpath(host))
            if key in seen or key in sys_keys or not os.path.isdir(host):
                continue      # GCC drops duplicates and -I dirs that are also system dirs
            seen.add(key)
            chain.append(_Dir(host, self.spell(host), 0, len(chain)))
        for host, sysp, exact in system:
            key = os.path.normcase(os.path.normpath(host))
            if key in seen or not os.path.isdir(host):
                continue
            seen.add(key)
            chain.append(_Dir(host, self.spell(host), sysp, len(chain), exact))
        self.chain = chain

    def _isfile(self, host, exact):
        hit = self.exists_cache.get(host)
        if hit is not None:
            return hit
        ok = os.path.isfile(host)
        if ok and exact:
            ok = self._exact_case(host)
        if ok and ".." in host:
            ok = self._dotdot_ok(host)
        self.exists_cache[host] = ok
        return ok

    @staticmethod
    def _dotdot_ok(host):
        """POSIX resolves ``a/../b`` through ``a``, which must exist; Windows drops ``a/..`` lexically."""
        parts = re.split(r"[\\/]", host)
        for k, part in enumerate(parts):
            if part == ".." and k > 0 and parts[k - 1] not in ("", ".", ".."):
                if not os.path.isdir("/".join(parts[:k]) or "/"):
                    return False
        return True

    def _exact_case(self, host):
        """On Windows the sysroot is case-insensitive; Linux is not: check every component's case."""
        root = self.sysroot_raw
        if not root or not os.path.normcase(host).startswith(self.sysroot):
            return True
        rel = host[len(root):].replace("\\", "/").strip("/")
        cur = root
        for part in rel.split("/"):
            if part in ("", ".", ".."):
                cur = os.path.join(cur, part)
                continue
            names = self.list_cache.get(cur)
            if names is None:
                try:
                    names = set(os.listdir(cur))
                except OSError:
                    names = set()
                self.list_cache[cur] = names
            if part not in names:
                return False
            cur = os.path.join(cur, part)
        return True

    def _join_spelled(self, dir_spelled, name):
        if self.posix:
            if not dir_spelled:
                return name
            return dir_spelled + name if dir_spelled.endswith("/") else dir_spelled + "/" + name
        name = name.replace("/", "\\")
        if not dir_spelled:
            return name
        return dir_spelled + name if dir_spelled.endswith("\\") else dir_spelled + "\\" + name

    def find_header(self, fname, angled, kind, buf):
        """-> (host, spelled, dir) or None."""
        absolute = fname.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", fname)) or fname.startswith("\\")
        if absolute:
            host = self.host_of_spelled(fname)
            if self._isfile(host, self.sysroot is not None and os.path.normcase(host).startswith(self.sysroot)):
                return host, fname if self.posix else fname.replace("/", "\\"), None
            return None
        candidates = []
        if kind == "include_next" and buf is not None and buf.dir is not None:
            start = buf.dir.index + 1 if buf.dir.index >= 0 else 0
            candidates = self.chain[start:]
        elif angled:
            candidates = self.chain
        else:
            if buf is not None:
                ref = buf.ref
                spelled = ref.spelled
                cut = spelled.rfind("/" if self.posix else "\\")
                dir_spelled = spelled[:cut + 1] if cut >= 0 else ""
                dir_host = os.path.dirname(buf.host)
                exact = self.sysroot is not None and os.path.normcase(dir_host).startswith(self.sysroot)
                candidates = [_Dir(dir_host, dir_spelled, ref.sysp, -1, exact)]
            candidates = candidates + self.chain
        for d in candidates:
            host = os.path.join(d.host, *fname.split("/"))
            if self._isfile(host, d.exact):
                return host, self._join_spelled(d.spelled, fname), d
        return None

    # -- diagnostics -----------------------------------------------------------------------------------
    def _where(self, at):
        if at is None:
            b = self.buf
            return (b.ref.path if b else None), 0, 0, (b.ref.sysp if b else 0)
        if isinstance(at, Token):
            ref = at.ref
            if ref is None:
                b = self.buf
                return (b.ref.path if b else None), 0, 0, 0
            return ref.path, at.line, at.col, ref.sysp
        return at[0], at[1], at[2], 0

    def error(self, at, message, fatal=False):
        file, line, col, _ = self._where(at)
        if self.strict or fatal:
            raise PreprocessError(file, line, col, message)
        self.diagnostics.append(Diagnostic(file, line, col, "error", message))

    def warn(self, at, message, severity="warning"):
        file, line, col, sysp = self._where(at)
        if sysp > 0:
            return            # GCC does not report warnings in system headers
        self.diagnostics.append(Diagnostic(file, line, col, severity, message))

    # -- files -------------------------------------------------------------------------------------------
    def _open(self, host):
        try:
            digest, lx = _load(host)
        except OSError as error:
            return None, error
        self.files.setdefault(os.path.normcase(os.path.abspath(host)), FileRecord(host, digest))
        return lx, None

    def push_file(self, host, spelled, sysp, parent_ref, include_line, dir_, is_include):
        lx, err = self._open(host)
        if lx is None:
            return None
        native = os.path.abspath(host) if not host.startswith("<") else host
        ref = SourceRef(native, spelled, sysp, parent_ref, include_line, dir_, host)
        key = os.path.normcase(os.path.normpath(native))
        b = _Buffer(ref, lx, key, host, dir_, is_include)
        for line, col, sev, msg in lx.diags:
            if sev == "error":
                self.error((native, line, col), msg)
            elif not sysp:
                self.diagnostics.append(Diagnostic(native, line, col, sev, msg))
        self.buffers.append(b)
        self.buf = b
        self.mi_valid = True
        self.mi_cmacro = None
        return b

    def pop_buffer(self):
        b = self.buffers.pop()
        self.buf = self.buffers[-1] if self.buffers else None
        for frame in reversed(b.ifs):
            self.error((b.ref.path, frame.line, 0), "unterminated #%s" % frame.type)
        self.skipping = False
        if b.ref.spelled not in self.mi_state:
            self.mi_state[b.ref.spelled] = self.mi_cmacro if self.mi_valid else None
        if b.is_include and self.buf is not None:
            parent = self.buf.ref
            self.printer.leave(parent, b.ref.include_line + 1)
            self.mi_valid = False
        return b

    # -- token sources ---------------------------------------------------------------------------------
    def next_line(self):
        """Load the next line that is not skipped into the current buffer; False at the end of input."""
        while True:
            b = self.buf
            if b is None:
                return False
            lx = b.lx
            lines = lx.lines
            if b.li >= len(lines):
                if self.parsing_args:
                    return None       # GCC: no argument collection across the end of a file
                if b.is_include or len(self.buffers) > 1:
                    self.pop_buffer()
                    continue
                self.pop_buffer()
                return False
            if self.skipping:
                d = lx.directives
                k = bisect_left(d, b.li)
                if k == len(d):
                    b.li = len(lines)
                    continue
                idx = d[k]
                b.li = idx + 1
                self.skipped_directive(b, idx)
                continue
            idx = b.li
            b.li = idx + 1
            raw = lines[idx]
            if not raw:
                continue
            ref = b.ref
            cur = []
            for r in raw:
                t = Token(r[1], r[0], ref, r[2], r[3], r[4])
                t.off = r[5]
                cur.append(t)
            b.cur = cur
            b.pos = 0
            b.cur_index = idx
            return True

    def lex_token(self):
        if self.in_directive:
            if self.dpos < len(self.dtoks):
                t = self.dtoks[self.dpos]
                self.dpos += 1
                return t
            return _EOF_DIR
        while True:
            if self.lookahead:
                t = self.lookahead.pop()
            else:
                b = self.buf
                if b is not None and b.pos < len(b.cur):
                    t = b.cur[b.pos]
                    b.pos += 1
                else:
                    more = self.next_line()
                    if more:
                        continue
                    return _EOF_BUF if more is None else _EOF_FILE
            if t.flags & BOL:
                if t.kind == PUNCT and (t.text == "#" or t.text == "%:") and self.parsing_args != 1:
                    self.handle_directive()
                    continue
                if not self.parsing_args:
                    self.printer.line_change(t)
                elif self.parsing_args == 2:
                    t.flags |= PREV_WHITE     # a newline inside macro arguments is white space
            self.mi_valid = False
            if self.poisoned and t.kind == IDENT and t.text in self.poisoned:
                self.error(t, 'attempt to use poisoned "%s"' % t.text)
            return t

    def backup(self, tok):
        if self.ctx:
            self.ctx[-1].pos -= 1
        elif self.in_directive:
            self.dpos -= 1
        else:
            self.lookahead.append(tok)

    def pop_ctx(self):
        c = self.ctx.pop()
        m = c.macro
        if m is not None:
            m.disabled = False

    def get_token(self):
        """cpp_get_token: the next token of the macro-expanded stream (may be padding)."""
        ctx = self.ctx
        while True:
            if ctx:
                c = ctx[-1]
                if c.pos < c.n:
                    t = c.toks[c.pos]
                    c.pos += 1
                    if t.flags & PASTE_LEFT:
                        self.paste_all(t, c)
                        if self.in_directive:
                            continue
                        return padding(t)
                else:
                    self.pop_ctx()
                    if self.in_directive:
                        continue
                    return AVOID_PASTE
            else:
                t = self.lex_token()
            if t.kind != IDENT or t.flags & NO_EXPAND:
                return t
            m = self.macros.get(t.text)
            if m is None:
                return t
            if m.disabled:
                return t.copy(flags=t.flags | NO_EXPAND)
            if self.prevent_expansion:
                return t
            r = self.enter_macro(m, t)
            if r:
                if self.in_directive or r == 2:
                    continue
                return padding(t)
            return t

    def get_nonpad(self):
        while True:
            t = self.get_token()
            if t.kind != PADDING:
                return t

    # -- macro expansion -----------------------------------------------------------------------------------
    def enter_macro(self, m, t):
        self.mi_valid = False
        if m.builtin is not None:
            return self.builtin(m, t)
        m.used = True
        if m.function_like:
            self.prevent_expansion += 1
            self.parsing_args = 1
            args = self.funlike_invocation(m, t)
            self.parsing_args = 0
            self.prevent_expansion -= 1
            if args is None:
                return 0
            close = self.last_close
            if m.nparams:
                toks = self.replace_args(m, t, args, close)
            else:
                record = Expansion(m.name, t.ref, t.line, t.col, False, m.file, m.line)
                record._end = _end_of(close)
                chain = t.expansion + (record,)
                toks = [x.copy(expansion=chain) for x in m.body]
        else:
            chain = t.expansion + (Expansion(m.name, t.ref, t.line, t.col, False, m.file, m.line),)
            toks = [x.copy(expansion=chain) for x in m.body]
        m.disabled = True
        self.ctx.append(_Ctx(toks, m))
        return 1

    def funlike_invocation(self, m, name):
        pad = None
        while True:
            tok = self.get_token()
            if tok.kind != PADDING:
                break
            if pad is None or pad.src is None or (not (pad.src.flags & PREV_WHITE) and tok.src is None):
                pad = tok
        if tok.kind == PUNCT and tok.canon == "(":
            self.parsing_args = 2
            return self.collect_args(m, name)
        if tok is not _EOF_FILE and tok is not _EOF_DIR and tok is not _EOF_BUF:
            self.backup(tok)
            if pad is not None:
                self.ctx.append(_Ctx([pad], None))
        return None

    def collect_args(self, m, name):
        nparams = m.nparams
        variadic = m.variadic
        args = []
        last = name
        while True:
            arg = []
            depth = 0
            while True:
                tok = self.get_token()
                k = tok.kind
                if k != PADDING and k != EOF:
                    last = tok
                if k == PADDING:
                    if not arg:
                        continue
                elif k == PUNCT:
                    c = tok.canon
                    if c == "(":
                        depth += 1
                    elif c == ")":
                        if depth == 0:
                            self.last_close = tok
                            break
                        depth -= 1
                    elif c == ",":
                        if depth == 0 and not (variadic and len(args) + 1 == nparams):
                            break
                elif k == EOF:
                    break
                arg.append(tok)
            while arg and arg[-1].kind == PADDING:
                arg.pop()
            args.append(_Arg(arg))
            if k != PUNCT or tok.canon != ",":
                break
        if k == EOF:
            if self.ctx or self.in_directive:
                if tok is not _EOF_DIR:
                    self.backup(tok)
            self.error(self._after(last), 'unterminated argument list invoking macro "%s"' % m.name)
            return None
        argc = len(args)
        if argc == 1 and nparams == 0 and not args[0].first:
            argc = 0
        if argc != nparams:
            if argc < nparams and argc + 1 == nparams and variadic:
                args.append(_Arg([], omitted=True))
            else:
                if argc < nparams:
                    msg = 'macro "%s" requires %d arguments, but only %d given' % (m.name, nparams, argc)
                else:
                    msg = 'macro "%s" passed %d arguments, but takes just %d' % (m.name, argc, nparams)
                self.error(tok, msg)
                return None
        elif variadic and argc == 1 and not args[0].first and not STD_MODE:
            args[0].omitted = True
        return args

    def expand_arg(self, a):
        if a.expanded is not None:
            return a.expanded
        if not a.first:
            a.expanded = []
            return a.expanded
        self.ctx.append(_Ctx(a.first + [_EOF_ARG], None))
        out = []
        get = self.get_token
        while True:
            t = get()
            if t.kind == EOF:
                break
            out.append(t)
        self.ctx.pop()
        a.expanded = out
        return out

    def replace_args(self, m, name, args, close=None):
        """cpplib's replace_args: substitute the arguments, with padding and ## bookkeeping (and __VA_OPT__)."""
        base = name.expansion
        nb = len(base)
        eb = Expansion(m.name, name.ref, name.line, name.col, False, m.file, m.line)
        eb._end = _end_of(close)
        ea = Expansion(m.name, name.ref, name.line, name.col, True, m.file, m.line, eb)
        body_chain = base + (eb,)
        arg_chain = base + (ea,)
        out = []
        body = m.body
        in_directive = self.in_directive
        prev = None
        variadic = m.variadic
        chains = {}
        vstate = 0           # __VA_OPT__: 0 outside, 1 after the name, >= 2 inside its parentheses
        vallowed = None
        vstart = None        # index of the last token of `out` when __VA_OPT__ began (-1: none)
        for src in body:
            if variadic:
                upd = 0          # 0 include, 1 begin, 2 drop, 3 end
                if src.kind == IDENT and src.text == "__VA_OPT__":
                    vstate = 1
                    upd = 1
                elif vstate == 1:
                    vstate = 2
                    upd = 2
                elif vstate >= 2:
                    if vstate == 2:
                        vstate = 3
                    if src.kind == PUNCT and src.canon == "(":
                        vstate += 1
                    elif src.kind == PUNCT and src.canon == ")":
                        vstate -= 1
                        if vstate == 2:
                            vstate = 0
                            upd = 3
                    if upd != 3:
                        if vallowed is None:
                            vallowed = any(t.kind != PADDING for t in self.expand_arg(args[m.nparams - 1]))
                        upd = 0 if vallowed else 2
                if upd:
                    if upd == 1:
                        if prev is not None and not prev.flags & PASTE_LEFT:
                            out.append(padding(src))
                        vstart = len(out) - 1
                    elif upd == 3:
                        start = vstart
                        vstart = None
                        last = len(out) - 1
                        while last >= 0 and last != start and out[last].kind == PADDING:
                            out.pop()
                            last -= 1
                        if start is not None and start >= 0 and last == start and out[start].flags & PASTE_LEFT:
                            t = out[start]
                            out[start] = t.copy(flags=t.flags & ~PASTE_LEFT)
                        if src.flags & PASTE_LEFT:
                            if last >= 0 and out[last].kind != PADDING:
                                t = out[last]
                                out[last] = t.copy(flags=t.flags | PASTE_LEFT)
                        elif not in_directive:
                            out.append(AVOID_PASTE)
                    prev = src
                    continue
            if src.kind != PARAM:
                out.append(src.copy(expansion=body_chain))
                prev = src
                continue
            a = args[src.arg]
            paste_idx = -1
            sflags = src.flags
            after_paste = prev is not None and prev.flags & PASTE_LEFT
            at_vstart = vstart is not None and vstart >= 0 and len(out) - 1 == vstart
            if sflags & STRINGIFY:
                items = [self.stringify(a, src, arg_chain, body_chain)]
                fresh = True
            elif sflags & PASTE_LEFT:
                items = a.first
                fresh = False
            elif after_paste:
                items = a.first
                fresh = False
                if out:
                    last = out[-1]
                    if last.kind == PUNCT and last.canon == "," and variadic and src.arg == m.nparams - 1:
                        if a.omitted:
                            out.pop()
                        else:
                            paste_idx = len(out) - 1
                    elif not items and not at_vstart:
                        paste_idx = len(out) - 1
            else:
                items = self.expand_arg(a)
                fresh = False
                if at_vstart:
                    k = 0
                    while k < len(items) and items[k].kind == PADDING:
                        k += 1
                    items = items[k:]
            if (not in_directive) and prev is not None and not after_paste and not at_vstart:
                out.append(padding(src))
            if items:
                if fresh:
                    out.extend(items)
                else:
                    for t in items:
                        if t.kind == PADDING:
                            out.append(t)
                            continue
                        e = t.expansion
                        if not e:
                            chain = arg_chain
                        elif nb and e[:nb] == base:
                            chain = arg_chain + e[nb:]
                        else:
                            chain = chains.get(e)
                            if chain is None:
                                chain = chains[e] = self._merge_chain(base, ea, e)
                        out.append(t.copy(flags=t.flags | VIA_ARG, expansion=chain))
                if sflags & PASTE_LEFT:
                    paste_idx = len(out) - 1
            if not in_directive and not (sflags & PASTE_LEFT):
                out.append(AVOID_PASTE)
            if paste_idx >= 0:
                t = out[paste_idx]
                out[paste_idx] = t.copy(flags=(t.flags & ~PASTE_LEFT) | (sflags & PASTE_LEFT))
            prev = src
        return out

    @staticmethod
    def _merge_chain(base, ea, e):
        """Chain of an argument token: the invocations it shares with the macro name keep the token's own
        records (body or argument), the name's further records follow (they locate the expansion point,
        as GCC's virtual locations do), then this argument, then the token's inner expansions."""
        k = 0
        n = min(len(base), len(e))
        while k < n and e[k].inv is base[k].inv:
            k += 1
        return e[:k] + base[k:] + (ea,) + e[k:]

    def stringify(self, a, src, arg_chain, body_chain):
        parts = ['"']
        source = None
        backslashes = 0
        started = False
        first_tok = None
        for t in a.first:
            if t.kind == PADDING:
                if source is None or (not (source.flags & PREV_WHITE) and t.src is None):
                    source = t.src
                continue
            if started:
                if source is None:
                    source = t
                if source.flags & PREV_WHITE:
                    parts.append(" ")
            source = None
            if t.kind == STRING or t.kind == CHAR:
                parts.append(quote(t.text))
            else:
                parts.append(t.text)
            if first_tok is None:
                first_tok = t
            started = True
            if t.kind == OTHER and t.text[0] == "\\":
                backslashes += 1
            else:
                backslashes = 0
        text = "".join(parts)
        if backslashes & 1:
            self.warn(src, "invalid string literal, ignoring final '\\'")
            text = text[:-1]
        text += '"'
        if first_tok is not None:
            e = first_tok.expansion
            chain = self._merge_chain(arg_chain[:-1], arg_chain[-1], e) if e else arg_chain
            return Token(text, STRING, first_tok.ref, first_tok.line, first_tok.col, 0, chain)
        return Token(text, STRING, src.ref, src.line, src.col, 0, arg_chain)

    def paste_all(self, lhs, c):
        while c.pos < c.n:
            rhs = c.toks[c.pos]
            c.pos += 1
            if rhs.kind == PADDING:
                lhs = lhs.copy(flags=lhs.flags & ~PASTE_LEFT)
                break
            new = self.paste_tokens(lhs, rhs)
            if new is None:
                c.pos -= 1
                lhs = lhs.copy(flags=lhs.flags & ~PASTE_LEFT)
                break
            lhs = new
            if not rhs.flags & PASTE_LEFT:
                break
        else:
            lhs = lhs.copy(flags=lhs.flags & ~PASTE_LEFT)
        self.ctx.append(_Ctx([lhs], None))

    def paste_tokens(self, lhs, rhs):
        sep = " " if lhs.kind == PUNCT and lhs.canon == "/" and not (rhs.kind == PUNCT and rhs.text == "=") else ""
        text = lhs.text + sep + rhs.text
        r = paste_lex(text)
        if r is None:
            self.error(lhs, 'pasting "%s" and "%s" does not give a valid preprocessing token' % (lhs.text, rhs.text))
            return None
        kind, flags = r
        return Token(text, kind, lhs.ref, lhs.line, lhs.col, flags | (lhs.flags & PREV_WHITE) | PASTED,
                     lhs.expansion)

    # -- built-in macros -------------------------------------------------------------------------------------
    def _point(self, t):
        e = t.expansion
        if e:
            return e[0].call_ref, e[0].call_line
        return t.ref, t.line

    def builtin(self, m, t):
        kind = m.builtin
        if kind == "_Pragma":
            if self.in_directive:
                return 0
            return self.pragma_operator(t)
        if kind in _HAS:
            value = self.has_operator(m.name, _HAS[kind] if kind in _HAS else kind, t)
            text, tk = str(value), NUMBER
        elif kind == "__LINE__":
            ref, line = self._point(t)
            text, tk = str(line + ref.delta), NUMBER
        elif kind == "__FILE__":
            ref, _ = self._point(t)
            text, tk = '"%s"' % quote(ref.presumed), STRING
        elif kind == "__BASE_FILE__":
            text, tk = '"%s"' % quote(self.main_ref.spelled), STRING
        elif kind == "__INCLUDE_LEVEL__":
            # -include files sit on top of the main file in GCC (which is pushed first)
            text, tk = str(max(len(self.buffers) - 1 + self.pre_depth, 0)), NUMBER
        elif kind == "__COUNTER__":
            text, tk = str(self.counter), NUMBER
            self.counter += 1
        elif kind == "__DATE__":
            text, tk = self.date, STRING
        elif kind == "__TIME__":
            text, tk = self.time, STRING
        elif kind == "__TIMESTAMP__":
            b = self.buf
            try:
                stamp = time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(os.path.getmtime(b.host)))
                parts = stamp.split(" ")
                parts[2] = "%2d" % int(parts[2])
                text = '"%s"' % " ".join(parts)
            except (OSError, AttributeError):
                text = '"??? ??? ?? ??:??:?? ????"'
            tk = STRING
        else:
            return 0
        new = Token(text, tk, t.ref, t.line, t.col, 0,
                    t.expansion + (Expansion(m.name, t.ref, t.line, t.col, False, None, None),))
        self.ctx.append(_Ctx([new], None))
        return 1

    def has_operator(self, name, kind, t):
        if kind in ("include", "include_next"):
            if not self.in_directive:
                self.error(t, '"%s" used outside of preprocessing directive' % name)
            tok = self.get_nonpad()
            paren = tok.kind == PUNCT and tok.canon == "("
            if paren:
                tok = self.get_nonpad()
            else:
                self.error(t, 'missing \'(\' before "%s" operand' % name)
            fname = None
            angled = True
            if tok.kind == STRING and tok.text.startswith('"'):
                fname = tok.text[1:-1]
                angled = False
            elif tok.kind == PUNCT and tok.canon == "<":
                fname = self.glue_header()
            else:
                self.error(tok, 'operator "%s" requires a header-name' % name)
            value = 0
            if fname is not None and self.find_header(fname, angled, kind, self.buf) is not None:
                value = 1
            if paren:
                tok = self.get_nonpad()
                if not (tok.kind == PUNCT and tok.canon == ")"):
                    self.error(tok, 'missing \')\' after "%s" operand' % name)
            return value
        # GCC reads the operand with macro expansion (c_common_has_attribute: get_token_no_padding).
        tok = self.get_nonpad()
        if not (tok.kind == PUNCT and tok.canon == "("):
            self.error(t, 'missing \'(\' after "%s"' % name)
            return 0
        tok = self.get_nonpad()
        if tok.kind != IDENT:
            self.error(tok, 'macro "%s" requires an identifier' % name)
            return 0
        attr = tok.text
        tok = self.get_nonpad()
        if tok.kind == PUNCT and tok.text == ":":       # gnu::x is not one token in C17
            self.error(tok, 'missing \')\' after "%s"' % name)
            return 0
        if not (tok.kind == PUNCT and tok.canon == ")"):
            self.error(tok, 'missing \')\' after "%s"' % name)
        table = self.profile.has.get(kind, {})
        if attr in table:
            return table[attr]
        if kind != "builtin" and len(attr) > 4 and attr.startswith("__") and attr.endswith("__"):
            plain = attr[2:-2]
            if plain in table:
                return table[plain]
        if table:
            self.warn(t, '%s(%s) is not in the target profile; assumed 0' % (name, attr), "note")
        return 0

    def glue_header(self):
        parts = []
        while True:
            tok = self.get_nonpad()
            if tok.kind == PUNCT and tok.canon == ">":
                break
            if tok.kind == EOF:
                self.error(tok, "missing terminating > character")
                break
            if tok.flags & PREV_WHITE:
                parts.append(" ")       # glue_header: a space where the token had white space before
            parts.append(tok.text)
        return "".join(parts)

    # -- directives ----------------------------------------------------------------------------------------------
    def handle_directive(self):
        b = self.buf
        toks = b.cur
        b.pos = len(toks)
        saved_args, saved_prevent = self.parsing_args, self.prevent_expansion
        if saved_args:
            self.parsing_args = 0
            self.prevent_expansion = 0
        saved_ctx = self.ctx
        self.ctx = []
        try:
            if len(toks) == 1:
                return            # null directive
            nt = toks[1]
            if self.poisoned and not (nt.text == "pragma" and len(toks) > 3 and toks[3].text == "poison"):
                for t in toks[2:]:
                    if t.kind == IDENT and t.text in self.poisoned:
                        self.error(t, 'attempt to use poisoned "%s"' % t.text)
                        break
            if nt.kind == IDENT and nt.text in _DIRECTIVES:
                d = nt.text
                if d not in _IF_DIRECTIVES:
                    self.mi_valid = False
                getattr(self, "do_" + d)(b, toks)
            elif nt.kind == NUMBER:
                self.mi_valid = False
                self.do_linemarker(b, toks)
            else:
                self.error(nt, "invalid preprocessing directive #%s" % nt.text)
        finally:
            self.in_directive = False
            self.ctx = saved_ctx
            self.parsing_args, self.prevent_expansion = saved_args, saved_prevent

    def start_directive(self, toks):
        self.in_directive = True
        self.dtoks = toks
        self.dpos = 0
        self.ctx = []

    def end_directive(self):
        self.in_directive = False
        while self.ctx:
            self.pop_ctx()

    def expand_rest(self, toks):
        """Macro-expand the tokens of a directive (no padding)."""
        self.start_directive(toks)
        out = []
        try:
            while True:
                t = self.get_token()
                if t.kind == EOF:
                    break
                if t.kind != PADDING:
                    out.append(t)
        finally:
            self.end_directive()
        return out

    def _rest_text(self, b, toks, start):
        """Text of the directive after token ``start - 1`` as written (comments included)."""
        lx = b.lx
        end = lx.ends[b.cur_index] if b.cur_index >= 0 else len(lx.text)
        if start < len(toks):
            return lx.text[toks[start].off:end].strip()
        prev = toks[start - 1]
        return lx.text[prev.off + len(prev.text):end].strip()

    # --- conditionals ---
    def _record_cond(self, b, toks, kind, frame, value, taken, text, norm):
        line = toks[0].line
        br = Branch(kind, text, norm, line, None, taken, value, forced=frame.forced is not None)
        if frame.cond is None:
            frame.cond = Conditional(b.ref.path, [br], line, None, b.ref.include_stack, not frame.was_skipping)
            parent = b.ifs[-2] if len(b.ifs) >= 2 else None
            if parent is not None and parent.branch is not None:
                parent.branch.children.append(frame.cond)
            else:
                self.conditionals.append(frame.cond)
        else:
            if frame.branch is not None:
                frame.branch.end_line = line
            frame.cond.branches.append(br)
        frame.branch = br

    @staticmethod
    def _join(toks, start):
        out = []
        for i in range(start, len(toks)):
            t = toks[i]
            if out and t.flags & PREV_WHITE:
                out.append(" ")
            out.append(t.text)
        return normalize_condition("".join(out))

    def _forced(self, b, line):
        if not self.force:
            return None
        return self.force.get((os.path.normcase(os.path.abspath(b.ref.path)), line))

    def push_conditional(self, b, toks, skip, kind, cmacro, value, text, norm, forced):
        was = self.skipping
        frame = _If(toks[0].line, was or not skip, was, kind, None)
        if self.mi_valid and self.mi_cmacro is None:
            frame.mi_cmacro = cmacro
        frame.forced = forced
        b.ifs.append(frame)
        self.skipping = skip
        cond = norm if kind == "ifdef" else negate(norm) if kind == "ifndef" else if_condition(norm)
        frame.prior = [cond]
        self._record_cond(b, toks, kind, frame, value, not skip and not was, text, cond)

    def _name_operand(self, toks, directive):
        if len(toks) < 3:
            self.error(toks[1], "no macro name given in #%s directive" % directive)
            return None
        t = toks[2]
        if t.kind != IDENT:
            self.error(t, "macro names must be identifiers")
            return None
        if t.text == "defined" and directive in ("define", "undef"):
            self.error(t, '"defined" cannot be used as a macro name')
            return None
        if len(toks) > 3:
            self.warn(toks[3], "extra tokens at end of #%s directive" % directive, "pedwarn")
        return t

    def do_ifdef(self, b, toks, negate_=False):
        kind = "ifndef" if negate_ else "ifdef"
        skip = True
        value = None
        cmacro = None
        forced = self._forced(b, toks[0].line)
        if not self.skipping:
            t = self._name_operand(toks, kind)
            if t is not None:
                m = self.macros.get(t.text)
                if m is not None:
                    m.used = True
                defined = m is not None
                value = int(defined != negate_)
                skip = not value
                if negate_:
                    cmacro = t.text
            if forced is not None:
                skip = forced != 0
        text = self._rest_text(b, toks, 2)
        norm = self._join(toks, 2)
        self.push_conditional(b, toks, skip, kind, cmacro, value, text, norm, forced if not self.skipping else None)

    def do_ifndef(self, b, toks):
        self.do_ifdef(b, toks, True)

    def do_if(self, b, toks):
        skip = True
        value = None
        cmacro = None
        forced = self._forced(b, toks[0].line)
        if not self.skipping:
            rest = toks[2:]
            if len(rest) in (3, 5) and rest[0].canon == "!" and rest[1].text == "defined":
                if len(rest) == 3 and rest[2].kind == IDENT:
                    cmacro = rest[2].text
                elif len(rest) == 5 and rest[2].canon == "(" and rest[3].kind == IDENT and rest[4].canon == ")":
                    cmacro = rest[3].text
            if forced is not None:
                try:
                    value = self.eval_if(toks, "#if")
                except PreprocessError:
                    value = None
                skip = forced != 0
            else:
                value = self.eval_if(toks, "#if")
                skip = value == 0
        text = self._rest_text(b, toks, 2)
        norm = self._join(toks, 2)
        self.push_conditional(b, toks, skip, "if", cmacro, value, text, norm, forced if not self.skipping else None)

    def eval_if(self, toks, directive):
        rest = toks[2:]
        self.start_directive(rest)
        out = []
        try:
            while True:
                t = self.get_token()
                if t.kind == EOF:
                    break
                if t.kind == PADDING:
                    continue
                if t.kind == IDENT and t.text == "defined":
                    out.append(self.parse_defined(t))
                    continue
                out.append(t)
        finally:
            self.end_directive()
        types = self.profile.types

        def warn(msg, tok=None):
            self.warn(tok if tok is not None else toks[0], msg, "pedwarn")

        def soft(msg, tok):
            self.error(tok, msg)
        # GNU cpp reports a missing operand at the end of the line (after trailing blanks).
        last = toks[-1]
        b = self.buf
        end_col = last.col + len(last.text)
        if b is not None and b.cur and b.cur[-1] is last and b.cur_index >= 0 and b.lx.pends[b.cur_index] == last.line:
            end_col = last.col + (b.lx.ends[b.cur_index] - last.off)
        eof = Token("", EOF, last.ref, last.line, end_col)
        try:
            v, _ = _expr.evaluate(out, types, warn, directive, eof, soft)
        except _expr.ExprError as error:
            self.error(error.token if error.token is not None else eof, error.message)
            return 0
        return v

    def parse_defined(self, t):
        self.prevent_expansion += 1
        try:
            tok = self.get_nonpad()
            paren = tok.kind == PUNCT and tok.canon == "("
            if paren:
                tok = self.get_nonpad()
            if tok.kind != IDENT:
                self.error(tok if tok.kind != EOF else t, 'operator "defined" requires an identifier')
                value = 0
            else:
                m = self.macros.get(tok.text)
                value = 1 if m is not None else 0
                if m is not None:
                    m.used = True
                if paren:
                    close = self.get_nonpad()
                    if not (close.kind == PUNCT and close.canon == ")"):
                        self.error(close if close.kind != EOF else tok, 'missing \')\' after "defined"')
        finally:
            self.prevent_expansion -= 1
        r = Token(str(value), NUMBER, t.ref, t.line, t.col, 0, t.expansion)
        return r

    def do_elif(self, b, toks):
        if not b.ifs:
            self.error(toks[1], "#elif without #if")
            return
        frame = b.ifs[-1]
        if frame.type == "else":
            self.error(toks[1], "#elif after #else")
        frame.type = "elif"
        frame.index += 1
        value = None
        text = self._rest_text(b, toks, 2)
        norm = if_condition(self._join(toks, 2))
        if frame.forced is not None and not frame.was_skipping:
            try:
                value = self.eval_if(toks, "#elif")
            except PreprocessError:
                value = None
            self.skipping = frame.index != frame.forced
        elif frame.skip_elses:
            self.skipping = True
        else:
            value = self.eval_if(toks, "#elif")
            self.skipping = value == 0
            frame.skip_elses = not self.skipping
        frame.mi_cmacro = None
        prior = [negate(c) for c in frame.prior]
        frame.prior.append(norm)
        self._record_cond(b, toks, "elif", frame, value, not self.skipping, text, " && ".join([*prior, norm]))

    def do_else(self, b, toks):
        if not b.ifs:
            self.error(toks[1], "#else without #if")
            return
        frame = b.ifs[-1]
        if frame.type == "else":
            self.error(toks[1], "#else after #else")
        frame.type = "else"
        frame.index += 1
        if frame.forced is not None and not frame.was_skipping:
            self.skipping = frame.index != frame.forced
        else:
            self.skipping = frame.skip_elses
        frame.skip_elses = True
        frame.mi_cmacro = None
        if not frame.was_skipping and len(toks) > 2:
            self.warn(toks[2], "extra tokens at end of #else directive", "pedwarn")
        prior = [negate(c) for c in frame.prior]
        self._record_cond(b, toks, "else", frame, None, not self.skipping, self._rest_text(b, toks, 2),
                          " && ".join(prior))

    def do_endif(self, b, toks):
        if not b.ifs:
            self.error(toks[1], "#endif without #if")
            return
        frame = b.ifs[-1]
        if not frame.was_skipping and len(toks) > 2:
            self.warn(toks[2], "extra tokens at end of #endif directive", "pedwarn")
        if len(b.ifs) == 1 and frame.mi_cmacro:
            self.mi_valid = True
            self.mi_cmacro = frame.mi_cmacro
        b.ifs.pop()
        self.skipping = frame.was_skipping
        if frame.branch is not None:
            frame.branch.end_line = toks[0].line
        if frame.cond is not None:
            frame.cond.end_line = toks[0].line

    def skipped_directive(self, b, idx):
        """A directive line inside a skipped group: only conditionals matter."""
        raw = b.lx.lines[idx]
        if len(raw) < 2 or raw[1][0] != IDENT or raw[1][1] not in _COND_DIRECTIVES:
            if len(raw) >= 2 and raw[1][0] == IDENT and raw[1][1] not in _DIRECTIVES:
                pass      # unknown directives are ignored in skipped groups
            if len(raw) >= 2 and not (raw[1][0] == IDENT and raw[1][1] in _IF_DIRECTIVES):
                self.mi_valid = False
            return
        ref = b.ref
        toks = []
        for r in raw:
            t = Token(r[1], r[0], ref, r[2], r[3], r[4])
            t.off = r[5]
            toks.append(t)
        b.cur = toks
        b.pos = len(toks)
        b.cur_index = idx
        d = raw[1][1]
        if d not in _IF_DIRECTIVES:
            self.mi_valid = False
        getattr(self, "do_" + d)(b, toks)

    # --- macros ---
    def do_define(self, b, toks):
        nt = self._name_operand(toks[:3], "define") if len(toks) >= 3 else self._name_operand(toks, "define")
        if nt is None:
            return
        m = self.define_from_tokens(nt, toks[3:], b.ref)
        if m is not None:
            self.install(m, nt)

    def define_from_tokens(self, nt, rest, ref):
        params = None
        variadic = False
        i = 0
        if rest and rest[0].kind == PUNCT and rest[0].canon == "(" and not rest[0].flags & PREV_WHITE:
            params = []
            i = 1
            n = len(rest)
            if i < n and rest[i].canon == ")":
                i += 1
            else:
                while True:
                    if i >= n:
                        self.error(rest[-1], "expected parameter name before end of line")
                        return None
                    t = rest[i]
                    if t.kind == IDENT:
                        if t.text in params:
                            self.error(t, 'duplicate macro parameter "%s"' % t.text)
                            return None
                        if t.text == "__VA_ARGS__":
                            self.warn(t, "__VA_ARGS__ can only appear in the expansion of a C99 variadic macro",
                                      "pedwarn")
                        params.append(t.text)
                        i += 1
                        if i < n and rest[i].kind == PUNCT and rest[i].text == "...":
                            variadic = True
                            i += 1
                            if i >= n or rest[i].canon != ")":
                                self.error(rest[min(i, n - 1)], "expected ')' after \"...\"")
                                return None
                            i += 1
                            break
                        if i >= n:
                            self.error(rest[-1], "expected ')' before end of line")
                            return None
                        if rest[i].canon == ",":
                            i += 1
                            continue
                        if rest[i].canon == ")":
                            i += 1
                            break
                        self.error(rest[i], "expected ',' or ')', found \"%s\"" % rest[i].text)
                        return None
                    if t.kind == PUNCT and t.text == "...":
                        variadic = True
                        params.append("__VA_ARGS__")
                        i += 1
                        if i >= n or rest[i].canon != ")":
                            self.error(rest[min(i, n - 1)], "expected ')' after \"...\"")
                            return None
                        i += 1
                        break
                    self.error(t, 'expected parameter name, found "%s"' % t.text)
                    return None
        elif rest and not rest[0].flags & PREV_WHITE:
            self.warn(rest[0], "ISO C99 requires whitespace after the macro name", "pedwarn")
        body_src = rest[i:]
        # GNU cpp reports errors of the replacement list at the token that precedes it.
        where = rest[i - 1] if i > 0 else nt
        body = []
        index = {p: k for k, p in enumerate(params)} if params is not None else {}
        fun = params is not None
        following_paste = False
        for t in body_src:
            c = t.canon if t.kind == PUNCT else None
            if t.kind == IDENT and t.text in index:
                p = t.copy()
                p.kind = PARAM
                p.arg = index[t.text]
                if body and fun and body[-1].kind == PUNCT and body[-1].canon == "#" and body[-1].arg == -2:
                    h = body.pop()
                    p.flags = (p.flags & ~PREV_WHITE) | STRINGIFY | (h.flags & PREV_WHITE)
                body.append(p)
                following_paste = False
                continue
            if body and fun and body[-1].kind == PUNCT and body[-1].canon == "#" and body[-1].arg == -2:
                self.error(where, "'#' is not followed by a macro parameter")
                return None
            if t.kind == IDENT and t.text == "__VA_ARGS__" and not variadic:
                self.warn(t, "__VA_ARGS__ can only appear in the expansion of a C99 variadic macro", "pedwarn")
            if c == "##":
                if not body:
                    self.error(where, "'##' cannot appear at either end of a macro expansion")
                    return None
                if following_paste:
                    body.append(t.copy())     # consecutive ##: kept (GCC moves it; rare)
                    continue
                last = body[-1]
                body[-1] = last.copy(flags=last.flags | PASTE_LEFT)
                body[-1].kind = last.kind
                body[-1].arg = last.arg
                following_paste = True
                continue
            following_paste = False
            n = t.copy()
            if fun and c == "#":
                n.arg = -2         # pending stringify operator
            body.append(n)
        if body and fun and body[-1].kind == PUNCT and body[-1].canon == "#" and body[-1].arg == -2:
            self.error(where, "'#' is not followed by a macro parameter")
            return None
        if following_paste:
            self.error(where, "'##' cannot appear at either end of a macro expansion")
            return None
        for t in body:
            if t.arg == -2:
                t.arg = -1
        if variadic and not self._check_vaopt(body):
            return None
        if body:
            body[0].flags &= ~PREV_WHITE
        m = MacroDef(nt.text, params, variadic, list(body_src), ref.path, nt.line, nt.col, ref)
        m.body = body
        return m

    def _check_vaopt(self, body):
        """GCC 11's constraints on __VA_OPT__ in the replacement list of a variadic macro."""
        state = 0
        start = None
        for k, t in enumerate(body):
            if t.kind == IDENT and t.text == "__VA_OPT__":
                if state > 0:
                    self.error(t, "__VA_OPT__ may not appear in a __VA_OPT__")
                    return False
                state = 1
                start = t
            elif state == 1:
                if not (t.kind == PUNCT and t.canon == "("):
                    self.error(start, "__VA_OPT__ must be followed by an open parenthesis")
                    return False
                state = 2
                if t.flags & PASTE_LEFT:
                    self.error(t, "'##' cannot appear at either end of __VA_OPT__")
                    return False
            elif state >= 2:
                if t.kind == PUNCT and t.canon == "(" and t.kind != PARAM:
                    state += 1
                elif t.kind == PUNCT and t.canon == ")":
                    state -= 1
                    if state == 1:
                        if k > 0 and body[k - 1].flags & PASTE_LEFT and not (
                                body[k - 1].kind == PUNCT and body[k - 1].canon == "(" and k >= 2
                                and body[k - 2] is start):
                            self.error(t, "'##' cannot appear at either end of __VA_OPT__")
                            return False
                        state = 0
        if state:
            self.error(start, "unterminated __VA_OPT__")
            return False
        return True

    @staticmethod
    def _same(a, b):
        if a.builtin or b.builtin:
            return False
        if a.params != b.params or a.variadic != b.variadic or len(a.body) != len(b.body):
            return False
        for i, (x, y) in enumerate(zip(a.body, b.body)):
            if x.text != y.text or x.kind != y.kind or x.arg != y.arg:
                return False
            fx = x.flags & (PREV_WHITE | PASTE_LEFT | STRINGIFY)
            fy = y.flags & (PREV_WHITE | PASTE_LEFT | STRINGIFY)
            if i and fx != fy:
                return False
            if not i and (fx & ~PREV_WHITE) != (fy & ~PREV_WHITE):
                return False
        return True

    def install(self, m, at):
        old = self.macros.get(m.name)
        if old is not None:
            if old.builtin is not None or old.name in ("__STDC__",) or not self._same(old, m):
                self.warn(at, '"%s" redefined' % m.name, "pedwarn")
            old.redefined_at = (m.file, m.line)
        self.macros[m.name] = m
        self.history.append(m)

    def do_undef(self, b, toks):
        t = self._name_operand(toks, "undef")
        if t is None:
            return
        m = self.macros.get(t.text)
        if m is not None:
            if m.builtin is not None or m.name in ("__STDC__", "__STDC_VERSION__", "__STDC_HOSTED__"):
                self.warn(t, 'undefining "%s"' % m.name)
            m.undef_at = (b.ref.path, t.line)
            del self.macros[t.text]

    # --- include ---
    def do_include(self, b, toks, kind="include"):
        if kind == "include_next" and len(self.buffers) <= 1:
            self.warn(toks[1], "#include_next in primary source file")
            kind = "include"
        rest = toks[2:]
        if not rest:
            self.error(self._after(toks[1]), '#%s expects "FILENAME" or <FILENAME>' % toks[1].text)
            return
        first = rest[0]
        lx = b.lx
        spelling = self._rest_text(b, toks, 2)
        extra = []
        fname = None
        angled = False
        if first.kind == STRING and first.text.startswith('"'):
            end = lx.ends[b.cur_index]
            close = lx.text.find('"', first.off + 1, end)
            fname = lx.text[first.off + 1:close] if close >= 0 else first.text[1:-1]
            extra = [t for t in rest[1:] if t.off > close]
        elif first.kind == PUNCT and first.text == "<":
            end = lx.ends[b.cur_index]
            close = lx.text.find(">", first.off + 1, end)
            if close < 0:
                self.error(first, "missing terminating > character")
                return
            fname = lx.text[first.off + 1:close]
            angled = True
            extra = [t for t in rest[1:] if t.off > close]
        else:
            exp = self.expand_rest(rest)
            if exp and exp[0].kind == STRING and exp[0].text.startswith('"'):
                fname = exp[0].text[1:-1]
                extra = exp[1:]
            elif exp and exp[0].kind == PUNCT and exp[0].canon == "<":
                parts = []
                k = 1
                while k < len(exp) and not (exp[k].kind == PUNCT and exp[k].canon == ">"):
                    if exp[k].flags & PREV_WHITE:
                        parts.append(" ")
                    parts.append(exp[k].text)
                    k += 1
                if k >= len(exp):
                    self.error(exp[0], "missing terminating > character")
                    return
                fname = "".join(parts)
                angled = True
                extra = exp[k + 1:]
            else:
                self.error(toks[1], '#%s expects "FILENAME" or <FILENAME>' % toks[1].text)
                return
        if extra:
            self.warn(extra[0], "extra tokens at end of #%s directive" % toks[1].text, "pedwarn")
        if not fname:
            self.error(toks[1], "empty filename in #%s" % toks[1].text)
            return
        if len(self.buffers) >= MAX_INCLUDE_DEPTH:
            self.error(toks[1], "#include nested depth %d exceeds maximum of %d (use -fmax-include-depth=DEPTH "
                                "to increase the maximum)" % (len(self.buffers), MAX_INCLUDE_DEPTH))
            return
        found = self.find_header(fname, angled, kind, b)
        line = toks[0].line
        if found is None:
            self.includes.append(Include(b.ref.path, line, spelling, None, angled, False, kind, toks[0].col,
                                         False, fname))
            self.error(first, "%s: No such file or directory" % fname, fatal=True)
            return
        host, spelled, d = found
        native = os.path.abspath(host)
        key = os.path.normcase(os.path.normpath(native))
        sysp = d.sysp if d is not None else b.ref.sysp
        st = self.file_state.get(key)
        if kind == "import":
            st = self.file_state.setdefault(key, {"once": False})
            if st.get("imported"):
                self.includes.append(Include(b.ref.path, line, spelling, native, angled, True, kind, toks[0].col,
                                             bool(sysp), fname))
                return
            st["imported"] = True
        skip = False
        if st is not None and st.get("once"):
            skip = True
        else:
            cmacro = self.mi_state.get(spelled)
            if cmacro and cmacro in self.macros:
                skip = True
        self.includes.append(Include(b.ref.path, line, spelling, native, angled, skip, kind, toks[0].col,
                                     bool(sysp), fname))
        if skip:
            return
        end_line = self._directive_end_line(b, toks)
        nb = self.push_file(host, spelled, sysp, b.ref, end_line, d, True)
        if nb is None:
            self.error(first, "%s: No such file or directory" % fname, fatal=True)
            return
        self.printer.enter(nb.ref, b.ref, end_line)

    @staticmethod
    def _after(t):
        """The position just after token ``t`` (where GNU cpp reports a missing operand)."""
        return Token("", EOF, t.ref, t.line, t.col + len(t.text))

    @staticmethod
    def _directive_end_line(b, toks):
        """Physical line where the directive's logical line ends (continuation lines included)."""
        return b.lx.pends[b.cur_index]

    def do_include_next(self, b, toks):
        self.do_include(b, toks, "include_next")

    def do_import(self, b, toks):
        self.warn(toks[1], "#import is a deprecated GCC extension")
        self.do_include(b, toks, "import")

    # --- line ---
    def do_line(self, b, toks):
        exp = self.expand_rest(toks[2:])
        if not exp or exp[0].kind != NUMBER or not exp[0].text.isdigit():
            t = exp[0] if exp else toks[1]
            self.error(t, '"%s" after #line is not a positive integer' % t.text)
            return
        n = int(exp[0].text)
        if n == 0 or n > 2147483647:
            self.warn(exp[0], "line number out of range", "pedwarn")
        ref = b.ref
        if len(exp) > 1:
            s = exp[1]
            if s.kind != STRING or not s.text.startswith('"'):
                self.error(s, 'invalid filename "%s"' % s.text)
                return
            ref.presumed = self._unescape(s.text[1:-1])
            if len(exp) > 2:
                self.warn(exp[2], "extra tokens at end of #line directive", "pedwarn")
        end = self._directive_end_line(b, toks)
        ref.delta = n - (end + 1)
        self.printer.rename(ref, end + 1)

    def do_linemarker(self, b, toks):
        exp = toks[1:]
        if not exp[0].text.isdigit():
            self.error(exp[0], '"%s" after # is not a positive integer' % exp[0].text)
            return
        n = int(exp[0].text)
        ref = b.ref
        flags = []
        if len(exp) > 1:
            s = exp[1]
            if s.kind != STRING:
                self.error(s, 'invalid filename "%s"' % s.text)
                return
            ref.presumed = self._unescape(s.text[1:-1])
            for t in exp[2:]:
                if t.kind == NUMBER and t.text in ("1", "2", "3", "4"):
                    flags.append(int(t.text))
                else:
                    self.error(t, 'invalid flag "%s" in line directive' % t.text)
                    return
        if 3 in flags:
            ref.sysp = 2 if 4 in flags else 1
        elif len(exp) > 1:
            ref.sysp = 0
        end = self._directive_end_line(b, toks)
        ref.delta = n - (end + 1)
        self.printer.rename(ref, end + 1)

    @staticmethod
    def _unescape(s):
        return re.sub(r"\\(.)", r"\1", s)

    # --- diagnostics directives ---
    def _message(self, toks, start):
        parts = []
        for i in range(start, len(toks)):
            t = toks[i]
            if parts and t.flags & PREV_WHITE:
                parts.append(" ")
            parts.append(t.text)
        return "".join(parts)

    def do_error(self, b, toks):
        msg = "#error " + self._message(toks, 2)
        self.error(toks[1], msg, fatal=True)

    def do_warning(self, b, toks):
        msg = "#warning " + self._message(toks, 2)
        file, line, col, _ = self._where(toks[1])
        self.diagnostics.append(Diagnostic(file, line, col, "warning", msg))

    def do_ident(self, b, toks):
        exp = self.expand_rest(toks[2:])
        if not exp or exp[0].kind != STRING:
            self.error(toks[1], "invalid #%s directive" % toks[1].text)
            return
        if len(exp) > 1:
            self.warn(exp[1], "extra tokens at end of #%s directive" % toks[1].text, "pedwarn")
        self.printer.ident(b.ref, toks[0].line, exp[0].text)

    def do_sccs(self, b, toks):
        self.do_ident(b, toks)

    def do_assert(self, b, toks):
        self.warn(toks[1], "#%s is a deprecated GCC extension" % toks[1].text)

    def do_unassert(self, b, toks):
        self.do_assert(b, toks)

    # --- pragma ---
    def do_pragma(self, b, toks):
        rest = toks[2:]
        line = toks[0].line
        self.run_pragma(rest, b.ref, line, b)

    def run_pragma(self, rest, ref, line, b, operator=False):
        """Returns True when the pragma was handled internally (nothing printed)."""
        first = rest[0] if rest else None
        name = first.text if first is not None and first.kind == IDENT else None
        sub = rest[1].text if len(rest) > 1 and rest[1].kind == IDENT else None
        internal = name in _INTERNAL_PRAGMAS or (name == "GCC" and sub in _INTERNAL_GCC_PRAGMAS)
        if internal:
            if not operator:
                self.printer.do_line_change(ref.presumed, line + ref.delta, first.col, max(ref.sysp, 0))
            getattr(self, "pragma_" + (name if name != "GCC" else "gcc_" + sub))(rest, ref, line, b)
            return True
        if name in _DEFERRED_PRAGMAS and not operator:
            self.deferred_pragma(rest, ref, line)
            return False
        self.printer.def_pragma(ref, line, self._message(rest, 0))
        return False

    def deferred_pragma(self, rest, ref, line):
        p = self.printer
        first = rest[0]
        p.do_line_change(ref.presumed, line + ref.delta, first.col, ref.sysp)
        if first.flags & PREV_WHITE:
            p.write(" ")
        p.maybe_print_line(ref.presumed, line + ref.delta, ref.sysp)
        p.write("#pragma " + first.text)
        p.printed = True
        p.in_pragma = True
        p.record = False
        p.prev = first
        p.avoid = False
        exp = self.expand_rest(rest[1:])
        for t in exp:
            p.token(t)
        p.in_pragma = False
        p.record = True
        p.maybe_print_line(ref.presumed, line + 1 + ref.delta, ref.sysp)   # CPP_PRAGMA_EOL is on the next line

    def pragma_once(self, rest, ref, line, b):
        if b is not None and not b.is_include:
            self.warn(rest[0], "#pragma once in main file")
        if b is not None:
            self.file_state.setdefault(b.key, {"once": False})["once"] = True

    def pragma_push_macro(self, rest, ref, line, b):
        name = self._pragma_string_arg(rest)
        if name is not None:
            self.pushed.setdefault(name, []).append(self.macros.get(name))

    def pragma_pop_macro(self, rest, ref, line, b):
        name = self._pragma_string_arg(rest)
        if name is not None and self.pushed.get(name):
            m = self.pushed[name].pop()
            if m is None:
                self.macros.pop(name, None)
            else:
                self.macros[name] = m

    def _pragma_string_arg(self, rest):
        if len(rest) >= 4 and rest[1].canon == "(" and rest[2].kind == STRING and rest[3].canon == ")":
            return rest[2].text[1:-1]
        self.error(rest[0], "invalid #pragma %s directive" % rest[0].text)
        return None

    def pragma_gcc_poison(self, rest, ref, line, b):
        for t in rest[2:]:
            if t.kind != IDENT:
                self.error(t, "invalid #pragma GCC poison directive")
                return
            self.macros.pop(t.text, None)
            self.poisoned.add(t.text)

    def pragma_gcc_system_header(self, rest, ref, line, b):
        if b is None or not b.is_include:
            self.warn(rest[1], "#pragma system_header ignored outside include file")
            return
        ref.sysp = 1
        self.printer.rename(ref, line + 1)

    def pragma_gcc_dependency(self, rest, ref, line, b):
        pass

    def pragma_gcc_warning(self, rest, ref, line, b):
        msg = rest[2].text[1:-1] if len(rest) > 2 and rest[2].kind == STRING else ""
        self.warn(rest[2] if len(rest) > 2 else rest[1], msg)

    def pragma_gcc_error(self, rest, ref, line, b):
        msg = rest[2].text[1:-1] if len(rest) > 2 and rest[2].kind == STRING else ""
        self.error(rest[2] if len(rest) > 2 else rest[1], msg)

    def pragma_operator(self, t):
        """_Pragma("...")."""
        tok = self.get_nonpad()
        ok = tok.kind == PUNCT and tok.canon == "("
        s = self.get_nonpad() if ok else tok
        ok = ok and s.kind == STRING
        close = self.get_nonpad() if ok else s
        ok = ok and close.kind == PUNCT and close.canon == ")"
        if not ok:
            self.error(t, "_Pragma takes a parenthesized string literal")
            return 0
        body = s.text[s.text.index('"') + 1:-1]
        body = body.replace('\\"', '"').replace("\\\\", "\\")
        ref, line = self._point(t)
        toks = []
        for kind, text, flags, start, _end in lex_string(body):
            nt = Token(text, kind, ref, line, t.col + start, flags, t.expansion)
            toks.append(nt)
        p = self.printer
        b = self.buf
        self.run_pragma(toks, ref, line, b, operator=True)
        # destringize_and_run ends with a line_change for the token that follows (a line marker)
        cur = b.ref if b is not None else ref
        cur_line = (b.cur[-1].line if b is not None and b.cur else line)
        p.do_line_change(cur.presumed, cur_line + cur.delta, 1, cur.sysp)
        self.ctx.append(_Ctx([padding(None)], None))
        return 1

    # -- the run --------------------------------------------------------------------------------------------------------
    def define_builtins(self):
        bref = self.builtin_ref
        for name in _BUILTINS:
            m = MacroDef(name, None, False, [], "<built-in>", 0, 0, bref, builtin=name)
            self.macros[name] = m
        for name, on in self.profile.specials.items():
            if on and name in _HAS:
                self.macros[name] = MacroDef(name, None, False, [], "<built-in>", 0, 0, bref, builtin=name)
        for head, body in self.profile.predefined:
            self.define_text(head + " " + body, bref)

    def define_text(self, text, ref):
        lx = lex_text("#define " + text + "\n")
        raw = lx.lines[0] if lx.lines else []
        toks = []
        for r in raw:
            t = Token(r[1], r[0], ref, 0, r[3], r[4])
            t.off = r[5]
            toks.append(t)
        if len(toks) < 3:
            return
        nt = toks[2]
        m = self.define_from_tokens(nt, toks[3:], ref)
        if m is not None:
            m.line = 0
            self.install(m, nt)

    def run(self, path):
        cfg = self.cfg
        main_host = os.path.abspath(path)
        if not os.path.isfile(main_host):
            raise PreprocessError(path, 0, 0, "%s: No such file or directory" % path)
        main_spelled = self.spell(main_host)
        p = self.printer
        p.print_line(main_spelled, 0)
        p.print_line("<built-in>", 0)
        self.define_builtins()
        p.print_line("<command-line>", 0)
        cref = self.cmdline_ref
        ordered = cfg.options if cfg.options is not None else \
            [("U", name) for name in cfg.undefines] + [("D", d) for d in cfg.defines]
        for kind, value in ordered:
            if kind == "U":
                m = self.macros.pop(value, None)
                if m is not None:
                    m.undef_at = ("<command-line>", 0)
            else:
                head, body = _parse_cmdline_define(value)
                self.define_text(head + " " + body, cref)
        self.main_ref = SourceRef(main_host, main_spelled)
        pre = []
        if self.profile.pre_include:
            found = self.find_header(self.profile.pre_include, True, "include", None)
            if found is not None:
                pre.append(found)
        for f in cfg.forced_includes:
            host = os.path.abspath(f)
            if os.path.isfile(host):
                pre.append((host, self.spell(host), None))
            else:
                found = self.find_header(f, False, "include", None)
                if found is None:
                    raise PreprocessError("<command-line>", 0, 0, "%s: No such file or directory" % f)
                pre.append(found)
        self.pre_depth = 1
        for host, spelled, d in pre:
            sysp = d.sysp if d is not None else 0
            nb = self.push_file(host, spelled, sysp, cref, 0, d, True)
            if nb is None:
                continue
            p.print_line(spelled, 1, " 1", sysp)
            self.scan()
            p.print_line("<command-line>", 0, " 2")
        self.pre_depth = 0
        mb = self.push_file(main_host, main_spelled, 0, None, 0, None, False)
        self.main_ref = mb.ref
        p.print_line(main_spelled, 1)
        self.scan()
        text = p.text()
        files = list(self.files.values())
        return Result(p.tokens, text, p.offsets, self.history, self.conditionals, self.includes, self.diagnostics,
                      files, main_host)

    def scan(self):
        """scan_translation_unit: pump tokens into the printer until the buffers in use are exhausted."""
        p = self.printer
        get = self.get_token
        pad = p.padding
        emit = p.token
        while True:
            t = get()
            k = t.kind
            if k == PADDING:
                pad(t)
                continue
            if k == EOF:
                break
            emit(t)
        while self.ctx:
            self.pop_ctx()
        self.lookahead.clear()
