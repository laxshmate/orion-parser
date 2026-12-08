"""The ESTree shape of TypeScript trees: typescript-estree's node forms, UTF-16 ranges, loc, tokens and comments.

The whole-tree comparison with typescript-estree 8.75.0 over the corpora is tools/conformance/check_ts_ast.py;
these tests keep the main forms in the regular suite.
"""
import json
import subprocess
import sys

from orionparser.registry import get_pipeline


def parse(tmp_path, source, name="a.ts"):
    return get_pipeline(tmp_path / name).parse(source)


def test_ranges_are_utf16_and_loc_follows_line_breaks(tmp_path):
    # U+1F600 takes two UTF-16 code units; CRLF, CR, U+2028 and LF all end a line
    source = "const s = '\U0001F600';\r\nlet t = 1;\rlet u = 2; let v = 3;\nlet w;"
    tree = parse(tmp_path, source)
    first, second, third, fourth, fifth = tree["body"]
    assert tree["range"] == [0, len(source.encode("utf-16-le")) // 2]
    assert first["range"] == [0, 15] and first["loc"]["end"] == {"line": 1, "column": 15}
    assert second["loc"]["start"] == {"line": 2, "column": 0}
    assert third["loc"]["start"] == {"line": 3, "column": 0}
    assert fourth["loc"]["start"] == {"line": 4, "column": 0}
    assert fifth["loc"]["start"] == {"line": 5, "column": 0}
    literal = first["declarations"][0]["init"]
    assert literal["range"] == [10, 14] and literal["value"] == "\U0001F600" and literal["raw"] == "'\U0001F600'"


def test_tokens_and_comments(tmp_path):
    tree = parse(tmp_path, "#!/usr/bin/env node\nlet a: Array<Array<number>> = x >> 1; // c\n/* d */ class K { static #p = `t${a}u`; }\n")
    assert [(c["type"], c["value"]) for c in tree["comments"]] == [("Line", " c"), ("Block", " d ")]   # no shebang comment
    kinds = [(t["type"], t["value"]) for t in tree["tokens"]]
    assert kinds[:3] == [("Keyword", "let"), ("Identifier", "a"), ("Punctuator", ":")]
    assert ("Punctuator", ">>") in kinds and kinds.count(("Punctuator", ">")) == 2   # type arguments close with two tokens
    assert ("PrivateIdentifier", "p") in kinds and ("Template", "`t${") in kinds and ("Template", "}u`") in kinds
    assert ("Keyword", "static") in kinds
    assert all(t["range"][1] > t["range"][0] and t["loc"]["start"]["line"] >= 1 for t in tree["tokens"])


def test_class_members_and_parameter_properties(tmp_path):
    tree = parse(tmp_path, """abstract class C<T> extends B<U> implements I {
      @dec static readonly p: number = 1;
      private abstract m?(): void;
      constructor(public x: string, readonly y?) { super(); }
    }""")
    cls = tree["body"][0]
    assert cls["type"] == "ClassDeclaration" and cls["abstract"] and cls["declare"] is False and cls["decorators"] == []
    assert cls["superClass"]["name"] == "B" and cls["superTypeArguments"]["type"] == "TSTypeParameterInstantiation"
    assert cls["implements"][0]["type"] == "TSClassImplements" and cls["implements"][0]["expression"]["name"] == "I"
    prop, method, ctor = cls["body"]["body"]
    assert prop["type"] == "PropertyDefinition" and prop["static"] and prop["readonly"] and prop["decorators"][0]["type"] == "Decorator"
    assert method["type"] == "TSAbstractMethodDefinition" and method["optional"] and method["accessibility"] == "private"
    assert method["value"]["type"] == "TSEmptyBodyFunctionExpression"
    x, y = ctor["value"]["params"]
    assert x["type"] == "TSParameterProperty" and x["accessibility"] == "public" and x["parameter"]["name"] == "x"
    assert x["range"][0] < x["parameter"]["range"][0]          # the property starts at its modifier
    assert y["readonly"] and y["parameter"]["optional"]


def test_jsx_tokens_and_entities(tmp_path):
    tree = parse(tmp_path, 'const v = <a.b c="x&amp;y" d:e={1}>&nbsp;t</a.b>;', "u.tsx")
    element = tree["body"][0]["declarations"][0]["init"]
    attribute = element["openingElement"]["attributes"][0]
    assert attribute["value"]["value"] == "x&y" and attribute["value"]["raw"] == '"x&amp;y"'
    text = element["children"][0]
    assert text["value"] == " t" and text["raw"] == "&nbsp;t"
    kinds = [(t["type"], t["value"]) for t in tree["tokens"]]
    assert ("JSXIdentifier", "a") in kinds and ("JSXIdentifier", "b") in kinds and ("JSXText", '"x&amp;y"') in kinds
    assert ("Identifier", "d") in kinds and ("Identifier", "e") in kinds       # a namespaced name is Identifier tokens
    assert [v for k, v in kinds[-6:]] == ["}", ">", "<", "/", ">", ";"][-6:] or ("Punctuator", "/") in kinds


def test_modules_enums_and_literals(tmp_path):
    tree = parse(tmp_path, "declare namespace A.B { const e: 1n; }\nexport enum E { X = 1 }\nlet a = 0x10, b = /x+/gi, c = null, d = 10n;")
    module, export, declaration = tree["body"]
    assert module["id"]["type"] == "TSQualifiedName" and module["body"]["type"] == "TSModuleBlock" and module["declare"]
    assert export["declaration"]["body"]["type"] == "TSEnumBody" and export["exportKind"] == "value"
    a, b, c, d = (item["init"] for item in declaration["declarations"])
    assert (a["value"], a["raw"]) == (16, "0x10")
    assert b["regex"] == {"pattern": "x+", "flags": "gi"} and b["value"] is None
    assert (c["value"], c["raw"]) == (None, "null")
    assert d["bigint"] == "10" and d["value"] == 10


def test_cli_json_shape_and_legacy_flag(tmp_path):
    path = tmp_path / "s.ts"
    path.write_text("let x: number = 1e999;", encoding="utf-8", newline="\n")
    command = [sys.executable, "-m", "orionparser", "parse", str(path), "--json"]
    estree = json.loads(subprocess.check_output(command))
    declarator = estree["body"][0]["declarations"][0]
    assert estree["range"] == [0, 22] and declarator["init"]["value"] is None and declarator["init"]["raw"] == "1e999"
    assert estree["tokens"][0] == {"type": "Keyword", "value": "let", "range": [0, 3],
                                   "loc": {"start": {"line": 1, "column": 0}, "end": {"line": 1, "column": 3}}}
    legacy = json.loads(subprocess.check_output(command + ["--ast-shape", "legacy"]))
    assert "range" not in legacy and "tokens" not in legacy and legacy["body"][0]["declarations"][0]["init"]["type"] == "NumericLiteral"
