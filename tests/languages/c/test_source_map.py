"""Source map of C translation units (docs/specs/c-property-graph-spec.md §3, §4)."""
import json
from pathlib import Path, PureWindowsPath
import subprocess
import sys

import pytest

from orionparser.languages.c import preprocess
from orionparser.languages.c.pipeline import CPipeline
from orionparser.languages.c.preprocess import Preprocessor, PreprocessorNotFound, select_preprocessor
from orionparser.languages.c.source_map import analyze_c_unit, negate


HERE = Path(__file__).parent


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def nodes(tree, kind=None):
    if isinstance(tree, list):
        for item in tree:
            yield from nodes(item, kind)
    elif isinstance(tree, dict):
        if "type" in tree and (kind is None or tree["type"] == kind):
            yield tree
        for value in tree.values():
            yield from nodes(value, kind)


def functions(unit):
    return {n["declarator"]["declarator"]["name"]: n for n in unit.ast["declarations"]
            if n["type"] == "FunctionDefinition"}


def preprocessor_available():
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


needs_cpp = pytest.mark.skipif(not preprocessor_available(), reason="no C preprocessor")


@needs_cpp
def test_included_definitions_map_to_original_lines(tmp_path):
    write(tmp_path / "util.h",
          "#ifndef UTIL_H\n#define UTIL_H\n\nstatic int twice(int v)\n{\n    return v * 2;\n}\n#endif\n")
    write(tmp_path / "main.c",
          '#include <stddef.h>\n#include "util.h"\n\n\nint main(void)\n{\n    return twice(1);\n}\n')
    unit = analyze_c_unit(tmp_path / "main.c")
    twice, main = functions(unit)["twice"], functions(unit)["main"]
    loc = unit.loc(twice)
    assert (loc.file, loc.line, loc.col, loc.end_line) == ("util.h", 4, 1, 7)
    assert not loc.in_system_header and loc.from_macro == [] and loc.variants == ["!UTIL_H"]
    loc = unit.loc(main)
    assert (loc.file, loc.line, loc.col, loc.end_line) == ("main.c", 5, 1, 8)
    assert loc.text == "int main(void) { return twice(1); }"
    returned = main["body"]["items"][0]
    assert (unit.loc(returned).line, unit.loc(returned).col) == (7, 5)
    assert (unit.loc(main["body"]).line, unit.loc(main["body"]).col) == (6, 1)
    assert unit.files["main.c"].includes[-1] == (2, "util.h")
    assert any(line == 1 and target.endswith("stddef.h") for line, target in unit.files["main.c"].includes)
    assert Path(unit.files["util.h"].path) == tmp_path / "util.h"
    # Every node of the tree has a position, including nodes built inside a parent's action.
    assert all(unit.loc(node) is not None for node in nodes(unit.ast) if node["type"] != "TranslationUnit")
    # The root option changes the relative file names.
    other = analyze_c_unit(tmp_path / "main.c", root=tmp_path.parent)
    assert other.loc(functions(other)["main"]).file == f"{tmp_path.name}/main.c"


def _external_cpp():
    try:
        return preprocess.select_external_preprocessor().name
    except PreprocessorNotFound:
        return None


def test_macro_expansion_recorded(tmp_path):
    """The built-in preprocessor: every node is placed from the records (spec §12.13)."""
    write(tmp_path / "m.c",
          "#define LIMIT 10\n#define SQUARE(x) ((x) * (x))\n"
          "int f(int b)\n{\n    return b + b + LIMIT + SQUARE(b);\n}\n")
    unit = analyze_c_unit(tmp_path / "m.c")
    assert unit.provenance == "recorded"
    expression = functions(unit)["f"]["body"]["items"][0]["expression"]
    literal = next(nodes(expression, "NumericLiteral"))
    loc = unit.loc(literal)
    assert (loc.line, loc.col, loc.from_macro, loc.text) == (5, 20, ["LIMIT"], "10")
    names = [unit.loc(n) for n in nodes(expression, "Identifier")]
    # `b + b` at 12 and 16; both copies of SQUARE's argument are seen at SQUARE (28)
    assert sorted((n.col, n.from_macro) for n in names) == [(12, []), (16, []), (28, ["SQUARE"]), (28, ["SQUARE"])]


@needs_cpp
def test_macro_expansion_and_repeated_spellings(tmp_path, monkeypatch):
    """The external preprocessors: inferred places (spec §4)."""
    name = _external_cpp()
    if name is None:
        pytest.skip("no external C preprocessor")
    monkeypatch.setenv("ORION_CPP", name)
    write(tmp_path / "m.c",
          "#define LIMIT 10\n#define SQUARE(x) ((x) * (x))\n"
          "int f(int b)\n{\n    return b + b + LIMIT + SQUARE(b);\n}\n")
    unit = analyze_c_unit(tmp_path / "m.c")
    expression = functions(unit)["f"]["body"]["items"][0]["expression"]
    literal = next(nodes(expression, "NumericLiteral"))
    loc = unit.loc(literal)
    assert (loc.line, loc.col, loc.from_macro, loc.text) == (5, 0, ["LIMIT", "SQUARE"], "10")
    names = [unit.loc(n) for n in nodes(expression, "Identifier")]
    # `b + b` → columns 12 and 16; the third `b` is the macro argument at 35; the
    # fourth only exists in the expansion of SQUARE.
    assert sorted((n.col for n in names), key=lambda c: (c == 0, c)) == [12, 16, 35, 0]
    assert [n.from_macro for n in names if n.col == 0] == [["LIMIT", "SQUARE"]]
    macros = {m.name: m for m in unit.macros}
    assert (macros["SQUARE"].params, macros["SQUARE"].body, macros["SQUARE"].function_like) == (
        ["x"], "((x) * (x))", True)
    assert (macros["LIMIT"].file, macros["LIMIT"].line, macros["LIMIT"].function_like) == ("m.c", 1, False)
    assert macros["LIMIT"].params is None


@needs_cpp
def test_conditional_variants_and_inactive_regions(tmp_path):
    write(tmp_path / "v.c", "\n".join([
        "int f(int n)",                 # 1
        "{",                            # 2
        "    int s = 0;",               # 3
        "#ifdef FAST",                  # 4
        "    s = 1;",                   # 5
        "#elif defined(MEDIUM)",        # 6
        "#  if LEVEL > 2",              # 7
        "    s = 2;",                   # 8
        "#  else",                      # 9
        "    s = 3;",                   # 10
        "#  endif",                     # 11
        "#else",                        # 12
        "    s = 4;",                   # 13
        "#endif",                       # 14
        "#ifndef SLOW",                 # 15
        "    s += 5;",                  # 16
        "#endif",                       # 17
        "    return s;",                # 18
        "}",                            # 19
        "",
    ]))
    unit = analyze_c_unit(tmp_path / "v.c", defines=["MEDIUM", "LEVEL=1"])
    items = functions(unit)["f"]["body"]["items"]
    assert [unit.loc(i).line for i in items] == [3, 10, 16, 18]
    assert [unit.loc(i).variants for i in items] == [
        [], ["!FAST && MEDIUM", "!(LEVEL > 2)"], ["!SLOW"], []]
    assert unit.variants_at("v.c", 13) == ["!FAST && !MEDIUM"]
    assert unit.variants_at("v.c", 4) == [] and unit.variants_at("unknown.c", 1) == []
    assert unit.files["v.c"].inactive_regions == [
        {"start_line": 5, "end_line": 5, "condition": "FAST"},
        {"start_line": 8, "end_line": 8, "condition": "LEVEL > 2"},
        {"start_line": 13, "end_line": 13, "condition": "!FAST && !MEDIUM"},
    ]


def test_condition_negation():
    assert negate("X") == "!X" and negate("!X") == "X"
    assert negate("A > 1") == "!(A > 1)" and negate("!(A > 1)") == "A > 1"
    # `!(a) || !(b)` is not one parenthesized operand.
    assert negate("!(a) || !(b)") == "!(!(a) || !(b))"


@needs_cpp
def test_doc_comment_before_function(tmp_path):
    write(tmp_path / "d.c", "\n".join([
        "/**",
        " * 合計を求める",
        " * second line",
        " */",
        "int sum(int n) { return n; }",
        "int x; // trailing comment of another declaration",
        "int bare(void) { return 0; }",
        "// メイン",
        "// 続き",
        "",
        "int main(void) { return sum(1); }",
        "/* too far */",
        "",
        "",
        "int late(void) { return 0; }",
        "",
    ]))
    unit = analyze_c_unit(tmp_path / "d.c")
    docs = {name: unit.doc_before(unit.loc(node).file, unit.loc(node).line)
            for name, node in functions(unit).items()}
    assert docs == {"sum": "合計を求める\nsecond line", "bare": "", "main": "メイン\n続き", "late": ""}


@needs_cpp
def test_preprocessor_recorded_in_stats(tmp_path):
    source = write(tmp_path / "s.c", "int x;\n")
    result = CPipeline().analyze_file(source)
    assert result.success, result.errors
    used = result.stats["preprocessor"]
    assert used["name"] == select_preprocessor().name and used["version"]
    assert analyze_c_unit(source).preprocessor == used
    assert CPipeline().analyze_file(HERE / "sum.i").stats["preprocessor"] == {"name": "none"}
    assert analyze_c_unit(HERE / "sum.i").preprocessor == {"name": "none"}


def test_missing_preprocessor_lists_every_attempt(monkeypatch):
    preprocess.clear_cache()
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("ORION_CPP", raising=False)
    try:
        assert select_preprocessor().name == "orion-cpp"          # the built-in one needs no program
        with pytest.raises(PreprocessorNotFound) as failure:
            preprocess.select_external_preprocessor()
    finally:
        preprocess.clear_cache()
    message = str(failure.value)
    positions = [message.index(name) for name in ("ORION_CPP", "gnu-cpp:", "wsl-gnu-cpp:", "clang-E:")]
    assert positions == sorted(positions)


def test_wsl_path_translation():
    tool = Preprocessor("wsl-gnu-cpp", "test", ("wsl", "-e", "cpp"), "/mnt/")
    assert tool.from_host("/mnt/c/Users/a b/x.h") == "C:\\Users\\a b\\x.h"
    assert tool.from_host("/usr/include/stdio.h") == "/usr/include/stdio.h"
    if sys.platform == "win32":
        assert tool.to_host(PureWindowsPath("D:\\work\\src")) == "/mnt/d/work/src"
    text = '# 1 "/mnt/c/w/main.c"\nint x;\n# 1 "/mnt/c/w/a\\"b.h" 1\n# 7 "/usr/include/stdio.h" 1 3 4\n'
    assert tool.restore_markers(text) == (
        '# 1 "C:\\\\w\\\\main.c"\nint x;\n# 1 "C:\\\\w\\\\a\\"b.h" 1\n# 7 "/usr/include/stdio.h" 1 3 4\n')
    assert tool.restore_diagnostics("/mnt/c/w/main.c:3:2: error: x") == "C:\\w\\main.c:3:2: error: x"


@pytest.mark.skipif(sys.platform != "win32", reason="WSL is a Windows host feature")
def test_wsl_markers_name_windows_files(tmp_path, monkeypatch):
    found, reason = preprocess._probe("wsl-gnu-cpp")
    if found is None:
        pytest.skip(reason)
    monkeypatch.setenv("ORION_CPP", "wsl-gnu-cpp")
    header = write(tmp_path / "local.h", "int valid;\n")
    source = write(tmp_path / "main.c", '#include "local.h"\nint other;\n')
    text = CPipeline().preprocess_file(source)
    assert "/mnt/" not in text
    escaped = str(source).replace("\\", "\\\\")
    assert f'"{escaped}"' in text and f'"{str(header).replace(chr(92), chr(92) * 2)}" 1' in text
    unit = analyze_c_unit(source)
    assert unit.preprocessor["name"] == "wsl-gnu-cpp"
    assert [unit.loc(d).file for d in unit.ast["declarations"][-2:]] == ["local.h", "main.c"]


def test_ast_has_no_position_keys():
    expected = json.loads((HERE / "sum.expected.json").read_text(encoding="utf-8"))
    result = subprocess.run([sys.executable, "-m", "orionparser", "parse", str(HERE / "sum.i"), "--json"],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected
    unit = analyze_c_unit(HERE / "sum.i")
    assert unit.ast == expected and len(unit.positions) > 0
    assert CPipeline().parse((HERE / "sum.i").read_text(encoding="utf-8")) == expected


@pytest.mark.skipif(sys.platform != "win32", reason="/mnt/<drive>/ paths name Windows files")
def test_wsl_line_markers_read_the_windows_originals(tmp_path):
    """A .i made by WSL cpp gives the same file / col / macros / variants / doc as the .c itself."""
    write(tmp_path / "m.h", "int helper(int v);\n")
    write(tmp_path / "m.c", "\n".join([
        '#include "m.h"',               # 1
        "#define TWICE(v) ((v) * 2)",   # 2
        "/* 合計 */",                    # 3
        "int f(int b)",                 # 4
        "{",                            # 5
        "#ifdef FAST",                  # 6
        "    return 0;",                # 7
        "#else",                        # 8
        "    return TWICE(b);",         # 9
        "#endif",                       # 10
        "}",                            # 11
        ""]))
    drive, rest = str(tmp_path).replace(chr(92), "/").split(":/", 1)
    mount = f"/mnt/{drive.lower()}/{rest}"
    write(tmp_path / "m.i", "\n".join([
        f'# 1 "{mount}/m.c"', f'# 1 "{mount}/m.h" 1', "int helper(int v);", f'# 2 "{mount}/m.c" 2',
        "", "", "int f(int b)", "{", "", "", "", "    return ((b) * 2);", "", "}", ""]))
    unit = analyze_c_unit(tmp_path / "m.i", root=tmp_path)
    assert list(unit.files)[:2] == ["m.c", "m.h"]
    f = functions(unit)["f"]
    loc = unit.loc(f)
    assert (loc.file, loc.line, loc.col) == ("m.c", 4, 1)
    assert unit.doc_before("m.c", 4) == "合計"
    expression = f["body"]["items"][0]["expression"]
    b = unit.loc(next(nodes(expression, "Identifier")))
    assert (b.line, b.col, b.from_macro, b.variants) == (9, 18, [], ["!FAST"])
    two = unit.loc(next(nodes(expression, "NumericLiteral")))
    assert (two.col, two.from_macro) == (0, ["TWICE"])
    assert [(m.name, m.file, m.line) for m in unit.macros] == [("TWICE", "m.c", 2)]
    assert unit.files["m.c"].inactive_regions == [{"start_line": 7, "end_line": 7, "condition": "FAST"}]
    # a /mnt/ path that does not exist on this machine stays as it is
    write(tmp_path / "x.i", '# 1 "/mnt/q/nowhere/x.c"\nint x;\n')
    assert list(analyze_c_unit(tmp_path / "x.i", root=tmp_path).files) == ["/mnt/q/nowhere/x.c"]
