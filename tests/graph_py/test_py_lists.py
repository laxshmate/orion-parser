"""`orion-parser list` for Python and graph/py_lists.py (python-property-graph-spec.md §18).

The exact comparison with CPython's ast / symtable over the corpora is tools/conformance/check_py_lists.py; these
tests pin the shape of the rows, the four output formats, project resolution of imports, the CLI inputs and the
engine method ``workspace/list``.
"""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from orionparser.graph.lists import ListError
from orionparser.graph.py_builder import build_py_graph
from orionparser.graph.py_lists import KINDS, PY_EXTRA, build_py_rows, columns_of_py, render_py_rows

SRC = Path(__file__).resolve().parents[2] / "src"

MAIN = '''\
import os, sys as s
from . import x
from .a import b as c, d
from os.path import *
from utils import helper, Tool
X: int = 3
Y = Z = 4
a, (b2, c2) = 1, (2, 3)
for i in range(3):
    pass
[(w := q) for q in range(3)]


def deco(f):
    return f


class Base(metaclass=type):
    pass


@deco
class K(Base, object, metaclass=type, flag=True):
    v = 1
    w: int

    @staticmethod
    def m(self, a, b=2, /, c: int = 3, *args, k, j=5, **kw) -> int:
        l = lambda: 0
        helper()
        return 1

    async def am(self):
        yield 1


def run():
    global newg
    newg = 1
    Tool().go()
    return K().m(1, 2, k=0)
'''
UTILS = '''\
class Tool:
    def go(self):
        return helper()


def helper():
    return 1
'''


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pylists")
    (folder / "main.py").write_text(MAIN, encoding="utf-8")
    (folder / "utils.py").write_text(UTILS, encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def graph(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pylists_one")
    path = folder / "main.py"
    path.write_text(MAIN, encoding="utf-8")
    return build_py_graph(path, root=folder)


def by_name(rows):
    return {r["name"]: r for r in rows}


def orion(*args, **env):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True,
                          env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(SRC), **env})


def test_functions(graph):
    rows = by_name(build_py_rows(graph, "functions"))
    assert set(rows) == {"deco", "m", "am", "run"}            # the lambda is no function
    m = rows["m"]
    assert (m["kind"], m["qualname"], m["class"], m["scope"], m["line"], m["col"]) == ("method", "K.m", "K", "K", 28, 5)
    assert m["returns"] == m["type"] == "int" and m["decorators"] == ["staticmethod"]
    assert [(p["name"], p["kind"], p["default"], p["annotation"]) for p in m["params"]] == [
        ("self", "positional-only", None, None), ("a", "positional-only", None, None),
        ("b", "positional-only", "2", None), ("c", "positional-or-keyword", "3", "int"),
        ("args", "var-positional", None, None), ("k", "keyword-only", None, None),
        ("j", "keyword-only", "5", None), ("kw", "var-keyword", None, None)]
    assert rows["am"]["async"] and rows["am"]["generator"] and not rows["m"]["generator"]
    assert rows["run"]["kind"] == "function" and rows["run"]["class"] is None and rows["run"]["scope"] == "<module>"


def test_classes(graph):
    rows = by_name(build_py_rows(graph, "classes"))
    k = rows["K"]
    assert k["bases"] == ["Base", "object"] and k["metaclass"] == "type" and k["keywords"] == ["flag=True"]
    assert k["decorators"] == ["deco"] and k["methods"] == 2 and k["class_vars"] == ["v", "w"]
    assert rows["Base"]["bases"] == [] and rows["Base"]["metaclass"] == "type" and rows["Base"]["methods"] == 0


def test_globals(graph):
    rows = by_name(build_py_rows(graph, "globals"))
    # a function's `global newg`, a comprehension's iteration variable, defs, classes and imports are no globals here
    assert set(rows) == {"X", "Y", "Z", "a", "b2", "c2", "i", "w"}
    assert rows["X"]["type"] == "int" and rows["X"]["line"] == 6 and rows["X"]["assigned_lines"] == [6]
    assert rows["Z"]["col"] == 5 and rows["w"]["line"] == 11


def test_imports(graph):
    rows = build_py_rows(graph, "imports")
    assert [(r["name"], r["statement"], r["module"], r["imported"], r["alias"], r["level"], r["origin"])
            for r in rows if r["line"] <= 4] == [
        ("os", "import", "os", None, None, 0, "stdlib"), ("s", "import", "sys", None, "s", 0, "stdlib"),
        ("x", "from", ".", "x", None, 1, "relative"), ("c", "from", ".a", "b", "c", 1, "relative"),
        ("d", "from", ".a", "d", None, 1, "relative"), ("*", "from", "os.path", "*", None, 0, "stdlib")]
    assert all(r["resolved_file"] is None for r in rows)         # one file: nothing to resolve in


def test_calls(graph):
    rows = build_py_rows(graph, "calls")
    callees = [(r["caller"], r["callee"]) for r in rows]
    assert ("K.m", "helper") in callees and ("run", "Tool().go") not in callees and ("run", "<expr>") in callees
    assert all(r["direct"] == (r["certainty"] == "direct") for r in rows)
    assert [r["line"] for r in rows] == sorted(r["line"] for r in rows)


def test_project_resolves_imports_and_counts(project):
    from orionparser.graph.py_project import build_py_project
    g = build_py_project(project, use_cache=False)
    imports = [r for r in build_py_rows(g, "imports") if r["file"] == "main.py" and r["line"] == 5]
    assert sorted((r["name"], r["origin"], r["resolved_file"]) for r in imports) == [
        ("Tool", "project", "utils.py"), ("helper", "project", "utils.py")]
    functions = [r for r in build_py_rows(g, "functions") if r["name"] == "helper"]
    assert [(r["file"], r["callers"]) for r in functions] == [("utils.py", 2)]
    calls = {(r["file"], r["caller"], r["callee"]): r for r in build_py_rows(g, "calls")}
    call = calls[("main.py", "K.m", "helper")]
    assert call["callee_file"] == "utils.py" and call["direct"] and call["certainty"] == "direct"
    tool = [r for r in build_py_rows(g, "classes") if r["name"] == "Tool"][0]
    assert tool["methods"] == 1 and tool["refs"] >= 1 and tool["callers"] == 1


def test_all_and_unknown_kind(graph):
    assert {r["kind"] for r in build_py_rows(graph, "all")} == {"function", "method", "class", "global", "import",
                                                                 "call"}
    with pytest.raises(ListError):
        build_py_rows(graph, "macros")


@pytest.mark.parametrize("kind", KINDS)
def test_formats(graph, kind):
    rows = build_py_rows(graph, kind)
    assert rows
    assert json.loads(render_py_rows(rows, "json")) == json.loads(json.dumps(rows))
    columns = columns_of_py(rows)
    assert columns[:11] == ["name", "kind", "file", "line", "col", "type", "storage", "definition", "refs",
                            "callers", "callees"] and set(columns[11:]) <= set(PY_EXTRA)
    table = list(csv.reader(io.StringIO(render_py_rows(rows, "csv"), newline="")))
    assert table[0] == columns and len(table) == len(rows) + 1
    assert len(render_py_rows(rows, "tsv").splitlines()) == len(rows) + 1
    assert len(render_py_rows(rows, "markdown").splitlines()) == len(rows) + 2


def test_param_text_in_tables(graph):
    text = render_py_rows([r for r in build_py_rows(graph, "functions") if r["name"] == "m"], "csv")
    assert "self, a, b=2, c: int = 3, *args, k, j=5, **kw" in text


def test_cli_file_folder_and_lang(project):
    result = orion("list", project, "--kind", "functions", "--format", "json")
    assert result.returncode == 0, result.stderr
    names = {(r["file"], r["name"]) for r in json.loads(result.stdout.decode("utf-8"))}
    assert ("main.py", "run") in names and ("utils.py", "helper") in names
    one = orion("list", project / "utils.py", "--kind", "classes", "--format", "tsv")
    assert one.returncode == 0 and one.stdout.decode("utf-8").splitlines()[1].startswith("Tool\tclass\tutils.py")
    forced = orion("list", project, "--kind", "imports", "--lang", "python", "--format", "csv")
    assert forced.returncode == 0
    markdown = orion("list", project / "main.py", "--kind", "globals", "--format", "markdown")
    assert markdown.returncode == 0 and markdown.stdout.decode("utf-8").startswith("| name | kind |")


def test_cli_output_file_and_errors(project, tmp_path):
    out = tmp_path / "rows.csv"
    done = orion("list", project / "main.py", "--kind", "calls", "--format", "csv", "-o", out)
    assert done.returncode == 0 and b"rows)" in done.stdout and out.read_text(encoding="utf-8").startswith("name,kind")
    assert orion("list", project / "main.py", "--kind", "macros").returncode == 1        # C-only kind
    assert orion("list", project / "main.py", "--kind", "functions", "-D", "X=1").returncode == 1
    assert orion("list", tmp_path / "nope.py", "--kind", "functions").returncode == 1
    broken = tmp_path / "broken.py"
    broken.write_text("def f(:\n", encoding="utf-8")
    assert orion("list", broken, "--kind", "functions").returncode == 1


def test_c_kinds_still_rejected_for_python_only_kind(tmp_path):
    source = tmp_path / "a.c"
    source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    assert orion("list", source, "--kind", "classes").returncode == 1
    assert orion("list", source, "--kind", "functions").returncode == 0


def test_engine_workspace_list(project, tmp_path):
    from orionparser.engine import Server
    from orionparser.engine.server import RpcError
    server = Server()
    server.dispatch("initialize", {"rootPath": str(project), "cacheDir": str(tmp_path / "cache")})
    result = server.dispatch("workspace/list", {"kind": "classes", "files": ["main.py", "utils.py"]})
    assert result["files"] == ["main.py", "utils.py"] and result["columns"][:3] == ["name", "kind", "file"]
    assert {r["name"] for r in result["rows"]} == {"Base", "K", "Tool"}
    assert "bases" in result["columns"]
    with pytest.raises(RpcError):
        server.dispatch("workspace/list", {"kind": "macros", "files": ["main.py"]})
