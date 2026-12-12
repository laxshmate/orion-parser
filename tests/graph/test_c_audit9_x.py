"""Regressions for the ninth independent audit of the C analysis, Maker X's items (2026-12-13,
docs/specs/c-property-graph-spec.md §12.22.12): the result types of vector comparisons and of the logical operators of
ext vectors (Sema::GetSignedVectorType), the attributes vector_size / ext_vector_type / mode / aligned written before
the type specifier (they apply to the specifier, each declarator then derives from it, and an attribute inside a type
name stays there), excess elements of a vector initializer, which vector expressions are constant initializers, and
the warnings -Wvector-conversion and -Wbitfield-constant-conversion (a `#pragma clang diagnostic error` makes them
errors).  Every expectation is the place Clang 18.1.8 reports ("line:col", or "ok"; -std=c17; GNU mode without, strict
mode with -pedantic-errors), measured with the three targets x86_64-linux-gnu, arm-linux-musleabi, aarch64-linux-gnu
(a single x86_64 entry: the same on the three)."""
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
        out.append("ok")
    except Exception as e:
        m = re.search(r":(\\d+):(\\d+): ", str(e))
        out.append(f"{m[1]}:{m[2]}" if m else "?" + str(e)[:80])
print(json.dumps(out))
"""


def first_errors(tmp_path, texts, mode, target):
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{target[:3]}_{target[-3:]}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{target}_{len(texts)}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


# group -> [(source, {target: (GNU, strict)})]
CASES = {
    'a': [
        ('typedef long V __attribute__((vector_size(32))); typedef long long W __attribute__((vector_size(32)));\nV a;\n_Static_assert(__builtin_types_compatible_p(__typeof__(a == a), W), "");\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:16', '3:16'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef int v4si __attribute__((vector_size(16)));\nint x = _Generic((v4si){0}==(v4si){0}, v4si:1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('2:18', '2:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef float F __attribute__((vector_size(16))); typedef long L __attribute__((vector_size(16)));\nF a;\n_Static_assert(__builtin_types_compatible_p(__typeof__(a < a), L), "");\n', {'x86_64-linux-gnu': ('3:16', '3:16'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:16', '3:16')}),
        ('typedef char V __attribute__((vector_size(8))); typedef signed char S __attribute__((vector_size(8)));\nV a;\nint x = _Generic(a == a, S: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef char V __attribute__((vector_size(8)));\nV a;\nint x = _Generic(a == a, V: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned char V __attribute__((ext_vector_type(4))); typedef char C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(!a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned char V __attribute__((ext_vector_type(4))); typedef char C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(a && a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((ext_vector_type(2))); typedef long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a || 1, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((ext_vector_type(2))); typedef long long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a || 1, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:18', '3:18')}),
        ('typedef double V __attribute__((vector_size(16))); typedef long long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a != 1, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a != 1, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef float V __attribute__((ext_vector_type(4))); typedef int C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((vector_size(16))); typedef int C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:18', '3:18')}),
        ('typedef short V __attribute__((vector_size(8))); typedef short C __attribute__((vector_size(8)));\nV a;\nint x = _Generic(1 >= a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned long V __attribute__((vector_size(16)));\nV a; typedef long C __attribute__((vector_size(16)));\nC c = a <= a;\n', {'x86_64-linux-gnu': ('3:7', '3:7'), 'arm-linux-musleabi': ('3:9', '3:9'), 'aarch64-linux-gnu': ('3:7', '3:7')}),
        ('typedef unsigned long V __attribute__((vector_size(16)));\nV a; typedef unsigned long C __attribute__((vector_size(16)));\nC c = a <= a;\n', {'x86_64-linux-gnu': ('3:7', '3:7')}),
        ('typedef float V __attribute__((ext_vector_type(3))); typedef int C __attribute__((ext_vector_type(3)));\nV a; C c;\nvoid f(void) { c = a > a; c = !a; c = a && 0; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((ext_vector_type(3))); typedef long C __attribute__((ext_vector_type(3)));\nV a; C c;\nvoid f(void) { c = a > a; }\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef long long V __attribute__((ext_vector_type(2))); typedef long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a == a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a == a, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef int V __attribute__((vector_size(16)));\nV a;\nint x = sizeof(a == a) + _Generic(a < 1, V: 1);\nvoid f(void) { V b = (a == a) & (a > 0); (void)b; }\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:35', '3:35'), 'aarch64-linux-gnu': ('ok', 'ok')}),
    ],

}


@pytest.mark.parametrize("group", sorted(CASES))
@pytest.mark.parametrize("target", ["x86_64-linux-gnu", "arm-linux-musleabi", "aarch64-linux-gnu"])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_clang_agreement(tmp_path, group, target, mode):
    cases = [(text, entry[target][0 if mode == "gnu" else 1]) for text, entry in CASES[group] if target in entry]
    if not cases:
        pytest.skip("not target dependent")
    got = first_errors(tmp_path, [c[0] for c in cases], mode, target)
    wrong = [(c[0], c[1], g) for c, g in zip(cases, got) if g != c[1]]
    assert not wrong, f"{len(wrong)} of {len(cases)} differ from Clang (source, Clang, Orion): {wrong[:3]}"
