"""Regressions for the ninth independent audit of the C analysis, Maker Y's items (2026-12-13,
docs/specs/c-property-graph-spec.md §12.22.13): the order of an undeclared identifier (Clang's delayed typo
correction) against the GNU `?:` and case range extensions, K&R identifier lists naming keywords or predeclared
types, the macro table of the arm-linux-gnueabihf triple, ARM triples and profiles, and leftovers of the
`#pragma clang diagnostic` and -Wpedantic checks.  Every expectation is the place Clang 18.1.8 reports ("line:col", or
"ok"; -std=c17 -nostdinc; GNU mode -fgnu-keywords, strict mode -pedantic-errors), per target triple."""
import json
import os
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
        out.append("ok")
    except Exception as e:
        m = re.search(r":(\\d+):(\\d+): ", str(e))
        out.append(f"{m[1]}:{m[2]}" if m else "?" + str(e)[:80])
print(json.dumps(out))
"""
TARGETS = {"x86": "x86_64-linux-gnu", "arm": "arm-linux-musleabi", "a64": "aarch64-linux-gnu"}

# (source, {configuration: first error}); configuration = target + G (GNU mode) / P (strict mode)
# R-B: GNU `?:` with an omitted middle operand, case ranges, _Generic, subscripts against a delayed typo
TYPO_ORDER = [
    ('int f(void) { return u ?: 1; }\n', {'a64G': '1:22', 'a64P': '1:25', 'armG': '1:22', 'armP': '1:25', 'x86G': '1:22', 'x86P': '1:25'}),
    ('int f(int p) { return p ?: ({ 1; }); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return ({ p; }) ?: 2; }\n', {'a64G': 'ok', 'a64P': '1:24', 'armG': 'ok', 'armP': '1:24', 'x86G': 'ok', 'x86P': '1:24'}),
    ('int f(int p) { return p ?: p ?: ({ 3; }); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return (p ?: ({ int q = 1; q; })) ?: ({ 4; }); }\n', {'a64G': 'ok', 'a64P': '1:27', 'armG': 'ok', 'armP': '1:27', 'x86G': 'ok', 'x86P': '1:27'}),
    ('int f(int p) { return p ? ({ 1; }) ?: 2 : 3; }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(int p) { return ({ p ?: 1; }); }\n', {'a64G': 'ok', 'a64P': '1:24', 'armG': 'ok', 'armP': '1:24', 'x86G': 'ok', 'x86P': '1:24'}),
    ('int f(void) { struct S { int a; } s; return s ?: 1; }\n', {'a64G': '1:47', 'a64P': '1:48', 'armG': '1:47', 'armP': '1:48', 'x86G': '1:47', 'x86P': '1:48'}),
    ('int f(void) { return (void)0 ?: 1; }\n', {'a64G': '1:30', 'a64P': '1:31', 'armG': '1:30', 'armP': '1:31', 'x86G': '1:30', 'x86P': '1:31'}),
    ('int f(int p) { return p ?: u; }\n', {'a64G': '1:28', 'a64P': '1:26', 'armG': '1:28', 'armP': '1:26', 'x86G': '1:28', 'x86P': '1:26'}),
    ('int f(int p) { return p ?: ({ u; }); }\n', {'a64G': '1:31', 'a64P': '1:26', 'armG': '1:31', 'armP': '1:26', 'x86G': '1:31', 'x86P': '1:26'}),
    ('enum { E = 1 ?: 2 };\n', {'a64G': 'ok', 'a64P': '1:15', 'armG': 'ok', 'armP': '1:15', 'x86G': 'ok', 'x86P': '1:15'}),
    ('enum { E = ({ 1; }) ?: 2 };\n', {'a64G': '1:12', 'a64P': '1:13', 'armG': '1:12', 'armP': '1:13', 'x86G': '1:12', 'x86P': '1:13'}),
    ('int a[1 ?: 2];\n', {'a64G': 'ok', 'a64P': '1:10', 'armG': 'ok', 'armP': '1:10', 'x86G': 'ok', 'x86P': '1:10'}),
    ('int f(int p) { switch (p) { case 1 ?: 2: return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:37', 'armG': 'ok', 'armP': '1:37', 'x86G': 'ok', 'x86P': '1:37'}),
    ('int f(int p) { return p ?: (int[]){ ({ 1; }) }[0]; }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int *p) { return *(p ?: (int*)({ (void*)0; })); }\n', {'a64G': 'ok', 'a64P': '1:29', 'armG': 'ok', 'armP': '1:29', 'x86G': 'ok', 'x86P': '1:29'}),
    ('_Static_assert(0 ?: ({ 1; }), "");\n', {'a64G': '1:21', 'a64P': '1:19', 'armG': '1:21', 'armP': '1:19', 'x86G': '1:21', 'x86P': '1:19'}),
    ('int f(int p) { int x = p ?: ({ return 2; 3; }); return x; }\n', {'a64G': 'ok', 'a64P': '1:27', 'armG': 'ok', 'armP': '1:27', 'x86G': 'ok', 'x86P': '1:27'}),
    ('int f(int p) { return p ? : 1 ? : ({ 2; }); }\n', {'a64G': 'ok', 'a64P': '1:27', 'armG': 'ok', 'armP': '1:27', 'x86G': 'ok', 'x86P': '1:27'}),
    ('#define OM(a,b) ((a) ?: (b))\nint f(int p) { return OM(p, ({ 1; })); }\n', {'a64G': 'ok', 'a64P': '2:23', 'armG': 'ok', 'armP': '2:23', 'x86G': 'ok', 'x86P': '2:23'}),
    ('int f(int p) { return p ?: 1.0f ?: ({ 2; }); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return p /* c */ ? /* c */ : ({ 2; }); }\n', {'a64G': 'ok', 'a64P': '1:43', 'armG': 'ok', 'armP': '1:43', 'x86G': 'ok', 'x86P': '1:43'}),
    ('int g(void); int f(int p) { return g() ?: ({ 2; }); }\n', {'a64G': 'ok', 'a64P': '1:41', 'armG': 'ok', 'armP': '1:41', 'x86G': 'ok', 'x86P': '1:41'}),
    ('int f(int p) { return (u + 1) ?: 2; }\n', {'a64G': '1:24', 'a64P': '1:24', 'armG': '1:24', 'armP': '1:24', 'x86G': '1:24', 'x86P': '1:24'}),
    ('int f(int p) { return sizeof(p ?: ({ 1; })); }\n', {'a64G': 'ok', 'a64P': '1:33', 'armG': 'ok', 'armP': '1:33', 'x86G': 'ok', 'x86P': '1:33'}),
    ('int f(int p) { return _Generic(p ?: ({1;}), int: 1, default: 0); }\n', {'a64G': 'ok', 'a64P': '1:35', 'armG': 'ok', 'armP': '1:35', 'x86G': 'ok', 'x86P': '1:35'}),
    ('int f(int p) { return p ?: __extension__ ({ 1; }); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return __extension__ (p ?: ({ 1; })); }\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int f(int p) { return p ?: ({ int z[({2;})]; 0; }); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return (p ?: 1) = 2; }\n', {'a64G': '1:32', 'a64P': '1:27', 'armG': '1:32', 'armP': '1:27', 'x86G': '1:32', 'x86P': '1:27'}),
    ('int f(int p) { return p ?: "x"; }\n', {'a64G': '1:23', 'a64P': '1:26', 'armG': '1:23', 'armP': '1:26', 'x86G': '1:23', 'x86P': '1:26'}),
    ('int f(int p) { return p + u ?: 1; }\n', {'a64G': '1:27', 'a64P': '1:30', 'armG': '1:27', 'armP': '1:30', 'x86G': '1:27', 'x86P': '1:30'}),
    ('int f(int p) { return u(1) ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:23', 'armG': '1:23', 'armP': '1:23', 'x86G': '1:23', 'x86P': '1:23'}),
    ('int f(int p) { return (u) ?: ({ 1; }); }\n', {'a64G': '1:24', 'a64P': '1:24', 'armG': '1:24', 'armP': '1:24', 'x86G': '1:24', 'x86P': '1:24'}),
    ('int f(int p) { return p ? u : 1 ?: 2; }\n', {'a64G': '1:27', 'a64P': '1:34', 'armG': '1:27', 'armP': '1:34', 'x86G': '1:27', 'x86P': '1:34'}),
    ('int f(int p) { return ({ u; }) ?: 1; }\n', {'a64G': '1:26', 'a64P': '1:24', 'armG': '1:26', 'armP': '1:24', 'x86G': '1:26', 'x86P': '1:24'}),
    ('int f(int p) { return p ?: u ?: 2; }\n', {'a64G': '1:28', 'a64P': '1:26', 'armG': '1:28', 'armP': '1:26', 'x86G': '1:28', 'x86P': '1:26'}),
    ('struct S { int a; }; int f(struct S *s) { return s->b ?: 1; }\n', {'a64G': '1:53', 'a64P': '1:53', 'armG': '1:53', 'armP': '1:53', 'x86G': '1:53', 'x86P': '1:53'}),
    ('int f(int p) { return sizeof(u) ?: 1; }\n', {'a64G': '1:30', 'a64P': '1:30', 'armG': '1:30', 'armP': '1:30', 'x86G': '1:30', 'x86P': '1:30'}),
    ('int f(int p) { return p[u] ?: 1; }\n', {'a64G': '1:25', 'a64P': '1:25', 'armG': '1:25', 'armP': '1:25', 'x86G': '1:25', 'x86P': '1:25'}),
    ('int f(int p) { return (int)u ?: 1; }\n', {'a64G': '1:28', 'a64P': '1:28', 'armG': '1:28', 'armP': '1:28', 'x86G': '1:28', 'x86P': '1:28'}),
    ('int f(int p) { return !u ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int f(int p) { int x = u ?: 1; return x; }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int x = u ?: 1;\n', {'a64G': '1:9', 'a64P': '1:12', 'armG': '1:9', 'armP': '1:12', 'x86G': '1:9', 'x86P': '1:12'}),
    ('int f(int p) { if (u ?: p) return 1; return 0; }\n', {'a64G': '1:20', 'a64P': '1:23', 'armG': '1:20', 'armP': '1:23', 'x86G': '1:20', 'x86P': '1:23'}),
    ('int f(int p) { return u ? 1 : 2; }\n', {'a64G': '1:23', 'a64P': '1:23', 'armG': '1:23', 'armP': '1:23', 'x86G': '1:23', 'x86P': '1:23'}),
    ('int f(int p) { return _Generic(u, int: 1) ?: 1; }\n', {'a64G': '1:32', 'a64P': '1:32', 'armG': '1:32', 'armP': '1:32', 'x86G': '1:32', 'x86P': '1:32'}),
    ('int f(int p) { return p ?: (1 ? u : 2); }\n', {'a64G': '1:33', 'a64P': '1:26', 'armG': '1:33', 'armP': '1:26', 'x86G': '1:33', 'x86P': '1:26'}),
    ('int f(int p) { switch (p) { case 1 ... u: return 0; } return 1; }\n', {'a64G': '1:40', 'a64P': '1:36', 'armG': '1:40', 'armP': '1:36', 'x86G': '1:40', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case u ... 2: return 0; } return 1; }\n', {'a64G': '1:34', 'a64P': '1:34', 'armG': '1:34', 'armP': '1:34', 'x86G': '1:34', 'x86P': '1:34'}),
    ('int f(int p) { switch (p) { case 1 ... ({ 2; }): return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:36', 'armG': 'ok', 'armP': '1:36', 'x86G': 'ok', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 1 ... 2: return u; } return 1; }\n', {'a64G': '1:50', 'a64P': '1:36', 'armG': '1:50', 'armP': '1:36', 'x86G': '1:50', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 1 ... 2: return ({ 1; }); } return 1; }\n', {'a64G': 'ok', 'a64P': '1:36', 'armG': 'ok', 'armP': '1:36', 'x86G': 'ok', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 1 ... 2 ?: 3: return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:36', 'armG': 'ok', 'armP': '1:36', 'x86G': 'ok', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 1 ?: 2 ... 3: return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:37', 'armG': 'ok', 'armP': '1:37', 'x86G': 'ok', 'x86P': '1:37'}),
    ('int f(int p) { switch (p) { case 1 ... 2.0: return 0; } return 1; }\n', {'a64G': '1:40', 'a64P': '1:36', 'armG': '1:40', 'armP': '1:36', 'x86G': '1:40', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 3 ... 1: return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:36', 'armG': 'ok', 'armP': '1:36', 'x86G': 'ok', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case 1 ... 2: case 2: return 0; } return 1; }\n', {'a64G': '1:34', 'a64P': '1:36', 'armG': '1:34', 'armP': '1:36', 'x86G': '1:34', 'x86P': '1:36'}),
    ('int f(int p) { return p ?: (p ? : 1); }\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('int f(int p) { return p ?: p ? u : 1; }\n', {'a64G': '1:32', 'a64P': '1:26', 'armG': '1:32', 'armP': '1:26', 'x86G': '1:32', 'x86P': '1:26'}),
    ('int f(int p) { return (p ? : 1) + u; }\n', {'a64G': '1:35', 'a64P': '1:28', 'armG': '1:35', 'armP': '1:28', 'x86G': '1:35', 'x86P': '1:28'}),
    ('int f(int p) { return p ?: ({ u; 1; }); }\n', {'a64G': '1:31', 'a64P': '1:26', 'armG': '1:31', 'armP': '1:26', 'x86G': '1:31', 'x86P': '1:26'}),
    ('int f(int *p) { return *p ?: p[u]; }\n', {'a64G': '1:32', 'a64P': '1:28', 'armG': '1:32', 'armP': '1:28', 'x86G': '1:32', 'x86P': '1:28'}),
    ('int f(int p) { return u ?: ({ 1; }); }\n', {'a64G': '1:23', 'a64P': '1:26', 'armG': '1:23', 'armP': '1:26', 'x86G': '1:23', 'x86P': '1:26'}),
    ('int f(int p) { return (u ?: 1) ?: 2; }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int f(int p) { return u ? 1 : 2 ?: 3; }\n', {'a64G': '1:23', 'a64P': '1:34', 'armG': '1:23', 'armP': '1:34', 'x86G': '1:23', 'x86P': '1:34'}),
    ('int f(int p) { return _Generic(u, int: 1) + ({ 1; }); }\n', {'a64G': '1:32', 'a64P': '1:32', 'armG': '1:32', 'armP': '1:32', 'x86G': '1:32', 'x86P': '1:32'}),
    ('int f(int p) { return (u) ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:24', 'armG': '1:24', 'armP': '1:24', 'x86G': '1:24', 'x86P': '1:24'}),
    ('int f(int p) { return u[0] ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:23', 'armG': '1:23', 'armP': '1:23', 'x86G': '1:23', 'x86P': '1:23'}),
    ('int f(int p) { return u ? : 1; }\n', {'a64G': '1:23', 'a64P': '1:27', 'armG': '1:23', 'armP': '1:27', 'x86G': '1:23', 'x86P': '1:27'}),
    ('int f(int p) { return p ?: u ?: 1; }\n', {'a64G': '1:28', 'a64P': '1:26', 'armG': '1:28', 'armP': '1:26', 'x86G': '1:28', 'x86P': '1:26'}),
    ('int f(int p) { return u ?: p ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:26', 'armG': '1:23', 'armP': '1:26', 'x86G': '1:23', 'x86P': '1:26'}),
    ('int f(int p) { return u ? ({ 1; }) : 2; }\n', {'a64G': '1:23', 'a64P': '1:28', 'armG': '1:23', 'armP': '1:28', 'x86G': '1:23', 'x86P': '1:28'}),
    ('int f(int p) { return u + ({ 1; }); }\n', {'a64G': '1:23', 'a64P': '1:28', 'armG': '1:23', 'armP': '1:28', 'x86G': '1:23', 'x86P': '1:28'}),
    ('int f(int p) { return u, ({ 1; }); }\n', {'a64G': '1:23', 'a64P': '1:27', 'armG': '1:23', 'armP': '1:27', 'x86G': '1:23', 'x86P': '1:27'}),
    ('int f(int p) { int a[2] = { u ?: 1 }; return a[0]; }\n', {'a64G': '1:29', 'a64P': '1:32', 'armG': '1:29', 'armP': '1:32', 'x86G': '1:29', 'x86P': '1:32'}),
    ('int f(int p) { return sizeof(u ?: 1); }\n', {'a64G': '1:30', 'a64P': '1:33', 'armG': '1:30', 'armP': '1:33', 'x86G': '1:30', 'x86P': '1:33'}),
    ('int f(int p) { return u = 1 ?: 2; }\n', {'a64G': '1:23', 'a64P': '1:30', 'armG': '1:23', 'armP': '1:30', 'x86G': '1:23', 'x86P': '1:30'}),
    ('int f(int p) { for (;u ?: 0;) ; return 0; }\n', {'a64G': '1:22', 'a64P': '1:25', 'armG': '1:22', 'armP': '1:25', 'x86G': '1:22', 'x86P': '1:25'}),
    ('int f(int p) { return xyzzy ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:30', 'armG': '1:23', 'armP': '1:30', 'x86G': '1:23', 'x86P': '1:30'}),
    ('int f(void) { return xyzzyq ?: 1; }\n', {'a64G': '1:22', 'a64P': '1:30', 'armG': '1:22', 'armP': '1:30', 'x86G': '1:22', 'x86P': '1:30'}),
    ('int f(int p) { switch (p) { case p ... 2: return 0; } return 1; }\n', {'a64G': '1:34', 'a64P': '1:34', 'armG': '1:34', 'armP': '1:34', 'x86G': '1:34', 'x86P': '1:34'}),
    ('int f(int p) { switch (p) { case 1 ... p: return 0; } return 1; }\n', {'a64G': '1:40', 'a64P': '1:36', 'armG': '1:40', 'armP': '1:36', 'x86G': '1:40', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case ({1;}) ... 2: return 0; } return 1; }\n', {'a64G': 'ok', 'a64P': '1:35', 'armG': 'ok', 'armP': '1:35', 'x86G': 'ok', 'x86P': '1:35'}),
    ('int f(int p) { switch (p) { case 1 ... 2: return 0; case 2 ... 3: return 1; } return 1; }\n', {'a64G': '1:58', 'a64P': '1:36', 'armG': '1:58', 'armP': '1:36', 'x86G': '1:58', 'x86P': '1:36'}),
    ('int f(int p) { return _Generic(u ?: 1, int: 1); }\n', {'a64G': '1:32', 'a64P': '1:35', 'armG': '1:32', 'armP': '1:35', 'x86G': '1:32', 'x86P': '1:35'}),
    ('int f(int p) { return _Generic(p, int: u ?: 1); }\n', {'a64G': '1:40', 'a64P': '1:43', 'armG': '1:40', 'armP': '1:43', 'x86G': '1:40', 'x86P': '1:43'}),
    ('int f(int p) { return (u ?: 1) + ({ 1; }); }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int f(int p) { return u ? 1 : ({ 2; }); }\n', {'a64G': '1:23', 'a64P': '1:32', 'armG': '1:23', 'armP': '1:32', 'x86G': '1:23', 'x86P': '1:32'}),
    ('int f(int p) { return p ? u : ({ 2; }); }\n', {'a64G': '1:27', 'a64P': '1:32', 'armG': '1:27', 'armP': '1:32', 'x86G': '1:27', 'x86P': '1:32'}),
    ('int f(int p) { return !u + ({ 1; }); }\n', {'a64G': '1:24', 'a64P': '1:29', 'armG': '1:24', 'armP': '1:29', 'x86G': '1:24', 'x86P': '1:29'}),
    ('int f(int p) { return -u ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int f(int p) { return u++ ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:28', 'armG': '1:23', 'armP': '1:28', 'x86G': '1:23', 'x86P': '1:28'}),
    ('int f(int p) { return u.x ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:28', 'armG': '1:23', 'armP': '1:28', 'x86G': '1:23', 'x86P': '1:28'}),
    ('int f(int p) { int q = u ?: ({ 1; }); return q; }\n', {'a64G': '1:24', 'a64P': '1:27', 'armG': '1:24', 'armP': '1:27', 'x86G': '1:24', 'x86P': '1:27'}),
    ('int f(int p) { return p ?: 1 ?: u; }\n', {'a64G': '1:33', 'a64P': '1:26', 'armG': '1:33', 'armP': '1:26', 'x86G': '1:33', 'x86P': '1:26'}),
    ('int f(int p) { return u ?: 1 ? 2 : 3; }\n', {'a64G': '1:23', 'a64P': '1:26', 'armG': '1:23', 'armP': '1:26', 'x86G': '1:23', 'x86P': '1:26'}),
    ('int f(int p) { return u ?: (1, 2); }\n', {'a64G': '1:23', 'a64P': '1:26', 'armG': '1:23', 'armP': '1:26', 'x86G': '1:23', 'x86P': '1:26'}),
    ('int f(int p) { return u && p ?: 1; }\n', {'a64G': '1:23', 'a64P': '1:31', 'armG': '1:23', 'armP': '1:31', 'x86G': '1:23', 'x86P': '1:31'}),
    ('int f(int *p) { return v + p[0] ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:34', 'armG': '1:24', 'armP': '1:34', 'x86G': '1:24', 'x86P': '1:34'}),
    ('int f(int *p) { return p[u] ?: 1; }\n', {'a64G': '1:26', 'a64P': '1:26', 'armG': '1:26', 'armP': '1:26', 'x86G': '1:26', 'x86P': '1:26'}),
    ('int f(int *p) { return *u ?: 1; }\n', {'a64G': '1:25', 'a64P': '1:28', 'armG': '1:25', 'armP': '1:28', 'x86G': '1:25', 'x86P': '1:28'}),
    ('int f(int *p) { return u->x ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:30', 'armG': '1:24', 'armP': '1:30', 'x86G': '1:24', 'x86P': '1:30'}),
    ('int f(int *p) { return &u ?: 1; }\n', {'a64G': '1:25', 'a64P': '1:28', 'armG': '1:25', 'armP': '1:28', 'x86G': '1:25', 'x86P': '1:28'}),
    ('int f(int *p) { return sizeof u ?: 1; }\n', {'a64G': '1:31', 'a64P': '1:34', 'armG': '1:31', 'armP': '1:34', 'x86G': '1:31', 'x86P': '1:34'}),
    ('int f(int *p) { return u[0][1] ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:24', 'armG': '1:24', 'armP': '1:24', 'x86G': '1:24', 'x86P': '1:24'}),
    ('int f(int *p) { return (u + 1)[0] ?: 1; }\n', {'a64G': '1:25', 'a64P': '1:25', 'armG': '1:25', 'armP': '1:25', 'x86G': '1:25', 'x86P': '1:25'}),
    ('int f(int *p) { return v, p[0] ?: 1; }\n', {'a64G': '1:24', 'a64P': '1:33', 'armG': '1:24', 'armP': '1:33', 'x86G': '1:24', 'x86P': '1:33'}),
    ('int f(int *p) { return _Generic(p, int*: u) ?: 1; }\n', {'a64G': '1:42', 'a64P': '1:42', 'armG': '1:42', 'armP': '1:42', 'x86G': '1:42', 'x86P': '1:42'}),
    ('int f(int *p) { return _Generic(u, int: ({1;})); }\n', {'a64G': '1:33', 'a64P': '1:33', 'armG': '1:33', 'armP': '1:33', 'x86G': '1:33', 'x86P': '1:33'}),
    ('int f(int *p) { return __builtin_expect(u, 1) ?: 1; }\n', {'a64G': '1:41', 'a64P': '1:48', 'armG': '1:41', 'armP': '1:48', 'x86G': '1:41', 'x86P': '1:48'}),
    ('int f(int *p) { return p[0] ? u : 1 ?: 2; }\n', {'a64G': '1:31', 'a64P': '1:38', 'armG': '1:31', 'armP': '1:38', 'x86G': '1:31', 'x86P': '1:38'}),
    ('int f(int p) { switch (p) { case 1 ... 2 + u: return 0; } return 1; }\n', {'a64G': '1:44', 'a64P': '1:36', 'armG': '1:44', 'armP': '1:36', 'x86G': '1:44', 'x86P': '1:36'}),
    ('int f(int p) { switch (p) { case (u) ... 2: return 0; } return 1; }\n', {'a64G': '1:35', 'a64P': '1:35', 'armG': '1:35', 'armP': '1:35', 'x86G': '1:35', 'x86P': '1:35'}),
]

CASES = TYPO_ORDER


def first_errors(tmp_path, texts, mode, triple):
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{triple}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{triple}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=triple, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("target", sorted({key[:-1] for _, expected in CASES for key in expected}))
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_first_errors_agree_with_clang(tmp_path, target, mode):
    key = target + ("G" if mode == "gnu" else "P")
    chosen = [(i, c) for i, c in enumerate(CASES) if key in c[1]]
    if not chosen:
        pytest.skip("no case for this configuration")
    got = first_errors(tmp_path, [text for _, (text, _) in chosen], mode, TARGETS.get(target, target))
    wrong = [(i, got[n], c[1][key]) for n, (i, c) in enumerate(chosen) if got[n] != c[1][key]]
    assert not wrong, f"(case index, Orion, Clang): {wrong[:12]}"
