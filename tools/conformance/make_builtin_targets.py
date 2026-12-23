"""Make the built-in C targets shipped inside the package (src/orionparser/languages/c/builtin_targets/).

    PYTHONUTF8=1 python tools/conformance/make_builtin_targets.py [--musl-tarball FILE] [--clang clang]

Needs once: the musl release tarball (downloaded and checked against the pinned SHA-256 if not given), WSL with
gcc and make (``make install-headers`` generates the arch-specific ``bits/*.h`` and ``alltypes.h``; no GCC file is
copied: musl has its own stddef.h / stdarg.h / limits.h / float.h), and clang (only to print the predefined macros of
the targets: ``clang --target=<triple> -dM -E -std=<std> -x c -``).  Nothing is made from the GNU toolchain's
headers.  The result is written with the macros and per-standard differences, the layout and the has_* tables, in
profile format 2 (see orionparser.languages.c.cpp.target).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gnu_env  # noqa: E402

from orionparser.languages.c.cpp.make_target import (  # noqa: E402
    STD_SPELLING, parse_dm, query_names, evaluate_names, specials)
from orionparser.languages.c.cpp.target import FORMAT  # noqa: E402

OUT = REPO / "src" / "orionparser" / "languages" / "c" / "builtin_targets"
MUSL_VERSION = "1.2.5"
MUSL_URL = "https://musl.libc.org/releases/musl-%s.tar.gz" % MUSL_VERSION
MUSL_SHA256 = "a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4"

# GNU C compatibility level claimed by the built-in targets: what Clang reports for itself, and what the whole
# conformance flow (fetch_c_corpus.py CPP_FLAGS) already forces.  Code takes its portable paths.
GNUC = (("__GNUC__", "4"), ("__GNUC_MINOR__", "2"), ("__GNUC_PATCHLEVEL__", "1"))
# Clang-only names left out of the macro set (the target says "GNU C", not "Clang").
DROP = re.compile(r"^(__clang|__CLANG_|__llvm__$|__FPCLASS_|__MEMORY_SCOPE|__OPENCL|__OBJC|__CONSTANT_CFSTRINGS__$|"
                  r"__FLT16_|__VERSION__$|__GNUC(_MINOR|_PATCHLEVEL)?__$)")

LAYOUT_COMMON = {"_Bool": [1, 1], "void": [1, 1], "function": [1, 1], "enum": [4, 4], "wchar_t": [4, 4],
                 "char": [1, 1], "short": [2, 2], "int": [4, 4], "float": [4, 4]}
TARGETS = {
    "x86_64": {
        "triple": "x86_64-linux-musl",
        "assertions": ["cpu=x86_64", "machine=x86_64", "system=linux", "system=posix", "system=unix"],
        "types": {"char_bits": 8, "char_signed": True, "int_bits": 32, "wchar_bits": 32, "wchar_signed": True,
                  "char16_bits": 16, "char32_bits": 32, "intmax_bits": 64},
        "layout": {"long": [8, 8], "long long": [8, 8], "pointer": [8, 8], "double": [8, 8],
                   "long double": [16, 16], "__int128": [16, 16], "_Float128": [16, 16],
                   "__builtin_va_list": [24, 8]},
        "note": "LP64, System V x86_64: plain char signed, wchar_t int, long double 16 bytes",
    },
    "arm": {
        "triple": "arm-linux-musleabi",
        "assertions": ["cpu=arm", "machine=arm", "system=linux", "system=posix", "system=unix"],
        "types": {"char_bits": 8, "char_signed": False, "int_bits": 32, "wchar_bits": 32, "wchar_signed": False,
                  "char16_bits": 16, "char32_bits": 32, "intmax_bits": 64},
        "layout": {"long": [4, 4], "long long": [8, 8], "pointer": [4, 4], "double": [8, 8],
                   "long double": [8, 8], "__int128": [16, 16], "_Float128": [16, 16],
                   "__builtin_va_list": [4, 4]},
        "note": "ILP32, 32-bit ARM EABI (soft-float ABI of musl's 'arm'): plain char UNSIGNED, wchar_t unsigned "
                "int, long double = double (8 bytes), long long / double aligned to 8",
    },
    "aarch64": {
        "triple": "aarch64-linux-musl",
        "assertions": ["cpu=aarch64", "machine=aarch64", "system=linux", "system=posix", "system=unix"],
        "types": {"char_bits": 8, "char_signed": False, "int_bits": 32, "wchar_bits": 32, "wchar_signed": False,
                  "char16_bits": 16, "char32_bits": 32, "intmax_bits": 64},
        "layout": {"long": [8, 8], "long long": [8, 8], "pointer": [8, 8], "double": [8, 8],
                   "long double": [16, 16], "__int128": [16, 16], "_Float128": [16, 16],
                   "__builtin_va_list": [32, 8]},
        "note": "LP64, AAPCS64 (Linux): plain char UNSIGNED, wchar_t unsigned int, long double = IEEE binary128 "
                "(16 bytes), __builtin_va_list the 32-byte struct __va_list",
    },
}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


def fetch_tarball(path):
    if path is None:
        path = Path(tempfile.gettempdir()) / ("musl-%s.tar.gz" % MUSL_VERSION)
        if not path.exists():
            urllib.request.urlretrieve(MUSL_URL, path)
    path = Path(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != MUSL_SHA256:
        raise SystemExit("%s: SHA-256 %s, expected %s" % (path, digest, MUSL_SHA256))
    return path


def install_headers(tarball, work):
    """``make install-headers`` of musl for every target arch (GNU side); the headers are copied under ``work``."""
    script = ("set -e; d=$(mktemp -d); cd $d; tar xzf '%s'; for a in %s; do cp -r musl-%s m-$a; "
              "(cd m-$a && make ARCH=$a prefix=/usr DESTDIR=$d/out-$a install-headers >/dev/null); "
              "mkdir -p '%s'/$a; cp -r $d/out-$a/usr/include '%s'/$a/include; done; "
              "cp musl-%s/COPYRIGHT '%s'/COPYRIGHT; rm -rf $d") % (
        gnu_env.gnu_path(tarball), " ".join(TARGETS), MUSL_VERSION, gnu_env.gnu_path(work), gnu_env.gnu_path(work),
        MUSL_VERSION, gnu_env.gnu_path(work))
    run([*gnu_env.gnu_prefix(), "sh", "-c", script])


def clang_macros(clang, triple, spelling):
    out = run([clang, "--target=" + triple, "-dM", "-E", "-std=" + spelling, "-x", "c", "-"], input=b"").stdout
    return parse_dm(out.decode())


def keep(head):
    return not DROP.match(head.split("(")[0])


def version_macro(arch):
    return ["__VERSION__", '"4.2.1 Compatible orion-parser builtin target (musl %s, %s)"' % (MUSL_VERSION, arch)]


def macros_for(clang, arch, spelling):
    out = [[h, b] for h, b in clang_macros(clang, TARGETS[arch]["triple"], spelling) if keep(h)]
    out += [list(p) for p in GNUC]
    out.append(version_macro(arch))
    return out


def std_predefined(base, clang, arch):
    base_map = {h.split("(")[0]: (h, b) for h, b in base}
    out = {}
    for name, spelling in STD_SPELLING.items():
        mine = {h.split("(")[0]: (h, b) for h, b in macros_for(clang, arch, spelling)}
        undef = sorted(n for n in base_map if n not in mine)
        define = [[h, b] for n, (h, b) in mine.items() if base_map.get(n) != (h, b)]
        out[name] = {"undef": undef, "define": define}
    return out


def layout(arch):
    out = {k: list(v) for k, v in LAYOUT_COMMON.items()}
    out.update({k: list(v) for k, v in TARGETS[arch]["layout"].items()})
    return out


def make_one(arch, headers, clang, version_line):
    info = TARGETS[arch]
    folder = OUT / arch
    if folder.exists():
        shutil.rmtree(folder)
    dest = folder / "sysroot" / "usr" / "include"
    shutil.copytree(headers / arch / "include", dest)
    files = [p for p in (folder / "sysroot").rglob("*") if p.is_file()]
    base = macros_for(clang, arch, "c17")
    found = query_names(folder / "sysroot", [])
    if arch != "x86_64":        # GCC on x86 answers for x86-only builtins
        found["builtin"] = {n for n in found["builtin"] if "ia32" not in n}
    work = Path(tempfile.mkdtemp(prefix="builtin_has_"))
    has = evaluate_names(found, work)
    shutil.rmtree(work, ignore_errors=True)
    if arch != "x86_64":
        for kind in ("builtin",):
            has[kind] = {n: v for n, v in has[kind].items() if "ia32" not in n}
    profile = {
        "format": FORMAT,
        "name": "builtin:" + arch,
        "builtin": True,
        "clang_target": info["triple"],
        "compiler": "orion-parser builtin target: GNU C 4.2.1 compatible, macros of clang --target=%s (%s)" % (
            info["triple"], version_line),
        "libc": "musl %s (%s, SHA-256 %s)" % (MUSL_VERSION, MUSL_URL, MUSL_SHA256),
        "std": "c17",
        "language": "c",
        "predefined": base,
        "predefined_note": "clang --target=%s -dM -E -std=c17 -x c -, without the Clang-only names (__clang__ ...); "
                           "__GNUC__ 4.2.1 and __VERSION__ set by make_builtin_targets.py" % info["triple"],
        "std_predefined": std_predefined(base, clang, arch),
        "std_predefined_note": "per standard: the difference from 'predefined' (same command with -std=<spelling>); "
                               "spellings: %s" % STD_SPELLING,
        "assertions": info["assertions"],
        "pre_include": "stdc-predef.h",
        "system_dirs": [{"path": "/usr/include", "sysp": 2}],
        "quote_dirs": [],
        "specials": specials(),
        "has_attribute": has["attribute"],
        "has_builtin": has["builtin"],
        "has_c_attribute": has["c_attribute"],
        "has_cpp_attribute": has["cpp_attribute"],
        "types": info["types"],
        "type_layout": layout(arch),
        "type_layout_note": "[size, alignment] in bytes. " + info["note"],
        "sysroot": "sysroot",
        "sysroot_files": len(files),
        "sysroot_bytes": sum(p.stat().st_size for p in files),
        "sysroot_skipped": [],
        "case_map": {},
    }
    (folder / "profile.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                         newline="\n")
    print("%-7s %d macros, %d header files, %d bytes" % (arch, len(base), len(files), profile["sysroot_bytes"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--musl-tarball", type=Path)
    ap.add_argument("--clang", default="clang")
    ap.add_argument("--only", action="append", choices=sorted(TARGETS),
                    help="make only this target (repeatable; default: all)")
    args = ap.parse_args(argv)
    tarball = fetch_tarball(args.musl_tarball)
    version_line = run([args.clang, "--version"]).stdout.decode().splitlines()[0]
    work = Path(tempfile.mkdtemp(prefix="musl_headers_"))
    try:
        install_headers(tarball, work)
        OUT.mkdir(parents=True, exist_ok=True)
        for arch in TARGETS:
            if args.only and arch not in args.only:
                continue
            make_one(arch, work, args.clang, version_line)
        shutil.copyfile(work / "COPYRIGHT", OUT / "COPYRIGHT.musl")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    (OUT / ".gitattributes").write_text("* -text\n", encoding="utf-8", newline="\n")
    print("written:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
