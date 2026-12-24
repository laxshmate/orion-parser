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
