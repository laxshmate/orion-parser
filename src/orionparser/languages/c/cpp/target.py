"""Target settings: predefined macros, system include directories (mapped into a sysroot), has_* tables."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

# profile.json format.  1: one set of predefined macros (-std=c17).  2: per-standard differences
# (``std_predefined``), predefined assertions, the case map of the sysroot.
FORMAT = 2


# Sizes and alignments (bytes) of the scalar types for sizeof / _Alignof / offsetof in constant expressions
# (graph/c_constant.py).  ``type_layout`` in profile.json is optional (format 2 still): a profile without it gets
# the layout from its predefined ``__SIZEOF_<type>__`` macros, alignment = size (System V x86_64), and
# ``__builtin_va_list`` 24/8; a profile without those macros (minimal) gets the x86_64-linux-gnu layout.
X86_64_LAYOUT = {
    "char": [1, 1], "short": [2, 2], "int": [4, 4], "long": [8, 8], "long long": [8, 8], "pointer": [8, 8],
    "float": [4, 4], "double": [8, 8], "long double": [16, 16], "_Bool": [1, 1], "__int128": [16, 16],
    "_Float128": [16, 16], "__builtin_va_list": [24, 8], "void": [1, 1], "function": [1, 1], "enum": [4, 4],
    "wchar_t": [4, 4],
}
_SIZEOF_MACROS = {"SHORT": "short", "INT": "int", "LONG": "long", "LONG_LONG": "long long", "POINTER": "pointer",
                  "FLOAT": "float", "DOUBLE": "double", "LONG_DOUBLE": "long double", "INT128": "__int128",
                  "FLOAT128": "_Float128", "WCHAR_T": "wchar_t"}


def type_layout_from_macros(predefined):
    """{type: [size, alignment]} from ``__SIZEOF_<type>__`` macros (alignment = size); None without them."""
    sizes = {}
    for head, body in predefined:
        if head.startswith("__SIZEOF_") and head.endswith("__") and str(body).strip().isdigit():
            sizes[head[len("__SIZEOF_"):-2]] = int(body)
    if "INT" not in sizes or "POINTER" not in sizes:
        return None
    out = {name: list(pair) for name, pair in X86_64_LAYOUT.items()}
    for macro, name in _SIZEOF_MACROS.items():
        if macro in sizes:
            out[name] = [sizes[macro], sizes[macro]]
    out["enum"] = list(out["int"])
    return out


def max_atomic_inline(predefined):
    """The widest atomic operation the target does inline, in bytes (Clang's MaxAtomicInlineWidth, which
    __atomic_always_lock_free / __atomic_is_lock_free fold against), from the predefined macros the compiler derives
    from it: the largest type whose ``__GCC_ATOMIC_<T>_LOCK_FREE`` is 2, 16 with
    ``__GCC_HAVE_SYNC_COMPARE_AND_SWAP_16`` (AArch64; x86-64 with -mcx16).  x86-64: 8; 32-bit ARM before v6: 0.
    None when the profile has none of these macros (the minimal profile)."""
    macros = {head: str(body).strip() for head, body in predefined if "(" not in head}
    sizes = {"CHAR": 1, "SHORT": "SHORT", "INT": "INT", "LONG": "LONG", "LLONG": "LONG_LONG", "POINTER": "POINTER"}
    seen, width = False, 0
    for name, size in sizes.items():
        value = macros.get(f"__GCC_ATOMIC_{name}_LOCK_FREE")
        if value is None:
            continue
        seen = True
        if value == "2":
            nbytes = size if isinstance(size, int) else int(macros.get(f"__SIZEOF_{size}__", "0") or 0)
            width = max(width, nbytes)
    if macros.get("__GCC_HAVE_SYNC_COMPARE_AND_SWAP_16") is not None:
        seen, width = True, max(width, 16)
    return width if seen else None


class TargetFormatError(ValueError):
    """profile.json was written by an older (or newer) orion-parser: the target must be made again."""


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


def changed_macros(macros, changes):
    """[(name, body)] with ``changes`` ((name, body or None = not defined), ...) made."""
    names = {name for name, _ in changes}
    return [p for p in macros if p[0] not in names] + [(name, body) for name, body in changes if body is not None]


class TargetProfile:
    """What ``cpp -E`` of one toolchain knows before it reads the first line.

    ``predefined`` is a list of ``(name or name(params), body)`` for ``-std=c17``; ``std_predefined`` maps a
    standard (std.py's canonical names) to ``{"undef": [names], "define": [[head, body], ...]}``, the
    difference from c17 (``cpp -dM`` with that ``-std=``); ``assertions`` the predefined ``#assert``s
    (``"system=linux"``); ``system_dirs`` the ``#include <...>`` search list in order; ``pre_include`` the
    header GCC reads implicitly (``stdc-predef.h``); ``has`` maps ``attribute``/``builtin``/
    ``c_attribute``/``cpp_attribute`` to {name: value}; ``types`` gives the widths and signedness used for
    character constants in ``#if``; ``case_map`` maps the exact Linux path of a header whose name differs
    only in case from another one (``/usr/include/linux/netfilter/xt_TCPMSS.h``) to the file that holds it
    on this machine (a case-insensitive file system keeps only one of them in the sysroot).
    """

    def __init__(self, name="minimal", predefined=_C17_REQUIRED, system_dirs=(), pre_include=None, has=None,
                 types=None, specials=None, sysroot=None, compiler=None, std_predefined=None, assertions=(),
                 case_map=None, type_layout=None, clang_target=None):
        self.name = name
        # the Clang target triple whose macros the profile's were made from (the built-in targets): the strict
        # analysis takes Clang's own macros for it (clang_predefined.py, spec §12.19)
        self.clang_target = clang_target
        self.predefined = [tuple(p) for p in predefined]
        self.std_predefined = std_predefined
        self.assertions = list(assertions)
        self.case_map = dict(case_map or {})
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
        self.type_layout = {k: tuple(v) for k, v in (type_layout or type_layout_from_macros(self.predefined)
                                                     or X86_64_LAYOUT).items()}
        self._by_std = {}
        # ((name, body or None), ...): what the analysed triple's macros differ in from the profile's (with_changes)
        self.macro_changes = ()

    def with_changes(self, changes):
        """This profile for a triple whose predefined macros differ from its own in ``changes``: ((name, body to define
        or None = not defined), ...), the same for every standard (builtin_triples.py, spec §12.22.15)."""
        if not changes:
            return self
        out = copy.copy(self)
        out.macro_changes = tuple(changes)
        out.predefined = changed_macros(self.predefined, changes)
        out._by_std = {}
        return out

    @property
    def is_minimal(self):
        return self.sysroot is None and not self.system_dirs

    @classmethod
    def minimal(cls):
        """No target: only the macros C17 requires, no system directories."""
        return cls()

    def predefined_for(self, std):
        """The predefined macros for a standard (canonical name, see std.py)."""
        hit = self._by_std.get(std)
        if hit is not None:
            return hit
        if self.std_predefined is None:
            if self.name == "minimal" and self.sysroot is None:
                from .std import MINIMAL_VERSION
                version = MINIMAL_VERSION.get(std, "201710L")
                out = [(n, b) for n, b in self.predefined if n != "__STDC_VERSION__"]
                if version is not None:
                    out.append(("__STDC_VERSION__", version))
            else:
                out = list(self.predefined)
        else:
            diff = self.std_predefined.get(std) or {}
            undef = set(diff.get("undef", ()))
            define = {head.split("(")[0]: (head, body) for head, body in diff.get("define", ())}
            out = []
            for head, body in self.predefined:
                name = head.split("(")[0]
                if name in undef:
                    continue
                out.append(define.pop(name, (head, body)))
            out.extend(define.values())
            out = changed_macros(out, self.macro_changes)
        self._by_std[std] = out
        return out

    @classmethod
    def load(cls, directory):
        """Read ``profile.json`` (written by tools/conformance/make_c_target.py) from ``directory``."""
        directory = Path(directory)
        data = json.loads((directory / "profile.json").read_text(encoding="utf-8"))
        version = data.get("format", 1)
        # A profile written by make_target before format 2 (it has "compiler" / "sysroot_files") is refused; a
        # hand-written one without those keys (tests, toy targets) is read: it has no per-standard macros.
        handmade = "format" not in data and "compiler" not in data and "sysroot_files" not in data
        if version != FORMAT and not handmade:
            raise TargetFormatError(
                "%s: target profile format %s, this orion-parser reads format %d: make the target again with "
                "'orion-parser target make --out %s' (or tools/conformance/make_c_target.py --out %s)"
                % (directory / "profile.json", version, FORMAT, directory, directory))
        sysroot = Path(os.path.normpath(directory / data.get("sysroot", "sysroot")))     # ("../arm/sysroot": builtin:arm-hf)
        dirs = []
        for d in data["system_dirs"]:
            host = os.path.join(str(sysroot), *d["path"].strip("/").split("/"))
            dirs.append(SystemDir(d["path"], host, d.get("sysp", 2)))
        has = {k[4:]: v for k, v in data.items() if k.startswith("has_")}
        case_map = {k: os.path.join(str(directory), *v.split("/")) for k, v in data.get("case_map", {}).items()}
        return cls(name=data.get("name", directory.name), predefined=data["predefined"], system_dirs=dirs,
                   pre_include=data.get("pre_include"), has=has, types=data.get("types"),
                   specials=data.get("specials"), sysroot=str(sysroot), compiler=data.get("compiler"),
                   std_predefined=data.get("std_predefined"), assertions=data.get("assertions", ()),
                   case_map=case_map, type_layout=data.get("type_layout"), clang_target=data.get("clang_target"))

    def __repr__(self):
        return "TargetProfile(%r, %d macros, %d system dirs)" % (self.name, len(self.predefined),
                                                                 len(self.system_dirs))
