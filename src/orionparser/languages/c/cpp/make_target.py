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
    ``stdc-predef.h`` is not read here because the preprocessor pre-includes it like GCC does), and for
    every other standard (c89 c94 c99 c11 c2x gnu89 gnu99 gnu11 gnu17 gnu2x) its difference from c17
    (``std_predefined``: macros to undefine, macros to (re)define);
  * the predefined assertions (``#if #system(linux)``): the predicates system / cpu / machine with the
    answers named in cc1 and a fixed list, kept when GNU cpp says they hold;
  * the ``#include <...>`` search list printed by ``cpp -v`` (order kept);
  * the contents of those directories, copied with symbolic links replaced by their targets
    (``tar -h``).  Two names that differ only in case (``xt_TCPMSS.h`` / ``xt_tcpmss.h``) cannot both live in
    one folder of a case-insensitive file system: the second one goes to ``sysroot-case/<n>/...`` and
    ``case_map`` maps its exact Linux path to that file; names Windows cannot store are skipped and listed;
  * the values of ``__has_attribute`` / ``__has_builtin`` / ``__has_c_attribute`` /
    ``__has_cpp_attribute`` for every name used in the copied headers and the ``scan`` folders, plus a
    fixed list.

``profile.json`` has ``"format": 2`` (orionparser.languages.c.cpp.target.FORMAT); an older profile is
refused with a message to make it again.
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

from .target import type_layout_from_macros, FORMAT

STD = "c17"
# canonical standard name (std.py) -> how -std= spells it for GCC 11
STD_SPELLING = {"c89": "c89", "c94": "iso9899:199409", "c99": "c99", "c11": "c11", "c17": "c17", "c2x": "c2x",
                "gnu89": "gnu89", "gnu99": "gnu99", "gnu11": "gnu11", "gnu17": "gnu17", "gnu2x": "gnu2x"}
ASSERT_PREDICATES = ("system", "cpu", "machine")
ASSERT_ANSWERS = """linux unix posix gnu hurd bsd freebsd netbsd openbsd darwin solaris svr4 mingw32 cygwin
x86_64 i386 i486 i586 i686 amd64 aarch64 arm armv7 riscv riscv64 mips mips64 powerpc powerpc64 ppc ppc64 s390
s390x sparc sparc64 ia64 alpha m68k sh loongarch64""".split()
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


CASE_DIR = "sysroot-case"


class _Tree:
    """The exact names placed in one folder tree, by lower-cased path (a case-insensitive file system)."""

    def __init__(self, root):
        self.root = root
        self.seen = {}

    def fits(self, parts):
        """True when every prefix of ``parts`` is new or has exactly this case here."""
        for k in range(1, len(parts) + 1):
            exact = "/".join(parts[:k])
            other = self.seen.get(exact.lower())
            if other is not None and other != exact:
                return False
        return True

    def add(self, parts):
        for k in range(1, len(parts) + 1):
            exact = "/".join(parts[:k])
            self.seen.setdefault(exact.lower(), exact)


def copy_sysroot(dirs, sysroot, out=None):
    """tar -h in WSL (links dereferenced), unpacked here.  Returns (files, bytes, skipped, case_map).

    A name that differs only in case from one already placed goes to ``<out>/sysroot-case/<n>/`` (the first
    n where it fits) and ``case_map`` maps "/<exact Linux path>" to "sysroot-case/<n>/<path>"."""
    out = Path(out) if out is not None else sysroot.parent
    for folder in (sysroot, out / CASE_DIR):
        if folder.exists():
            shutil.rmtree(folder)
    sysroot.mkdir(parents=True)
    rel = [d.lstrip("/") for d in dirs]
    # Keep only top-level roots (a dir inside another one is copied with its parent).
    roots = [r for r in rel if not any(r != o and r.startswith(o + "/") for o in rel)]
    data = wsl("tar", "-C", "/", "-chf", "-", *roots)
    files = size = 0
    trees = [_Tree(sysroot)]          # 0: the sysroot, n: sysroot-case/<n>
    placed = {}                       # exact name -> file written for it
    case_map = {}
    skipped = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for member in tar:
            name = member.name.rstrip("/")
            parts = name.split("/")
            if any(p.split(".")[0].lower() in WINDOWS_RESERVED or re.search(r'[<>:"|?*\\]', p) for p in parts):
                skipped.append({"path": "/" + name, "reason": "name not valid on Windows"})
                continue
            k = 0
            while not trees[k].fits(parts):
                k += 1
                if k == len(trees):
                    trees.append(_Tree(out / CASE_DIR / str(k)))
            tree = trees[k]
            tree.add(parts)
            target = tree.root / Path(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.utime(target, (member.mtime, member.mtime))
                size += member.size
            elif member.islnk():
                # tar -h stores a second link to an already archived inode as a hard link: copy the target
                source = placed.get(member.linkname.rstrip("/"))
                if source is None or not source.is_file():
                    skipped.append({"path": "/" + name, "reason": "hard link to a missing /" + member.linkname})
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                size += source.stat().st_size
            else:
                skipped.append({"path": "/" + name, "reason": "not a regular file (type %r)" % member.type})
                continue
            files += 1
            placed[name] = target
            if k:
                case_map["/" + name] = "%s/%d/%s" % (CASE_DIR, k, name)
    return files, size, skipped, case_map


def std_predefined(base):
    """{standard: {"undef": [...], "define": [[head, body], ...]}}: each standard's built-in macros
    (``cpp -dM -std=...``) as a difference from ``base`` (those of -std=c17)."""
    script = "".join("echo '@@@ %s'; cpp -dM -E -std=%s -x c /dev/null -nostdinc; " % (name, spelling)
                     for name, spelling in STD_SPELLING.items())
    text = wsl("sh", "-c", script).decode()
    chunks = {}
    name = None
    for line in text.splitlines():
        if line.startswith("@@@ "):
            name = line[4:].strip()
            chunks[name] = []
        elif name is not None:
            chunks[name].append(line)
    base_map = {head.split("(")[0]: (head, body) for head, body in base}
    out = {}
    for name, lines in chunks.items():
        macros = parse_dm("\n".join(lines))
        mine = {head.split("(")[0]: (head, body) for head, body in macros}
        undef = sorted(n for n in base_map if n not in mine)
        define = [[head, body] for n, (head, body) in mine.items() if base_map.get(n) != (head, body)]
        out[name] = {"undef": undef, "define": define}
    return out


def assertions():
    """The predefined assertions (``#system(linux)``), as ["system=linux", ...]."""
    candidates = {(p, a) for p in ASSERT_PREDICATES for a in ASSERT_ANSWERS}
    try:
        names = wsl("sh", "-c", "strings \"$(cpp -print-prog-name=cc1)\" | grep -E '^(system|cpu|machine)=' "
                                "| sort -u").decode()
        for line in names.split():
            pred, _, ans = line.partition("=")
            if re.fullmatch(r"[A-Za-z_]\w*", ans):
                candidates.add((pred, ans))
    except (RuntimeError, OSError):
        pass
    ordered = sorted(candidates)
    src = "".join("#if #%s(%s)\n@@ %s=%s\n#endif\n" % (p, a, p, a) for p, a in ordered)
    text = wsl("sh", "-c", "cpp -E -P -std=%s -x c - 2>/dev/null" % STD, input=src.encode()).decode()
    held = set(re.findall(r"@@ (\w+=\w+)", text))
    return [p + "=" + a for p, a in ordered if p + "=" + a in held]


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
    for kind, names in compiler_names().items():
        found[kind].update(names)
    found["builtin"].update(BUILTINS)
    found["c_attribute"].update(C_ATTRIBUTES)
    found["cpp_attribute"].update(CPP_ATTRIBUTES)
    return found


def compiler_names():
    """Every attribute / builtin name GCC itself knows (2026-12-10, audit4: `__has_attribute(nodiscard)` was missing
    because no header or corpus file asked): the identifiers in cc1's binary, queried with GCC, those it answers
    with a non-zero value kept."""
    try:
        text = wsl("sh", "-c", "strings -n 3 $(gcc -print-prog-name=cc1) | grep -E '^[A-Za-z_][A-Za-z0-9_]*$' "
                               "| sort -u").decode()
    except RuntimeError:
        return {}
    names = [n for n in text.split() if not n.startswith("__has_")]
    out = {}
    for kind in ("attribute", "builtin", "c_attribute"):
        # (cc1 keeps most builtins without their `__builtin_` prefix: those are tried with it too)
        candidates = names + (["__builtin_" + n for n in names if not n.startswith("_")] if kind == "builtin" else [])
        out[kind] = set()
        pending = [candidates[i:i + 4000] for i in range(0, len(candidates), 4000)]
        while pending:
            chunk = pending.pop()
            src = "".join('@@ "%s" __has_%s(%s)\n' % (n, kind, n) for n in chunk)
            # (a name that is a macro or a pragma operator may stop cpp: the chunk is halved until it is alone)
            result = wsl("sh", "-c", "cpp -E -P -std=%s -x c - 2>/dev/null; true" % STD, input=src.encode()).decode()
            answered = re.findall(r'@@ "(\w+)" (\d+)', result)
            if len(answered) < len(chunk) and len(chunk) > 1:
                pending += [chunk[:len(chunk) // 2], chunk[len(chunk) // 2:]]
                continue
            out[kind] |= {name for name, value in answered if int(value)}
    return out


def refresh_has(folder, echo=print):
    """Recompute the __has_* tables of an existing target profile (format 2) with ``compiler_names``: the names
    already there keep their (GCC) values, the names GCC answers non-zero for are added."""
    import json
    import tempfile
    path = Path(folder) / "profile.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    extra = compiler_names()
    with tempfile.TemporaryDirectory() as work:
        found = {kind: set(data.get("has_" + kind, {})) | extra.get(kind, set())
                 for kind in ("attribute", "builtin", "c_attribute", "cpp_attribute")}
        values = evaluate_names(found, Path(work))
    for kind, table in values.items():
        if kind == "builtin" and str(data.get("name", "")).endswith("arm"):
            table = {k: v for k, v in table.items() if not k.startswith("__builtin_ia32_")}
        before = len(data.get("has_" + kind, {}))
        data["has_" + kind] = dict(sorted(table.items()))
        echo(f"has_{kind}: {before} -> {len(table)}")
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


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
    old = None
    if (out / "profile.json").exists():
        try:
            old = json.loads((out / "profile.json").read_text(encoding="utf-8"))
        except ValueError:
            old = None
    if reuse_sysroot and (out / "sysroot").is_dir() and old is not None and old.get("format") == FORMAT:
        files, size, skipped = old["sysroot_files"], old["sysroot_bytes"], old["sysroot_skipped"]
        case_map = old.get("case_map", {})
    else:
        # (a sysroot of format 1 skipped the case collisions: it is copied again)
        files, size, skipped, case_map = copy_sysroot(angle, out / "sysroot", out)
    t2 = time.time()
    found = query_names(out / "sysroot", list(scan))
    has = evaluate_names(found, out)
    per_std = std_predefined(builtins)
    asserted = assertions()
    profile = {
        "format": FORMAT,
        "name": out.name,
        "compiler": version,
        "libc": glibc,
        "std": STD,
        "language": "c",
        "predefined": builtins,
        "predefined_note": "cpp -dM -E -std=%s -x c /dev/null -nostdinc (order: as printed by -dM)" % STD,
        "std_predefined": per_std,
        "std_predefined_note": "per standard: the difference from 'predefined' (cpp -dM -E -std=<GCC spelling> "
                               "-x c /dev/null -nostdinc); spellings: %s" % STD_SPELLING,
        "assertions": asserted,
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
        "type_layout": type_layout_from_macros(builtins),
        "type_layout_note": "[size, alignment] in bytes for sizeof / _Alignof / offsetof in constant expressions: "
                            "sizes from the __SIZEOF_*__ macros, alignment = size (System V x86_64)",
        "sysroot": "sysroot",
        "sysroot_files": files,
        "sysroot_bytes": size,
        "sysroot_skipped": skipped,
        "case_map": case_map,
    }
    (out / "profile.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False), encoding="utf-8")
    t3 = time.time()
    echo("compiler        :", version)
    echo("libc            :", glibc)
    echo("predefined      : %d macros (%d with stdc-predef.h); per standard: %s" % (
        len(builtins), len(with_predef),
        ", ".join("%s -%d/+%d" % (k, len(v["undef"]), len(v["define"])) for k, v in per_std.items())))
    echo("assertions      :", " ".join(asserted))
    echo("case map        : %d headers in %s/ (names that differ only in case)" % (len(case_map), CASE_DIR))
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

