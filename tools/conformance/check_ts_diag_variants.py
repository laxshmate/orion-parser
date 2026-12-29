"""Variants around the TypeScript diagnostics that were once wrong, compared with TypeScript 5.9.3.

For every input: acceptance, the first syntax diagnostic (code, offset, length) and,
for accepted files, the whole typescript-estree tree with its tokens and comments.

Usage: python tools/conformance/check_ts_diag_variants.py [access await replay places let literal semicolon exports missing stray
                                                          arrows long blocks names empty early tails]
       python tools/conformance/check_ts_diag_variants.py --print-known   (the entries of KNOWN for the current differences)
(run ``npm ci`` in tools/conformance first).
"""
import collections
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))
from estree_compare import Diffs, LineTable, compare_flat, compare_tree, revive  # noqa: E402
from orionparser.languages.javascript.pipeline import SourceSyntaxError  # noqa: E402
from orionparser.languages.typescript.pipeline import TypeScriptPipeline  # noqa: E402

GAPS=["", " ", "  ", "\t", "\n", "\r\n", "/*c*/", " /*c*/ ", "/*\n*/", "//c\n", "\u2028", "/**/\n  "]
CTX=["obj?.@;", "obj?.@ in o;", "a?.b.@;", "a?.b?.@;", "a?.[0].@;", "a?.().@;", "a?.b!.@;", "a?.@();", "a?.@ = 1;", "class C{#x;m(o){o?.@;}}", "class C{#x;m(o){return o?.a.@ + 1}}", "x = [obj?.@, 1];", "f(a?.@.y);"]
EMB=["@", "if (ok) @", "if (ok) ; else @", "while(a) @", "label: @", "a: b: @", "do @ while(a);", "for(;;) @", "for (a in b) @", "for (a of b) @", "with (o) @",
     "if (ok) { @ }", "{ @ }", "switch(a){case 1: @}", "switch(a){default: @}", "function f(){ @ }", "class C{#x;m(){ @ }}", "class C{#x;m(){ if(ok) @ }}", "namespace N{ @ }", "if (a) if (b) @ else c();", "x(); @"]
TAIL=["#x;", "#x", "x;", "x = 1;", "x", "[x] = y;", "{x} = y;", "yield;", "await;", "let;", "in o;", "instanceof o;", "(x);", ".y;", "+1;", "++x;", "`a`;", "'s';", "1;", "true;", "this;", "new A;", "= 1;", ": 1;", ";", "", "#x = 1;", "#x.y;", "#x in o;", "of;", "static;", "async;", "as;", "if(a);", "return;", "<x>y;", "!x;", "/r/;", "?.y;", "?? 1;", "* 2;", "&& b;", ", b;"]
REGEXPS = [r"/x/", r"/x/g", r"/x/gim", r"/=x/", r"/a\.b/", r"/\d/", r"/\d+/g", r"/a\/b/", r"/a\/b/g", r"/a[/]b/", r"/[/]/", r"/\//", r"/a\//",
          r"/a(b)/", r"/a|b/", r"/(?<n>x)/", r"/(?:abc)/", r"/(?=x)y/", r"/[a-z]/", r"/a{2}/", r"/a{2,3}/", r"/^a$/", r"/a.b/", r"/a*b+/",
          r"/a?/", r"/[^a]/", r"/a-b/", r"/a b/", r"/a,b/", r"/a;b/", r"/a:b/", r"/a'b/", r'/a"b/', r"/a`b/", r"/[\]]/", r"/\(/", r"/\)/",
          r"/\[/", r"/\]/", r"/\{/", r"/\}/", r"/\\/", r"/\s*=\s*/", r"/\bfoo\b/", r"/(a)(b)/", r"/((a))/", r"/[(]/", r"/[)]/", r"/a[{}]b/",
          r"/a#b/", r"/a@b/", r"/a~b/", r"/a!b/", r"/a%b/", r"/a&b/", r"/a<b>/", r"/a=b/", r"/\u0061/", r"/1a/", r"/.*/", r"/.+?/g", r"/[*]/",
          r"/a\*b/", r"/(\d)/", r"/f(\d)/", r"/x\.y\.z/", r"/^\d{4}-\d{2}$/", r"/[\w.]+@[\w.]+/", r"/<\/?a>/", r"/a)/", r"/a]/", r"/a}/", r"/(a/", r"/{a/"]
LITS=["~1","-~1","true","false","null","1","0x1F","1.5",".5","1e3","0b1","1n","'a'",'"a"',"''","`a`","`a${b}c`","/x/","/x/g","-1","+1","!true","typeof 1","void 0"]
MARKS=[":T","?:T",": string","?: number[]",":T=1"," : T<U>","?: {a:1}"]
ARROW=["const f=(@)=>0;","(@)=>0;","f((@)=>0);","const f=(a,@)=>0;","const f=(@,a)=>0;","const f=(@):R=>0;","x=y?(@)=>0:1;",
       "const f=((@))=>0;","[(@)=>0];","({k:(@)=>0});","const f=(a:A,@)=>0;","g(1,(@)=>(b)=>0);","class C{p=(@)=>0}","const f=\n(\n@\n)=>0;","const f=(/*c*/@ /*d*/)=>0;"]
OTHER=["(@);","f(@);","[@];"]
PLACES = ["await @", "const r = await @", "{ await @ }", "f(await @)", "`${await @}`", "function g(){ await @ }",
          "async function h(){ await @ }", "class K{ static p = f(await @) }", "if (await @) g()", "const m = await @.exec(s)"]
ENDS = [";\n", "\n", "; // c\n", " /*c*/\n", ";"]
FOLLOWING = ["f({a:1});", "const o={a:1};", "interface I{a:1}", "type T=await;", "const x={await};", "enum E{await}", "await y;",
             "namespace N{const n=await;}", "class C{m(){return 1}}", "f(await);", "export default 1;", "const x=await=>1;", "`t`;"]
# Ordinary code around an awaited regular expression that an earlier version of the first pass took for something else.
NEIGHBOURS = ["@d() class C{}", "@d.e()\nexport class C{}", "@g<T>() class C{}", "class C{@d() x; @d() m(){}}", "class C{constructor(@d() a){}}",
              "class C{\n  *b(){}\n}", "class C{\n  a(){}\n  *[Symbol.iterator](){}\n}", "class C{\n  static *b(){}\n  async *c(){}\n}", "class C{\n  x = 1\n  *b(){}\n}",
              "a?.<T>();", "a?.b<T>();", "a?.();", "new A();", "import.meta.a();", "async function g(await){}", "async function g({await}){}",
              "async function g([await], ...b){}", "class C{async m(await){}}", "x = {async m({await}){}}", "function* g({yield}){}", "using r = a;",
              # typing errors behind a line without a semicolon, or with a lexical error
              "f()\nfoo bar", "a.b\nconts x = 1", "import 'm'\nexprot const a = 1", "a++\nb c", "'abc", "a?.\n.b", "1e+", "const v = (", "f(", "* a", "% a"]

# RE stands for the regular expression: @ starts a decorator here.
MORE_PLACES = [
    "class K{ static { await RE } }", "class K{ static p = await RE }", "class K{ p = f(await RE); q = 1 }",
    "class K{ static [f(await RE)] = 1 }", "class K{ static p = f(await RE)\n  m(){} }",
    "class K{ static p = `${await RE}` }", "class K extends f(await RE) {}", "class K{ m(a = await RE){} }",
    "`a${`b${await RE}`}c`", "g`${await RE}`", "`${await RE}${1}`", "`${f(await RE)}`", "`${{a: await RE}.a}`",
    "const t = `${await RE}` + `u`", "const o = {k: await RE}", "const o = {[await RE]: 1, j: 2}",
    "const l = [await RE, 1]", "const c = a ? await RE : b", "const c = (await RE)", "x = y[await RE]",
    "const f = async () => await RE", "const f = () => { await RE }", "for (const i of await RE) g(i)",
    "while (await RE) g()", "switch (await RE) { case 1: g() }", "try { await RE } catch { g() }",
    "await RE, await RE", "await RE.test(s) && g()", "!(await RE)", "throw await RE", "enum E{ A = f(await RE) }",
    "namespace N{ await RE }", "export const e = await RE", "@d class C{}\nawait RE",
    "@d(1) @e.f class C{ @g m(){} }\nawait RE", "await RE\n@d class C{}", "@d(await RE) class C{}",
    "class C{ @d(await RE) m(){} }", "const C = @d class {}\nawait RE", "class C{ @d static p = f(await RE) }",
    "export default await RE", "label: await RE", "if (a) await RE\nelse g()", "do await RE; while (a)"]
MORE_REGEXPS = [
    "/@/", "/@a/", "/a@/", "/[@]/", "/@b.c/", "/@b(c)/", "/a@b@c/", "/(@)/", "/a@b.c+/", "/@[a]/", "/`/", "/a`b`/",
    "/${a}/", "/'/", '/"/', "/a,/", "/[,]/", "/,/", "/;/", "/[;]/", "/:/", "/a?b:c/", "/?/", "/#/", "/a|/", "/|a/",
    "/!/", "/&/", "/a=>b/", "/=/", "/a{/", "/<a>/", "/<a b>/", "/a$/i"]
# Differences of the group "places" that are left (see "残る差" in docs/conformance/README.md): the regular expression, the place,
# and the difference as judge() describes it.  Another wrong answer to one of these inputs is a new difference.
KNOWN = [
    ('/[/]/', '`a${`b${await RE}`}c`',
     'compiler [[1137, 42, 5]], Orion [1109, 55, 2]'),
    ('/(?<n>x)/', '@d(await RE) class C{}',
     'compiler [[1109, 30, 1]], Orion accepts'),
    ('/a,b/', 'class K{ m(a = await RE){} }',
     'compiler [[1005, 25, 1]], Orion [None, 25, 0]'),
    ('/[\\]]/', 'const l = [await RE, 1]',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '3', 'oracle': '4'}"),
    ('/\\)/', 'class C{ @d(await RE) m(){} }',
     'compiler [[1005, 46, 1]], Orion accepts'),
    ('/\\}/', 'class K extends f(await RE) {}',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '4', 'oracle': '5'}"),
    ('/\\}/', '`${f(await RE)}`',
     'compiler accepts, Orion [1005, 34, 1]'),
    ('/\\s*=\\s*/', '`${{a: await RE}.a}`',
     'compiler accepts, Orion [1109, 58, 2]'),
    ('/\\s*=\\s*/', 'const o = {[await RE]: 1, j: 2}',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '3', 'oracle': '5'}"),
    ('/.+?/g', 'do await RE; while (a)',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '2', 'oracle': '3'}"),
    ('/(\\d)/', 'class C{ @d(await RE) m(){} }',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '4', 'oracle': '6'}"),
    ('/a}/', 'class K extends f(await RE) {}',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '2', 'oracle': '3'}"),
    ('/(a/', 'class K extends f(await RE) {}',
     'compiler [[1005, 50, 5]], Orion [1109, 63, 2]'),
    ('/@/', 'await RE.test(s) && g()',
     'compiler [[1109, 43, 0]], Orion accepts'),
    ('/;/', 'class K extends f(await RE) {}',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '3', 'oracle': '4'}"),
    ('/a=>b/', 'const c = a ? await RE : b',
     "tree {'kind': 'length', 'type': 'Program', 'key': 'list', 'path': 'body', 'orion': '2', 'oracle': '3'}"),
    ('/<a b>/', 'namespace N{ await RE }',
     'compiler [[1381, 46, 1]], Orion accepts'),
]


def access():
    """A private name after ?. or . with trivia on either side."""
    for gap in GAPS:
        for context in CTX:
            yield "x.ts", context.replace("@", gap + "#x")
        for second in GAPS:
            yield "x.ts", f"obj{gap}?.{second}#x;"
            yield "x.ts", f"a?.b{gap}.{second}#x;"
        for accepted in ("class C{#x;m(){this.@#x; return this?.a;}}", "class C{#x;m(o){o.@#x.@y?.@z;}}",
                         "class C{#x;m(o){#x in@ o; o?.[this.@#x];}}", "obj?.@x;", "a?.b.@c?.@(d);"):
            yield "x.ts", accepted.replace("@", gap)


def awaited():
    """An awaited regular expression before a namespace, in module and script files."""
    for body in REGEXPS:
        for name, prefix in (("x.mts", ""), ("x.ts", "export {}; "), ("x.cts", ""), ("x.ts", "")):
            yield name, prefix + f"await {body}; namespace N{{const n=await;}}"


def replay():
    """The two passes over an awaited regular expression: its place, the end of the statement and what follows."""
    for i, body in enumerate(REGEXPS):
        for j, place in enumerate(PLACES):
            yield "x.mts", place.replace("@", body)
            for k, end in enumerate(ENDS):
                following = FOLLOWING[(i + 5 * j + k) % len(FOLLOWING)]
                name, prefix = (("x.mts", ""), ("x.cts", ""), ("x.ts", "export {};\n"), ("x.tsx", "import a from 'b';\n"))[(i + j + k) % 4]
                yield name, prefix + place.replace("@", body) + end + following
    for i, neighbour in enumerate(NEIGHBOURS):
        for j, body in enumerate(("/x/", "/a+/", "/^a$/", "/[/]/", r"/a\.b/", "/(a)/")):
            name, prefix = (("x.mts", ""), ("x.ts", "export {};\n"), ("x.tsx", "import a from 'b';\n"))[(i + j) % 3]
            yield name, f"{prefix}{neighbour}\nawait {body};"
            yield name, f"{prefix}const r = await {body};\n{neighbour}"
        yield "x.mts", neighbour + "\nawait f(); // c"


def places():
    """Awaited regular expressions in templates, classes, decorators, patterns and headers, in every kind of file."""
    ends = ("", "; // c\n", ";\n", "\n", " /*c*/\n")
    kinds = (("x.mts", ""), ("x.cts", ""), ("x.ts", "export {};\n"), ("x.tsx", "import a from 'b';\n"))
    for i, body in enumerate(REGEXPS + MORE_REGEXPS):
        for j, place in enumerate(MORE_PLACES):
            name, prefix = kinds[(i + 3 * j) % 4]
            end = ends[(i + 2 * j) % 5]
            yield name, prefix + place.replace("RE", body) + end + (FOLLOWING[(i + 5 * j) % len(FOLLOWING)] if end else "")


def known_places():
    """The recorded differences of the cases of places(), by the number of the case."""
    bodies = REGEXPS + MORE_REGEXPS
    return {bodies.index(body) * len(MORE_PLACES) + MORE_PLACES.index(place): why for body, place, why in KNOWN}


# Words and tokens behind a statement that lacks its semicolon: every reserved and contextual word, names and literals.
WORDS = ("break case catch class const continue debugger default delete do else enum export extends false finally for function if import in "
         "instanceof new null return super switch this throw true try typeof var void while with implements interface let package private "
         "protected public static yield abstract accessor any as asserts assert async await bigint boolean constructor declare defer from "
         "get global infer intrinsic is keyof module namespace never number object of out override readonly require satisfies set string "
         "symbol type undefined unique unknown using x foo arguments").split()
TOKENS = ["1", "1n", ".5", "'s'", '"s"', "`t`", "{}", "@d", "#p", "=>", "~a", "!a", "}", ")", "]", ":", "?", "=", ",", "/r/", "...a", "\\u0061"]
AFTER = ["", " y", "\nz;"]
BEFORE = ["(await @)", "f(await @)", "if (await @) g()", "await @", "x = await @", "[await @]", "x = {a: await @}", "`${await @}`", "const r = await @",
          "await @, b", "await (x)", "await -y", "await f()", "!await @"]
KINDS = (("x.mts", ""), ("x.cts", ""), ("x.ts", "export {};\n"), ("x.tsx", "import q from 'q';\n"), ("x.ts", ""))
# Declarations around a decorator without a class.  Some of them make the file a module, the empty ones do not.
EMPTY = ["export @a", "@a export", "export @a()", "@a export @b()", "export default @a", "export default @a()", "@a", "@a()", "@a @b.c", "export @a.b @c",
         "declare @a", "export declare @a", "@a declare"]
REST = [";", " +\n", "\n+\n", " -", " 1 +\n", " typeof ", " x = ", " l:\n", " {\n", " f(\n", " 'y\n", ' "y\n', " a;\n", " ]\n", " ??\n", "\n;\n", "\n"]
# What the compiler takes for the mark of a module, and what it does not.
MODULES = ["export {};", "export * from 'm';", "export default 1;", "export = x;", "export const a = 1;", "export class C {}", "export type T = 1;",
           "export interface I {}", "export enum E {}", "export namespace N {}", "export declare const c: 1;", "declare export const c: 1;",
           "export import a = b.c;", "import a = b.c;", "import a = require('a');", "import 'm';", "import a from 'm';", "import type a from 'm';",
           "import.meta;", "import('m');", "export as namespace N;", "export default class {}", "export @d class C {}", "@d export class C {}",
           "export abstract class C {}", "export async function f() {}", "namespace N { export const a = 1 }", "declare module 'm' { export {} }",
           "{ export {} }", "export default @d class {}"]
STRAY = ["}", ")", "]", "},", "=>", "= 1", ": 1", "else a", "case 1:", "default: a", "catch {}", "finally {}", ", a", ". a", "?. a", "? a : b", "public y", "static z",
         "readonly if", "} f()\n)", "* a", "... a", "extends A", "| a", "!", "@"]


# Parentheses that can or cannot be the parameters of an arrow function, and what stands where its arrow is missing.
PARENTHESES = ["((a))", "(a)", "(a, (b))", "((a), b)", "((a) = 1)", "(a = 1)", "({ a: (b) })", "({ a })", "([(a)])", "([a])", "(({ a }))", "(a, b)", "()", "(this)",
               "([this])", "(a, )", "(...a)", "(a: T)", "(a?: T)", "(<T>a)", "(a.b)", "(a = await x)", "(a = [await /x/])", r"(a, b = await /\d/)", "(a = await /a,b/)",
               "({ await })", "(a = await !x)", "({ a: b.c })", "([a.b])", "({ a: a.b = 1 })", "({ [await /x/]: a })", "async (a)", "async ()", "<T>(a)"]
WITHOUT_ARROW = ["\n{}", " {}", "\n{ f(); }", ": number { return a }", ": T {}", ": { a: 1 } {}", ": T;", " /*\n*/ {}", "\n=> 1"]
AROUND = ["@", "x = @", "const y = @", "f(@)", "if (a) @", "return @", "class C { p = @ }", "throw @", "[@]", "{ @ }", "export default @"]
PREAMBLES = [("x.mts", "await f();\n"), ("x.cts", "await /x/;\n"), ("x.mts", "await /x/\n"), ("x.ts", "import q from 'q';\nawait (x);\n")]
# Regular expressions around and beyond the 1,000 characters at which an earlier version stopped to follow them.
LONG_PARTS = ["x", "a@b,", "a b ", "a;", "[)]", "(?:a|b)", "a.b.", "@", "{x}", r"\d", "a, ", "'", "x`"]
LONG_USES = ["(await @) static", "const r = await @;\nf(a b);", "await @;", "export @a +\nawait @", "await @", "f(await @) yield", "await @;\nawait f();\n}", "x = await @;\na.b\n{}"]
BLOCKS = ["class C { static { await @ } }", "class C { static async m() { await @ } }", "class C { m = async () => { await @ } }", "async function f() { await @ }",
          "async () => { await @ }", "const f = async () => { await @ }", "namespace N { await (x) }", "{ await @ }", "if (a) { await @ }", "try { await @ } catch {}",
          "switch (a) { default: await @ }", "f(async () => { await @ });", "class C { [await @] = 1 }", "@d(await @) class C {}"]
LEFTOVERS = ["private #x", "private y", "??= 1", "}", "=>", "default", "else a", "case 1:", r"st\u0061tic y", "public", "readonly y", ") f()", "* 2", ".a", "?.a", ": a", "in a",
             "extends A", "catch {}", "@", "export default", "#x", "} else {", "0x", "1e", "namespace 'm'", "enum E", "global a b"]
KEYWORDS = ("break case catch class const continue debugger default delete do else enum export extends false finally for function if import in instanceof new null "
            "return super switch this throw true try typeof var void while with").split()
PARAMETERS = ["function f(%s: T) {}", "function f(%s) {}", "function f(a, %s) {}", "function f(%s, b) {}", "class C { m(%s: T) {} }", "const g = (%s: T) => 1;", "async (%s) => 1",
              "export function thing(%s: void) {}", "function f(...%s) {}", "function f(%s() {}) {}"]
# Decorators and modifiers without their declaration.  The names, keywords and templates in a decorator still are tokens of the tree.
HEADS = ["@a", "@a()", "@a.if", "@a.new.b", "@(x).class", "@a({ if: 1 })", "@a(b.default)", "@a<b.c>()", "@a(this.case)", "@a(`t${b.in}`)", "@a?.while", "@(a ? b : c.do)", "@@a",
         "export @a", "export @a.if", "declare @a", "@a export", "export @a export", "@a static", "@a accessor", "@a declare", "@a abstract"]
FOLLOWERS = [" +\n", " new ", " instanceof ", "\n* ", " ~", " ...\n", " = ", "\n'y'\n", "\n'y\n", "\nfoo()\n", " \nusing\n", "\n- /*c*/ "]
# A statement that goes on for long behind its error, a file of which only the end tells what it is, and an error long before the end.
FILLER = "f(a);\n" * 150
OUTSIDE = ["%s", "async function g() { %s }", "class C { m() { %s } }", "{ %s }", "if (a) { %s }", "x = () => { %s };", "class C { static { %s } }", "f(function () { %s });"]
INSIDE = ["f(a) let;\n", "await f(); x = a b;\n", "await /x/; f(a) let;\n", "f(a);\n", "await /a@b/;\n", "a ? b;\n", "}\n", "const g = (a, b): number { return a };\n"]
LAST = ["await x;", "await x;\nexport {};", "await /x/;\nexport {};", "import 'm';\nawait (x);", "await x;\nf(a b);"]


# Regular expressions that are read as updates without an operand, statements, templates and types.
MISREAD = ["--", "++;", "----", "++--", "a--++", "--!a", "--<T>a", "++typeof a", "a----.x", "-- --b", "try", "import", "function", "f(a) b", "a ? b", "a.b c", "@", "@a() b",
           "a<T>@", "class", "{a:1} as", "=>", "a@b", "(a", "a)", "[a", "if (a)", "return", "a;b", "a, b"]
USES = ["await /@/;", "(await /@/)", "f(await /@/);", "[await /@/];", "x = await /@/g;", "{ await /@/ }", "if (await /@/) a;", "a[await /@/];", "return await /@/;", "l: await /@/",
        "do a; while (await /@/)", "switch (a) { case await /@/: b }"]


def arrows():
    """An arrow function without its arrow, and parentheses before a block."""
    for i, head in enumerate(PARENTHESES):
        for j, rest in enumerate(WITHOUT_ARROW):
            for k, around in enumerate(AROUND):
                if ("await /" in head or "await !" in head or "a.b" in head[1:] or "b.c" in head) and (":" in rest or "=>" in rest):
                    continue    # see "The differences that are left" in docs/conformance/README.md
                name, prefix = PREAMBLES[(i + j + k) % 4]
                yield name, prefix + around.replace("@", head + rest)
        for around in ("@", "x = @", "const y = @", "return @", "throw @", "{ @ }", "export default @"):
            if head.startswith("((") or "(b)" in head or head in {"(a.b)", "(<T>a)", "([this])"}:
                yield ("x.ts", "x.tsx", "x.d.ts")[i % 3 * (not head.startswith("(<"))], around.replace("@", head + "\n{}")    # without any await


def long():
    """The first pass over long regular expressions."""
    for i, part in enumerate(LONG_PARTS):
        for j, use in enumerate(LONG_USES):
            for k, size in enumerate((300, 998, 1001, 2500)):
                name = ("x.mts", "x.cts", "x.mts")[(i + j + k) % 3]
                yield name, use.replace("await @", f"await /{part * (size // len(part))}/")


def blocks():
    """What no statement starts with, behind a block that holds an await."""
    for i, block in enumerate(BLOCKS):
        for j, rest in enumerate(LEFTOVERS):
            for k, (body, gap, after) in enumerate((("/x/", "\n", ""), ("/x/", "\n", "\nawait (x);"), ("(x)", "\n", ""), ("/a.b/", " ", "\nf(a);"))):
                name, prefix = KINDS[(i + j + k) % 5]
                yield name, prefix + block.replace("await @", "await " + body) + gap + rest + after


def names():
    """Reserved words as the names of parameters."""
    for i, word in enumerate(KEYWORDS):
        for j, use in enumerate(PARAMETERS):
            for before in ("await f();\n", "await /x/;\n"):
                yield ("x.mts", "x.cts")[(i + j) % 2], before + use.replace("%s", word)


def empty():
    """Decorators, "export" and other modifiers before what is no declaration."""
    for i, head in enumerate(HEADS):
        for j, rest in enumerate(FOLLOWERS):
            for k, body in enumerate(("/x/g", "/a.b/", "f()")):
                name, prefix = KINDS[(i + j + k) % 4]
                yield name, f"{prefix}{head}{rest}await {body}" + ("", ";", "\n;\nf(a);")[(i + j) % 3]


def tails():
    """What a regular expression in which the first pass finds errors leaves behind it: a brace too many, or a block behind a parenthesis."""
    for i, body in enumerate(MISREAD):
        for j, use in enumerate(USES):
            for k, rest in enumerate(("\nstatic\n}", "\n(a)\n{}")):
                name, prefix = KINDS[(i + j + k) % 5]
                yield name, prefix + use.replace("@", body) + rest


def early():
    """Errors far from the end of their statement or of the file: they are found before the first pass has read the rest."""
    for i, outside in enumerate(OUTSIDE):
        for j, inside in enumerate(INSIDE):
            for k, last in enumerate(LAST):
                name = ("x.mts", "x.ts", "x.ts", "x.cts")[(i + j + k) % 4]
                before = ("", "await (x);\n", "await /x/\n")[(i + 2 * j + k) % 3]
                yield name, before + outside.replace("%s", inside + FILLER) + "\n" + last
                yield name, before + outside.replace("%s", FILLER + inside + FILLER) + "\n" + FILLER + last


def semicolon():
    """A missing semicolon after a statement with await, before every kind of word."""
    number = 0
    for i, before in enumerate(BEFORE):
        for j, word in enumerate(WORDS + TOKENS):
            for k, gap in enumerate((" ", " /*c*/ ", "\t", "/**/")):
                number += 1
                name, prefix = KINDS[(i + j + k) % 5]
                body = ("/x/", r"/\d/", "/a.b/", "/[a]/")[(i + 2 * j + k) % 4]
                yield name, prefix + before.replace("@", body) + gap + word + AFTER[(number + j) % 3]


def exports():
    """Which declarations make a file a module: the await after them is read again only then."""
    for i, head in enumerate(EMPTY):
        for j, rest in enumerate(REST):
            if head.endswith("export") and "{" in rest:
                continue    # a list of names that is not closed, another error
            for k, body in enumerate(("/x/", r"/\d+/", "/@/", "/}/")):
                name = ("x.ts", "x.tsx", "x.ts", "x.mts")[(i + j + k) % 4]
                yield name, f"{head}{rest}await {body}"
                yield name, f"const re = await {body};\n{head}{rest}z;"
    for i, statement in enumerate(MODULES):
        for name in ("x.ts", "x.tsx"):
            for body in ("await /x/;", r"await /\d/g;", "await (x)", "await [x];"):
                yield name, f"{statement}\n{body}"
                yield name, f"{body}\n{statement}"


def missing():
    """Trees with a declaration that is missing behind its decorators."""
    for i, head in enumerate(EMPTY):
        for j, rest in enumerate(REST):
            if head.endswith("export") and "{" in rest:
                continue
            for k, body in enumerate(("/x/", r"/\d/", "/@/", "/a.b/", "/}/")):
                name, prefix = KINDS[(i + j + k) % 4]
                yield name, f"{prefix}{head}{rest}await {body}" + ("", ";", "\n;\nf(a);", ") ;", "};")[(i + 2 * j + k) % 5]


def stray():
    """A token that starts no statement, after statements that are parsed again and after others."""
    lines = ["await f();", "async function g() {\n  await f();\n}", "await (x);", "await /x/;", "await (x);\nf();", "const r = await /a.b/;\ng()",
             "class C { static async m() { await f() } }", "await x\n", "if (a) { await -y }", "try { await [y] } catch {}", "f(await /x/);\nlet a;",
             "const o = { async m() { await 1 } };", "x = async () => { await f() };"]
    for i, line in enumerate(lines):
        for j, token in enumerate(STRAY):
            for k, gap in enumerate(("\n", " ")):
                for name, prefix in KINDS if k == 0 else KINDS[(i + j) % 5:][:1]:
                    yield name, prefix + line + gap + token
                yield KINDS[(i + j) % 4][0], KINDS[(i + j) % 4][1] + line + gap + token + "\nf(a);\nawait (x);"


def let():
    """let in every statement position, followed by another token on the same or the next line."""
    for embedded in EMB:
        for tail in TAIL:
            for gap in (" ", "\n", " /*c*/ ", "/*\n*/"):
                yield "x.ts", embedded.replace("@", "let" + gap + tail)


def literal():
    """A literal at the head of a parameter list, annotated or optional."""
    for i, head in enumerate(LITS):
        for j, mark in enumerate(MARKS):
            for k, context in enumerate(ARROW + OTHER):
                name = "x.tsx" if (i + j + k) % 7 == 0 and "<" not in mark else "x.ts"
                yield name, context.replace("@", head + mark)


GROUPS = {"access": access, "await": awaited, "replay": replay, "places": places, "let": let, "literal": literal,
          "semicolon": semicolon, "exports": exports, "missing": missing, "stray": stray, "arrows": arrows, "long": long,
          "blocks": blocks, "names": names, "empty": empty, "early": early, "tails": tails}


def oracle(cases):
    environment = dict(os.environ, NODE_PATH=str(HERE / "node_modules"))
    output = subprocess.run(["node", str(HERE / "ts_diag_oracle.cjs")], text=True, capture_output=True, check=True,
                            env=environment, input=json.dumps([{"name": n, "source": s} for n, s in cases])).stdout
    return [json.loads(line) for line in output.splitlines()]


def judge(name, source, reference):
    """("accept" | "reject", None) on agreement, otherwise ("differ", explanation); ("failed", None) without a reference."""
    if reference.get("failed"):
        return "failed", None    # the compiler or typescript-estree raises an exception on this file
    pipeline = TypeScriptPipeline(name)
    pipeline.ast_shape = "estree"
    try:
        tree = pipeline.parse(source)
    except SourceSyntaxError as error:
        actual = [error.code, error.offset, error.length or 0]
        if reference["diagnostics"] and actual == reference["diagnostics"][0]:
            return "reject", None
        return "differ", f"compiler {reference['diagnostics'][:1] or 'accepts'}, Orion {actual}"
    if reference["diagnostics"]:
        return "differ", f"compiler {reference['diagnostics'][:1]}, Orion accepts"
    expected = revive(reference["ast"])
    if name.endswith(".cts"):
        # typescript-estree calls a .cts file without imports a module; Orion does not.
        tree["sourceType"] = expected["sourceType"]
    table, found = LineTable(source), Diffs(5)
    expected_tokens, expected_comments = expected.pop("tokens", []), expected.pop("comments", [])
    tokens, comments = tree.pop("tokens", None) or [], tree.pop("comments", None) or []
    compare_tree(tree, expected, found, table)
    compare_flat("token", tokens, expected_tokens, found, table)
    compare_flat("comment", comments, expected_comments, found, table)
    if found.items:
        return "differ", f"tree {found.items[0]}"
    return "accept", None


def main(names):
    failed = 0
    if names == ["--print-known"]:
        for number, ((name, source), reference) in enumerate(zip(cases := list(places()), oracle(cases), strict=True)):
            verdict, why = judge(name, source, reference)
            if verdict == "differ":
                body, place = divmod(number, len(MORE_PLACES))
                print(f"    ({(REGEXPS + MORE_REGEXPS)[body]!r}, {MORE_PLACES[place]!r},\n     {why!r}),")
        return 0
    for group in names or GROUPS:
        cases = list(GROUPS[group]())
        counts = collections.Counter()
        known = known_places() if group == "places" else {}
        for number, ((name, source), reference) in enumerate(zip(cases, oracle(cases), strict=True)):
            verdict, why = judge(name, source, reference)
            if number in known:
                # A recorded difference that has gone must leave the list too.
                if verdict != "differ":
                    verdict, why = "differ", "agrees now, remove it from KNOWN"
                elif why == known[number]:
                    verdict = "known"
                else:
                    why = f"differs in another way than recorded: {why}; recorded: {known[number]}"
            counts[verdict] += 1
            if verdict == "differ" and counts["differ"] <= 10:
                print(name, repr(source), why)
        print(f"{group}: {len(cases)} cases, {counts['accept']} matching trees, "
              f"{counts['reject']} matching first diagnostics, {counts['differ']} differences"
              + (f", {counts['failed']} without a reference" if counts["failed"] else "")
              + (f", {counts['known']} recorded differences" if counts["known"] else ""))
        failed += counts["differ"]
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
