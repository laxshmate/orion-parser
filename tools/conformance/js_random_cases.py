"""Random JavaScript files and package.json files for check_js_module_kind.py (lines, messages, detect, packages).

The seed fixes the cases.  Nothing here is executed by the checks: Node only compiles these sources.
"""
from __future__ import annotations

import itertools
import random

GOALS = ("script", "module", "commonjs")
NAMES = ("module", "exports", "require", "__filename", "__dirname", "x", "y", "z")
PACKAGE_KEYS = ("name", "main", "type", "exports", "imports", "scripts", "version", "x")
PACKAGE_TOKENS = ('"a"', "1", ":", ",", "{", "}", "[", "]", '"\\q"', "tru", '"b"')

# lines: an expression (B: the body of an arrow function), the text around it (H: the expression, N: the next line),
# and what the next line starts with.
ARROW_BODIES = [
    "1", "b", "a.b", "f(x)", "`t`", "`a${b}`", "/r/g", "[1]", "({})", "async", "let", "of", "static", "get", "x++",
    "!x", "new F", "class { m = 1 }", "class {}", "function () {}", "import('x')", "a, c", "y ? z : w", "() => 2",
    "async () => 2", "async () => await 2", "p ??= q", "yield_", "typeof x", "{}", "{ return 1 }", "x => ({ x })",
    "void 0", "'s'", "a?.b", "this", "function await() {}", "function* await() {}", "async function await() {}",
    "function yield() {}", "function* yield() {}", "async function yield() {}", "async function* await() {}",
    "class await {}", "class yield {}", "class { q = await }", "class { q = yield }", "`${async () => await 1}`",
    "await", "yield", "{ await: 1 }", "({ await })", "({ yield })", "({ await: 1 })", "a.await",
]

EXPRESSIONS = [
    "() => B", "x => B", "async () => B", "async x => B", "async (x) => B", "(x, y = 1) => B", "({ a }) => B",
    "([a] = []) => B", "(...r) => B", "async (x = 1, ...r) => B", "() => () => B", "async () => () => B",
    "() => async () => B", "a ? b : () => B", "a ? () => b : () => B", "z = () => B", "z ||= async () => B", "B",
]

CONTAINERS = [
    "const g = H\nN", "var g = H\nN", "H\nN", "x = H\nN", "x = 1, y = H\nN", "x = [H]\nN", "x = [H\n, N]",
    "x = { m: H\n, k: N }", "x = { m: H }\nN", "f(H\n, N)", "f(H)\nN", "if (a) x = H\nN", "if (a) x = H\nelse x = 1\nN",
    "while (0) x = H\nN", "l: x = H\nN", "for (let i = H; ; ) N", "for (let i = H\n; ; ) N", "for (const i of H) N",
    "for (const i in H) N", "for (let i = 0, j = H; j; ) { break }\nN", "`${H}`\nN", "`${H\n}${N}`",
    "x = `${[H\n]}`\nN", "class C { m = H\nN }", "class C { static m = H\nN }", "class C { m = H\nk = N }",
    "class C { [H\n] = 1\nN }", "class C extends (H) {}\nN", "class C { static { x = H\nN } }",
    "class C { m() { x = H\nN } }", "class C { async m() { x = H\nN } }", "class C { *m() { x = H\nN } }",
    "class C { m = class { n = H\nN } }", "x = class { m = H\nN }", "async function k() { x = H\nN }",
    "async function k() { return H\nN }", "function* k() { x = H\nN }", "function* k() { yield H\nN }",
    "async function* k() { x = H\nN }", "function k() { x = H\nN }", "async () => { x = H\nN }", "() => { x = H\nN }",
    "async () => { const u = () => { x = H\nN } }", "async () => { class C { m = H\nN } }",
    "function* k() { class C { m = H\nN } }", "function k(p = H\n, q = N) {}", "async function k(p = H) { N }",
    "function* k(p = H) { N }", "(p = H\n, q = N) => 1", "async (p = H) => N", "let { a = H\n, b = N } = {}",
    "let [a = H\n, b = N] = []", "({ a = H\n, b = N } = {})", "do x = H\nwhile (0) N", "do x = H; while (0)\nN",
    "switch (1) { case H: N\ndefault: x = H\nN }", "try { x = H\nN } catch { N }", "throw H\nN",
    "export const g = H\nN", "export default H\nN", "x = H // c\nN", "x = H /* c\n*/ N", "x = H;\nN", "x = H\n\n\nN",
    "async function k() { for (x = H; 0; ) N\nN }", "{ x = H\nN }", "return H\nN",
]

NEXT_LINES = [
    "await 1", "await g()", "await (1)", "await [1]", "await `t`", "await /a/g", "await +1", "await -x", "await ++x",
    "await", "await: 1", "await = 1", "await => 1", "yield", "yield 1", "yield* x", "yield\n1", "yield /a/", "yield: 1",
    "yield = 1", "let q = 1", "let [q] = [1]", "let { q } = {}", "let\nq = 1", "let = 1", "let", "async () => 1",
    "async x => x", "async function h() { await 1 }", "async\nfunction h() {}", "async = 1", "async m() {}",
    "async *m() {}", "static q = 1", "static async m() {}", "static {}", "static", "static = 1", "of = 1", "of", "get",
    "get m() { return 1 }", "get\nm() {}", "get = 1", "set = 1", "set m(v) {}", "(1)", "(q) => q", "[1]", "`t`", "/a/g",
    "/a/.test(b)", "+1", "-1", "++x", "--x", "!x", "~x", "* 2", "? 1 : 2", ". b", "?. b", "in x", "instanceof x",
    "=> 1", "= 1", "class D {}", "function h() {}", "function* h() { yield 1 }", "new F", "if (await 1) ;",
    "for await (const w of []) ;", "for (const w of await 1) ;", "const w = await 1", "x = await 1", "x = yield 1",
    "x = await", "x = yield", "x = () => await 1", "x = async () => await 1", "x = class { q = await }",
    "x = class { q = await 1 }", "x = class { q = yield }", "x = class { q = () => await }",
    "x = class { q = async () => await 1 }", "x = class { [await 1] = 1 }", "x = class { static { await } }",
    "x = class { static { () => await } }", "x = class { static { async () => await 1 } }",
    "x = class { static { function h() { await } } }", "x = class { q = arguments }",
    "x = class { static { arguments } }", "x = class { q = function () { arguments } }",
    "x = class { q = () => arguments }", "x = class { [arguments] = 1 }", "export {}", "import 'x'", "import.meta",
    "this", "1", "'s'", "accessor q = 1", "#p = 1", "debugger", "var await", "var yield", "function await() {}",
    "function yield() {}", "await_()", "as", "from", "enum", "implements", "function* await() {}",
    "async function await() {}", "async function* yield() {}", "x = function await() {}", "x = function* await() {}",
    "x = async function await() {}", "class await {}", "async await => 1", "async (await) => 1",
    "async (x = await) => 1", "(await) => 1", "async ({ await }) => 1", "async\nawait 1", "let await", "let\nawait 1",
    "let yield", "const [await] = 1", "({ await })", "({ await } = 1)", "label: await 1", "new await", "await\n(1)",
    "{ await 1 }", "yield\n/a/g", "x = { async *await() {} }", "x = { get await() {} }", "return await 1",
]

# messages: what CommonJS reads as the operand of a division after `await`.
REGEXP_PARTS = [
    "a", "b", "1", "2", "=", "=>", "(a)", "(b|c)", "(?:x)", "(?<n>a)", "\\k<n>", "[a-z]", "[=]", "[^/]", "[\"']", "'",
    "\"", "`", "\\`", "\\d", "\\w+", "\\.", "\\/", "\\(", "\\)", "\\[", "\\{", "\\}", "\\\\", "\\'", "\\\"", "\\u0041",
    "\\x41", "\\u{41}", "\\1", "\\b", "\\$", "{2}", "{1,2}", "+", "*", "?", "+?", "*?", "??", ".", "..", "^", "$", "|",
    "||", "&", "&&", "-", "--", ">", "<", "<=", "==", "===", "!=", "!", "~", "%", ",", ";", ":", "::", "#", "#a", "@",
    " ", "  ", "/", "//", "super", "this", "new", "new X", "class", "function", "function f", "return", "import",
    "import.meta", "import(x)", "export", "let", "let x", "var x", "const module", "module", "exports", "require",
    "async", "async x", "await", "yield", "typeof", "void 0", "in", "of", "instanceof", "delete x", "throw x", "if",
    "for", "while", "break", "continue", "enum", "static", "null", "true", "0", "01", "08", "1a", "0x1", "0xg", "1.5",
    "1e", "1_0", "1n", "{}", "{a}", "{a:1}", "{a,b}", "[1]", "[]", "[a,b]", "x.y", "x[1]", "x(1)", "x?.y", "x`y`",
    "\u00e9", "\u4e2d", "\u00a7", "\U0001f600", "<!--", "-->", "/*", "*/", "${", "${a}", "$", "_", "\t", "(?=a)",
    "(?!a)", "(?<=a)", "a=1", "a=>a", "(a)=>a", "(a,b)=>b", "(a)=1", "[a]=1", "[a]=[1]", "x.y=1", "f()=1", "a+=1",
    "a++", "++a", "a=b=1", "a?b:c", "#x in y",
]

REGEXP_FLAGS = [
    "", "", "", "g", "i", "gi", "u", "v", "s", "m", "y", "d", "gimsuyd",
]

AFTER_REGEXP = [
    "", "", "", ".test(s)", ".source", ".exec(x).index", "[0]", "`t`", "?.x", " + 1", " / 2", " / a / b", " , 1",
    " ? 1 : 2", " in x", ".test('\"')", ".test(\"'\")", ".test('`')", ".test(`'`)", " + 'it' + \"s\"", "\n.x", " // c",
    " /* ' */", "/2", "/a/g",
]

OPERANDS = [
    "1", "x", "(1)", "[1]", "`t`", "'s'", "{}", "-1", "+x", "++x", "--x\n;(1)", "!x", "new X", "import('x')",
    "import.meta", "import.meta.url", "this", "null", "function () {}", "class {}", "class module {}",
    "async () => await 1", "x => x", "(x) => x", "() => 1", "f(await 2)", "await 3", "[...x]", "{ a: 1 }", "{ module }",
    "({ a: 1 })", "\n1", "\nx", "typeof x", "x.y", "super_", "async x => x", "async function () { await /a'/ }", "/=/",
    "/=a/",
]

# <E> expression, <T> template, <S> statement, <W> a name of the wrapper or another one.
AWAIT_EXPRESSIONS = [
    "(<E>)", "[<E>]", "[1, <E>, 2]", "f(<E>)", "f(a, ...<E>)", "x.y(<E>, 1)", "async(<E>)", "new F(<E>)", "1 + <E>",
    "<E> + 1", "-<E>", "!<E>", "typeof <E>", "({ a: <E> })", "({ [<E>]: 1 })", "({ a, b: <E>, module })",
    "({ ...<E> })", "a ? <E> : c", "a ? b : <E>", "(<E>) ? b : c", "x = <E>", "x ||= <E>", "({ a = <E> } = y)",
    "[a = <E>] = y", "({ a: { b = 1 }, c = <E> } = y)", "x[<E>]", "x[<E>] = 1", "x?.[<E>]", "import(<E>)", "t<T>",
    "class extends (<E>) {}", "class { [<E>]() {} }", "class { #a; [<E>] = 1; m() { this.#a } }",
    "class { static [<E>] = 1 }", "a, <E>", "(<E>, module)", "a && <E>", "a ?? <E>", "a in <E>", "void <E>",
    "async () => { <E> }", "async () => <E>", "function () { return /'/ } / <E>",
    "(function () { 'use strict'; return 1 })(<E>)", "import.meta[<E>]", "[import.meta, <E>]", "[<E>, import.meta]",
    "<T>",
]

STATEMENTS = [
    "<E>;", "<E>\n", "<E>", "let <W> = <E>;", "const <W> = <E>\n", "var <W> = <E>;", "let a = <E>, <W> = 1;",
    "let <W>, b = <E>;", "let { a = <E>, <W> } = {};", "let { <W>, a = <E> } = {};", "const { [<E>]: <W> } = {};",
    "const [a = <E>, <W>] = [];", "let { <W> = <E> } = {};", "let { a: { b: [<W>] }, ...c } = <E>;",
    "const { <W>: a } = <E>;", "class <W> extends (<E>) {}", "class <W> { [<E>]() {} }",
    "class <W> { static x = 1 }\n<E>;", "class A { [<E>] = 1 }", "function <W>() {}", "async function g() { <E> }",
    "{ let <W> = <E>; }", "{ class <W> {} }", "if (<E>) <S>", "if (x) <E>; else <E>;", "while (<E>) break;",
    "do { <S> } while (<E>)", "for (<E>; ; ) break;", "for (let <W> = <E>; 0; ) ;", "for (const <W> of <E>) ;",
    "for (x in <E>) ;", "for await (const <W> of x) {}", "for ({ a = <E> } of x) ;", "for ([x[<E>]] of x) ;",
    "switch (<E>) { case <E>: <S> default: let <W> }", "try { <S> } catch ({ <W> = <E> }) { let y } finally { <E> }",
    "throw <E>;", "l: <S>", "export {};", "export default <E>;", "export const <W> = <E>;", "import 'x';",
    "import <W> from 'x';", "import.meta.url;", "var a1 = 1;", "// it's\n", "/* ` */", "'use strict';", "'s';",
]

# packages: random edits of a few files.
PACKAGE_EDITS = [
    "\"", "{", "}", "[", "]", ":", ",", "1", "x", "\\", " ", "\n", "null", "tru", "-", "0\"1\"", "\"q\"", "\\u00e9",
    "\\ud800", "//c\n", "NaN", "\u0001", "\u00e9", "\ufeff", "01", "1.", "\"\\q\"",
]

PACKAGES = [
   
    "{\"name\":\"p\",\"version\":\"1.0.0\",\"main\":\"i.js\",\"type\":\"module\",\"scripts\":{\"t\":\"echo\",\"b\":\"x y\"},\"exports\":{\".\":{\"import\":\"./a.js\",\"require\":[\"./b.js\",null]}},\"imports\":{\"#a\":\"./a.js\"},\"files\":[\"a\",{\"b\":-1.5e3}],\"private\":true}",
    "{\"type\":\"commonjs\",\"exports\":\"./i.js\",\"imports\":{},\"scripts\":{},\"x\":{\"y\":[[],{}]}}",
    "{ \"scripts\" : { \"a\" : \"b\" } ,\n \"type\" : \"module\" }",
    "{\"exports\":[\"./a\",{\"d\":\"./b\"}],\"type\":\"module\",\"type\":\"x\"}",
]


def line_cases(count, seed):
    """[source, goal]: a statement that ends at a line break, and a line that starts with a word whose reading depends on the context."""
    rng = random.Random(seed)
    cases = set()
    while len(cases) < count:
        parts = {"H": rng.choice(EXPRESSIONS).replace("B", rng.choice(ARROW_BODIES)), "N": rng.choice(NEXT_LINES)}
        cases.add(("".join(parts.get(char, char) for char in rng.choice(CONTAINERS)), rng.choice(GOALS)))
    cases = sorted(cases)
    rng.shuffle(cases)
    return cases


class AwaitSources:
    def __init__(self, seed):
        self.rng = random.Random(seed)

    def regexp(self):
        while True:
            text = "".join(self.rng.choice(REGEXP_PARTS) for _ in range(self.rng.choice([1, 1, 1, 2, 2, 3, 4, 6])))
            if text[0] not in "*/" or self.rng.random() < .1:
                return f"/{text}/{self.rng.choice(REGEXP_FLAGS)}"

    def awaited(self, depth):
        kind = self.rng.random()
        if kind < .55:
            operand = self.regexp() + self.rng.choice(AFTER_REGEXP)
        elif kind < .62 and depth < 3:
            operand = self.template(depth + 1)
        else:
            operand = self.rng.choice(OPERANDS)
        return self.rng.choice(["await "] * 9 + ["await"]) + operand

    def template(self, depth):
        rest = "${" + (self.expression(depth + 1) if depth < 3 else "1") + "}"
        return ("`" + self.rng.choice(["", "a", "'", '"', "/", "a b "]) + "${" + self.expression(depth + 1) + "}"
                + self.rng.choice(["", "b", "'", "\\`", "${x}", rest]) + "`")

    def expression(self, depth=0):
        if depth > 4 or self.rng.random() < .35:
            return self.awaited(depth)
        return self.fill(self.rng.choice(AWAIT_EXPRESSIONS), depth)

    def statement(self, depth=0):
        return self.fill(self.rng.choice(STATEMENTS), depth, depth) if depth <= 2 else self.expression() + ";"

    def fill(self, text, depth, statements=0):
        pieces = text.split("<")
        result = pieces[0]
        for piece in pieces[1:]:
            if piece[:2] == "E>":
                result += self.expression(depth + 1)
            elif piece[:2] == "T>":
                result += self.template(depth)
            elif piece[:2] == "S>":
                result += self.statement(statements + 1)
            elif piece[:2] == "W>":
                result += self.rng.choice(NAMES)
            else:
                result += "<" + piece
                continue
            result += piece[2:]
        return result

    def source(self):
        start = self.rng.choice([""] * 5 + ["'use strict';\n", "#!/x\n", "// c\n"])
        return start + " ".join(self.statement() for _ in range(self.rng.choice([1, 1, 1, 2, 2, 3])))


def await_cases(count, seed):
    """Sources with top-level await before regular expressions and templates, the wrapper's names, import and export."""
    sources = AwaitSources(seed)
    cases = set()
    while len(cases) < count:
        cases.add(sources.source())
    cases = sorted(cases)
    sources.rng.shuffle(cases)
    return cases


def package_cases(count, seed):
    """package.json texts: short token sequences as the value of each key, and random edits."""
    rng = random.Random(seed)
    cases = []
    for key in PACKAGE_KEYS:
        for length in range(4):
            sequences = list(itertools.product(PACKAGE_TOKENS, repeat=length))
            for sequence in rng.sample(sequences, min(len(sequences), max(1, count // 200))):
                text = "".join(sequence)
                cases += [f'{{"{key}":{text},"type":"module"}}', f'{{"{key}":{{{text}}},"type":"module"}}',
                          f'{{"{key}":[{text}],"type":"module"}}', f'{{"type":"module","{key}":{text}}}']
    while len(cases) < count:
        text = rng.choice(PACKAGES)
        for _ in range(rng.choice([1, 1, 2, 3])):
            index, kind = rng.randrange(len(text) + 1), rng.random()
            removed = 0 if kind < .4 else rng.choice([1, 1, 2, 5]) if kind < .75 else 1
            text = text[:index] + ("" if .4 <= kind < .75 else rng.choice(PACKAGE_EDITS)) + text[index + removed:]
        cases.append(text)
    return list(dict.fromkeys(cases))
