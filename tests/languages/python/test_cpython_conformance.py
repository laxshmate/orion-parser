"""The Python parser against CPython's ``ast`` (python-property-graph-spec.md §13).

Every case is parsed by the project's parser and by ``ast.parse``; both trees are turned into
the canonical form of ``tools/conformance/check_py_ast.py`` (shaped like ``ast.dump``, ctx
included) and must be equal — the expected value is CPython's own tree, not a hand-written one.
Positions (line, column, end) of every node are compared as well.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path
import textwrap

import pytest

from orionparser.languages.python.lexer import PythonLexer
from orionparser.languages.python.parser import parse_detailed, parse_source

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "conformance"))
from check_py_ast import Own, cpython_canonical  # noqa: E402


def canonical_pair(source):
    # a byte order mark is a file's (bytes): compile(str) refuses it (U+FEFF), as the project does for a str (§16)
    outcome = parse_detailed(source.encode("utf-8") if source.startswith("﻿") else source)
    assert outcome.errors == [], outcome.errors
    text = outcome.text
    lines_bytes = [line.encode("utf-8") for line in text.split("\n")]
    expected_positions = []
    # bytes: CPython itself drops a byte order mark only when it decodes the file
    expected = cpython_canonical(ast.parse(source.encode("utf-8")), expected_positions, lines_bytes)
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    own = Own(outcome.positions, starts)
    own.text = text
    own.extra = outcome.extra
    actual = own.module(outcome.tree)
    return expected, actual, expected_positions, own.out_positions


CASES = {
    # statements the old grammar could not read
    "del_targets": "del a, b[0], c.d\ndel (e, f)\n",
    "semicolons": "a = 1; b = 2;\nif x: y; z\n",
    "chained_assignment": "a = b = c = d = e = f = 1\nrow, col = coords = entity.coords\n",
    "tuple_statement": "a, b\nf(), g()\n",
    "yield_expressions": "def f():\n    x = yield\n    y = yield a, b\n    z = yield from g()\n    "
                         "await_ = (yield)\n    print((yield 1))\n    return (yield)\n",
    "subscript_slices": "x[i, :]\nx[a:b, ::2, ...]\nx[1:2:]\nx[*a]\nx[a, *b]\n",
    "starred": "a = *b, *c\nreturn_ = [*a, *b]\n{*a, 1}\nfor x in *a, *b:\n    pass\n",
    # f-strings (PEP 701)
    "fstring_nested": 'f"{x!r:>{width}.{prec}f} {y=} {z = !s} {{}} {f"{a["k"]}"}"\n'
                      "f'''{\n    a  # comment\n    + 1\n}'''\nf'{x:=10}'\nrf'\\{x}\\n'\n"
                      "f\"a\" 'b{c}' f\"{d}\" '' \n",
    "string_values": "s = 'a' \"b\" '''c''' r'\\n' u'x' '\\N{EM DASH}' '\\101\\u0041'\n"
                     "b = b'\\x00\\n' rb'\\d' Rb'X' BR'y' b'\\101'\n",
    "numbers": "n = 1_000_000 + 0x_FF + 0o17 + 0b1010 + 1.5e-3 + 3j + 1_0.0_1j + "
               "123456789012345678901234567890 + .5 + 5.\n",
    # identifiers and soft keywords
    "non_ascii": "ｆｏｏ = 1\nnaïve = ｆｏｏ + 2\nclass Café: pass\n",
    "soft_keywords_as_names": "match = 1\ncase = 2\ntype = 3\n_ = 4\nmatch[0] = case\ntype(x)\nmatch(x)\n"
                              "case.attr = 1\nprint(match, case, type, _)\n",
    "match_patterns": textwrap.dedent('''\
        match command.split():
            case [action]:
                pass
            case [action, obj, *rest] if obj:
                pass
            case Point(x=0, y=0) | Point(1, 2):
                pass
            case {"x": 1, "y": y, **kw}:
                pass
            case (1 | 2) as n:
                pass
            case -1 | 1.5 | 2+3j | -4-5j | "s" "t" | None | True | b"x":
                pass
            case Color.RED | Color.GREEN:
                pass
            case []:
                pass
            case ():
                pass
            case a, *b:
                pass
            case _:
                pass
        '''),
    "except_star": "try:\n    pass\nexcept* ValueError as e:\n    pass\nexcept* (A, B):\n    pass\n",
    "parameters": "def f(a, b=1, /, c=2, *d, e, f=3, **g): pass\ndef h(a, /): pass\nlambda a, /, b, *, c: 0\n"
                  "def k(*args: *Ts): pass\n",
    "pep695": "def f[T: int, *Ts, **P = [int]](x: T) -> T: pass\nclass C[T = str](Base[T], metaclass=M): pass\n"
              "type A[X: (int, str)] = list[X]\ntype B = int\n",
    "async_forms": "async def f():\n    async with a as b, c:\n        pass\n    async for x in y:\n        pass\n"
                   "    return [i async for i in a if await i], await z\n",
    "comprehensions": "[x for x in y if a if b for z in x]\n{k: v for k, v in d}\n{s for s in t}\n"
                      "(g for g in h)\nf(x for x in y)\n[y := f(x) for x in z]\n",
    "operators": "a < b < c\n(a < b) < c\na and b and c\na and (b and c)\n(a and b) and c\nnot a == b\n"
                 "-x ** -y\na if b else c if d else e\nlambda: a if b else c\nx = a @ b; x @= c\n"
                 "a is not b; a not in b\n~a | b ^ c & d << e >> f\n",
    "with_items": "with (open(a) as f, open(b) as g,):\n    pass\nwith (root / name).open() as f:\n    pass\n"
                  "with (a, b):\n    pass\nwith a as (b, c):\n    pass\n",
    "imports": "import a.b.c as d, e\nfrom . import x\nfrom .. import (y as z,)\nfrom ...m.n import *\n",
    "misc_statements": "global a, b\ndef f():\n    nonlocal_ = 1\nassert x, 'm'\nraise E from c\n"
                       "@decorator.attr[0](x)\n@(lambda f: f)\ndef g(): pass\n",
    "layout": "if x:\n\tif y:\n\t\tz = 1 + \\\n\t\t    2\n\n# comment\n\x0cw = 3\n",
    "windows_line_endings": "a = 1\r\nif a:\r\n    b = '''x\r\ny'''\r\n",
    "old_mac_line_endings": "a = 1\rb = 2\r",
    "byte_order_mark": "\ufeffa = 1\n",
    "no_final_newline": "x = 1\nif x:\n    y = 2",
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_tree_and_positions_equal_cpython(name):
    source = CASES[name]
    expected, actual, expected_positions, actual_positions = canonical_pair(source)
    assert actual == expected
    assert [p for _, p in actual_positions] == [p for _, p in expected_positions]


INVALID = [
    "f() = 1", "del f()", "a + 1 = 2", "(a, b) += 1", "[]: int", "def f(a=1, b): pass", "def f(*, **k): pass",
    "def f(a, /, /): pass", "f(x for x in y, 1)", "f(**k, *a)", "f(a=1, b)", "f(x=1, **y, z)",
    "try:\n    pass\nexcept A:\n    pass\nexcept* B:\n    pass\n", "x = (*a)", "case = 1 +\n", "a b",
    "if x\n    pass\n", "match x:\n    case {**rest, 'k': v}:\n        pass\n", "f'{'", "x = 'abc", "  x = 1\n",
    "if x:\npass\n", "def f[T](x): return [\n", "lambda /: 0", "with (lambda *: 0): pass", "'\\N{NO SUCH}'", "x = 'a' b'b'",
]


@pytest.mark.parametrize("source", INVALID)
def test_rejects_what_cpython_rejects(source):
    with pytest.raises(SyntaxError):
        ast.parse(source)
    outcome = parse_detailed(source)
    assert outcome.tree is None or outcome.errors


def test_error_recovery_keeps_the_rest_of_the_file():
    tree = parse_source("x = 1\ny = = 2\nz = 3\n")
    kinds = [stmt["type"] for stmt in tree["body"]]
    assert kinds == ["Assign", "ErrorNode", "Assign"]


def test_lexer_view_keeps_the_old_token_names():
    tokens = PythonLexer().tokenize('match x:\n    case (1):\n        print(f"{a!r}")  # c\n')
    types = [t["type"] for t in tokens]
    assert types[:3] == ["MATCH_KW", "NAME", "COLON"]
    assert "CASE_KW" in types and "LPAREN" in types and "COMMENT" not in types
    strings = [t for t in tokens if t["type"] == "STRING"]
    assert [t["value"] for t in strings] == ['f"{a!r}"']
