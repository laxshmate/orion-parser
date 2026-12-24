"""`orion-parser list` and graph/lists.py (docs/specs/c-property-graph-spec.md §12.16).

The exact comparison with Clang / GNU cpp over the corpus is tools/conformance/check_c_lists.py; these tests
pin the shape of the rows, the four output formats, the CLI inputs (file, folder, compile_commands.json) and the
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

from orionparser.graph.lists import KINDS, ListError, build_rows, columns_of, render_rows

SRC = Path(__file__).resolve().parents[2] / "src"

MAIN = """\
#include "inc.h"
#define SQ(x) ((x)*(x))
#define LIM 10
#undef LIM
#define LIM 20
typedef struct node { int v; struct node *next; unsigned f : 3; } node_t;
typedef enum { RED, GREEN = 5, BLUE } color_t;
union u { int i; float f; };
struct fwd;
extern int counter;
int counter = 3;
static const char *names[] = {"a", "b"};
int add(int a, int b);
static inline int twice(int x) { return add(x, x); }
int add(int a, int b) { return a + b; }
int main(void) { return twice(SQ(2)) + add(1, helper()) + counter; }
"""
INC = "#ifndef INC_H\n#define INC_H 1\nint helper(void);\n#endif\n"


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    folder = tmp_path_factory.mktemp("lists")
    (folder / "main.c").write_text(MAIN, encoding="utf-8", newline="\n")
    (folder / "inc.h").write_text(INC, encoding="utf-8", newline="\n")
    return folder


@pytest.fixture(scope="module")
def graph(project):
    from orionparser.graph.cache import load_or_build
    return load_or_build(project / "main.c", root=project, use_cache=False)


def by(rows, **want):
    return [r for r in rows if all(r.get(k) == v for k, v in want.items())]


def orion(*args, **env):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True,
                          env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(SRC), **env})


# -- rows -----------------------------------------------------------------------------------------------------
def test_functions_one_row_per_declaration(graph):
    rows = build_rows(graph, "functions")
    add = by(rows, name="add")
    assert [(r["line"], r["col"], r["definition"], r["type"]) for r in add] == \
        [(13, 5, "declaration", "int (int, int)"), (15, 5, "definition", "int (int, int)")]
    assert add[1]["callers"] == 2 and add[1]["callees"] == 0 and add[1]["refs"] == 2    # twice, main
    assert add[0]["callers"] is None                                                    # counts once per entity
    twice = by(rows, name="twice")[0]
    assert (twice["storage"], twice["inline"], twice["callers"], twice["callees"]) == ("static", True, 1, 1)
    main = by(rows, name="main")[0]
    assert main["callees"] == 3 and main["type"] == "int (void)" and main["file"] == "main.c"
    helper = by(rows, name="helper")[0]
    assert (helper["file"], helper["definition"], helper["callers"]) == ("inc.h", "declaration", 1)


def test_globals(graph):
    rows = build_rows(graph, "globals")
    counter = by(rows, name="counter")
    assert [(r["storage"], r["definition"]) for r in counter] == [("extern", "declaration"), ("", "definition")]
    assert counter[1]["refs"] == 1
    assert by(rows, name="names")[0]["type"] == "const char *[2]"      # the length the initializer gives
    assert by(rows, name="names")[0]["storage"] == "static"


def test_macros_with_parameters_body_and_undef(graph):
    rows = build_rows(graph, "macros")
    sq = by(rows, name="SQ")[0]
    assert (sq["params"], sq["body"], sq["function_like"], sq["line"], sq["col"]) == (["x"], "((x)*(x))", True, 2, 9)
    assert sq["refs"] >= 1
    lim = by(rows, name="LIM")
    assert [(r["line"], r["body"], r["undefined"], r["undef_at"]) for r in lim] == \
        [(3, "10", True, "main.c:4"), (5, "20", False, None)]
    assert by(rows, name="INC_H")[0]["file"] == "inc.h"            # a macro of a user header


def test_typedefs_structs_enums(graph):
    typedefs = {r["name"]: r for r in build_rows(graph, "typedefs")}
    assert typedefs["node_t"]["type"] == "struct node" and typedefs["color_t"]["type"] == "enum color_t"
    structs = {(r["kind"], r["name"]): r for r in build_rows(graph, "structs")}
    node = structs[("struct", "node")]
    assert node["definition"] == "definition"
    assert [(m["name"], m["type"], m["bit_width"]) for m in node["members"]] == \
        [("v", "int", None), ("next", "struct node *", None), ("f", "unsigned", 3)]
    assert [m["name"] for m in structs[("union", "u")]["members"]] == ["i", "f"]
    assert structs[("struct", "fwd")]["definition"] == "declaration" and structs[("struct", "fwd")]["members"] == []
    enums = build_rows(graph, "enums")
    assert [(m["name"], m["value"]) for m in enums[0]["members"]] == [("RED", 0), ("GREEN", 5), ("BLUE", 6)]
    assert enums[0]["name"] == "(anonymous)" and enums[0]["kind"] == "enum"


def test_includes_say_who_includes_what_where(graph):
    rows = build_rows(graph, "includes")
    assert len(rows) == 1
    row = rows[0]
    assert (row["name"], row["file"], row["line"], row["included"], row["angled"], row["entered"]) == \
        ('"inc.h"', "main.c", 1, "inc.h", False, True)
    assert row["directive"] == "include"


def test_calls(graph):
    rows = build_rows(graph, "calls")
    assert [(r["caller"], r["callee"], r["line"]) for r in rows] == \
        [("twice", "add", 14), ("main", "twice", 16), ("main", "add", 16), ("main", "helper", 16)]
    assert all(r["resolved"] in ("direct", "external") for r in rows)
    assert by(rows, callee="helper")[0]["callee_file"] == "inc.h"


def test_all_is_every_kind_in_turn(graph):
    rows = build_rows(graph, "all")
    assert [k for k in dict.fromkeys(r["kind"] for r in rows)] == \
        ["function", "global", "macro", "typedef", "struct", "union", "enum", "include", "call"]
    assert len(rows) == sum(len(build_rows(graph, kind)) for kind in KINDS)


def test_system_headers_only_when_asked(project):
    from orionparser.graph.cache import load_or_build
    source = project / "sys.c"
    source.write_text('#include <stdio.h>\nint main(void) { return printf("x"); }\n', encoding="utf-8")
    g = load_or_build(source, root=project, use_cache=False)
    assert {r["file"] for r in build_rows(g, "functions")} == {"sys.c"}
    withsys = build_rows(g, "functions", include_system=True)
    printf = by(withsys, name="printf")[0]
    assert printf["system"] is True and printf["definition"] == "declaration" and printf["storage"] == "extern"
    assert "system" not in build_rows(g, "functions")[0]
    assert any(r["system"] for r in build_rows(g, "macros", include_system=True))
    assert [r["name"] for r in build_rows(g, "includes")] == ["<stdio.h>"]


def test_unknown_kind_and_format(graph):
    with pytest.raises(ListError):
        build_rows(graph, "nope")
    with pytest.raises(ListError):
        render_rows([], "xml")


# -- formats --------------------------------------------------------------------------------------------------
def test_four_formats_of_the_same_rows(graph):
    rows = build_rows(graph, "functions")
    columns = columns_of(rows)
    assert columns[:11] == ["name", "kind", "file", "line", "col", "type", "storage", "definition", "refs",
                            "callers", "callees"]
    assert json.loads(render_rows(rows, "json")) == rows
    for fmt, delimiter in (("csv", ","), ("tsv", "\t")):
        table = list(csv.reader(io.StringIO(render_rows(rows, fmt)), delimiter=delimiter))
        assert table[0] == columns and len(table) == len(rows) + 1
        assert table[1][columns.index("name")] == rows[0]["name"]
    markdown = render_rows(rows, "markdown").splitlines()
    assert markdown[0].startswith("| name | kind |") and set(markdown[1]) <= set("|-")
    assert len(markdown) == len(rows) + 2


def test_members_are_flattened_outside_json(graph):
    rows = build_rows(graph, "structs")
    text = render_rows(rows, "csv")
    assert "v: int; next: struct node *; f: unsigned : 3" in text
    enums = render_rows(build_rows(graph, "enums"), "tsv")
    assert "RED=0; GREEN=5; BLUE=6" in enums


def test_markdown_escapes_pipes_and_tsv_has_no_tabs_inside_cells():
    rows = [{"name": "a|b", "kind": "macro", "file": "f.c", "line": 1, "col": 1, "type": None, "storage": None,
             "definition": "definition", "refs": 0, "callers": None, "callees": None, "body": "x\ty\nz"}]
    assert "a\\|b" in render_rows(rows, "markdown")
    tsv = render_rows(rows, "tsv").splitlines()
    assert len(tsv) == 2 and tsv[1].count("\t") == tsv[0].count("\t")


# -- CLI ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", ["json", "csv", "tsv", "markdown"])
@pytest.mark.parametrize("kind", list(KINDS) + ["all"])
def test_cli_every_kind_and_format_to_a_file(project, tmp_path, kind, fmt):
    out = tmp_path / f"{kind}.{fmt}"
    result = orion("list", project / "main.c", "--kind", kind, "--format", fmt, "-o", out)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    text = out.read_text(encoding="utf-8")
    assert text.strip()
    if fmt == "json":
        assert isinstance(json.loads(text), list)


def test_cli_stdout_is_json_by_default(project):
    result = orion("list", project / "main.c", "--kind", "functions")
    rows = json.loads(result.stdout.decode("utf-8"))
    assert {r["name"] for r in rows} == {"add", "twice", "main", "helper"}


def test_cli_folder_is_a_project(project, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "inc.h").write_text("int add(int a, int b);\nextern int shared;\n", encoding="utf-8")
    (folder / "a.c").write_text('#include "inc.h"\nint shared = 1;\nint add(int a, int b) { return a + b + shared; }\n',
                                encoding="utf-8")
    (folder / "b.c").write_text('#include "inc.h"\nint twice(int x) { return add(x, x) + shared; }\n', encoding="utf-8")
    rows = json.loads(orion("list", folder, "--kind", "functions", "--no-cache").stdout.decode("utf-8"))
    add = by(rows, name="add")
    assert sorted((r["file"], r["definition"]) for r in add) == [("a.c", "definition"), ("inc.h", "declaration")]
    primary = by(add, definition="definition")[0]
    assert primary["callers"] == 1 and primary["refs"] == 1                 # twice in b.c calls the one in a.c
    shared = json.loads(orion("list", folder, "--kind", "globals", "--no-cache").stdout.decode("utf-8"))
    assert sorted((r["file"], r["definition"]) for r in shared) == [("a.c", "definition"), ("inc.h", "declaration")]
    includes = json.loads(orion("list", folder, "--kind", "includes", "--no-cache").stdout.decode("utf-8"))
    assert sorted(r["file"] for r in includes) == ["a.c", "b.c"]


def test_cli_compile_commands_with_per_file_defines(tmp_path):
    (tmp_path / "x.c").write_text("#ifdef FAST\nint fast(void) { return 1; }\n#endif\nint slow(void) { return 0; }\n",
                                  encoding="utf-8")
    commands = [{"directory": str(tmp_path), "file": "x.c", "arguments": ["cc", "-DFAST", "-c", "x.c"]}]
    (tmp_path / "compile_commands.json").write_text(json.dumps(commands), encoding="utf-8")
    result = orion("list", tmp_path / "compile_commands.json", "--kind", "functions", "--no-cache")
    assert {r["name"] for r in json.loads(result.stdout.decode("utf-8"))} == {"fast", "slow"}


def test_cli_preprocessor_options_reach_the_list(project):
    with_define = json.loads(orion("list", project / "main.c", "--kind", "macros", "-D", "EXTRA=3",
                                   "--no-cache").stdout.decode("utf-8"))
    assert {r["name"] for r in with_define} >= {"SQ", "LIM", "INC_H"}
    result = orion("list", project / "main.c", "--kind", "functions", "-U", "NOTHING", "--std", "c11", "--no-cache")
    assert result.returncode == 0


def test_cli_include_system_flag(project, tmp_path):
    source = tmp_path / "s.c"
    source.write_text("#include <string.h>\nint f(const char *s) { return (int)strlen(s); }\n", encoding="utf-8")
    plain = json.loads(orion("list", source, "--kind", "functions", "--no-cache").stdout.decode("utf-8"))
    full = json.loads(orion("list", source, "--kind", "functions", "--include-system",
                            "--no-cache").stdout.decode("utf-8"))
    assert [r["name"] for r in plain] == ["f"] and "strlen" in {r["name"] for r in full}


def test_cli_errors(tmp_path):
    missing = orion("list", tmp_path / "nope.c", "--kind", "functions")
    assert missing.returncode == 1 and b"not found" in missing.stderr
    other = tmp_path / "x.txt"
    other.write_text("x = 1\n", encoding="utf-8")
    assert orion("list", other, "--kind", "functions").returncode == 1
    assert orion("list", other, "--kind", "bogus").returncode != 0


def test_analyze_output_is_unchanged_by_list(project):
    result = orion("analyze", project / "main.c", "--symbols")
    assert result.returncode == 0
    assert "add" in result.stdout.decode("utf-8")


# -- engine ---------------------------------------------------------------------------------------------------
def test_engine_workspace_list(project, tmp_path):
    from orionparser.engine import Server
    server = Server()
    server.dispatch("initialize", {"rootPath": str(project), "cacheDir": str(tmp_path / "cache")})
    from orionparser.engine.server import RpcError
    with pytest.raises(RpcError):
        server.dispatch("workspace/list", {"kind": "functions"})             # nothing analyzed yet
    result = server.dispatch("workspace/list", {"kind": "functions", "files": ["main.c"]})
    assert result["kind"] == "functions" and result["files"] == ["main.c"]
    assert result["columns"][:3] == ["name", "kind", "file"]
    assert {r["name"] for r in result["rows"]} == {"add", "twice", "main", "helper"}
    server.dispatch("workspace/analyze", {"files": ["main.c"]})
    assert "SQ" in {r["name"] for r in server.dispatch("workspace/list", {"kind": "macros"})["rows"]}
    with pytest.raises(RpcError):
        server.dispatch("workspace/list", {"kind": "nope", "files": ["main.c"]})
    with pytest.raises(RpcError):
        server.dispatch("workspace/list", {"files": ["main.c"]})            # kind is required


def test_a_block_scope_declaration_does_not_make_the_definition_part_of_the_function(tmp_path):
    """`extern int q(void);` inside `a` refers to q; q's body (and its call of h) stays q's (spec §12.7)."""
    source = tmp_path / "s.c"
    source.write_text("static int h(void) { return 1; }\nvoid a(void) { extern int q(void); }\n"
                      "int q(void) { return h(); }\n", encoding="utf-8", newline="\n")
    from orionparser.graph.cache import load_or_build
    g = load_or_build(source, root=tmp_path, use_cache=False)
    rows = {r["name"]: (r["callers"], r["callees"]) for r in build_rows(g, "functions")}
    assert rows == {"h": (1, 0), "a": (0, 0), "q": (0, 1)}
    assert [(r["caller"], r["callee"]) for r in build_rows(g, "calls")] == [("q", "h")]
