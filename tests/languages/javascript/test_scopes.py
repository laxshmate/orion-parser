import pytest

from orionparser.languages.javascript.pipeline import JavaScriptModulePipeline, JavaScriptPipeline


@pytest.mark.parametrize("source", [
    "{ let x; { var x } }", "{ function* f(){} function f(){} }",
    "switch(n){case 1: let x; default: var x}",
    "async function f(x){const x=0}", "try {} catch({x}) {if(ok){var x}}",
    "try {} catch(x) {function x(){}}", 'label:function f(){}; let f;',
    "while(ok) label:function f(){}", "if(x) async function f(){}",
    "class C {v=()=>arguments}", "class C {static {class D{[arguments](){}}}}",
])
def test_early_error(source):
    with pytest.raises(ValueError, match=r"line \d+, column \d+"):
        JavaScriptPipeline().parse(source)


@pytest.mark.parametrize("source", [
    "{let x; function f(){var x}}", "try{} catch(x) {var x}",
    "class C { f=function(){return arguments}; x={arguments: 1}; }",
    "class C { f=()=>obj.arguments; }", "{function f(){} function f(){}}",
    "if(x) function f(){} else function g(){}",
])
def test_separate_scopes(source):
    assert JavaScriptPipeline().parse(source)["body"]


@pytest.mark.parametrize("source", [      # acorn 8.14.1 and Node 24.20.0 accept these
    "if (a) function g() { 'use strict' }", "if (a) ; else function g() { 'use strict' }", "l: k: function g() { 'use strict' }",
    "(() => { if (a) function g() { 'use strict' } })", "{ function f() {} function f() { 'use strict' } }",
    "{ function f() { 'use strict' } function f() {} }", "switch (a) { case 1: function f() {} default: function f() { 'use strict' } }",
    "for (const a in f) { class b { static { var a } } }", "for (const a of f) { class b { static { { var a } } } }",
    "for (let a of f) for (() => { var a }; ; ) break", "for (let a of f) for (class { static { var a } }.x; ; ) break",
    "{ let a; class b { static { var a } } }", "try {} catch ({ a }) { class b { static { var a } } }",
    "class C { m() { arguments: ; } }",
])
def test_inner_directives_and_var_boundaries(source):
    assert JavaScriptPipeline().parse(source)["body"]


@pytest.mark.parametrize("source", [
    "'use strict'; if (a) function g() { 'use strict' }", "(() => { 'use strict'; if (a) function g() {} })",
    "function h() { 'use strict'; { function f() {} function f() { 'use strict' } } }", "class C { m() { if (a) function g() {} } }",
    "if (a) function g(b = 1) { 'use strict' }", "if (a) function g(b, b) { 'use strict' }", "if (a) function eval() { 'use strict' }",
    "{ function f() {} function* f() { 'use strict' } }", "{ l: function f() {} async function f() {} }",
    "for (const a in f) { class b { static { let a; var a } } }", "for (const a of f) { { var a } }",
    "class b { static { let a; { var a } } }", "class C { static { arguments: ; } }", "class C { x = () => { arguments: ; } }",
])
def test_outer_strictness_and_var_conflicts(source):
    with pytest.raises(ValueError, match=r"line \d+, column \d+"):
        JavaScriptPipeline().parse(source)


def test_html_comments():
    script = "x <!-- trailing\n /* preceding */ --> ignored\ny"
    body = JavaScriptPipeline().parse(script)["body"]
    assert [n["expression"]["name"] for n in body] == ["x", "y"]
    with pytest.raises(ValueError):
        JavaScriptModulePipeline().parse("<!-- x\ny")


def test_module_duplicate_location():
    with pytest.raises(ValueError, match=r"line 3, column 1:"):
        JavaScriptModulePipeline().parse("import x from 'm';\n\nconst x=1;")
