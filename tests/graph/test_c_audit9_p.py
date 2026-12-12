"""Regressions for the ninth independent audit of the C analysis, Maker P's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.5): `#pragma GCC|clang diagnostic` (D-P1), the order of -Wstrict-prototypes
against Sema's errors (P2), `__arithmetic_fence` and the builtin tables (P3), the UTF-8 `.i` test (P4) and the cp932
console (P5).  Every expectation is the place Clang 18.1.8 reports (-std=c17; GNU mode without, strict mode with
-pedantic-errors)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[2] / "src")
RUN = """
import json, re, sys
from pathlib import Path
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
out = []
for name in json.load(open(sys.argv[1])):
    p = Path(name).resolve()
    try:
        build_c_graph(analyze_c_unit(p, include_dirs=[p.parent], root=p.parent, gnu_extensions=sys.argv[2] == "gnu"),
                      root=p.parent)
        out.append(None)
    except Exception as e:
        m = re.search(r":(\\d+):(\\d+): ", str(e))
        out.append(f"{m[1]}:{m[2]}" if m else "?" + str(e)[:80])
print(json.dumps(out))
"""
X86, ARM, A64 = "x86_64-linux-gnu", "arm-linux-gnueabihf", "aarch64-linux-gnu"


def first_errors(tmp_path, texts, mode, target=X86):
    """Orion's first error ("line:col") or None for each of ``texts`` (one fresh process: the builtin tables read
    ORION_CLANG_TARGET when the analysis starts)."""
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{target[:3]}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{target[:3]}_{len(texts)}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
PRAGMA_CASES = [
    ('#pragma GCC diagnostic error "-Wpointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#define ID(x) x\nID(_Pragma("GCC diagnostic error \\"-Wpointer-arith\\"") int f(void *p) { return *(char *)(p + 1); })\n', "2:92", "2:92"),
    ('#pragma GCC diagnostic error "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#pragma GCC diagnostic push\n#pragma GCC diagnostic error "-Wpointer-arith"\n#pragma GCC diagnostic pop\nint f(void *p) { return *(char *)(p + 1); }\n', None, "4:37"),
    ('#pragma clang diagnostic error "-Wpointer-arith"\n#pragma clang diagnostic ignored "-Wpointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-arith"\n#pragma clang diagnostic warning "-Wpointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "3:37", "3:37"),
    ('int f(void *p) { return *(char *)(p + 1); }\n#pragma GCC diagnostic error "-Wpointer-arith"\nint g(void *p) { return *(char *)(p - 1); }\n', "3:37", "1:37"),
    ('#pragma GCC diagnostic error "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', "2:20", "2:20"),
    ('#pragma GCC diagnostic ignored "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', "2:20", "2:20"),
    ('#pragma GCC diagnostic error "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', "2:28", "2:28"),
    ('int g(void) { int x; char *p = &x; return p != 0; }\n', None, "1:28"),
    ('#pragma GCC diagnostic error "-Wimplicit-function-declaration"\nint g(void) { return h(1); }\n', "2:22", "2:22"),
    ('#pragma GCC diagnostic ignored "-Wimplicit-function-declaration"\nint g(void) { return h(1); }\n', None, None),
    ('#pragma GCC diagnostic error "-Wreturn-type"\nint g(int x) { if (x) return 1; }\n', "2:33", "2:33"),
    ('#pragma GCC diagnostic error "-Wreturn-type"\nint g(void) { return; }\n', "2:15", "2:15"),
    ('#pragma GCC diagnostic error "-Wdiv-by-zero"\nint g(int x) { return x / 0; }\n', "2:25", "2:25"),
    ('#pragma GCC diagnostic error "-Wdivision-by-zero"\nint g(int x) { return x % 0; }\n', "2:25", "2:25"),
    ('#pragma GCC diagnostic error "-Wshift-count-overflow"\nint g(int x) { return x << 40; }\n', "2:25", "2:25"),
    ('#pragma GCC diagnostic error "-Wshift-count-negative"\nint g(int x) { return x >> -1; }\n', "2:25", "2:25"),
    ('#pragma GCC diagnostic error "-Wfoo-bar"\nint g(void) { return 0; }\n', None, "1:30"),
    ('#pragma GCC diagnostic error "-Wpointer-arith"\n#pragma GCC diagnostic error "-Wno-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "3:37", "2:30"),
    ('#pragma GCC diagnostic error "-Wpedantic"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#pragma GCC diagnostic error "-Wgnu"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#pragma GCC diagnostic push\n#pragma GCC diagnostic error "-Wpointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n#pragma GCC diagnostic pop\n', "3:37", "3:37"),
    ('#pragma GCC diagnostic error "-Wincompatible-function-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-function-pointer-types"\nvoid (*q)(int); void h(char *);\nvoid g(void) { q = h; }\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wincompatible-function-pointer-types"\nvoid (*q)(int); void h(char *);\nvoid g(void) { q = h; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wint-conversion"\nint g(void) { int x = "a"; return x; }\n', "2:19", "2:19"),
    ('#pragma GCC diagnostic ignored "-Wint-conversion"\nint g(void) { int x = "a"; return x; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wreturn-type"\nvoid g(void) { return 1; }\n', "2:16", "2:16"),
    ('#pragma GCC diagnostic error "-Wextra"\nint g(void) { return 1 << 33; }\n', None, None),
    ('#pragma GCC diagnostic error "foo"\nint x;\n', None, "1:30"),
    ('#pragma GCC diagnostic error\nint x;\n', "1:29", "1:29"),
    ('#pragma GCC diagnostic bogus "-Wall"\nint x;\n', None, "1:30"),
    ('#pragma GCC diagnostic pop\nint x;\n', None, "1:27"),
    ('#pragma GCC diagnostic error "-Wunknown-thing"\nint x;\n', None, "1:30"),
    ('#pragma GCC diagnostic error -Wall\nint x;\n', "1:30", "1:30"),
    ('#pragma GCC diagnostic push extra\nint x;\n', None, "1:29"),
    ('#pragma GCC diagnostic error "-Wall" extra\nint x;\n', None, "1:38"),
    ('#pragma GCC diagnostic error ""\nint x;\n', None, "1:30"),
    ('#pragma GCC diagnostic error "-W"\nint x;\n', None, "1:30"),
    ('#pragma GCC diagnostic error "-Werror=all"\nint x;\n', None, "1:30"),
    ('#pragma clang diagnostic ignored "-Wno-all"\nint x;\n', None, "1:34"),
    ('#pragma GCC diagnostic ignored "-Wunused-parameter"\n#pragma GCC diagnostic ignored "-Wpointer-arith"\n#pragma GCC diagnostic warning "-Weverything"\nint x;\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wformat=2"\nint x;\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wunused-but-set-variable"\n#pragma GCC diagnostic ignored "-Wmaybe-uninitialized"\nint x;\n', None, "2:32"),
    ('#pragma GCC diagnostic ignored "-Wdeprecated-declarations"\n#pragma GCC diagnostic ignored "-Wcast-function-type"\nint x;\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wpedantic"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic error "-Wincompatible-pointer-types-discards-qualifiers"\nint g(const char *c) { char *p = c; return p != 0; }\n', "2:30", "2:30"),
    ('#pragma GCC diagnostic error "-Wpointer-sign"\nint g(unsigned *u) { int *i = u; return i != 0; }\n', "2:27", "2:27"),
    ('#pragma GCC diagnostic error "-Wcompare-distinct-pointer-types"\nint g(int *a, char *b) { return a == b; }\n', "2:35", "2:35"),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nvoid (*q)(int); void h(char *);\nvoid g(void) { q = h; }\n', "3:18", "3:18"),
    ('#pragma clang diagnostic ignored "-Wint-conversion"\nint *g(int x) { return x; }\n', None, None),
    ('#pragma clang diagnostic ignored "-Wreturn-type"\nint g(void) { return; }\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-arith"\nunsigned long g(void) { return sizeof(void); }\n', "2:32", "2:32"),
    ('#pragma clang diagnostic error "-Weverything"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#pragma clang diagnostic error "-Wall"\nint g(int x) { while (x) x--; }\n', "2:31", "2:31"),
    ('#pragma clang diagnostic error "-Wall"\nint g(int x) { return x / 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wdivision-by-zero"\nint g(int x) { if (0) { return x / 0; } return x; }\n', None, None),
    ('#pragma clang diagnostic error "-Wdivision-by-zero"\nint g(int x) { return x; x / 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wdivision-by-zero"\n#include <stdlib.h>\nint g(int x) { abort(); return x / 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wdivision-by-zero"\nint a = 1 / 0;\n', "2:11", "2:11"),
    ('#pragma clang diagnostic error "-Wshift-count-overflow"\nint g(int x) { x <<= 32; return x; }\n', "2:18", "2:18"),
    ('#pragma clang diagnostic error "-Wshift-count-overflow"\nint g(char x) { return x << 31; }\n', None, None),
    ('#pragma clang diagnostic error "-Wshift-count-overflow"\nlong g(long x) { return x << 40; }\n', None, None),
    ('#pragma clang diagnostic error "-Wshift-count-overflow"\nlong long g(void) { return 1LL << 64; }\n', "2:32", "2:32"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(void) { for (;;) {} }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint main(void) { }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { switch (x) { case 1: return 1; default: return 2; } }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { switch (x) { case 1: return 1; } }\n', "2:49", "2:49"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { if (x) return 1; else return 2; }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\n#include <stdlib.h>\nint g(int x) { if (x) return 1; abort(); }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { x++; }\nint h(void) { int *p = 1; return 0; }\n', "2:21", "2:21"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { x++; int *p = 1; }\n', "2:26", "2:26"),
    ('#pragma clang diagnostic push\n#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { x++; }\n#pragma clang diagnostic pop\nint h(int x) { x++; }\n', "3:21", "3:21"),
    ('int g(int x) {\n#pragma clang diagnostic error "-Wdivision-by-zero"\n  return x / 0;\n}\n', "3:12", "3:12"),
    ('#define P _Pragma("clang diagnostic error \\"-Wdivision-by-zero\\"")\nint g(int x) { P return x / 0; }\n', "2:27", "2:27"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nstruct S { int a; };\nstruct S g(int x) { x++; }\n', "3:26", "3:26"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { goto out; out: return x; }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(int x) { do { x++; } while (1); }\n', None, None),
    ('#pragma clang diagnostic error "-Wreturn-type"\nstatic inline int g(int x) { while (x < 3) x++; }\n', "2:49", "2:49"),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint g(x) int x; { return; }\n', "2:19", "2:19"),
    ('#pragma GCC diagnostic error "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', "2:20", "2:20"),
    ('#pragma GCC diagnostic error "-Wint-conversion"\n#pragma GCC diagnostic ignored "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wint-conversion"\n#pragma GCC diagnostic warning "-Wint-conversion"\n#pragma GCC diagnostic error "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', "4:20", "4:20"),
    ('#pragma GCC diagnostic ignored "-Wint-conversion"\n#pragma GCC diagnostic error "-Wint-conversion"\n#pragma GCC diagnostic error "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', "4:20", "4:20"),
    ('#pragma GCC diagnostic ignored "-Wint-conversion"\n#pragma GCC diagnostic ignored "-Wint-conversion"\n#pragma GCC diagnostic ignored "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wint-conversion"\n#pragma GCC diagnostic warning "-Wint-conversion"\n#pragma GCC diagnostic warning "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wint-conversion"\n#pragma GCC diagnostic error "-Wint-conversion"\n#pragma GCC diagnostic ignored "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wint-conversion"\n#pragma GCC diagnostic ignored "-Wint-conversion"\n#pragma GCC diagnostic warning "-Wint-conversion"\nint g(void) { int *p = 1; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', "2:28", "2:28"),
    ('#pragma GCC diagnostic error "-Wincompatible-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wincompatible-pointer-types"\n#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\n#pragma GCC diagnostic error "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', "4:28", "4:28"),
    ('#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\n#pragma GCC diagnostic error "-Wincompatible-pointer-types"\n#pragma GCC diagnostic error "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', "4:28", "4:28"),
    ('#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\n#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\n#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\n#pragma GCC diagnostic error "-Wincompatible-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\n#pragma GCC diagnostic ignored "-Wincompatible-pointer-types"\n#pragma GCC diagnostic warning "-Wincompatible-pointer-types"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, None),
    ('#pragma GCC diagnostic error "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "2:37", "2:37"),
    ('#pragma GCC diagnostic error "-Wgnu-pointer-arith"\n#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic error "-Wgnu-pointer-arith"\n#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\n#pragma GCC diagnostic error "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "4:37", "4:37"),
    ('#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\n#pragma GCC diagnostic error "-Wgnu-pointer-arith"\n#pragma GCC diagnostic error "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', "4:37", "4:37"),
    ('#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\n#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\n#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\n#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\n#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\n#pragma GCC diagnostic error "-Wgnu-pointer-arith"\n#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\n#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"\n#pragma GCC diagnostic warning "-Wgnu-pointer-arith"\nint f(void *p) { return *(char *)(p + 1); }\n', None, None),
    ('#pragma clang diagnostic error "-Wall"\nint g(int *a, char *b) { return a == b; }\n', None, "2:35"),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nint g(int *a, char *b) { return a == b; }\n', None, "2:35"),
    ('#pragma clang diagnostic error "-Wcomment"\nint g(int c, int *a) { return c ? a : 1; }\n', "2:31", "2:33"),
    ('#pragma clang diagnostic error "-Wmost"\nint g(int c, int *a) { return c ? a : 1; }\n', "2:31", "2:33"),
    ('#pragma clang diagnostic error "-Wextra-tokens"\nint g(int x) { return x / 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-arith"\nint g(int x) { return x / 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-pointer-arith"\nint g(const char *c) { char *p = c; return p != 0; }\n', None, "2:30"),
    ('#pragma clang diagnostic error "-Wvla"\nint g(const char *c) { char *p = c; return p != 0; }\n', None, "2:30"),
    ('#pragma clang diagnostic error "-Wimplicit"\nchar s[2] = "abc";\n', None, "2:13"),
    ('#pragma clang diagnostic error "-Wc99-extensions"\nint g(int x) { x++; }\n', None, None),
    ('#pragma clang diagnostic error "-Wint-conversion"\nint g(int x) { x++; }\n', None, None),
    ('#pragma clang diagnostic error "-Wconversion"\nvoid (*q)(int); void h(char *); void g(void) { q = h; }\n', "2:50", "2:50"),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid (*q)(int); void h(char *); void g(void) { q = h; }\n', "2:50", "2:50"),
    ('#pragma clang diagnostic error "-Wformat"\nint f(void *p) { return *(char *)(p + 1); }\n', None, "2:37"),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nint f(void *p) { return *(char *)(p + 1); }\n', None, "2:37"),
    ('#pragma clang diagnostic error "-Wgnu"\nint *g(int x) { return x; }\n', "2:24", "2:24"),
    ('#pragma clang diagnostic error "-Wall"\nint g(void) { return h(1); }\n', "2:22", "2:22"),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nint g(void) { return h(1); }\n', "2:22", "2:22"),
    ('#pragma clang diagnostic error "-Wcomment"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, "2:28"),
    ('#pragma clang diagnostic error "-Wmost"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, "2:28"),
    ('#pragma clang diagnostic error "-Wextra-tokens"\nint g(int (*a)(void), int (*b)(void)) { return a < b; }\n', None, "2:50"),
    ('#pragma clang diagnostic error "-Wpointer-arith"\nint g(int (*a)(void), int (*b)(void)) { return a < b; }\n', None, "2:50"),
    ('#pragma clang diagnostic error "-Wgnu-pointer-arith"\nint g(int *a) { return a == 1; }\n', None, "2:26"),
    ('#pragma clang diagnostic error "-Wvla"\nint g(int *a) { return a == 1; }\n', None, "2:26"),
    ('#pragma clang diagnostic error "-Wimplicit"\nint g(unsigned *u) { int *i = u; return i != 0; }\n', None, "2:27"),
    ('#pragma clang diagnostic error "-Wc99-extensions"\nint g(int c, int *a, char *b) { return *(c ? a : b); }\n', "2:40", "2:44"),
    ('#pragma clang diagnostic error "-Wint-conversion"\nint g(int c, int *a, char *b) { return *(c ? a : b); }\n', "2:40", "2:44"),
    ('#pragma clang diagnostic error "-Wconversion"\nint g(void) { return; }\n', "2:15", "2:15"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint g(void) { return; }\n', "2:15", "2:15"),
    ('#pragma clang diagnostic error "-Wformat"\nvoid h(void); void g(void) { return h(); }\n', None, "2:30"),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nvoid h(void); void g(void) { return h(); }\n', None, "2:30"),
    ('#pragma clang diagnostic error "-Wgnu"\nint g(int x) { return x << 40; }\n', None, None),
    ('#pragma clang diagnostic error "-Wall"\nint g(int x) { return x >> -1; }\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nint g(int x) { return x >> -1; }\n', None, None),
    ('#pragma clang diagnostic error "-Wcomment"\nunsigned long f(void) { return sizeof(void); }\n', None, "2:32"),
    ('#pragma clang diagnostic error "-Wmost"\nunsigned long f(void) { return sizeof(void); }\n', None, "2:32"),
    ('#pragma clang diagnostic error "-Wextra-tokens"\nunion U { int a; }; union U g(int x) { return (union U)x; }\n', None, "2:47"),
    ('#pragma clang diagnostic error "-Wpointer-arith"\nunion U { int a; }; union U g(int x) { return (union U)x; }\n', None, "2:47"),
    ('#pragma clang diagnostic error "-Wgnu-pointer-arith"\nvoid g(void) { return 1; }\n', "2:16", "2:16"),
    ('#pragma clang diagnostic error "-Wvla"\nvoid g(void) { return 1; }\n', "2:16", "2:16"),
    ('#pragma clang diagnostic error "-Wimplicit"\nint g(void *a) { return *a; }\n', "2:25", "2:25"),
    ('#pragma clang diagnostic error "-Wall"\nint g(int c) { return c; } int (*pp)(int) = (int (*)(int))g; void *vv = &g;\n', None, "2:68"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint g(int c) { return c; } int (*pp)(int) = (int (*)(int))g; void *vv = &g;\n', "2:68", "2:68"),
    ('#pragma clang diagnostic error "-Wgnu"\nint *g(int c, int *a) { return c ? a : 1; }\n', None, "2:34"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nvoid g(_Complex int *z) { (*z)++; }\n', None, "2:17"),
    ('#pragma clang diagnostic error "-Wall"\nenum E { A = 0x100000000 };\n', None, "2:10"),
    ('#pragma clang diagnostic error "-Wpedantic"\nenum E { A = 0x100000000 };\n', "2:10", "2:10"),
    ('#pragma clang diagnostic error "-Wgnu"\nstruct F { int n; int a[]; } f = {1, {2}};\n', "2:38", "2:38"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nstruct F { int n; int a[]; }; struct G { int x; struct F f; }; struct F arr[2];\n', None, "2:58"),
    ('#pragma clang diagnostic error "-Wall"\nint h(void); char *g(void) { return (char *)(h + 1); }\n', None, "2:48"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint h(void); char *g(void) { return (char *)(h + 1); }\n', "2:48", "2:48"),
    ('#pragma clang diagnostic error "-Wgnu"\nint g(void *p) { return p == g; }\n', None, "2:27"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nconst int k = 2; int a[k];\n', None, "2:22"),
    ('#pragma clang diagnostic error "-Wall"\nvoid g(void *p) { p += 1; }\n', None, "2:21"),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid g(void *p) { p += 1; }\n', "2:21", "2:21"),
    ('#pragma clang diagnostic error "-Wgnu"\nvoid f(float); void f(x) float x; {}\n', None, "2:32"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\n_Noreturn int main(void) { for (;;); }\n', None, "2:1"),
    ('#pragma clang diagnostic error "-Wall"\nint main(int a, ...) { return 0; }\n', None, "2:5"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint main(int a, ...) { return 0; }\n', None, "2:5"),
    ('#pragma clang diagnostic error "-Wgnu"\nstruct S { int a; }; struct S g(struct S s) { return (struct S)s; }\n', None, "2:54"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nstruct F { int n; int a[]; }; struct G { struct F f; int x; };\n', None, "2:51"),
    ('#pragma clang diagnostic error "-Wall"\nvoid h(void); int g(int c) { c ? h() : 1; return 0; }\n', None, "2:34"),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid h(void); int g(int c) { c ? h() : 1; return 0; }\n', "2:34", "2:34"),
    ('#pragma clang diagnostic error "-Wgnu"\nint g(int *p) { return p < 0; }\n', None, "2:26"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nint *g(int c, int *a, char *b) { return c ? a : b; }\n', None, "2:43"),
    ('#pragma clang diagnostic error "-Wall"\nvoid h(void); unsigned long g(void) { return sizeof(h); }\n', None, "2:52"),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid h(void); unsigned long g(void) { return sizeof(h); }\n', "2:52", "2:52"),
    ('#pragma clang diagnostic error "-Wgnu"\nstatic int s; inline int g(void) { return s; }\n', None, "2:43"),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nchar s[2] = "abc";\n', None, "2:13"),
    ('#pragma clang diagnostic error "-Wall"\nint g(void *p) { return ((char*)p)[0] + (*(void**)p)[0]; }\n', "2:39", "2:53"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint g(void *p) { return ((char*)p)[0] + (*(void**)p)[0]; }\n', "2:53", "2:53"),
    ('#pragma clang diagnostic error "-Wgnu"\nvoid *g(void) { return (void *)g; }\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-empty-initializer"\nvoid g(void *p) { p++; }\n', None, "2:20"),
    ('#pragma clang diagnostic error "-Wall"\nlong g(void *p, void *q) { return p - q; }\n', None, "2:37"),
    ('#pragma clang diagnostic error "-Wpedantic"\nlong g(void *p, void *q) { return p - q; }\n', "2:37", "2:37"),
    ('#pragma clang diagnostic error "-Wgnu"\nvoid g(void *a) { (void)*a; }\n', None, "2:25"),
    ('#pragma clang diagnostic ignored "-Wall"\n#pragma clang diagnostic error "-Wno-such"\nint g(int x) { x++; }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic error "-Wno-such"\nint g(int x) { x++; }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\n#pragma clang diagnostic error "-Wno-such"\nvoid (*q)(int); void h(char *); void g(void) { q = h; }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic error "-Wno-such"\nint f(void *p) { return *(char *)(p + 1); }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wall"\n#pragma clang diagnostic error "-Wno-such"\nint *g(int x) { return x; }\n', "3:24", "2:32"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic error "-Wno-such"\nint *g(int x) { return x; }\n', "3:24", "2:32"),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\n#pragma clang diagnostic error "-Wno-such"\nint g(void) { return h(1); }\n', "3:22", "2:32"),
    ('#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic error "-Wno-such"\nint g(void) { int x; char *p = &x; return p != 0; }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wall"\n#pragma clang diagnostic error "-Wno-such"\nint g(void) { return; }\n', None, "2:32"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic error "-Wno-such"\nint g(void) { return; }\n', "3:15", "2:32"),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\n#pragma clang diagnostic error "-Wno-such"\nvoid g(void) { return 1; }\n', "3:16", "2:32"),
    ('#pragma clang diagnostic error "-Wc23-extensions"\nvoid f(void) { void *p = &&l; l: (void)p; }\n', None, "2:26"),
    ('#pragma clang diagnostic error "-Wgnu"\nvoid f(void) { void *p = &&l; l: (void)p; }\n', "2:26", "2:26"),
    ('#pragma clang diagnostic error "-Wc2x-extensions"\nint x; unsigned long a = _Alignof(x);\n', None, "2:26"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic ignored "-Wc23-extensions"\n#pragma clang diagnostic ignored "-Wextra-semi"\nint x; unsigned long a = _Alignof(x);\n', None, None),
    ('#pragma clang diagnostic error "-Weverything"\nvoid f(void) { __auto_type x = 1; (void)x; }\n', "2:16", "2:16"),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid f(void) { __auto_type x = 1; (void)x; }\n', "2:16", "2:16"),
    ('#pragma clang diagnostic error "-Wextra-semi"\n[[maybe_unused]] int a;\n', None, "2:1"),
    ('#pragma clang diagnostic error "-Wzero-length-array"\n[[maybe_unused]] int a;\n', None, "2:1"),
    ('#pragma clang diagnostic error "-Wgnu-designator"\nvoid f(int x) { switch (x) { case 1 ... 2: break; } }\n', None, "2:37"),
    ('#pragma clang diagnostic error "-Wc23-extensions"\n_Complex int a;\n', None, "2:10"),
    ('#pragma clang diagnostic error "-Wgnu"\n_Complex int a;\n', "2:10", "2:10"),
    ('#pragma clang diagnostic error "-Wc2x-extensions"\nint a[2] = {};\n', "2:12", "2:12"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic ignored "-Wc23-extensions"\n#pragma clang diagnostic ignored "-Wextra-semi"\nint a[2] = {};\n', None, None),
    ('#pragma clang diagnostic error "-Weverything"\nstruct S {};\n', "2:1", "2:1"),
    ('#pragma clang diagnostic error "-Wpedantic"\nstruct S {};\n', "2:1", "2:1"),
    ('#pragma clang diagnostic error "-Wextra-semi"\nstruct S { int a;; };\n', "2:18", "2:18"),
    ('#pragma clang diagnostic error "-Wzero-length-array"\nstruct S { int a;; };\n', None, "2:18"),
    ('#pragma clang diagnostic error "-Wgnu-designator"\nenum F : int { A };\n', None, "2:8"),
    ('#pragma clang diagnostic error "-Wc23-extensions"\nint f();\n', None, "2:6"),
    ('#pragma clang diagnostic error "-Wgnu"\nint f();\n', None, "2:6"),
    ('#pragma clang diagnostic error "-Wc2x-extensions"\nvoid f(void) { goto l; l: }\n', "2:27", "2:27"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic ignored "-Wc23-extensions"\n#pragma clang diagnostic ignored "-Wextra-semi"\nvoid f(void) { goto l; l: }\n', None, None),
    ('#pragma clang diagnostic error "-Weverything"\nunsigned long a = __builtin_offsetof(struct { int x; }, x);\n', "2:38", "2:38"),
    ('#pragma clang diagnostic error "-Wpedantic"\nunsigned long a = __builtin_offsetof(struct { int x; }, x);\n', "2:38", "2:38"),
    ('#pragma clang diagnostic error "-Wextra-semi"\nstruct P { int x; } p = { x: 1 };\n', None, "2:27"),
    ('#pragma clang diagnostic error "-Wzero-length-array"\nstruct P { int x; } p = { x: 1 };\n', None, "2:27"),
    ('#pragma clang diagnostic error "-Wgnu-designator"\nint f(int x) { return x ?: 1; }\n', None, "2:26"),
    ('#pragma clang diagnostic error "-Wc23-extensions"\nint a[3] = { [0 ... 1] = 1 };\n', None, "2:17"),
    ('#pragma clang diagnostic error "-Wgnu"\nint a[3] = { [0 ... 1] = 1 };\n', "2:17", "2:17"),
    ('#pragma clang diagnostic error "-Wc2x-extensions"\n_Static_assert(1);\n', "2:17", "2:17"),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic ignored "-Wc23-extensions"\n#pragma clang diagnostic ignored "-Wextra-semi"\n_Static_assert(1);\n', None, None),
    ('#pragma clang diagnostic error "-Weverything"\nint f(void) { return ({ 1; }); }\n', "2:23", "2:23"),
    ('#pragma clang diagnostic error "-Wpedantic"\nint f(void) { return ({ 1; }); }\n', "2:23", "2:23"),
    ('#pragma clang diagnostic error "-Wextra-semi"\nint a[0];\n', None, "2:7"),
    ('#pragma clang diagnostic error "-Wzero-length-array"\nint a[0];\n', "2:7", "2:7"),
    ('int __builtin_abs() { return 0; }\n', "1:5", "1:18"),
    ('int f(void){ return 0; } int f() { return 1; }\n', "1:30", "1:31"),
    ('int f(void); int f() { return 1; }\n', None, "1:19"),
    ('int f(int); int f() { return 1; }\n', "1:17", "1:18"),
    ('int f() { return 1; } int f(void);\n', None, "1:6"),
    ('int f(); int f(); long f();\n', "1:24", "1:6"),
    ('int f(); char f();\n', "1:15", "1:6"),
    ('void g() {} int g() {return 0;}\n', "1:17", "1:7"),
    ('int x(); int x;\n', "1:14", "1:6"),
    ('struct S { int a; }; struct S f(); int f() {return 0;}\n', "1:40", "1:32"),
    ('int printf() { return 0; }\n', None, "1:11"),
    ('int malloc() { return 0; }\n', None, "1:11"),
    ('int f() { return 1; }\nint f(int a) { return a; }\n', "2:5", "1:6"),
    ('void f(); void f(int,...); \n', "1:16", "1:7"),
    ('int main() { return 0; }\nint main;\n', "2:5", "1:9"),
    ('int abs(), abs(int);\n', None, "1:8"),
    ('extern int __builtin_abs(); int q;\n', None, "1:25"),
    ('int __builtin_abs;\nint f();\n', "1:5", "1:5"),
    ('typedef int T; int T() { return 0; }\n', "1:20", "1:21"),
    ('static int f(); int f() { return 0; }\n', None, "1:13"),
    ('int f() { return 0; } int f() { return 1; }\n', "1:27", "1:6"),
    ('int g(); int g(int a, int b) { return a; }\nint g();\n', None, "1:6"),
    ('extern int h(); int h = 1;\n', "1:21", "1:13"),
    ('int (*fp)(); int fp2(void);\n', None, "1:10"),
    ('int __builtin_memcpy() { return 0; }\n', "1:5", "1:21"),
    ('void *memcpy() { return 0; }\n', None, "1:13"),
    ('int sin() { return 0; }\n', None, "1:8"),
    ('typedef int T; T f() { return 0; } int T();\n', "1:40", "1:19"),
    ('int a(); int b() { return a(); } int a() { return 1; } int a;\n', "1:60", "1:6"),
    ('int f(void) { return 0; } int f(void) { return 1; } int g();\n', "1:31", "1:31"),
    ('int f(int); int f(a, b) int a, b; { return a; }\n', "1:17", "1:17"),
    ('int f(int); int f(); int f() { return 1; }\n', "1:26", "1:18"),
    ('int f() { return 1; } int f(int);\n', None, "1:6"),
    ('int f(a) int a; { return 1; } int f(int, int);\n', "1:35", "1:35"),
    ('int f(int); int f() { return 1; }\n', "1:17", "1:18"),
    ('int f(void); int f() { return 1; }\n', None, "1:19"),
    ('int f(int,...); int f() { return 1; }\n', "1:21", "1:22"),
    ('int f(int); int f(a) int a; { return a; }\n', None, None),
    ('int f(float); int f(a) float a; { return 1; }\n', None, "1:30"),
    ('int f(); int f() { return 1; }\n', None, "1:6"),
    ('int f(char); int f(a) char a; { return 1; }\n', None, "1:28"),
    ('int f(int, int); int f() { return 1; }\n', "1:22", "1:23"),
]

# (source, {target: (GNU first error, strict first error)}): line:col as Clang 18.1.8 reports it
BUILTIN_CASES = [
    ('float g(float f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:27', '1:27')}),
    ('double g(double f) { return __arithmetic_fence(f) * 2.0; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:29', '1:29')}),
    ('long double g(long double f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:39', '1:39')}),
    ('int g(int f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': ('1:43', '1:43'), 'aarch64-linux-gnu': ('1:43', '1:43'), 'arm-linux-gnueabihf': ('1:23', '1:23')}),
    ('int g(int *f) { return __arithmetic_fence(f) != 0; }\n', {'x86_64-linux-gnu': ('1:44', '1:44'), 'aarch64-linux-gnu': ('1:44', '1:44'), 'arm-linux-gnueabihf': ('1:24', '1:24')}),
    ('float g(void) { return __arithmetic_fence(); }\n', {'x86_64-linux-gnu': ('1:43', '1:43'), 'aarch64-linux-gnu': ('1:43', '1:43'), 'arm-linux-gnueabihf': ('1:24', '1:24')}),
    ('float g(float a, float b) { return __arithmetic_fence(a, b); }\n', {'x86_64-linux-gnu': ('1:58', '1:58'), 'aarch64-linux-gnu': ('1:58', '1:58'), 'arm-linux-gnueabihf': ('1:36', '1:36')}),
    ('_Complex float g(_Complex float f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:45', '1:45')}),
    ('typedef float v4 __attribute__((vector_size(16)));\nv4 g(v4 f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('2:21', '2:21')}),
    ('unsigned long g(float f) { return sizeof(__arithmetic_fence(f)); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:42', '1:42')}),
    ('float g(float f) { __typeof__(__arithmetic_fence(f)) x = f; return x; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:31', '1:31')}),
    ('double g(float f) { return _Generic(__arithmetic_fence(f), float: 1.0, default: 2.0); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:37', '1:37')}),
    ('float g(void) { return (float)__arithmetic_fence(1.0f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:31', '1:31')}),
    ('void g(void) { void *p = __arithmetic_fence; (void)p; }\n', {'x86_64-linux-gnu': ('1:26', '1:26'), 'aarch64-linux-gnu': ('1:26', '1:26'), 'arm-linux-gnueabihf': ('1:26', '1:26')}),
    ('struct S { int a; };\nfloat g(struct S s) { return __arithmetic_fence(s); }\n', {'x86_64-linux-gnu': ('2:50', '2:50'), 'aarch64-linux-gnu': ('2:50', '2:50'), 'arm-linux-gnueabihf': ('2:30', '2:30')}),
    ('const float k = 1.0f;\nfloat g(void) { return __arithmetic_fence(k); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('2:24', '2:24')}),
    ('float g(float f) { float *p = __arithmetic_fence(f); return *p; }\n', {'x86_64-linux-gnu': ('1:27', '1:27'), 'aarch64-linux-gnu': ('1:27', '1:27'), 'arm-linux-gnueabihf': ('1:31', '1:31')}),
    ('float g(float f) { int x = __arithmetic_fence(f); return x; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:28', '1:28')}),
    ('float g(float f) { return __arithmetic_fence(f + 1) + __arithmetic_fence(f - 1); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:27', '1:27')}),
    ('double g(double d) { return __arithmetic_fence(d); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:29', '1:29')}),
    ('float g(float f) { __arithmetic_fence(f); return f; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:20', '1:20')}),
    ('float g(float f) { (__arithmetic_fence)(f); return f; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:20', '1:20')}),
    ('float __arithmetic_fence(float);\nfloat g(float f) { return f; }\n', {'x86_64-linux-gnu': ('1:7', '1:7'), 'aarch64-linux-gnu': ('1:7', '1:7'), 'arm-linux-gnueabihf': ('1:7', '1:7')}),
    ('float g(float f) { return sizeof(float[(int)__arithmetic_fence(2.0f)]) > 0 ? f : 0; }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:45', '1:45')}),
    ('_Float16 g(_Float16 f) { return __arithmetic_fence(f); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': ('1:33', '1:33')}),
    ('int g(void) { return __builtin_fprintf(0, "x"); }\n', {'x86_64-linux-gnu': ('1:22', '1:22'), 'aarch64-linux-gnu': ('1:22', '1:22'), 'arm-linux-gnueabihf': ('1:22', '1:22')}),
    ('int g(void *f) { return __builtin_vfscanf(f); }\n', {'x86_64-linux-gnu': ('1:25', '1:25'), 'aarch64-linux-gnu': ('1:25', '1:25'), 'arm-linux-gnueabihf': ('1:25', '1:25')}),
    ('unsigned long g(void) { return __builtin_vectorelements(); }\n', {'x86_64-linux-gnu': ('1:57', '1:57'), 'aarch64-linux-gnu': ('1:57', '1:57'), 'arm-linux-gnueabihf': ('1:57', '1:57')}),
    ('unsigned long g(int x) { return __builtin_vectorelements(x); }\n', {'x86_64-linux-gnu': ('1:57', '1:57'), 'aarch64-linux-gnu': ('1:57', '1:57'), 'arm-linux-gnueabihf': ('1:57', '1:57')}),
    ('typedef int v4 __attribute__((vector_size(16)));\nunsigned long g(v4 x) { return __builtin_vectorelements(x); }\n', {'x86_64-linux-gnu': (None, None), 'aarch64-linux-gnu': (None, None), 'arm-linux-gnueabihf': (None, None)}),
    ('unsigned long g(int a, int b) { return __builtin_vectorelements(a, b); }\n', {'x86_64-linux-gnu': ('1:64', '1:64'), 'aarch64-linux-gnu': ('1:64', '1:64'), 'arm-linux-gnueabihf': ('1:64', '1:64')}),
]


@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_diagnostic_pragmas_and_strict_order(tmp_path, mode):
    # D-P1: error / warning / ignored / push / pop, groups (-Wpointer-arith, -Wall, -Wpedantic ...), _Pragma in a macro
    # argument, the warnings Orion detects only under a promoting pragma (division by zero, shift counts, return
    # type), unknown groups and malformed pragmas (errors with -pedantic-errors) — P2: -Wstrict-prototypes first
    found = first_errors(tmp_path, [text for text, _, _ in PRAGMA_CASES], mode)
    column = 1 if mode == "gnu" else 2
    wrong = [(text, case[column], got) for (text, *rest), case, got in zip(PRAGMA_CASES, PRAGMA_CASES, found)
             if got != case[column]]
    assert not wrong, wrong[:5]


@pytest.mark.parametrize("target", [X86, A64, ARM])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_arithmetic_fence_and_builtin_names(tmp_path, target, mode):
    # P3: __arithmetic_fence (the type of its argument; not on ARM), the builtins that need FILE, __builtin_vectorelements
    found = first_errors(tmp_path, [text for text, _ in BUILTIN_CASES], mode, target)
    column = 0 if mode == "gnu" else 1
    wrong = [(text, expected[target][column], got) for (text, expected), got in zip(BUILTIN_CASES, found)
             if got != expected[target][column]]
    assert not wrong, wrong[:5]


def test_complex_long_double_builtin_types():
    sys.path.insert(0, SRC)
    from orionparser.graph.c_decls import DeclChecks

    class Probe(DeclChecks):
        def __init__(self):
            pass

    types = Probe().builtin_signature_types("XLdXLdXLd", "x86")
    assert types == [("b", "_Complex long double", frozenset())] * 3 or all(
        t is not None and t[1] == "_Complex long double" for t in types), types
    assert Probe().builtin_signature_types("LdXLd", "x86")[1][1] == "_Complex long double"
    assert Probe().builtin_signature_types("XdXd", "x86")[0][1] == "_Complex double"


def test_builtins_unknown_to_the_tables_are_known_now():
    sys.path.insert(0, SRC)
    from orionparser.languages.c import clang_builtins as known

    assert "__builtin_sve_svdup_neonq_s8" in known.AARCH64 and "__builtin_hlsl_create_handle" in known.GENERIC


def test_help_on_a_cp932_console():
    # P5: `python -m orionparser --help` died with UnicodeEncodeError (an em dash) on a cp932 console
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="cp932", PYTHONUTF8="0")
    run = subprocess.run([sys.executable, "-X", "utf8=0", "-m", "orionparser", "--help"], capture_output=True,
                         env=env)
    assert run.returncode == 0, run.stderr[-400:]
    assert b"Multi-language source code analysis engine" in run.stdout
