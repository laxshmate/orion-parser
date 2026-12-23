"""Where the built-in C preprocessor finds its target profile (spec §3).

A target profile (``profile.json`` + ``sysroot/``, made by ``orion-parser target make``) gives the
predefined macros and a copy of the system headers of one toolchain.  It is looked up in this order:

1. the folder named by ``ORION_C_TARGET`` (an error if it holds no ``profile.json``: an explicit choice is
   never replaced silently);
2. the targets folder (``%LOCALAPPDATA%/orion-parser/targets`` on Windows, ``~/.cache/orion-parser/targets``
   elsewhere; ``ORION_TARGETS_DIR`` moves it): the one named in its ``default`` file, else the only one,
   else the first by name;
3. the built-in target shipped with the package (``builtin_targets/``: musl libc headers, MIT; ``x86_64`` and
   ``aarch64`` = LP64, ``arm`` (soft float) and ``arm-hf`` = 32-bit ILP32), ``builtin:x86_64`` unless ``builtin:arm`` is named.  Only used when
   steps 1 and 2 find nothing (and ``ORION_CLANG_TARGET``, if set, is a triple whose macros are the profile's), and said so in the preprocessor information (``info()``);
4. none (the package has no ``builtin_targets/``): the minimal profile (only the macros C17 requires, no
   system headers).  Files that include no ``<...>`` header still preprocess; an ``#include <...>`` that is
   not found reports how to make a target.

``--target`` / ``ORION_C_TARGET`` take a folder or ``builtin:<name>`` (list_builtin_targets).  ``ORION_CLANG_TARGET``
(the Clang target triple) alone is enough too: it picks the built-in profile whose macros are Clang's for the triple
(builtin_triples.py) when the targets folder has none of its architecture, TargetMismatch if there is none, and an explicit profile of another
architecture (a built-in one: of any but its own) is rejected; the profile alone sets the Clang target (clang_target).  What the analysis
decides by the architecture asks target_arch.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re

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
    profile named, a profile of another architecture found in the targets folder gives way to the built-in one whose
    macros are the triple's (``arm-linux-musleabi`` → ``builtin:arm``; builtin_name_for), TargetMismatch if none is; a profile named explicitly whose architecture
    differs from ``ORION_CLANG_TARGET`` is an error (TargetMismatch), never used with the other ABI (a built-in one also
    with a triple of an architecture Orion does not know: `riscv64-linux-gnu`; spec 12.22.18)."""
    if explicit is not None:
        explicit = str(explicit).strip() or None    # (`--target "builtin:arm-hf "`: as ORION_C_TARGET, trimmed)
    requested = explicit if explicit is not None else os.environ.get(TARGET_ENVIRONMENT, "").strip() or None
    source = "--target" if explicit is not None else TARGET_ENVIRONMENT
    triple = os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip()
    wanted = triple_arch(triple)
    if requested is not None:
        if str(requested).startswith(BUILTIN_PREFIX):
            folder = builtin_target(str(requested))
        else:
            folder = Path(requested)
            if not (folder / "profile.json").is_file():
                raise TargetNotFound(f"{source}={requested}: no profile.json there (make one with "
                                     f"'orion-parser target make --out {requested}')")
        have = profile_arch(load_profile(folder))
        if triple and wanted is None and is_builtin(folder):
            raise _no_builtin_for(triple, f"; {source}={requested} is not it")     # (riscv64, i686 ...; audit9 Ze)
        if wanted is not None and have is not None and have != wanted:
            raise TargetMismatch(
                f"{source}={requested} is a profile for {have}, but {CLANG_TARGET_ENVIRONMENT}="
                f"{triple} is {wanted}: the type ABI would not be "
                f"the target's.  Name a profile for {wanted} ({_suggestion(triple)}), or set only one "
                f"of the two")
        if wanted == "arm" and have == "arm" and is_builtin(folder) and builtin_name_for(triple) is None:
            raise _no_builtin_for(triple, f"; {source}={requested} is not it")
        version, have_version = triple_arm_version(triple), profile_arm_version(load_profile(folder))
        if wanted == "arm" and version is not None and have_version is not None and version != have_version:
            raise TargetMismatch(
                f"{source}={requested} is a profile for ARMv{have_version}, but {CLANG_TARGET_ENVIRONMENT}={triple} "
                f"is ARMv{version}: the predefined macros would not be the target's.  Name a profile for ARMv"
                f"{version}, or set only one of the two")
        wanted_hard, have_hard = hard_float(triple), profile_hard_float(load_profile(folder))
        if wanted_hard is not None and have_hard is not None and wanted_hard != have_hard:
            # (the soft and the hard-float ARM ABIs are other CPUs and other macros: __ARM_PCS_VFP, __bf16 ...)
            raise TargetMismatch(
                f"{source}={requested} is a {'hard' if have_hard else 'soft'}-float ARM profile, but "
                f"{CLANG_TARGET_ENVIRONMENT}={triple} is {'hard' if wanted_hard else 'soft'}-float.  Name "
                f"{_suggestion(triple)}, or set only one of the two")
        return folder, source
    folder, how = _found_target()
    if not triple or folder is None:
        return folder, how
    name = builtin_name_for(triple)
    if is_builtin(folder):
        # (nothing set up: a built-in profile only for a triple whose macros are its own; audit9 Zb)
        if name == folder.name:
            return folder, how
        reason = f"; {folder.name} is not"
    else:
        profile = load_profile(folder)
        if wanted is None or profile_arch(profile) in (None, wanted):
            if wanted != "arm":
                return folder, how
            # (an ARM profile found, none named: it must be of the triple's float ABI and architecture version, else
            # the built-in profile of the triple, never a mixed ABI; audit9 Y)
            version, have_version = triple_arm_version(triple), profile_arm_version(profile)
            if hard_float(triple) == profile_hard_float(profile) and (
                    version is None or have_version is None or version == have_version):
                return folder, how
            reason = f"; {folder.name} is not"
        else:
            reason = f"; {folder.name} is not {wanted}"
    if name is None:
        raise _no_builtin_for(triple, "" if is_builtin(folder) else f" and the target profile {folder} is not it")
    try:
        return builtin_target(BUILTIN_PREFIX + name), f"built-in ({CLANG_TARGET_ENVIRONMENT} is {triple}{reason})"
    except TargetNotFound:
        raise TargetMismatch(f"{CLANG_TARGET_ENVIRONMENT} is {wanted}, but the target profile {folder} is "
                             f"not and no built-in {wanted} target is installed") from None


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
    these).  Read from the triple as Clang's driver normalizes it (`linux-arm64-gnu` is AArch64)."""
    if not triple:
        return None
    return _spelled_arch(str(triple).strip())


@lru_cache(maxsize=256)
def _spelled_arch(triple):
    """(triple_arch)  The one place where the text of an architecture name decides."""
    from .cpp.clang_predefined_rules import normalize_triple
    t = normalize_triple(triple)[0].lower()
    if t.startswith(("aarch64", "arm64")):
        return "aarch64"
    if t.startswith(("arm", "thumb")):
        return "arm"
    if t.startswith(("x86_64", "amd64")):
        return "x86_64"
    return None


_HARD_ENVIRONMENTS = ("eabihf", "gnueabihf", "musleabihf")


def triple_environment(triple):
    """The environment of a target triple as Clang reads it (cpp/clang_predefined_rules.triple_environment)."""
    from .cpp.clang_predefined_rules import triple_environment as environment
    return environment(triple)


def hard_float(triple):
    """True if the Clang target triple is of the hard-float ABI (its environment, triple_environment, is
    ``gnueabihf``, ``musleabihf`` or ``eabihf``), False for another 32-bit ARM triple, None if the triple is not
    ARM or not given (spec 12.22.10)."""
    if not triple or triple_arch(triple) != "arm":
        return None
    return triple_environment(triple) in _HARD_ENVIRONMENTS


def triple_entry(triple):
    """(built-in profile, changes) for a Clang target triple a built-in profile stands for, else (None, ()): Clang's
    predefined macros of the triple are the profile's with the changes made, ((name, body or None = not defined), ...)
    (builtin_triples.py, generated from clang; spec 12.22.15): () or ``__NO_MATH_ERRNO__``, in which glibc's and musl's
    triples differ.  (A KEPT bare architecture name: () although its macros differ.)"""
    from .builtin_triples import KEPT, SHAPES, VENDORS
    from .cpp.clang_predefined_rules import normalize_triple, triple_shape
    triple = str(triple)
    shape = triple_shape(triple)
    if (normalize_triple(triple) + [""])[1] in VENDORS.get(shape, ()):
        return None, ()
    if triple in KEPT:
        return KEPT[triple][0], ()
    return SHAPES.get(shape, (None, ()))


def triple_arm_version(triple):
    """The ARM architecture version a triple names (`armv7` → 7, `thumbv6m` → 6), else None."""
    from .cpp.clang_predefined_rules import normalize_triple
    m = re.match(r"(?:arm|thumb)(?:eb)?v(\d+)", normalize_triple(str(triple).strip())[0].lower())
    return int(m[1]) if m else None


def profile_hard_float(profile):
    """True / False: the ARM profile's ABI (``__ARM_PCS_VFP`` among its macros); None for another architecture."""
    if profile is None or profile_arch(profile) != "arm":
        return None
    return any(str(head).split("(")[0] == "__ARM_PCS_VFP" for head, _ in getattr(profile, "predefined", ()))


def builtin_name_for(triple):
    """The built-in profile that stands for the Clang target ``triple`` (``x86_64``, ``arm``, ``arm-hf``,
    ``aarch64``): the one whose predefined macros are, with the changes of target_profile, Clang's for the triple
    (triple_entry), or None."""
    return triple_entry(triple)[0]


def profile_arm_version(profile):
    """``__ARM_ARCH`` of an ARM profile, or None."""
    for head, value in getattr(profile, "predefined", ()):
        if str(head) == "__ARM_ARCH":
            try:
                return int(str(value).strip())
            except ValueError:
                return None
    return None


def profile_arm_fp(profile):
    """True / False: the ARM profile has floating-point registers the ABI may use (``__ARM_FP`` among its macros:
    an FPU and not -mfloat-abi=soft); None for another architecture."""
    if profile is None or profile_arch(profile) != "arm":
        return None
    return any(str(head).split("(")[0] == "__ARM_FP" for head, _ in getattr(profile, "predefined", ()))


def _suggestion(triple):
    name = builtin_name_for(triple)
    return f"builtin:{name}" if name else "a profile made with 'orion-parser target make'"


def _no_builtin_for(triple, how):
    known = ", ".join(f"{name} is {load_profile(folder).clang_target}" for name, folder in list_builtin_targets())
    return TargetMismatch(
        f"{CLANG_TARGET_ENVIRONMENT}={triple}: no built-in profile has its macros ({known}){how}.  Make a profile "
        f"for it with 'orion-parser target make' and name it (--target / {TARGET_ENVIRONMENT}), or set a triple of "
        f"one of them")


def target_help():
    """The help text of ``--target`` (the built-in targets are the shipped ones)."""
    names = " / ".join(name for name, _ in list_builtin_targets())
    return (f"C: target profile of the built-in preprocessor: a folder or a built-in target ({names or 'none here'}; "
            f"default: ${TARGET_ENVIRONMENT}, else the targets folder, else {BUILTIN_DEFAULT}; with "
            f"${CLANG_TARGET_ENVIRONMENT} the built-in profile whose macros are Clang's for that triple unless one is "
            "named, an error if there is none; a named profile of another architecture is an error; see "
            "'orion-parser target list')").replace("%", "%%")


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


def target_arch():
    """The architecture the analysis stands for (``x86_64``, ``arm``, ``aarch64``): of ``ORION_CLANG_TARGET`` if it is
    given, else of the selected profile (clang_target); x86-64 for an architecture Orion has no tables of (such a triple
    is only analysed with a profile the user made).  Everything that depends on the architecture asks this, never the
    environment variables or the text of a triple (spec 12.22.18)."""
    return triple_arch(clang_target()) or "x86_64"


def arm_without_version():
    """The triple names 32-bit ARM without a version or Thumb (`arm-linux-gnueabi`, `linux-arm-gnueabi`): the asm
    constraints of the generated table are complete for it (pipeline._target_constraint)."""
    from .cpp.clang_predefined_rules import normalize_triple
    return normalize_triple(clang_target())[0].lower() == "arm"


_arm_fp = {}


def arm_fp_registers():
    """The ARM target has floating-point registers the ABI may use, so `__bf16` is a type (Clang's
    ARMTargetInfo::hasBFloat16Type: any FPU and not -mfloat-abi=soft; measured: `__ARM_FP` defined): from the
    profile in use (find_target: of the triple's float ABI and macros), else from the triple's float ABI."""
    key = tuple(os.environ.get(name, "") for name in (TARGET_ENVIRONMENT, TARGETS_DIR_ENVIRONMENT,
                                                       CLANG_TARGET_ENVIRONMENT))
    if key not in _arm_fp:
        try:
            folder, _ = find_target()
            found = profile_arm_fp(load_profile(folder)) if folder is not None else None
        except (TargetNotFound, OSError, ValueError):
            found = None
        _arm_fp[key] = bool(hard_float(clang_target())) if found is None else found
    return _arm_fp[key]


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


def target_profile(folder):
    """The profile an analysis uses: load_profile, and for the built-in one that stands for ``ORION_CLANG_TARGET`` (named
    or not) the macros in which that triple differs from it (triple_entry)."""
    profile = load_profile(folder)
    triple = os.environ.get(CLANG_TARGET_ENVIRONMENT, "").strip()
    if triple and is_builtin(folder):
        name, changes = triple_entry(triple)
        if name == Path(folder).name:
            return profile.with_changes(changes)
    return profile


BUILTIN_NOTE = ("no target profile in {dir}: using the built-in target {name} (musl libc headers; GNU C 4.2.1 "
                "compatible).  For the headers of your own toolchain make a target with 'orion-parser target make', "
                "or pick one with --target / ORION_C_TARGET")

HOW_TO_MAKE = ("no target profile with system headers is set up: make one with 'orion-parser target make' "
               "(needs GNU cpp once: WSL on Windows), which writes it to {dir}; or point ORION_C_TARGET / "
               "--target at a profile folder")
