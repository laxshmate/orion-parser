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

# R-E / C1: Clang's macro tables of the hard-float triples (strict mode), __bf16 and the float ABI of ARM triples (GNU mode stands for the profile's GCC macros: only the configurations that agree)
ARM_TRIPLES = [
    ('#ifndef __clang__\n#error no clang\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_feature(c_atomic)\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('const char *f = __FILE_NAME__;\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __clang_major__ != 18\n#error major\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_builtin(__builtin_arm_get_fpscr)\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__ARM_PCS_VFP == 1, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_attribute(pcs)\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_extension(c_generic_selections)\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __is_target_environment(gnueabihf)\nint x;\n#else\n#error env\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': '4:2', 'armP': '4:2', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_warning("-Wgnu")\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__bf16 x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:1', 'armP': '1:1', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#ifdef __SOFTFP__\n#error soft\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '2:2', 'armP': '2:2', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__GCC_ATOMIC_LLONG_LOCK_FREE == 2, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_c_attribute(fallthrough) != 201910L\n#error c\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __ARM_ARCH != 6\n#error arch\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '2:2', 'armP': '2:2', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#ifdef __ARM_NEON\n#error neon\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __is_target_arch(armv6kz)\nint x;\n#else\n#error arch\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': '4:2', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('int x = __COUNTER__ + __INCLUDE_LEVEL__;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __has_builtin(fscanf)\nint x;\n#else\n#error no\n#endif\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if defined(__ARM_FP) && __ARM_FP == 0xc\nint x;\n#else\n#error fp\n#endif\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '4:2', 'armP': '4:2', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('int c0 = __COUNTER__, c1 = __COUNTER__;\nint lvl = __INCLUDE_LEVEL__;\nconst char *bf = __BASE_FILE__;\nconst char *fn = __FILE_NAME__;\n', {'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfP': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__bf16 a, b; float f(void) { return a + b; }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:1', 'armP': '1:1', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__bf16 a; _Static_assert(sizeof(a) == 2, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:1', 'armP': '1:1', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__bf16 a = 1.5;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:1', 'armP': '1:1', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(_Alignof(__bf16) == 2, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:25', 'armP': '1:25', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__bf16 f(__bf16 x) { return x; }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:10', 'armP': '1:10', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('int f(void) { return _Generic((__bf16)1 + 1.0f, float: 1, default: 2); }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:32', 'armP': '1:32', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('enum { E = _Generic((__bf16)1 + (__bf16)1, __bf16: 1, float: 2, default: 3) }; _Static_assert(E == 1, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:22', 'armP': '1:22', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('typedef __bf16 V __attribute__((vector_size(8))); V v;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:9', 'armP': '1:9', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#include <arm_bf16.h>\nbfloat16_t x;\n', {'arm-linux-gnueabihf-elfG': '1:10', 'arm-linux-gnueabihf-elfP': '1:10', 'arm-linux-gnueabihfG': '1:10', 'arm-linux-gnueabihfP': '1:10', 'arm-linux-musleabihfG': '1:10', 'arm-linux-musleabihfP': '1:10', 'armG': '1:10', 'armP': '1:10', 'armv6kz-linux-gnueabihfG': '1:10', 'armv6kz-linux-gnueabihfP': '1:10'}),
    ('_Static_assert(__atomic_always_lock_free(8, 0), "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__atomic_always_lock_free(4, 0), "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__GCC_ATOMIC_LLONG_LOCK_FREE == 1, "");\n', {'arm-linux-gnueabihf-elfG': '1:16', 'arm-linux-gnueabihf-elfP': '1:16', 'arm-linux-gnueabihfG': '1:16', 'arm-linux-gnueabihfP': '1:16', 'arm-linux-musleabihfG': '1:16', 'arm-linux-musleabihfP': '1:16', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': '1:16', 'armv6kz-linux-gnueabihfP': '1:16'}),
    ('#ifndef __ARM_PCS_VFP\n#error soft\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '2:2', 'armP': '2:2', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__ARM_ARCH == 6, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#ifdef __ARM_FP\n_Static_assert(__ARM_FP == 12, "");\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(sizeof(long double) == 8, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('__fp16 h; float f(void) { return h + 1; }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Float16 h; float f(void) { return h + 1; }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('int f(void) { return __builtin_arm_get_fpscr(); }\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__atomic_is_lock_free(8, 0), "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': '1:16', 'armP': '1:16', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('int x = __builtin_constant_p(__atomic_always_lock_free(8, 0));\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('#if __ARM_NEON\n#error neon\n#endif\nint x;\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
    ('_Static_assert(__BIGGEST_ALIGNMENT__ == 8, "");\n', {'arm-linux-gnueabihf-elfG': 'ok', 'arm-linux-gnueabihf-elfP': 'ok', 'arm-linux-gnueabihfG': 'ok', 'arm-linux-gnueabihfP': 'ok', 'arm-linux-musleabihfG': 'ok', 'arm-linux-musleabihfP': 'ok', 'armG': 'ok', 'armP': 'ok', 'armv6kz-linux-gnueabihfG': 'ok', 'armv6kz-linux-gnueabihfP': 'ok'}),
]

# PL: -Wgnu / -Wgnu-complex-integer and ++ on a complex integer, ordered comparisons of addresses in constant initializers, sizeof / alignof of a void builtin call
LEFTOVERS = [
    ('#pragma clang diagnostic ignored "-Wgnu"\n_Complex int c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': '2:33', 'armG': 'ok', 'armP': '2:33', 'x86G': 'ok', 'x86P': '2:33'}),
    ('#pragma clang diagnostic ignored "-Wgnu-complex-integer"\n_Complex int c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': '2:33', 'armG': 'ok', 'armP': '2:33', 'x86G': 'ok', 'x86P': '2:33'}),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n_Complex int c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('#pragma clang diagnostic ignored "-Wgnu"\n_Complex int c;\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('#pragma clang diagnostic ignored "-Wgnu-complex-integer"\n_Complex int c;\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('#pragma clang diagnostic ignored "-Wgnu-complex-integer"\n_Complex double c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': '2:36', 'armG': 'ok', 'armP': '2:36', 'x86G': 'ok', 'x86P': '2:36'}),
    ('#pragma clang diagnostic ignored "-Wpedantic"\n_Complex double c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('_Complex double c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': '1:36', 'armG': 'ok', 'armP': '1:36', 'x86G': 'ok', 'x86P': '1:36'}),
    ('#pragma clang diagnostic ignored "-Wgnu"\n_Complex int c; void f(void) { --c; }\n', {'a64G': 'ok', 'a64P': '2:32', 'armG': 'ok', 'armP': '2:32', 'x86G': 'ok', 'x86P': '2:32'}),
    ('#pragma clang diagnostic ignored "-Wgnu"\n#pragma clang diagnostic ignored "-Wpedantic"\n_Complex int c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('#pragma GCC diagnostic ignored "-Wgnu"\n_Complex int c; void f(void) { c++; }\n', {'a64G': 'ok', 'a64P': '2:33', 'armG': 'ok', 'armP': '2:33', 'x86G': 'ok', 'x86P': '2:33'}),
    ('void h(void), k(void); int a = (h < k);\n', {'a64G': '1:35', 'a64P': '1:35', 'armG': '1:35', 'armP': '1:35', 'x86G': '1:35', 'x86P': '1:35'}),
    ('void h(void), k(void); int f(void) { return h < k; }\n', {'a64G': 'ok', 'a64P': '1:47', 'armG': 'ok', 'armP': '1:47', 'x86G': 'ok', 'x86P': '1:47'}),
    ('void h(void), k(void); int f(void) { return h == k; }\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('void h(void), k(void); int f(void) { return &h < &k; }\n', {'a64G': 'ok', 'a64P': '1:48', 'armG': 'ok', 'armP': '1:48', 'x86G': 'ok', 'x86P': '1:48'}),
    ('void h(void), k(void); int f(void) { return h >= k; }\n', {'a64G': 'ok', 'a64P': '1:47', 'armG': 'ok', 'armP': '1:47', 'x86G': 'ok', 'x86P': '1:47'}),
    ('void h(void); int f(void) { return h < 0; }\n', {'a64G': 'ok', 'a64P': '1:38', 'armG': 'ok', 'armP': '1:38', 'x86G': 'ok', 'x86P': '1:38'}),
    ('void h(void); int f(void) { return h < (void*)0; }\n', {'a64G': 'ok', 'a64P': '1:38', 'armG': 'ok', 'armP': '1:38', 'x86G': 'ok', 'x86P': '1:38'}),
    ('void h(void); void (*p)(void); int f(void) { return h < p; }\n', {'a64G': 'ok', 'a64P': '1:55', 'armG': 'ok', 'armP': '1:55', 'x86G': 'ok', 'x86P': '1:55'}),
    ('void (*p)(void), (*q)(void); int f(void) { return p < q; }\n', {'a64G': 'ok', 'a64P': '1:53', 'armG': 'ok', 'armP': '1:53', 'x86G': 'ok', 'x86P': '1:53'}),
    ('void (*p)(void), (*q)(void); int a = (p < q);\n', {'a64G': '1:41', 'a64P': '1:41', 'armG': '1:41', 'armP': '1:41', 'x86G': '1:41', 'x86P': '1:41'}),
    ('void h(void), k(void); int a = (h == k);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('void h(void), k(void); _Static_assert((h < k) || 1, "");\n', {'a64G': '1:39', 'a64P': '1:42', 'armG': '1:39', 'armP': '1:42', 'x86G': '1:39', 'x86P': '1:42'}),
    ('int f(void) { return sizeof(__builtin_trap()); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof(__builtin_prefetch(0)); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof __builtin_unreachable(); }\n', {'a64G': 'ok', 'a64P': '1:29', 'armG': 'ok', 'armP': '1:29', 'x86G': 'ok', 'x86P': '1:29'}),
    ('int f(void *p) { return sizeof(__builtin___clear_cache(p, p)); }\n', {'a64G': 'ok', 'a64P': '1:31', 'armG': 'ok', 'armP': '1:31', 'x86G': 'ok', 'x86P': '1:31'}),
    ('int f(void) { return __alignof__(__builtin_trap()); }\n', {'a64G': 'ok', 'a64P': '1:33', 'armG': 'ok', 'armP': '1:33', 'x86G': 'ok', 'x86P': '1:33'}),
    ('int f(void) { return sizeof(__builtin_va_end); }\n', {'a64G': '1:28', 'a64P': '1:28', 'armG': '1:28', 'armP': '1:28', 'x86G': '1:28', 'x86P': '1:28'}),
    ('void g(void); int f(void) { return sizeof(g()); }\n', {'a64G': 'ok', 'a64P': '1:42', 'armG': 'ok', 'armP': '1:42', 'x86G': 'ok', 'x86P': '1:42'}),
    ('int f(void) { return sizeof(__builtin_debugtrap()); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof((void)0); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof(__builtin_ia32_pause()); }\n', {'a64G': '1:29', 'a64P': '1:29', 'armG': '1:29', 'armP': '1:29', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof(__builtin_arm_nop()); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': '1:29', 'x86P': '1:29'}),
    ('int f(void) { return sizeof(__builtin_arm_isb(15)); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': '1:29', 'x86P': '1:29'}),
    ('int f(void) { return sizeof(__builtin_assume(1)); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int f(void) { return sizeof(__builtin_set_flt_rounds(1)); }\n', {'a64G': 'ok', 'a64P': '1:28', 'armG': 'ok', 'armP': '1:28', 'x86G': 'ok', 'x86P': '1:28'}),
    ('int a, b; int x = (&a < &b);\n', {'a64G': '1:23', 'a64P': '1:23', 'armG': '1:23', 'armP': '1:23', 'x86G': '1:23', 'x86P': '1:23'}),
    ('int a; int x = (&a < &a);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int arr[4]; int x = (&arr[0] < &arr[1]);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int a, b; int x = (&a == &b);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('void h(void); int x = (h <= h);\n', {'a64G': 'ok', 'a64P': '1:26', 'armG': 'ok', 'armP': '1:26', 'x86G': 'ok', 'x86P': '1:26'}),
    ('void h(void), k(void); int x = (h > k);\n', {'a64G': '1:35', 'a64P': '1:35', 'armG': '1:35', 'armP': '1:35', 'x86G': '1:35', 'x86P': '1:35'}),
    ('void h(void), k(void); int x = (h != k);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int a, b; int x = (&a >= &b) ? 1 : 2;\n', {'a64G': '1:19', 'a64P': '1:19', 'armG': '1:19', 'armP': '1:19', 'x86G': '1:19', 'x86P': '1:19'}),
    ('void h(void), k(void); enum { E = (h < k) };\n', {'a64G': '1:35', 'a64P': '1:38', 'armG': '1:35', 'armP': '1:38', 'x86G': '1:35', 'x86P': '1:38'}),
    ('void h(void), k(void); int x[(h < k) + 1];\n', {'a64G': '1:28', 'armG': '1:28', 'x86G': '1:28'}),
    ('struct S { int m, n; } s; int x = (&s.m < &s.n);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int a, b; int x = (int)(&a < &b);\n', {'a64G': '1:28', 'a64P': '1:28', 'armG': '1:28', 'armP': '1:28', 'x86G': '1:28', 'x86P': '1:28'}),
    ('void h(void); int x = (h < (void(*)(void))0);\n', {'a64G': '1:26', 'a64P': '1:26', 'armG': '1:26', 'armP': '1:26', 'x86G': '1:26', 'x86P': '1:26'}),
    ('char *p = "a"; int x = ("a" < "b");\n', {'a64G': '1:29', 'a64P': '1:29', 'armG': '1:29', 'armP': '1:29', 'x86G': '1:29', 'x86P': '1:29'}),
    ('int a, b; int x = &a < &b;\n', {'a64G': '1:22', 'a64P': '1:22', 'armG': '1:22', 'armP': '1:22', 'x86G': '1:22', 'x86P': '1:22'}),
    ('int a, b; int x = 1 + (&a < &b);\n', {'a64G': '1:21', 'a64P': '1:21', 'armG': '1:21', 'armP': '1:21', 'x86G': '1:21', 'x86P': '1:21'}),
    ('int a, b; int x = ((&a < &b));\n', {'a64G': '1:24', 'a64P': '1:24', 'armG': '1:24', 'armP': '1:24', 'x86G': '1:24', 'x86P': '1:24'}),
    ('int a, b; int x = (&a < &b) + 1;\n', {'a64G': '1:29', 'a64P': '1:29', 'armG': '1:29', 'armP': '1:29', 'x86G': '1:29', 'x86P': '1:29'}),
    ('int a, b; int x = !(&a < &b);\n', {'a64G': '1:19', 'a64P': '1:19', 'armG': '1:19', 'armP': '1:19', 'x86G': '1:19', 'x86P': '1:19'}),
    ('int a, b; int x = (long)(&a < &b);\n', {'a64G': '1:19', 'a64P': '1:19', 'armG': '1:19', 'armP': '1:19', 'x86G': '1:19', 'x86P': '1:19'}),
    ('int a, b; int x = (&a < &b) == 1;\n', {'a64G': '1:29', 'a64P': '1:29', 'armG': '1:29', 'armP': '1:29', 'x86G': '1:29', 'x86P': '1:29'}),
    ('int a, b; int x = { &a < &b };\n', {'a64G': '1:19', 'a64P': '1:19', 'armG': '1:19', 'armP': '1:19', 'x86G': '1:19', 'x86P': '1:19'}),
    ('int a, b; struct { int m; } s = { &a < &b };\n', {'a64G': '1:38', 'a64P': '1:38', 'armG': '1:38', 'armP': '1:38', 'x86G': '1:38', 'x86P': '1:38'}),
    ('void h(void), k(void); int x = h < k;\n', {'a64G': '1:34', 'a64P': '1:34', 'armG': '1:34', 'armP': '1:34', 'x86G': '1:34', 'x86P': '1:34'}),
    ('void h(void), k(void); int x = 1 + (h < k);\n', {'a64G': '1:34', 'a64P': '1:39', 'armG': '1:34', 'armP': '1:39', 'x86G': '1:34', 'x86P': '1:39'}),
    ('void h(void), k(void); int x = !(h < k);\n', {'a64G': '1:32', 'a64P': '1:36', 'armG': '1:32', 'armP': '1:36', 'x86G': '1:32', 'x86P': '1:36'}),
    ('int a; void h(void); int x = ((void*)&a < (void*)h);\n', {'a64G': '1:41', 'a64P': '1:41', 'armG': '1:41', 'armP': '1:41', 'x86G': '1:41', 'x86P': '1:41'}),
    ('int a, b; int x = (&a + 1 < &b);\n', {'a64G': '1:27', 'a64P': '1:27', 'armG': '1:27', 'armP': '1:27', 'x86G': '1:27', 'x86P': '1:27'}),
    ('char *x = ("a" < "b") ? "y" : "z";\n', {'a64G': '1:11', 'a64P': '1:11', 'armG': '1:11', 'armP': '1:11', 'x86G': '1:11', 'x86P': '1:11'}),
    ('int a, b; _Bool x = &a < &b;\n', {'a64G': '1:21', 'a64P': '1:21', 'armG': '1:21', 'armP': '1:21', 'x86G': '1:21', 'x86P': '1:21'}),
    ('int a, b; int x = (int)(long)&a < (int)(long)&b;\n', {'a64G': '1:33', 'a64P': '1:33', 'armG': '1:33', 'armP': '1:33', 'x86G': '1:33', 'x86P': '1:33'}),
    ('int arr[4]; int x = (&arr[3] > &arr[1]);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
    ('int arr[4], b; int x = (&arr[3] > &b);\n', {'a64G': '1:33', 'a64P': '1:33', 'armG': '1:33', 'armP': '1:33', 'x86G': '1:33', 'x86P': '1:33'}),
    ('struct S { int m[2]; int n; } s; int x = (&s.m[1] < &s.n);\n', {'a64G': 'ok', 'a64P': 'ok', 'armG': 'ok', 'armP': 'ok', 'x86G': 'ok', 'x86P': 'ok'}),
]

CASES = TYPO_ORDER + KR_LISTS + ARM_TRIPLES + LEFTOVERS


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


# R-E / C1: the triple, the profile and the float ABI agree (spec §3.1, §12.22.13)
@pytest.mark.parametrize("triple, environment, hard, builtin", [
    ("arm-linux-gnueabihf", "gnueabihf", True, "arm-hf"), ("arm-linux-musleabihf", "musleabihf", True, "arm-hf"),
    ("arm-linux-gnueabihf-elf", "gnueabihf", True, "arm-hf"), ("arm-linux-gnueabihf-musl", "musl", False, "arm"),
    ("arm-linux-eabihf-gnu", "gnu", False, "arm"), ("arm-none-linux-gnueabihf", "gnueabihf", True, "arm-hf"),
    ("armv6kz-linux-gnueabihf", "gnueabihf", True, "arm-hf"), ("thumb-linux-gnueabihf", "gnueabihf", True, "arm-hf"),
    ("armv4t-linux-musleabi", "musleabi", False, "arm"), ("arm-linux-musleabi", "musleabi", False, "arm"),
    ("armv6-linux-gnueabihf", "gnueabihf", True, None), ("armv7-linux-gnueabihf", "gnueabihf", True, None),
    ("armv7hl-redhat-linux-gnueabi", "gnueabi", False, None), ("armv5te-linux-gnueabi", "gnueabi", False, None),
    ("armeb-linux-gnueabi", "gnueabi", False, None), ("x86_64-linux-gnu", "gnu", None, "x86_64"),
    ("aarch64-linux-gnu", "gnu", None, "aarch64"),
])
def test_triple_environment_float_abi_and_builtin_profile(triple, environment, hard, builtin):
    from orionparser.languages.c import targets
    assert targets.triple_environment(triple) == environment
    assert targets.hard_float(triple) is hard
    assert targets.builtin_name_for(triple) == builtin


def _soft_profile(tmp_path):
    from orionparser.languages.c import targets
    folder = tmp_path / "targets" / "soft"
    folder.mkdir(parents=True)
    data = json.loads((targets.BUILTIN_DIR / "arm" / "profile.json").read_text(encoding="utf-8"))
    data.update(name="soft", builtin=False, sysroot=str(targets.BUILTIN_DIR / "arm" / "sysroot"))
    (folder / "profile.json").write_text(json.dumps(data), encoding="utf-8")
    return folder


def test_a_found_profile_of_the_other_float_abi_gives_way_to_the_triples(monkeypatch, tmp_path):
    from orionparser.languages.c import targets
    soft = _soft_profile(tmp_path)
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(soft.parent))
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-gnueabihf")
    folder, how = targets.find_target()
    assert folder.name == "arm-hf" and "soft is not" in how
    assert targets.arm_fp_registers() is True
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-musleabi")
    assert targets.find_target()[0] == soft
    assert targets.arm_fp_registers() is False
    monkeypatch.setenv("ORION_CLANG_TARGET", "armv7-linux-gnueabihf")
    with pytest.raises(targets.TargetMismatch, match="no built-in profile has its macros"):
        targets.find_target()


def test_an_arm_triple_no_builtin_profile_stands_for(monkeypatch, tmp_path):
    from orionparser.languages.c import targets
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "none"))
    for triple in ("armv7-linux-gnueabihf", "armv7hl-redhat-linux-gnueabi", "armv6-linux-gnueabihf"):
        monkeypatch.setenv("ORION_CLANG_TARGET", triple)
        with pytest.raises(targets.TargetMismatch, match="no built-in profile"):
            targets.find_target()
        with pytest.raises(targets.TargetMismatch):
            targets.find_target("builtin:arm-hf" if targets.hard_float(triple) else "builtin:arm")
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-gnueabihf-elf")
    assert targets.find_target()[0].name == "arm-hf"
    monkeypatch.setenv("ORION_CLANG_TARGET", "armv6kz-linux-gnueabihf")
    assert targets.find_target("builtin:arm-hf")[0].name == "arm-hf"


def test_a_named_profile_of_another_arm_version_is_a_mismatch(monkeypatch, tmp_path):
    from orionparser.languages.c import targets
    soft = _soft_profile(tmp_path)                  # (ARMv4T: __ARM_ARCH 4)
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_CLANG_TARGET", "armv7-linux-gnueabi")
    with pytest.raises(targets.TargetMismatch, match="ARMv4"):
        targets.find_target(str(soft))
    monkeypatch.setenv("ORION_CLANG_TARGET", "armv4t-linux-gnueabi")
    assert targets.find_target(str(soft))[0] == soft


def test_a_named_target_is_trimmed_as_the_environment_variable_is(monkeypatch):
    from orionparser.languages.c import targets
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)
    assert targets.find_target("builtin:arm-hf ")[0].name == "arm-hf"
    monkeypatch.setenv("ORION_C_TARGET", " builtin:arm-hf ")
    assert targets.find_target()[0].name == "arm-hf"


def test_the_hard_float_triple_has_clang_tables():
    from orionparser.languages.c.cpp.clang_predefined import TABLES
    from orionparser.languages.c.cpp.preprocessor import clang_triple
    from orionparser.languages.c import targets
    hard = targets.load_profile(targets.builtin_target("builtin:arm-hf"))
    assert clang_triple(hard) == "arm-linux-gnueabihf" and "arm-linux-gnueabihf" in TABLES
    names = dict(TABLES["arm-linux-gnueabihf"]["predefined"])
    assert names["__ARM_PCS_VFP"] == "1" and names["__ARM_ARCH"] == "6" and "__clang__" in names
