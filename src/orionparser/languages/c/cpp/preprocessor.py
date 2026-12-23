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
import posixpath
import re
import time
import unicodedata
from typing import NamedTuple

from . import expr as _expr
from .lexer import lex_string, lex_text, paste_lex
from .output import Printer, quote
from .std import DEFAULT as DEFAULT_STD, standard
from .target import TargetProfile, changed_macros
from .tokens import PRAGMA_LATER, RAW_UCN
from .tokens import (AVOID_PASTE, BOL, CHAR, EOF, IDENT, NO_EXPAND, NUMBER, OTHER, PADDING, PARAM,
                     PASTE_LEFT, PREV_WHITE, PUNCT, STRING, STRINGIFY, SYNTH, VIA_ARG, PASTED, Expansion, SourceRef,
                     Token, padding)

MAX_INCLUDE_DEPTH = 200


# ---------------------------------------------------------------------------------------------------------
# public records
class PreprocessError(Exception):
    """A preprocessing error with its position; ``str()`` is ``file:line:col: message``."""

    def __init__(self, file, line, col, message, path=None, physical_line=None):
        super().__init__("%s:%s:%s: %s" % (file, line, col, message))
        self.file = file
        self.line = line
        self.col = col
        self.message = message
        self.path = path if path is not None else file                     # native path
        self.physical_line = physical_line if physical_line is not None else line
        self.diagnostics = []        # the diagnostics reported before this error


@dataclass
class Diagnostic:
    """One message.  ``file``/``line`` are what GNU cpp prints: after ``#line`` / a line marker the presumed
    name and line (``line`` as a C int, so 4294967295 is -1), else the native path and the physical line;
    ``path``/``physical_line`` always give the native path and the physical line.  ``col`` 0 = no column.
    ``col`` counts characters of the physical line (1-based); ``display_col`` is GCC's display column.
    ``severity``: "warning" | "pedwarn" (a pedantic warning of GCC, an error under -pedantic-errors) |
    "error" | "note".  ``fatal``: GCC stopped there (a missing header): nothing after it was read."""
    file: str | None
    line: int
    col: int
    severity: str
    message: str
    path: str | None = None
    physical_line: int = 0
    fatal: bool = False
    display_col: int = 0          # the column GCC 11 prints (tabs to multiples of 8, wide characters 2)

    def __str__(self):
        return "%s:%s:%s: %s: %s" % (self.file, self.line, self.col, self.severity, self.message)


class MacroDef:
    """One ``#define`` (or a predefined / command-line / built-in macro).

    ``params`` is None for object-like macros, else the parameter names (``__VA_ARGS__`` for ``...``);
    ``body_tokens`` the replacement list as written; ``undef_at`` = (file, line) of the ``#undef``
    that ended it (None while it is live or when it was replaced by a redefinition).
    """
    __slots__ = ("name", "params", "variadic", "body_tokens", "file", "line", "col", "function_like", "undef_at",
                 "body", "nparams", "builtin", "disabled", "ref", "used", "redefined_at", "extra")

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
        self.extra = ()          # second and later ## of a "## ##" run (kept for the redefinition check)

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
    errors: bool = False          # an error was reported (with strict=False; strict raises instead)
    std: str = DEFAULT_STD        # the language standard used (canonical name, e.g. "gnu99")
    # every file name whose existence was looked at (#include / #include_next search, __has_include,
    # __has_include_next, -include): native path -> found.  A file appearing or disappearing at one of them may
    # change the output (the graph cache's dependencies, spec §12.10)
    probes: dict = field(default_factory=dict)
    # the probes whose answer also needs the case of every name under the sysroot (Linux semantics): path -> sysroot
    probe_roots: dict = field(default_factory=dict)
    # files GNU cpp's #pragma once identity looked at (size and modification time in seconds; a file it then skipped
    # is not read): path -> (seconds, size).  A touch changes what is skipped (spec §12.10)
    stamps: dict = field(default_factory=dict)
    # the clock the text depends on: "date" (__DATE__), "time" (__TIME__), "timestamps" {path: __TIMESTAMP__}
    clock: dict = field(default_factory=dict)
    # every search directory given (-I, -iquote, -isystem, -idirafter) with whether it was one (a folder, ``..``
    # through existing folders): native path -> bool.  A folder appearing or disappearing changes the search
    dir_probes: dict = field(default_factory=dict)


def file_found(host, sysroot=None):
    """Whether the preprocessor finds ``host`` now (the graph cache re-asks a recorded probe, spec §12.10): a file,
    every component spelled in its case under ``sysroot`` (Linux semantics), ``a/../b`` only through an existing
    ``a``."""
    if not os.path.isfile(host):
        return False
    if sysroot and not _exact_case_under(host, sysroot, {}):
        return False
    if ".." in host and not _dotdot_exists(host):
        return False
    return True


def dir_usable(raw):
    """Whether a -I / -isystem / -iquote / -idirafter directory is one for the preprocessor: a folder, and ``a/../b``
    only through an existing ``a`` (the graph cache asks it again, spec §12.10)."""
    return os.path.isdir(raw) and _dotdot_exists(raw)


def _absolute_raw(path):
    """``path`` made absolute without collapsing ``..`` (the folder before a ``..`` has to exist)."""
    return path if os.path.isabs(path) else os.path.join(os.getcwd(), path)


def _dotdot_exists(host):
    """POSIX resolves ``a/../b`` through ``a``, which must exist (and ``a/./..`` the same); Windows drops ``a/..``
    lexically.  Every folder a ``..`` leaves is looked at (spec §12.10, audit9 D12)."""
    parts = re.split(r"[\\/]", host)
    stack = []
    for k, part in enumerate(parts):
        if part == "..":
            if stack and stack[-1] not in ("", "..") and not (len(stack) == 1 and re.match(r"^[A-Za-z]:$", stack[-1])):
                if not os.path.isdir("/".join(stack) or "/"):
                    return False
                stack.pop()
                continue
            if stack and stack[-1] == "":
                continue            # (the root's parent is the root)
        elif part == ".":
            continue
        stack.append(part)
    return True


def _exact_case_under(host, root, listings):
    """Every component of ``host`` below ``root`` written in the case the folder lists (Linux semantics)."""
    if not root or not os.path.normcase(host).startswith(os.path.normcase(os.path.abspath(root))):
        return True
    rel = host[len(root):].replace("\\", "/").strip("/")
    cur = root
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            cur = os.path.join(cur, part)
            continue
        names = listings.get(cur)
        if names is None:
            try:
                names = set(os.listdir(cur))
            except OSError:
                names = set()
            listings[cur] = names
        if part not in names:
            return False
        cur = os.path.join(cur, part)
    return True


def clock_texts(now=None):
    """(__DATE__, __TIME__) as GNU cpp spells them at ``now`` (time.localtime())."""
    now = now or time.localtime()
    return '"%s %2d %d"' % (time.strftime("%b", now), now.tm_mday, now.tm_year), time.strftime('"%H:%M:%S"', now)


def timestamp_text(host):
    """__TIMESTAMP__ of a file: its modification time, local time, as GNU cpp spells it."""
    try:
        stamp = time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(os.path.getmtime(host)))
    except (OSError, TypeError):
        return '"??? ??? ?? ??:??:?? ????"'
    parts = stamp.split(" ")
    parts[2] = "%2d" % int(parts[2])
    return '"%s"' % " ".join(parts)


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
_CACHE = {}          # (normcase(host), lexer options) -> (sha256, LexedFile)


def _load(host, opts):
    """The lexed file, reused while its content is the same (the bytes are read and hashed every time:
    an edit that keeps the size and the modification time must not reuse the old tokens)."""
    with open(host, "rb") as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()
    key = (os.path.normcase(host), opts)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == digest:
        return digest, hit[1]
    lx = lex_text(data.decode("utf-8", "surrogateescape"), opts)
    _CACHE[key] = (digest, lx)
    return digest, lx


def clear_cache():
    _CACHE.clear()


def _raw_ends_with_newline(host):
    """The file as written ends with a newline (the lexer appends one when it does not)."""
    try:
        with open(host, "rb") as stream:
            stream.seek(0, 2)
            if stream.tell() == 0:
                return True
            stream.seek(-1, 2)
            return stream.read(1) in (b"\n", b"\r")
    except (OSError, TypeError):
        return True


def token_char_place(token, inside):
    """(line, column) where character ``inside`` of a lexer token is written in its file: past a line splice or a
    trigraph inside the token it is not the token's column plus ``inside`` (spec §12.21.3); None if unknown."""
    ref = token.ref
    host = getattr(ref, "host", None) if ref is not None else None
    if host is None or token.off < 0:
        return None
    key = os.path.normcase(host)
    for (name, _opts), (_digest, lx) in _CACHE.items():
        if name == key and lx.fix is not None and token.off + inside <= len(lx.text):
            if lx.text.startswith(token.text[:1], token.off):
                return lx.place(token.off + inside)
    return None


class _Stop(Exception):
    """A fatal error with strict=False: GNU cpp stops (``compilation terminated``) and prints what it has."""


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
                 "prior", "col")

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
        self.col = 0              # column of the directive name (where Clang reports an unterminated one)


class _Frame:
    """A line map GNU cpp entered and can leave: a real #include (``child``: the included buffer) or a line marker
    with flag 1; ``presumed`` / ``sysp`` / ``line`` are the place it was entered from (where a leave goes back)."""
    __slots__ = ("kind", "owner", "presumed", "sysp", "line", "child")

    def __init__(self, kind, owner, presumed, sysp, line, child):
        self.kind, self.owner, self.presumed, self.sysp, self.line, self.child = kind, owner, presumed, sysp, line, child


class _Buffer:
    __slots__ = ("ref", "lx", "li", "cur", "pos", "cur_index", "ifs", "key", "host", "dir", "is_include",
                 "warned_cxx", "imacros", "di", "xs", "xi", "clang_marks", "marker_sysp", "xpragmas")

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
        self.warned_cxx = False   # "C++ style comments are not allowed in ISO C90" given (once per file)
        self.imacros = False      # an -imacros file (and the files it includes): no output
        self.di = 0               # lexer diagnostics reported so far
        self.xpragmas = None
        self.xs = None            # the strict analysis: Clang's comment diagnostics of the file (clang_lex.py)
        self.xi = 0               # how many of them are reported or dropped
        self.clang_marks = []     # the strict analysis: Clang's `# N "file" 1` entries of this file (its line table)
        self.marker_sysp = None   # GNU cpp's buffer->sysp when an ignored `# N "file" 2 3` set it apart from the map


_EOF_ARG = Token("", EOF, None, 0, 0)
_EOF_DIR = Token("", EOF, None, 0, 0)
_EOF_FILE = Token("", EOF, None, 0, 0)
_EOF_BUF = Token("", EOF, None, 0, 0)     # end of one file while collecting macro arguments

_BUILTINS = ("__FILE__", "__LINE__", "__DATE__", "__TIME__", "__TIMESTAMP__", "__COUNTER__", "__INCLUDE_LEVEL__",
             "__BASE_FILE__", "_Pragma")
_HAS = {"__has_include": "include", "__has_include_next": "include_next", "__has_attribute": "attribute",
        "__has_cpp_attribute": "cpp_attribute", "__has_c_attribute": "c_attribute", "__has_builtin": "builtin"}
_UCN_IN_TEXT = re.compile(r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}")

# Clang's built-in macros (Preprocessor::RegisterBuiltinMacros, clang 18; MacroInfo::isBuiltinMacro): `#undef` of one
# is a pedantic error in Clang -pedantic-errors
_CLANG_BUILTIN_MACROS = frozenset(_BUILTINS + tuple(_HAS) + (
    "__has_include_next", "__has_feature", "__has_extension", "__has_warning", "__has_declspec_attribute",
    "__has_constexpr_builtin", "__is_identifier", "__is_target_arch", "__is_target_vendor", "__is_target_os",
    "__is_target_environment", "__is_target_variant_os", "__is_target_variant_environment", "__FILE_NAME__",
    "__building_module", "__MODULE__"))
# Clang's built-in macros GCC 11 does not have, defined in the strict analysis (pedantic="clang") when the target has
# Clang's tables (clang_predefined.py, spec §12.19): name -> kind of operand
_CLANG_ONLY = {"__FILE_NAME__": None, "__has_feature": "feature", "__has_extension": "feature",
               "__has_warning": "warning", "__has_declspec_attribute": "declspec_attribute",
               "__has_constexpr_builtin": "constexpr_builtin", "__is_identifier": "identifier",
               "__is_target_arch": "arch", "__is_target_vendor": "vendor", "__is_target_os": "os",
               "__is_target_environment": "environment", "__is_target_variant_os": "variant",
               "__is_target_variant_environment": "variant", "__building_module": "module"}
# Clang expands the operand of these (EvaluateFeatureLikeBuiltinMacro with ExpandArgs), not of the others
_CLANG_EXPANDED = {"attribute", "c_attribute", "cpp_attribute", "declspec_attribute"}
_INTERNAL_PRAGMAS = {"once", "push_macro", "pop_macro"}
_INTERNAL_GCC_PRAGMAS = {"poison", "system_header", "dependency", "warning", "error"}
_DEFERRED_PRAGMAS = {"message", "redefine_extname", "scalar_storage_order"}
_DIRECTIVES = {"define", "include", "endif", "ifdef", "if", "else", "ifndef", "undef", "line", "elif", "error",
               "pragma", "warning", "include_next", "ident", "import", "assert", "unassert", "sccs"}
_IF_DIRECTIVES = {"if", "ifdef", "ifndef"}
_EXTENSION_DIRECTIVES = {"include_next", "warning", "ident", "import", "assert", "unassert", "sccs"}
_COND_DIRECTIVES = {"if", "ifdef", "ifndef", "elif", "else", "endif"}


def clang_triple(profile):
    """The target triple whose Clang tables (clang_predefined.py) stand for ``profile`` in the strict analysis:
    the profile's ``clang_target`` (the built-in targets), else a GCC x86-64 GNU/Linux profile is
    x86_64-linux-gnu; None when there are no tables for it (then the profile's macros are used)."""
    from .clang_predefined import TABLES
    named = getattr(profile, "clang_target", None)
    if named:
        return named if named in TABLES else None
    names = {n for n, _ in getattr(profile, "predefined", ())}
    if {"__x86_64__", "__linux__", "__gnu_linux__"} <= names:
        return "x86_64-linux-gnu"
    return None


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
    ``system_dirs`` = -isystem (searched before the profile's system directories),
    ``quote_dirs`` = -iquote (``#include "..."`` only, after the includer's folder and before -I),
    ``after_dirs`` = -idirafter (after the system directories), ``imacros`` = -imacros (read for their
    macros before the -include files, nothing printed).
    ``std`` = -std= (c89 c90 ansi iso9899:1990 iso9899:199409 c99 c11 c17 c18 c2x gnu89 gnu99 gnu11 gnu17
    gnu2x and GCC's other spellings of them): trigraphs, // comments, digraphs, extended identifiers, the
    predefined macros of the profile for that standard, GNU's ``, ## __VA_ARGS__``.  An unknown value is
    reported as a warning (``Result.diagnostics``) and c17 is used.
    ``pedantic`` = -pedantic: the warnings GCC gives only then (severity "pedwarn").
    ``path_style="posix-mnt"`` spells paths in line markers and ``__FILE__`` like WSL GNU cpp
    (``/mnt/c/...``; files of the sysroot as ``/usr/include/...``); ``"native"`` uses Windows paths.
    ``strict=True`` raises :class:`PreprocessError` on the first error; ``strict=False`` records errors
    in ``Result.diagnostics`` (``Result.errors``) and goes on like GNU cpp: after ``#error`` it goes on,
    after a missing header (a fatal error of GCC) it stops and returns what GNU cpp prints up to there.
    """

    def __init__(self, profile=None, include_dirs=(), defines=(), undefines=(), forced_includes=(),
                 system_dirs=(), path_style="native", strict=True, line_markers=True, options=None,
                 std=None, pedantic=False, quote_dirs=(), after_dirs=(), imacros=(), tolerant=False,
                 invalid_utf8=False):
        if path_style not in ("native", "posix-mnt"):
            raise ValueError("path_style must be 'native' or 'posix-mnt'")
        self.profile = profile if profile is not None else TargetProfile.minimal()
        self.std = DEFAULT_STD if std is None else str(std)
        self.std_info = standard(self.std)
        self.pedantic = bool(pedantic)
        # pedantic="clang": Clang -pedantic-errors where it differs from GCC's -pedantic (the strict analysis, C spec
        # §12.1): __VA_OPT__ in C17, `, ## __VA_ARGS__` and the missing variadic argument as Clang reports them, GNU
        # line markers, multi-line // comments
        self.pedantic_clang = pedantic == "clang"
        self.quote_dirs = [str(d) for d in quote_dirs]
        self.after_dirs = [str(d) for d in after_dirs]
        self.imacros = [str(f) for f in imacros]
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
        # tolerant (needs strict=False): a missing header is recorded and skipped instead of stopping like GNU cpp
        self.tolerant = bool(tolerant)
        # invalid_utf8 (the analysis, both modes; spec §12.21.3): a byte that is not UTF-8 outside a literal, a comment
        # and a directive is an error where it is read, as in Clang ("source file is not valid UTF-8": the analysis is
        # Clang on the file); GNU cpp passes it on
        self.invalid_utf8 = bool(invalid_utf8)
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
        self.std = cfg.std_info if cfg.std_info is not None else standard(DEFAULT_STD)
        self.lexopts = self.std.lexer(cfg.pedantic)
        self.pedantic = cfg.pedantic
        self.clang = getattr(cfg, "pedantic_clang", False)
        self.invalid_utf8 = getattr(cfg, "invalid_utf8", False)
        self.clang_triple = clang_triple(self.profile) if self.clang else None
        if self.clang_triple is not None:
            from .clang_predefined import TABLES
            self.clang_tables = TABLES[self.clang_triple]
        else:
            self.clang_tables = None
        self.assertions = {}     # predicate -> [answer (tuple of (text, kind, white))]
        self.had_error = False
        self.cur = None          # the last token read from a file (cpplib's cur_token[-1]): where cpp_error points
        self.cur_synth = False   # a ## or built-in macro re-lexed a token after it (GCC then points at column 1)
        self.discard = 0         # > 0 while reading an -imacros file
        self.want_padding = False   # a deferred #pragma: its tokens are printed, with padding, like text
        self.phys_lines = {}     # path -> physical lines (only for the display column of diagnostics)
        self.warn_dollars = self.pedantic and not self.std.c99
        self.force = {}
        # GNU cpp's include stack of line maps (line markers with flags 1 / 2, spec §12.21.3): one frame per real
        # #include and per `# N "file" 1`; a buffer that ends pops the top one, whatever it is
        self.lm_frames = []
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
        self.arg_expansions = 0      # macro arguments being pre-expanded (expand_arg)
        self.parsing_args = 0
        self.failed_invocation = False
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
        self.probes = {}         # native path -> os.path.isfile when it was looked at (Result.probes)
        self.list_cache = {}
        self.date, self.time = clock_texts()
        self.dir_probes = {}     # search directories given -> usable (Result.dir_probes)
        self.probe_roots = {}    # probes answered with the sysroot's case (Result.probe_roots)
        self.stamps = {}         # files the #pragma once identity looked at (Result.stamps)
        self.clock = {}          # __DATE__ / __TIME__ / __TIMESTAMP__ used (Result.clock)
        sysroot = self.profile.sysroot
        self.case_map = getattr(self.profile, "case_map", None) or {}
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

    def _dir_ok(self, d):
        raw = _absolute_raw(d)
        ok = self.dir_probes[raw] = dir_usable(raw)         # (Result.dir_probes: asked again by the graph cache)
        return ok

    def _setup_chain(self):
        """GCC's include chains (incpath.c merge_include_chains): QUOTE (-iquote) -> BRACKET (-I) -> SYSTEM
        (-isystem, the profile's directories, -idirafter).  A directory that is also a system one is dropped
        from QUOTE and BRACKET, duplicates inside a chain too; missing directories are dropped."""
        cfg = self.cfg

        def norm(host):
            return os.path.normcase(os.path.normpath(host))
        system = []
        self.dir_probes = {}
        for d in cfg.system_dirs:
            if not self._dir_ok(d):
                continue
            system.append((os.path.abspath(d), 2, False))      # -isystem: "3 4" in C, like the defaults
        for sd in self.profile.system_dirs:
            system.append((sd.host, sd.sysp, True))
        for d in cfg.after_dirs:
            if not self._dir_ok(d):
                continue
            system.append((os.path.abspath(d), 2, False))      # -idirafter: a system directory too
        sys_chain = []
        seen = set()
        for host, sysp, exact in system:
            key = norm(host)
            if key in seen or not os.path.isdir(host):
                continue
            seen.add(key)
            sys_chain.append((host, sysp, exact))
        sys_keys = set(seen)

        def user_chain(dirs):
            out = []
            keys = set()
            for d in dirs:
                host = os.path.abspath(d).rstrip("\\/") or os.path.abspath(d)
                key = norm(host)
                if key in keys or key in sys_keys or not self._dir_ok(d):
                    continue
                keys.add(key)
                out.append((host, 0, False))
            return out
        quote = user_chain(cfg.quote_dirs)
        bracket = user_chain(cfg.include_dirs)
        full = []
        for host, sysp, exact in quote + bracket + sys_chain:
            full.append(_Dir(host, self.spell(host), sysp, len(full), exact))
        self.full_chain = full                   # #include "..." after the includer's folder; #include_next
        self.chain = full[len(quote):]           # #include <...>

    def _isfile(self, host, exact):
        hit = self.exists_cache.get(host)
        if hit is not None:
            return hit
        ok = os.path.isfile(host)
        if ok and exact:
            ok = self._exact_case(host)
        if ok and ".." in host:
            ok = self._dotdot_ok(host)
        # (the answer as it was given, case and `..` included: the graph cache asks file_found again)
        self.probes[host] = ok
        if exact and self.sysroot_raw and os.path.normcase(host).startswith(self.sysroot):
            self.probe_roots[host] = self.sysroot_raw
        self.exists_cache[host] = ok
        return ok

    def _resolve(self, host, exact):
        """The file to read for ``host`` (None: no such file).  In the sysroot (``exact``) names are
        case-sensitive; a header whose name differs only in case from another one is found through the
        profile's case map."""
        if self._isfile(host, exact):
            return host
        if exact and self.case_map and self.sysroot_raw:
            norm = os.path.normcase(host)
            if norm.startswith(self.sysroot + os.sep):
                posix = posixpath.normpath("/" + host[len(self.sysroot_raw) + 1:].replace("\\", "/"))
                alt = self.case_map.get(posix)
                if alt is not None and self.probes.setdefault(alt, os.path.isfile(alt)):
                    return alt
        return None

    @staticmethod
    def _dotdot_ok(host):
        """POSIX resolves ``a/../b`` through ``a``, which must exist; Windows drops ``a/..`` lexically."""
        return _dotdot_exists(host)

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
        """-> (host, spelled, dir) or None.  ``C:/...`` / ``\\...`` are absolute names natively; with
        path_style="posix-mnt" only ``/...`` is (like GNU cpp in WSL, which does not find ``C:/x.h``)."""
        if self.posix:
            if re.match(r"^[A-Za-z]:", fname):
                return None          # a relative name on Linux whose first folder is "C:": never there
            absolute = fname.startswith("/")
        else:
            absolute = fname.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", fname)) or fname.startswith("\\")
        if absolute:
            host = self.host_of_spelled(fname)
            real = self._resolve(host, self.sysroot is not None and os.path.normcase(host).startswith(self.sysroot))
            if real is not None:
                return real, fname if self.posix else fname.replace("/", "\\"), None
            return None
        candidates = []
        if kind == "include_next" and buf is not None and buf.dir is not None:
            start = buf.dir.index + 1 if buf.dir.index >= 0 else 0
            candidates = self.full_chain[start:]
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
            candidates = candidates + self.full_chain
        for d in candidates:
            host = os.path.join(d.host, *fname.split("/"))
            real = self._resolve(host, d.exact)
            if real is not None:
                return real, self._join_spelled(d.spelled, fname), d
        return None

    # -- diagnostics -----------------------------------------------------------------------------------
    def _where(self, at):
        """-> (file, line, col, sysp, native path, physical line) of a position: a Token, a tuple
        (SourceRef or path, line, col) or None (the current buffer, line 0).  GNU cpp reports the presumed
        place: after #line / a line marker the name and line it set (the line as a C int)."""
        if at is None:
            b = self.buf
            return (b.ref.path if b else None), 0, 0, (b.ref.sysp if b else 0), (b.ref.path if b else None), 0
        if isinstance(at, Token):
            ref, line, col = at.ref, at.line, at.col
        else:
            ref, line, col = at
        if ref is None:
            b = self.buf
            return (b.ref.path if b else None), 0, 0, 0, (b.ref.path if b else None), 0
        if not isinstance(ref, SourceRef):
            return ref, line, col, 0, ref, line
        file = ref.path
        shown = line
        if ref.delta or ref.presumed != ref.spelled:
            shown = (line + ref.delta) & 0xFFFFFFFF
            if shown & 0x80000000:
                shown -= 1 << 32
            if ref.presumed != ref.spelled:
                file = ref.presumed
        return file, shown, col, ref.sysp, ref.path, line

    def here(self):
        """cpplib's current location (cur_token[-1]): the last token read from a file or a directive (the end
        of the line once the directive is read).  After a ## or a built-in macro re-lexed a token GCC points
        at column 1 of that line."""
        t = self.cur
        if t is None:
            return None
        if self.cur_synth:
            return (t.ref, t.line, 1)
        return t

    def _diag(self, at, severity, message, fatal=False):
        """-> (Diagnostic, sysp)."""
        file, line, col, sysp, path, pline = self._where(at)
        d = Diagnostic(file, line, col, severity, message, path, pline, fatal)
        d.display_col = self._display_col(path, pline, col)
        # how many tokens were output before it: where in the token stream the preprocessor was (the order of
        # Clang's single pass: a parser error at a token output before it comes first, spec §12.18-7)
        d.out_index = len(self.printer.tokens)
        return d, sysp

    def _display_col(self, path, line, col):
        """GCC 11's column (-fdiagnostics-column-unit=display): tabs to multiples of 8, wide characters 2."""
        if col <= 1 or not path or path.startswith("<"):
            return col
        lines = self.phys_lines.get(path)
        if lines is None:
            try:
                with open(path, "rb") as f:
                    data = f.read().decode("utf-8", "surrogateescape")
            except OSError:
                data = ""
            lines = data.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
            self.phys_lines[path] = lines
        if not 0 < line <= len(lines):
            return col
        text = lines[line - 1][:col - 1]
        if "\t" not in text and text.isascii():
            return col
        width = 0
        for ch in text:
            if ch == "\t":
                width = (width // 8 + 1) * 8
            elif ch < "\x80":
                width += 1
            elif unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me"):
                pass
            elif unicodedata.east_asian_width(ch) in ("W", "F"):
                width += 2
            else:
                width += 1
        return width + 1

    def error(self, at, message, fatal=False, clang_at=None):
        """``clang_at``: the place Clang reports this error (a Token: its ``SourceManager::getFileLoc``, see
        ``clang_place``), kept as ``clang_at`` = (file, line, col) beside GCC's place for the analysis's message."""
        self._extras_before(at)
        d, _ = self._diag(at, "error", message, fatal)
        place = self.clang_place(clang_at) if clang_at is not None else None
        if self.strict:
            error = PreprocessError(d.file, d.line, d.col, message, d.path, d.physical_line)
            error.diagnostics = list(self.diagnostics)     # what was reported before it (warnings, pedwarns)
            if place is not None:
                error.clang_at = place
            raise error
        if place is not None:
            d.clang_at = place
        self.diagnostics.append(d)
        self.had_error = True
        if fatal and not self.cfg.tolerant:
            raise _Stop()

    @staticmethod
    def _clang_ref(tok):
        """(SourceRef, line, col) of ``clang_place`` (for ``warn`` / ``error``)."""
        ref, line, col = tok.ref, tok.line, tok.col
        for expansion in reversed(tok.expansion or ()):
            if not expansion.from_arg:
                ref, line, col = expansion.call_ref, expansion.call_line, expansion.call_col
        return ref, line, col

    def clang_place(self, tok):
        """(file, line, col) where Clang reports a diagnostic at token ``tok``: ``SourceManager::getFileLoc`` —
        from the innermost expansion outwards, a token from a replacement list moves to that invocation (the
        macro name), a token from an argument stays where the argument has it.  None if it is no file token."""
        if not isinstance(tok, Token) or tok.ref is None:
            return None
        ref, line, col = tok.ref, tok.line, tok.col
        for expansion in reversed(tok.expansion or ()):
            if not expansion.from_arg:
                ref, line, col = expansion.call_ref, expansion.call_line, expansion.call_col
        if not isinstance(ref, SourceRef) or not col:
            return None
        file, shown, col, _, _, _ = self._where((ref, line, col))
        return file, shown, col

    def warn(self, at, message, severity="warning", pedantic=False):
        """A warning; ``pedantic=True``: only with -pedantic (CPP_PEDANTIC in cpplib)."""
        if pedantic and not self.pedantic:
            return
        self._extras_before(at)
        d, sysp = self._diag(at, severity, message)
        if sysp > 0:
            return            # GCC does not report warnings in system headers
        self.diagnostics.append(d)

    def note(self, at, message):
        self.diagnostics.append(self._diag(at, "note", message)[0])

    # -- files -------------------------------------------------------------------------------------------
    def _open(self, host):
        try:
            digest, lx = _load(host, self.lexopts)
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
        b.imacros = self.discard > 0
        if is_include and parent_ref is not None and not self.clang:
            owner = self.buffers[-1] if self.buffers else None
            self.lm_frames.append(_Frame("real", owner, parent_ref.presumed, parent_ref.sysp,
                                         include_line + parent_ref.delta, b))
        if sysp <= 0 and ((self.clang and self.pedantic) or _promoting_pragma(host)):
            b.xs = _clang_lexical(host, self.lexopts.trigraphs, not is_include)
        self.buffers.append(b)
        self.buf = b
        self.mi_valid = True
        self.mi_cmacro = None
        return b

    # -- Clang's comment diagnostics (the strict analysis; clang_lex.py, spec §12.21.3) ------------------------------
    # Reported when Clang's lexer passes them: when a later token of a line is read (in a directive only while a
    # macro's arguments are read: there a diagnostic's place orders them, _extras_before), when a diagnostic at a
    # later place of the file is given, at the end of a directive line (after it is handled; for an #include before
    # its file is looked for: Clang lexes the whole line first) and at the end of the file.  The ones of a skipped
    # group are dropped (raw mode), except after the name of the directive that ends the skipping.
    def extras_upto(self, b, line, col, drop=False):
        """Report (or with ``drop`` forget) ``b``'s pending comment diagnostics before (line, col)."""
        xs = b.xs
        i = b.xi
        n = len(xs)
        while i < n:
            x = xs[i]
            if x[3] is None or (x[0], x[1]) >= (line, col):
                break
            i += 1
            b.xi = i
            if not drop:
                severity = self.extra_severity(b, x)
                if severity is None:
                    continue
                d, sysp = self._diag((b.ref, x[0], x[1]), severity, x[2])
                if sysp <= 0:
                    self.diagnostics.append(d)

    _COMMENT_WARNINGS = ("multi-line // comment", "'/*' within block comment")

    def extra_severity(self, b, x):
        """The severity of a comment diagnostic ``x`` of ``b``: "pedwarn" (an extension: an error with
        -pedantic-errors), "error" (a `#pragma clang diagnostic error` made it one), or None (not reported).  Only
        the -Wcomment diagnostics are decided by the diagnostic pragmas (audit9 W 7)."""
        message = x[2]
        if message not in self._COMMENT_WARNINGS or len(x) < 6 or getattr(b.xs, "raw", None) is None:
            return "pedwarn" if self.pedantic and self.clang else None
        if getattr(b, "xpragmas", None) is None:
            from orionparser.graph.c_diag_pragmas import DiagPragmas
            b.xpragmas = DiagPragmas(b.xs.raw)
        override = b.xpragmas.override(x[5], message)
        if override == "error":
            return "error"
        if override == "drop":
            return None
        return "pedwarn" if self.pedantic and self.clang and message == "multi-line // comment" else None

    def extras_line(self, b, idx, drop=False):
        """The pending comment diagnostics of ``b``'s logical line ``idx`` (and before it)."""
        if b.xs is not None and b.xi < len(b.xs):
            self.extras_upto(b, b.lx.pends[idx] + 1, 0, drop)

    def _extras_before(self, at):
        """A diagnostic at ``at``: the comment diagnostics of the current file before it come first."""
        b = self.buf
        if b is None or b.xs is None or b.xi >= len(b.xs):
            return
        if isinstance(at, Token):
            ref, line, col = at.ref, at.line, at.col
        elif isinstance(at, tuple) and len(at) >= 3:
            ref, line, col = at[0], at[1], at[2]
        else:
            return
        if ref is b.ref and line:
            self.extras_upto(b, line, col)

    def lexer_diags(self, b, upto, skipped=False):
        """The lexer's diagnostics of ``b`` up to physical line ``upto`` (cpplib reports them when it reads the
        line, skipped groups included, with the file name and line in force then).  ``skipped``: the lines are in a
        skipped group — Clang lexes them raw, without its warnings (`'a` there is no -pedantic-errors error)."""
        diags = b.lx.diags
        k = b.di
        n = len(diags)
        while k < n and diags[k][0] <= upto:
            line, col, sev, msg = diags[k]
            k += 1
            b.di = k
            if skipped and self.clang and sev != "error":
                continue
            if self.clang and msg == "backslash-newline at end of file":
                continue            # (a GCC pedwarn: Clang -pedantic-errors accepts it in C17)
            if sev == "error":
                self.error((b.ref, line, col), msg)
            else:
                self.warn((b.ref, line, col), msg, sev)
        b.di = k

    def line_diags(self, b, idx):
        """Diagnostics of a line that is read (not skipped): NUL in a literal, identifiers not in NFC,
        C++ comments in C90."""
        lx = b.lx
        if lx.line_diags is not None:
            for line, col, sev, msg in lx.line_diags.get(idx, ()):
                self.warn((b.ref, line, col), msg, sev)
        self.cxx_comment_diag(b, idx)

    def cxx_comment_diag(self, b, idx):
        """The first `//` comment of the file on line ``idx``: an error in C90 / C94 (on a line read), a pedwarn
        with GNU89 -pedantic (also on a skipped line); once per file."""
        lx = b.lx
        if lx.cxx_comments is not None and not b.warned_cxx and idx in lx.cxx_comments and b.ref.sysp <= 0:
            at = (b.ref,) + lx.cxx_comments[idx]
            msg = "C++ style comments are not allowed in ISO C90"
            if self.lexopts.c90_comments:
                b.warned_cxx = True
                self.error(at, msg)
                self.note(at, "(this will be reported only once per input file)")
            elif self.pedantic:
                b.warned_cxx = True
                self.warn(at, msg, "pedwarn")
                self.note(at, "(this will be reported only once per input file)")

    def pop_buffer(self):
        b = self.buffers[-1]
        if b.xs is not None:
            self.extras_upto(b, 1 << 62, 0, drop=self.skipping)
        self.lexer_diags(b, 1 << 62)
        self.buffers.pop()
        self.buf = self.buffers[-1] if self.buffers else None
        for frame in reversed(b.ifs):
            # GCC gives no column (0); Clang points at the directive name: kept as ``clang_col`` for the
            # analysis's message (columns are 1-based there, spec §12.3)
            try:
                self.error((b.ref, frame.line, 0), "unterminated #%s" % frame.type)
            except PreprocessError as error:
                error.clang_col = frame.col
                raise
            self.diagnostics[-1].clang_col = frame.col
        if b.xs is not None and b.xi < len(b.xs):
            line, col, message = b.xs[-1][:3]          # ("no newline at end of file": after Clang's #if errors)
            b.xi = len(b.xs)
            self.warn((b.ref, line, col), message, "pedwarn")
        self.skipping = False
        if b.ref.spelled not in self.mi_state:
            self.mi_state[b.ref.spelled] = self.mi_cmacro if self.mi_valid else None
        frame = self.lm_frames.pop() if self.lm_frames and not self.clang else None
        if b.is_include and self.buf is not None:
            parent = self.buf.ref
            if frame is None and not self.clang:
                # (a `# N "includer" 2` of this file left its include already: GNU cpp has no frame to pop, the
                # includer goes on with this file's place - the line of its last line, not one more)
                parent.presumed, parent.sysp = b.ref.presumed, b.ref.sysp
                parent.delta = (b.lx.nphys + b.ref.delta) - (b.ref.include_line + 1)
            elif frame is not None and frame.child is not b:
                # (the top frame is not this file's #include: a `# N "file" 1` of it still open, or a frame under it
                # that a `2` uncovered - GNU cpp leaves that one, and the includer goes on in its place)
                parent.presumed, parent.sysp = frame.presumed, frame.sysp
                parent.delta = (frame.line + 1) - (b.ref.include_line + 1)
                self.printer.print_line(parent.presumed, frame.line + 1, " 2", max(parent.sysp, 0))
            else:
                self.printer.leave(parent, b.ref.include_line + 1)
            self.mi_valid = False
        return b

    def c90_skipped_line(self, b, hit, record):
        """A skipped line whose `//` is no comment in C90 / C94 (cpplib's _cpp_lex_direct): a `/*` after it begins a
        comment over the next lines (the lines up to its `*/` are skipped whole: a directive among them is not
        seen; "unterminated comment" without one); an unterminated literal after it is a warning.  True when
        the line pointer moved."""
        lx = b.lx
        kind, place, stop, quote = record
        if kind == "literal":
            seen = self.__dict__.setdefault("c90_warned", set())
            if (id(b), hit) not in seen:
                seen.add((id(b), hit))
                self.lexer_diags(b, lx.pends[hit], skipped=True)
                self.warn((b.ref,) + tuple(place), "missing terminating %s character" % quote, "warning")
            return False
        self.lexer_diags(b, lx.pends[hit], skipped=True)
        if stop is None:
            b.li = len(lx.lines)
            b.di = len(lx.diags)
            self.error((b.ref,) + tuple(place), "unterminated comment")
            return True
        while b.di < len(lx.diags) and lx.diags[b.di][0] <= lx.pends[stop]:
            b.di += 1                   # (inside the comment: not lexed by cpplib)
        b.li = stop + 1
        return True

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
                if b.xs is not None and b.xi < len(b.xs) and not self.skipping:
                    self.extras_upto(b, 1 << 62, 0)     # (Clang has read to the end of the file)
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
                c90 = getattr(lx, "c90_skip", None)
                stop = d[k] if k < len(d) else len(lines)
                if lx.cxx_comments is not None and not b.warned_cxx and self.pedantic and b.ref.sysp <= 0                         and not self.lexopts.c90_comments:
                    # (GNU89 -pedantic: cpplib warns at the first `//` of the file, in a skipped group too)
                    first = min((i for i in lx.cxx_comments if b.li <= i < stop), default=None)
                    if first is not None:
                        self.lexer_diags(b, lx.pends[first], skipped=True)
                        self.cxx_comment_diag(b, first)
                if c90:
                    moved = False
                    for hit in sorted(i for i in c90 if b.li <= i < stop):
                        if self.c90_skipped_line(b, hit, c90[hit]):
                            moved = True
                            break
                    if moved:
                        continue
                if k == len(d):
                    b.li = len(lines)
                    if b.xs is not None:
                        self.extras_upto(b, 1 << 62, 0, drop=True)
                    continue
                idx = d[k]
                b.li = idx + 1
                if b.xs is not None and b.xi < len(b.xs):
                    # (Clang lexes a skipped group in raw mode: only the rest of the directive that ends the skipping
                    # is lexed in normal mode - kept until skipped_directive knows)
                    raw = lines[idx]
                    at = raw[1] if len(raw) > 1 else raw[0]
                    self.extras_upto(b, at[2], at[3], drop=True)
                if b.di < len(lx.diags):
                    self.lexer_diags(b, lx.pends[idx], skipped=True)
                self.skipped_directive(b, idx)
                continue
            idx = b.li
            b.li = idx + 1
            if b.xs is not None and b.xi < len(b.xs) and idx:
                self.extras_line(b, idx - 1)
            if b.di < len(lx.diags):
                self.lexer_diags(b, lx.pends[idx])
            if lx.line_diags is not None or lx.cxx_comments is not None:
                self.line_diags(b, idx)
            raw = lines[idx]
            if not raw:
                continue
            ref = b.ref
            if self.clang and self.pedantic and ref.sysp <= 0:
                d = lx.directives
                k = bisect_left(d, idx)
                if k < len(d) and d[k] == idx:
                    # Clang -pedantic-errors: a `$` in an identifier of a directive (a macro's name or body, an #if)
                    # is reported where it is lexed, at the `$` (the C lexer reports those of the text, spec §12.1)
                    for r in raw:
                        if r[0] == IDENT and "$" in r[1]:
                            self.warn((ref, r[2], r[3] + r[1].index("$")), "'$' in identifier", "pedwarn")
                            break
            if self.warn_dollars:
                for r in raw:
                    if (r[0] == IDENT or r[0] == NUMBER) and "$" in r[1]:
                        self.warn_dollars = False         # cpplib says it once
                        self.warn((ref, r[2], r[3]), "'$' in identifier or number", "pedwarn")
                        break
            cur = []
            sp = lx.spellings
            for r in raw:
                t = Token(r[1], r[0], ref, r[2], r[3], r[4])
                t.off = r[5]
                if sp is not None and r[5] in sp:
                    t.sp = sp[r[5]]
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
                b = self.buf
                if self.parsing_args and b is not None and b.xs is not None and b.xi < len(b.xs) and t.ref is b.ref:
                    # (in a directive Clang's errors come where it reads: a macro's arguments are read to their end
                    # before the invocation's errors; otherwise a diagnostic's place orders them: _extras_before)
                    self.extras_upto(b, t.line, t.col)
                self.cur = t
                self.cur_synth = False
                return t
            if self.dpos == len(self.dtoks):
                self.dpos += 1           # the end of the directive counts as one token (for backup)
                b = self.buf
                if self.parsing_args and b is not None and b.xs is not None and self.dir_eol.ref is b.ref:
                    self.extras_line(b, b.cur_index)
                self.cur = self.dir_eol
                self.cur_synth = False
            return _EOF_DIR
        while True:
            if self.lookahead:
                t = self.lookahead.pop()
            else:
                b = self.buf
                if b is not None and b.pos < len(b.cur):
                    t = b.cur[b.pos]
                    b.pos += 1
                    if b.xs is not None and b.xi < len(b.xs):
                        self.extras_upto(b, t.line, t.col)
                    if self.invalid_utf8 and t.kind == OTHER and "\udc80" <= t.text <= "\udcff":
                        self.error(t, "source file is not valid UTF-8")
                        continue          # (Clang drops the byte)
                else:
                    more = self.next_line()
                    if more:
                        continue
                    end = self.buf
                    if more is None and end is not None and self.clang and self.pedantic and end.ref.sysp <= 0:
                        # (Clang reaches the end of the file reading a macro's arguments: LexEndOfFile reports a
                        # missing newline before the invocation's error)
                        if end.xs is not None and end.xi < len(end.xs):
                            line, col, message = end.xs[-1][:3]
                            if end.xs[-1][3] is None:
                                end.xi = len(end.xs)
                                self.warn((end.ref, line, col), message, "pedwarn")
                        elif not end.is_include and end.lx.text and not _raw_ends_with_newline(end.host):
                            self.warn((end.ref, end.lx.pends[-1], end.lx.ecols[-1]), "no newline at end of file",
                                      "pedwarn")
                    if more is None and end is not None and end.lx.pends:
                        # (cpplib's EOF token of the file: the newline that ends its last line - after a comment or
                        # blank lines that follow the last token, audit8 R13)
                        if any(d[3] == "backslash-newline at end of file" for d in end.lx.diags):
                            self.cur = Token("", EOF, end.ref, end.lx.pends[-1] + 1, 1)    # (the line it splices)
                        else:
                            self.cur = Token("", EOF, end.ref, end.lx.pends[-1], end.lx.ecols[-1])
                        self.cur_synth = False
                    elif self.cur is not None and self.cur.kind != EOF:
                        self.cur = self._after(self.cur)
                        self.cur_synth = False
                    return _EOF_BUF if more is None else _EOF_FILE
            self.cur = t
            self.cur_synth = False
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
            if tok is not _EOF_DIR or self.dpos > len(self.dtoks):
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
                        if (self.in_directive and not self.want_padding):
                            continue
                        return padding(t)
                else:
                    self.pop_ctx()
                    if (self.in_directive and not self.want_padding):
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
                if (self.in_directive and not self.want_padding) or r == 2:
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
                if self.failed_invocation:
                    # a call with the wrong number of arguments: the tolerant mode drops the whole call (the name
                    # and the arguments it read), as if its line were empty (spec §13.1); GNU cpp leaves the name
                    self.failed_invocation = False
                    if self.cfg.tolerant:
                        return 2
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
        commas = []          # the comma that ends each argument (but the last)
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
            commas.append(tok)
        if k == EOF:
            if self.ctx or self.in_directive:
                if tok is not _EOF_DIR:
                    self.backup(tok)
            # (Clang: "unterminated function-like macro invocation" at the macro name)
            self.error(self.here(), 'unterminated argument list invoking macro "%s"' % m.name, clang_at=name)
            self.failed_invocation = True
            if not self.strict:        # where the call starts (the tolerant mode drops it from here on)
                at, _ = self._diag((name.ref, name.line, name.col), "error", "")
                self.diagnostics[-1].call_at = (at.physical_line or at.line, at.col)
            return None
        argc = len(args)
        if argc == 1 and nparams == 0 and not args[0].first:
            argc = 0
        if argc != nparams:
            if argc < nparams and argc + 1 == nparams and variadic:
                if self.clang and not (m.ref is not None and m.ref.sysp > 0):
                    paste = _comma_paste(m)
                    if paste is not None:        # Clang: the comma is dropped, reported at the comma
                        self.warn(paste[0], "token pasting of ',' and __VA_ARGS__ is a GNU extension", "pedwarn",
                                  pedantic=True)
                    else:
                        self.warn(self.here(), "must specify at least one argument for '...' parameter of "
                                               "variadic macro", "pedwarn", pedantic=True)
                elif not self.std.va_opt and not (m.ref is not None and m.ref.sysp > 0):
                    self.warn(self.here(), 'ISO C99 requires at least one argument for the "..." in a variadic '
                                           'macro', "pedwarn", pedantic=True)
                args.append(_Arg([], omitted=True))
            else:
                if argc < nparams:
                    msg = 'macro "%s" requires %d arguments, but only %d given' % (m.name, nparams, argc)
                else:
                    msg = 'macro "%s" passed %d arguments, but takes just %d' % (m.name, argc, nparams)
                clang_at = None
                if argc > nparams:
                    # Clang ("too many arguments"): the first token of the first argument too many, or the comma
                    # before it when it is empty
                    extra = [t for t in args[nparams].first if t.kind != PADDING]
                    clang_at = extra[0] if extra else commas[nparams - 1] if nparams else None
                self.error(self.here(), msg, clang_at=clang_at)
                self.failed_invocation = True
                if not self.strict:
                    at, _ = self._diag((name.ref, name.line, name.col), "error", "")
                    self.diagnostics[-1].call_at = (at.physical_line or at.line, at.col)
                return None
        elif variadic and argc == 1 and not args[0].first and self.std.gnu:
            args[0].omitted = True       # GNU: ", ## __VA_ARGS__" loses the comma for F() of F(...)
        elif variadic and self.clang and self.pedantic and not (m.ref is not None and m.ref.sysp > 0):
            paste = _comma_paste(m)
            if paste is not None:            # Clang: `, ## __VA_ARGS__` with arguments, reported at the `##`
                self.warn(paste[1], "token pasting of ',' and __VA_ARGS__ is a GNU extension", "pedwarn")
        if self.pedantic and not self.std.c99 and nparams:
            for k, a in enumerate(args):
                if not a.first:
                    self.warn(self.here(), "invoking macro %s argument %d: empty macro arguments are undefined in "
                                           "ISO C90" % (m.name, k + 1), "pedwarn")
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
        self.arg_expansions += 1
        try:
            while True:
                t = get()
                if t.kind == EOF:
                    break
                out.append(t)
        finally:
            self.arg_expansions -= 1
        self.ctx.pop()
        a.expanded = out
        return out

    def replace_args(self, m, name, args, close=None):
        """cpplib's replace_args: substitute the arguments, with padding and ## bookkeeping (and __VA_OPT__)."""
        base = name.expansion
        nb = len(base)
        eb = Expansion(m.name, name.ref, name.line, name.col, False, m.file, m.line)
        eb._end = _end_of(close)
        eb.outer = base
        ea = Expansion(m.name, name.ref, name.line, name.col, True, m.file, m.line, eb)
        body_chain = base + (eb,)
        arg_chain = base + (ea,)
        out = []
        body = m.body
        in_directive = self.in_directive and not self.want_padding
        prev = None
        variadic = m.variadic
        chains = {}
        vstate = 0           # __VA_OPT__: 0 outside, 1 after the name, >= 2 inside its parentheses
        vallowed = None
        vstart = None        # index of the last token of `out` when __VA_OPT__ began (-1: none)
        vstring = None       # the `#__VA_OPT__` token whose group is stringified (Clang, C23)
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
                        vstring = src if src.flags & STRINGIFY else None
                    elif upd == 3 and vstring is not None:
                        group = out[vstart + 1:]
                        del out[vstart + 1:]
                        out.append(self.stringify(_Arg(group), vstring, arg_chain, body_chain))
                        vstart = vstring = None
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

    def stringifies_va_opt(self, variadic, t):
        """`#__VA_OPT__(…)` (C23): Clang, so the strict analysis, stringifies the group; GCC 11 rejects it."""
        return self.clang and variadic and t.kind == IDENT and t.text == "__VA_OPT__"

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
                parts.append(quote(t.spelling))
            else:
                parts.append(t.spelling)
            if first_tok is None:
                first_tok = t
            started = True
            if t.kind == OTHER and t.text[0] == "\\":
                backslashes += 1
            else:
                backslashes = 0
        text = "".join(parts)
        if backslashes & 1:
            self.warn(self.here(), "invalid string literal, ignoring final '\\'")
            text = text[:-1]
        text += '"'
        if first_tok is not None:
            e = first_tok.expansion
            chain = self._merge_chain(arg_chain[:-1], arg_chain[-1], e) if e else arg_chain
            return Token(text, STRING, first_tok.ref, first_tok.line, first_tok.col, SYNTH, chain)
        return Token(text, STRING, src.ref, src.line, src.col, SYNTH, arg_chain)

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
        text = lhs.spelling + sep + rhs.spelling
        r = paste_lex(text, self.lexopts)
        if r is None:
            # (a string made by # has the place of the last token read: cpplib's _cpp_temp_token.  Clang reports at
            # the `##` of the replacement list: its file place is the macro's invocation)
            clang_at = None
            if lhs.expansion:
                last = lhs.expansion[-1]
                clang_at = lhs.copy()
                clang_at.expansion = lhs.expansion[:-1] + (
                    last.inv if last.from_arg and last.inv is not None else last,)
            self.error(self.here() if lhs.flags & SYNTH else lhs,
                       'pasting "%s" and "%s" does not give a valid preprocessing token' % (
                lhs.spelling, rhs.spelling), clang_at=clang_at)
            return None
        kind, flags, canon = r
        self.cur_synth = True      # cpplib re-lexes the pasted text (its location then is column 1)
        if self.clang and kind == IDENT and _UCN_IN_TEXT.search(text):
            # Clang (TokenLexer::pasteTokens) re-lexes the pasted text in raw mode: a UCN stays unexpanded, the
            # identifier is its spelling — never a macro (macro names have their UCNs expanded); GCC makes it the
            # same identifier as the one spelled with the character (audit7 R10)
            return Token(text, kind, lhs.ref, lhs.line, lhs.col,
                         flags | (lhs.flags & PREV_WHITE) | PASTED | RAW_UCN | NO_EXPAND, lhs.expansion)
        t = Token(canon, kind, lhs.ref, lhs.line, lhs.col, flags | (lhs.flags & PREV_WHITE) | PASTED,
                  lhs.expansion)
        if canon != text:
            t.sp = text
        return t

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
            if self.clang and self.arg_expansions:
                return self.pragma_in_argument(t)
            return self.pragma_operator(t)
        if kind in _HAS:
            value = self.has_operator(m.name, _HAS[kind] if kind in _HAS else kind, t)
            text, tk = str(value), NUMBER
            if self.clang_tables is not None and value > 1:
                text += "L"             # (Clang spells a dated value as a long: 201910L, 20230206L)
        elif kind == "__FILE_NAME__":
            # Clang: the presumed file name after its last path separator
            ref, _ = self._point(t)
            text, tk = '"%s"' % quote(re.split(r"[/\\]", ref.presumed)[-1]), STRING
        elif kind in _CLANG_ONLY:
            value = self.has_operator(m.name, _CLANG_ONLY[kind], t)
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
            self.clock["date"] = text
        elif kind == "__TIME__":
            text, tk = self.time, STRING
            self.clock["time"] = text
        elif kind == "__TIMESTAMP__":
            b = self.buf
            host = getattr(b, "host", None)
            text, tk = timestamp_text(host), STRING
            if host is not None:
                self.clock.setdefault("timestamps", {})[host] = text
        else:
            return 0
        new = Token(text, tk, t.ref, t.line, t.col, SYNTH,
                    t.expansion + (Expansion(m.name, t.ref, t.line, t.col, False, None, None),))
        self.cur_synth = True      # cpplib lexes the result from a scratch buffer
        self.ctx.append(_Ctx([new], None))
        return 1

    def has_operator(self, name, kind, t):
        if kind == "warning":
            return self.clang_has_warning(name, t)
        if kind in ("include", "include_next"):
            if not self.in_directive:
                self.error(t, '"%s" used outside of preprocessing directive' % name)
            tok = self.get_nonpad()
            paren = tok.kind == PUNCT and tok.canon == "("
            if paren:
                tok = self.get_nonpad()
            else:
                # (GCC: at the operand; Clang: right after the operator's name - both reject: Clang's place)
                after = t.copy()
                after.col = t.col + len(t.text)
                self.error(tok, 'missing \'(\' before "%s" operand' % name, clang_at=after)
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
            # (GCC: where it read the token that is no `(`; `__has_builtin(__has_builtin)` -> the `)`)
            self.error(self.here() if tok.kind != EOF else t, 'missing \'(\' after "%s"' % name)
            return 0
        if self.clang and not (self.clang_tables is not None and kind in _CLANG_EXPANDED):
            # Clang -pedantic-errors (pedantic="clang", the strict analysis): the operand is not macro-expanded
            # (`__has_builtin(__has_builtin)` is 0; the attribute ones expand it: ExpandArgs), and a scoped attribute
            # name `gnu::packed` is one operand
            self.prevent_expansion += 1
            try:
                tok = self.get_nonpad()
            finally:
                self.prevent_expansion -= 1
        else:
            tok = self.get_nonpad()
        if tok.kind != IDENT:
            self.error(tok, 'macro "%s" requires an identifier' % name)
            return 0
        attr = tok.text
        tok = self.get_nonpad()
        scope = None
        if self.clang and kind != "builtin" and tok.kind == PUNCT and tok.text == ":" \
                and (self.clang_tables is None or kind == "c_attribute"):
            # (with Clang's tables: only __has_c_attribute takes `gnu::x` in C17; `__has_attribute(gnu::x)` is
            # "missing ')'" at the first `:`, below)
            first = tok
            second = self.get_nonpad()
            third = self.get_nonpad() if second.kind == PUNCT and second.text == ":" else second
            if third is not second and third.kind == IDENT:
                scope, attr = attr, third.text
                tok = self.get_nonpad()
            elif self.clang_tables is not None:
                tok = first             # (`gnu:x`: Clang's "missing ')'" is at the `:`)
            else:
                tok = second
        if tok.kind == PUNCT and tok.text == ":":       # gnu::x is not one token in C17
            self.error(tok, 'missing \')\' after "%s"' % name)
            return 0
        if not (tok.kind == PUNCT and tok.canon == ")"):
            self.error(tok, 'missing \')\' after "%s"' % name)
        if self.clang_tables is not None:
            return self.clang_answer(kind, attr, scope)
        if scope is not None and scope not in ("gnu", "__gnu__"):
            return 0                                    # (Clang: clang::... and others are not C attributes here)
        if scope is not None:
            kind = "attribute"                          # gnu::x: the GNU attribute x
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

    def clang_answer(self, kind, name, scope):
        """Clang's value of a feature-like built-in macro (clang_predefined.py: Clang's answers, spec §12.19)."""
        tables = self.clang_tables["has"]
        if kind == "identifier":
            return 0 if name in tables["keyword"] else 1
        if kind in ("arch", "vendor", "os", "environment"):
            from .clang_predefined_rules import is_target
            triple = self.clang_triple
            if kind in ("environment", "vendor"):
                # (the triple the analysis stands for, when the profile's tables are its own: arm-linux-musleabihf
                # reads builtin:arm-hf's gnueabihf tables, but its environment is musleabihf; audit9 Y.  The vendor of
                # x86_64-pc-linux-gnu is pc; audit9 Ze)
                from ..targets import clang_target, triple_arch
                actual = clang_target()
                if triple_arch(actual) == triple_arch(triple):
                    triple = actual
            return 1 if is_target(triple, tables["target"], kind, name) else 0
        if kind in ("variant", "module"):
            return 0
        key = name if scope is None else scope + "::" + name
        return tables.get(kind, {}).get(key, 0)

    def clang_has_warning(self, name, t):
        """``__has_warning("-Wname")`` (Clang): 1 if Clang knows the warning option.  The operand is one string literal
        in pieces, not macro-expanded (EvaluateFeatureLikeBuiltinMacro, FinishLexStringLiteral; spec 12.22.18)."""
        tok = self.get_nonpad()
        if not (tok.kind == PUNCT and tok.canon == "("):
            self.error(self._eol() if tok.kind == EOF else tok, "missing '(' after '%s'" % name)
            return 0
        self.prevent_expansion += 1
        try:
            tok = first = self.get_nonpad()
            if tok.kind == EOF:
                self.error(self._eol(), "unterminated function-like macro invocation")
                return 0
            if tok.kind == PUNCT and tok.canon in ("(", ")", ","):
                self.error(tok, {"(": "nested parentheses not permitted in '%s'" % name,
                                 ")": "too few arguments provided to function-like macro invocation",
                                 ",": "too many arguments provided to function-like macro invocation"}[tok.canon])
                return 0
            pieces = []
            while tok.kind == STRING and tok.text.startswith('"'):
                pieces.append(tok)
                tok = self.get_nonpad()
        finally:
            self.prevent_expansion -= 1
        if not pieces:
            self.error(first, "expected string literal in '%s'" % name)
            return 0
        if not all([self._clang_literal(piece) for piece in pieces]):
            return 0
        text = "".join(self._interpret(piece) for piece in pieces)
        if len(text) < 3 or not text.startswith("-W"):
            self.warn(first, '__has_warning expected option name (e.g. "-Wundef")', "pedwarn")
        if tok.kind == EOF:
            self.error(self._eol(), "unterminated function-like macro invocation")
        elif tok.kind == PUNCT and tok.canon == ",":
            self.error(tok, "too many arguments provided to function-like macro invocation")
        elif not (tok.kind == PUNCT and tok.canon == ")"):
            after = "'%s'" % tok.text
            if tok.kind == NUMBER:
                after = "<numeric_constant>"
            elif tok.kind in (STRING, CHAR):
                prefix = {"L": "wide_", "u": "utf16_", "U": "utf32_", "u8": "utf8_"}.get(
                    re.split("[\"']", tok.text)[0], "")
                after = "<%s%s>" % (prefix, "string_literal" if tok.kind == STRING else "char_constant")
            self.error(tok, "missing ')' after " + after)
        return 1 if text in self.clang_tables["has"]["warning"] else 0

    def _call_had_space(self, expansion):
        """Clang: the first token of a macro expansion has white space before it if the macro name had (read
        from the physical line where the name stands)."""
        ref, line, col = expansion.call_ref, expansion.call_line, expansion.call_col
        path = getattr(ref, "path", None)
        if not path or path.startswith("<") or not col:
            return False
        if col <= 1:
            return True
        self._display_col(path, line, 2)            # (fills ``phys_lines``)
        lines = self.phys_lines.get(path) or []
        if not 0 < line <= len(lines):
            return False
        text = lines[line - 1]
        return col - 2 < len(text) and text[col - 2] in " 	"

    def glue_header(self):
        """The header name of `#include <` made by macro expansion.  GCC (glue_header_name): a space before a
        token with white space before it.  Clang -pedantic-errors (pedantic="clang", the strict analysis;
        Preprocessor::ConcatenateIncludeName): also the first token of a macro expansion takes the white space
        before the macro name, and the space before the closing `>` stays (`#include LT NAME GT` names
        `' stddef.h '`)."""
        parts = []
        space = False
        while True:
            tok = self.get_token()
            if tok.kind == PADDING:
                if self.clang and tok.src is not None and tok.src.flags & PREV_WHITE:
                    space = True
                continue
            if tok.kind == PUNCT and tok.canon == ">":
                if self.clang and (space or tok.flags & PREV_WHITE):
                    parts.append(" ")
                break
            if tok.kind == EOF:
                self.error(tok, "missing terminating > character")
                break
            if tok.flags & PREV_WHITE or space:
                parts.append(" ")       # glue_header: a space where the token had white space before
            space = False
            parts.append(tok.text)
        return "".join(parts)

    # -- directives ----------------------------------------------------------------------------------------------
    def handle_directive(self):
        b = self.buf
        toks = b.cur
        b.pos = len(toks)
        saved_args, saved_prevent = self.parsing_args, self.prevent_expansion
        if saved_args:
            if self.pedantic:
                # (Clang -pedantic-errors: at the directive's name, or the end of the line of a null directive)
                at = toks[0] if not self.clang else toks[1] if len(toks) > 1 else self._eol()
                self.warn(at, "embedding a directive within macro arguments is not portable", "pedwarn")
            self.parsing_args = 0
            self.prevent_expansion = 0
        elif self.discard:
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
                if self.pedantic and d in _EXTENSION_DIRECTIVES:
                    self.warn(nt, "#%s is a GCC extension" % d, "pedwarn")
                elif d in ("assert", "unassert", "import"):
                    self.warn(nt, "#%s is a deprecated GCC extension" % d)
                getattr(self, "do_" + d)(b, toks)
            elif nt.kind == NUMBER:
                self.mi_valid = False
                self.do_linemarker(b, toks)
            else:
                self._c23_conditional(b, nt)
                self.error(nt, "invalid preprocessing directive #%s" % nt.text)
        finally:
            self.in_directive = False
            self.ctx = saved_ctx
            self.parsing_args, self.prevent_expansion = saved_args, saved_prevent
            if b.xs is not None:
                self.extras_line(b, b.cur_index)

    def start_directive(self, toks):
        self.in_directive = True
        self.dtoks = toks
        self.dpos = 0
        self.ctx = []
        self.dir_eol = self._eol()

    def _eol(self):
        """Where cpplib puts the end of the current directive: the newline that ends its logical line."""
        b = self.buf
        if b is None or b.cur_index < 0:
            return Token("", EOF, None, 0, 0)
        lx = b.lx
        return Token("", EOF, b.ref, lx.pends[b.cur_index], lx.ecols[b.cur_index])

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
        frame.col = toks[1].col if len(toks) > 1 else toks[0].col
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
            self.error(self._eol(), "no macro name given in #%s directive" % directive)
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
        eof = self.dir_eol          # GNU cpp reports a missing operand at the end of the line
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
                if t.kind == PUNCT and t.canon == "#":
                    out.append(self.test_assertion(t))
                    continue
                out.append(t)
        finally:
            self.end_directive()
        types = self.profile.types
        if self.pedantic:
            types = dict(types, pedantic_long_long=not self.std.c99, pedantic_binary=not self.std.c2x)
        if self.clang:
            types = dict(types, clang=True)

        def warn(msg, tok=None, severity="pedwarn", at=None):
            place = tok if tok is not None else toks[0]
            if self.clang and at is not None and isinstance(place, Token) and place.ref is not None:
                place = (place.ref, place.line, place.col + at)       # (Clang: at the escape's backslash)
            if severity == "gcc-pedwarn":
                # (Clang -pedantic-errors, the strict analysis: a warning, e.g. an overflow in #if)
                severity = "warning" if self.clang else "pedwarn"
            if severity == "clang-only-error":       # (GCC says nothing: its multi-character warning comes apart)
                if self.clang:
                    self.error(place, msg)
                return
            if severity == "clang-error":
                if self.clang:
                    self.error(place, msg)
                    return
                severity = "warning"
            if severity == "clang-pedantic":        # (only Clang -pedantic reports it)
                if not self.clang:
                    return
                severity = "pedwarn"
            self.warn(place, msg, severity)

        def soft(msg, tok):
            self.error(tok, msg)
        try:
            v, _ = _expr.evaluate(out, types, warn, directive, eof, soft)
        except _expr.ExprError as error:
            clang_at = error.clang_at
            if clang_at is not None and clang_at.text in _CLANG_ONLY and self.clang_tables is None:
                clang_at = None         # (`__has_feature(x)` in GNU mode: only GCC rejects it, at GCC's place)
            self.error(error.token if error.token is not None else eof, error.message, clang_at=clang_at)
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
                # (Clang: "macro name must be an identifier" at that token)
                self.error(self.here(), 'operator "defined" requires an identifier',
                           clang_at=tok if tok.kind != EOF else None)
                value = 0
            else:
                m = self.macros.get(tok.text)
                value = 1 if m is not None else 0
                if m is not None:
                    m.used = True
                if paren:
                    close = self.get_nonpad()
                    if not (close.kind == PUNCT and close.canon == ")"):
                        self.error(self.here(), 'missing \')\' after "defined"')
                        value = 0
                if t.expansion and self.pedantic:
                    # `defined` made by macro expansion: GCC -pedantic warns (-Wexpansion-to-defined, a pedwarn)
                    # wherever it reads it from a macro; Clang -pedantic only for a function-like macro's
                    # replacement list (ext_pp_defined_in_function_type_macro; an object-like one is a plain warning)
                    if not self.clang:
                        self.warn(self.here(), 'this use of "defined" may not be portable', "pedwarn")
                    else:
                        inner = t.expansion[-1]
                        made = self.macros.get(inner.macro) if not inner.from_arg else None
                        place = self.clang_place(t)
                        if made is not None and made.params is not None and place is not None:
                            self.warn(self._clang_ref(t), "macro expansion producing 'defined' has undefined "
                                      "behavior", "pedwarn")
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
            self.error((b.ref, frame.line, 0), "the conditional began here")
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
            self.error((b.ref, frame.line, 0), "the conditional began here")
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

    def _c23_conditional(self, b, nt):
        """Clang -pedantic-errors (the strict mode, spec §12.1.3): `#elifdef` / `#elifndef` are C23 directives Clang
        knows in C17 too, with the extension pedwarn at the directive's name, in a group read or skipped (at any
        depth).  GCC 11 (GNU mode) does not know them: an invalid directive where read, nothing where skipped."""
        if self.clang and self.pedantic and nt.kind == IDENT and nt.text in ("elifdef", "elifndef") and b.ref.sysp <= 0:
            self.warn(nt, "use of a '#%s' directive is a C23 extension" % nt.text, "pedwarn")

    def skipped_directive(self, b, idx):
        """A directive line inside a skipped group: only conditionals matter."""
        raw = b.lx.lines[idx]
        if b.xs is not None and b.xi < len(b.xs):
            # Clang's comment diagnostics after the name of the directive that ends the skipping (#elif / #else /
            # #endif of the outermost skipped conditional) are given, the others dropped
            ends = len(raw) >= 2 and raw[1][0] == IDENT and raw[1][1] in ("elif", "else", "endif", "elifdef",
                                                                          "elifndef") \
                and b.ifs and not b.ifs[-1].was_skipping
            if not ends:
                self.extras_line(b, idx, drop=True)
            else:
                try:
                    self._skipped_directive(b, idx, raw)
                finally:
                    self.extras_line(b, idx)
                return
        self._skipped_directive(b, idx, raw)

    def _skipped_directive(self, b, idx, raw):
        if len(raw) >= 2 and raw[1][0] == IDENT and raw[1][1] in ("elifdef", "elifndef"):
            self._c23_conditional(b, Token(raw[1][1], raw[1][0], b.ref, raw[1][2], raw[1][3], raw[1][4]))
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
                            self.warn(rest[i], "ISO C does not permit named variadic macros", "pedwarn",
                                      pedantic=True)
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
                        if not self.std.c99:
                            self.warn(t, "anonymous variadic macros were introduced in C99", "pedwarn",
                                      pedantic=True)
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
        extra = []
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
                if self.stringifies_va_opt(variadic, t):
                    # `#__VA_OPT__(…)`: Clang (the strict analysis) stringifies the __VA_OPT__ group (C23)
                    h = body.pop()
                    n = t.copy(flags=(t.flags & ~PREV_WHITE) | STRINGIFY | (h.flags & PREV_WHITE))
                    body.append(n)
                    following_paste = False
                    continue
                # (GCC: at the end of the parameter list; Clang: at the token after the `#` - both reject: the
                # analysis reports Clang's place, spec §3.  `#__VA_OPT__` GCC 11 alone rejects: GCC's place)
                vaopt = variadic and t.kind == IDENT and t.text == "__VA_OPT__"
                self.error(where, "'#' is not followed by a macro parameter", clang_at=None if vaopt else t)
                return None
            if t.kind == IDENT and t.text == "__VA_ARGS__" and not variadic:
                self.warn(t, "__VA_ARGS__ can only appear in the expansion of a C99 variadic macro", "pedwarn")
            if t.kind == IDENT and t.text == "__VA_OPT__":
                if self.pedantic and not self.std.va_opt and not self.clang:     # (Clang takes it in C17)
                    self.warn(t, "__VA_OPT__ is not available until C++20", "pedwarn")
                elif not variadic:
                    self.warn(t, "__VA_OPT__ can only appear in the expansion of a C++20 variadic macro", "pedwarn")
            if c == "##":
                if not body:
                    self.error(where, "'##' cannot appear at either end of a macro expansion")
                    return None
                if following_paste:
                    extra.append(t.copy())    # consecutive ##: GCC moves it to the end, out of the expansion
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
        if extra:
            m.extra = tuple(extra)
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
        if [(x.text, x.flags & PREV_WHITE) for x in a.extra] != [(x.text, x.flags & PREV_WHITE) for x in b.extra]:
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
                # GCC: at the directive's line, no column (Clang: at the macro name)
                place = (m.ref, m.line, m.col) if self.clang and m.ref is not None else \
                    (at.ref, at.line, 0) if isinstance(at, Token) else at
                self.warn(place, '"%s" redefined' % m.name, "pedwarn")
            old.redefined_at = (m.file, m.line)
        self.macros[m.name] = m
        self.history.append(m)

    def do_undef(self, b, toks):
        t = self._name_operand(toks, "undef")
        if t is None:
            return
        m = self.macros.get(t.text)
        if self.clang and self.pedantic and b.ref.sysp <= 0 and (t.text in _CLANG_BUILTIN_MACROS or (
                m is not None and (m.builtin is not None or (t.text.startswith("__STDC")
                                                             and m.ref is self.builtin_ref)))):
            # Clang -pedantic-errors (ext_pp_undef_builtin_macro, isLanguageDefinedBuiltin): its built-in macros
            # and the predefined __STDC* ones, at the name; GCC only warns for some
            self.warn(t, "undefining builtin macro", "pedwarn")
        if m is not None:
            if m.builtin is not None or m.name in ("__STDC__", "__STDC_VERSION__", "__STDC_HOSTED__"):
                # built-in macros: at the directive's line (no column); the others at the name
                self.warn((t.ref, t.line, 0) if m.builtin is not None else t, 'undefining "%s"' % m.name)
            m.undef_at = (b.ref.path, t.line)
            del self.macros[t.text]

    # --- include ---
    def do_include(self, b, toks, kind="include"):
        if kind == "include_next" and len(self.buffers) <= 1:
            self.warn(toks[1], "#include_next in primary source file")
            kind = "include"
        rest = toks[2:]
        if not rest:
            self.error(self._eol(), '#%s expects "FILENAME" or <FILENAME>' % toks[1].text)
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
            angled = True
            if close < 0:
                # cpplib glues the tokens up to the end of the line and still looks for that file
                self.error(self._eol(), "missing terminating > character")
                parts = []
                for t in rest[1:]:
                    if parts and t.flags & PREV_WHITE:
                        parts.append(" ")
                    parts.append(t.spelling)
                fname = "".join(parts)
            else:
                fname = lx.text[first.off + 1:close]
                extra = [t for t in rest[1:] if t.off > close]
        else:
            exp = self.expand_rest(rest)
            if exp and exp[0].kind == STRING and exp[0].text.startswith('"'):
                fname = exp[0].text[1:-1]
                extra = exp[1:]
            elif exp and exp[0].kind == PUNCT and exp[0].canon == "<":
                # GCC: a space before a token with white space before it.  Clang (pedantic="clang", the strict
                # analysis; ConcatenateIncludeName): the first token of a macro expansion takes the white space
                # before the macro name, and a space before the closing `>` stays (`' stddef.h '`)
                parts = []
                k = 1
                space = False
                while k < len(exp) and not (exp[k].kind == PUNCT and exp[k].canon == ">"):
                    t = exp[k]
                    k += 1
                    if t.kind == PADDING:
                        if self.clang and t.src is not None and t.src.flags & PREV_WHITE:
                            space = True
                        continue
                    if self.clang and not space and t.expansion and k >= 2 and (
                            not exp[k - 2].expansion or exp[k - 2].expansion[0] is not t.expansion[0]) \
                            and t.expansion[0].call_ref is not None:
                        space = self._call_had_space(t.expansion[0])
                    if t.flags & PREV_WHITE or space:
                        parts.append(" ")
                    space = False
                    parts.append(t.text)
                if self.clang and k < len(exp) and (space or exp[k].flags & PREV_WHITE or (
                        exp[k].expansion and exp[k].expansion[0] is not (exp[k - 1].expansion or (None,))[0]
                        and self._call_had_space(exp[k].expansion[0]))):
                    parts.append(" ")
                fname = "".join(parts)
                angled = True
                if k >= len(exp):
                    self.error(self._eol(), "missing terminating > character")
                else:
                    extra = exp[k + 1:]
            else:
                if not exp:
                    at = self._eol()
                elif exp[0].expansion:
                    e = exp[0].expansion[0]
                    at = (e.call_ref, e.call_line, e.call_col)
                else:
                    at = exp[0]
                self.error(at, '#%s expects "FILENAME" or <FILENAME>' % toks[1].text)
                return
        if extra:
            self.warn(extra[0], "extra tokens at end of #%s directive" % toks[1].text, "pedwarn")
        if not fname:
            self.error(toks[1], "empty filename in #%s" % toks[1].text)
            return
        if len(self.buffers) >= MAX_INCLUDE_DEPTH:
            self.error(self._eol(), "#include nested depth %d exceeds maximum of %d (use -fmax-include-depth=DEPTH "
                                    "to increase the maximum)" % (len(self.buffers), MAX_INCLUDE_DEPTH))
            return
        if b.xs is not None:
            self.extras_line(b, b.cur_index)       # (Clang lexes the whole line before it looks for the file)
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
        if b.marker_sysp is not None:
            sysp = max(sysp, b.marker_sysp) if d is not None else b.marker_sysp
        st = self.file_state.get(key)
        if kind == "import":
            # GCC marks the file once-only: a later #include of it is skipped too
            st = self.file_state.setdefault(key, {"once": False})
            if st.get("imported") or st.get("once") or self._once_copy(native, key):
                self.includes.append(Include(b.ref.path, line, spelling, native, angled, True, kind, toks[0].col,
                                             bool(sysp), fname))
                return
            st["imported"] = True
            st["once"] = True
            st["host"] = native
            st = None
        skip = False
        if (st is not None and st.get("once")) or self._once_copy(native, key):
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
        self.lexer_diags(nb, 0)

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
        self.do_include(b, toks, "import")

    # --- line ---
    def do_line(self, b, toks):
        exp = self.expand_rest(toks[2:])
        if not exp:
            self.error(self._eol(), "unexpected end of file after #line")
            return
        if exp[0].kind != NUMBER or not exp[0].text.isdigit():
            t = exp[0]
            self.error(t, '"%s" after #line is not a positive integer' % t.text)
            return
        n = int(exp[0].text)
        wrapped = n > 0xFFFFFFFF
        n &= 0xFFFFFFFF
        cap = 2147483647 if self.std.c99 else 32767
        if wrapped or (self.pedantic and (n == 0 or n > cap)):
            self.warn(exp[0], "line number out of range", "pedwarn")
        ref = b.ref
        presumed = None
        if len(exp) > 1:
            s = exp[1]
            if s.kind != STRING or not s.text.startswith('"'):
                self.error(s, 'invalid filename "%s"' % s.text)
                return
            if self.clang and not self._clang_literal(s):
                return
            presumed = self._interpret(s)
            if len(exp) > 2:
                self.warn(exp[2], "extra tokens at end of #line directive", "pedwarn")
        if presumed is not None:
            ref.presumed = presumed
        end = self._directive_end_line(b, toks)
        ref.delta = n - (end + 1)
        self.printer.rename(ref, end + 1)

    def do_linemarker(self, b, toks):
        """`# N "file" flags` (spec §12.21.3): as GNU cpp 11 (do_linemarker / read_flag) in GNU mode, as Clang 18
        (HandleDigitDirective / ReadLineMarkerFlags) in the strict analysis."""
        if self.clang:
            return self._linemarker_clang(b, toks)
        exp = toks[1:]
        if self.pedantic and b.ref.sysp <= 0 and not getattr(self, "preprocessed_input", False):
            self.warn(exp[0], "style of line directive is a GNU extension", "pedwarn")
        if not exp[0].text.isdigit():
            # (Clang rejects it too, at the first character that is no digit: its place is the analysis's, spec §3)
            bad = next((i for i, c in enumerate(exp[0].text) if c != "'" and not (c.isdigit() and c.isascii())), 0)
            at = Token(exp[0].text[bad:], exp[0].kind, exp[0].ref, exp[0].line, exp[0].col + bad)
            self.error(exp[0], '"%s" after # is not a positive integer' % exp[0].text, clang_at=at)
            return
        n = int(exp[0].text) & 0xFFFFFFFF          # (strtolinenum wraps; do_linemarker does not warn)
        ref = b.ref
        # the file name: one macro-expanded token (cpp_get_token); the flags: the raw tokens after it (read_flag)
        self.start_directive(toks[2:])
        try:
            s = self.get_nonpad()
            raw = toks[2 + min(self.dpos, len(toks) - 2):] if s.kind != EOF else []
        finally:
            self.end_directive()
        reason = None
        new_file, new_sysp = ref.presumed, ref.sysp
        if s.kind == STRING and s.text.startswith('"'):
            new_file = self._interpret(s)
            new_sysp = 0
            flags = iter(raw)

            def read_flag(last):
                t = next(flags, None)
                if t is None:
                    return 0
                if t.kind == NUMBER and len(t.text) == 1 and t.text.isdigit():
                    f = int(t.text)
                    if last < f <= 4 and (f != 4 or last == 3) and (f != 2 or last == 0):
                        return f
                self.error(t, 'invalid flag "%s" in line directive' % t.text)
                return 0
            flag = read_flag(0)
            if flag == 1:
                reason = "enter"
                flag = read_flag(1)
            elif flag == 2:
                reason = "leave"
                flag = read_flag(2)
            if flag == 3:
                new_sysp = 1
                flag = read_flag(3)
                if flag == 4:
                    new_sysp = 2
            rest = next(flags, None)
            if rest is not None:
                self.warn(rest, "extra tokens at end of ## directive", "pedwarn")
        elif s.kind != EOF:
            self.error(s, '"%s" is not a valid filename' % s.text)
            return
        end = self._directive_end_line(b, toks)
        if reason == "leave":
            # GNU cpp leaves the line map the last `1` or #include entered, if the name is that of the map it was
            # entered from ("" names it); otherwise the marker is ignored
            top = self.lm_frames[-1] if self.lm_frames else None
            if top is None or (new_file and new_file != top.presumed):
                self.warn(self._eol(), 'file "%s" linemarker ignored due to incorrect nesting' % new_file)
                # (do_linemarker set buffer->sysp before it looked: a later #include of this file takes it)
                b.marker_sysp = new_sysp if new_sysp != ref.sysp else None
                return
            self.lm_frames.pop()
            if not new_file:
                new_file = top.presumed
        elif reason == "enter":
            self.lm_frames.append(_Frame("fake", b, ref.presumed, ref.sysp, end + ref.delta, None))
        ref.presumed, ref.sysp = new_file, new_sysp
        b.marker_sysp = None
        ref.delta = n - (end + 1)
        self.printer.print_line(ref.presumed, end + 1 + ref.delta, {"enter": " 1", "leave": " 2"}.get(reason, ""),
                                max(ref.sysp, 0))

    def _clang_line_value(self, t, message, gnu=False):
        """Clang's GetLineValue: the value of a digit sequence, or None after its error."""
        if t.kind != NUMBER:
            self.error(t if t.kind != EOF else self._eol(), message)
            return None
        value = 0
        for i, c in enumerate(t.text):
            if c == "'":
                continue
            if not c.isdigit() or not c.isascii():
                at = (t.ref, t.line, t.col + i) if not t.expansion else t
                self.error(at, "%s directive requires a simple digit sequence" % ("GNU line marker" if gnu else
                                                                                  "#line"))
                return None
            nxt = (value * 10 + int(c)) & 0xFFFFFFFF
            if nxt < value:
                self.error(t, message)
                return None
            value = nxt
        return value

    def _linemarker_clang(self, b, toks):
        """Clang's HandleDigitDirective (the strict analysis): the line number and the file name, macro-expanded
        flags 1 (enter: a frame of this file's line table), 2 (leave: only a frame this file entered — "cannot pop
        empty include stack"), 3, 4 in that order, and the GNU-extension pedwarn last, once they are valid; a marker
        with an error is not applied."""
        ref = b.ref
        n = self._clang_line_value(toks[1], "line marker directive requires a positive integer argument", True)
        if n is None:
            return
        self.start_directive(toks[2:])
        try:
            s = self.get_nonpad()
            entry = leave = False
            new_file, new_sysp = None, ref.sysp
            if s.kind == EOF:
                pass
            elif s.kind != STRING or not s.text.startswith('"'):
                self.error(self._at_clang(s), "invalid filename for line marker directive")
                return
            else:
                from ..lexer import literal_problems
                for offset, message, pedantic in literal_problems(s.text):
                    at = self._char_at(s, offset)
                    if pedantic:
                        self.warn(at, message, "pedwarn")
                    else:
                        self.error(at, message)
                        return
                new_file = self._interpret(s)
                new_sysp = 0
                t = self.get_nonpad()
                if t.kind != EOF:
                    value = self._clang_line_value(t, "invalid flag line marker directive")
                    if value is None:
                        return
                    if value == 1:
                        entry = True
                        t = self.get_nonpad()
                    elif value == 2:
                        if not b.clang_marks:
                            self.error(self._at_clang(t), "invalid line marker flag '2': cannot pop empty include stack")
                            return
                        leave = True
                        t = self.get_nonpad()
                    if t.kind != EOF:
                        value = self._clang_line_value(t, "invalid flag line marker directive")
                        if value is None:
                            return
                        if value != 3:
                            self.error(self._at_clang(t), "invalid flag line marker directive")
                            return
                        new_sysp = 1
                        t = self.get_nonpad()
                        if t.kind != EOF:
                            value = self._clang_line_value(t, "invalid flag line marker directive")
                            if value is None:
                                return
                            if value != 4:
                                self.error(self._at_clang(t), "invalid flag line marker directive")
                                return
                            new_sysp = 2
                            t = self.get_nonpad()
                            if t.kind != EOF:
                                self.error(self._at_clang(t), "invalid flag line marker directive")
                                return
        finally:
            self.end_directive()
        if b.ref.sysp <= 0 and not getattr(self, "preprocessed_input", False):
            self.warn(self._at_clang(s) if s.kind != EOF else self._eol(), "this style of line directive is a GNU extension",
                      "pedwarn")
        end = self._directive_end_line(b, toks)
        if entry:
            b.clang_marks.append(ref.presumed)
        elif leave:
            parent = b.clang_marks.pop()
            if not new_file:
                new_file = parent              # (exiting to "": the name of the file the entry was made in)
        if new_file is not None:
            ref.presumed = new_file
        ref.sysp = new_sysp
        ref.delta = n - (end + 1)
        self.printer.print_line(ref.presumed, end + 1 + ref.delta, " 1" if entry else " 2" if leave else "",
                                max(ref.sysp, 0))

    def _at_clang(self, t):
        """Where Clang reports a diagnostic at token ``t``: a token of a macro expansion at the invocation."""
        return self._clang_ref(t) if t.expansion else t

    def _char_at(self, t, offset):
        """The place of character ``offset`` of token ``t`` as Clang reports it (a macro's token: the invocation)."""
        if t.expansion:
            return self._clang_ref(t)
        if offset and t.off >= 0:
            moved = token_char_place(t, offset)
            if moved is not None:
                return (t.ref, moved[0], moved[1])
        return (t.ref, t.line, t.col + offset)

    _ESC = {"n": "\n", "t": "\t", "v": "\v", "b": "\b", "r": "\r", "f": "\f", "a": "\a", "\\": "\\", "?": "?",
            "'": "'", '"': '"', "e": "\x1b", "E": "\x1b"}

    def _interpret(self, s):
        """The file name of a #line / line marker string: C escapes interpreted (cpp_interpret_string)."""
        body = s.text[1:-1]
        if "\\" not in body:
            return body
        out = []
        i, n = 0, len(body)
        while i < n:
            c = body[i]
            if c != "\\" or i + 1 >= n:
                out.append(c)
                i += 1
                continue
            c = body[i + 1]
            if c in "01234567":
                j = i + 1
                while j < n and j < i + 4 and body[j] in "01234567":
                    j += 1
                out.append(chr(int(body[i + 1:j], 8) & 0xFF))
                i = j
            elif c == "x":
                j = i + 2
                while j < n and body[j] in "0123456789abcdefABCDEF":
                    j += 1
                out.append(chr(int(body[i + 2:j] or "0", 16) & 0xFF))
                i = j
            elif c in "uU" and re.match(r"[0-9a-fA-F]{%d}" % (4 if c == "u" else 8), body[i + 2:]):
                k = 4 if c == "u" else 8
                out.append(chr(int(body[i + 2:i + 2 + k], 16)))
                i += 2 + k
            else:
                if c not in self._ESC:
                    self.warn(s, "unknown escape sequence: '\\%s'" % c, "pedwarn")
                elif c in "eE":
                    self.warn(s, "non-ISO-standard escape sequence, '\\%s'" % c, "pedwarn", pedantic=True)
                out.append(self._ESC.get(c, c))
                i += 2
        return "".join(out)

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
        self.error(toks[1], msg)

    def do_warning(self, b, toks):
        msg = "#warning " + self._message(toks, 2)
        self.diagnostics.append(self._diag(toks[1], "warning", msg)[0])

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

    def _parse_assertion(self, kind, toks=None):
        """cpplib's parse_assertion: -> (predicate, answer or None, ok).  Reads with lex/get_token in the
        directive (no macro expansion); ``kind`` is "assert", "unassert" or "if"."""
        self.prevent_expansion += 1
        try:
            pred = self.get_nonpad()
            if pred.kind == EOF:
                self.error(self.here(), "assertion without predicate")
                return None, None, False
            if pred.kind != IDENT:
                self.error(pred, "predicate must be an identifier")
                return None, None, False
            paren = self.get_nonpad()
            if not (paren.kind == PUNCT and paren.canon == "("):
                if kind == "if":
                    if paren.kind != EOF or self.dpos > len(self.dtoks):
                        self.backup(paren)
                    return pred.text, None, True
                if kind == "unassert" and paren.kind == EOF:
                    return pred.text, None, True
                self.error(pred, "missing '(' after predicate")
                return None, None, False
            answer = []
            while True:
                t = self.get_nonpad()
                if t.kind == PUNCT and t.canon == ")":
                    break
                if t.kind == EOF:
                    self.error(self.here(), "missing ')' to complete answer")
                    return None, None, False
                answer.append((t.text, t.kind, bool(t.flags & PREV_WHITE) and bool(answer)))
            if not answer:
                self.error(pred, "predicate's answer is empty")
                return None, None, False
            return pred.text, tuple(answer), True
        finally:
            self.prevent_expansion -= 1

    def do_assert(self, b, toks):
        self.start_directive(toks[2:])
        try:
            pred, answer, ok = self._parse_assertion("assert")
            if not ok:
                return
            answers = self.assertions.setdefault(pred, [])
            if answer in answers:
                self.warn(self.here(), '"%s" re-asserted' % pred)
                return
            answers.append(answer)
            self._check_eol(toks[1].text)
        finally:
            self.end_directive()

    def do_unassert(self, b, toks):
        self.start_directive(toks[2:])
        try:
            pred, answer, ok = self._parse_assertion("unassert")
            if not ok:
                return
            if answer is None:
                self.assertions.pop(pred, None)
            else:
                answers = self.assertions.get(pred)
                if answers and answer in answers:
                    answers.remove(answer)
                self._check_eol(toks[1].text)
        finally:
            self.end_directive()

    def _check_eol(self, name):
        t = self.get_nonpad()
        if t.kind != EOF:
            self.warn(t, "extra tokens at end of #%s directive" % name, "pedwarn")

    def test_assertion(self, hash_tok):
        """``#pred`` / ``#pred(answer)`` in #if (cpplib's _cpp_test_assertion): a 0/1 number token."""
        if self.pedantic:
            self.warn(hash_tok, "assertions are a GCC extension", "pedwarn")
        else:
            self.warn(hash_tok, "assertions are a deprecated extension")
        pred, answer, ok = self._parse_assertion("if")
        value = 0
        if ok and pred in self.assertions and self.assertions[pred]:
            value = 1 if answer is None or answer in self.assertions[pred] else 0
        return Token(str(value), NUMBER, hash_tok.ref, hash_tok.line, hash_tok.col, 0, hash_tok.expansion)

    # --- pragma ---
    def do_pragma(self, b, toks):
        rest = toks[2:]
        line = toks[0].line
        self.run_pragma(rest, b.ref, line, b)

    def _clang_literal(self, s, at=None):
        """Clang's StringLiteralParser on a string the preprocessor reads (a #line file name, a pragma's string,
        spec §12.21.3): its errors in both modes, its extensions (an escape it does not know, a byte that is not
        UTF-8) in the strict analysis; ``at``: the place of every diagnostic (a _Pragma: the operator).  False after
        an error (Clang drops the directive)."""
        from ..lexer import literal_problems
        for offset, message, pedantic in literal_problems(s.text):
            place = at if at is not None else self._char_at(s, offset)
            if pedantic:
                if self.clang:
                    self.warn(place, message, "pedwarn")
            else:
                self.error(place, message)
                return False
        return True

    def _pragma_literals(self, rest, operator):
        """The string literal Clang's pragma handlers read with FinishLexStringLiteral: `#pragma message`,
        `#pragma GCC warning` / `error` (macro-expanded, after an optional `(`) and `#pragma GCC` / `clang
        diagnostic <severity>` (not expanded).  GNU mode too: clang reads the pragma in GCC's output."""
        name = rest[0].text if rest and rest[0].kind == IDENT else None
        sub = rest[1].text if len(rest) > 1 and rest[1].kind == IDENT else None
        if name == "message":
            toks, expand = rest[1:], True
        elif name == "GCC" and sub in ("warning", "error"):
            toks, expand = rest[2:], True
        elif name in ("GCC", "clang") and sub == "diagnostic" and len(rest) > 3 \
                and rest[2].text in ("warning", "error", "ignored", "fatal"):
            toks, expand = rest[3:], False
        else:
            return
        if expand and toks and toks[0].kind == PUNCT and toks[0].canon == "(":
            toks = toks[1:]
        if expand and not operator and any(t.kind == IDENT for t in toks):
            toks = self.expand_rest(toks)
        at = self._clang_ref(self._pragma_operator) if operator and self._pragma_operator is not None else None
        for t in toks:
            if t.kind != STRING or not t.text.startswith('"'):
                break
            if not self._clang_literal(t, at):
                return False
        return True

    _DIAGNOSTIC_SEVERITIES = ("error", "warning", "ignored", "fatal")

    def _diagnostic_pragma(self, rest, operator):
        """`#pragma GCC|clang diagnostic ...` as Clang's PragmaDiagnosticHandler reads it (spec 12.22.5): a missing
        string is an error in both modes; the other complaints (-Wunknown-pragmas, -Wunknown-warning-option) are
        warnings, errors with -pedantic-errors (they belong to -Wpedantic) — the strict analysis.  The
        message / literal errors of the strings come first (``_pragma_literals``)."""
        from ..clang_warning_groups import WARNING_GROUPS
        toks = rest[2:]
        at = self._clang_ref(self._pragma_operator) if operator and self._pragma_operator is not None else None
        eod = None

        def where(t):
            nonlocal eod
            if t is None:
                eod = eod or (self._eol() if not operator else None)
                t = eod
            return at if at is not None else t

        def complain(t, message):
            if self.clang:
                self.warn(where(t), message, "pedwarn")

        first = toks[0] if toks else None
        if first is None or first.kind != IDENT:
            complain(first, "pragma diagnostic expected 'error', 'warning', 'ignored', 'fatal', 'push', or 'pop'")
            return
        name = first.text
        if name in ("push", "pop"):
            after = toks[1] if len(toks) > 1 else None
            if name == "push":
                self._diag_push_depth = getattr(self, "_diag_push_depth", 0) + 1
            elif getattr(self, "_diag_push_depth", 0) == 0:
                complain(after, "pragma diagnostic pop could not pop, no matching push")
            else:
                self._diag_push_depth -= 1
            if after is not None:
                complain(after, "unexpected token in pragma diagnostic")
            return
        if name not in self._DIAGNOSTIC_SEVERITIES:
            complain(toks[1] if len(toks) > 1 else None,
                     "pragma diagnostic expected 'error', 'warning', 'ignored', 'fatal', 'push', or 'pop'")
            return
        strings = [t for t in toks[1:]]
        if not strings or strings[0].kind != STRING or not strings[0].text.startswith('"'):
            self.error(where(strings[0] if strings else None), "expected string literal in pragma diagnostic")
            return
        group_at = strings[0]
        value, index = "", 0
        while index < len(strings) and strings[index].kind == STRING and strings[index].text.startswith('"'):
            value += self._interpret(strings[index])
            index += 1
        if index < len(strings):
            complain(strings[index], "unexpected token in pragma diagnostic")
            return
        if len(value) < 3 or value[0] != "-" or value[1] not in "WR":
            complain(group_at, 'pragma diagnostic expected option name (e.g. "-Wundef")')
            return
        if value[1] == "W" and value[2:] not in WARNING_GROUPS:
            complain(group_at, f"unknown warning group '{value}', ignored")

    def run_pragma(self, rest, ref, line, b, operator=False):
        """Returns True when the pragma was handled internally (nothing printed)."""
        if self._pragma_literals(rest, operator) is not False and len(rest) > 1 and rest[1].kind == IDENT \
                and rest[1].text == "diagnostic" and rest[0].kind == IDENT and rest[0].text in ("GCC", "clang"):
            self._diagnostic_pragma(rest, operator)
        first = rest[0] if rest else None
        name = first.text if first is not None and first.kind == IDENT else None
        sub = rest[1].text if len(rest) > 1 and rest[1].kind == IDENT else None
        internal = name in _INTERNAL_PRAGMAS or (name == "GCC" and sub in _INTERNAL_GCC_PRAGMAS)
        if internal:
            # (from _Pragma the pragma's tokens are in a buffer of their own: column 1, no indentation)
            self.printer.do_line_change(ref.presumed, line + ref.delta, first.col if not operator else 1,
                                        max(ref.sysp, 0))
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
        self.start_directive(rest[1:])
        self.want_padding = True
        try:
            while True:
                t = self.get_token()
                if t.kind == EOF:
                    break
                if t.kind == PADDING:
                    p.padding(t)
                else:
                    p.token(t)
        finally:
            self.want_padding = False
            self.end_directive()
        p.in_pragma = False
        p.record = True
        p.maybe_print_line(ref.presumed, line + 1 + ref.delta, ref.sysp)   # CPP_PRAGMA_EOL is on the next line

    def pragma_once(self, rest, ref, line, b):
        if b is not None and not b.is_include:
            self.warn(rest[0], "#pragma once in main file")
        if b is not None:
            self.file_state.setdefault(b.key, {"once": False}).update(once=True, host=b.host)

    def _once_copy(self, native, key):
        """GNU cpp (should_stack_file): another file marked once-only (#pragma once, #import) of the same size and
        modification time (seconds) and the same contents counts as the same file — a copy or a hard link is not
        read again.  Clang (the strict analysis) keeps a file apart by its path (audit7: spec §3)."""
        if self.clang:
            return False
        onces = [s["host"] for k, s in self.file_state.items() if k != key and s.get("once") and s.get("host")]
        if not onces:
            return False
        try:
            mine = os.stat(native)
        except OSError:
            return False
        self.stamps[native] = (int(mine.st_mtime), mine.st_size)
        content = None
        for host in onces:
            try:
                other = os.stat(host)
            except OSError:
                continue
            self.stamps[host] = (int(other.st_mtime), other.st_size)
            if other.st_size != mine.st_size or int(other.st_mtime) != int(mine.st_mtime):
                continue
            try:
                if content is None:
                    with open(native, "rb") as f:
                        content = f.read()
                with open(host, "rb") as f:
                    if f.read() == content:
                        return True
            except OSError:
                continue
        return False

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
        """cpplib's get__Pragma_string + check_eol for push_macro / pop_macro: ``( "name" )``; the error
        points at the last token read (the one before the end of the line when the line ended)."""
        k = 1
        n = len(rest)
        string = None
        bad = None
        for want in ("(", "s", ")"):
            if k >= n:
                bad = rest[k - 1]
                break
            t = rest[k]
            ok = (t.kind == STRING) if want == "s" else (t.kind == PUNCT and t.canon == want)
            if not ok:
                bad = t
                k += 1
                break
            if want == "s":
                string = t
            k += 1
        if k < n:
            self.warn(rest[k], "extra tokens at end of #pragma directive", "pedwarn")
        if bad is not None:
            self.error(bad, "invalid #pragma %s directive" % rest[0].text)
            return None
        return string.text[string.text.index('"') + 1:-1]

    def pragma_gcc_poison(self, rest, ref, line, b):
        for t in rest[2:]:
            if t.kind != IDENT:
                self.error(t, "invalid #pragma GCC poison directive")
                return
            if t.text in self.poisoned:
                continue
            if t.text in self.macros:
                self.warn(t, 'poisoning existing macro "%s"' % t.text)
            self.macros.pop(t.text, None)
            self.poisoned.add(t.text)

    def pragma_gcc_system_header(self, rest, ref, line, b):
        if b is None or not b.is_include:
            self.warn(rest[1], "#pragma system_header ignored outside include file")
            return
        ref.sysp = 1
        b.marker_sysp = None
        self.printer.rename(ref, line + 1)

    def pragma_gcc_dependency(self, rest, ref, line, b):
        """``#pragma GCC dependency "file" [message]``: a missing file is fatal (GCC 11 then stops with
        ``cc1: fatal error: file: No such file or directory``); a newer one gives a warning."""
        if len(rest) < 3:
            self.error(rest[-1], '#pragma dependency expects "FILENAME" or <FILENAME>')
            return
        t = rest[2]
        tail = rest[3:]
        if t.kind == STRING and t.text.startswith('"'):
            fname, angled = t.text[1:-1], False
        elif t.kind == PUNCT and t.canon == "<":
            parts = []
            angled = True
            tail = []
            for k in range(3, len(rest)):
                if rest[k].kind == PUNCT and rest[k].canon == ">":
                    tail = rest[k + 1:]
                    break
                parts.append(rest[k].spelling)
            fname = "".join(parts)
        else:
            self.error(t, '#pragma dependency expects "FILENAME" or <FILENAME>')
            return
        found = self.find_header(fname, angled, "include", b)
        if found is None:
            self.error(t, "%s: No such file or directory" % fname, fatal=True)
            return
        try:
            newer = b is not None and os.path.getmtime(found[0]) > os.path.getmtime(b.host)
        except OSError:
            newer = False
        if newer:
            self.warn(t, "current file is older than %s" % fname)
            if tail:
                self.warn(t, self._message(tail, 0))

    def pragma_gcc_warning(self, rest, ref, line, b):
        msg = rest[2].text[1:-1] if len(rest) > 2 and rest[2].kind == STRING else ""
        self.warn(rest[2] if len(rest) > 2 else rest[1], msg)

    def pragma_gcc_error(self, rest, ref, line, b):
        msg = rest[2].text[1:-1] if len(rest) > 2 and rest[2].kind == STRING else ""
        # Clang reports it at `error` (PragmaDiagnosticHandler), from _Pragma at the `_Pragma` (its file place)
        operator = getattr(self, "_pragma_operator", None)
        self.error(rest[2] if len(rest) > 2 else rest[1], msg, clang_at=operator if operator is not None else rest[1])

    def pragma_in_argument(self, t):
        """A `_Pragma` met while a macro argument is pre-expanded, in the strict (Clang) analysis (audit9 D10):
        Clang's Handle_Pragma checks its syntax, then puts the tokens back (InMacroArgPreExpansion) — the pragma
        acts where the final rescan meets it, inside the expansion, not before it as GNU cpp does.  Returns 0 (the
        token stays in the argument's expansion) or 2 (its tokens, read through a macro, are read again)."""
        if t.flags & PRAGMA_LATER:
            return 0
        c = self.ctx[-1] if self.ctx else None
        if c is not None:
            ahead = [x for x in c.toks[c.pos:] if x.kind != PADDING][:3]
            if len(ahead) == 3 and ahead[0].kind == PUNCT and ahead[0].canon == "(" and ahead[1].kind == STRING \
                    and ahead[2].kind == PUNCT and ahead[2].canon == ")":
                return 0
        tok = self.get_nonpad()
        ok = tok.kind == PUNCT and tok.canon == "("
        s = self.get_nonpad() if ok else tok
        ok = ok and s.kind == STRING
        close = self.get_nonpad() if ok else s
        ok = ok and close.kind == PUNCT and close.canon == ")"
        if not ok:
            self.error(t, "_Pragma takes a parenthesized string literal")
            return 0
        self.ctx.append(_Ctx([t.copy(flags=t.flags | PRAGMA_LATER), tok, s, close], None))
        return 2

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
        # cpplib's destringize_and_run skips one character of prefix (two for L): u8"x" gives 8"x
        text = s.text
        body = re.sub(r'\\([\\"])', r"\1", text[1 + (text[0] == "L"):-1])
        ref, line = self._point(t)
        toks = []
        lexed = lex_string(body, self.lexopts)
        for kind, text, flags, start, _end in lexed:
            if kind == OTHER and text[:1] in "\"'":
                self.warn((ref, line, start + 1), "missing terminating %s character" % text[0], "pedwarn")
            nt = Token(text, kind, ref, line, t.col + start, flags, t.expansion)
            toks.append(nt)
        p = self.printer
        b = self.buf
        self._pragma_operator = t
        try:
            self.run_pragma(toks, ref, line, b, operator=True)
        finally:
            self._pragma_operator = None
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
        clang = self.clang_tables
        for name, on in self.profile.specials.items():
            if on and name in _HAS and clang is None:
                self.macros[name] = MacroDef(name, None, False, [], "<built-in>", 0, 0, bref, builtin=name)
        if clang is not None:
            # the strict analysis is Clang -pedantic-errors: Clang's predefined macros and built-in macros (§12.19)
            for name in tuple(n for n in _HAS if n != "__has_cpp_attribute") + tuple(_CLANG_ONLY):   # (C++ only)
                self.macros[name] = MacroDef(name, None, False, [], "<built-in>", 0, 0, bref, builtin=name)
            predefined = dict(clang["predefined"])
            delta = clang["std"].get(self.std.name, {})
            for name in delta.get("removed", ()):
                predefined.pop(name, None)
            predefined.update(delta.get("set", {}))
            # (the tables are of the profile's own triple: what the analysed triple's macros differ in, §12.22.15)
            predefined = dict(changed_macros(predefined.items(), self.profile.macro_changes))
            # (the macros of the header Clang includes on Linux, stdc-predef.h, come from the target's copy)
            for head, body in sorted(predefined.items()):
                self.define_text(head + " " + body, bref)
        else:
            for head, body in self.profile.predefined_for(self.std.name):
                self.define_text(head + " " + body, bref)
        for item in self.profile.assertions:
            pred, _, ans = item.partition("=")
            answer = tuple((text, kind, bool(flags & PREV_WHITE) and k > 0)
                           for k, (kind, text, flags, _s, _e) in enumerate(lex_string(ans, self.lexopts)))
            if pred and answer:
                self.assertions.setdefault(pred, []).append(answer)

    def define_text(self, text, ref):
        lx = lex_text("#define " + text + "\n", self.lexopts)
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
        if cfg.std_info is None:
            self.diagnostics.append(Diagnostic(
                "<command-line>", 0, 0, "warning", "-std=%s is not a C standard GCC 11 knows: using -std=%s"
                % (cfg.std, DEFAULT_STD), "<command-line>", 0))
        try:
            self.run_unit(main_host, main_spelled)
            text = p.text()
        except _Stop:
            text = "".join(p.chunks)         # what GNU cpp has printed when it stops (no final newline)
        files = list(self.files.values())
        return Result(p.tokens, text, p.offsets, self.history, self.conditionals, self.includes, self.diagnostics,
                      files, main_host, self.had_error, self.std.name, dict(self.probes), dict(self.probe_roots),
                      dict(self.stamps), dict(self.clock), dict(self.dir_probes))

    def _cmdline_file(self, f):
        """-include / -imacros: the file as given (relative: from the current folder, printed "./name" like
        GCC), else searched like #include "..." -> (host, spelled, dir)."""
        host = os.path.abspath(f)
        raw = _absolute_raw(f)         # (probed with its ``..``: the folder before one has to exist, spec §12.10)
        if self.probes.setdefault(raw, os.path.isfile(raw) and _dotdot_exists(raw)):
            if os.path.isabs(f):
                return host, self.spell(host), None
            rel = f.replace("\\", "/") if self.posix else f.replace("/", "\\")
            return host, ("./" if self.posix else ".\\") + rel, None
        found = self.find_header(f, False, "include", None)
        if found is None:
            if self.strict:
                raise PreprocessError("<command-line>", 0, 0, "%s: No such file or directory" % f)
            self.diagnostics.append(Diagnostic("<command-line>", 0, 0, "error", "%s: No such file or directory" % f,
                                               "<command-line>", 0, True))
            self.had_error = True
            raise _Stop()
        return found

    def run_unit(self, main_host, main_spelled):
        cfg = self.cfg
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
        self.pre_depth = 1
        # GCC (c_finish_options): -imacros after -D/-U, then stdc-predef.h, then the -include files
        for f in cfg.imacros:
            host, spelled, d = self._cmdline_file(f)
            sysp = d.sysp if d is not None else 0
            self.discard += 1
            nb = self.push_file(host, spelled, sysp, cref, 0, d, True)
            if nb is not None:
                p.print_line(spelled, 1, " 1", sysp)
                self.lexer_diags(nb, 0)
                self.scan_nooutput()
                p.print_line("<command-line>", 0, " 2")
            self.discard -= 1
        pre = []
        predef = None
        if self.profile.pre_include:
            found = self.find_header(self.profile.pre_include, True, "include", None)
            if found is not None:
                pre.append(found)
                predef = found
        for f in cfg.forced_includes:
            pre.append(self._cmdline_file(f))
        for item in pre:
            host, spelled, d = item
            sysp = d.sysp if d is not None else 0
            nb = self.push_file(host, spelled, sysp, cref, 0, d, True)
            if nb is None:
                continue
            # Clang 18's driver reads no stdc-predef.h (on Linux either): with Clang's macros (the strict analysis,
            # spec §12.19) the file is read as GCC reads it - the same files, the same graph - but the macros it
            # defines do not stay
            kept = dict(self.macros) if item is predef and self.clang_tables is not None else None
            p.print_line(spelled, 1, " 1", sysp)
            self.lexer_diags(nb, 0)
            self.scan()
            p.print_line("<command-line>", 0, " 2")
            if kept is not None:
                self.macros.clear()
                self.macros.update(kept)
        self.pre_depth = 0
        mb = self.push_file(main_host, main_spelled, 0, None, 0, None, False)
        self.main_ref = mb.ref
        p.print_line(main_spelled, 1)
        self.lexer_diags(mb, 0)
        self.scan()

    def scan_nooutput(self):
        """cpp_scan_nooutput (-imacros): directives run and line changes are printed, tokens are not and
        macros are not expanded outside directives."""
        self.prevent_expansion += 1
        try:
            get = self.get_token
            while get().kind != EOF:
                pass
        finally:
            self.prevent_expansion -= 1
        while self.ctx:
            self.pop_ctx()
        self.lookahead.clear()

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


def _comma_paste(m):
    """(the `,` token, the `##` token) of `, ## __VA_ARGS__` (or `, ## args` of a named variadic parameter) in the
    replacement list of the variadic macro ``m``, or None."""
    if not m.variadic or not m.params:
        return None
    toks = [t for t in m.body_tokens if t.kind != PADDING]
    for i in range(len(toks) - 2):
        a, b, c = toks[i], toks[i + 1], toks[i + 2]
        if a.kind == PUNCT and a.canon == "," and b.kind == PUNCT and b.canon == "##" \
                and c.kind == IDENT and c.text == m.params[-1]:
            return a, b
    return None


class _Extras(list):
    """The comment diagnostics of a file (and its text, for the diagnostic pragmas that decide them)."""
    raw = None


_PROMOTING = None


def _promoting_pragma(host):
    """The file has a `#pragma clang|GCC diagnostic error|fatal` (a warning of its comments may be an error)."""
    global _PROMOTING
    if _PROMOTING is None:
        import re
        _PROMOTING = re.compile(rb'^[ \t]*#[ \t]*pragma[ \t]+(?:clang|GCC)[ \t]+diagnostic[ \t]+(?:error|fatal)', re.M)
    try:
        with open(host, "rb") as stream:
            return _PROMOTING.search(stream.read()) is not None
    except OSError:
        return False


def _clang_lexical(host, trigraphs, main=False):
    """Clang -pedantic-errors diagnostics of a file's text that GCC does not give (clang_lex.py): a `//` comment
    continued on the next line by an escaped newline ("multi-line // comment") and invalid UTF-8 in a comment, in
    the order of the text as [(line, col, message, comment line, comment col)]; and for an included file without a
    newline at its end, (line, col, "no newline at end of file", None, None) last (-Wnewline-eof; for the main file
    the analysis checks it after the parse, where Clang reports it: spec §12.1)."""
    from .clang_lex import comment_diagnostics
    try:
        with open(host, "rb") as stream:
            raw = stream.read().decode("utf-8", "surrogateescape")
    except OSError:
        return []
    out = _Extras(comment_diagnostics(raw, trigraphs))
    out.raw = raw
    if not main and raw and not raw.endswith(("\n", "\r")):
        last = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if last[0].startswith("\ufeff"):
            last[0] = last[0][1:]
        out.append((len(last), len(last[-1]) + 1, "no newline at end of file", None, None))
    return out
