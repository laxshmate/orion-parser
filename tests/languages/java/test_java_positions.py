"""Positions of the Java AST.  The expected ranges are javac's (tools/conformance/JavaPositionOracle.java); the
comparison over every kind of node and the JDK's sources is tools/conformance/check_java_positions.py."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.languages.java.positions import POSITION_KEYS, without_positions

FIXTURES = sorted((Path(__file__).parent / "fixtures").rglob("*.java"))


def nodes(tree):
    stack = [tree]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            yield value
            stack.extend(v for k, v in value.items() if k not in POSITION_KEYS)
        elif isinstance(value, list):
            stack.extend(value)


def parse(source):
    return JavaPipeline().parse(source)


def member(source, index=0):
    return parse(f"class A {{ {source} }}")["declarations"][0]["members"][index]


def initializer(expression):
    source = f"class A {{ Object o = {expression}; }}"
    return source, parse(source)["declarations"][0]["members"][0]["variables"][0]["initializer"]


def cut(source, span):
    return source[span[0]:span[1]]


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: str(path.relative_to(path.parents[1])))
def test_every_node_has_a_position_and_the_tree_is_the_same(path):
    source = path.read_text()
    tree = parse(source)
    found = list(nodes(tree))
    assert found and all("range" in node and "loc" in node for node in found)
    assert without_positions(tree) == JavaPipeline(positions=False).parse(source)


def test_cli_prints_positions(tmp_path):
    path = tmp_path / "A.java"
    path.write_text("/** d */\nclass A {\n  int a;\n}\n")
    result = subprocess.run([sys.executable, "-m", "orionparser", "parse", str(path), "--json"], capture_output=True, text=True)
    decl, = json.loads(result.stdout)["declarations"]
    assert decl["range"] == [9, 29] and decl["loc"] == {"line": 2, "col": 1, "end_line": 4, "end_col": 1}
    assert decl["nameRange"] == [15, 16] and decl["docRange"] == [0, 8]
    assert decl["ranges"] == {"members": [17, 29]}


def test_units_are_utf16_and_columns_are_characters():
    source = "/* \U0001f600 */ class \U00010400 { int b; }\r\n\tclass C { }\rclass \\u0044 { }"
    first, second, third = parse(source)["declarations"]
    assert first["range"] == [9, 28] and first["nameRange"] == [15, 17]
    assert first["loc"] == {"line": 1, "col": 9, "end_line": 1, "end_col": 26}
    assert second["loc"] == {"line": 2, "col": 2, "end_line": 2, "end_col": 12}
    assert third["name"] == "D" and third["nameRange"] == [49, 55]
    assert third["loc"] == {"line": 3, "col": 1, "end_line": 3, "end_col": 16}


def test_joined_and_split_tokens():
    source = "non-sealed class A { List<List<List<B>>> a; int[ /* c */ ] [ ] b; }"
    decl, = parse(source)["declarations"]
    assert decl["ranges"]["modifiers"] == [[[0, 10]]]
    outer = decl["members"][0]["fieldType"]
    middle, = outer["segments"][0]["arguments"]
    inner, = middle["segments"][0]["arguments"]
    assert [cut(source, t["range"]) for t in (outer, middle, inner)] == ["List<List<List<B>>>", "List<List<B>>", "List<B>"]
    array = decl["members"][1]["fieldType"]
    assert [cut(source, span) for span in array["ranges"]["dimensions"]] == ["[ /* c */ ]", "[ ]"]


def test_names_kept_as_strings():
    source = "import a . b /* c */ . c; class A extends B implements I, a.J<K> { void m() throws E, a.F { } }"
    unit = parse(source)
    item, = unit["imports"]
    assert [cut(source, span) for span in item["ranges"]["name"]] == ["a", "b", "c"]
    assert cut(source, item["nameRange"]) == "a . b /* c */ . c"
    decl, = unit["declarations"]
    assert cut(source, decl["ranges"]["extends"][0][0]) == "B"
    name, node = decl["ranges"]["implements"]
    assert cut(source, name[0]) == "I" and node is None and cut(source, decl["implements"][1]["range"]) == "a.J<K>"
    method, = decl["members"]
    assert [[cut(source, span) for span in name] for name in method["ranges"]["throws"]] == [["E"], ["a", "F"]]
    assert cut(source, method["ranges"]["returnType"][0]) == "void"


def test_nodes_made_inside_an_action():
    source, node = initializer("a.b.super.m(c -> -2147483648)")
    assert cut(source, node["receiver"]["range"]) == "a.b.super"
    function, = node["arguments"]
    assert cut(source, function["parameters"][0]["range"]) == "c"
    assert cut(source, function["body"]["operand"]["range"]) == "2147483648"
    source, node = initializer("a.b.new C<>() { }")
    assert cut(source, node["qualifier"]["range"]) == "a.b" and cut(source, node["ranges"]["diamond"]) == "<>"
    assert cut(source, node["range"]) == "a.b.new C<>() { }" and cut(source, node["ranges"]["members"]) == "{ }"
    source, node = initializer("x instanceof @P T")
    assert cut(source, node["test"]["range"]) == "@P T"


def test_statement_ranges():
    source = "class A { void f() { int a = 1, b; switch (a) { case 1: case 2: b = 1; } } }"
    declaration, statement = parse(source)["declarations"][0]["members"][0]["body"]["statements"]
    assert cut(source, declaration["range"]) == "int a = 1, b;"
    assert [cut(source, v["range"]) for v in declaration["variables"]] == ["a = 1", "b"]
    group, = statement["body"]["entries"]
    assert cut(source, group["range"]) == "case 1: case 2: b = 1;"
    assert [cut(source, label["range"]) for label in group["labels"]] == ["case 1", "case 2"]


def test_documentation_comments():
    source = "/** u */ import a; /** x */ /** A */ @X class A { /** f */ int a, b; /* no */ int c; @X /** no */ int d; }"
    unit = parse(source)
    decl, = unit["declarations"]
    assert cut(source, unit["docRange"]) == "/** u */" and cut(source, decl["docRange"]) == "/** A */"
    fields = decl["members"]
    assert cut(source, fields[0]["docRange"]) == "/** f */"
    assert "docRange" not in fields[1] and "docRange" not in fields[2]


def test_long_expression_does_not_recurse():
    source = "class A { String s = " + " + ".join(['"x"'] * 5000) + "; }"
    tree = parse(source)
    assert all("range" in node for node in nodes(tree))


@pytest.mark.parametrize("statement", ["(x) = 4;", "((x)) += 4;", "(a[0]) += 1;", "(this.x)++;", "--(a.b);", "int y = (x) = (z) = 1;"])
def test_a_parenthesized_variable_is_a_variable(statement):
    body = member(f"void f() {{ {statement} }}")["body"]
    assert any(node["type"] == "ParenthesizedExpression" for node in nodes(body))


@pytest.mark.parametrize("statement", ["(x + 1) = 2;", "(f()) = 1;", "f() += 1;", "(1)++;", "++(x++);", "(this) = x;", "f()--;", "(A.class) = x;"])
def test_other_operands_are_rejected(statement):
    with pytest.raises(ValueError, match="expected a variable"):
        member(f"void f() {{ {statement} }}")
