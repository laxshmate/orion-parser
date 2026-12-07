"""Choose and run the C preprocessor (spec §3).

Search order: ``ORION_CPP`` → ``cpp`` on PATH (``gnu-cpp``) → GNU cpp inside WSL
(``wsl-gnu-cpp``) → ``clang -E`` (``clang-E``). Probe results are cached per process.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re
import shlex
import shutil
import subprocess
from threading import Lock


ENVIRONMENT = "ORION_CPP"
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
            system_include_dirs=(), undefines=(), forced_includes=()):
        command = [*self.command, "-E", "-std=" + standard, "-pedantic-errors", "-x", dialect, *extra]
        command.extend("-I" + self.to_host(directory) for directory in include_dirs)
        for directory in system_include_dirs:
            command.extend(["-isystem", self.to_host(directory)])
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
    """Return the first usable preprocessor, or raise PreprocessorNotFound listing every attempt."""
    attempts = []
    requested = os.environ.get(ENVIRONMENT, "").strip()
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
