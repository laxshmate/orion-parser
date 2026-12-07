"""Where the built-in C preprocessor finds its target profile (spec §3).

A target profile (``profile.json`` + ``sysroot/``, made by ``orion-parser target make``) gives the
predefined macros and a copy of the system headers of one toolchain.  It is looked up in this order:

1. the folder named by ``ORION_C_TARGET`` (an error if it holds no ``profile.json``: an explicit choice is
   never replaced silently);
2. the targets folder (``%LOCALAPPDATA%/orion-parser/targets`` on Windows, ``~/.cache/orion-parser/targets``
   elsewhere; ``ORION_TARGETS_DIR`` moves it): the one named in its ``default`` file, else the only one,
   else the first by name;
3. none: the minimal profile (only the macros C17 requires, no system headers).  Files that include no
   ``<...>`` header still preprocess; an ``#include <...>`` that is not found reports how to make a target.
"""
from __future__ import annotations

import os
from pathlib import Path

TARGET_ENVIRONMENT = "ORION_C_TARGET"
TARGETS_DIR_ENVIRONMENT = "ORION_TARGETS_DIR"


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


def find_target(explicit=None):
    """(folder or None, how it was chosen).  ``explicit`` (``--target``) comes before ``ORION_C_TARGET``."""
    requested = explicit if explicit is not None else os.environ.get(TARGET_ENVIRONMENT, "").strip() or None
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


HOW_TO_MAKE = ("no target profile with system headers is set up: make one with 'orion-parser target make' "
               "(needs GNU cpp once: WSL on Windows), which writes it to {dir}; or point ORION_C_TARGET / "
               "--target at a profile folder")
