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

# R-D: K&R identifier lists - keywords of the mode, type names, `__extension__`, a prototype before declarations
KR_LISTS = [
    ('f(a, typeof) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(typeof) { return 0; }\n', {'a64G': '1:9', 'a64P': '1:3', 'armG': '1:9', 'armP': '1:3', 'x86G': '1:9', 'x86P': '1:3'}),
    ('f(a, asm) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, inline) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __extension__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __int128_t) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __builtin_va_list) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Bool) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(void) int a; { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(void) int; { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(__int128_t) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(__uint128_t) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(__NSConstantString) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(__builtin_va_list) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, __bf16) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Float16) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __auto_type) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, typeof_unqual) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, restrict) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Noreturn) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('typedef int T; f(T) { return 0; }\n', {'a64G': '1:16', 'a64P': '1:16', 'armG': '1:16', 'armP': '1:16', 'x86G': '1:16', 'x86P': '1:16'}),
    ('typedef int T; f(a, T) int a; { return a; }\n', {'a64G': '1:21', 'a64P': '1:21', 'armG': '1:21', 'armP': '1:21', 'x86G': '1:21', 'x86P': '1:21'}),
    ('f(a, __attribute__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __int128) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __thread) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __label__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __real__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, alignof) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, bool) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(asm) { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('f(a, __typeof__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __asm__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __builtin_va_list) { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int f(a, __int128_t) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('int f(a, typeof) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('f(a, typeof) { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(int a) int b; { return a; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, __inline) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, b, __fp16) int a, b; { return a; }\n', {'a64G': '1:9', 'a64P': '1:9', 'armG': '1:9', 'armP': '1:9', 'x86G': '1:9', 'x86P': '1:9'}),
    ('f(__fp16) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('int f(a, __extension__) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('int f(int a, __extension__ int b);\n', {'a64G': '1:14', 'a64P': '1:14', 'armG': '1:14', 'armP': '1:14', 'x86G': '1:14', 'x86P': '1:14'}),
    ('int f(__extension__ int b);\n', {'a64G': '1:7', 'a64P': '1:7', 'armG': '1:7', 'armP': '1:7', 'x86G': '1:7', 'x86P': '1:7'}),
    ('f(a, b) int a; __extension__ int b; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int f(a, __builtin_va_list) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('f(a, __fp16) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Float16, b) int a, b; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int f(a, b) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('f(a, b) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(typeof_unqual) { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('f(bool) { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('typedef int T; f(a, T, b) int a; { return a; }\n', {'a64G': '1:21', 'a64P': '1:21', 'armG': '1:21', 'armP': '1:21', 'x86G': '1:21', 'x86P': '1:21'}),
    ('f(__extension__) { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('f(__builtin_va_arg) { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('f(a, __builtin_offsetof) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(char) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, asm, b) int a, b; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(void) int a; int b; { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('*f(void) int a; { return 0; }\n', {'a64G': '1:2', 'a64P': '1:2', 'armG': '1:2', 'armP': '1:2', 'x86G': '1:2', 'x86P': '1:2'}),
    ('f(void) register int a; { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(void) T a; { return 0; }\n', {'a64G': '1:9', 'a64P': '1:9', 'armG': '1:9', 'armP': '1:9', 'x86G': '1:9', 'x86P': '1:9'}),
    ('f(void) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(__fp16 x) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(int a[-1]) { return 0; }\n', {'a64G': '1:9', 'a64P': '1:9', 'armG': '1:9', 'armP': '1:9', 'x86G': '1:9', 'x86P': '1:9'}),
    ('f(__fp16 x);\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(void (x)[-1]) { return 0; }\n', {'a64G': '1:11', 'a64P': '1:11', 'armG': '1:11', 'armP': '1:11', 'x86G': '1:11', 'x86P': '1:11'}),
    ('f(int x, __fp16) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, void) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(void, a) int a; { return a; }\n', {'a64G': '1:9', 'a64P': '1:9', 'armG': '1:9', 'armP': '1:9', 'x86G': '1:9', 'x86P': '1:9'}),
    ('f(int) { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, int) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, b) int a; { return a + b; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __NSConstantString) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, auto) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, static) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Thread_local) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __builtin_va_arg) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __typeof) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Generic) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, sizeof) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, extern) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __float128) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, _Decimal32) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int f(void) int a; { return 0; }\n', {'a64G': '1:12', 'a64P': '1:12', 'armG': '1:12', 'armP': '1:12', 'x86G': '1:12', 'x86P': '1:12'}),
    ('f(a) void a; { return 0; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('g(a, b) char *b; { return 0; }\n', {'a64G': '1:3', 'a64P': '1:3', 'armG': '1:3', 'armP': '1:3', 'x86G': '1:3', 'x86P': '1:3'}),
    ('f(a, __uint128_t) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, b) __int128_t a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:9', 'armP': '1:9', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int f(a, void) int a; { return a; }\n', {'a64G': '1:10', 'a64P': '1:10', 'armG': '1:10', 'armP': '1:10', 'x86G': '1:10', 'x86P': '1:10'}),
    ('f(a, _Complex) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __restrict) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __signed__) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('f(a, __const) int a; { return a; }\n', {'a64G': '1:6', 'a64P': '1:6', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:6', 'x86P': '1:6'}),
    ('int h(f(void));\n', {'a64G': '1:7', 'a64P': '1:7', 'armG': '1:7', 'armP': '1:7', 'x86G': '1:7', 'x86P': '1:7'}),
    ('f(a) int a; { return a; } g(void) { return f(1); }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a,b) int a, b; { return a ?: b; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:1', 'armP': '1:1', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a) __int128_t a; { return a; }\n', {'a64G': '1:1', 'a64P': '1:1', 'armG': '1:6', 'armP': '1:6', 'x86G': '1:1', 'x86P': '1:1'}),
    ('f(a, b) typeof(a) b; int a; { return 0; }\n', {'a64G': '1:16', 'a64P': '1:9', 'armG': '1:16', 'armP': '1:9', 'x86G': '1:16', 'x86P': '1:9'}),
]

CASES = TYPO_ORDER + KR_LISTS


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
