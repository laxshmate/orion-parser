"""Java graph, stage JA1: declarations and the names one file decides (docs/specs/java-property-graph-spec.md §5, §6).

What the names of the cases mean is javac's answer: tests/graph_java/answers.txt is written by
``check_java_names.py --jdk … --answers tests/graph_java/answers.txt``.  The test marked ``javac`` asks javac again.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.graph import java_model as J
from orionparser.graph import model as M
from orionparser.graph.java_builder import _Builder, build_java_graph
from orionparser.graph.java_model import validate_java_graph
from orionparser.languages.java.pipeline import JavaPipeline

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))

from check_java_names import compare, compile_oracle, oracle, read_answers, rules  # noqa: E402
from java_scope_cases import read_cases, read_worlds  # noqa: E402

CASES = read_cases()
ANSWERS = read_answers(Path(__file__).parent / "answers.txt")
JDK = Path(os.environ.get("ORION_JDK", REPO / ".venv/toolchains/jdk-21.0.2"))


def graph(source, path="A.java"):
    g = build_java_graph(source, path=path)
    assert validate_java_graph(g) == []
    return g


def one(g, **attrs):
    found = [n for n, d in g.nodes(data=True) if all(d.get(k) == v for k, v in attrs.items())]
    assert len(found) == 1, (attrs, found)
    return found[0]


def target(g, use):
    found = [(v, data) for _, v, data in g.out_edges(use, data=True) if data["layer"] == M.REF]
    assert len(found) == 1
    return found[0]


def test_every_case_has_an_answer():
    assert set(ANSWERS) == set(CASES)
    assert len(CASES) >= 300


@pytest.mark.parametrize("name", sorted(CASES))
def test_names(name):
    file, source = CASES[name]
    tree = JavaPipeline().parse(source)
    g = build_java_graph(source, path=file, tree=tree)
    assert validate_java_graph(g) == []
    assert compare(source, tree, g, ANSWERS[name], **rules(name))[0] == []


@pytest.mark.skipif(not (JDK / "bin/java").exists(), reason="needs OpenJDK 21.0.2 (ORION_JDK)")
def test_javac_still_says_so(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "JAVA_TOOL_OPTIONS"}
    done = subprocess.run([sys.executable, str(TOOLS / "check_java_names.py"), "--jdk", str(JDK), "--answers",
                           str(tmp_path / "answers.txt")], capture_output=True, text=True, encoding="utf-8",
                          env={**env, "PYTHONUTF8": "1"})
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]
    assert (tmp_path / "answers.txt").read_bytes() == (Path(__file__).parent / "answers.txt").read_bytes()


def test_the_cases_with_other_files():
    """What javac says of them is asked by check_java_names.py; here only that the graphs are whole."""
    worlds = read_worlds()
    assert len(worlds) >= 140
    for source, others in worlds.values():
        assert others and all("M.java" in files for files in others)
        graph(source, "Case.java")


@pytest.mark.parametrize("before, decided", [("pr(x -> { %s }, j);", False), ("%s", True)], ids=["dropped-lambda", "block"])
def test_a_call_that_javac_may_not_look_at_decides_no_other_call(before, decided):
    """javac 21 drops the body of a lambda beside an argument without a type, and does not say that it is wrong."""
    call = "M.f(b ? new @An(v = {}) Q<>() {{ }} : null);"
    g = graph("""class A { static boolean b; static final int k = 1, q = 1; static <X> void pr(java.util.function.Predicate<X> f, X x) { }
        Object z = switch (1) { default -> { if (false) { final String q = "a"; final int k = 2; var j = j = null; %s %s } yield 1; } }; }
        class Q<Z> { } @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); }"""
              % (before % call.format("q"), call.format("k")))
    use = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == "k"][-1]
    assert (g.nodes[target(g, use)[0]]["kind"] != M.UNRESOLVED) == decided


def test_ids_and_qualified_names():
    g = graph("""package p; class A { class B { } int f = 1;
        void m(String s, int[] a, java.util.List<String>... l) { Runnable r = () -> { }, q = () -> { }; new Object() { int h() { return 1; } }; class Loc { } }
        void m(p.X x) { } void m(q.X x) { } A(int i) { } java.util.function.Supplier<A> s = () -> null; static int t = 1; }
        enum E { K { void x() { } } }""", "src/A.java")
    ids = set(g)
    for name in ("A", "A.B", "A:f", "A.m(String,int[],List...)", "A.m(X)", "A.m(X)#2", "A.<init>(int)", "A.<instance-init>",
                 "A.<static-init>", "A.<instance-init>.<lambda>", "A.m(String,int[],List...).<lambda>",
                 "A.m(String,int[],List...).<lambda>#2", "A.m(String,int[],List...).<anonymous Object>",
                 "A.m(String,int[],List...).<anonymous Object>.h()", "A.m(String,int[],List...).Loc", "E.K.<body>",
                 "E.K.<body>.x()", "@file"):
        assert f"src/A.java::{name}" in ids, name
    b = g.nodes["src/A.java::A.B"]
    assert (b["fqn"], b["binary_name"], b["nesting"]) == ("p.A.B", "p.A$B", "member")
    assert g.nodes["src/A.java::@file"]["package"] == "p"
    assert "binary_name" not in g.nodes["src/A.java::A.m(String,int[],List...).Loc"]


def test_the_same_input_gives_the_same_graph():
    source = CASES["annotations"][1]
    a, b = build_java_graph(source, path="A.java"), build_java_graph(source, path="A.java")
    assert list(a.nodes(data=True)) == list(b.nodes(data=True)) and list(a.edges(data=True)) == list(b.edges(data=True))


def test_an_absolute_path_is_not_in_the_ids():
    assert "home/x/A.java::A" in graph("class A { }", "/home/x/A.java")


def test_captures_and_access():
    g = graph("class A { int f; void m(int p) { int l = p; l++; f += 1; Runnable r = () -> { int k = p; }; } }")
    use = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == "p"]
    assert [target(g, n)[1].get("closure", False) for n in use] == [False, True]
    assert g.nodes[one(g, kind=M.VAR, name="p")]["captured"] is True
    assert g.nodes[one(g, kind=M.USE, name="l")]["access"] == J.A_READWRITE
    write = one(g, kind=M.USE, name="f")
    assert g.nodes[write]["access"] == J.A_READWRITE and g.nodes[write]["implicit_this"] == "A.java::A"


def test_a_record_component_has_a_field_and_a_parameter():
    g = graph("record R(int a, String... b) { R { a++; } }")
    component = one(g, name="a", decl_kind=J.D_COMPONENT)
    field = g.nodes[one(g, name="a", decl_kind=J.D_RECORD)]
    assert field["component"] == component and field["implicit"]
    found, _ = target(g, one(g, kind=M.USE, name="a"))
    assert g.nodes[found]["decl_kind"] == J.D_PARAM and g.nodes[found]["implicit"]
    assert g.nodes[one(g, name="b", decl_kind=J.D_COMPONENT)]["declared_type"] == "String[]"


@pytest.mark.parametrize("source, name, reason", [
    ("class A { Foo x; }", "Foo", J.REASON_OUTSIDE),
    ("import a.Foo; class A { Foo x; }", None, J.REASON_IMPORT),
    ("import static a.B.*; class A { int x = y; }", "y", J.REASON_STATIC_IMPORT),
    ("class B { } class A extends Foo { B x; }", "B", J.REASON_INHERITED),
    ("class A { int x; int f(A a) { return a.x; } }", "x", J.REASON_MEMBER),
    ("class A { int x = java.lang.Integer.MAX_VALUE; }", "MAX_VALUE", J.REASON_HEAD),
    ("class A { void f() { f(); } }", "f", J.REASON_METHOD),
    ("class A { static final int K = 1; void f() { switch (g()) { case K: } } }", "K", J.REASON_CASE),
    ("class A { int s; void f(Object o) { if (!(o instanceof String s)) { while (B.X) { } } s++; } }", "s", J.REASON_FLOW),
])
def test_reasons_for_names_left_open(source, name, reason):
    g = graph(source)
    uses = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and (name is None or d["name"] == name)]
    assert uses
    for use in uses:
        found, data = target(g, use)
        assert g.nodes[found]["reason"] == reason and data["certainty"] == M.UNRESOLVED_CALL


def test_what_may_hide_a_name_is_named():
    g = graph("class A { int x; class B extends Foo { int f() { return x; } } }")
    data = g.nodes[one(g, kind=M.USE, name="x")]
    assert data["blocked_by"] == ["A.java::A.B"] and data["lexical"] == "A.java::A:x"


# In the header of D javac asks the members of the type around it, also the inherited ones, before the type variables of
# that type and of its methods (spec §6.2, §15.3): what the T of Q<T> is depends on a file that is not read.
HEADERS = {
    "variable of the type": ("class A<T> extends U { class D implements Q<T> { } }", "A.<T>", "A"),
    "variable of a method": ("class A extends U { <T> void m() { class D implements Q<T> { } } }", "A.m().<T>", "A"),
    "local class": ("class A<T> extends U { void m() { class D implements Q<T> { } } }", "A.<T>", "A"),
    "bound": ("class A<T> extends U { class D<S extends T> { } }", "A.<T>", "A"),
    "further out": ("class A<T> { class B extends U { class D implements Q<T> { } } }", "A.<T>", "A.B"),
    "supertype of the file": ("class A<T> extends P { class D implements Q<T> { } } class P extends U { }", "A.<T>", "P"),
}


@pytest.mark.parametrize("source, variable, blocked", HEADERS.values(), ids=HEADERS)
def test_a_type_variable_in_a_header_behind_an_open_type(source, variable, blocked):
    g = graph(source)
    use = one(g, kind=M.USE, name="T")
    assert g.nodes[target(g, use)[0]]["reason"] == J.REASON_INHERITED
    assert g.nodes[use]["blocked_by"] == [f"A.java::{blocked}"] and g.nodes[use]["lexical"] == f"A.java::{variable}"
    # decided when the file has the supertype
    known = graph(source + " class U { }")
    assert target(known, one(known, kind=M.USE, name="T"))[0] == f"A.java::{variable}"


# ``p.B`` is the B of this file unless the package has a type ``p`` in another file (JLS §6.4.2): the supertype is open.
OWN_PACKAGE = "package p; class T { } class B { } class A { static class C extends p.B { T t; } }"


def test_a_supertype_with_the_name_of_its_own_package():
    g = graph(OWN_PACKAGE)
    use = one(g, kind=M.USE, name="T")
    assert g.nodes[target(g, use)[0]]["reason"] == J.REASON_INHERITED
    assert g.nodes[use]["blocked_by"] == ["A.java::A.C"] and g.nodes[use]["lexical"] == "A.java::T"


@pytest.mark.skipif(not (JDK / "bin/java").exists(), reason="needs OpenJDK 21.0.2 (ORION_JDK)")
def test_javac_decides_such_a_supertype_by_the_other_file(tmp_path, monkeypatch):
    monkeypatch.delenv("JAVA_TOOL_OPTIONS", raising=False)
    compile_oracle(JDK, tmp_path / "classes")
    found = []
    for other in ("class Other { }", "class p { static class B { static class T { } } }"):
        folder = tmp_path / str(len(found))
        folder.mkdir()
        (folder / "A.java").write_text(OWN_PACKAGE, encoding="utf-8")
        (folder / "p.java").write_text("package p; " + other, encoding="utf-8")
        oracle(JDK, tmp_path / "classes", ["--release", "A.java", "p.java"], folder / "out.txt", memory="1g", cwd=folder)
        rows = [line.split("\t") for line in (folder / "out.txt").read_text(encoding="utf-8").splitlines()]
        assert [row[2] for row in rows if row[0] == "file"] == ["accepted", "accepted"]
        found += [row[4] for row in rows if row[0] == "n" and row[2] == "T"]
    assert len(found) == 2 and found[0].startswith("=") and not found[1].startswith("="), found


@pytest.mark.skipif(not (JDK / "bin/java").exists(), reason="needs OpenJDK 21.0.2 (ORION_JDK)")
def test_javac_decides_such_a_header_by_the_other_file(tmp_path, monkeypatch):
    """The same A.java, accepted both times: only U.java decides."""
    monkeypatch.delenv("JAVA_TOOL_OPTIONS", raising=False)
    compile_oracle(JDK, tmp_path / "classes")
    for number, (source, _, _) in enumerate(HEADERS.values()):
        kinds = []
        for body in ("", "static class T { }"):
            folder = tmp_path / f"{number}{len(kinds)}"
            folder.mkdir()
            (folder / "A.java").write_text(source, encoding="utf-8")
            (folder / "U.java").write_text(f"class U {{ {body} }} interface Q<X> {{ }}", encoding="utf-8")
            oracle(JDK, tmp_path / "classes", ["--release", "A.java", "U.java"], folder / "out.txt", memory="1g", cwd=folder)
            rows = [line.split("\t") for line in (folder / "out.txt").read_text(encoding="utf-8").splitlines()]
            assert [row[2] for row in rows if row[0] == "file"] == ["accepted", "accepted"]
            kinds += [row[3] for row in rows if row[0] == "n" and row[2] == "T"]
        assert kinds == ["TYPE_PARAMETER", "CLASS"], source


@pytest.mark.parametrize("body, name", [
    ("void m() { final int q = 5; Object x = (@An(q) String) null; }", "q"),
    ("Runnable r = () -> { final int q = 5; java.util.List<@An(q) String> x; };", "q"),
    ("void m() { class U { static final int k = 5; } Object x = (@An(U.k) String) null; }", "U"),
])
def test_a_type_annotation_that_only_a_local_declaration_fits(body, name):
    """javac rejects these (``cant.resolve``): the name is not in the file for it, and not bound."""
    g = graph("class A { static final int k = 1; " + body + " }")
    use = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == name]
    assert [g.nodes[target(g, n)[0]]["reason"] for n in use] == [J.REASON_OUTSIDE]
    # with a parent from elsewhere it can be a member of that
    g = graph("class A extends B { static final int k = 1; " + body + " }")
    use = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == name]
    assert [g.nodes[target(g, n)[0]]["reason"] for n in use] == [J.REASON_INHERITED]


def test_the_annotated_type_of_an_anonymous_class_is_inside_of_the_class():
    """As an annotation on a local class: the constant is used from another body (javac: in the header of the class)."""
    for text in ("new @An(k) Object() { };", "new java.util.ArrayList<@An(k) String>() { };", "@An(k) class D { }"):
        g = graph("class A { void m() { final int k = 5; " + text + " } }")
        assert target(g, one(g, kind=M.USE, name="k"))[1]["closure"] is True
        assert g.nodes[one(g, kind=M.VAR, name="k")]["captured"] is True
    g = graph("class A { static final int k = 1; void m() { final int k = 5; { new @An(k) Object() { }; } } }")
    assert target(g, one(g, kind=M.USE, name="k"))[0] == "A.java::A:k"


@pytest.mark.parametrize("call, bound", [
    ("f(b ? new @An(k) Q<>() { } : null)", None),               # the constant, when f is generic; else the field
    ("f((b ? null : (new @An(k) Q<>() { })))", None),
    ("new C<>(b ? new @An(k) Q<>() { } : null)", "A.java::A.m(boolean)#1:k"),
    ("A.<Object>f(b ? new @An(k) Q<>() { } : null)", "A.java::A:k"),
    ("f(b ? new @An(k) Q<Object>() { } : null)", "A.java::A:k"),
    ("f(() -> new @An(k) Q<>() { })", "A.java::A:k"),           # javac rejects it when it depends on f
    ("f(new @An(k) Q<>() { })", "A.java::A.m(boolean)#1:k"),
    ("new <Object>C(b ? new @An(k) Q<>() { } : null)", "A.java::A:k"),
])
def test_an_anonymous_class_that_depends_on_the_method(call, bound):
    g = graph("class A { static final int k = 1; void m(boolean b) { final int k = 5; { " + call + "; } } }")
    found = target(g, one(g, kind=M.USE, name="k"))[0]
    if bound is None:
        assert g.nodes[found]["reason"] == J.REASON_METHOD
        assert g.nodes["A.java::A.m(boolean)#1:k"]["captured_undecided"] is True
    else:
        assert found == bound


@pytest.mark.parametrize("variable, bound", [
    ("var k = 5;", "A.java::A:k"), ("var k = \"a\";", "A.java::A:k"), ("var k = new Object() { };", "A.java::A:k"), ("final var k = 5;", None),
    ("final String k = \"a\";", "A.java::A:k"), ("final long k = 5;", "A.java::A:k"), ("final long k = B.k;", "A.java::A:k"), ("final int k = B.k;", None)])
def test_only_a_value_of_the_right_type_can_be_meant(variable, bound):
    """The other ``k`` is the only one that javac accepts for ``int value()``, whatever f is (spec §6.2)."""
    g = graph("@interface An { int value(); } class A { static final int k = 1; void m(boolean b) { " + variable
              + " { f(b ? new @An(k) Q<>() { } : null); } } }")
    found = target(g, one(g, kind=M.USE, name="k", line=1) if "B.k" not in variable else
                   [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == "k"][-1])[0]
    assert found == bound if bound else g.nodes[found]["reason"] == J.REASON_METHOD


@pytest.mark.parametrize("call", ["f(b ? new @An(k) Q<>() { } : null)", "f(b ? null : (new @An(1 + k) Q<>() { }))"])
def test_both_variables_can_be_captured_when_the_method_decides(call):
    """javac: the outer ``k`` when f is generic, else the inner one."""
    g = graph("class A { Object z = switch (1) { default -> { final int k = 5; yield (Runnable) () -> { final int k = 7; "
              + call + "; }; } }; }")
    use = one(g, kind=M.USE, name="k")
    assert g.nodes[target(g, use)[0]]["reason"] == J.REASON_METHOD
    found = [d for _, d in g.nodes(data=True) if d["kind"] == M.VAR and d["name"] == "k"]
    assert [(d.get("captured"), d.get("captured_undecided")) for d in found] == [(None, True)] * 2


@pytest.mark.parametrize("name, spaces", [
    ("T.class", ["type"]), ("T.S.class", ["ambiguous", "type"]), ("T.k", ["ambiguous", "value"])])
def test_the_space_of_a_name_that_the_method_decides(name, spaces):
    members = "class T { static final int k = 1; static class S { } }"
    g = graph(f"class A {{ static {members} void m() {{ {members} {{ f(b ? new @An({name}) Q<>() {{ }} : null); }} }} }}")
    found = sorted((d["range"], d["space"], d["access"]) for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] in "TSk")
    assert [space for _, space, _ in found] == spaces
    assert [access for _, _, access in found] == ["type" if space == "type" else "read" for space in spaces]


def test_a_type_that_is_called_a_value_is_no_valid_graph():
    g = graph("class A { B b; }")
    use = one(g, kind=M.USE, name="B")
    g.nodes[use]["space"] = "value"
    assert validate_java_graph(g) == [f"{use} -> A.java::?B: a value name leads to an unresolved type",
                                      f"{use}: access 'type' of a value name"]


@pytest.mark.parametrize("source", [
    "{} package p;", "{} module m {{ }}", "{} class A {{ }}", "class A<{} T> {{ }}", "class A extends @An({0}) B {{ {0} int x; }}"])
@pytest.mark.parametrize("call", ["f((new @An(k) Q<>() { }))", "f(b ? new @An(T.k) Q<>() { } : null)", "f(f(new @An(T.class) C() { }))"])
def test_a_call_in_an_annotation_outside_of_every_class(source, call):
    """javac parses it and rejects it later: no exception."""
    graph(source.replace("@An({0})", "@An(" + call.replace("{", "{{").replace("}", "}}") + ")").format("@B(" + call + ")"))


@pytest.mark.parametrize("variable, expected", [
    ("final int k = 5;", (None, True)), ("int k = 5;", (False, None)), ("final Integer k = 5;", (False, None)), ("final int k = B.k;", (None, True)),
    ("var k = B.k;", (False, None)), ("final var k = B.k;", (None, True))])
def test_only_a_constant_can_be_captured_by_an_annotation(variable, expected):
    """The parent may have a field k, else it is the variable: an annotation takes only a constant."""
    for text in ("{ new @An(k) Object() { }; }", "{ @An(k) class D { } }",
                 "new U() { Object o = (@An(k) String) null; };", "new U() { void n() { @An(k) int i; } };"):
        g = graph("class A extends U { void m() { " + variable + " " + text + " } }")
        data = g.nodes[one(g, kind=M.VAR, name="k")]
        assert (data.get("captured"), data.get("captured_undecided")) == expected


def test_labels():
    g = graph("class A { void f() { a: for (;;) { b: for (;;) { break a; } } } }")
    jump = g.nodes[one(g, kind=M.JUMP)]
    assert jump["binds_to"] == one(g, kind=M.LABEL, name="a") and jump["type"] == "break"


@pytest.mark.parametrize("source", [
    "class A { void f() { break a; } }",
    "class A { void f() { for (;;) { continue a; } } }",
    "class A { void f() { a: { Runnable r = () -> { break a; }; } } }",
])
def test_a_jump_without_its_label(source):
    """javac parses it and rejects it later: no exception, no target."""
    data = [d for _, d in graph(source).nodes(data=True) if d["kind"] == M.JUMP]
    assert [(d["label"], d["reason"], "binds_to" in d) for d in data] == [("a", J.REASON_LABEL, False)]


def test_a_program_javac_rejects_later_has_a_graph():
    g = build_java_graph("class A { void f() { int x; int x; } }")
    assert validate_java_graph(g) == ["<input>::A.f()#1:x#2: two variables 'x' in one scope"]
    graph("class A extends B { } class B extends A { int f() { return x; } }")


def test_a_super_that_the_file_does_not_decide():
    g = graph("class J { int q; class In implements p.J { int f() { return J.super.q; } } }")
    ope = g.nodes[one(g, kind=M.OPE)]
    assert ope["binds_to_undecided"] is True and "binds_to" not in ope
    uses = [n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] in ("J", "q") and d["line"] == 1 and d["col"] > 50]
    assert {g.nodes[target(g, n)[0]]["reason"] for n in uses} == {J.REASON_INHERITED, J.REASON_MEMBER}


@pytest.mark.parametrize("body, expected", [
    ("Runnable r = () -> { int k = p; };", (True, None)),
    ("new Thread() { public void run() { int k = p; } };", (None, True)),
    ("new Thread() { public void run() { int k = p; } }; Runnable r = () -> { int k = p; };", (True, None)),
    ("switch (g()) { case p: }", (False, None)),
    ("Runnable r = () -> { switch (g()) { case p: } };", (None, True)),
    ("int k = p;", (False, None)),
])
def test_captured_is_said_only_when_it_is_known(body, expected):
    data = (lambda g: g.nodes[one(g, kind=M.VAR, name="p")])(graph(f"class A {{ void f(final int p) {{ {body} }} }}"))
    assert (data.get("captured"), data.get("captured_undecided")) == expected


@pytest.mark.parametrize("other", ["", "int y; y = 2;", "final int c; c = 1;", "if (true) { }", "switch (1) { case 1: int z; case 2: z = 3; }",
                                   "while (false) { }", "int w = (w = 2);"])
@pytest.mark.parametrize("own, expected", [("int x = (x = 1) + 1;", False), ("int x = 1;", True), ("int x; x = 1;", True), ("int x = 1; x = 2;", False)])
def test_effectively_final_does_not_depend_on_other_statements(own, expected, other):
    for body in (f"{own} {other}", f"{other} {own}"):
        g = graph(f"class A {{ void f() {{ {body} }} }}")
        assert g.nodes[one(g, kind=M.VAR, name="x")]["effectively_final"] is expected


def test_package_and_module_files():
    g = graph("/** d */ @Deprecated package a.b;", "a/b/package-info.java")
    assert g.nodes[one(g, kind=M.FILE)]["unit_kind"] == J.U_PACKAGE
    assert g.nodes[one(g, kind=M.USE, name="b")]["fqn"] == "a.b"
    g = graph("import x.S; open module m.n { requires transitive a.b; exports p.q to r.s; uses S; provides x.S with x.T; }",
              "module-info.java")
    assert g.nodes[one(g, kind=M.FILE)]["unit_kind"] == J.U_MODULE
    assert g.nodes[one(g, kind=M.TYPE)]["category"] == J.C_MODULE
    assert {d["name"] for _, d in g.nodes(data=True) if d.get("space") == J.SP_MODULE} == {"m.n", "a.b", "r.s"}


@pytest.mark.parametrize("source", [
    "class A { String s = " + " + ".join(["\"a\""] * 20000) + "; }",
    "class A { int x; boolean b = " + " && ".join(["x > 0"] * 3000) + "; }",
    "class A { void f(Object o) { if (" + " && ".join(f"o instanceof String s{i}" for i in range(1500)) + ") s1499.trim(); } }",
    "class A { void f(int x) { int y; " + "else ".join(f"if (x == {i}) y = {i}; " for i in range(3000)) + "} }",
    "class A { void f() { " + "{ " * 1500 + "int x; x = 1; x = 2; " + "} " * 1500 + "} }",
    "class A { static final int k0 = 1; " + " ".join(f"static final int k{i} = A.k{i + 1};" for i in range(1, 3000)) + " static final int k3000 = k0; }",
    "class A { int x = " + "(" * 2000 + "1" + ")" * 2000 + "; }",
    "class C0 { int x; } " + " ".join(f"class C{i} extends C{i - 1} {{ }}" for i in range(1, 2000)) + " class D extends C1999 { int y = x; }",
    "class A { void m(boolean b) { final int k = 5; f(" + "b ? new @An(v = k) Q<>() { } : " * 1500 + "null); } }",
    "class P { static final int k = 1; } class A { <T0 extends P" + "".join(f", T{i + 1} extends T{i}" for i in range(1000)) + "> void m(boolean b) { "
    + "".join(f"f(b ? new @An(v = T{i}.k) Q<>() {{ }} : null); " for i in range(1000)) + "} }",
    "class A { Object z = switch (1) { default -> { " + "".join(f"var v{i} = switch (1) {{ default -> {{ " for i in range(150)) + "g(b ? new @An(v = v0) Q<>() { } : null); "
    + "yield 1; } }; " * 150 + "yield 1; } }; }",
], ids=["concat", "and", "patterns", "else-if", "blocks", "constants", "parentheses", "superclasses", "late-arguments", "bounds", "var"])
def test_long_chains(source):
    graph(source)


def test_no_node_of_the_tree_is_unknown():
    """Every kind of node the grammar makes has a handler or is only read by one."""
    import re
    text = "".join((REPO / f"src/orionparser/languages/java/{n}.py").read_text(encoding="utf-8")
                   for n in ("members", "declarations", "pipeline"))
    kinds = set(re.findall(r'"type": "([A-Z]\w+)"', text))
    read_by_the_parent = {"CompilationUnit", "PackageDeclaration", "ImportDeclaration", "ModuleDeclaration", "Requires", "Uses",
                          "Provides", "TypeParameter", "ReceiverParameter", "Parameter", "InferredParameter", "RecordComponent",
                          "CatchParameter", "VariableDeclarator", "EnumConstant", "SwitchBlock", "SwitchGroup", "SwitchRule",
                          "DefaultLabel", "CaseConstants", "CasePattern"}
    assert len(kinds) > 60
    assert kinds - set(_Builder.handlers) == read_by_the_parent


def test_a_syntax_error_is_the_parsers():
    with pytest.raises(ValueError, match="line 1, column"):
        build_java_graph("class A {")


def test_validation_finds_broken_graphs():
    source = "class A<T> { int x; void f(int p) { L: for (;;) { int y = x + p; break L; } this.x = 1; } }"

    def broken(change):
        g = build_java_graph(source, path="A.java")
        change(g)
        return validate_java_graph(g)

    use = "A.java::A.f(int)#6"
    assert broken(lambda g: None) == []
    assert build_java_graph(source, path="A.java").nodes[use]["kind"] == M.USE
    assert broken(lambda g: g.nodes[use].update(space="nothing"))
    assert broken(lambda g: g.nodes[use].update(range=[0, 1]))
    assert broken(lambda g: g.nodes[use].pop("line"))
    assert broken(lambda g: g.remove_edges_from([e for e in g.out_edges(use, keys=True)]))
    assert broken(lambda g: g.remove_edges_from([e for e in g.in_edges(use, keys=True)]))
    assert broken(lambda g: g.add_edge(use, "A.java::A.<T>", layer=M.REF, access="read", certainty="direct"))
    assert broken(lambda g: g.nodes["A.java::A:x"].update(scope="?"))
    assert broken(lambda g: g.nodes["A.java::A:x"].update(role="local"))
    assert broken(lambda g: g.add_node("A.java::A:x2", **{**g.nodes["A.java::A:x"]}))
    assert broken(lambda g: [d.update(binds_to="?") for _, d in g.nodes(data=True) if d["kind"] == M.OPE])
    assert broken(lambda g: [d.update(binds_to="A.java::A") for _, d in g.nodes(data=True) if d["kind"] == M.JUMP])
