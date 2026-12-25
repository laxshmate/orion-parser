"""The cases of check_js_module_kind.py: file trees (package.json placements x extensions x contents) and the
forms in which CommonJS differs from Script and Module.  The expected answers come from Node, never from here.
No case may loop for ever: Node runs them.
"""

# Contents that decide the goal of a .js file without "type".  One or two statements each.
CONTENTS = {
    # plain
    "empty": "", "comment": "// x\n", "var": "var a = 1", "cjs-exports": "module.exports = 1", "require": "require('node:fs')",
    "return": "return 1", "new-target": "new.target", "this": "this.a = 1", "with": "with (Math) PI", "octal": "var a = 010",
    "arguments": "arguments[0]", "dynamic-import": "import('node:fs')", "html-comment": "var a = 1 <!-- x", "html-close": "--> x",
    # ES module syntax
    "import": "import fs from 'node:fs'", "import-bare": "import 'node:fs'", "export-const": "export const q = 1",
    "export-default": "export default 1", "export-empty": "export {}", "import-meta": "import.meta.url",
    "import-and-return": "import 'node:fs'; return", "export-and-with": "export {}; with (Math) PI",
    "import-in-function": "function f() { import 'node:fs' }", "export-in-block": "{ export const a = 1 }",
    "import-after-error": "var a = ;\nimport 'node:fs'", "error-after-import": "import 'node:fs';\nvar a = ;",
    "import-as-key": "({ import: 1, export: 2 })", "export-after-octal": "var a = 010; export {}",
    "await-identifier-and-meta": "var await = 1; import.meta;", "meta-in-function": "function f() { return import.meta }",
    # top-level await
    "await-1": "await 1", "await-name": "var x = 1; await x", "await-call": "await Promise.resolve(1)",
    "await-paren": "(await 1)", "await-as-call": "var await = f => f; await (1)", "await-minus": "var await = 1; await -1",
    "await-array": "[await 1]", "await-object": "({ a: await 1 })", "await-argument": "String(await 1)",
    "await-if": "if (await 0) {}", "await-assign": "var x = await 1", "await-condition": "var a = 1; a ? await 2 : 3",
    "await-string": "[await 'a']", "await-this": "[await this]", "await-await": "await await 1",
    "for-await": "for await (const x of []) ;", "await-identifier": "var await = 1; await",
    "await-function-name": "function await() {}", "await-in-async": "async function f() { await 1 }",
    "await-asi": "var await = 1; await\n1", "await-then-with": "await 1; with (Math) PI", "with-then-await": "with (Math) PI; await 1",
    "await-then-return": "await 1; return", "return-then-await": "return; await 1", "await-and-octal": "var a = 010; await 1",
    "await-delete": "var x = 1; delete x; await 1", "await-bad": "await 1 2", "await-unclosed": "f(await 1",
    "await-arrow": "const f = () => await 1", "await-in-arrow-block": "const f = () => { await 1 }",
    # top-level await where V8's message is not one Node looks for
    "template-await": "`${await 1}`", "template-await-name": "var x; `a${x}b${await x}c`", "template-assign-await": "var x; `${x = await 1}`",
    "template-sum-await": "`${1 + await 1}`", "template-comma-await": "`${1, await 1}`", "template-arrow-await": "`${() => await 1}`",
    "template-paren-await": "`${(await 1)}`", "template-call-await": "`${String(await 1)}`", "template-ternary-await": "`${1 ? await 1 : 2}`",
    "template-object-await": "`${({ a: await 1 }).a}`", "template-nested": "`a${`b${await 1}`}`", "template-valid-await": "async function f() {} `${await`x`}`",
    "template-then-export": "`${await 1}`; export {}", "export-then-template": "export {}; `${await 1}`",
    "template-then-module": "`${await 1}`; const module = 1", "module-then-template": "const module = 1; `${await 1}`",
    "await-then-template": "await 1; `${await 2}`", "regexp-backslash": "var x = await /\\d/", "regexp-quote": "await /'/",
    "regexp-at": "await /@/", "regexp-paren": "await /(/", "regexp-hash": "await /#/", "regexp-caret": "await /^a/.source",
    "regexp-plain": "var await = 1, a = 1, g = 1; await /a/g", "regexp-space": "await /a b/", "regexp-non-ascii": "await /\u20ac/",
    # found by the random pairs: the reading of the two goals differs inside one construct
    "await-class-field": "class C { x = await 1 }", "await-static-field": "class C { static x = await y }",
    "await-field-arrow": "class C { x = async () => await 1 }", "await-computed-field": "class C { [await 'k'] = 1 }",
    "await-then-html": "await 1;\nvar a = 1 <!-- x", "await-then-arrow-close": "await 1; var a = 1; a-->0",
    "template-await-regexp": "`${await /a/}`", "template-await-increment": "var x = 1; `${await ++x}`",
    "regexp-quote-lines": "x = await /'/\ny", "import-meta-html": "import.meta.url;\nvar a = 1 <!-- x",
    "await-import-in-function": "() => await import('node:fs')",
    # names of the CommonJS wrapper
    "let-exports": "let exports = 1", "const-require": "const require = 1", "class-module": "class module {}",
    "let-filename": "let __filename", "const-dirname": "const __dirname = 1", "let-destructure": "const { a: module } = {}",
    "var-module": "var module = 1", "function-require": "function require() {}", "block-module": "{ let module = 1 }",
    "for-let-exports": "for (let exports of []) ;", "catch-module": "try {} catch (module) {}",
    "const-require-await": "const require = 1; await 1;", "const-module-with": "const module = 1; with (Math) PI",
    "const-module-only": "const module = 1; typeof require", "let-exports-return": "let exports; return",
    "labelled": "a: { var exports }", "use-strict-let-module": "'use strict'; let module",
    # strictness
    "use-strict-with": "'use strict'; with (Math) PI", "use-strict-return": "'use strict'; return", "delete-name": "var x; delete x",
    "duplicate-parameter": "function f(a, a) {}", "yield-identifier": "var yield = 1", "let-identifier": "var let = 1",
    # the end of an arrow function at a line break
    "arrow-line-await": "var g = () => 1\nawait g()", "async-arrow-line-await": "var g = async () => 1\nawait g()",
    "arrow-import-line-await": "var g = () => import('node:fs')\nawait g()", "function-arrow-line-await": "async function f() {\n var g = () => 1\n await g()\n}",
    "generator-arrow-line-yield": "function* f() {\n var g = () => 1\n yield g()\n}", "arrow-end": "var g = () => 1", "async-arrow-end": "var g = async () => 1",
    "async-field-await-name": "async () => { class C { x = await } }",
    # the first of two errors
    "regexp-assignment": "await /key=value/.test('')", "regexp-arrow": "await /a=>a/", "regexp-super": "await /super/", "regexp-private": "await /#a/",
    "regexp-quotes": "await /\"/.test('\"')", "template-regexp-space": "`${1 + await /a b/}`", "template-await-meta": "`${await import.meta.url}`",
    "let-regexp-module": "let a = await /'/, module = 1", "let-template-module": "let a = `${await 1}`, module",
    "class-module-regexp": "class module extends (await /'/) {}", "class-module-template": "class module { [`${await 1}`]() {} }",
    "pattern-await-default": "var a; ({ a = await 1 } = {})",
    # both readings fail
    "broken": "var a = ;", "unclosed": "function f( {", "super": "super.x", "break": "break", "static-return": "class C { static { return } }",
    "static-await": "class C { static { await 1 } }",
    # the start of the file
    "hashbang": "#!/usr/bin/env node\nvar a", "hashbang-await": "#!x\nawait 1", "hashbang-export": "#!x\nexport {}",
    "hashbang-return": "#!x\nreturn", "hashbang-space": " #!x\n", "bom": "\ufeffreturn", "bom-hashbang": "\ufeff#!x\nvar a",
    "bom-export": "\ufeffexport {}", "bom-html-close": "\ufeff--> x",
}

# A few contents that tell the three readings apart, used with every layout and extension.
PROBES = ("var", "return", "export-const", "await-1", "const-module-only", "with")

MODULE, COMMONJS = '{"type":"module"}', '{"type":"commonjs"}'

# name -> (files other than the target, directory of the target)
LAYOUTS = {
    "no-package-json": ({}, ""), "module": ({"package.json": MODULE}, ""), "commonjs": ({"package.json": COMMONJS}, ""),
    "no-type": ({"package.json": "{}"}, ""), "type-Module": ({"package.json": '{"type":"Module"}'}, ""),
    "type-empty": ({"package.json": '{"type":""}'}, ""), "type-other": ({"package.json": '{"type":"esm"}'}, ""),
    "parent-module": ({"package.json": MODULE}, "a/b"), "nearer-commonjs": ({"package.json": MODULE, "a/package.json": COMMONJS}, "a"),
    "nearer-no-type": ({"package.json": MODULE, "a/package.json": '{"name":"a"}'}, "a"),
    "node_modules-direct": ({"package.json": MODULE}, "node_modules"), "node_modules-package": ({"package.json": MODULE}, "node_modules/d"),
    "node_modules-own": ({"node_modules/package.json": MODULE}, "node_modules/d"),
    "node_modules-package-module": ({"node_modules/d/package.json": MODULE}, "node_modules/d/lib"),
    "Node_Modules": ({"package.json": MODULE}, "Node_Modules"),
    "package-json-is-directory": ({"package.json": MODULE, "a/package.json/keep": ""}, "a"),
}

PACKAGE_JSON = {
    "number-type": '{"type":1}', "null-type": '{"type":null}', "array-type": '{"type":["module"]}', "object-type": '{"type":{}}',
    "empty-file": "", "blank": "  ", "unclosed": '{"type":"module"', "trailing-comma": '{"type":"module",}',
    "trailing-word": '{"type":"module"} xyz', "trailing-brace": '{"type":"module"}}', "trailing-words-brace": '{"type":"module"} x }',
    "trailing-object": '{"type":"module"}{"type":"commonjs"}', "comment": '//c\n{"type":"module"}', "inner-comment": '{/*c*/"type":"module"}',
    "array-root": "[]", "string-root": '"module"', "bom": '\ufeff{"type":"module"}', "two-boms": '\ufeff\ufeff{"type":"module"}',
    "last-type-unknown": '{"type":"module","type":"x"}', "last-type-commonjs": '{"type":"module","type":"commonjs"}',
    "later-type-number": '{"type":"module","type":1}', "escaped-key": '{"t\\u0079pe":"module"}', "escaped-value": '{"type":"mod\\u0075le"}',
    "nested-garbage": '{"a":[1,,],"type":"module"}', "nested-mismatch": '{"a":[1},"type":"module"}', "nested-no-colon": '{"a":{"b" 1},"type":"module"}',
    "bad-scalar": '{"a":tru,"type":"module"}', "unclosed-nested": '{"a":[1,"type":"module"}', "missing-comma": '{"a":1 "type":"module"}',
    "missing-colon": '{"a" 1,"type":"module"}', "value-bracket": '{"a":],"type":1}', "value-bracket-only": '{"a":]}',
    "value-brace": '{"a":}}', "value-missing": '{"a":,"type":"module"}', "number-name": '{"name":1,"type":"module"}',
    "null-name": '{"name":null,"type":"module"}', "number-main": '{"main":1,"type":"module"}', "number-exports": '{"exports":1,"type":"module"}',
    "bad-escape-exports": '{"exports":"\\q","type":"module"}', "bad-escape-other": '{"a":"\\q","type":"module"}',
    "bad-escape-type": '{"type":"mod\\qle"}', "lone-surrogate-type": '{"type":"\\ud800"}', "unquoted-key": '{type:"module"}',
    "single-quotes": "{'type':'module'}", "control-in-string": '{"a":"\x01","type":"module"}', "form-feed": '\x0c{"type":"module"}',
    "invalid-utf8": '{"a":"\udcff","type":"module"}', "nul-after": '{"type":"module"}\x00', "leading-comma": '{,"type":"module"}',
    "scripts-no-colon": '{"scripts":{"a" 1},"type":"module"}', "scripts-later-no-colon": '{"scripts":{"a":1,"b" 2},"type":"module"}',
    "scripts-array": '{"scripts":["a" 1],"type":"module"}', "scripts-comma": '{"scripts":{,},"type":"module"}',
    "scripts-two-colons": '{"scripts":"t":"echo"}', "imports-bad-escape": '{"imports":"\\q","type":"module"}',
    "imports-comma": '{"imports":{,},"type":"module"}', "exports-trailing-comma": '{"exports":[1,],"type":"module"}',
    "exports-text": '{"exports":"[1,","type":"module"}', "exports-word": '{"exports":tru,"type":"module"}',
    "exports-last-wins": '{"exports":[1,],"exports":"./a","type":"module"}', "main-bad-escape": '{"main":"\\q","type":"module"}',
    "main-no-colon": '{"main":{"a" 1},"type":"module"}', "number-and-string": '{"version":0"1.0","type":"module"}',
    "escaped-quote-outside": '{"a":\\"b","type":"module"}',
    "other-keys": '{"name":"a","version":"1.0.0","scripts":{"a":"b"},"imports":{},"type":"module","main":"x.js"}',
}

EXTENSIONS = (".js", ".mjs", ".cjs")


def _case(name, files, target, content, links=None):
    case = {"name": name, "files": {**files, target: content}, "target": target}
    if links:
        case["links"] = links
    return case


def kinds_cases():
    cases = [_case(f"content/{name}", {}, "x.js", text) for name, text in CONTENTS.items()]
    for name in ("return", "await-1", "export-const", "template-await", "const-module-only", "bom-hashbang", "hashbang-export",
                 "await-class-field", "await-static-field", "await-field-arrow", "await-computed-field", "html-comment", "html-close"):
        for extension in (".mjs", ".cjs"):
            cases.append(_case(f"content{extension}/{name}", {}, "x" + extension, CONTENTS[name]))
        cases.append(_case(f"type-module/{name}", {"package.json": MODULE}, "x.js", CONTENTS[name]))
        cases.append(_case(f"type-commonjs/{name}", {"package.json": COMMONJS}, "x.js", CONTENTS[name]))
    for layout, (files, folder) in LAYOUTS.items():
        for extension in EXTENSIONS:
            for probe in PROBES:
                target = f"{folder}/x{extension}".lstrip("/")
                cases.append(_case(f"{layout}{extension}/{probe}", files, target, CONTENTS[probe]))
    for name, text in PACKAGE_JSON.items():
        for probe in ("return", "export-const"):
            cases.append(_case(f"package.json/{name}/{probe}", {"package.json": text}, "x.js", CONTENTS[probe]))
    for extension in (".mjs", ".cjs"):
        cases.append(_case(f"package.json/broken{extension}", {"package.json": "{"}, "x" + extension, "var a"))
    cases.append(_case("package.json/broken-above-a-good-one", {"package.json": "{", "a/package.json": "{}"}, "a/x.js", "return"))
    cases.append(_case("package.json/broken-below-a-good-one", {"package.json": MODULE, "a/package.json": "{"}, "a/x.js", "var a"))
    links = [
        ("file-out-of-module", {"m/package.json": MODULE}, "c/x.js", {"m/l.js": "c/x.js"}, "m/l.js"),
        ("file-into-module", {"c/package.json": MODULE}, "c/x.js", {"m/l.js": "c/x.js"}, "m/l.js"),
        ("directory-out-of-module", {"m/package.json": MODULE}, "c/x.js", {"m/d": "c"}, "m/d/x.js"),
        ("directory-into-module", {"c/package.json": MODULE}, "c/x.js", {"m/d": "c"}, "m/d/x.js"),
        ("mjs-name-cjs-file", {}, "x.cjs", {"l.mjs": "x.cjs"}, "l.mjs"),
        ("cjs-name-mjs-file", {}, "x.mjs", {"l.cjs": "x.mjs"}, "l.cjs"),
        ("js-name-mjs-file", {}, "x.mjs", {"l.js": "x.mjs"}, "l.js"),
        ("out-of-node_modules", {"package.json": MODULE}, "c/x.js", {"node_modules/d": "c"}, "node_modules/d/x.js"),
        ("package-json-link", {"p.json": MODULE}, "a/x.js", {"a/package.json": "p.json"}, "a/x.js"),
    ]
    for name, files, real, link, target in links:
        for probe in ("return", "export-const"):
            cases.append({"name": f"link/{name}/{probe}", "files": {**files, real: CONTENTS[probe]}, "links": link,
                          "target": target})
    return cases


# Forms in which CommonJS differs, or could differ, from Script or Module.  Read from a .cjs file.
FORMS = [
    # return at the top level
    "return", "return 1", "return;", "return\n1", "{ return }", "if (a) return; else return 2", "for (;false;) return",
    "while (0) { return }", "do return; while (0)", "switch (1) { case 1: return }", "try { return } finally { return }",
    "try {} catch { return }", "label: return", "with (Math) return PI", "'use strict'; return", "return /re/g", "return () => 1",
    "return class {}", "return function () {}", "return async () => await 1", "return a, b", "return\n;", "return 1\nvar a",
    "if (a) { if (b) return } return", "class C { static { return } }", "class C { x = () => { return } }", "class C { x = return }",
    "(return)", "x = return", "return return",
    # new.target and meta properties
    "new.target", "x = new.target", "if (new.target) {}", "return new.target", "() => new.target", "(() => () => new.target)()",
    "class C extends new.target {}", "class C { [new.target]() {} }", "class C { x = new.target }", "class C { static { new.target } }",
    "new new.target()", "new.target.name", "new.target = 1", "new.target++", "new . target", "new.tar\\u0067et", "n\\u0065w.target",
    "new.meta", "import.meta", "super()", "super.x", "({ m() { super.x } })", "() => super.x",
    # await and yield as names
    "var await", "var await = 1", "await", "await = 1", "let await = 1", "const await = 1", "function await() {}",
    "class await {}", "await: ;", "await => 1", "async function await() {}", "({ await } = {})", "[await] = []", "var x = await",
    "await(1)", "await + 1", "function f(await) {}", "try {} catch (await) {}", "x = { await: 1 }", "await 1", "await x",
    "(await 1)", "for await (const x of y) ;", "for (await of []) ;", "for (await in {}) ;", "`${await}`", "`${await 1}`",
    "async () => await 1", "async function f() { var await }", "class C { static { var await } }", "class C { static { (await) => 1 } }",
    "var yield = 1", "yield", "yield = 1", "let yield", "function yield() {}", "yield: ;", "yield => 1", "yield 1",
    "function* g() { var yield }", "'use strict'; var yield", "'use strict'; var await", "var \\u0061wait = 1", "var let = 1",
    "var static = 1", "var implements, interface, package, private, protected, public",
    # arguments, eval, this
    "arguments", "arguments.length", "arguments[0] = 1", "arguments = 1", "var arguments", "var arguments = 1", "let arguments = 1",
    "const arguments = 1", "function arguments() {}", "class arguments {}", "({ arguments })", "() => arguments", "eval = 1",
    "var eval", "let eval", "class C { x = arguments }", "class C { static { arguments } }", "'use strict'; arguments = 1",
    "'use strict'; var eval", "'use strict'; arguments", "this", "this.x = 1", "module.exports = this",
    # parameters and duplicate declarations
    "function f(a, a) {}", "function f(a, a) { 'use strict' }", "(a, a) => 1", "function f(a, a = 1) {}", "function f([a], a) {}",
    "var a; var a", "function a() {} function a() {}", "var a; function a() {}", "let a; var a", "let a; let a",
    "let a; function a() {}", "function a() {} let a", "{ function a() {} function a() {} }", "{ let a; var a }",
    "if (1) function a() {}", "l: function a() {}",
    # the parameters of the wrapper
    "let exports", "const require = 1", "class module {}", "let __filename", "const __dirname = 1", "let [exports] = []",
    "const { require } = {}", "let a, module", "var exports", "var require = 1", "function module() {}", "{ let exports }",
    "{ class require {} }", "for (let module;false;) ;", "for (const module of []) ;", "switch (1) { case 1: let exports }",
    "try {} catch (require) {}", "() => { let module }", "function f() { const exports = 1 }", "(class module {})",
    "(function require() {})", "var module; let a", "if (1) { const __filename = 1 }", "'use strict'; var exports",
    "exports = 1; require = 2; module = 3", "'use strict'; let __dirname",
    # strict mode and sloppy syntax
    "with (a) {}", "'use strict'; with (a) {}", "var a = 010", "'use strict'; var a = 010", "delete a", "'use strict'; delete a",
    "function f() { 'use strict'; return }", "'\\01'", "'use strict'; '\\01'", "var a = 1 <!-- x", "--> x", "x\n--> y",
    "#!x", "#!x\nreturn", "#!x\n'use strict'\nreturn", " #!x", "\n#!x", "\ufeffreturn", "\ufeff#!x", "#!x\u2028return",
    # things that stay errors
    "break", "continue", "a: continue a", "export {}", "import a from 'b'", "import('a')", "x => { import 'a' }", "}", "{",
    "return }", "var ;", "enum E {}", "var enum", "x?.y`z`",
]


def forms_cases():
    return [_case(f"form/{index:03d}", {}, "x.cjs", text) for index, text in enumerate(FORMS)]


# Every kind of place x every kind of operand for a top-level `await`: which messages V8 gives there decides whether
# Node reads the file again as a module.
AWAIT_PLACES = [
    "X", "(X)", "f(X)", "f(a, X)", "[X]", "({ a: X })", "({ [X]: 1 })", "`${X}`", "`a${1}b${X}c`", "`${a ? X : 1}`",
    "`${[X]}`", "`${`${X}`}`", "if (X) {}", "while (0) X", "for (X; 0;) {}", "for (; 0; X) {}", "switch (X) {}", "var v = X",
    "let v = X", "0 ? X : 1", "1 ? 1 : X", "a[X]", "new F(X)", "class C extends (X) {}", "class C { [X]() {} }", "x = 1 + X",
    "x = !X", "x = typeof X", "throw X", "x = X, 2", "({ ...X })", "f(...X)", "x = 0 && X", "label: X", "{ X }",
    "() => X", "() => { X }", "function g() { X }", "async () => 1; X", "class C { x = X }", "x = X\ny", "X; X",
    "const module = 1; X", "X; const module = 1", "import 'node:fs'; X", "X; export {}", "function g(p = X) {}",
]
AWAIT_EXPRESSIONS = [
    "await 1", "await x", "await 'a'", "await {}", "await function(){}", "await new X", "await this", "await /a/",
    "await /a/g", "await /\\d/", "await /'/", "await /(/", "await `t`", "await !x", "await -x", "await [1]", "await (1)",
    "await ++x", "await class {}", "await null", "await @", "await 1n", "await yield", "await await 1",
    "await import('node:fs')", "await\n1", "await.x", "await\\u0041", "await a b",
    # operands that CommonJS reads as a division
    "await /a=1/", "await /key=value/.test('')", "await /a=>a/", "await /(a)=>a/", "await /{a=1}/", "await /[a]=1/", "await /super/",
    "await /#a/", "await /a.#b/", "await /\"/.test('\"')", "await /'/.test(\"'\")", "await /`/", "await /a b/", "await /a/ / b",
    "await /[/]/", "await /=/", "await /1a/", "await /01/", "await /a++b/", "await /\\s/", "await /import/", "await /export/",
    "await /a//2", "await /x:y=2/.test('')", "await /new a()/", "await /a?b/", "await /,/", "await /<!--/",
]


def pairs_cases(count=1500, seed=1):
    """A .js file without "type" made of two of the contents, and every await place x expression."""
    import random
    names = [n for n in CONTENTS if not n.startswith(("hashbang", "bom"))]
    random.seed(seed)
    cases = []
    for index in range(count):
        first, second = random.choice(names), random.choice(names)
        cases.append(_case(f"pair/{first}+{second}/{index}", {}, "x.js", CONTENTS[first] + "\n;" + CONTENTS[second]))
        # without the semicolon the end of the first content is left to automatic semicolon insertion
        cases.append(_case(f"lines/{first}+{second}/{index}", {}, "x.js", CONTENTS[first] + "\n" + CONTENTS[second]))
    for i, place in enumerate(AWAIT_PLACES):
        for j, expression in enumerate(AWAIT_EXPRESSIONS):
            # no loop may run for ever: every loop above has a false condition or an empty body that is not entered
            cases.append(_case(f"await/{i}/{j}", {}, "x.js", place.replace("X", expression) if "X" in place else place))
    return cases
