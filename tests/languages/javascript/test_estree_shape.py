"""The ESTree shape of JavaScript trees (acorn 8.14.1 forms); the whole-tree comparison is tools/conformance/check_js_ast.py."""
from orionparser.registry import get_pipeline


def parse(tmp_path, source, name="a.js"):
    return get_pipeline(tmp_path / name).parse(source)


def test_literals_templates_and_directives(tmp_path):
    tree = parse(tmp_path, '"use strict";\nlet a = 0x1_0, b = 10n, c = /x+/gi, d = null, e = `p${a}q`;')
    directive, declaration = tree["body"]
    assert directive["directive"] == "use strict" and directive["expression"]["raw"] == '"use strict"'
    a, b, c, d, e = (item["init"] for item in declaration["declarations"])
    assert (a["value"], a["raw"]) == (16, "0x1_0")
    assert b["bigint"] == "10" and b["value"] == 10
    assert c["regex"] == {"pattern": "x+", "flags": "gi"} and c["value"] is None
    assert (d["value"], d["raw"]) == (None, "null")
    first, last = e["quasis"]
    # acorn: a template element covers the text between the delimiters
    assert first["range"] == [first["range"][0], first["range"][0] + 1] and tree["body"][1]["range"][0] == 14
    assert first["value"] == {"raw": "p", "cooked": "p"} and not first["tail"] and last["tail"]
    assert "range" in e and e["range"][1] == last["range"][1] + 1


def test_methods_tokens_and_comments(tmp_path):
    source = "#!/usr/bin/env node\nclass K { static async *m(a, ...r) {} get [k]() { return 1 } } // end\nx.default = { default: 1 };"
    tree = parse(tmp_path, source)
    cls, assign = tree["body"]
    method, getter = cls["body"]["body"]
    assert method["static"] and method["value"]["async"] and method["value"]["generator"]
    assert method["value"]["range"] == [source.index("(a"), source.index("{}") + 2]       # the function starts at its parenthesis
    assert getter["kind"] == "get" and getter["computed"]
    assert [(c["type"], c["value"]) for c in tree["comments"]] == [("Line", "/usr/bin/env node"), ("Line", " end")]
    kinds = {(t["type"], t["value"]) for t in tree["tokens"]}
    # acorn reports `static`, `async` and `get` as names, and a keyword used as a property name as a name too
    assert {("Identifier", "static"), ("Identifier", "async"), ("Identifier", "get"), ("Keyword", "class")} <= kinds
    assert ("Identifier", "default") in kinds and ("Keyword", "default") not in kinds
    assert assign["expression"]["right"]["properties"][0]["key"]["name"] == "default"


def test_modules_and_export_statement_ranges(tmp_path):
    source = "import d, { a as b } from 'm';\nexport const x = 1;\nexport default class {}\n"
    tree = get_pipeline(tmp_path / "m.mjs").parse(source)
    imported, named, default = tree["body"]
    assert imported["type"] == "ImportDeclaration" and imported["specifiers"][0]["type"] == "ImportDefaultSpecifier"
    assert named["declaration"]["range"] == [source.index("const"), source.index(";\nexport default") + 1]
    assert tree["sourceType"] == "module" and default["declaration"]["id"] is None
