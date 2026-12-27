"""Variants around four TypeScript diagnostics, compared with TypeScript 5.9.3.

For every input: acceptance, the first syntax diagnostic (code, offset, length) and,
for accepted files, the whole typescript-estree tree with its tokens and comments.

Usage: python tools/conformance/check_ts_diag_variants.py [access await replay places let literal]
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
# Differences of the group "places" that are left (see "残る差" in docs/conformance/README.md): (regular expression, place).
KNOWN = [
    ('/[/]/', '`a${`b${await RE}`}c`'),
    ('/(?<n>x)/', '@d(await RE) class C{}'),
    ('/a,b/', 'class K{ m(a = await RE){} }'),
    ('/a`b/', '@d(await RE) class C{}'),
    (r"/[\]]/", 'const l = [await RE, 1]'),
    (r"/\)/", 'class C{ @d(await RE) m(){} }'),
    (r"/\}/", 'class K extends f(await RE) {}'),
    (r"/\}/", '`${f(await RE)}`'),
    (r"/\s*=\s*/", '`${{a: await RE}.a}`'),
    (r"/\s*=\s*/", 'const o = {[await RE]: 1, j: 2}'),
    (r"/\bfoo\b/", 'await RE, await RE'),
    ('/[)]/', 'class K{ static [f(await RE)] = 1 }'),
    ('/a#b/', 'const t = `${await RE}` + `u`'),
    ('/.+?/g', 'do await RE; while (a)'),
    (r"/a\*b/", 'const o = {[await RE]: 1, j: 2}'),
    (r"/(\d)/", 'class C{ @d(await RE) m(){} }'),
    ('/a)/', 'class K{ m(a = await RE){} }'),
    ('/a}/', 'class K extends f(await RE) {}'),
    ('/(a/', 'class K extends f(await RE) {}'),
    ('/@/', 'await RE.test(s) && g()'),
    ('/@/', '@d(await RE) class C{}'),
    ('/a@b.c+/', '@d(await RE) class C{}'),
    ('/`/', '@d(await RE) class C{}'),
    ("/'/", '@d(await RE) class C{}'),
    ('/"/', '@d(await RE) class C{}'),
    ('/;/', 'class K extends f(await RE) {}'),
    ('/a=>b/', 'const c = a ? await RE : b'),
    ('/<a b>/', 'namespace N{ await RE }'),]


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
    """The cases of places() whose difference is recorded, by their number."""
    bodies = REGEXPS + MORE_REGEXPS
    return {bodies.index(body) * len(MORE_PLACES) + MORE_PLACES.index(place) for body, place in KNOWN}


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


GROUPS = {"access": access, "await": awaited, "replay": replay, "places": places, "let": let, "literal": literal}


def oracle(cases):
    environment = dict(os.environ, NODE_PATH=str(HERE / "node_modules"))
    output = subprocess.run(["node", str(HERE / "ts_diag_oracle.cjs")], text=True, capture_output=True, check=True,
                            env=environment, input=json.dumps([{"name": n, "source": s} for n, s in cases])).stdout
    return [json.loads(line) for line in output.splitlines()]


def judge(name, source, reference):
    """("accept" | "reject", None) on agreement, otherwise ("differ", explanation)."""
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
    for group in names or GROUPS:
        cases = list(GROUPS[group]())
        counts = collections.Counter()
        known = known_places() if group == "places" else ()
        for number, ((name, source), reference) in enumerate(zip(cases, oracle(cases), strict=True)):
            verdict, why = judge(name, source, reference)
            if number in known:
                # A recorded difference that has gone must leave the list too.
                verdict, why = ("known", None) if verdict == "differ" else ("differ", "agrees now, remove it from KNOWN")
            counts[verdict] += 1
            if verdict == "differ" and counts["differ"] <= 10:
                print(name, repr(source), why)
        print(f"{group}: {len(cases)} cases, {counts['accept']} matching trees, "
              f"{counts['reject']} matching first diagnostics, {counts['differ']} differences"
              + (f", {counts['known']} recorded differences" if counts["known"] else ""))
        failed += counts["differ"]
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
