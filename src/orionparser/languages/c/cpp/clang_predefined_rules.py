"""Clang's answers that are rules rather than tables (spec §12.19): ``__is_target_os`` / ``__is_target_environment``
parse the lower-cased name as that part of a target triple (llvm::Triple::parseOS / parseEnvironment: the first
known name it starts with).  Checked against clang for every candidate name by gen_c_clang_predefined.py."""
from __future__ import annotations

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


def triple_environment(triple):
    """The environment of a target triple as Clang reads it (its _ENVIRONMENTS name, None if none): its fourth
    component when that names one (`arm-linux-gnueabihf-musl` is musl's), else the first component after the
    architecture that names one (`arm-linux-gnueabihf`, `arm-linux-gnueabihf-elf`: gnueabihf).  Measured with Clang
    18.1.8 (-dM -E of each triple; audit9 Y)."""
    parts = str(triple).lower().split("-")
    for part in ([parts[3]] if len(parts) > 3 else []) + parts[1:]:
        found = _first(part, _ENVIRONMENTS)
        if found is not None:
            return found
    return None


def is_target(triple, table, kind, name):
    """``__is_target_<kind>(name)`` of Clang for ``triple`` (``table``: the ``target`` table of clang_predefined)."""
    name = name.lower()
    parts = triple.split("-")
    if kind in ("arch", "vendor"):
        return name in table.get(kind, ())
    if kind == "os":
        return _first(name, _SYSTEMS) == _first(parts[1] if len(parts) == 3 else parts[2], _SYSTEMS)
    if kind == "environment":
        return _first(name, _ENVIRONMENTS) == triple_environment(triple)
    return False
