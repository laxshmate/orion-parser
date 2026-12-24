"""The VS Code bridge (``python -m orionparser.vscode_bridge <command> <path>``) on Python files.

Python is analysed on the property graph (``graph/py_legacy.py``); every command keeps the keys of the legacy
JSON the extension reads (vscode-extension/src) and adds the graph's information in new keys.  The values are
the facts of the sample below (lines as CPython reports them).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

SAMPLE = '''\
import os
from collections import OrderedDict as OD

LIMIT = 10


def helper(value):
    """Double a value."""
    return value * 2


def process(items, scale=1):
    """Process items."""
    total = 0
    for item in items:
        if item > LIMIT:
            continue
        total += helper(item) * scale
    print(total)
    return total


class Shape:
    """A shape."""
    sides: int = 0

    def __init__(self, name):
        self.name = name

    @property
    def label(self):
        return self.name.upper()

    def area(self):
        raise NotImplementedError


class Square(Shape):
    def area(self):
        size = self.side()
        return size * size

    def side(self):
        return 2


def main():
    data = [1, 2, 3]
    result = process(data)
    sq = Square("sq")
    return sq.area() + result


data = b"\\xff\\x00" + bytes(1)
main()
'''


def bridge(command: str, target: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-m", "orionparser.vscode_bridge", command, str(target)],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data.get("success") is True, data
    return data


@pytest.fixture(scope="module")
def sample(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("bridge") / "sample.py"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def everything(sample) -> dict:
    return bridge("all", sample)


# ---------------------------------------------------------------------------------------------
# symbols
# ---------------------------------------------------------------------------------------------
def test_symbols(sample):
    symbols = bridge("symbols", sample)["symbols"]
    assert set(symbols) == {"functions", "classes", "variables", "imports"}
    functions = {(s["name"], s["scope"], s["line"]) for s in symbols["functions"]}
    assert functions == {("helper", "<module>", 7), ("process", "<module>", 12), ("__init__", "Shape", 27),
                         ("label", "Shape", 31), ("area", "Shape", 34), ("area", "Square", 39),
                         ("side", "Square", 43), ("main", "<module>", 47)}
    for item in symbols["functions"] + symbols["classes"] + symbols["variables"] + symbols["imports"]:
        assert {"name", "kind", "scope", "line"} <= set(item)
    helper = next(s for s in symbols["functions"] if s["name"] == "helper")
    assert helper["docstring"] == "Double a value."
    assert {(s["name"], s["line"]) for s in symbols["classes"]} == {("Shape", 23), ("Square", 38)}
    assert next(s for s in symbols["classes"] if s["name"] == "Square")["bases"] == ["Shape"]
    variables = {(s["name"], s["scope"], s["line"]) for s in symbols["variables"]}
    assert {("LIMIT", "<module>", 4), ("sides", "Shape", 25), ("self.name", "Shape.__init__", 28),
            ("total", "process", 14), ("size", "Square.area", 40), ("data", "<module>", 54)} <= variables
    assert [(s["name"], s["line"]) for s in symbols["imports"]] == [("os", 1), ("OD", 2)]


# ---------------------------------------------------------------------------------------------
# call tree
# ---------------------------------------------------------------------------------------------
def test_calltree(sample):
    ct = bridge("calltree", sample)
    assert {"functions", "calls"} <= set(ct)
    assert ct["functions"] == ["helper", "process", "Shape.__init__", "Shape.label", "Shape.area", "Square.area",
                               "Square.side", "main"]
    calls = [tuple(c) for c in ct["calls"]]
    # every call of the file, as [caller, spelling of the callee] (the legacy shape)
    assert calls == [("process", "helper"), ("process", "print"), ("Shape.label", "self.name.upper"),
                     ("Square.area", "self.side"), ("main", "process"), ("main", "Square"), ("main", "sq.area"),
                     ("<module>", "bytes"), ("<module>", "main")]
    resolved = {(u, v): c for u, v, c in ct["resolved_calls"]}
    assert resolved[("process", "helper")] == "direct"
    assert resolved[("main", "process")] == "direct"
    assert resolved[("Square.area", "Square.side")] == "candidate"     # self.side(): a subclass may override
    assert resolved[("main", "Shape.__init__")] == "candidate"         # Square("sq") runs the inherited __init__
    assert resolved[("main", "Square.area")] in ("direct", "candidate")
    details = {(d["caller"], d["callee"]): d for d in ct["call_details"]}
    assert details[("process", "print")]["certainty"] == "builtin"
    assert details[("process", "helper")]["line"] == 18
    assert {d["qualname"] for d in ct["function_details"]} >= {"helper", "Shape.label", "Square.side"}


def test_calltree_folder(tmp_path):
    (tmp_path / "main.py").write_text("from util import helper\n\ndef main():\n    helper()\n\nmain()\n",
                                      encoding="utf-8")
    (tmp_path / "util.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    ct = bridge("calltree", tmp_path)
    assert set(ct["functions"]) == {"main", "helper"}
    assert ["main", "helper"] in ct["calls"]
    assert ["main", "helper", "direct"] in ct["resolved_calls"]       # the import resolved across the files


# ---------------------------------------------------------------------------------------------
# flowchart
# ---------------------------------------------------------------------------------------------
def test_flowchart(sample):
    functions = bridge("flowchart", sample)["functions"]
    assert list(functions)[:3] == ["helper", "process", "Shape.__init__"]
    assert "<module>" in functions
    process = functions["process"]
    assert {"nodes", "edges"} == set(process) or {"nodes", "edges"} <= set(process)
    for node in process["nodes"]:
        assert {"id", "type", "label", "line", "tooltip"} <= set(node)
    for edge in process["edges"]:
        assert {"from", "to", "label"} <= set(edge)
    shapes = [(n["type"], n["label"], n["line"]) for n in process["nodes"]]
    assert shapes == [("start", "開始: process(items, scale=1)", 12), ("process", "total = 0", 14),
                      ("loop_start", "for item in items", 15), ("decision", "if item > LIMIT", 16),
                      ("process", "total += helper(item) * scale", 18),
                      ("loop_end", "for item in items", 15), ("io", "print(total)", 19),
                      ("return", "return total", 20), ("end", "終了", 20)]
    ids = {n["label"]: n["id"] for n in process["nodes"]}
    edges = {(e["from"], e["to"], e["label"]) for e in process["edges"]}
    loop = next(n["id"] for n in process["nodes"] if n["type"] == "loop_start")
    loop_end = next(n["id"] for n in process["nodes"] if n["type"] == "loop_end")
    assert (ids["if item > LIMIT"], loop_end, "YES / continue") in edges        # continue: to the loop end
    assert (ids["if item > LIMIT"], ids["total += helper(item) * scale"], "False") in edges
    assert (loop_end, ids["print(total)"], "") in edges                        # the loop's exit
    assert (loop, ids["if item > LIMIT"], "") in edges
    area = functions["Shape.area"]
    assert [n["type"] for n in area["nodes"]][:2] == ["start", "process"]       # raise: a process box


# ---------------------------------------------------------------------------------------------
# DFD
# ---------------------------------------------------------------------------------------------
def test_dfd(sample):
    dfd = bridge("dfd", sample)
    assert {"functions", "cross_function_flows"} <= set(dfd)
    process = dfd["functions"]["process"]
    assert {"params", "returns", "variables", "calls"} <= set(process)
    assert process["params"] == ["items", "scale"]
    assert process["returns"] == ["total"]
    total = process["variables"]["total"]
    assert [(d["expr"], d["line"]) for d in total["defined_at"]] == [("0", 14),
                                                                    ("total += helper(item) * scale", 18)]
    assert {"expr": "return", "line": 20} in total["used_at"]
    assert [(c["func"], c["args"], c["result_var"], c["line"]) for c in process["calls"]] == \
        [("print", ["total"], "", 19)]
    main = dfd["functions"]["main"]
    assert main["calls"][0]["func"] == "process" and main["calls"][0]["result_var"] == "result"
    flows = {(f["from_func"], f["from_var"], f["to_func"], f["to_param"]) for f in dfd["cross_function_flows"]}
    assert ("main", "data", "process", "items") in flows
    assert ("process", "total", "main", "result") in flows


# ---------------------------------------------------------------------------------------------
# class diagram
# ---------------------------------------------------------------------------------------------
def test_classdiagram(sample):
    classes = bridge("classdiagram", sample)["classes"]
    assert set(classes) == {"Shape", "Square"}
    shape = classes["Shape"]
    assert {"name", "bases", "docstring", "attributes", "methods", "line"} <= set(shape)
    assert shape["docstring"] == "A shape." and shape["line"] == 23
    attrs = {(a["name"], a["type"], a["default"], a["kind"]) for a in shape["attributes"]}
    assert attrs == {("sides", "int", "0", "class"), ("name", "", "name", "instance")}
    assert [m["name"] for m in shape["methods"]] == ["__init__", "@property label", "area"]
    assert next(a for a in shape["attributes"] if a["name"] == "name")["assigned_in"] == ["__init__"]
    assert classes["Square"]["bases"] == ["Shape"]


# ---------------------------------------------------------------------------------------------
# tokens / ast / all
# ---------------------------------------------------------------------------------------------
def test_tokens_and_ast_are_json(sample):
    tokens = bridge("tokens", sample)["tokens"]
    assert tokens[0] == {"type": "IMPORT", "value": "import", "line": 1, "col": 0}
    tree = bridge("ast", sample)["ast"]
    assert tree["type"] == "Module"
    # bytes literals are JSON text (latin-1, ``bytes: true``): the AST needs no ``default=str``
    from orionparser.registry import get_pipeline
    result = get_pipeline(sample).analyze_file(sample)
    assert json.loads(json.dumps(result.ast)) == tree


def test_all(everything, sample):
    assert {"success", "file", "symbols", "calltree", "flowchart", "dfd", "classdiagram", "tokens"} <= \
        set(everything)
    assert everything["calltree"]["functions"] == bridge("calltree", sample)["functions"]
    assert set(everything["flowchart"]) == set(bridge("flowchart", sample)["functions"])
    assert everything["engine"] == "graph"


def test_other_language_keeps_legacy(tmp_path):
    js = tmp_path / "a.js"
    js.write_text("function f() { g(); }\nfunction g() {}\n", encoding="utf-8")
    ct = bridge("calltree", js)
    # JavaScript is read from its graph (stage J3): the calls as written, and what is missing by name
    assert set(ct) == {"success", "functions", "calls", "function_details", "call_details", "unavailable"}
    assert ct["functions"] == ["f", "g"] and ct["calls"] == [["f", "g"]]
    symbols = bridge("symbols", js)["symbols"]
    assert [f["name"] for f in symbols["functions"]] == ["f", "g"]
    everything = bridge("all", js)
    assert everything["calltree"]["calls"] == [["f", "g"]] and "flowchart" in everything["unsupported"]["kinds"]
    from orionparser import vscode_bridge
    for command in (vscode_bridge.cmd_flowchart, vscode_bridge.cmd_dfd, vscode_bridge.cmd_classdiagram):
        figure = command(str(js))
        assert figure["success"] is False and "図 (graph) はまだ対応していない" in figure["error"]
    (tmp_path / "b.mjs").write_text("import { f } from './a.js'; f();\n", encoding="utf-8")
    folder = bridge("calltree", tmp_path)
    assert folder["functions"] == ["f", "g"] and folder["calls"] == [["f", "g"], ["<module>", "f"]]
    ts = tmp_path / "c" / "a.ts"
    ts.parent.mkdir()
    ts.write_text("function f() { g(); }\n", encoding="utf-8")
    assert set(bridge("calltree", ts)) == {"success", "functions", "calls"}      # the legacy analysis, unchanged
