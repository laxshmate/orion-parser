"""The tolerant mode (docs/specs/c-property-graph-spec.md §13): what cannot be parsed is cut out and listed.

The exact checks (balanced breakages of 3000 functions, broken nesting against Clang, files cut at every token) are
tools/conformance/check_c_recovery.py; these tests pin the behaviour on small files, the cfg / figure / list /
CLI / engine surface of the Error node, and the strict mode that still fails.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import time

import pytest

from orionparser.engine import Server
from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.graph.lists import build_rows
from orionparser.graph.render import render
from orionparser.graph.views import build_view
from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
from orionparser.languages.c.source_map import analyze_c_unit

try:
    select_preprocessor()
    SKIP = None
except PreprocessorNotFound:
    SKIP = "no C preprocessor"
pytestmark = pytest.mark.skipif(SKIP is not None, reason=str(SKIP))

SRC = Path(__file__).resolve().parents[2] / "src"

THREE = """\
int add(int a, int b) { return a + b; }
int bad(int a) {
    return a + ;
}
int mul(int a, int b) { return a * b; }
"""


def build(tmp_path, text, name="x.c", tolerant=True, **options):
    path = tmp_path / name
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    unit = analyze_c_unit(path, root=tmp_path, tolerant=tolerant, **options)
    return build_c_graph(unit, root=tmp_path)


def functions(g):
    return sorted((d["name"], d["line"]) for _, d in g.nodes(data=True)
                  if d["kind"] == M.FUNC and d.get("is_definition") and not d.get("in_system_header"))


def errors(g):
    return [(e["stage"], e["granularity"], e["line"]) for e in g.graph["errors"]]


def test_one_broken_statement_keeps_the_other_functions(tmp_path):
    g = build(tmp_path, THREE)
    assert functions(g) == [("add", 1), ("bad", 2), ("mul", 5)]
    assert errors(g) == [("parse", "statement", 3)]
    error = g.graph["errors"][0]
    assert (error["line"], error["col"], error["end_line"]) == (3, 5, 3) and error["function"] == "bad"
    assert error["spelling"].strip() == "return a + ;" and error["message"] == "unexpected ';'"
    assert validate_graph(g) == []
    partial = {d["name"]: d.get("partial", False) for _, d in g.nodes(data=True) if d["kind"] == M.FUNC
               and d.get("is_definition") and not d.get("in_system_header")}
    assert partial == {"add": False, "bad": True, "mul": False}
    # the Error node stands in the cfg of bad, between entry and exit
    node = next(n for n, d in g.nodes(data=True) if d["kind"] == M.ERROR)
    assert g.nodes[node]["granularity"] == "statement"
    assert [(u, v) for u, v, d in g.edges(data=True) if d["layer"] == M.CFG and "bad" in u] == [
        ("x.c::bad#entry", node), (node, "x.c::bad#exit")]


def test_strict_mode_still_fails(tmp_path):
    with pytest.raises(ValueError, match=r"x\.c:3:\d+: unexpected ';'"):
        build(tmp_path, THREE, tolerant=False)


def test_a_valid_file_is_the_same_in_both_modes(tmp_path):
    text = "#include <stdio.h>\nstatic int n;\nint f(int a){ if (a) { n++; } return n; }\nint main(void){ return f(2); }\n"
    strict, tolerant = build(tmp_path, text, tolerant=False), build(tmp_path, text, tolerant=True)
    assert tolerant.graph["errors"] == [] and tolerant.graph["assumed_types"] == []
    assert sorted(strict.nodes(data=True), key=lambda n: n[0]) == sorted(tolerant.nodes(data=True), key=lambda n: n[0])
    edges = lambda g: sorted((u, v, json.dumps(d, sort_keys=True)) for u, v, d in g.edges(data=True))
    assert edges(strict) == edges(tolerant)


def test_statement_block_and_body_granularities(tmp_path):
    g = build(tmp_path, """\
        int a(int x) { int y = ; return x; }
        int b(int x) {
          for (int i = 0; i < x; i++) {
            if (i) { x += ; }
            x++;
          }
          return x;
        }
        int c(void) { return 3; }
        """)
    assert functions(g) == [("a", 1), ("b", 2), ("c", 9)]
    assert errors(g) == [("parse", "statement", 1), ("parse", "statement", 4)]
    # b keeps the loop, the other statements and its return in the cfg
    texts = {d["text"] for n, d in g.nodes(data=True) if d["file"] == "x.c" and d["line"] >= 2 and d["kind"] != M.ERROR}
    assert any("x++" in t for t in texts) and any("return x" in t for t in texts)


def test_two_errors_in_one_statement_widen_to_the_enclosing_block_and_body(tmp_path):
    g = build(tmp_path, """\
        int a(int x) {
          if (x) {
            x = ( ;
          }
          return x;
        }
        int b(void) { return 1; }
        """)
    assert functions(g) == [("a", 1), ("b", 7)]
    assert all(stage == "parse" for stage, _, _ in errors(g)) and errors(g)


@pytest.mark.parametrize("text, expected_functions, expected_error_lines", [
    # a closing brace is missing: the function is closed where the next one starts
    ("int a(void){return 1;}\nint b(void){\n  if (1) {\n  return 2;\n}\nint c(void){return 3;}\nint d(void){return 4;}\n",
     [("a", 1), ("b", 2), ("c", 6), ("d", 7)], [3]),
    # an extra closing brace: what follows it is cut up to the next declaration
    ("int a(void){return 1;}\nint b(void){\n  int x = 1;\n  }\n  x = 2;\n  return x;\n}\nint c(void){return 3;}\n",
     [("a", 1), ("b", 2), ("c", 8)], [6]),
    # the file ends inside a function: every complete declaration before it stays
    ("int a(void){return 1;}\nint k = 3;\nint b(void){\n  int x = 1;\n  if (x) {\n    x = 2;",
     [("a", 1), ("b", 3)], [4]),
])
def test_broken_nesting(tmp_path, text, expected_functions, expected_error_lines):
    g = build(tmp_path, text)
    assert functions(g) == expected_functions
    assert [line for _, _, line in errors(g)][:1] == expected_error_lines[:1]
    assert validate_graph(g) == []


def test_truncated_file_keeps_the_complete_declarations(tmp_path):
    g = build(tmp_path, "int a(void){return 1;}\nint k = 3;\nint b(void){\n  int x = 1;\n  if (x) {\n    x = 2;")
    names = {d["name"] for _, d in g.nodes(data=True) if d["kind"] in (M.FUNC, M.VAR)
             and not d.get("in_system_header") and d.get("role") in (None, "global")}
    assert {"a", "k", "b"} <= names


def test_head_and_declaration_errors_remove_the_declaration(tmp_path):
    g = build(tmp_path, "int a(void){return 1;}\nint b(int x,, int y){return 2;}\nstruct T { int b };\nint c(void){return 3;}\n")
    assert functions(g) == [("a", 1), ("c", 4)]
    assert errors(g) == [("parse", "declaration", 2), ("parse", "declaration", 3)]


def test_unknown_types_are_assumed(tmp_path):
    g = build(tmp_path, """\
        #include "nothing_here.h"
        uint8_t g;
        int f(uint8_t a, foo_t *p) { foo_t *q = (foo_t *)p; return a + (int)sizeof(uint32_t); }
        int h(void) { return 1; }
        """)
    assert functions(g) == [("f", 3), ("h", 4)]
    assert sorted(item["name"] for item in g.graph["assumed_types"]) == ["foo_t", "uint8_t"]
    # the missing header, then each name taken for a type at its first use (assumed_type)
    assert errors(g) == [("preprocess", "statement", 1), ("parse", "token", 2), ("parse", "token", 3)]
    assert [e["assumed_type"] for e in g.graph["errors"]] == [False, True, True]
    assert g.graph["errors"][1]["message"] == "assumed type name 'uint8_t'"


def test_preprocessing_errors_are_recorded_and_the_unit_goes_on(tmp_path):
    g = build(tmp_path, """\
        #include <no_such_header_xyz.h>
        #error stop here
        int a(void) { return 1; }
        #if 1
        int b(void) { return 2; }
        """)
    assert functions(g) == [("a", 3), ("b", 5)]
    assert errors(g) == [("preprocess", "statement", 1), ("preprocess", "statement", 2), ("preprocess", "statement", 4)]
    row = g.graph["errors"][1]
    assert row["message"] == "#error stop here" and row["spelling"] == "#error stop here"


def test_lexical_errors_are_recorded(tmp_path):
    g = build(tmp_path, "int a(void) { int x = 1 @ 2; return x; }\nint b(void) { return 2; }\n")
    assert functions(g) == [("a", 1), ("b", 2)]
    assert [e["stage"] for e in g.graph["errors"]] == ["parse"]


def test_semantic_errors_of_the_grammar_are_cut_too(tmp_path):
    g = build(tmp_path, """\
        int a(void) { goto nowhere; return 1; }
        int b(int x) { case 1: return x; }
        int c(int x) { break; return x; }
        int d(void) { return 2; }
        """)
    assert functions(g) == [("a", 1), ("b", 2), ("c", 3), ("d", 4)]
    assert [line for _, _, line in errors(g)] == [1, 2, 3]


def test_a_file_of_nothing_but_junk_and_an_empty_file(tmp_path):
    assert functions(build(tmp_path, "", name="empty.c")) == []
    g = build(tmp_path, "return 1;\n}\n}\n", name="junk.c")
    assert functions(g) == [] and len(g.graph["errors"]) >= 1


def test_many_errors_finish_in_bounded_time(tmp_path):
    body = "".join(f"int f{i}(int x) {{ int y = ; x = x + ; return x; }}\n" for i in range(150))
    started = time.perf_counter()
    g = build(tmp_path, body + "int last(void) { return 0; }\n")
    assert time.perf_counter() - started < 60
    assert ("last", 151) in functions(g) and len(functions(g)) == 151


def test_the_flowchart_shows_the_error_node_in_every_format(tmp_path):
    g = build(tmp_path, THREE)
    view = build_view(g, "flowchart", "bad")
    node = next(n for n in view["nodes"] if n["type"] == "error")
    assert node["label"] == "解析できない範囲（行 3）" and "unexpected ';'" in node["detail"]
    assert "解析できない範囲（行 3）" in render(view, "mermaid") and "classDef error" in render(view, "mermaid")
    assert "解析できない範囲（行 3）" in render(view, "dot") and 'style="dashed,filled"' in render(view, "dot")
    svg = render(view, "svg")
    assert 'data-type="error"' in svg and "解析できない範囲" in svg


def test_list_errors_and_the_partial_column(tmp_path):
    g = build(tmp_path, THREE)
    rows = build_rows(g, "errors")
    assert len(rows) == 1 and rows[0]["kind"] == "error" and rows[0]["line"] == 3 and rows[0]["stage"] == "parse"
    functions_ = {r["name"]: r["partial"] for r in build_rows(g, "functions")}
    assert functions_ == {"add": False, "bad": True, "mul": False}


def run_cli(*argv):
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "orionparser", *argv], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_cli_is_tolerant_by_default_and_strict_on_request(tmp_path):
    path = tmp_path / "x.c"
    path.write_text(THREE, encoding="utf-8", newline="\n")
    done = run_cli("list", "--kind", "functions", "--format", "tsv", "--no-cache", str(path))
    assert done.returncode == 0, done.stderr
    assert "[WARN]" in done.stderr and "x.c:3:5: unexpected ';'" in done.stderr
    lines = [line.split("\t") for line in done.stdout.splitlines()]
    assert lines[0][-1] == "partial" and [(r[0], r[-1]) for r in lines[1:]] == [("add", "false"), ("bad", "true"),
                                                                                  ("mul", "false")]
    done = run_cli("list", "--kind", "errors", "--format", "tsv", "--no-cache", str(path))
    assert done.returncode == 0 and "unexpected ';'" in done.stdout
    done = run_cli("list", "--kind", "functions", "--strict", "--no-cache", str(path))
    assert done.returncode == 1 and "[FAIL]" in done.stderr and "unexpected ';'" in done.stderr
    done = run_cli("graph", "--kind", "flowchart", "--symbol", "bad", "--format", "mermaid", "--no-cache", str(path))
    assert done.returncode == 0 and "解析できない範囲" in done.stdout
    done = run_cli("analyze", "--no-cache", str(path))
    assert done.returncode == 0 and "mul" in done.stdout
    report = json.loads(done.stdout)
    report = report[0] if isinstance(report, list) else report
    assert [e["message"] for e in report["errors"]] == ["unexpected ';'"]


def test_the_parse_command_stays_strict(tmp_path):
    path = tmp_path / "x.c"
    path.write_text(THREE, encoding="utf-8", newline="\n")
    done = run_cli("parse", str(path))
    assert "FAIL" in done.stdout


def test_engine_returns_the_result_and_the_errors(tmp_path):
    (tmp_path / "x.c").write_text(THREE, encoding="utf-8", newline="\n")
    server = Server()
    server.dispatch("initialize", {"rootPath": str(tmp_path), "useCache": False})
    symbols = server.dispatch("document/symbols", {"file": "x.c"})
    assert [s["name"] for s in symbols] == ["add", "bad", "mul"]
    assert [e["line"] for e in server._envelope["errors"]] == [3]
    detail = server.dispatch("document/errors", {"file": "x.c"})
    assert detail["errors"][0]["message"] == "unexpected ';'" and detail["assumedTypes"] == []
    view = server.dispatch("graph/build", {"kind": "flowchart", "file": "x.c", "symbol": "bad"})
    assert any(n["type"] == "error" for n in view["nodes"]) and view["errors"][0]["line"] == 3
    assert any("解析できない範囲" in w["message"] for w in view["warnings"])
    done = server.dispatch("workspace/analyze", {"files": ["x.c"]})
    assert done["analyzed"] == 1 and done["errors"]["x.c"][0]["line"] == 3
    rows = server.dispatch("workspace/list", {"kind": "errors", "files": ["x.c"]})
    assert len(rows["rows"]) == 1
    strict = Server()
    strict.dispatch("initialize", {"rootPath": str(tmp_path), "useCache": False, "strict": True})
    with pytest.raises(Exception):
        strict.dispatch("document/symbols", {"file": "x.c"})


def test_the_cache_keeps_a_tolerant_graph_and_keeps_the_modes_apart(tmp_path):
    from orionparser.graph.cache import load_or_build
    path = tmp_path / "x.c"
    path.write_text(THREE, encoding="utf-8", newline="\n")
    cache = tmp_path / "cache"
    first = load_or_build(path, root=tmp_path, cache_dir=cache, tolerant=True)
    second = load_or_build(path, root=tmp_path, cache_dir=cache, tolerant=True)
    assert not first.graph["cache"]["hit"] and second.graph["cache"]["hit"]
    assert second.graph["errors"] == first.graph["errors"] and len(second.graph["errors"]) == 1
    with pytest.raises(ValueError):
        load_or_build(path, root=tmp_path, cache_dir=cache)


def test_a_project_merges_the_errors_of_its_files(tmp_path):
    from orionparser.graph.project import build_project
    (tmp_path / "a.c").write_text(THREE, encoding="utf-8", newline="\n")
    (tmp_path / "b.c").write_text("int ok(void) { return 1; }\nint no(void) { return ; ; }\n", encoding="utf-8",
                                  newline="\n")
    g = build_project(tmp_path, tolerant=True, use_cache=False)
    assert [e["file"] for e in g.graph["errors"]] == ["a.c"]
    assert g.graph["units"] and not any(u.get("error") for u in g.graph["units"])


def test_over_the_retry_limit_the_rest_is_cut_coarsely_but_the_signatures_stay(tmp_path, monkeypatch):
    from orionparser.languages.c import recovery
    monkeypatch.setattr(recovery, "MAX_RETRIES", 5)
    body = "".join(f"int f{i}(int x) {{ int y = ; x = x + ; return x; }}" + chr(10) for i in range(20))
    g = build(tmp_path, body + "int last(void) { return 0; }" + chr(10))
    assert len(functions(g)) == 21 and ("last", 21) in functions(g)
    assert {granularity for _, granularity, _ in errors(g)} >= {"statement", "body"}


def test_a_header_that_turns_up_later_rebuilds_the_cached_graph(tmp_path):
    from orionparser.graph.cache import load_or_build
    (tmp_path / "x.c").write_text('#include "later.h"\nint f(T a) { return a; }\nint g(void) { return 1; }\n',
                                  encoding="utf-8", newline="\n")
    cache = tmp_path / "cache"
    first = load_or_build(tmp_path / "x.c", root=tmp_path, cache_dir=cache, tolerant=True)
    assert [e["stage"] for e in first.graph["errors"]] == ["preprocess", "parse"] and first.graph["assumed_types"]
    assert load_or_build(tmp_path / "x.c", root=tmp_path, cache_dir=cache, tolerant=True).graph["cache"]["hit"]
    (tmp_path / "later.h").write_text("typedef int T;\n", encoding="utf-8", newline="\n")
    again = load_or_build(tmp_path / "x.c", root=tmp_path, cache_dir=cache, tolerant=True)
    assert not again.graph["cache"]["hit"] and again.graph["errors"] == [] and again.graph["assumed_types"] == []


# -- the equivalence of §13.4: the tolerant graph is the strict graph of the file with the Error ranges rewritten ------
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "conformance"))
import recovery_equiv as equiv      # noqa: E402


def equivalence(tmp_path, text, name="x.c", **options):
    """-> (differences, tolerant graph): the strict graph of the rewritten file against the tolerant graph."""
    path = tmp_path / name
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    broken = path.read_text(encoding="utf-8")
    unit = analyze_c_unit(path, root=tmp_path, tolerant=True, **options)
    tolerant = build_c_graph(unit, root=tmp_path)
    in_macro = any(d["kind"] == M.ERROR and d["from_macro"] for _, d in tolerant.nodes(data=True))
    edit = None
    if in_macro:
        new, assumed = equiv.rewrite_preprocessed(unit.source, unit.errors)
        edit = (lambda source: new)
    else:
        new, assumed = equiv.rewrite(broken, tolerant.graph["errors"], tolerant.graph["main_file"])
        path.write_text(new, encoding="utf-8", newline="\n")
        assert new.count("\n") == broken.count("\n")                  # no line is added or removed
    forced = ()
    if assumed:
        (tmp_path / "assumed_types.h").write_text("".join(f"typedef int {n};\n" for n in assumed), encoding="utf-8")
        forced = (str(tmp_path / "assumed_types.h"),)
    strict = build_c_graph(analyze_c_unit(path, root=tmp_path, tolerant=False, forced_includes=forced,
                                          edit_preprocessed=edit, **options), root=tmp_path)
    key = next((d["file"] for _, d in strict.nodes(data=True) if str(d.get("file", "")).endswith("assumed_types.h")),
               None)
    return equiv.equivalence_diff(strict, tolerant, key, sorted(set(assumed))), tolerant


EQUIVALENCE_CASES = {
    "statement": THREE,
    "stray else keeps the if chain": """\
        int f(int k, int *p) {
            *p = 1;
            else if (k == 0)
                return 0;
            else
                return 1;
        }
        """,
    "error in the body of a for": """\
        int f(int n, int *p) {
            int i;
            for (i = 0; i < n; i++)
                p[i] = i + ;
            return n;
        }
        """,
    "error in the condition of an if": """\
        int f(int n) {
            if (n > ) return 1;
            else return 2;
        }
        """,
    "doubled keyword": """\
        int f(int n) {
            if if (n > 1) return 1;
            return 0;
        }
        """,
    "unknown type": "int h(void) {\n    foo_t y;\n    return 1;\n}\n",
    "lexical error": "int h(int x) {\n    return x + @ 1;\n}\nint k(void) { return 2; }\n",
    "missing header": '#include "nowhere.h"\nint f(T a) { return a; }\nint g(void) { return 1; }\n',
    "macro call with too few arguments": "#define ADD(a, b) ((a) + (b))\nint f(int x) {\n    ADD(x);\n    return x;\n}\n",
    "unclosed body": "int f(int a) {\n    int x = a;\n    x = x + 1;\nint g(void) { return 1; }\n",
    "stray closing brace": "int f(void) { return 1; }\n}\nint g(void) { return 2; }\n",
    "truncated in a statement": "int f(int a) {\n    int x = a;\n    if (x > 1) { x = x +",
    "head of a function": "int f(int a, ) { return a; }\nint g(void) { return 1; }\n",
    "declaration": "struct s { int a; int , b; };\nint g(void) { return 1; }\n",
    "error inside a macro expansion": """\
        #define SET(p, v) { int *q_ = (p); *q_ = (v); }
        int f(int *p) {
            SET(p, else 1);
            return *p;
        }
        """,
}


@pytest.mark.parametrize("text", list(EQUIVALENCE_CASES.values()), ids=list(EQUIVALENCE_CASES))
def test_the_tolerant_graph_is_the_strict_graph_of_the_rewritten_file(tmp_path, text):
    differences, tolerant = equivalence(tmp_path, text)
    assert differences == []
    assert tolerant.graph["errors"]


def test_a_smaller_statement_is_cut_when_the_error_is_in_the_body_of_a_control_statement(tmp_path):
    g = build(tmp_path, EQUIVALENCE_CASES["error in the body of a for"])
    assert [(e["granularity"], e["line"], e["end_line"]) for e in g.graph["errors"]] == [("statement", 4, 4)]
    g = build(tmp_path, EQUIVALENCE_CASES["stray else keeps the if chain"], name="y.c")
    assert [(e["granularity"], e["line"], e["end_line"]) for e in g.graph["errors"]] == [("statement", 3, 3)]
    assert sum(1 for _, d in g.nodes(data=True) if d["kind"] == M.JUMP) == 2          # both returns kept


def test_the_error_ids_take_no_number_of_the_functions_nodes(tmp_path):
    broken = build(tmp_path, EQUIVALENCE_CASES["error in the body of a for"])
    assert [n for n in broken.nodes if "@error" in n] == ["x.c::f@error#1"]
