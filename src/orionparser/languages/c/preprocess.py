"""Choose and run the C preprocessor (spec §3).

Default: the built-in preprocessor ``orion-cpp`` (orionparser.languages.c.cpp) with the target profile
found by :mod:`orionparser.languages.c.targets`.  ``ORION_CPP`` selects another one: ``orion-cpp``,
``gnu-cpp`` (``cpp`` on PATH), ``wsl-gnu-cpp`` (GNU cpp inside WSL), ``clang-E`` or a command line.
An explicit choice that cannot be used is an error; nothing falls back to another preprocessor.
:func:`select_external_preprocessor` keeps the old search over the external ones (``ORION_CPP`` →
``gnu-cpp`` → ``wsl-gnu-cpp`` → ``clang-E``) for tools that need GNU cpp itself.
Probe results are cached per process.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re
import shlex
import shutil
import subprocess
import sys
from threading import Lock


ENVIRONMENT = "ORION_CPP"
BUILTIN = "orion-cpp"
NAMES = ("gnu-cpp", "wsl-gnu-cpp", "clang-E")

# `# 12 "file" 1 3` with the escaped file name of GNU cpp / clang.
_MARKER = re.compile(r'^(#[ \t]*\d+[ \t]+)"((?:[^"\\\r\n]|\\.)*)"', re.M)


class PreprocessorNotFound(ValueError):
    """No usable preprocessor; the message lists every candidate and why it was rejected."""


def escape_marker_path(path):
    return path.replace("\\", "\\\\").replace('"', '\\"')


def unescape_marker_path(text):
    return re.sub(r"\\(.)", r"\1", text)


@dataclass(frozen=True)
class Preprocessor:
    name: str
    version: str
    command: tuple[str, ...]
    wsl_mount: str | None = None  # e.g. "/mnt/" when the command runs inside WSL

    def info(self):
        return {"name": self.name, "version": self.version}

    # -- WSL path translation -------------------------------------------------
    def to_host(self, path):
        """Windows path → path seen by the preprocessor."""
        if self.wsl_mount is None:
            return str(path)
        windows = PureWindowsPath(Path(path).absolute())
        if len(windows.drive) == 2 and windows.drive[1] == ":":
            rest = "/".join(windows.parts[1:])
            return f"{self.wsl_mount}{windows.drive[0].lower()}/{rest}"
        return windows.as_posix()

    def from_host(self, path):
        """Path written by the preprocessor → Windows path (unchanged outside the mount)."""
        if self.wsl_mount is None:
            return path
        match = re.match(re.escape(self.wsl_mount) + r"([A-Za-z])(?:/(.*))?$", path, re.S)
        if not match:
            return path
        rest = (match[2] or "").replace("/", "\\")
        return f"{match[1].upper()}:\\{rest}"

    def restore_markers(self, text):
        if self.wsl_mount is None:
            return text

        def marker(match):
            original = unescape_marker_path(match[2])
            restored = self.from_host(original)
            if restored == original:
                return match[0]
            return f'{match[1]}"{escape_marker_path(restored)}"'

        return _MARKER.sub(marker, text)

    def restore_diagnostics(self, text):
        if self.wsl_mount is None:
            return text
        pattern = re.escape(self.wsl_mount) + r"[A-Za-z](?!\w)(?:/[^:\"'\r\n]*)?"
        return re.sub(pattern, lambda m: self.from_host(m[0]), text)

    # -- execution --------------------------------------------------------------
    def run(self, path, *, standard, dialect, include_dirs=(), defines=(), extra=(),
            system_include_dirs=(), undefines=(), forced_includes=(), quote_dirs=(), after_dirs=(), imacros=()):
        command = [*self.command, "-E", "-std=" + standard, "-pedantic-errors", "-x", dialect, *extra]
        for directory in quote_dirs:
            command.extend(["-iquote", self.to_host(directory)])
        command.extend("-I" + self.to_host(directory) for directory in include_dirs)
        for directory in system_include_dirs:
            command.extend(["-isystem", self.to_host(directory)])
        for directory in after_dirs:
            command.extend(["-idirafter", self.to_host(directory)])
        for header in imacros:
            command.extend(["-imacros", self.to_host(header)])
        # -U first: `-U__GNUC__ -D__GNUC__=4` replaces a built-in macro, which -D alone may not do
        # under -pedantic-errors ("redefined" is an error).
        command.extend("-U" + name for name in undefines)
        command.extend("-D" + definition for definition in defines)
        for header in forced_includes:
            command.extend(["-include", self.to_host(header)])
        command.append(self.to_host(Path(path).absolute()))
        result = subprocess.run(command, capture_output=True)
        if result.returncode:
            message = result.stderr.decode(errors="replace").strip()
            raise ValueError(self.restore_diagnostics(message))
        return self.restore_markers(result.stdout.decode("utf-8"))


_cache: dict = {}
_lock = Lock()


def _first_line(data):
    text = data.decode("utf-16-le", errors="replace") if data[1:2] == b"\0" else data.decode(errors="replace")
    return next((line.strip() for line in text.replace("\0", "").splitlines() if line.strip()), "")


def _version(command):
    try:
        result = subprocess.run([*command, "--version"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return None, str(error)
    if result.returncode:
        return None, _first_line(result.stderr or result.stdout) or f"exit status {result.returncode}"
    return _first_line(result.stdout), None


def _probe_path(name, executable):
    found = shutil.which(executable)
    if found is None:
        return None, f"'{executable}' is not on PATH"
    version, reason = _version((executable,))
    if version is None:
        return None, f"'{executable} --version' failed: {reason}"
    return Preprocessor(name, version, (executable,)), None


def _probe_wsl():
    if os.name != "nt":
        return None, "not running on Windows"
    if shutil.which("wsl") is None:
        return None, "'wsl' is not on PATH"
    version, reason = _version(("wsl", "-e", "cpp"))
    if version is None:
        return None, f"'cpp' is not available inside WSL: {reason}"
    try:
        mount = subprocess.run(["wsl", "-e", "wslpath", "-u", "C:\\"], capture_output=True, timeout=60)
        root = mount.stdout.decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        root = ""
    match = re.fullmatch(r"(.*/)c/?", root)
    return Preprocessor("wsl-gnu-cpp", version, ("wsl", "-e", "cpp"), match[1] if match else "/mnt/"), None


def _probe(name):
    with _lock:
        if name not in _cache:
            if name == "gnu-cpp":
                _cache[name] = _probe_path("gnu-cpp", "cpp")
            elif name == "wsl-gnu-cpp":
                _cache[name] = _probe_wsl()
            elif name == "clang-E":
                _cache[name] = _probe_path("clang-E", "clang")
            else:  # an explicit ORION_CPP command line
                command = tuple(shlex.split(name, posix=os.name != "nt"))
                if not command:
                    _cache[name] = (None, "empty command")
                elif shutil.which(command[0]) is None:
                    _cache[name] = (None, f"'{command[0]}' is not on PATH")
                else:
                    version, reason = _version(command)
                    _cache[name] = ((Preprocessor(name, version, command), None) if version is not None
                                    else (None, f"'{name} --version' failed: {reason}"))
        return _cache[name]


def select_preprocessor():
    """The preprocessor to use: ``ORION_CPP`` if set (an error if it cannot be used), else orion-cpp."""
    requested = os.environ.get(ENVIRONMENT, "").strip()
    if not requested or requested == BUILTIN:
        return OrionCpp.select()
    return select_external_preprocessor()


def select_external_preprocessor():
    """``ORION_CPP`` (an external one), else the first usable of gnu-cpp / wsl-gnu-cpp / clang-E."""
    attempts = []
    requested = os.environ.get(ENVIRONMENT, "").strip()
    if requested == BUILTIN:
        requested = ""
    if requested:
        found, reason = _probe(requested)
        if found is not None:
            return found
        # an explicit choice is never replaced silently by another preprocessor
        raise PreprocessorNotFound(f"{ENVIRONMENT}={requested!r} cannot be used: {reason} "
                                   f"(unset {ENVIRONMENT} to search {', '.join(NAMES)})")
    else:
        attempts.append(f"{ENVIRONMENT}: not set")
    for name in NAMES:
        found, reason = _probe(name)
        if found is not None:
            return found
        attempts.append(f"{name}: {reason}")
    raise PreprocessorNotFound("no C preprocessor available (searched in order: " + "; ".join(attempts) + ")")


def clear_cache():
    with _lock:
        _cache.clear()


# -- the built-in preprocessor ---------------------------------------------------------------------
MINIMAL_WARNING = ("no target profile: preprocessing with the minimal one (__GNUC__ and the like are not defined); "
                   "to use the standard headers, make one with 'orion-parser target make'")
_warned = set()


def _warn_once(key, message):
    """A message on stderr, once per process."""
    if key in _warned:
        return
    _warned.add(key)
    print("orion-cpp: warning: " + message, file=sys.stderr)


def _shift_offsets(old, new, offsets):
    """Offsets of ``old`` -> offsets of ``new`` (the same lines, only marker lines changed)."""
    old_starts = [0] + [m.end() for m in re.finditer("\n", old)]
    new_starts = [0] + [m.end() for m in re.finditer("\n", new)]
    out = []
    line = 0
    last = len(old_starts) - 1
    for offset in offsets:
        while line < last and old_starts[line + 1] <= offset:
            line += 1
        out.append(new_starts[line] + offset - old_starts[line])
    return out


class OrionCpp:
    """The built-in C preprocessor with a target profile, behind the interface of :class:`Preprocessor`.

    ``run`` returns the text GNU cpp would print (the same bytes, file names as with wsl-gnu-cpp: user
    files as Windows paths, system headers of the profile as ``/usr/include/...``); ``preprocess`` returns
    the full :class:`orionparser.languages.c.cpp.Result` (tokens with their origin, macros, conditionals,
    includes, files) and ``text`` with the same file names.  An error or a pedantic warning outside system
    headers is an error (``-pedantic-errors``).  ``pedantic=False`` (the default) leaves out the warnings GCC
    gives only with -pedantic (a directive inside macro arguments, C90's empty macro arguments, ...);
    ``pedantic=True`` gives exactly GNU cpp's ``-pedantic-errors``.  ``standard`` is the ``-std=`` value (the preprocessor's ``std``: lexing, predefined macros of the
    profile for that standard); one GCC 11 does not know is warned about on stderr and c17 is used.
    Without a target profile (minimal) a warning goes to stderr once and ``info()`` says so.
    """

    name = BUILTIN
    wsl_mount = "/mnt/"

    def __init__(self, folder, source):
        from orionparser import __version__
        from .targets import target_profile
        self.folder = Path(folder) if folder is not None else None
        self.source = source
        self.profile = target_profile(folder)
        self.version = f"{__version__} (target {self.profile.name})"
        self.posix = os.name == "nt"
        self.command = ()

    @classmethod
    def select(cls):
        from .targets import find_target
        folder, source = find_target()
        return cls(folder, source)

    def info(self):
        """name / version / target (``"minimal"`` without a profile) / target_dir, and ``warning`` (the
        minimal-profile message) when no target profile is set up."""
        out = {"name": self.name, "version": self.version, "target": self.profile.name,
               "target_dir": str(self.folder) if self.folder is not None else None}
        if self.folder is None:
            out["target"] = "minimal"
            out["warning"] = MINIMAL_WARNING
        else:
            from .targets import BUILTIN_NOTE, default_targets_dir, is_builtin
            if is_builtin(self.folder):
                out["builtin_target"] = True        # shipped with the package (musl headers), not made by the user
                if self.profile.macro_changes:      # (those of ORION_CLANG_TARGET; in the graph cache's key too)
                    out["target_macros"] = ["-U" + name if body is None else f"-D{name}={body}"
                                            for name, body in self.profile.macro_changes]
                if str(self.source).startswith("built-in (no target"):    # chosen because nothing else was set up
                    out["note"] = BUILTIN_NOTE.format(dir=default_targets_dir(), name=self.profile.name)
        return out

    # paths as wsl-gnu-cpp shows them
    def from_host(self, path):
        if not self.posix:
            return path
        match = re.match(r"/mnt/([A-Za-z])(?:/(.*))?$", path, re.S)
        if not match:
            return path
        return f"{match[1].upper()}:\\{(match[2] or '').replace('/', chr(92))}"

    def restore_markers(self, text):
        if not self.posix:
            return text

        def marker(match):
            original = unescape_marker_path(match[2])
            restored = self.from_host(original)
            if restored == original:
                return match[0]
            return f'{match[1]}"{escape_marker_path(restored)}"'
        return _MARKER.sub(marker, text)

    def display(self, ref):
        """The file name of a SourceRef as the line markers of ``text`` show it."""
        if ref is None:
            return None
        return self.from_host(ref.spelled) if self.posix else ref.spelled

    def preprocess(self, path, *, standard="c17", include_dirs=(), defines=(), system_include_dirs=(),
                   undefines=(), forced_includes=(), force=None, options=None, quote_dirs=(), after_dirs=(),
                   imacros=(), pedantic=False, tolerant=False):
        from .cpp import PreprocessError, Preprocessor as Engine
        from .cpp.std import standard as known_standard
        if self.folder is None:
            _warn_once("minimal", MINIMAL_WARNING)
        if known_standard(standard) is None:
            _warn_once(("std", standard), "-std=%s is not a C standard GCC 11 knows: using -std=c17" % standard)
        ordered = list(options) if options is not None else \
            [("U", name) for name in undefines] + [("D", d) for d in defines]
        engine = Engine(profile=self.profile, include_dirs=include_dirs, options=ordered,
                        forced_includes=forced_includes, system_dirs=system_include_dirs,
                        # (a POSIX host: file names as GNU cpp prints them there, not Windows-native ones with "\\")
                        path_style="posix-mnt" if (self.posix or os.sep == "/") else "native",
                        strict=not tolerant, std=standard,
                        pedantic=pedantic, quote_dirs=quote_dirs, after_dirs=after_dirs, imacros=imacros,
                        tolerant=tolerant, invalid_utf8=True)
        # Without ``pedantic`` this is GNU cpp without -pedantic-errors (the GNU-mode analysis, spec §3): GCC's
        # pedwarns (`#ifdef A junk`, `#endif junk`, a macro redefined differently …) stay warnings; with it they
        # are errors (-pedantic-errors; the strict analysis passes pedantic="clang").
        failing = ("error", "pedwarn") if pedantic else ("error",)
        try:
            result = engine.preprocess(path, force=force)
        except PreprocessError as error:
            # -pedantic-errors: a pedantic warning reported before the error is GCC's first error
            first = next((d for d in error.diagnostics if d.severity in failing), None)
            # (a diagnostic GCC gives without a column has the column Clang gives: ``clang_col``)
            if first is not None:
                raise ValueError(self._diagnostic_message(first)) from error
            raise ValueError(self._diagnostic_message(error)) from error
        for diagnostic in ([] if tolerant else result.diagnostics):
            if diagnostic.severity in failing:
                raise ValueError(self._diagnostic_message(diagnostic))
        restored = self.restore_markers(result.text)
        if restored != result.text:
            result.offsets = _shift_offsets(result.text, restored, result.offsets)
            result.text = restored
        return result

    def _diagnostic_message(self, d):
        """The analysis's message for a preprocessor error: at the place Clang reports it when that differs
        from GCC's (``clang_at``: a bad `defined` / an unterminated macro call made by macro expansion, spec §3;
        ``clang_col``: an unterminated #if, which GCC gives without a column)."""
        place = getattr(d, "clang_at", None)
        if place is not None:
            return self._message(place[0], place[1], place[2], "error", d.message)
        return self._message(d.file, d.line, d.col or getattr(d, "clang_col", 0), "error", d.message)

    def _message(self, file, line, col, severity, message):
        text = f"{file}:{line}:{col}: {severity}: {message}"
        if message.endswith("No such file or directory") and not self.profile.system_dirs and file \
                and not file.startswith("<") and self._angled_include_at(file, line):
            from .targets import HOW_TO_MAKE, default_targets_dir
            text += " (" + HOW_TO_MAKE.format(dir=default_targets_dir()) + ")"
        return text

    @staticmethod
    def _angled_include_at(file, line):
        try:
            lines = Path(file).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return False
        return 0 < line <= len(lines) and re.match(r"\s*#\s*include(?:_next)?\s*<", lines[line - 1]) is not None

    def run(self, path, *, standard, dialect, include_dirs=(), defines=(), extra=(),
            system_include_dirs=(), undefines=(), forced_includes=(), quote_dirs=(), after_dirs=(), imacros=()):
        if dialect != "c":
            raise ValueError(f"orion-cpp preprocesses C only (asked for -x {dialect})")
        return self.preprocess(path, standard=standard, include_dirs=include_dirs, defines=defines,
                               system_include_dirs=system_include_dirs, undefines=undefines,
                               forced_includes=forced_includes, quote_dirs=quote_dirs, after_dirs=after_dirs,
                               imacros=imacros).text


# -- C++ driver search (same order as C, with g++ / clang++ in place of cpp / clang) --------
CXX_ENVIRONMENT = "ORION_CXX"
CXX_NAMES = ("gnu-g++", "wsl-gnu-g++", "clang++-E")


def _probe_wsl_cxx():
    if os.name != "nt":
        return None, "not running on Windows"
    if shutil.which("wsl") is None:
        return None, "'wsl' is not on PATH"
    version, reason = _version(("wsl", "-e", "g++"))
    if version is None:
        return None, f"'g++' is not available inside WSL: {reason}"
    try:
        mount = subprocess.run(["wsl", "-e", "wslpath", "-u", "C:\\"], capture_output=True, timeout=60)
        root = mount.stdout.decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        root = ""
    match = re.fullmatch(r"(.*/)c/?", root)
    return Preprocessor("wsl-gnu-g++", version, ("wsl", "-e", "g++"), match[1] if match else "/mnt/"), None


def _probe_cxx(name):
    key = "cxx:" + name
    with _lock:
        if key not in _cache:
            if name == "gnu-g++":
                _cache[key] = _probe_path(name, "g++")
            elif name == "wsl-gnu-g++":
                _cache[key] = _probe_wsl_cxx()
            elif name == "clang++-E":
                _cache[key] = _probe_path(name, "clang++")
            else:  # an explicit ORION_CXX command line
                command = tuple(shlex.split(name, posix=os.name != "nt"))
                if not command:
                    _cache[key] = (None, "empty command")
                elif shutil.which(command[0]) is None:
                    _cache[key] = (None, f"'{command[0]}' is not on PATH")
                else:
                    version, reason = _version(command)
                    _cache[key] = ((Preprocessor(name, version, command), None) if version is not None
                                   else (None, f"'{name} --version' failed: {reason}"))
        return _cache[key]


def select_cxx_preprocessor():
    """First usable C++ driver: ORION_CXX, g++ on PATH, g++ inside WSL, clang++ -E."""
    attempts = []
    requested = os.environ.get(CXX_ENVIRONMENT, "").strip()
    if requested:
        found, reason = _probe_cxx(requested)
        if found is not None:
            return found
        attempts.append(f"{CXX_ENVIRONMENT}={requested!r}: {reason}")
    else:
        attempts.append(f"{CXX_ENVIRONMENT}: not set")
    for name in CXX_NAMES:
        found, reason = _probe_cxx(name)
        if found is not None:
            return found
        attempts.append(f"{name}: {reason}")
    raise PreprocessorNotFound("no C++ preprocessor available (searched in order: " + "; ".join(attempts) + ")")
