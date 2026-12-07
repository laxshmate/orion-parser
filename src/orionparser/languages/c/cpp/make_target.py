"""Make a C target profile for the built-in preprocessor (predefined macros, system include dirs, sysroot).

    orion-parser target make [--out DIR]          # or: python -m orionparser target make
    orion-parser target list

Writes ``<out>/profile.json`` and ``<out>/sysroot/`` (default: ``<targets dir>/gnu-<gcc>-glibc-<glibc>``,
see :func:`orionparser.languages.c.targets.default_targets_dir`).  With them,
``orionparser.languages.c.cpp.Preprocessor(profile=TargetProfile.load(out))`` preprocesses C files the way
``cpp -E -std=c17`` of that toolchain does, without WSL, cpp or clang.

Needs GNU cpp once, when the profile is made: inside WSL on Windows (``wsl -e cpp``), else ``cpp`` itself.
What is taken from it:
  * the predefined macros: ``cpp -dM -E -std=c17 -x c /dev/null -nostdinc`` (the compiler's own built-ins;
    ``stdc-predef.h`` is not read here because the preprocessor pre-includes it like GCC does);
  * the ``#include <...>`` search list printed by ``cpp -v`` (order kept);
  * the contents of those directories, copied with symbolic links replaced by their targets
    (``tar -h``); names that collide on a case-insensitive Windows file system are skipped and listed;
  * the values of ``__has_attribute`` / ``__has_builtin`` / ``__has_c_attribute`` /
    ``__has_cpp_attribute`` for every name used in the copied headers and the ``scan`` folders, plus a
    fixed list.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time

STD = "c17"
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *("com%d" % i for i in range(1, 10)), *("lpt%d" % i for i in range(1, 10))}

# Names always queried (the headers and the corpus add the ones they use).
ATTRIBUTES = """
aligned alloc_align alloc_size always_inline artificial assume_aligned cold const constructor copy deprecated
destructor error externally_visible fallthrough flatten format format_arg gnu_inline hot ifunc leaf malloc
may_alias mode no_icf no_instrument_function no_reorder no_sanitize no_sanitize_address no_split_stack
no_stack_limit noclone noinline noipa nonnull noplt noreturn nothrow optimize packed pure returns_nonnull
returns_twice scalar_storage_order section sentinel simd target target_clones transparent_union unavailable
unused used vector_size visibility warn_unused_result warning weak weakref access fd_arg nonstring
designated_init cleanup common nocommon tls_model alias objc_root_class
""".split()
BUILTINS = """
__builtin_expect __builtin_unreachable __builtin_trap __builtin_constant_p __builtin_offsetof
__builtin_types_compatible_p __builtin_choose_expr __builtin_va_arg_pack __builtin_va_arg_pack_len
__builtin_object_size __builtin_dynamic_object_size __builtin_bswap16 __builtin_bswap32 __builtin_bswap64
__builtin_clz __builtin_ctz __builtin_popcount __builtin_add_overflow __builtin_sub_overflow
__builtin_mul_overflow __builtin_assume_aligned __builtin_memcpy __builtin_memset __builtin_strlen
__builtin_alloca __builtin_isnan __builtin_isinf __builtin_huge_val __builtin_nan __builtin_inf
__builtin_fabs __builtin_signbit __builtin_FILE __builtin_LINE __builtin_FUNCTION __has_builtin
__builtin_is_constant_evaluated __builtin_addressof __builtin_bit_cast __builtin_shuffle
__builtin_convertvector __builtin_complex __builtin_speculation_safe_value __builtin_prefetch
__builtin_return_address __builtin_frame_address __builtin_classify_type __builtin_tgmath
__builtin_va_start __builtin_va_end __builtin_va_copy __builtin_ia32_pause __sync_synchronize
__atomic_load_n __atomic_store_n __atomic_thread_fence __builtin_rotateleft32 __builtin_assume
__builtin_ffs __builtin_clzll __builtin_ctzll __builtin_popcountll __builtin_parity
""".split()
C_ATTRIBUTES = "deprecated fallthrough maybe_unused nodiscard noreturn _Noreturn gnu::unused gnu::aligned".split()
CPP_ATTRIBUTES = "deprecated fallthrough maybe_unused nodiscard noreturn likely unlikely no_unique_address " \
                 "carries_dependency gnu::unused gnu::aligned".split()

_SPECIALS = ("__has_include", "__has_include_next", "__has_attribute", "__has_cpp_attribute",
             "__has_c_attribute", "__has_builtin")


def wsl(*args, input=None):
    """Run a command of the toolchain: inside WSL on Windows, directly elsewhere."""
    r = subprocess.run((["wsl", "-e"] if os.name == "nt" else []) + list(args), capture_output=True, input=input)
    if r.returncode:
        raise RuntimeError("%s failed: %s" % (" ".join(args), r.stderr.decode(errors="replace")))
    return r.stdout


def to_wsl(path):
    if os.name != "nt":
        return str(path)
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m else p


def parse_dm(text):
    out = []
    for line in text.splitlines():
        m = re.match(r"#define ([A-Za-z_]\w*(?:\([^)]*\))?)(?: (.*))?$", line)
        if m:
            out.append([m.group(1), m.group(2) or ""])
    return out


def search_list():
    err = wsl("sh", "-c", "echo | cpp -v -E -std=%s -x c - 2>&1 >/dev/null" % STD).decode()
    quote, angle, mode = [], [], None
    for line in err.splitlines():
        if line.startswith('#include "..." search starts here'):
            mode = quote
        elif line.startswith("#include <...> search starts here"):
            mode = angle
        elif line.startswith("End of search list"):
            mode = None
        elif mode is not None and line.startswith(" "):
            mode.append(line.strip())
    return quote, angle


def copy_sysroot(dirs, sysroot):
    """tar -h in WSL (links dereferenced), unpacked here. Returns (files, bytes, skipped)."""
    if sysroot.exists():
        shutil.rmtree(sysroot)
    sysroot.mkdir(parents=True)
    rel = [d.lstrip("/") for d in dirs]
    # Keep only top-level roots (a dir inside another one is copied with its parent).
    roots = [r for r in rel if not any(r != o and r.startswith(o + "/") for o in rel)]
    data = wsl("tar", "-C", "/", "-chf", "-", *roots)
    files = size = 0
    seen = {}          # lower-cased relative path -> exact path (case-insensitive file system)
    skipped = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for member in tar:
            name = member.name
            parts = name.split("/")
            if any(p.split(".")[0].lower() in WINDOWS_RESERVED or re.search(r'[<>:"|?*\\]', p) for p in parts):
                skipped.append({"path": "/" + name, "reason": "name not valid on Windows"})
                continue
            key = name.lower()
            if key in seen and seen[key] != name:
                skipped.append({"path": "/" + name, "reason": "case collision with /" + seen[key]})
                continue
            seen[key] = name
            target = sysroot / Path(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.utime(target, (member.mtime, member.mtime))
                files += 1
                size += member.size
            elif member.islnk():
                # tar -h stores a second link to an already archived inode as a hard link: copy the target
                source = sysroot / Path(*member.linkname.split("/"))
                if not source.is_file():
                    skipped.append({"path": "/" + name, "reason": "hard link to a missing /" + member.linkname})
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                files += 1
                size += source.stat().st_size
            else:
                skipped.append({"path": "/" + name, "reason": "not a regular file (type %r)" % member.type})
    return files, size, skipped


def query_names(sysroot, extra_roots):
    """Names used with __has_attribute & co. in the copied headers and the corpus."""
    found = {k: set() for k in ("attribute", "builtin", "c_attribute", "cpp_attribute")}
    pat = re.compile(r"__(?:glibc_)?has_(attribute|builtin|c_attribute|cpp_attribute)\s*\(\s*([A-Za-z_][\w:]*)")
    for root in [sysroot, *extra_roots]:
        if not Path(root).exists():
            continue
        for dirpath, _dirs, names in os.walk(root):
            for n in names:
                if not n.endswith((".h", ".c", ".hpp", ".inc")) and "." in n:
                    continue
                try:
                    text = Path(dirpath, n).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "has_" not in text:
                    continue
                for kind, name in pat.findall(text):
                    found[kind].add(name)
    found["attribute"].update(ATTRIBUTES)
    found["attribute"].update("__%s__" % a for a in ATTRIBUTES)
    found["builtin"].update(BUILTINS)
    found["c_attribute"].update(C_ATTRIBUTES)
    found["cpp_attribute"].update(CPP_ATTRIBUTES)
    return found


def evaluate_names(found, work):
    lines, keys = [], []
    for kind, names in found.items():
        for name in sorted(names):
            # C17 has no `::` token, so scoped names cannot be queried; __has_* names are operators.
            if not re.fullmatch(r"[A-Za-z_]\w*", name) or name.startswith("__has_"):
                continue
            keys.append((kind, name))
            lines.append('@@ %s "%s" __has_%s(%s)' % (kind, name, kind, name))
    src = work / "has_names.c"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = wsl("cpp", "-E", "-P", "-std=" + STD, to_wsl(src)).decode()
    values = {k: {} for k in found}
    for line in out.splitlines():
        m = re.match(r'@@ (\w+) "(\S+)" (\d+)', line.strip())
        if m:
            values[m.group(1)][m.group(2)] = int(m.group(3))
    src.unlink()
    return values


def specials():
    src = "".join('#ifdef %s\n@@ "%s" 1\n#else\n@@ "%s" 0\n#endif\n' % (s, s, s) for s in _SPECIALS)
    out = wsl("sh", "-c", "cpp -E -P -std=%s -x c -" % STD, input=src.encode()).decode()
    return {m.group(1): bool(int(m.group(2))) for m in re.finditer(r'@@ "(\S+)" (\d)', out)}


def target_name(version, glibc):
    """gnu-<major.minor>-glibc-<version> from the first lines of ``cpp --version`` / ``ldd --version``."""
    gcc = re.search(r"(\d+\.\d+)(?:\.\d+)?\s*$", version)
    libc = re.search(r"(\d+\.\d+)\s*$", glibc)
    return "gnu-%s-glibc-%s" % (gcc.group(1) if gcc else "unknown", libc.group(1) if libc else "unknown")


def make_target(out=None, reuse_sysroot=False, scan=(), echo=print):
    """Make (or remake) a target profile; returns the folder.  ``out=None``: the default targets folder."""
    t0 = time.time()
    version = wsl("cpp", "--version").decode().splitlines()[0]
    glibc = wsl("sh", "-c", "ldd --version | head -1").decode().strip()
    if out is None:
        from orionparser.languages.c.targets import default_targets_dir
        out = default_targets_dir() / target_name(version, glibc)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    builtins = parse_dm(wsl("cpp", "-dM", "-E", "-std=" + STD, "-x", "c", "/dev/null", "-nostdinc").decode())
    with_predef = parse_dm(wsl("cpp", "-dM", "-E", "-std=" + STD, "-x", "c", "/dev/null").decode())
    quote, angle = search_list()
    t1 = time.time()
    if reuse_sysroot and (out / "sysroot").is_dir() and (out / "profile.json").exists():
        old = json.loads((out / "profile.json").read_text(encoding="utf-8"))
        files, size, skipped = old["sysroot_files"], old["sysroot_bytes"], old["sysroot_skipped"]
    elif reuse_sysroot and (out / "sysroot").is_dir():
        walked = [p for p in (out / "sysroot").rglob("*") if p.is_file()]
        files, size, skipped = len(walked), sum(p.stat().st_size for p in walked), []
    else:
        files, size, skipped = copy_sysroot(angle, out / "sysroot")
    t2 = time.time()
    found = query_names(out / "sysroot", list(scan))
    has = evaluate_names(found, out)
    profile = {
        "name": out.name,
        "compiler": version,
        "libc": glibc,
        "std": STD,
        "language": "c",
        "predefined": builtins,
        "predefined_note": "cpp -dM -E -std=%s -x c /dev/null -nostdinc (order: as printed by -dM)" % STD,
        "pre_include": "stdc-predef.h",
        "macros_after_pre_include": len(with_predef),
        # sysp 2 = GCC prints line-marker flags "3 4" for C system headers.
        "system_dirs": [{"path": d, "sysp": 2} for d in angle],
        "quote_dirs": quote,
        "specials": specials(),
        "has_attribute": has["attribute"],
        "has_builtin": has["builtin"],
        "has_c_attribute": has["c_attribute"],
        "has_cpp_attribute": has["cpp_attribute"],
        "types": {"char_bits": 8, "char_signed": True, "int_bits": 32, "wchar_bits": 32, "wchar_signed": True,
                  "char16_bits": 16, "char32_bits": 32, "intmax_bits": 64},
        "sysroot": "sysroot",
        "sysroot_files": files,
        "sysroot_bytes": size,
        "sysroot_skipped": skipped,
    }
    (out / "profile.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False), encoding="utf-8")
    t3 = time.time()
    echo("compiler        :", version)
    echo("libc            :", glibc)
    echo("predefined      : %d macros (%d with stdc-predef.h)" % (len(builtins), len(with_predef)))
    echo("system dirs     :", angle)
    echo("sysroot         : %d files, %.1f MiB, %d skipped (%s)" % (
        files, size / 2 ** 20, len(skipped), ", ".join(sorted({s["reason"].split(" with")[0] for s in skipped}))))
    for s in skipped[:10]:
        echo("   skipped", s["path"], "-", s["reason"])
    echo("has_* names     :", {k: len(v) for k, v in has.items()})
    echo("seconds         : total %.1f (WSL queries %.1f, copy %.1f, has_* %.1f)" % (
        t3 - t0, t1 - t0, t2 - t1, t3 - t2))
    echo("written         :", out / "profile.json")
    return out

