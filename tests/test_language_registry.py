"""The language registry: a language registered here reaches the CLI and the engine with that registration alone,
and a language without a property graph is said to be unsupported (never an empty result)."""
from __future__ import annotations

import json
import sys

import networkx as nx
import pytest

from orionparser import registry
from orionparser.backends import Analysis, Backend, Unit
from orionparser.cli import main
from orionparser.engine.server import RpcError, Server
from orionparser.graph import model as M

CALLS: list[tuple] = []


class FakeAnalysis(Analysis):
    def analyze(self, path, want_ct, want_df, want_sym):
        CALLS.append(("analyze", path.name))
        output = {"file": str(path), "call_tree": {"functions": ["fake"], "calls": []}}
        return Unit(output, functions=["fake"])

    def finish(self):
        CALLS.append(("finish",))
        return {"functions": [], "calls": [["a", "b"]], "call_details": []}


class FakeBackend(Backend):
    graph_suffixes = (".fake",)
    view_kinds = ("calltree", "fakeview")
    list_kinds = ("functions", "fakes")
    engine_kinds = ("calltree", "flowchart", "fakeview")

    def add_arguments(self, command, parser):
        parser.add_argument(f"--fake-{command}", action="store_true")

    def graph_command(self, args):
        CALLS.append(("graph", args.kind, args.fake_graph))

    def list_command(self, args):
        CALLS.append(("list", args.kind, args.fake_list))

    def analysis(self, args, files):
        return FakeAnalysis()

    def engine_graph(self, server, rel, path, defines):
        CALLS.append(("engine_graph", rel))
        g = nx.MultiDiGraph()
        g.add_node("f", kind=M.FUNC, name="fake", file=rel, line=1, end_line=2, is_definition=True, type="()")
        server._graphs[(rel, defines)] = (0, g)
        return g

    def engine_merge(self, graphs):
        CALLS.append(("engine_merge", len(graphs)))
        return nx.compose_all(graphs)

    def engine_view(self, graph, kind, symbol, **options):
        CALLS.append(("engine_view", kind, symbol))
        return {"kind": kind, "title": "fake", "origin": {"file": "", "line": 1}, "nodes": [], "edges": [],
                "warnings": []}

    def engine_list(self, server, kind, names, include_system=False):
        CALLS.append(("engine_list", kind, tuple(names)))
        return {"kind": kind, "files": names, "columns": [], "rows": []}


@pytest.fixture
def fake():
    CALLS.clear()
    registry.register(registry.Language(
        "fake", "Fake", {".fake": ("orionparser.languages.python.pipeline", "PythonPipeline")},
        f"{__name__}:FakeBackend", ("parse", "graph", "views", "list", "project")))
    yield
    registry.unregister("fake")


def run(monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["orion-parser", *map(str, argv)])
    code = 0
    try:
        main()
    except SystemExit as error:
        code = 1 if isinstance(error.code, str) else error.code      # (a message is exit code 1)
    out, err = capsys.readouterr()
    return code, out, err


def test_a_registered_language_reaches_the_command_line(fake, tmp_path, monkeypatch, capsys):
    source = tmp_path / "a.fake"
    source.write_text("x\n", encoding="utf-8")
    assert run(monkeypatch, capsys, "graph", source, "--kind", "fakeview", "--fake-graph")[0] == 0
    assert run(monkeypatch, capsys, "graph", tmp_path, "--kind", "calltree")[0] == 0      # a folder of them
    assert run(monkeypatch, capsys, "graph", tmp_path, "--lang", "fake", "--kind", "calltree")[0] == 0
    assert run(monkeypatch, capsys, "list", source, "--kind", "fakes", "--fake-list")[0] == 0
    assert CALLS == [("graph", "fakeview", True), ("graph", "calltree", False), ("graph", "calltree", False),
                     ("list", "fakes", True)]
    CALLS.clear()
    (tmp_path / "b.fake").write_text("y\n", encoding="utf-8")
    code, out, _ = run(monkeypatch, capsys, "analyze", tmp_path, "--call-tree")
    assert code == 0 and CALLS == [("analyze", "a.fake"), ("analyze", "b.fake"), ("finish",)]
    assert json.loads(out)[-1]["call_tree"] == {"functions": ["fake"], "calls": [["a", "b"]], "call_details": []}
    code, out, _ = run(monkeypatch, capsys, "langs", "--json")
    assert {"language": "fake", "label": "Fake", "extensions": [".fake"],
            "can": ["parse", "graph", "views", "list", "project"]} in json.loads(out)


def test_a_registered_language_reaches_the_engine(fake, tmp_path):
    (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
    (tmp_path / "b.fake").write_text("x\n", encoding="utf-8")
    server = Server()
    server.dispatch("initialize", {"rootPath": str(tmp_path)})
    assert server.dispatch("document/symbols", {"file": "a.fake"})[0]["name"] == "fake"
    assert server.dispatch("graph/build", {"kind": "fakeview", "file": "a.fake"})["title"] == "fake"
    assert server.dispatch("workspace/analyze", {"files": ["a.fake", "b.fake"]})["analyzed"] == 2
    server.dispatch("graph/build", {"kind": "calltree", "file": "a.fake"})
    server.dispatch("workspace/list", {"kind": "functions"})
    assert ("engine_view", "fakeview", None) in CALLS and ("engine_merge", 2) in CALLS
    assert ("engine_list", "functions", ("a.fake", "b.fake")) in CALLS


def test_unregistered_again(tmp_path):
    assert registry.get_language(tmp_path / "a.fake") is None
    with pytest.raises(ValueError):
        registry.register(registry.Language("c", "C", {}))


UNSUPPORTED = {"a.ts": ("TypeScript", "function f(a: number) { return a; }\n"),
               "A.java": ("Java", "class A { void f() {} }\n"), "a.cpp": ("C++", "int f() { return 0; }\n")}


@pytest.mark.parametrize("name", UNSUPPORTED)
def test_no_empty_success_without_a_graph(name, tmp_path, monkeypatch, capsys):
    label, text = UNSUPPORTED[name]
    source = tmp_path / name
    source.write_text(text, encoding="utf-8")
    for argv in (["analyze", source], ["analyze", tmp_path], ["graph", source, "--kind", "calltree"],
                 ["graph", tmp_path, "--kind", "calltree"], ["list", source, "--kind", "functions"],
                 ["list", tmp_path, "--kind", "functions"]):
        code, out, err = run(monkeypatch, capsys, *argv)
        assert (code, out) == (1, ""), argv
        assert f"{label} の解析はまだ対応していない" in err and f"{label} でできること: parse" in err


@pytest.mark.parametrize("name, text", [("a.js", "function ("), ("a.ts", "let x: = ;"), ("a.tsx", "x = (\n"),
                                        ("A.java", "class {")])
def test_a_syntax_error_is_never_exit_code_0(name, text, tmp_path, monkeypatch, capsys):
    source = tmp_path / name
    source.write_text(text, encoding="utf-8")
    for argv in (["parse", source], ["tokens", source], ["analyze", source], ["graph", source, "--kind", "calltree"],
                 ["list", source, "--kind", "functions"]):
        assert run(monkeypatch, capsys, *argv)[0] == 1, argv


def test_a_mixed_folder_is_analyzed_and_says_once_per_language_what_was_left_out(tmp_path, monkeypatch, capsys):
    (tmp_path / "m.py").write_text("def g():\n    pass\n", encoding="utf-8")
    for name in ("b.mts", "node_modules/p/c.cts", "d.ts", "E.java"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("function f() {}\n", encoding="utf-8")
    said = ["[WARN] Java のファイル 1 個は解析していない(まだ対応していない言語)",
            "[WARN] TypeScript のファイル 3 個は解析していない(まだ対応していない言語)"]
    for argv in (["analyze", tmp_path, "--call-tree"], ["graph", tmp_path, "--kind", "calltree", "--no-cache"],
                 ["list", tmp_path, "--kind", "functions", "--no-cache"]):
        code, out, err = run(monkeypatch, capsys, *argv)
        assert code == 0, (argv, err)
        assert sorted(line for line in err.splitlines() if "解析していない" in line) == said, argv
        if argv[0] == "analyze":
            assert [entry["file"] for entry in json.loads(out)] == [str(tmp_path / "m.py"), "(cross-file merged)"]


def test_a_folder_with_nothing_to_analyze_is_an_error_said_once_per_language(tmp_path, monkeypatch, capsys):
    for name in ("a.ts", "b.ts", "c.ts"):
        (tmp_path / name).write_text("function f() {}\n", encoding="utf-8")
    for argv in (["analyze", tmp_path], ["graph", tmp_path, "--kind", "calltree"],
                 ["list", tmp_path, "--kind", "functions"]):
        code, out, err = run(monkeypatch, capsys, *argv)
        assert (code, out) == (1, ""), argv
        assert len(err.splitlines()) == 1 and "TypeScript の解析はまだ対応していない" in err and "ほか 2 個" in err


def test_source_type_reaches_the_parser_through_the_registry(tmp_path, monkeypatch, capsys):
    source = tmp_path / "a.cjs"
    source.write_text("return 1;\n", encoding="utf-8")
    for command in ("parse", "tokens"):
        assert run(monkeypatch, capsys, command, source)[0] == 0, command
        assert run(monkeypatch, capsys, command, source, "--source-type", "script")[0] == 1, command


def test_the_engine_says_a_language_is_unsupported(tmp_path):
    (tmp_path / "a.ts").write_text("function f() {}\n", encoding="utf-8")
    server = Server()
    server.dispatch("initialize", {"rootPath": str(tmp_path)})
    built = server.dispatch("graph/build", {"kind": "flowchart", "file": "a.ts"})
    assert built["unsupported"] is True and built["language"] == "typescript"
    for method, params in (("document/symbols", {"file": "a.ts"}), ("resolve/blockRange", {"file": "a.ts", "line": 1}),
                           ("resolve/symbol", {"file": "a.ts", "line": 1}),
                           ("workspace/list", {"kind": "functions", "files": ["a.ts"]})):
        with pytest.raises(RpcError) as raised:
            server.dispatch(method, params)
        assert raised.value.data["kind"] == "unsupported-language"
    failed = server.dispatch("workspace/analyze", {"files": ["a.ts"]})
    assert failed["analyzed"] == 0 and failed["failed"][0]["kind"] == "unsupported-language"


# -- JavaScript: lists and ``analyze``, no figures yet (stage J3) --------------------------------------------------
def test_javascript_has_lists_and_says_it_has_no_figures(tmp_path, monkeypatch, capsys):
    source = tmp_path / "a.js"
    source.write_text("function f() { g(); }\n", encoding="utf-8")
    assert run(monkeypatch, capsys, "list", source, "--kind", "calls")[0] == 0
    assert run(monkeypatch, capsys, "list", tmp_path, "--kind", "calls")[0] == 0
    assert run(monkeypatch, capsys, "analyze", source)[0] == 0
    for argv in ([source], [tmp_path], [source, "--lang", "javascript"], [tmp_path, "--lang", "javascript"]):
        code, out, err = run(monkeypatch, capsys, "graph", *argv, "--kind", "calltree")
        assert (code, out) == (1, "") and "JavaScript の図 (graph) はまだ対応していない" in err, argv
        assert "JavaScript でできること: parse, list, analyze" in err
    code, out, _ = run(monkeypatch, capsys, "langs", "--json")
    assert [lang["can"] for lang in json.loads(out) if lang["language"] == "javascript"] == [["parse", "list", "analyze"]]


def test_a_folder_of_python_and_javascript(tmp_path, monkeypatch, capsys):
    (tmp_path / "m.py").write_text("def g():\n    pass\n", encoding="utf-8")
    (tmp_path / "a.js").write_text("function f() {}\n", encoding="utf-8")
    code, out, err = run(monkeypatch, capsys, "analyze", tmp_path, "--call-tree")
    found = json.loads(out)
    assert code == 0 and err == "" and [e["call_tree"]["functions"] for e in found] == [["f"], ["g"], ["f", "g"]]
    assert "J7" in found[-1]["cross_file"]["unavailable"]["javascript"]
    code, out, err = run(monkeypatch, capsys, "list", tmp_path, "--kind", "functions", "--no-cache")
    assert code == 0 and [r["name"] for r in json.loads(out)] == ["g"] and "JavaScript のファイル 1 個" in err
    code, out, err = run(monkeypatch, capsys, "list", tmp_path, "--kind", "functions", "--lang", "javascript")
    assert code == 0 and [r["name"] for r in json.loads(out)] == ["f"]
    code, out, err = run(monkeypatch, capsys, "graph", tmp_path, "--kind", "calltree", "--no-cache")
    assert code == 0 and "[WARN] JavaScript のファイル 1 個は解析していない" in err


def test_the_engine_reads_javascript_symbols_and_lists_only(tmp_path):
    (tmp_path / "a.js").write_text("const x = 1;\nfunction f(a) {}\nclass C { m() {} }\n", encoding="utf-8")
    (tmp_path / "bad.js").write_text("x = (\n", encoding="utf-8")
    server = Server()
    server.dispatch("initialize", {"rootPath": str(tmp_path)})
    found = server.dispatch("document/symbols", {"file": "a.js"})
    assert [(s["name"], s["kind"], s["line"]) for s in found] == [
        ("x", "variable", 1), ("f", "function", 2), ("C", "class", 3), ("m", "function", 3)]
    rows = server.dispatch("workspace/list", {"kind": "globals", "files": ["a.js"]})
    assert [r["name"] for r in rows["rows"]] == ["x"] and "decl_kind" in rows["columns"]
    analyzed = server.dispatch("workspace/analyze", {"files": ["a.js", "bad.js"]})
    assert analyzed["analyzed"] == 1 and analyzed["failed"][0]["kind"] == "syntax"
    assert "line 2, column 1" in analyzed["failed"][0]["message"]
    built = server.dispatch("graph/build", {"kind": "flowchart", "file": "a.js"})
    assert built["unsupported"] is True and built["language"] == "javascript" and "図" in built["message"]
    for method, params in (("resolve/blockRange", {"file": "a.js", "line": 1}),
                           ("resolve/symbol", {"file": "a.js", "line": 1})):
        with pytest.raises(RpcError) as raised:
            server.dispatch(method, params)
        assert raised.value.data["kind"] == "unsupported-language"
