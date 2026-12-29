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
    ("x.tsx", "import q from 'q';\nawait /a.b/\na, (a = [await /\\d/])\n{ b: 1 }\nawait x;", (1127, 47, 0)),
    ("x.mts", "async (await /x/)\n: T => 1", (1109, 18, 1)),
    ("x.d.mts", "await /let ~=,?/g; declare module 'm'{const await:1}", (1005, 11, 1)),
    # type arguments are no type arguments before an operand
    ("x.ts", "x = a<T>@b class {};", ["ExpressionStatement"]),
    # the reserved word is only reported where a parameter needs a name
    ("x.mts", "await f();\nfunction f(function: T) {}", (1390, 22, 8)),
    # the number of a diagnostic does not need any await
    ("x.ts", "class C { [a:]: T }", (1110, 13, 1)),
    ("x.ts", "const x = { a: 1; b: 2 };", (1005, 16, 1)),
    ("x.ts", "interface I { a b }", (1131, 14, 1)),
    ("x.tsx", "<a><b></a>;", (17008, 4, 1)),
    ("x.ts", "let x: A | (a) => b;", (1385, 10, 9)),
    ("x.ts", "fucntion f() {}", (1435, 0, 8)),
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


@pytest.mark.parametrize("source, kind", [
    ("x ? y", "ExpressionStatement"), ("f(a", "ExpressionStatement"), ("do a", "DoWhileStatement"), ("enum", "TSEnumDeclaration"), ("throw", "ThrowStatement"),
    ("interface I", "TSInterfaceDeclaration"), ("`a${b", "ExpressionStatement"), ("'a", "ExpressionStatement"), ("1e+", "ExpressionStatement"),
    ("(a: b)", "ExpressionStatement"), ("import", "ImportDeclaration"), ("type A = { b: c", "TSTypeAliasDeclaration"), ("switch (a) {", "SwitchStatement"),
    ("var a: T<U", "VariableDeclaration"), ("declare global", "TSModuleDeclaration"),
])
def test_a_statement_that_ends_before_its_last_part(source, kind):
    """What is missing is reported where the next statement starts.  That one is read again, so the diagnostic is lost."""
    again = "\nexport const c = await /x/;"
    assert verdict("x.mts", source + again) == [kind, "ExportNamedDeclaration"]
    if source not in {"throw", "declare global"}:
        assert verdict("x.mts", source + "\nexport const c = 1;")[1] == len(source) + (source not in {"'a", "1e+"})


@pytest.mark.parametrize("name, shape", [
    ("x.mts", "[(a@"), ("x.ts", "(a="), ("x.ts", "async("), ("x.ts", "f<{a:"), ("x.ts", "a<"), ("x.ts", "<T>(a="), ("x.ts", "a?(b="), ("x.ts", "([{a:"),
])
def test_nested_attempts_take_linear_time(name, shape):
    start = time.process_time()
    assert isinstance(verdict(name, shape * 2000)[0], int)
    assert time.process_time() - start < 5


def test_the_reader_stops_where_the_compiler_fails():
    # The compiler itself raises an exception: "await" starts no declaration behind a decorator.
    assert verdict("x.mts", "@a await x;")[0] is None


def test_a_comment_of_one_reading_with_a_statement_of_the_other():
    pipeline = TypeScriptPipeline("x.mts")
    pipeline.ast_shape = "estree"
    tree = pipeline.parse("let r = await /a,b/ //c = 1")
    assert [token["value"] for token in tree["tokens"]] == ["let", "r", "=", "await", "/a,b/", "1"]
    assert [comment["range"] for comment in tree["comments"]] == [[20, 27]]
    assert [statement["type"] for statement in tree["body"]] == ["VariableDeclaration", "ExpressionStatement"]


@pytest.mark.parametrize("name, source, kinds", [
    ("x.mts", "await #x in y;", ["ExpressionStatement"]),
    ("x.mts", "class A extends B\n<T> {}", ["ClassDeclaration"]),
    ("x.mts", "@a abstract while (b) await /x/;", ["TSMissingDeclaration", "WhileStatement"]),
    ("x.mts", "@a override enum E {}", ["TSEnumDeclaration"]),
    ("x.mts", "class C { [/r/g] = 1 }", ["ClassDeclaration"]),
    ("x.mts", "abstract export default class {}", ["ClassDeclaration"]),
    ("x.mts", "const q = await /x/\nmodule 'm' {}\n@d(await /x/) class Q {}", ["VariableDeclaration", "TSModuleDeclaration", "ClassDeclaration"]),
    ("x.mts", "export default (a = await -x) => 1;", ["ExportDefaultDeclaration"]),
    ("x.d.ts", "class C { static { await /x/ } }", ["ClassDeclaration"]),
    ("x.mts", "for (;;) { await /`/; continue\nawait /z/ }", ["ForStatement"]),
    ("x.mts", "@a let\n~a", ["VariableDeclaration", "ExpressionStatement"]),
    ("x.ts", "class C { throw\n static { a } }", ["ClassDeclaration"]),
])
def test_accepted_forms(name, source, kinds):
    assert verdict(name, source) == kinds


@pytest.mark.parametrize("source, code, offset, length", [
    ("type X = (tru\\u{65}: T) => R;", 1260, 10, 9),
    ("type X = tru\\u{65}();", 1260, 9, 9),
    ("globa\\u{6c} a;", 1005, 12, 1),
    ("x = 1.5nasyn\\u{63};", 1353, 4, 4),
    ("1.auniq\\u{75}\\u{65}\U00020000;", 1351, 2, 4),
])
def test_words_with_escapes(source, code, offset, length):
    assert verdict("x.ts", source) == (code, offset, length)


@pytest.mark.parametrize("source, name", [("a\\u{62}c;", "abc"), ("a\\u{62}c\\u{64};", "abd"), ("a\\u{62}c\\u0064;", "abcd"), ("\\u{61}b\\u{63}d;", "acd")])
def test_the_compiler_forgets_a_part_of_a_name_with_two_escapes(source, name):
    pipeline = TypeScriptPipeline("x.ts")
    pipeline.ast_shape = "estree"
    assert pipeline.parse(source)["body"][0]["expression"]["name"] == name


@pytest.mark.parametrize("raw, cooked", [("\\u{zz}", "\\u{zz}"), ("\\8", "\\8"), ("\\x4", None), ("\\\\x", None), ("\\u{61}", "a")])
def test_the_text_of_a_wrong_escape_in_a_tagged_template(raw, cooked):
    pipeline = TypeScriptPipeline("x.ts")
    pipeline.ast_shape = "estree"
    assert pipeline.parse(f"a`{raw}`")["body"][0]["expression"]["quasi"]["quasis"][0]["value"] == {"raw": raw, "cooked": cooked}


@pytest.mark.parametrize("source, kind", [
    ("class C { async m(@d(await) x) {} }", "Identifier"),            # taken over from the first reading
    ("class C { async m(@d(await /x) x) {} }", "BinaryExpression"),
    ("class C { async m(@d(await /x/) x) {} }", "AwaitExpression"),      # wrong in the first reading, so it is read again
    ("class C { async m(@d(await /x/) x = 1) {} }", "AwaitExpression"),
    ("class C { m(@d(await /x/) x) {} }", "AwaitExpression"),
])
def test_await_in_a_decorator_of_a_parameter(source, kind):
    pipeline = TypeScriptPipeline("x.mts")
    pipeline.ast_shape = "estree"
    parameter = pipeline.parse(source)["body"][0]["body"]["body"][0]["value"]["params"][0]
    assert parameter["decorators"][0]["expression"]["arguments"][0]["type"] == kind


def test_a_failed_attempt_at_an_arrow_function_leaves_a_trace():
    """After the attempt at ``({ *`` the compiler takes itself for the inside of a function until the end of the file."""
    assert verdict("x.mts", "({ m(@d(await /x) x) {} });")[0] == 1161
    assert verdict("x.mts", "({ *m(@d(await /x) x) {} });") == ["ExpressionStatement"]
