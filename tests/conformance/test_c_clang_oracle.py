"""Pin the Clang oracle output on small hand-written preprocessed inputs.

Every expectation below was derived by hand from the .i text (line markers
included), not copied from the tool's output.
"""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ORACLE = Path(__file__).resolve().parents[2] / "tools" / "conformance" / "c_clang_oracle.py"
spec = importlib.util.spec_from_file_location("c_clang_oracle", ORACLE)
oracle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oracle)


def _clang_ok():
    exe = shutil.which("clang")
    if not exe:
        return False
    out = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout
    return "clang version" in out


pytestmark = pytest.mark.skipif(not _clang_ok(), reason="clang not available")

ZERO = dict.fromkeys(["if", "switch", "case", "default", "for", "while", "do"], 0)


def counts(**kw):
    return {**ZERO, **kw}


def run(tmp_path, text, main="/t/main.c"):
    path = tmp_path / "x.i"
    path.write_bytes(text.encode())
    return oracle.run(str(path), main)


def brief(res):
    return [(f["name"], f["line"], f["calls"], f["counts"]) for f in res["functions"]]


def test_function_pointer_calls_are_not_direct(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
int g(int);
int (*fp)(int);
int f(int (*cb)(int), int x)
{
  cb(x);
  fp(x);
  (*cb)(x);
  (*g)(x);
  (g)(x);
  return g(x);
}
''')
    assert res["accepted"] is True and res["diagnostics"] == []
    # (g)(x) is ParenExpr -> DeclRefExpr (kept); (*g)(x) goes through a UnaryOperator (not kept)
    assert brief(res) == [("f", 3, ["g", "g"], counts())]


def test_switch_case_default_and_loops(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
int h(int x)
{
  switch (x) {
  case 1: x++; break;
  case 2:
  case 3: if (x) x--; break;
  default: for (;;) { while (x) x--; do x++; while (x < 3); break; }
  }
  if (__builtin_expect(x, 1)) return 1;
  return 0;
}
''')
    assert res["accepted"] is True
    assert brief(res) == [("h", 1, ["__builtin_expect"],
                           counts(**{"if": 2, "switch": 1, "case": 3, "default": 1,
                                     "for": 1, "while": 1, "do": 1}))]


def test_nested_calls_are_preorder_and_duplicates_kept(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
int a(int, int); int b(int); int c(void); int d(int); int e(void);
int n(void)
{
  a(b(c()), d(e()));
  return c() + c();
}
''')
    assert brief(res) == [("n", 2, ["a", "b", "c", "d", "e", "c", "c"], counts())]


def test_header_function_excluded_and_line_markers_followed(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
# 1 "/t/h.h" 1
static inline int hi(int x) { return x; }
# 5 "/t/main.c" 2
int m(void) { return hi(1); }



# 100 "/t/main.c"
int
late(void)
{
  return m();
}
# 7 "/t/other.h" 1
int other(void) { return 0; }
# 200 "/t/main.c" 2
int last(void) { return m() + late(); }
''')
    assert res["accepted"] is True
    # hi() (h.h) and other() (other.h) are dropped; lines are the presumed lines of main.c.
    # late: declarator name on presumed line 101, return type on line 100.
    assert brief(res) == [("m", 5, ["hi"], counts()),
                          ("late", 101, ["m"], counts()),
                          ("last", 200, ["m", "late"], counts())]
    assert [f["line_begin"] for f in res["functions"]] == [5, 100, 200]


def test_statement_expression_is_counted(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
int g(int);
int s(int x)
{
  int y = ({ int t = g(1); if (t) t++; for (;;) break; t; });
  return y + g(x);
}
''')
    assert brief(res) == [("s", 2, ["g", "g"], counts(**{"if": 1, "for": 1}))]


def test_knr_definition_and_rejection(tmp_path):
    res = run(tmp_path, '''# 1 "/t/main.c"
int g(int);
int old(a, b) int a; char *b; { return g(a); }
''')
    assert res["accepted"] is True
    assert brief(res) == [("old", 2, ["g"], counts())]
    bad = run(tmp_path, '''# 1 "/t/main.c"
int broken(void) { return undeclared_name; }
''')
    assert bad["accepted"] is False
    assert "undeclared_name" in bad["diagnostics"][0]["message"]


def test_array_filler_and_binary_conditional(tmp_path):
    """Initializers after an array filler are walked; `a ?: b` evaluates `a` once."""
    res = run(tmp_path, '''# 1 "/t/main.c"
int f(int); int g(int);
int h(void)
{
  int a[4] = { [2] = f(1), g(2) };
  int r = f(3) ?: g(4);
  return r + a[0];
}
''')
    assert res["accepted"] is True
    # semantic list of a: filler, 0, 0, f(1), g(2); the JSON keeps them under "array_filler"
    assert brief(res) == [("h", 2, ["f", "g", "f", "g"], counts())]


def test_lenient_tier_only_after_strict_rejection(tmp_path):
    lenient = tmp_path / "old.i"
    lenient.write_bytes(b'# 1 "/t/main.c"\nvoid main() { helper(1); }\nhelper(x) { return x; }\n')
    res = oracle.run_tiered(str(lenient), "/t/main.c")
    assert (res["accepted"], res["tier"]) == (True, "lenient")
    assert res["flags"][-len(oracle.LENIENT_FLAGS):] == oracle.LENIENT_FLAGS and res["strict_diagnostics"]
    assert brief(res) == [("main", 1, ["helper"], counts()), ("helper", 2, [], counts())]
    strict = tmp_path / "ok.i"
    strict.write_bytes(b'# 1 "/t/main.c"\nint z(void) { return 0; }\n')
    assert oracle.run_tiered(str(strict), "/t/main.c")["tier"] == "strict"
    broken = tmp_path / "bad.i"
    broken.write_bytes(b'# 1 "/t/main.c"\nint z(void) { return undeclared_name; }\n')
    res = oracle.run_tiered(str(broken), "/t/main.c")
    assert (res["accepted"], res["tier"]) == (False, "lenient")
    assert "undeclared_name" in res["diagnostics"][0]["message"]


def test_children_helper():
    node = {"kind": "InitListExpr", "array_filler": [{"kind": "ImplicitValueInitExpr"}, {"kind": "CallExpr"}]}
    assert [c["kind"] for c in oracle.children(node)] == ["ImplicitValueInitExpr", "CallExpr"]
    assert oracle.children({"kind": "OpaqueValueExpr", "inner": [{"kind": "CallExpr"}]}) == []


def test_main_path_windows_spelling(tmp_path):
    res = run(tmp_path, '''# 1 "/mnt/c/w/main.c"
int z(void) { return 0; }
''', main=r"C:\w\main.c")
    assert [f["name"] for f in res["functions"]] == ["z"]
