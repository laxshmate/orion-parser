"""Diagnostics and trees around four syntax shapes; every expectation was read from TypeScript 5.9.3.

tools/conformance/check_ts_diag_variants.py compares the full variant matrices.
"""
import pytest

from orionparser.languages.javascript.pipeline import SourceSyntaxError
from orionparser.languages.typescript.pipeline import TypeScriptPipeline

# (file name, source, first diagnostic [code, offset, length] or the top-level statement types)
CASES = [
    ('x.ts', 'obj?. #x in obj;', [18030, 5, 3]),
    ('x.ts', 'obj?./*c*/#x;', [18030, 5, 7]),
    ('x.ts', 'a?.b.\n#x;', [18030, 5, 3]),
    ('x.ts', 'obj?.\n#x in o;', [1003, 5, 0]),
    ('x.ts', 'class C{#x;m(){this./*c*/#x; return this?.a;}}', ['ClassDeclaration']),
    ('x.mts', 'await /a\\/b/; namespace N{const n=await;}', [1109, 39, 1]),
    ('x.ts', 'export {}; await /a\\.b/; namespace N{const n=await;}', [1109, 50, 1]),
    ('x.cts', 'await /\\d/; namespace N{const n=await;}', [1109, 37, 1]),
    ('x.mts', 'await /a[/]b/; namespace N{const n=await;}', ['ExpressionStatement', 'TSModuleDeclaration']),
    ('x.mts', 'await /^a$/; namespace N{const n=await;}', ['ExpressionStatement', 'TSModuleDeclaration']),
    ('x.mts', 'await /x/; namespace N{const n=await;}', ['ExpressionStatement', 'TSModuleDeclaration']),
    ('x.ts', 'await /a{2}/; namespace N{const n=await;}', [1005, 8, 1]),
    ('x.mts', "await /\\w'#'/y; namespace N{await(v)}", ['ExpressionStatement', 'TSModuleDeclaration', 'TSModuleDeclaration']),
    ('x.mts', 'await /1ba/; interface I extends await{}', [1109, 33, 5]),
    ('x.mts', 'await /")/m;\nnamespace N{await(v)}', [1002, 12, 0]),
    ('x.mts', 'await /)/s;\nawait y; namespace N{const n=await;}', [1109, 46, 1]),
    ('x.ts', 'if (ok) let #x;', [1440, 8, 3]),
    ('x.ts', 'label: let #x;', [1440, 7, 3]),
    ('x.ts', 'if (ok) let\n#x;', ['IfStatement', 'ExpressionStatement']),
    ('x.ts', 'while(a) let\n#x;', ['WhileStatement', 'ExpressionStatement']),
    ('x.ts', 'do let\n#x; while(a);', [1005, 7, 2]),
    ('x.ts', 'let !x;', [1005, 5, 1]),
    ('x.ts', 'let ~x;', [1440, 0, 3]),
    ('x.ts', 'if (a) if (b) let\n1; else c();', [1128, 21, 4]),
    ('x.ts', 'const f=(true:T)=>0;', [1005, 13, 1]),
    ('x.ts', '(null:T)=>0;', [1005, 5, 1]),
    ('x.ts', 'const f=(true?:T)=>0;', [1109, 14, 1]),
    ('x.ts', '(false:T)=>0;', [1005, 6, 1]),
    ('x.ts', 'f((1:T)=>0);', [1005, 4, 1]),
    ('x.ts', '(a,`x${b}c`:T)=>0;', [1005, 11, 1]),
    ('x.ts', '(x=1:T)=>0;', [1005, 4, 1]),
    ('x.ts', '(...1:T)=>0;', [1003, 4, 1]),
    ('x.ts', '(a:A,/x/)=>0;', [1138, 5, 1]),
    ('x.ts', '[1?:T];', [1109, 3, 1]),
    ('x.mts', '{ await /x/ }', ['BlockStatement']),
    ('x.mts', 'await /{/\n', ['ExpressionStatement']),
    ('x.mts', 'const r=await /\\d/\nconst o={a:1}\n', ['VariableDeclaration', 'VariableDeclaration']),
    ('x.mts', 'await /\\d/\ntype T=await;', ['ExpressionStatement', 'TSTypeAliasDeclaration']),
    ('x.mts', 'await /x/\nnamespace N{const n=await;}', [1109, 35, 1]),
    ('x.mts', 'async function f(){await /a.b.c/; // c\nawait=1;};\n', [1109, 44, 1]),
    ('x.mts', 'const m = await /(?<year>\\d{4})-(?<m>\\d\\d)/u;', [1127, 39, 0]),
    ('x.mts', 'await /\\(/\nf({a:1});\n', ['ExpressionStatement', 'ExpressionStatement']),
    ('x.mts', 'await /a"b/\nf({a:1});\n', ['ExpressionStatement', 'ExpressionStatement']),
    ('x.mts', 'const r=await /[/]/;\nconst o={a:1};', ['VariableDeclaration', 'VariableDeclaration']),
    ('x.mts', 'const m=await /\\//.exec(s);\ninterface I{a:1}', ['VariableDeclaration', 'TSInterfaceDeclaration']),
    ('x.cts', 'await /\\)/; // c\ninterface I{await:1}', ['ExpressionStatement', 'TSInterfaceDeclaration']),
    ('x.mts', 'await /@/;\nf({a:1});', ['ExpressionStatement', 'ExpressionStatement']),
    ('x.mts', 'const r=await /a{2}/;\nconst o={a:1};', ['VariableDeclaration', 'VariableDeclaration']),
    ('x.mts', 'await /\\bfoo\\b/; await y;', ['ExpressionStatement', 'ExpressionStatement', 'ExpressionStatement']),
    ('x.mts', 'await /1;2;3/g; x; // t', ['ExpressionStatement', 'ExpressionStatement', 'ExpressionStatement']),
    ('x.ts', 'await /;;/;await[x]; export {};', [1109, 7, 1]),
    ('x.mts', 'await /x=>y/;namespace N{await;}', [1109, 30, 1]),
    ('x.ts', 'await /(/;if(await)x; export {};', [1161, 8, 23]),
    ('x.mts', 'await /@,/g;\ninterface I extends await{}', ['ExpressionStatement', 'TSInterfaceDeclaration']),
    ('x.mts', 'await /^\\s*=\\s*/;\nconst x={await};', [1005, 32, 1]),
    ('x.mts', 'await /x/;const x=await=>1;', ['ExpressionStatement', 'VariableDeclaration']),
    ('x.mts', 'await /[^\\w.]+$/\nconst x={await:1};', [1109, 17, 5]),
    ('x.mts', 'await /x/;type await=1;', ['ExpressionStatement', 'TSTypeAliasDeclaration']),
    ('x.ts', 'await /x/;\nf();', [1109, 9, 1]),
    ('x.ts', 'await /^a$/', [1109, 7, 1]),
    ('x.d.ts', 'export {}; await /x/;', [1109, 20, 1]),
    ('x.mts', 'await /(?:a|b)\\.c/g.test(s) ? 1 : 2;\nenum E{await}', ['ExpressionStatement', 'TSEnumDeclaration']),
    ('x.mts', 'f(await /a\\/b/, 1);\nconst x=y as await;', ['ExpressionStatement', 'VariableDeclaration']),
    ('x.ts', 'export {}; { await(1); interface I extends A,await.b{} }', [1109, 45, 5]),
    ('x.ts', 'async function f(){interface I extends await{}}', [1109, 39, 5]),
    ('x.mts', '`${await}`;', [1109, 8, 1]),
    ('x.ts', 'const f=(~1:T)=>0;', [1005, 11, 1]),
    ('x.ts', 'const f=(~1?:T)=>0;', [1109, 12, 1]),
    ('x.ts', '(-~1:T)=>0;', [1005, 4, 1]),
    ('x.ts', '(a:A,~1:T)=>0;', [1138, 5, 1]),
    ('x.cts', 'a?(b,...a,1:T)=>0:c', [1109, 5, 3]),
    ('x.ts', '(b,...a,1?:T)=>0;', [1109, 3, 3]),
    ('x.ts', '(b,...1:T)=>0;', [1109, 3, 3]),
    ('x.ts', 'f(...1:T);', [1005, 6, 1]),
    ('x.ts', '1\relse', [1128, 2, 4]),
    ('x.ts', '1\u2028else', [1128, 2, 4]),
    ('x.ts', '1\u2029else', [1128, 2, 4]),
    ('x.ts', '1\nelse', [1128, 2, 4]),
    ('x.ts', 'do{} else;', [1005, 5, 4]),
    ('x.ts', 'do x; else;', [1005, 6, 4]),
    ('x.ts', 'if(a)let\n{} else c', [1005, 12, 4]),
    ('x.ts', 'if(a)else', [1109, 5, 4]),
    ('x.ts', '{} else c', [1128, 3, 4]),
    ('x.ts', 'if(a)b;else c;else d', [1128, 14, 4]),
    ('x.ts', 'return else', [1109, 7, 4]),
    ('x.ts', 'switch(a){case 1: b; else}', [1129, 21, 4]),
    ('x.ts', 'type T=1 else', [1005, 9, 4]),
    ('x.ts', 'do x while(a)', [1434, 3, 1]),
    ('x.ts', 'do let //c\nwhile\nwhile(a)', [1005, 17, 5]),
    ('x.mts', '`${await /\\d/}`', [1160, 15, 0]),
    ('x.ts', 'export {};\n`${await /a[/]b/}`\nconst x={await};', ['ExportNamedDeclaration', 'ExpressionStatement', 'VariableDeclaration']),
    ('x.mts', 'if (await /\\d/) g();\nenum E{await}', ['IfStatement', 'TSEnumDeclaration', 'TSEnumDeclaration']),
    ('x.mts', 'await /^\\d{4}-\\d{2}$/;\nf(`${a}`);', [1127, 14, 0]),
    ('x.mts', 'await /<\\/?a>/; namespace N{const n=await;}', [1109, 41, 1]),
    ('x.mts', 'await /{a/; namespace N{const n=await;}', ['ExpressionStatement', 'TSModuleDeclaration']),
    ('x.mts', 'const r=await /[^\\d,;]+/g\ntype T=await;', ['VariableDeclaration', 'TSTypeAliasDeclaration']),
    ('x.mts', 'await /\\w+=\\w+/;\nclass C{m(){return 1}}', ['ExpressionStatement', 'ClassDeclaration', 'ClassDeclaration']),
    ('x.mts', 'await /x/\nenum await{}', [1109, 10, 4]),
    ('x.mts', 'await /1;2/;type T<A,await>=1;', [1139, 21, 5]),
    ('x.mts', 'await /1;2/;namespace await{}', [2819, 22, 5]),
    ('x.mts', 'await /1;2/;x=(await)=>1;', [1109, 20, 1]),
    ('x.mts', "await /1;2/;import await from 'm';", [1005, 30, 3]),
    ('x.mts', "await /1;2/;import {a as await} from 'm';", [1003, 25, 5]),
    ('x.mts', "await /1;2/;import {await as a} from 'm';", ['ExpressionStatement', 'ImportDeclaration']),
    ('x.mts', 'await /1;2/;class await{}', ['ExpressionStatement', 'ClassDeclaration']),
    ('x.mts', 'await /1;2/;function f(){ (await)=>1; }', ['ExpressionStatement', 'FunctionDeclaration']),
    ('x.mts', 'await /1;2/;@await class C{}', [1109, 13, 5]),
    ('x.mts', 'await /x/;enum await{}', ['ExpressionStatement', 'TSEnumDeclaration']),
    ('x.ts', 'for(await of y);', [1005, 13, 1]),
    ('x.ts', 'for(let a b;;);', [1005, 10, 1]),
    ('x.mts', '`${await /{/}`;\nf({a:1});', ['ExpressionStatement', 'ExpressionStatement']),
    ('x.mts', 'f(`${`${await /{a/}`}`);\ntype T=await;', ['ExpressionStatement', 'TSTypeAliasDeclaration']),
]


@pytest.mark.parametrize("name, source, expected", CASES)
def test_matches_reference(name, source, expected):
    pipeline = TypeScriptPipeline(name)
    pipeline.ast_shape = "estree"
    if isinstance(expected[0], str):
        assert [statement["type"] for statement in pipeline.parse(source)["body"]] == expected
        return
    with pytest.raises(SourceSyntaxError) as raised:
        pipeline.parse(source)
    error = raised.value
    assert [error.code, error.offset, error.length or 0] == expected


@pytest.mark.parametrize("source", [
    "await /" + "(" * 1000 + ")" * 1000 + "/;", "(" * 1000 + "await /x/" + ")" * 1000 + ";", "await /" + "({" * 1000 + "/;",
    "await /" + "!" * 3000 + "a/;", "await /x/;\n" * 1000, "await /\\d/;\ntype T=await;\n" * 500])
def test_deep_and_long_modules_are_accepted(source):
    assert TypeScriptPipeline("x.mts").parse(source)["body"]
