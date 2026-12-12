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

``--target`` / ``ORION_C_TARGET`` take a folder or ``builtin:<name>`` (``builtin:x86_64``, ``builtin:arm``,
``builtin:aarch64``).  ``ORION_CLANG_TARGET`` (the Clang target triple) alone is enough too: it picks the built-in
profile of its architecture when the targets folder has none (find_target), and an explicit profile of another
architecture is rejected; the profile alone sets the Clang target (clang_target).
"""
from __future__ import annotations

import os
from pathlib import Path

TARGET_ENVIRONMENT = "ORION_C_TARGET"
CLANG_TARGET_ENVIRONMENT = "ORION_CLANG_TARGET"
TARGETS_DIR_ENVIRONMENT = "ORION_TARGETS_DIR"
BUILTIN_PREFIX = "builtin:"
BUILTIN_DEFAULT = "builtin:x86_64"
BUILTIN_DIR = Path(__file__).resolve().parent / "builtin_targets"


class TargetNotFound(ValueError):
    """``ORION_C_TARGET`` / ``--target`` names a folder without ``profile.json``."""


class TargetMismatch(TargetNotFound):
    """The profile named (``--target`` / ``ORION_C_TARGET``) is of another architecture than ``ORION_CLANG_TARGET``."""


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
    """(folder or None, how it was chosen).  ``explicit`` (``--target``) comes before ``ORION_C_TARGET``.

    One setting is enough (spec §3.1): with ``ORION_CLANG_TARGET`` (the Clang target the analysis stands for) and no
    profile named, a profile of another architecture found in the targets folder gives way to the built-in one of
    that architecture (``arm-linux-musleabi`` → ``builtin:arm``); a profile named explicitly whose architecture
    differs from ``ORION_CLANG_TARGET`` is an error (TargetMismatch), never used with the other ABI."""
    requested = explicit if explicit is not None else os.environ.get(TARGET_ENVIRONMENT, "").strip() or None
    source = "--target" if explicit is not None else TARGET_ENVIRONMENT
    wanted = triple_arch(os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip() or None)
    if requested is not None:
        if str(requested).startswith(BUILTIN_PREFIX):
            folder = builtin_target(str(requested))
        else:
            folder = Path(requested)
            if not (folder / "profile.json").is_file():
                raise TargetNotFound(f"{source}={requested}: no profile.json there (make one with "
                                     f"'orion-parser target make --out {requested}')")
        have = profile_arch(load_profile(folder))
        triple = os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip()
        if wanted is not None and have is not None and have != wanted:
            raise TargetMismatch(
                f"{source}={requested} is a profile for {have}, but {CLANG_TARGET_ENVIRONMENT}="
                f"{triple} is {wanted}: the type ABI would not be "
                f"the target's.  Name a profile for {wanted} (builtin:{builtin_name_for(triple)}), or set only one "
                f"of the two")
        wanted_hard, have_hard = hard_float(triple), profile_hard_float(load_profile(folder))
        if wanted_hard is not None and have_hard is not None and wanted_hard != have_hard:
            # (the soft and the hard-float ARM ABIs are other CPUs and other macros: __ARM_PCS_VFP, __bf16 ...)
            raise TargetMismatch(
                f"{source}={requested} is a {'hard' if have_hard else 'soft'}-float ARM profile, but "
                f"{CLANG_TARGET_ENVIRONMENT}={triple} is {'hard' if wanted_hard else 'soft'}-float.  Name "
                f"builtin:{builtin_name_for(triple)}, or set only one of the two")
        return folder, source
    folder, how = _found_target()
    triple = os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip()
    if wanted is not None and folder is not None and profile_arch(load_profile(folder)) not in (None, wanted):
        try:
            return builtin_target(BUILTIN_PREFIX + builtin_name_for(triple)), \
                f"built-in ({CLANG_TARGET_ENVIRONMENT} is {wanted}; {folder.name} is not)"
        except TargetNotFound:
            raise TargetMismatch(f"{CLANG_TARGET_ENVIRONMENT} is {wanted}, but the target profile {folder} is "
                                 f"not and no built-in {wanted} target is installed") from None
    return folder, how


def _found_target():
    """The profile of the targets folder (or the built-in default) when none is named."""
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


def triple_arch(triple):
    """The architecture of a Clang target triple (``x86_64``, ``arm``, ``aarch64``), or None (not given or not one of
    these: no check)."""
    if not triple:
        return None
    t = str(triple).lower()
    if t.startswith(("aarch64", "arm64")):
        return "aarch64"
    if t.startswith(("arm", "thumb")):
        return "arm"
    if t.startswith(("x86_64", "amd64")):
        return "x86_64"
    return None


def hard_float(triple):
    """True if the Clang target triple is of the hard-float ABI (``arm-linux-gnueabihf``, ``arm-linux-musleabihf``,
    ``armv7-none-eabihf``: the environment ends in ``hf``), False for another 32-bit ARM triple, None if the triple
    is not ARM or not given (spec 12.22.10)."""
    if not triple or triple_arch(triple) != "arm":
        return None
    parts = str(triple).lower().split("-")
    return parts[-1].endswith("hf")


def profile_hard_float(profile):
    """True / False: the ARM profile's ABI (``__ARM_PCS_VFP`` among its macros); None for another architecture."""
    if profile is None or profile_arch(profile) != "arm":
        return None
    return any(str(head).split("(")[0] == "__ARM_PCS_VFP" for head, _ in getattr(profile, "predefined", ()))


def builtin_name_for(triple):
    """The built-in profile that stands for the Clang target ``triple``: its architecture's, ``arm-hf`` for a
    hard-float ARM triple."""
    arch = triple_arch(triple)
    return "arm-hf" if arch == "arm" and hard_float(triple) else arch


def profile_arch(profile):
    """The architecture of a target profile, from its predefined macros (or its ``clang_target``); None for the
    minimal profile or another architecture."""
    if profile is None:
        return None
    names = {str(head).split("(")[0] for head, _ in getattr(profile, "predefined", ())}
    if "__aarch64__" in names:
        return "aarch64"
    if "__arm__" in names:
        return "arm"
    if "__x86_64__" in names:
        return "x86_64"
    return triple_arch(getattr(profile, "clang_target", None))


DEFAULT_TRIPLES = {"x86_64": "x86_64-linux-gnu", "arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}
_clang_targets = {}


def clang_target():
    """The Clang target the analysis stands for (the builtin tables, register names, SVE types, long double …):
    ``ORION_CLANG_TARGET``, else the one of the selected profile (its ``clang_target``, else its architecture's
    usual triple), else x86_64-linux-gnu — so that ``ORION_C_TARGET=builtin:arm`` alone is ARM throughout."""
    env = os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip()
    if env:
        return env
    key = (os.environ.get(TARGET_ENVIRONMENT, ""), os.environ.get(TARGETS_DIR_ENVIRONMENT, ""))
    if key not in _clang_targets:
        try:
            folder, _ = find_target()
            profile = load_profile(folder) if folder is not None else None
        except (TargetNotFound, OSError, ValueError):
            profile = None
        named = getattr(profile, "clang_target", None)
        arch = profile_arch(profile)
        _clang_targets[key] = named if named and triple_arch(named) == arch else DEFAULT_TRIPLES.get(
            arch, "x86_64-linux-gnu")
    return _clang_targets[key]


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
