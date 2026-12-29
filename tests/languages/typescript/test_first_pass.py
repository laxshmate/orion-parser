"""Diagnostics around ``await``, where the compiler reads a file twice.  The expected values are those of TypeScript 5.9.3."""
import time

import pytest

from orionparser.languages.javascript.pipeline import SourceSyntaxError
from orionparser.languages.typescript.pipeline import TypeScriptPipeline


def verdict(name, source):
    pipeline = TypeScriptPipeline(name)
    pipeline.ast_shape = "estree"
    try:
        return [node["type"] for node in pipeline.parse(source)["body"]]
    except SourceSyntaxError as error:
        return error.code, error.offset, error.length


@pytest.mark.parametrize("name, source, expected", [
    # a brace behind a parenthesis: an arrow function without its arrow, or a block
    ("x.mts", "((a))\n{}", ["ExpressionStatement", "BlockStatement"]),
    ("x.mts", "(a)\n{}", (1005, 4, 1)),
    ("x.mts", "({ a: b.c })\n{}", (1005, 7, 1)),
    ("x.mts", "[({ a: b.c })\n{}]", (1005, 14, 1)),
    ("x.mts", "await x;\nreturn (a = await /x/)\n{}", (1109, 30, 1)),
    # what no statement starts with, behind a statement that is parsed again or kept
    ("x.mts", "await f()\n}", (1128, 10, 1)),
    ("x.mts", "await (x)\n}", (1109, 10, 1)),
    ("x.mts", "f(await /import/);\nstatic\n}", (1128, 26, 1)),
    ("x.mts", "await /x/;\n(await /----/); static\n}", (1109, 34, 1)),
    ("x.mts", "await /" + "a@b," * 400 + "/;\nf(a) let;", (1005, 1615, 3)),
    ("x.mts", "{ Foo {\nawait /x/; } }", (1434, 2, 3)),
    # type arguments are no type arguments before an operand
    ("x.ts", "x = a<T>@b class {};", ["ExpressionStatement"]),
    # the reserved word is only reported where a parameter needs a name
    ("x.mts", "await f();\nfunction f(function: T) {}", (1390, 22, 8)),
])
def test_diagnostics(name, source, expected):
    assert verdict(name, source) == expected


def test_comments_of_repeated_statements():
    pipeline = TypeScriptPipeline("x.ts")
    pipeline.ast_shape = "estree"
    source = "export {};\n//c\nawait /^--(\\w+)=(.*)$/; a.b; l: await /(a)/\n /*c*/ "
    tree = pipeline.parse(source)
    assert [comment["range"] for comment in tree["comments"]] == [[11, 14], [60, 65]]
    assert [node["range"] for node in tree["body"]][-2:] == [[39, 43], [44, 58]]


def test_parameters_in_an_object_literal_have_no_decorators():
    pipeline = TypeScriptPipeline("x.ts")
    pipeline.ast_shape = "estree"
    [statement] = pipeline.parse("x = { m(@d.if a) {} };")["body"]
    [parameter] = statement["expression"]["right"]["properties"][0]["value"]["params"]
    assert (parameter["decorators"], parameter["range"]) == ([], [14, 15])


def test_the_first_diagnostic_does_not_read_the_whole_file():
    verdict("x.mts", "await x;\nf(a) let;")
    start = time.process_time()
    assert verdict("x.mts", "await x;\nf(a) let;\n" + "f(a);\n" * 50_000)[1] == 14
    assert time.process_time() - start < 2
