"""`orion-parser graph` / `analyze --engine graph` for Python (python-property-graph-spec.md §14.5)."""
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

SOURCE = '''\
class Store:
    """入れ物"""

    def __init__(self):
        self.items = []

    def add(self, item):
        """追加する"""
        if item is None:
            raise ValueError(item)
        self.items.append(item)
        return self


def main():
    store = Store()
    store.add(1)
    return len(store.items)
'''
SYMBOL = {"calltree": "main", "flowchart": "Store.add", "dfd": "Store.items", "classgraph": "Store"}


def orion(*args, **env):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True,
                          env={**os.environ, "PYTHONUTF8": "1", **env})


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pycli")
    path = folder / "store.py"
    path.write_text(SOURCE, encoding="utf-8")
    return path


@pytest.mark.parametrize("kind", sorted(SYMBOL))
@pytest.mark.parametrize("fmt", ["json", "mermaid", "dot", "svg"])
def test_graph_kinds_and_formats(source, kind, fmt, tmp_path):
    out = tmp_path / f"fig.{fmt}"
    result = orion("graph", source, "--kind", kind, "--symbol", SYMBOL[kind], "--format", fmt, "-o", out,
                   "--cache-dir", tmp_path / "cache")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    text = out.read_text(encoding="utf-8")
    assert text.strip()
    if fmt == "json":
        view = json.loads(text)
        assert view["kind"] == kind and view["language"] == "python" and view["schemaVersion"] == "1.0"
    if fmt == "svg":
        ET.fromstring(text)


def test_graph_of_a_folder_is_a_project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "util.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("from pkg.util import helper\n\ndef main():\n    return helper()\n",
                                      encoding="utf-8")
    result = orion("graph", tmp_path, "--kind", "calltree", "--symbol", "main", "--no-cache")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    view = json.loads(result.stdout.decode("utf-8"))
    edges = {(e["from"], e["to"]): e["certainty"] for e in view["edges"]}
    labels = {n["id"]: n["label"] for n in view["nodes"]}
    assert [(labels[a], labels[b], c) for (a, b), c in edges.items()] == [("main", "helper", "direct")]
    file_symbol = orion("graph", tmp_path, "--kind", "calltree", "--symbol", "pkg/util.py::helper", "--no-cache")
    assert file_symbol.returncode == 0, file_symbol.stderr.decode("utf-8", "replace")


def test_kind_language_mismatches_are_clear_errors(source, tmp_path):
    result = orion("graph", source, "--kind", "structgraph", "--no-cache")
    assert result.returncode == 1 and "C 専用" in result.stderr.decode("utf-8")
    c_file = tmp_path / "a.c"
    c_file.write_text("int f(void) { return 0; }\n", encoding="utf-8")
    result = orion("graph", c_file, "--kind", "classgraph")
    assert result.returncode == 1 and "Python 専用" in result.stderr.decode("utf-8")
    result = orion("graph", source, "--kind", "calltree", "--symbol", "nothere", "--no-cache")
    assert result.returncode == 1 and "nothere" in result.stderr.decode("utf-8")
    other = tmp_path / "a.rb"
    other.write_text("puts 1\n", encoding="utf-8")
    result = orion("graph", other, "--kind", "calltree")
    assert result.returncode == 1 and "対応していない言語" in result.stderr.decode("utf-8")


def test_lang_python_forces_a_mixed_folder(tmp_path):
    (tmp_path / "a.c").write_text("int f(void) { return 0; }\n", encoding="utf-8")
    (tmp_path / "m.py").write_text("def g():\n    pass\n", encoding="utf-8")
    result = orion("graph", tmp_path, "--kind", "classgraph", "--no-cache")
    assert result.returncode == 1                                      # a folder with C: the C path
    result = orion("graph", tmp_path, "--lang", "python", "--kind", "flowchart", "--symbol", "g", "--no-cache")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")


def test_baseline_file_diff(source, tmp_path):
    old = tmp_path / "old.py"
    old.write_text(SOURCE.replace("    return len(store.items)\n", "    print(store)\n    return 0\n"),
                   encoding="utf-8")
    result = orion("graph", source, "--kind", "calltree", "--symbol", "main", "--baseline-file", old, "--no-cache")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    view = json.loads(result.stdout.decode("utf-8"))
    marks = {n["label"]: n["change"] for n in view["nodes"]}
    assert marks["len"] == "added" and marks["print"] == "removed" and "diff" in view


def test_cache_is_used_on_the_second_run(source, tmp_path):
    cache = tmp_path / "cache"
    for _ in range(2):
        result = orion("graph", source, "--kind", "flowchart", "--symbol", "main", "--cache-dir", cache)
        assert result.returncode == 0
    assert len(list((cache / "python").glob("*.pickle"))) == 2          # the module and the project


def test_analyze_default_reads_the_graph_and_engine_legacy_is_the_old_analysis(source, tmp_path):
    graph = json.loads(orion("analyze", source, "--no-cache").stdout.decode("utf-8"))
    assert graph["engine"] == "graph"
    assert graph["call_tree"]["functions"] == ["Store.__init__", "Store.add", "main"]
    assert ["main", "Store"] in graph["call_tree"]["calls"] and ["main", "len"] in graph["call_tree"]["calls"]
    details = {(d["caller"], d["callee"]): d for d in graph["call_tree"]["call_details"]}
    add = details[("main", "store.add")]
    assert add["certainty"] == "direct" and [t["qualname"] for t in add["targets"]] == ["Store.add"]
    assert details[("main", "len")]["certainty"] == "builtin"
    assert graph["data_flow"]["variables"]["main.store"]["definitions"] == [16]
    assert {c["name"] for c in graph["symbols"]["classes"]} == {"Store"}
    legacy = json.loads(orion("analyze", "--engine", "legacy", source).stdout.decode("utf-8"))
    assert "engine" not in legacy
    by_env = json.loads(orion("analyze", source, ORION_PY_ENGINE="legacy").stdout.decode("utf-8"))
    assert "engine" not in by_env


def test_parse_json_with_bytes_literals(tmp_path):
    """H1: bytes literals stay JSON-serialisable (latin-1 text with "bytes": true)."""
    path = tmp_path / "b.py"
    path.write_text(r'x = b"\xff\x00ab"' + '\n' + r'y = rb"\d" b"z"' + '\nz = "text"\n', encoding="utf-8")
    result = orion("parse", "--json", path)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    text = result.stdout.decode("utf-8")
    strings = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "Str" and "s" in node:
                strings.append((node["s"], node.get("bytes", False)))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(json.loads(text))
    assert strings == [("\xff\x00ab", True), (r"\dz", True), ("text", False)]
    assert [s.encode("latin-1") for s, b in strings if b] == [b"\xff\x00ab", rb"\dz"]
    out = tmp_path / "b.json"
    assert orion("parse", "-o", out, path).returncode == 0 and json.loads(out.read_text(encoding="utf-8"))
