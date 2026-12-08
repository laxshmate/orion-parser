"""Project analysis: several translation units merged into one graph (spec §7, §12.7)."""
import json
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import validate_graph
from orionparser.graph.project import build_project, failed_units, parse_arguments, split_command
from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor


def preprocessor_available():
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


needs_cpp = pytest.mark.skipif(not preprocessor_available(), reason="no C preprocessor")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    return path


def make_project(root):
    write(root / "h.h", """\
        static inline int twice(int v) { return v + v; }
        """)
    write(root / "a.c", """\
        static int helper(int x) { return x + 1; }
        static int counter;
        int shared;
        int a_entry(void) { return helper(counter); }
        """)
    write(root / "b.c", """\
        #include "h.h"
        static int helper(int x) { return x * 2; }
        static int counter = 5;
        int shared = 3;
        int public_fn(int v) { return helper(v) + twice(v) + counter; }
        """)
    write(root / "c.c", """\
        #include "h.h"
        extern int public_fn(int);
        extern int shared;
        int c_entry(void) { return public_fn(shared) + twice(1); }
        #ifdef USE_EXTRA
        int extra(void) { return 1; }
        #endif
        """)


def calls_of(g, caller):
    """{callee_name: [(target id, certainty)]} of the calls inside the definition of ``caller`` (an ID)."""
    found = {}
    stack = [caller]
    seen = set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        for _, child, data in g.out_edges(node, data=True):
            if data["layer"] == M.AST:
                stack.append(child)
            elif data["layer"] == M.CALL_LAYER and g.nodes[node]["kind"] == M.CALL:
                found.setdefault(g.nodes[node]["callee_name"], []).append((child, data["certainty"]))
    return found


@needs_cpp
def test_static_functions_stay_per_unit_and_external_calls_reach_the_definition(tmp_path):
    make_project(tmp_path)
    g = build_project(tmp_path, use_cache=False)
    assert failed_units(g) == [] and validate_graph(g) == []
    assert [u["file"] for u in g.graph["units"]] == [str(tmp_path / n) for n in ("a.c", "b.c", "c.c")]
    # the two static helpers are two nodes; each unit's call reaches its own
    assert calls_of(g, "a.c::a_entry") == {"helper": [("a.c::helper", "direct")]}
    b_calls = calls_of(g, "b.c::public_fn")
    assert b_calls["helper"] == [("b.c::helper", "direct")]
    # c.c only declares public_fn (extern): the call is re-pointed to b.c's definition
    c_calls = calls_of(g, "c.c::c_entry")
    assert c_calls["public_fn"] == [("b.c::public_fn", "direct")]
    call = next(n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d["callee_name"] == "public_fn")
    assert g.nodes[call]["resolved"] == "direct"
    # static inline in a shared header: one copy per unit (internal linkage), same file and line
    copies = sorted(n for n, d in g.nodes(data=True) if d["kind"] == M.FUNC and d["name"] == "twice")
    assert copies == ["h.h::twice", "h.h::twice@c.c"]
    assert {g.nodes[n]["line"] for n in copies} == {1}
    assert b_calls["twice"] == [("h.h::twice", "direct")] and c_calls["twice"] == [("h.h::twice@c.c", "direct")]
    # static variables of the same name: one per unit
    assert sorted(n for n, d in g.nodes(data=True) if d["kind"] == M.VAR and d["name"] == "counter") == [
        "a.c::counter", "b.c::counter"]
    # `int shared;` (tentative, a.c) + `int shared = 3;` (b.c) + `extern int shared;` (c.c): one node, b.c's
    shared = [n for n, d in g.nodes(data=True) if d["kind"] == M.VAR and d["name"] == "shared"]
    assert shared == ["b.c::shared"] and g.nodes["b.c::shared"]["tentative"] is False
    readers = {g.nodes[u]["file"] for u, _, d in g.in_edges("b.c::shared", data=True) if d["layer"] == M.REF}
    assert readers == {"c.c"}
    assert g.graph["warnings"] == []


@needs_cpp
def test_odr_violation_keeps_both_definitions_and_warns(tmp_path):
    write(tmp_path / "x.c", "int dup(void) { return 1; }\nint use_x(void) { return dup(); }\n")
    write(tmp_path / "y.c", "int dup(void) { return 2; }\n")
    g = build_project(tmp_path, use_cache=False)
    dups = sorted(n for n, d in g.nodes(data=True) if d["kind"] == M.FUNC and d["name"] == "dup")
    assert dups == ["x.c::dup", "y.c::dup"]
    assert len(g.graph["warnings"]) == 1 and "dup" in g.graph["warnings"][0]["message"]
    assert validate_graph(g) == []


@needs_cpp
def test_compile_commands_per_file_flags(tmp_path):
    make_project(tmp_path / "src")
    build = tmp_path / "build"
    build.mkdir()
    entries = [
        {"directory": str(tmp_path / "src"), "file": "a.c", "arguments": ["cc", "-c", "-O2", "a.c", "-o", "a.o"]},
        {"directory": str(tmp_path / "src"), "file": "b.c", "command": 'cc -Wall -I. -c b.c'},
        {"directory": str(tmp_path / "src"), "file": str(tmp_path / "src" / "c.c"),
         "command": 'cc -DUSE_EXTRA "-DNAME=\\"x y\\"" -std=gnu99 -c c.c'},
    ]
    (build / "compile_commands.json").write_text(json.dumps(entries), encoding="utf-8")
    g = build_project(build / "compile_commands.json", use_cache=False)
    assert failed_units(g) == []
    assert any(d["kind"] == M.FUNC and d["name"] == "extra" for _, d in g.nodes(data=True))
    assert g.graph["ignored_flags"] == {"-c": 3, "-O2": 1, "-o": 1, "-Wall": 1}
    # without the per-file -D the #ifdef branch is not taken
    plain = build_project(tmp_path / "src", use_cache=False)
    assert not any(d["kind"] == M.FUNC and d["name"] == "extra" for _, d in plain.nodes(data=True))


def test_command_splitting_keeps_windows_paths():
    words = split_command(r'"C:\Program Files\cc.exe" -IC:\inc\a "-DMSG=\"hi there\"" -isystem C:\sys c.c')
    assert words == [r"C:\Program Files\cc.exe", r"-IC:\inc\a", '-DMSG="hi there"', "-isystem", r"C:\sys", "c.c"]
    options, ignored = parse_arguments(words, r"C:\work", r"C:\work\c.c")
    assert options["include_dirs"] == [r"C:\inc\a"] and options["system_include_dirs"] == [r"C:\sys"]
    assert options["defines"] == ['MSG="hi there"'] and ignored == {}


@needs_cpp
def test_partial_failure_merges_the_rest_and_exits_1(tmp_path):
    make_project(tmp_path)
    write(tmp_path / "broken.c", "int f( {\n")
    g = build_project(tmp_path, use_cache=False)
    failures = failed_units(g)
    assert [Path(u["file"]).name for u in failures] == ["broken.c"] and "unexpected" in failures[0]["error"]
    assert "b.c::public_fn" in g
    result = subprocess.run([sys.executable, "-m", "orionparser", "graph", str(tmp_path), "--kind", "calltree",
                             "--symbol", "c_entry", "--no-cache", "--strict"], capture_output=True, text=True,
                            encoding="utf-8")
    assert result.returncode == 1 and "[FAIL]" in result.stderr and "broken.c" in result.stderr
    view = json.loads(result.stdout)
    assert {n["label"] for n in view["nodes"]} >= {"c_entry", "public_fn"}
    analyzed = subprocess.run([sys.executable, "-m", "orionparser", "analyze", "--call-tree", "--strict",
                               str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert analyzed.returncode == 1
    merged = json.loads(analyzed.stdout)[-1]
    assert merged["file"] == "(cross-file merged)"
    details = merged["call_tree"]["call_details"]
    assert {"caller": "c_entry", "callee": "public_fn", "certainty": "direct", "caller_file": "c.c",
            "callee_file": "b.c"} == {k: v for k, v in next(d for d in details if d["callee"] == "public_fn"
                                                                and d["caller"] == "c_entry").items() if k != "line"}


# -- audit 3 ---------------------------------------------------------------------------------
def test_cmake_ninja_commands_follow_posix_shell_rules():
    words = split_command("/usr/bin/cc -DFOO=\\\"bar\\\" '-DMSG=hello world' -I/home/u/inc "
                          "-o CMakeFiles/z.dir/a.c.o -c /home/u/src/a.c")
    assert words == ["/usr/bin/cc", '-DFOO="bar"', "-DMSG=hello world", "-I/home/u/inc",
                     "-o", "CMakeFiles/z.dir/a.c.o", "-c", "/home/u/src/a.c"]
    options, _ = parse_arguments(words, "/home/u/build", "/home/u/src/a.c")
    assert options["defines"] == ['FOO="bar"', "MSG=hello world"]
    assert [Path(d).as_posix() for d in options["include_dirs"]] == ["/home/u/inc"]


def test_visual_studio_commands_follow_msvc_rules():
    command = (r'C:\PROGRA~1\MICROS~1\cl.exe /nologo -DWIN32 /DNAME=\"x\" -IC:\src\inc /I "C:\Program Files\sdk" '
               r'/Fo"out\a.obj" /c C:\src\a.c')
    words = split_command(command)
    assert words == [r"C:\PROGRA~1\MICROS~1\cl.exe", "/nologo", "-DWIN32", '/DNAME="x"', r"-IC:\src\inc",
                     "/I", r"C:\Program Files\sdk", r"/Foout\a.obj", "/c", r"C:\src\a.c"]
    options, _ = parse_arguments(words, r"C:\src", r"C:\src\a.c")
    assert options["defines"] == ["WIN32", 'NAME="x"']
    assert options["include_dirs"] == [r"C:\src\inc", r"C:\Program Files\sdk"]
    # clang-cl: a trailing backslash before a quote
    assert split_command(r'clang-cl.exe "/IC:\a b\\" /c x.c') == ["clang-cl.exe", "/IC:\\a b\\", "/c", "x.c"]


def _funcs(g, name):
    return {n: d for n, d in g.nodes(data=True) if d["kind"] == M.FUNC and d["name"] == name}


def _call_targets(g, caller):
    return {name: [t for t, c in targets if c == M.CERTAIN] for name, targets in calls_of(g, caller).items()}


@needs_cpp
def test_inline_definition_calls_go_to_the_external_definition(tmp_path):
    write(tmp_path / "a.c", "inline int twice(int v) { return 2 * v; }\nint a_entry(void) { return twice(1); }\n")
    write(tmp_path / "b.c", "int twice(int v) { return v + v; }\nint b_entry(void) { return twice(2); }\n")
    write(tmp_path / "c.c", "inline int only(int v) { return v; }\nint c_entry(void) { return only(3); }\n")
    g = build_project(tmp_path, use_cache=False)
    assert g.nodes["a.c::twice"]["inline_definition"] is True and not g.nodes["b.c::twice"]["inline_definition"]
    assert _call_targets(g, "a.c::a_entry") == {"twice": ["b.c::twice"]}       # the external definition
    assert _call_targets(g, "c.c::c_entry") == {"only": ["c.c::only"]}         # no external one: its own
    assert g.graph["warnings"] == [] and validate_graph(g) == []


@needs_cpp
def test_weak_definitions(tmp_path):
    write(tmp_path / "wa.c", "__attribute__((weak)) int w(void) { return 0; }\nint wa(void) { return w(); }\n")
    write(tmp_path / "wb.c", "int w(void) { return 1; }\nint wb(void) { return w(); }\n")
    g = build_project(tmp_path, use_cache=False)
    assert g.nodes["wa.c::w"]["weak"] is True and "weak" in g.nodes["wa.c::w"]["attributes"]
    assert _call_targets(g, "wa.c::wa") == {"w": ["wb.c::w"]} and g.graph["warnings"] == []
    (tmp_path / "wb.c").unlink()
    write(tmp_path / "wc.c", "__attribute__((weak)) int w(void) { return 2; }\nint wc(void) { return w(); }\n")
    g = build_project(tmp_path, use_cache=False)
    assert _call_targets(g, "wc.c::wc") == {"w": ["wa.c::w"]}                  # the first weak one
    assert [w["level"] for w in g.graph["warnings"]] == ["info"]


@needs_cpp
def test_odr_calls_stay_in_their_unit_else_the_first(tmp_path):
    write(tmp_path / "x.c", "int dup(void) { return 1; }\n")
    write(tmp_path / "y.c", "int dup(void) { return 2; }\nint use_y(void) { return dup(); }\n")
    write(tmp_path / "z.c", "int dup(void);\nint use_z(void) { return dup(); }\n")
    g = build_project(tmp_path, use_cache=False)
    assert _call_targets(g, "y.c::use_y") == {"dup": ["y.c::dup"]}
    assert _call_targets(g, "z.c::use_z") == {"dup": ["x.c::dup"]}
    [warning] = g.graph["warnings"]
    assert warning["level"] == "warn" and "x.c:1" in warning["message"] and "y.c:1" in warning["message"]


@needs_cpp
def test_compile_commands_duplicates_relative_directory_and_no_target(tmp_path):
    make_project(tmp_path / "src")
    build = tmp_path / "build"
    build.mkdir()
    entries = [{"directory": "../src", "file": "a.c", "command": "cc -c a.c"},
               {"directory": "../src", "file": "c.c", "command": "cc -c c.c"},
               {"directory": "../src", "file": "c.c", "command": "cc -DUSE_EXTRA -c c.c"}]
    database = build / "compile_commands.json"
    database.write_text(json.dumps(entries), encoding="utf-8")
    g = build_project(None, compile_commands=database, use_cache=False)          # no TypeError
    assert failed_units(g) == [] and len(g.graph["units"]) == 2                  # relative to the json
    assert not _funcs(g, "extra")                                                # the first entry only
    assert any("c.c" in w["message"] and w["level"] == "warn" for w in g.graph["warnings"])
    with pytest.raises(ValueError):
        build_project(None, use_cache=False)


@needs_cpp
def test_folder_scan_takes_lower_case_c_only(tmp_path):
    write(tmp_path / "a.c", "int a(void) { return 0; }\n")
    write(tmp_path / "b.cpp", "int b() { return 0; }\n")
    write(tmp_path / "sub" / "C_PLUS.C", "class K {};\n")
    g = build_project(tmp_path, use_cache=False)
    assert [Path(u["file"]).name for u in g.graph["units"]] == ["a.c"]


CASES_DIR = Path(__file__).resolve().parents[1] / "conformance" / "c_projects"


def _graph_cli(*args):
    return subprocess.run([sys.executable, "-m", "orionparser", "graph", *map(str, args), "--no-cache"],
                          capture_output=True, text=True, encoding="utf-8",
                          env={**__import__("os").environ, "PYTHONUTF8": "1"})


@needs_cpp
def test_graph_cli_symbol_choice_warnings_and_empty_folder(tmp_path):
    p1 = CASES_DIR / "p1_statics"
    result = _graph_cli(p1, "--kind", "calltree", "--symbol", "helper")
    view = json.loads(result.stdout)
    assert view["origin"]["file"] == "d.c"                                       # the external definition
    assert any("helper" in w["message"] and "a.c:2" in w["message"] for w in view["warnings"])
    for args in (("--symbol", "b.c::helper"), ("--symbol", "helper", "--file", "b.c")):
        assert json.loads(_graph_cli(p1, "--kind", "calltree", *args).stdout)["origin"]["file"] == "b.c"
    write(tmp_path / "x.c", "int dup(void) { return 1; }\n")
    write(tmp_path / "y.c", "int dup(void) { return 2; }\n")
    view = json.loads(_graph_cli(tmp_path, "--kind", "calltree", "--symbol", "dup", "--file", "x.c").stdout)
    assert any("ODR" in w["message"] for w in view["warnings"])                 # project warnings shown
    empty = tmp_path / "empty"
    empty.mkdir()
    result = _graph_cli(empty, "--kind", "calltree")
    assert result.returncode == 1 and "C ファイル" in result.stderr
