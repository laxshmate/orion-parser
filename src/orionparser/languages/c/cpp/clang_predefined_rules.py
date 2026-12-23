"""Clang's answers that are rules rather than tables (spec §12.19): ``__is_target_os`` / ``__is_target_environment``
parse the lower-cased name as that part of a target triple (llvm::Triple::parseOS / parseEnvironment: the first
known name it starts with).  Checked against clang for every candidate name by gen_c_clang_predefined.py."""
from __future__ import annotations

import re

# llvm::Triple::parseEnvironment (LLVM 18), in its order: a name is the first of these it starts with
_ENVIRONMENTS = ("eabihf", "eabi", "gnuabin32", "gnuabi64", "gnueabihf", "gnueabi", "gnuf32", "gnuf64", "gnusf",
                 "gnux32", "gnu_ilp32", "code16", "gnu", "android", "musleabihf", "musleabi", "muslx32", "musl",
                 "msvc", "itanium", "cygnus", "coreclr", "simulator", "macabi", "pixel", "vertex", "geometry", "hull",
                 "domain", "compute", "library", "raygeneration", "intersection", "anyhit", "closesthit", "miss",
                 "callable", "mesh", "amplification", "ohos")
# llvm::Triple::parseOS (LLVM 18): the OS names (a name is the first of these it starts with)
_SYSTEMS = ("darwin", "dragonfly", "freebsd", "fuchsia", "ios", "kfreebsd", "linux", "lv2", "macos", "netbsd",
            "openbsd", "solaris", "uefi", "win32", "windows", "zos", "haiku", "rtems", "nacl", "aix", "cuda", "nvcl",
            "amdhsa", "ps4", "ps5", "elfiamcu", "tvos", "watchos", "driverkit", "mesa3d", "amdpal", "hermit", "hurd",
            "wasi", "emscripten", "shadermodel", "liteos", "serenity", "vulkan")


def _first(name, known):
    return next((k for k in known if name.startswith(k)), None)


# llvm::Triple::parseVendor / parseFormat (LLVM 18): the vendors by their exact names, the object formats by the end of
# the name; and the architecture names of the targets Orion knows (enough to tell an architecture from the rest)
_VENDORS = frozenset(("apple", "pc", "scei", "sie", "fsl", "ibm", "img", "mti", "nvidia", "csr", "amd", "mesa", "suse",
                      "oe"))
_FORMATS = ("xcoff", "coff", "elf", "goff", "macho", "wasm", "spirv", "dxcontainer")
_ARCH = re.compile(r"(?:arm|thumb)(?:eb)?(?:v\d[\w.]*)?$|aarch64(?:_be|_32)?$|arm64(?:_32|e|ec)?$|x86_64h?$|amd64$|"
                   r"i[3-9]86$|riscv(?:32|64)$|mips(?:el|64|64el)?$|powerpc(?:64|64le)?$|s390x$|wasm(?:32|64)$|"
                   r"loongarch(?:32|64)$")


def _format(name):
    return next((f for f in _FORMATS if name.endswith(f)), None)


def normalize_triple(triple):
    """The components of a target triple in their places, [architecture, vendor, OS, environment …], as Clang's driver
    normalizes it (llvm::Triple::normalize of LLVM 18: what ``clang --target=<triple> -print-target-triple`` prints;
    checked against it by gen_c_builtin_triples.py; the Windows / Cygwin spellings are left as they are)."""
    parts = str(triple).split("-")
    minor = ("cygwin", "mingw")
    known = (lambda c: bool(_ARCH.match(c)), lambda c: c in _VENDORS,
             lambda c: _first(c, _SYSTEMS) is not None or c.startswith(minor),
             lambda c: _first(c, _ENVIRONMENTS) is not None or _format(c) is not None)
    found = [i < len(parts) and known[i](parts[i]) for i in range(4)]
    if len(parts) > 2 and parts[2].startswith(minor):
        found[2] = False                        # (LLVM: a place is taken only by an OS it knows)
    if len(parts) > 3 and _first(parts[3], _ENVIRONMENTS) is None:
        found[3] = False

    def fixed(i):
        return i < 4 and found[i]

    for place in range(4):
        if found[place]:
            continue
        for index in range(len(parts)):
            if fixed(index) or not known[place](parts[index]):
                continue
            if place < index:                   # inserted at its place: the others move to the right
                moving, parts[index] = parts[index], ""
                i = place
                while moving:
                    while fixed(i):
                        i += 1
                    moving, parts[i] = parts[i], moving
                    i += 1
            while index < place:                # pushed to its place by empty components on its left
                moving, i = "", index
                while i < len(parts):
                    moving, parts[i] = parts[i], moving
                    if not moving:
                        break
                    i += 1
                    while fixed(i):
                        i += 1
                if moving:
                    parts.append(moving)
                index += 1
                while fixed(index):
                    index += 1
            found[place] = True
            break
    parts = [c or "unknown" for c in parts]
    if len(parts) > 3:
        if parts[3].startswith("androideabi"):
            parts[3] = "android" + parts[3][len("androideabi"):]
        if parts[1] == "suse" and _first(parts[3], _ENVIRONMENTS) == "gnueabi":
            parts[3] = "gnueabihf"              # (SUSE's gnueabi is the hard-float ABI)
    if len(parts) > 2 and ("-unknown-gnu" in str(triple) or "-pc-gnu" in str(triple)):
        parts[2] = "hurd"                       # (the driver: GNU/Hurd's triples have no OS component)
    return parts


def triple_shape(triple):
    """What Clang's macros depend on in a target triple, as one key: ``architecture OS environment`` (the names LLVM
    recognizes, versions left out; ``-`` = none it knows), plus an object format named after the environment.  The
    vendor is not in it: gen_c_builtin_triples.py lists the few that change a macro (builtin_triples.VENDORS)."""
    parts = normalize_triple(triple) + ["", "", ""]
    environment = "-".join(parts[3:]).rstrip("-")
    shape = [parts[0], _first(parts[2], _SYSTEMS) or "-", _first(environment, _ENVIRONMENTS) or "-"]
    form = _format(environment)
    return " ".join(shape + ([form] if form not in (None, "elf") else []))


def triple_environment(triple):
    """The environment of a target triple as Clang reads it (its _ENVIRONMENTS name, None if none): the fourth
    component of the normalized triple (`arm-linux-gnueabihf-musl` is musl's, `arm-linux-gnueabihf-elf` gnueabihf's,
    `arm-suse-linux-gnueabi` gnueabihf's)."""
    parts = normalize_triple(str(triple).lower())
    return _first(parts[3], _ENVIRONMENTS) if len(parts) > 3 else None


def is_target(triple, table, kind, name):
    """``__is_target_<kind>(name)`` of Clang for ``triple`` (``table``: the ``target`` table of clang_predefined)."""
    name = name.lower()
    if kind in ("arch", "vendor"):
        return name in table.get(kind, ())
    if kind == "os":
        return _first(name, _SYSTEMS) == _first((normalize_triple(triple) + ["", ""])[2], _SYSTEMS)
    if kind == "environment":
        return _first(name, _ENVIRONMENTS) == triple_environment(triple)
    return False
