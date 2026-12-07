"""The small Python parser fixes made for the property graph (python-property-graph-spec.md §12.2)."""
from __future__ import annotations

from orionparser.languages.python.lexer import PythonLexer
from orionparser.languages.python.parser import parse_source
from orionparser.languages.python.preprocess import run_pipeline


def body(source):
    tree = parse_source(run_pipeline(source)[0])
    assert tree is not None
    assert all(stmt.get("type") != "ErrorNode" for stmt in tree["body"]), tree["body"]
    return tree["body"]


def test_comprehension_for_after_if_is_kept():
    gens = body("[x for a in b if c for d in e if g]\n")[0]["value"]["generators"]
    assert [g["target"]["id"] for g in gens] == ["a", "d"]
    assert [[i["id"] for i in g["ifs"]] for g in gens] == [["c"], ["g"]]


def test_walrus_condition_is_not_taken_for_a_clause():
    gens = body("[y for a in b if (y := a)]\n")[0]["value"]["generators"]
    assert len(gens) == 1 and gens[0]["ifs"][0]["type"] == "NamedExpr"


def test_soft_keywords_only_as_statements():
    types = [t["type"] for t in PythonLexer().tokenize("(match[1].upper())\n")]
    assert "MATCH_KW" not in types
    assign = body('case["k"] = 1\nmatch[0] = 2\n')
    assert [s["type"] for s in assign] == ["Assign", "Assign"]
    match = body("match x:\n    case [a, b] if a:\n        pass\n")[0]
    assert match["type"] == "Match"


def test_with_parentheses_only_around_the_items():
    stmt = body("with (root / name).open() as f:\n    pass\n")[0]
    context = stmt["items"][0]["context"]
    assert context["type"] == "Call" and context["func"]["value"]["type"] == "BinOp"
    stmt = body("with (open(a) as f, open(b) as g):\n    pass\n")[0]
    assert len(stmt["items"]) == 2


def test_long_chained_assignment():
    stmt = body("a = b = c = d = 1\n")[0]
    targets = []
    node = stmt
    while node["type"] == "Assign":
        targets.append(node["target"]["id"])
        node = node["value"]
    assert targets == ["a", "b", "c", "d"] and node["value"] == "1"


def test_yield_tuple():
    stmt = body("def f():\n    yield a, b\n")[0]["body"][0]
    assert stmt["type"] == "Yield" and stmt["value"]["type"] == "Tuple"


def test_backslash_at_the_end_of_a_comment_is_not_a_continuation():
    backslash = "\\"
    lines = [f"FS = 0x1c  # ^{backslash}", "GS = 0x1d  # ^]", f"x = 1 + {backslash}", "    2", ""]
    stmts = body("\n".join(lines))
    assert [s["target"]["id"] for s in stmts] == ["FS", "GS", "x"]
