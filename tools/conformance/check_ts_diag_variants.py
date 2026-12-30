"""Variants around the TypeScript diagnostics that were once wrong, compared with TypeScript 5.9.3.

For every input: acceptance, the first syntax diagnostic (code, offset, length) and,
for accepted files, the whole typescript-estree tree with its tokens and comments.

Usage: python tools/conformance/check_ts_diag_variants.py [access await replay places let literal semicolon exports missing stray
                                                          arrows long blocks names empty early tails broken cut escapes parameters]
       python tools/conformance/check_ts_diag_variants.py --print-known   (the entries of KNOWN for the current differences)
(run ``npm ci`` in tools/conformance first).
"""
import collections
import json
import os
import re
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
# The differences that are left, by the source: they are counted, and anything else than what is recorded here is an error.
KNOWN = {
    "import 'm';\nx = <A.B c='d' {...e} f={g} h:i>j{k}<l /></A.\nexport const q = await /x/;":
        'compiler accepts, Orion [None, 57, 0]',
    "import 'm';\nconst g = <T,\nexport const q = await /x/;":
        'tree {\'kind\': \'range\', \'type\': \'TSTypeParameterDeclaration\', \'key\': \'range\', \'path\': \'body[1].declarations[0].init.typeParameters\', \'orion\': \'"[22, 25]\\\'<T,\\\'"\', \'oracle\': \'"[22, 32]\\\'<T,\\\\\\\\nexport\\\'"\'}',
    "import 'm';\nconst g = <T, export const q = await /x/;":
        'tree {\'kind\': \'range\', \'type\': \'TSTypeParameterDeclaration\', \'key\': \'range\', \'path\': \'body[1].declarations[0].init.typeParameters\', \'orion\': \'"[22, 25]\\\'<T,\\\'"\', \'oracle\': \'"[22, 32]\\\'<T, export\\\'"\'}',
}


ORDINARY = [
    "const f = async <T extends A = B>(a: T, { b, c: [d] = [] }: O, ...e: T[]): Promise<void> => { return a };", "class C<T> extends D<T>.E implements I, J<T> { }",
    "class C { static #a = 1; get b(): T { return 1 } set b(v) { } static { f() } [k]?: string; constructor(private a?: T) { super() } }",
    "abstract class C { declare readonly a: number; abstract m<T>(this: C, a?: T): asserts a is T; async *g() { yield* a } }",
    "interface I<T> extends A<T>, B { (a: T): void; new (a: T): I<T>; [k: string]: T; m?(): this is T; readonly p: T | null }",
    "type M<T> = { readonly [K in keyof T as `x${K}`]?: T[K] extends infer U extends string ? U : never };", "type F = abstract new (...a: [x: A, y?: B, ...C[]]) => typeof a.b<T>;",
    "type G = (a: A, b?: B) => a is C | (() => void)[] & unique symbol;", "type J = ?A | !B | *;", "let x: import('m', { with: { type: 'json' } }).A<B>[] = y!;",
    "enum E { A = 1, 'b' = A << 2, [`c`], d }", "declare module 'm' { export = x; export function f(): void }", "namespace A.B.C { export import a = b.c }", "declare global { var a: T }",
    "import type A, { type B as C, default as D } from 'm' with { type: 'json' };", "import * as n from 'm'; import a = require('m'); export * as o from 'm';", "export { a as b, type c, 'd' as e } from 'm'; export default class { }",
    "for (const [a, b] of c) if (a) continue; else break;", "for (let i = 0, j; i < 1; i++, j--) { } for (var k in o) ;", "l: while (a) do { b() } while (c); switch (a) { case 1: b; default: c }",
    "try { a() } catch ({ b }) { throw c } finally { d }", "a ? (b, c) => d : e?.[f]?.(g)?.h ?? i || j && k;", "x = a < b > (c) ** -d, y = <T>z as U satisfies V, w = a<b>`t${c}`;", "new A<T>(...b, c).d; delete a.b, void 0, typeof c;",
    "({ a, b: 1, [c]: 2, get d() { return 1 }, async *e() { }, ...f, 'g': 3, h = 4 } = i);", "function* f<const T>(this: A, @d() a = 1, { b }: { b: T }) { yield a; return }",
    "@a.b(c) @d export default abstract class A { @e f = 1; @g() h() { } }", "x = `a${b}c${`d${e}`}f` + /[/]g/i.test(h) + a.#b;", "using a = b; var c = 0x1F + 1_000n + .5e-3;", "if (a) { b } else if (c) { d }\nlet e",
    "x = <A.B c='d' {...e} f={g} h:i>j{k}<l /></A.B>;", "x = <><a b=\"c\">{...d}</a>{/* e */}</>;", "const g = <T,>(a: T) => <b c={<d />}>{a}</b>;", "async () => { for await (const a of b) { await using c = d; } };", "type A = { a: 1, b?(): 2; get c(): 3; -readonly [k in K]-?: 4 };",
    "export as namespace a; import type { type as b, type c as d } from 'm';", "class A extends new B<T> { [public out]: T; static { declare; } }", "type A = { +readonly [K in B as C]: asserts };",
    "function f(static: A): asserts static is B { await using a = b; }", "import type a = require('m'); import defer * as b from 'm';"]
SHORT = [
    "if (a) b; else c;", "do a; while (b);", "do { a } while (b)", "while (a) b;", "with (a) b;", "for (a in b) c;", "for (;;) d;", "return a, b;", "throw a;", "break a;",
    "a: b: c;", "x = function* f(a = 1) { b };", "x = async (a) => a;", "let x = 1, { y, z: [w] } = 2;", "export const e = 1;", "export default a;", "export = a;",
    "var a: T<U>[] = b;", "type A = [a: B, c?];", "class A extends B { constructor() { super.a(1); } }", "`a${b}c`;", "a?.b![c]++;", "-a ** 'b'.c;", "debugger;",
    "enum A { B = 1 }", "import 'a' with { b: 'c' };", "new A;", "delete a[b];", "@a.b(c) class D { @e f; }", "0x1F + 1e+5 + 'a';"]
PIECES = re.compile(r"\s+|//[^\n]*|/\*.*?\*/|'[^']*'|\"[^\"]*\"|[\w$#]+|=>|\?\.|\.\.\.|</|/>|\*\*|<<|\?\?|\|\||&&|\+\+|--|.", re.S)
WRONG = ["(", ")", "[", "]", "{", "}", "<", ">", ",", ";", ":", ".", "?", "=", "=>", "!", "@", "#", "`", "${", "'", "/", "*", "...", "1", "'s'", "x", "\n", "\\", "class", "function", "in", "of",
         "as", "is", "enum", "export", "import", "default", "static", "readonly", "async", "await", "yield", "extends", "type", "const", "let", "this", "new", "if", "else", "case", "return", "void", "</", "/>", "//"]


SHAPES = [
    "class C extends 1 implements a {}", "class C extends 's' implements a {}", "class C extends 1n implements a {}", "class C { static { declare await async [a] } }", "return\n@d class A {}",
    "return @d class A {}", "a\n@d class A {}", "class C { static { 's' } }", "class C { static { 's'; a } }", "class C { static { a; 's' } }", "class C { [<a/>] }", "class C { [<a/>] = 1 }", "type T = import(1);",
    "type T = import(-1);", "type T = import(`t`);", "type T = import(`t${a}`);", "type T = import(true);", "type T = import(null);", "type T = import(if);", "import type yield = require('m');",
    "const { ...a = 1 } = b;", "({ ...a = 1 }) => 1;", "({ ...a = 1 } = b);", "class C { async a }", "class C { async a = 1 }", "class C { async accessor a }", "class C { async async a = 1 }",
    "class C { static async async a() {} }", "x = { async a = 1 };", "x = { export a = 1, b = 2 };", "interface I { public a(); private b: c }", "interface I { public private a() }", "type T = { public protected [a] };",
    "interface I extends (a)<T>, ((b)), (c) {}", "class C implements (a)<T> {}", "type T<in/**/a, out /**/ b, const/**/c> = 1;", "class C { constructor(public/**/readonly/**/a) {} }", "class C { declare! a }",
    "class C { declare\n? [a] }", "declare a; declare b", "export as const a = { b: await /x/ };", "a?.\n<T>();", "a?.b\n<T>`x`;", "type T = import(?);", "a?.b`x`.c;", "a?.b`x`!;", "a?.b`x``y`();", "a?.b`x`?.c;", "a?.b!!;", "a?.b!!.c;", "(a?.b!)`x`!.c;",
    "(a?.b)`x`.c;", "a?.b/*)*/!;", "a?.`x`.b;", "export as\nnamespace a;", "type T = abstract\nnew () => a;", "type T = (((((a)))));", "let a: b.new\n<T>c", "import { type as as as, type as as a } from 'm';",
    "export { a as '\\ud800' };", "class C { get\n*a() {} }", "class C { a\nset\n*b() {} }", "a ? (b): c => d : e;", "a ? (b) : c => d;", "a ? (b) : (c) => d;", "async <T>(a = async <T>(b = c));",
    "type T = ({ a = <b>(c) }) => d;", "type T = ({ [<({ [<(1)>1]: a })>1]: a }) => b;", "type T = ({ [<({ [<(1)>1]: a })>1]: a });"]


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


def broken():
    """Ordinary code of every kind with one token missing, doubled, or replaced, mostly without any await."""
    for i, code in enumerate(ORDINARY):
        tokens = PIECES.findall(code)
        for j, token in enumerate(tokens):
            if token.isspace():
                continue
            changes = ["", token + " " + token] + [WRONG[(i * 7 + j * 5 + k * 11) % len(WRONG)] for k in range(4)]
            for k, change in enumerate(changes):
                name = ("x.tsx" if "</" in code or "/>" in code else ("x.ts", "x.mts", "x.cts", "x.tsx", "x.d.ts")[(i + j + k) % 5])
                yield name, "".join(tokens[:j]) + " " + change + " " + "".join(tokens[j + 1:]) + "\nf(a);"


def cut():
    """Statements that end behind one of their tokens, before one that is read again: what they lack is reported behind them, and lost."""
    seen = set()
    for code in ORDINARY + SHORT:
        tokens = PIECES.findall(code)
        jsx = "</" in code or "/>" in code
        for i in range(1, len(tokens)):
            for rest in ("\nawait /x/;", "\nexport const q = await /x/;", " export const q = await /x/;", "\n@z + await /x/;"):
                case = "x.tsx" if jsx else "x.mts", "import 'm';\n" * jsx + "".join(tokens[:i]) + rest
                if not tokens[i - 1].isspace() and case not in seen:
                    seen.add(case)
                    yield case


def parameters():
    """Decorators of parameters.  The compiler takes over parameters from the first reading, where "await" in them can be a name."""
    functions = ("class C { m(@) {} }", "class C { async m(@) {} }", "class C { *m(@) {} }", "class C { async *m(@) {} }", "class C { constructor(@) {} }", "class C { set a(@) {} }",
                 "class C { async m(@); }", "export class C { async m(@) {} }", "({ async m(@) {} });", "({ *m(@) {} });", "({ m(@) {} });", "function f(@) {}",
                 "async function f(@) {}", "export default async function (@) {}", "async (@) => 1;", "(@) => 1;", "async function g() { class C { m(@) {} } }")
    inner = ("await", "await 1", "await /x/", "await /x", "await => 1", "{await}", "a, await", "() => await", "class { async m(@e(await) y) {} }")
    behind = ("x", "x: T", "x = 1", "{a}")
    for function in functions:
        for argument in inner:
            for name in behind:
                for before, after in (("", ""), ("export {};\n", "\nawait /x/;")):
                    yield "x.mts", before + function.replace("@", f"@d({argument}) {name}", 1) + after


def escapes():
    """Words with one and with two escapes: a keyword stays one, but between two escapes the compiler forgets a part of the word."""
    words = ("await", "abstract", "class", "const", "declare", "export", "false", "function", "global", "import", "infer", "let", "module", "new", "null", "number",
             "of", "readonly", "static", "this", "type", "typeof", "undefined", "using", "yield", "name")
    forms = ("@ x = 1;", "x.@;", "class C { @ a }", "class C { @() {} }", "type X = @;", "type X = (@: T) => R;", "type X = @();", "interface I { @ a: b }", "@ C {}",
             "({ @ });", "({ @: 1 });", "(@) => 1;", "let @ = 1;", "import { @ } from 'm';", "export { @ };", "@: a;", "x = @ + 1;", "for (const a @ b);",
             "function f(@ a) {}", "async function f() { @ a }", "function* g() { @ a }", "f<@>(x);", "f<@.X>(x);", "@ function f() {}", "@\na;", "a\n@\nb;")
    for word in words:
        last, one, two = word[-1], word[:-1], word[:1]
        for spelling in (f"{one}\\u{ord(last):04x}", f"{one}\\u{{{ord(last):x}}}", f"{two}\\u{{{ord(word[1]):x}}}{word[2:-1]}\\u{{{ord(last):x}}}"):
            for form in forms:
                yield "x.ts", form.replace("@", spelling)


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


def bases():
    """Type arguments behind the expression of a base: they belong to the clause or to the expression, depending on what follows."""
    expressions = ("a", "a.b", "a?.b", "a?.[b]", "a?.()", "a?.b.c", "a!", "new a", "new a.b", "new a()", "new (a)", "new new a", "(a)", "((a?.b))", "f()", "f`x`", "a<T>()", "a?.<T>()",
                   "class {}", "super.a", "this", "1", "import.meta")
    clauses = ("class C extends @ {}", "class C extends @ implements a {}", "x = class extends @ {};", "export default class extends @ {}", "class C implements @ {}",
               "class C implements a, @ {}", "interface I extends @ {}", "interface I extends @, a {}", "interface I extends a<T>, @ { b: c }", "abstract class C<T> extends @ { d; }")
    for i, expression in enumerate(expressions):
        for j, clause in enumerate(clauses):
            for k, arguments in enumerate(("<T>", "<T<U>>", "<>", "<T, U[]>", "\n<T>", "/**/<T>", "<{ a: 1 }>", "<T,>")):
                yield ("x.ts", "x.mts", "x.tsx", "x.d.ts", "x.cts")[(i + j + k) % 5], clause.replace("@", expression + arguments) + ("", "\nexport {};", "\nawait 0;\nexport {};")[(i + k) % 3]


def index():
    """One or two words in brackets: the parameter of an index signature with a modifier, or a computed name."""
    words = ("a", "abstract", "accessor", "async", "const", "declare", "export", "in", "out", "override", "private", "protected", "public", "readonly", "static", "await", "yield")
    places = ("class C { [@] }", "class C { [@]: T }", "class C { static [@: string]: T }", "interface I { [@]: T }", "interface I { readonly [@: string]: T }", "type T = { [@]; }",
              "type T = { [@ in a]: b }", "class C { constructor(@) {} }", "class C { constructor(@ = 1) {} }", "type T<@> = 1;")
    for i, one in enumerate(words):
        for j, two in enumerate(("",) + words):
            for k, place in enumerate(places):
                yield ("x.ts", "x.mts", "x.d.ts")[(i + j + k) % 3], place.replace("@", f"{one} {two}".strip())


def spelled():
    """Names that are words of the language in other places, with an escape in them, in every place of a name."""
    words = ("abstract", "as", "asserts", "async", "await", "declare", "defer", "from", "get", "global", "implements", "interface", "is", "let", "module", "namespace", "of", "out", "package",
             "public", "readonly", "require", "satisfies", "static", "type", "using", "yield")
    places = ("let @ = 1;", "function @() {}", "class @ {}", "interface @ {}", "type @ = 1;", "enum @ { @ }", "namespace @ {}", "declare module @.@ {}", "import @ from 'm';", "import type @ from 'm';",
              "import type @ = require('m');", "import { @, a as @ } from 'm';", "import { type @ } from 'm';", "import { type @ as @ } from 'm';", "import * as @ from 'm';", "import @ = a.@;", "export { a as @ };",
              "export type @ = {};", "export interface @ {}", "export default interface @ {}", "export as namespace @;", "export type { @ as default };", "type T = @<@>;", "type T<@> = 1;",
              "type T = { [@ in a]: b };", "type T = { [@: string]: b };", "type T = (@: a) => @;", "type T = a extends infer @ ? @ : b;", "function f(@): @ is T {}", "function f(@): asserts @ {}",
              "function f(@): asserts @ is T {}", "type T = [@: a, @?: b];", "class C { @; static @ = 1; @() {} }", "class C { get @() { return 1 } }", "class C { static { @; } }", "class C { [@] }",
              "interface I { @: T; readonly @?: T }", "x = { @, @: 1, @() {} };", "(@) => 1;", "@ => 1;", "async @ => 1;", "@: a;", "a.@;", "a?.@;", "@ = 1;", "@\na;", "a as @;", "@@ class C {}", "f<@>(a);")
    for i, word in enumerate(words):
        for j, place in enumerate(places):
            at = (i + j) % len(word)
            escape = (f"\\u{ord(word[at]):04x}", f"\\u{{{ord(word[at]):x}}}")[(i + j // 2) % 2]
            source = place.replace("@@", "\0").replace("@", word[:at] + escape + word[at + 1:]).replace("\0", "@" + word)
            for k, behind in enumerate(("", "\nexport {};", "\nawait 0;\nexport {};")):
                yield ("x.ts", "x.mts", "x.cts", "x.d.ts")[(i + j + k) % 4], source + behind


def bounds():
    """Whether "extends" behind an inferred type starts its bound or a conditional type around it."""
    places = ("type T = @;", "type T = (@);", "type T = a<@>;", "type T = [@];", "type T = a extends @ ? 1 : 2;", "type T = a extends (@) ? 1 : 2;", "type T = a extends [@] ? 1 : 2;",
              "type T = a extends b<@> ? 1 : 2;", "type T = a extends { b: @ } ? 1 : 2;", "type T = a extends (b: @) => c ? 1 : 2;", "type T = a extends () => @ ? 1 : 2;", "type T = keyof @;",
              "type T = @ | a;", "type T = (@)[];", "let a: @ = 1;", "x = a as @;", "f<@>(a);", "function f(a: @): @ {}", "type T = `${@}`;", "x = (a: @) => 1;")
    types = ("infer U extends b", "infer U extends b ? c : d", "infer U extends b extends c ? d : e", "infer U extends infer V extends b", "infer U extends infer V extends b ? c : d", "infer U",
             "infer U extends (b ? c)", "infer U extends b[]", "infer U extends b | c ? d : e", "infer U[] extends b ? c : d", "infer U extends (infer V extends b) ? c : d", "infer U\nextends b ? c : d",
             "infer U extends b\n? c : d", "infer U extends () => b ? c : d", "infer U extends b ? infer V extends c ? d : e : f")
    for i, place in enumerate(places):
        for j, inferred in enumerate(types):
            yield ("x.ts", "x.mts", "x.d.ts")[(i + j) % 3], place.replace("@", inferred)


def shapes():
    """Accepted code whose tree or acceptance the grammar once decided on its own, in every kind of file and with an await behind it."""
    for source in SHAPES:
        for name in ("x.tsx",) if "<a/>" in source else ("x.ts", "x.mts", "x.cts", "x.d.ts"):
            for behind in ("", "\nexport {};", "\nawait 0;\nexport {};", "\nawait /x/;"):
                yield name, source + behind


GROUPS = {"bases": bases, "index": index, "spelled": spelled, "bounds": bounds, "shapes": shapes, "access": access, "await": awaited, "replay": replay, "places": places, "let": let, "literal": literal,
          "semicolon": semicolon, "exports": exports, "missing": missing, "stray": stray, "arrows": arrows, "long": long,
          "blocks": blocks, "names": names, "empty": empty, "early": early, "tails": tails, "broken": broken, "cut": cut, "escapes": escapes, "parameters": parameters}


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
    printing = names[:1] == ["--print-known"]
    for group in names[printing:] or GROUPS:
        cases = list(GROUPS[group]())
        counts = collections.Counter()
        for (name, source), reference in zip(cases, oracle(cases), strict=True):
            verdict, why = judge(name, source, reference)
            if printing:
                if verdict == "differ":
                    print(f"    {source!r}:\n        {why!r},")
                continue
            if source in KNOWN:
                # A recorded difference that has gone must leave the list too.
                if verdict != "differ":
                    verdict, why = "differ", "agrees now, remove it from KNOWN"
                elif why == KNOWN[source]:
                    verdict = "known"
                else:
                    why = f"differs in another way than recorded: {why}; recorded: {KNOWN[source]}"
            counts[verdict] += 1
            if verdict == "differ" and counts["differ"] <= 10:
                print(name, repr(source), why)
        if printing:
            continue
        print(f"{group}: {len(cases)} cases, {counts['accept']} matching trees, "
              f"{counts['reject']} matching first diagnostics, {counts['differ']} differences"
              + (f", {counts['failed']} without a reference" if counts["failed"] else "")
              + (f", {counts['known']} recorded differences" if counts["known"] else ""))
        failed += counts["differ"]
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
