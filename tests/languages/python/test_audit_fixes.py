"""Fixes after the independent audit of 6870c07 (python-property-graph-spec.md §15)."""
import ast
import json

import pytest

from orionparser.graph.py_builder import build_py_graph, validate_py_graph
from orionparser.languages.python.parser import parse_detailed

BS = chr(92)


def accepted(source):
    outcome = parse_detailed(source)
    return outcome.tree is not None and not outcome.errors


def cpython_accepts(source):
    try:
        ast.parse(source)
        return True
    except SyntaxError:
        return False


# L1: what CPython's parser rejects is rejected; M4: soft keywords wherever a simple statement starts
VERDICTS = {
    "bytes with a non-ASCII character": "x = b'\u00e9'\n",
    "invalid conversion character": "x = f'{x!z}'\n",
    "truncated \\x escape": "x = '" + BS + "x4'\n",
    "truncated \\u escape": "x = '" + BS + "u12'\n",
    "truncated \\U escape": "x = '" + BS + "U0001F60'\n",
    "complex pattern without imaginary part": "match x:\n    case 1 + 1:\n        pass\n",
    "complex pattern with imaginary real part": "match x:\n    case 1j + 1:\n        pass\n",
    "capture name as a mapping key": "match x:\n    case {a: 1}:\n        pass\n",
    "dotted mapping key": "match x:\n    case {a.b: 1, 'k': 2, **rest}:\n        pass\n",
    "full-width match is a name, not the keyword": "\uff4d\uff41\uff54\uff43\uff48 x:\n    case 1:\n        pass\n",
    "full-width type is a name": "\uff54\uff59\uff50\uff45 X = int\n",
    "format spec nested three deep": 'v = f"{x:{x:{x:{z}}}}"\n',
    "format spec nested two deep": 'v = f"{x:{x:{z}}}"\n',
    "99 indentation levels": "".join("    " * i + "if a:\n" for i in range(99)) + "    " * 99 + "pass\n",
    "100 indentation levels": "".join("    " * i + "if a:\n" for i in range(100)) + "    " * 100 + "pass\n",
    "200 nested parentheses": "x = " + "(" * 200 + "1" + ")" * 200 + "\n",
    "201 nested parentheses": "x = " + "(" * 201 + "1" + ")" * 201 + "\n",
    "149 nested f-strings": "v = " + 'f"{' * 149 + "1" + '}"' * 149 + "\n",
    "150 nested f-strings": "v = " + 'f"{' * 150 + "1" + '}"' * 150 + "\n",
    "type after ;": "x = 1; type A = int\n",
    "type after a one-line if": "if x: type B = str\n",
    "type in a one-line class": "class C: type D = int\n",
    "match after a one-line if": "if x: match y:\n    case 1: pass\n",
    "match as a name after ;": "x = 1; match = 2\n",
    "with a starred tuple first": "with (*a, b):\n    pass\n",
    "with a starred tuple last": "with (a, *b):\n    pass\n",
    "non-ASCII digit": "x = \u00b2\n",
}


@pytest.mark.parametrize("name", sorted(VERDICTS))
def test_same_verdict_as_cpython(name):
    source = VERDICTS[name]
    assert accepted(source) == cpython_accepts(source), name


def test_lower_case_u_prefix_only_gives_kind_u():
    kinds = {}
    for source in ('u"x"', 'U"x"'):
        tree = parse_detailed(source + "\n").tree
        kinds[source] = tree["body"][0]["value"].get("kind")
    assert kinds == {'u"x"': "u", 'U"x"': None}


def test_empty_fstring_middle_before_a_brace_pair_in_a_spec():
    from orionparser.languages.python.tokenizer import generate
    import io
    import tokenize
    source = 'f"{x:{{}}}"\n'
    ours = [(t.type, t.string, t.start) for t in generate(source, [])]
    theirs = [(tokenize.tok_name[t.type], t.string, t.start) for t in tokenize.generate_tokens(io.StringIO(source).readline)]
    assert ours == theirs


# M1 / L8: "_line" is CPython's lineno
def test_line_attribute_is_cpython_lineno():
    source = "def g():\n    x = (yield\n         1)\n    y = list(a for a in\n             b)\n    return (\n        x)\n"
    tree = parse_detailed(source).tree
    lines = {}
    stack = [tree]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if item.get("type") in ("Yield", "GeneratorExp", "Return"):
                lines[item["type"]] = item["_line"]
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    expected = {type(n).__name__: n.lineno for n in ast.walk(ast.parse(source))
                if isinstance(n, (ast.Yield, ast.GeneratorExp, ast.Return))}
    assert lines == expected


# H1: bytes literals are JSON-serialisable
def test_bytes_value_is_latin1_text():
    tree = parse_detailed("x = b'" + BS + "xff" + BS + "x00a'\n").tree
    value = tree["body"][0]["value"]
    assert value["s"] == "\xff\x00a" and value["bytes"] is True
    assert json.loads(json.dumps(tree))["body"][0]["value"]["s"].encode("latin-1") == b"\xff\x00a"


# M5: a tree for every text, the error lines as ErrorNodes, the rest kept
BROKEN = {
    "unclosed parenthesis": ("x = 1\ny = (\nz = 2\nw = 3\n", 2),
    "unterminated string": ("a = 1\nb = 'oops\nc = 3\n", 2),
    "unindent mismatch": ("def f():\n        a = 1\n      b = 2\n        c = 3\nd = 4\n", None),
    "unexpected indent": ("a = 1\n    b = 2\nc = 3\n", None),
    "broken header keeps the block": ("def f(:\n    return 1\nx = 2\n", 1),
    "unmatched bracket": ("a = 1\nb = c]\nd = 2\n", 2),
    "broken except clause": ("try:\n    a()\nexcept E as else:\n    b()\nc = 1\n", 3),
    "unterminated triple-quoted string": ("a = 1\nb = '''x\nc = 2\n", 2),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_error_recovery_gives_a_tree_and_keeps_the_rest(name):
    source, error_line = BROKEN[name]
    outcome = parse_detailed(source)
    assert outcome.tree is not None and outcome.errors, name
    graph = build_py_graph(source)
    assert not validate_py_graph(graph)
    errors = [d for _, d in graph.nodes(data=True) if d["kind"] == "Error" or d.get("parse_error")]
    if error_line is not None:
        assert any(d["line"] == error_line for d in errors), (name, [(d["line"], d["kind"]) for d in errors])
        assert all((d.get("reason") or d.get("parse_error")) for d in errors)
    # the last statement survives
    last = source.rstrip("\n").split("\n")[-1].strip()
    if "'''" not in source:
        assert any(d.get("text", "").startswith(last.split(" = ")[0]) and d["line"] == source.count("\n")
                   for _, d in graph.nodes(data=True)), name


# M7: inputs as deep as CPython accepts
@pytest.mark.parametrize("source", [
    "y = " + " + ".join("a" for _ in range(2900)) + "\n",
    "if a == 0:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(1, 2900)),
    "x = a" + ".b()" * 1400 + "\n",
    "x = " + "-" * 2900 + "a\n",
], ids=["binop 2900", "elif 2900", "call chain 1400", "unary 2900"])
def test_deep_inputs_build_a_graph(source):
    assert cpython_accepts(source)
    graph = build_py_graph(source)
    assert graph.number_of_nodes() > 1000 and not validate_py_graph(graph)
