"""Where the built-in C preprocessor finds its target profile (spec §3).

A target profile (``profile.json`` + ``sysroot/``, made by ``orion-parser target make``) gives the
predefined macros and a copy of the system headers of one toolchain.  It is looked up in this order:

1. the folder named by ``ORION_C_TARGET`` (an error if it holds no ``profile.json``: an explicit choice is
   never replaced silently);
2. the targets folder (``%LOCALAPPDATA%/orion-parser/targets`` on Windows, ``~/.cache/orion-parser/targets``
   elsewhere; ``ORION_TARGETS_DIR`` moves it): the one named in its ``default`` file, else the only one,
   else the first by name;
3. the built-in target shipped with the package (``builtin_targets/``: musl libc headers, MIT; ``x86_64`` =
   LP64 and ``arm`` = 32-bit ILP32), ``builtin:x86_64`` unless ``builtin:arm`` is named.  Only used when
   steps 1 and 2 find nothing, and said so in the preprocessor information (``info()``);
4. none (the package has no ``builtin_targets/``): the minimal profile (only the macros C17 requires, no
   system headers).  Files that include no ``<...>`` header still preprocess; an ``#include <...>`` that is
   not found reports how to make a target.

``--target`` / ``ORION_C_TARGET`` take a folder or ``builtin:<name>`` (``builtin:x86_64``, ``builtin:arm``).
"""
from __future__ import annotations

import os
from pathlib import Path

TARGET_ENVIRONMENT = "ORION_C_TARGET"
TARGETS_DIR_ENVIRONMENT = "ORION_TARGETS_DIR"
BUILTIN_PREFIX = "builtin:"
BUILTIN_DEFAULT = "builtin:x86_64"
BUILTIN_DIR = Path(__file__).resolve().parent / "builtin_targets"


class TargetNotFound(ValueError):
    """``ORION_C_TARGET`` / ``--target`` names a folder without ``profile.json``."""


def default_targets_dir():
    env = os.environ.get(TARGETS_DIR_ENVIRONMENT)
    if env:
        return Path(env)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "orion-parser" / "targets"
    return Path.home() / ".cache" / "orion-parser" / "targets"


def list_targets(directory=None):
    """[(name, folder)] of the profiles in the targets folder, by name."""
    directory = Path(directory) if directory is not None else default_targets_dir()
    if not directory.is_dir():
        return []
    return sorted((p.name, p) for p in directory.iterdir() if (p / "profile.json").is_file())


def list_builtin_targets():
    """[(name, folder)] of the targets shipped with the package (``builtin:arm``, ``builtin:x86_64``)."""
    if not BUILTIN_DIR.is_dir():
        return []
    return sorted((BUILTIN_PREFIX + p.name, p) for p in BUILTIN_DIR.iterdir() if (p / "profile.json").is_file())


def is_builtin(folder):
    """True if ``folder`` is one of the targets shipped with the package."""
    if folder is None:
        return False
    try:
        return Path(folder).resolve().parent == BUILTIN_DIR.resolve()
    except OSError:
        return False


def builtin_target(name):
    """The folder of ``builtin:<name>`` (or of the bare ``<name>``); TargetNotFound if there is none."""
    wanted = name if name.startswith(BUILTIN_PREFIX) else BUILTIN_PREFIX + name
    for known, folder in list_builtin_targets():
        if known == wanted:
            return folder
    raise TargetNotFound(f"{wanted}: no such built-in target (available: "
                         f"{', '.join(n for n, _ in list_builtin_targets()) or 'none in this installation'})")


def find_target(explicit=None):
    """(folder or None, how it was chosen).  ``explicit`` (``--target``) comes before ``ORION_C_TARGET``."""
    requested = explicit if explicit is not None else os.environ.get(TARGET_ENVIRONMENT, "").strip() or None
    if requested is not None and str(requested).startswith(BUILTIN_PREFIX):
        source = "--target" if explicit is not None else TARGET_ENVIRONMENT
        return builtin_target(str(requested)), source
    if requested is not None:
        folder = Path(requested)
        if not (folder / "profile.json").is_file():
            source = "--target" if explicit is not None else TARGET_ENVIRONMENT
            raise TargetNotFound(f"{source}={requested}: no profile.json there (make one with "
                                 f"'orion-parser target make --out {requested}')")
        return folder, ("--target" if explicit is not None else TARGET_ENVIRONMENT)
    directory = default_targets_dir()
    found = list_targets(directory)
    if not found:
        try:
            return builtin_target(BUILTIN_DEFAULT), f"built-in (no target in {directory})"
        except TargetNotFound:
            return None, f"no target in {directory}"
    chosen = None
    marker = directory / "default"
    if marker.is_file():
        name = marker.read_text(encoding="utf-8").strip()
        chosen = next((folder for n, folder in found if n == name), None)
    if chosen is None:
        chosen = found[0][1]
    return chosen, str(directory)


_profiles = {}


def load_profile(folder):
    """TargetProfile of a folder (cached per process); the minimal profile for None."""
    from .cpp import TargetProfile
    if folder is None:
        return TargetProfile.minimal()
    key = os.path.normcase(str(Path(folder).absolute()))
    if key not in _profiles:
        _profiles[key] = TargetProfile.load(folder)
    return _profiles[key]


BUILTIN_NOTE = ("no target profile in {dir}: using the built-in target {name} (musl libc headers; GNU C 4.2.1 "
                "compatible).  For the headers of your own toolchain make a target with 'orion-parser target make', "
                "or pick one with --target / ORION_C_TARGET")

HOW_TO_MAKE = ("no target profile with system headers is set up: make one with 'orion-parser target make' "
               "(needs GNU cpp once: WSL on Windows), which writes it to {dir}; or point ORION_C_TARGET / "
               "--target at a profile folder")
