"""Target settings: predefined macros, system include directories (mapped into a sysroot), has_* tables."""
from __future__ import annotations

import json
import os
from pathlib import Path


class SystemDir:
    __slots__ = ("posix", "host", "sysp")

    def __init__(self, posix, host, sysp=2):
        self.posix = posix      # the directory as the target compiler names it (/usr/include)
        self.host = host        # where it is on this machine (inside the sysroot)
        self.sysp = sysp        # 2: C system header (line-marker flags "3 4"); 1: flag "3"

    def __repr__(self):
        return "SystemDir(%r -> %r)" % (self.posix, self.host)


# C17 6.10.8.1: the macros a conforming hosted implementation must define (the minimal profile).
_C17_REQUIRED = (("__STDC__", "1"), ("__STDC_HOSTED__", "1"), ("__STDC_VERSION__", "201710L"))


class TargetProfile:
    """What ``cpp -E`` of one toolchain knows before it reads the first line.

    ``predefined`` is a list of ``(name or name(params), body)``; ``system_dirs`` the ``#include <...>``
    search list in order; ``pre_include`` the header GCC reads implicitly (``stdc-predef.h``);
    ``has`` maps ``attribute``/``builtin``/``c_attribute``/``cpp_attribute`` to {name: value};
    ``types`` gives the widths and signedness used for character constants in ``#if``.
    """

    def __init__(self, name="minimal", predefined=_C17_REQUIRED, system_dirs=(), pre_include=None, has=None,
                 types=None, specials=None, sysroot=None, compiler=None):
        self.name = name
        self.predefined = [tuple(p) for p in predefined]
        self.system_dirs = list(system_dirs)
        self.pre_include = pre_include
        self.has = has or {}
        self.types = types or {"char_bits": 8, "char_signed": True, "int_bits": 32, "wchar_bits": 32,
                               "wchar_signed": True, "char16_bits": 16, "char32_bits": 32}
        self.specials = specials if specials is not None else {
            "__has_include": True, "__has_include_next": True, "__has_attribute": True,
            "__has_cpp_attribute": True, "__has_c_attribute": True, "__has_builtin": True}
        self.sysroot = sysroot
        self.compiler = compiler

    @classmethod
    def minimal(cls):
        """No target: only the macros C17 requires, no system directories."""
        return cls()

    @classmethod
    def load(cls, directory):
        """Read ``profile.json`` (written by tools/conformance/make_c_target.py) from ``directory``."""
        directory = Path(directory)
        data = json.loads((directory / "profile.json").read_text(encoding="utf-8"))
        sysroot = directory / data.get("sysroot", "sysroot")
        dirs = []
        for d in data["system_dirs"]:
            host = os.path.join(str(sysroot), *d["path"].strip("/").split("/"))
            dirs.append(SystemDir(d["path"], host, d.get("sysp", 2)))
        has = {k[4:]: v for k, v in data.items() if k.startswith("has_")}
        return cls(name=data.get("name", directory.name), predefined=data["predefined"], system_dirs=dirs,
                   pre_include=data.get("pre_include"), has=has, types=data.get("types"),
                   specials=data.get("specials"), sysroot=str(sysroot), compiler=data.get("compiler"))

    def __repr__(self):
        return "TargetProfile(%r, %d macros, %d system dirs)" % (self.name, len(self.predefined),
                                                                 len(self.system_dirs))
