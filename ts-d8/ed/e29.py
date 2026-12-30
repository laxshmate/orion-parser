from lib import F
import re
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_diag_variants.py"); r=f.r
s=f.s
i=s.index("KNOWN = {\n"); j=s.index("\n}\n",i)
body=s[i:j]
entries=re.findall(r"    (?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"):\n        .*,\n",body+"\n")
assert len(entries)==9,len(entries)
gone=("abstract class C {","type G =","let x: import(")
keep=[e for e in entries if not e.strip().lstrip("'\"").startswith(gone)]
assert len(keep)==4
f.s=s[:i]+"KNOWN = {\n"+"".join(keep).rstrip("\n")+s[j:]
r('''GROUPS = {"access": access,''','''def bases():
    """Type arguments behind the expression of a base: they belong to the clause or to the expression, depending on what follows."""
    expressions = ("a", "a.b", "a?.b", "a?.[b]", "a?.()", "a?.b.c", "a!", "new a", "new a.b", "new a()", "new (a)", "new new a", "(a)", "((a?.b))", "f()", "f`x`", "a<T>()", "a?.<T>()",
                   "class {}", "super.a", "this", "1", "import.meta")
    clauses = ("class C extends @ {}", "class C extends @ implements a {}", "x = class extends @ {};", "export default class extends @ {}", "class C implements @ {}",
               "class C implements a, @ {}", "interface I extends @ {}", "interface I extends @, a {}", "interface I extends a<T>, @ { b: c }", "abstract class C<T> extends @ { d; }")
    for i, expression in enumerate(expressions):
        for j, clause in enumerate(clauses):
            for k, arguments in enumerate(("<T>", "<T<U>>", "<>", "<T, U[]>", "\\n<T>", "/**/<T>", "<{ a: 1 }>", "<T,>")):
                yield ("x.ts", "x.mts", "x.tsx", "x.d.ts", "x.cts")[(i + j + k) % 5], clause.replace("@", expression + arguments) + ("", "\\nexport {};", "\\nawait 0;\\nexport {};")[(i + k) % 3]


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
              "interface I { @: T; readonly @?: T }", "x = { @, @: 1, @() {} };", "(@) => 1;", "@ => 1;", "async @ => 1;", "@: a;", "a.@;", "a?.@;", "@ = 1;", "@\\na;", "a as @;", "@@ class C {}", "f<@>(a);")
    for i, word in enumerate(words):
        for j, place in enumerate(places):
            at = (i + j) % len(word)
            escape = (f"\\\\u{ord(word[at]):04x}", f"\\\\u{{{ord(word[at]):x}}}")[(i + j // 2) % 2]
            source = place.replace("@@", "\\0").replace("@", word[:at] + escape + word[at + 1:]).replace("\\0", "@" + word)
            for k, behind in enumerate(("", "\\nexport {};", "\\nawait 0;\\nexport {};")):
                yield ("x.ts", "x.mts", "x.cts", "x.d.ts")[(i + j + k) % 4], source + behind


def bounds():
    """Whether "extends" behind an inferred type starts its bound or a conditional type around it."""
    places = ("type T = @;", "type T = (@);", "type T = a<@>;", "type T = [@];", "type T = a extends @ ? 1 : 2;", "type T = a extends (@) ? 1 : 2;", "type T = a extends [@] ? 1 : 2;",
              "type T = a extends b<@> ? 1 : 2;", "type T = a extends { b: @ } ? 1 : 2;", "type T = a extends (b: @) => c ? 1 : 2;", "type T = a extends () => @ ? 1 : 2;", "type T = keyof @;",
              "type T = @ | a;", "type T = (@)[];", "let a: @ = 1;", "x = a as @;", "f<@>(a);", "function f(a: @): @ {}", "type T = `${@}`;", "x = (a: @) => 1;")
    types = ("infer U extends b", "infer U extends b ? c : d", "infer U extends b extends c ? d : e", "infer U extends infer V extends b", "infer U extends infer V extends b ? c : d", "infer U",
             "infer U extends (b ? c)", "infer U extends b[]", "infer U extends b | c ? d : e", "infer U[] extends b ? c : d", "infer U extends (infer V extends b) ? c : d", "infer U\\nextends b ? c : d",
             "infer U extends b\\n? c : d", "infer U extends () => b ? c : d", "infer U extends b ? infer V extends c ? d : e : f")
    for i, place in enumerate(places):
        for j, inferred in enumerate(types):
            yield ("x.ts", "x.mts", "x.d.ts")[(i + j) % 3], place.replace("@", inferred)


def shapes():
    """Accepted code whose tree or acceptance the grammar once decided on its own, in every kind of file and with an await behind it."""
    for source in SHAPES:
        for name in ("x.tsx",) if "<a/>" in source else ("x.ts", "x.mts", "x.cts", "x.d.ts"):
            for behind in ("", "\\nexport {};", "\\nawait 0;\\nexport {};", "\\nawait /x/;"):
                yield name, source + behind


GROUPS = {"bases": bases, "index": index, "spelled": spelled, "bounds": bounds, "shapes": shapes, "access": access,''')
r('''def access():
''','''SHAPES = [
    "class C extends 1 implements a {}", "class C extends 's' implements a {}", "class C extends 1n implements a {}", "class C { static { declare await async [a] } }", "return\\n@d class A {}",
    "return @d class A {}", "a\\n@d class A {}", "class C { static { 's' } }", "class C { static { 's'; a } }", "class C { static { a; 's' } }", "class C { [<a/>] }", "class C { [<a/>] = 1 }", "type T = import(1);",
    "type T = import(-1);", "type T = import(`t`);", "type T = import(`t${a}`);", "type T = import(true);", "type T = import(null);", "type T = import(if);", "import type yield = require('m');",
    "const { ...a = 1 } = b;", "({ ...a = 1 }) => 1;", "({ ...a = 1 } = b);", "class C { async a }", "class C { async a = 1 }", "class C { async accessor a }", "class C { async async a = 1 }",
    "class C { static async async a() {} }", "x = { async a = 1 };", "x = { export a = 1, b = 2 };", "interface I { public a(); private b: c }", "interface I { public private a() }", "type T = { public protected [a] };",
    "interface I extends (a)<T>, ((b)), (c) {}", "class C implements (a)<T> {}", "type T<in/**/a, out /**/ b, const/**/c> = 1;", "class C { constructor(public/**/readonly/**/a) {} }", "class C { declare! a }",
    "class C { declare\\n? [a] }", "declare a; declare b", "export as\\nnamespace a;", "type T = abstract\\nnew () => a;", "type T = (((((a)))));", "let a: b.new\\n<T>c", "import { type as as as, type as as a } from 'm';",
    "export { a as '\\\\ud800' };", "class C { get\\n*a() {} }", "class C { a\\nset\\n*b() {} }", "a ? (b): c => d : e;", "a ? (b) : c => d;", "a ? (b) : (c) => d;", "async <T>(a = async <T>(b = c));",
    "type T = ({ a = <b>(c) }) => d;", "type T = ({ [<({ [<(1)>1]: a })>1]: a }) => b;", "type T = ({ [<({ [<(1)>1]: a })>1]: a });"]


def access():
''')
f.w()
