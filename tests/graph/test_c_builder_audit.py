"""Regressions for the independent audit of the C property graph (items 1–11).

Expectations are worked out from the C text by hand (columns counted on the source lines).
"""
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.languages.c.pipeline import CPipeline
from orionparser.languages.c_family import CParseError
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import child, find, graph_of, one, out, ref, var

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "conformance"))
from check_c_graph import compare, facts_from_graph  # noqa: E402


def at(g, node):
    data = g.nodes[node]
    return data["line"], data["col"], data["text"]


# -- 1. declarator locations ----------------------------------------------------------
def test_var_location_is_the_name_and_text_the_whole_declarator(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int arr[4]; };
        int g(int);
        void f(int n, int v[n])
        {
            char buf[10];
            int m[2][3];
            int x = 1, y[2], *z;
        }
        """)
    assert at(g, var(g, "buf")) == (5, 10, "buf[10]")
    assert at(g, var(g, "m")) == (6, 9, "m[2][3]")
    assert at(g, var(g, "x")) == (7, 9, "x = 1")
    assert at(g, var(g, "y")) == (7, 16, "y[2]")
    assert at(g, var(g, "z")) == (7, 23, "z")           # col and text start at the name
    assert at(g, var(g, "arr", role="field")) == (1, 16, "arr[4]")
    assert at(g, var(g, "v", role="param"))[:2] == (3, 19)


# -- 3b. expressions inside types, static assertions, widths, enumerators -----------
def test_expressions_in_types_are_nodes_and_comparable_where_clang_shows_them(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int); int dim(int); int dim2(int);
        int sa(int n)
        {
            _Static_assert(sizeof(f(1)) == sizeof(int), "size");
            enum { E = sizeof(f(2)) };
            struct B { int b : sizeof(f(3)); } bb = { 0 };
            typedef int T[dim2(n)];
            return E + bb.b + (int)sizeof(int[dim(n + 1)]);
        }
        """)
    check = one(g, M.OPE, type="StaticAssert")
    assert g.nodes[child(g, check, "message")]["raw"] == '"size"'
    width = child(g, var(g, "b", role="field"), "width")
    # sizeof is a constant with the target's type layout (int: 4 bytes) — graph/c_constant.py
    assert g.nodes[width]["type"] == "Sizeof" and g.nodes[var(g, "b", role="field")]["bit_width"] == 4
    typedef = one(g, M.TYPE, name="T", category="typedef")
    (bound, edge), = out(g, typedef, M.AST, role="size")
    assert g.nodes[bound]["callee_name"] == "dim2" and edge["derivation"] == "[]"
    sizeof = one(g, M.OPE, type="Sizeof", operand_type="int [dim(n + 1)]")
    assert [g.nodes[v]["callee_name"] for v, _ in out(g, sizeof, M.AST, role="size")] == ["dim"]
    # Clang 18.1.8 lists exactly these calls for this body (StaticAssertDecl, EnumConstantDecl,
    # FieldDecl width, TypedefDecl's VariableArrayType, sizeof's VLA bound).
    facts, = facts_from_graph(g, "main.c")
    assert facts["calls"] == ["f", "f", "f", "dim2", "dim"] and facts["problems"] == []
    assert facts["syntactic_calls"] == ["f", "f", "f", "dim2", "dim"]


def test_vla_declarator_and_reordered_initializers_are_read_both_ways(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int); int g(int); int dim(int);
        struct P { int a, b, c; };
        int vla(int n) { int a[dim(n)]; return sizeof a; }
        int reorder(void) { struct P s = { .b = f(1), .a = g(2) }; return s.a; }
        int override(void) { struct P s = { .a = f(1), .a = g(2) }; return s.a; }
        int ordered(void) { struct P s = { .a = f(1), .c = g(2) }; int x[3] = { [0] = f(3), g(4) }; return s.a + x[0]; }
        """)
    facts = {f["name"]: f for f in facts_from_graph(g, "main.c")}
    # semantic (clang's JSON): no bound written in a declarator, initializers in subobject order, overridden dropped
    assert facts["vla"]["calls"] == [] and facts["vla"]["syntactic_calls"] == ["dim"]
    assert facts["reorder"]["calls"] == ["g", "f"] and facts["reorder"]["syntactic_calls"] == ["f", "g"]
    assert facts["override"]["calls"] == ["g"] and facts["override"]["syntactic_calls"] == ["f", "g"]
    assert facts["ordered"]["calls"] == facts["ordered"]["syntactic_calls"] == ["f", "g", "f", "g"]
    assert all(not f["problems"] for f in facts.values())
    lists = {g.nodes[n]["text"]: g.nodes[n].get("reordered", False) for n in find(g, M.INIT, type="list")}
    assert lists["{ .b = f(1), .a = g(2) }"] is True and lists["{ .a = f(1), .c = g(2) }"] is False
    overridden = [(g.nodes[n]["kind"], g.nodes[n]["line"]) for n, d in g.nodes(data=True) if d.get("overridden")]
    assert overridden == [(M.INIT, 5)]                    # the item `.a = f(1)` of override()
    # every function is compared (there is no "not comparable"); with libclang's syntactic reading too
    counts = dict.fromkeys(["if", "switch", "case", "default", "for", "while", "do"], 0)
    expected = [{"name": n, "calls": f["calls"], "counts": counts, "asm": []} for n, f in facts.items()]
    syntactic = [{"name": n, "calls": f["syntactic_calls"], "counts": counts} for n, f in facts.items()]
    assert compare(expected, list(facts.values()), syntactic) == []
    expected[0] = dict(expected[0], calls=["dim"])
    assert compare(expected, list(facts.values()), syntactic) == [("vla", "calls", ["dim"], [])]


# -- 4. unresolved types and values that are not solved -----------------------------
def test_unresolved_types_and_unsolved_values(tmp_path):
    g = graph_of(tmp_path, """\
        struct Undef;
        struct Undef *p;
        extern struct Opaque o;
        int use(struct Missing *m) { return m->field; }
        enum { A = sizeof(int), B };
        struct W { unsigned w : sizeof(int); unsigned k : 3; };
        __typeof__(__builtin_types_compatible_p(int, int)) t;
        int n = 0x10;
        """, tolerant=True)     # (`m->field` of an incomplete struct: Clang rejects it since spec §12.17.1)
    def unresolved_of(type_name):
        node = one(g, M.TYPE, name=type_name)
        assert g.nodes[node]["is_complete"] is False
        (target, edge), = out(g, node, M.TYPE_LAYER, relation="unresolved")
        assert (g.nodes[target]["kind"], g.nodes[target]["what"]) == (M.UNRESOLVED, "type")
        return g.nodes[target]["reason"]
    assert unresolved_of("Undef") == M.REASON_INCOMPLETE              # only behind a pointer
    assert unresolved_of("Opaque") == M.REASON_INCOMPLETE             # extern: no storage needed here
    assert unresolved_of("Missing") == M.REASON_INCOMPLETE_USED       # m->field needs the definition
    typeof = [v for v, d in out(g, var(g, "t"), M.TYPE_LAYER)]
    # (audit9 U: the type of a builtin's value is known - an int, which has no Type node; no Unresolved)
    assert [(g.nodes[v]["kind"], g.nodes[v]["reason"]) for v in typeof] == []
    # (a typeof whose type is known: a type name, a declared variable, a call … is that type, spec §12.3; a
    # typeof of an identifier declared later is rejected since audit4: Clang's undeclared identifier)
    # values are given only when solved (sizeof with the target layout is); an unknown type gives none
    assert (g.nodes[var(g, "A")]["value"], g.nodes[var(g, "B")]["value"]) == (4, 5)
    assert g.nodes[var(g, "w", role="field")]["bit_width"] == 4
    assert g.nodes[var(g, "k", role="field")]["bit_width"] == 3
    assert g.nodes[one(g, M.NUM, raw="0x10")]["value"] == 16
    assert validate_graph(g) == []


# -- 5. GNU forms ----------------------------------------------------------------------
def test_gnu_conditional_case_range_and_types_compatible(tmp_path):
    # the strict parse is Clang -std=c17 -pedantic-errors (spec §12.1): it rejects `?:` and case ranges, and takes
    # the builtin __builtin_types_compatible_p (a keyword of Clang in every mode)
    for snippet in ("int f(int x) { return x ?: 1; }",
                    "int f(int x) { switch (x) { case 1 ... 3: return 1; } return 0; }"):
        with pytest.raises(CParseError):
            CPipeline().parse(snippet)
    CPipeline().parse("int f(void) { return __builtin_types_compatible_p(int, long); }")
    g = graph_of(tmp_path, """\
        int f(int);
        int gnu(int x)
        {
            int r = x ?: f(1);
            r += f(2) ?: 3;
            switch (x) { case 1 ... 3: r++; break; default: break; }
            return r + __builtin_types_compatible_p(int, long);
        }
        """)
    elvis = sorted(find(g, M.OPE, type="Ternary"), key=lambda n: g.nodes[n]["line"])
    assert all(g.nodes[n]["omitted_operand"] for n in elvis)
    assert [d["role"] for _, d in out(g, elvis[0], M.AST)] == ["cond", "else"]
    case = one(g, M.SEL, type="case")
    assert g.nodes[case]["range"] is True
    assert [g.nodes[v]["raw"] for v, _ in out(g, case, M.AST, role="value")] == ["1", "3"]
    builtin = one(g, M.OPE, type="Builtin")
    assert g.nodes[builtin]["operand_type"] == "int, long"
    facts, = facts_from_graph(g, "main.c")
    # Clang: f once per evaluation (the OpaqueValueExpr copies are not walked), one CaseStmt
    assert facts["calls"] == ["f", "f"] and facts["counts"]["case"] == 1


# -- 6. member names ---------------------------------------------------------------------
def test_member_use_is_placed_at_the_member_name(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int value; struct S *next; };
        int get(struct S *p)
        {
            return p->next->value;
        }
        """)
    assert at(g, one(g, M.USE, name="value"))[:2] == (4, 21)
    assert at(g, one(g, M.USE, name="next"))[:2] == (4, 15)
    assert at(g, one(g, M.USE, name="p"))[:2] == (4, 12)


# -- 7. empty system headers ------------------------------------------------------------
def test_system_header_without_lines_is_marked(tmp_path):
    path = tmp_path / "s.i"
    path.write_text('# 1 "main.c"\n# 1 "/usr/include/empty.h" 1 3 4\n# 2 "main.c" 2\nint x;\n',
                    encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    empty = one(g, M.FILE, file="/usr/include/empty.h")
    assert g.nodes[empty]["in_system_header"] is True
    assert g.nodes[one(g, M.FILE, file="main.c")]["in_system_header"] is False


# -- 11. declarators: attributes and type edges ------------------------------------------
def test_declarator_type_edges(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int a; };
        typedef struct S T;
        struct S s;
        struct S *p;
        struct S **pp;
        struct S arr[3];
        struct S *ptrs[2];
        struct S (*fp)(int);
        struct S *(*table[2])(void);
        T *tp;
        T tarr[4];
        """)
    struct = one(g, M.TYPE, name="S", category="struct")
    typedef = one(g, M.TYPE, name="T", category="typedef")
    expected = {
        "s": ("struct S", 0, [], struct, "of"),
        "p": ("struct S *", 1, [], struct, "pointer-to"),
        "pp": ("struct S **", 2, [], struct, "pointer-to"),
        "arr": ("struct S [3]", 0, ["3"], struct, "array-of"),
        "ptrs": ("struct S *[2]", 1, ["2"], struct, "array-of"),
        "fp": ("struct S (*)(int)", 1, [], struct, "pointer-to"),
        "table": ("struct S *(*[2])(void)", 2, ["2"], struct, "array-of"),
        "tp": ("T *", 1, [], typedef, "pointer-to"),
        "tarr": ("T [4]", 0, ["4"], typedef, "array-of"),
    }
    for name, (text, depth, dims, target, relation) in expected.items():
        node = var(g, name)
        data = g.nodes[node]
        assert (data["type"], data["pointer_depth"], data["array_dims"]) == (text, depth, dims), name
        assert out(g, node, M.TYPE_LAYER) == [(target, {"layer": "type", "relation": relation})], name
    assert out(g, typedef, M.TYPE_LAYER) == [(struct, {"layer": "type", "relation": "alias", "pointer_depth": 0})]
    assert out(g, struct, M.TYPE_LAYER) == [(var(g, "a", role="field"), {"layer": "type", "relation": "member"})]


# -- 9, 10. CLI ---------------------------------------------------------------------------
def test_cli_call_details_and_preprocessor(tmp_path):
    source = tmp_path / "prog.i"
    source.write_text('# 1 "prog.c"\nint known(int);\nint run(int (*cb)(int), int x)\n'
                      '{ return known(x) + cb(x) + nowhere(x); }\n', encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "orionparser", "analyze", "--call-tree", str(source)],
                            capture_output=True, text=True, encoding="utf-8")
    import json
    data = json.loads(result.stdout)
    assert data["call_tree"]["calls"] == [["run", "known"]]          # resolved calls only
    assert data["call_tree"]["call_details"] == [
        {"caller": "run", "callee": "known", "certainty": "direct", "line": 3},
        {"caller": "run", "callee": "cb", "certainty": "unresolved", "line": 3},
        {"caller": "run", "callee": "nowhere", "certainty": "unresolved", "line": 3}]
    assert data["preprocessor"] == {"name": "none"}
    shown = subprocess.run([sys.executable, "-m", "orionparser", "parse", str(source)],
                           capture_output=True, text=True, encoding="utf-8")
    assert "  preprocessor: none" in shown.stdout.splitlines()
    plain = subprocess.run([sys.executable, "-m", "orionparser", "parse", "--json", str(source)],
                           capture_output=True, text=True, encoding="utf-8")
    assert "preprocessor" not in plain.stdout                         # --json stays the bare AST


# -- C89 forms Clang accepts in its lenient tier ----------------------------------------
def test_implicit_int_and_implicit_function_declaration(tmp_path):
    for snippet in ("main() { return 0; }", "f(a) { return a; }", "static x;",
                    "int h(void) { register r = 1; return r; }"):
        with pytest.raises(CParseError):
            CPipeline().parse(snippet)          # strict C17 still rejects implicit int
    g = graph_of(tmp_path, """\
        static counter;
        twice(a) { return a * 2; }
        old(a, b) char *b; { return a + *b; }
        void main()
        {
            static total = 0;
            total += twice(later(1));
            total += getch();
        }
        later(x) { return x; }
        """, lenient=True)      # (C89: Clang's lenient tier, spec §12.8)
    assert [g.nodes[v]["type"] for v in (var(g, "counter"), var(g, "total"))] == ["int", "int"]
    assert g.nodes[one(g, M.FUNC, name="twice")]["ret_type"] == "int"
    params = {g.nodes[v]["name"]: g.nodes[v]["type"] for v in find(g, M.VAR, role="param")}
    assert params == {"a": "int", "b": "char *", "x": "int"}   # undeclared K&R parameters are int
    calls = {g.nodes[c]["callee_name"]: c for c in find(g, M.CALL)}
    assert {n: g.nodes[c]["resolved"] for n, c in calls.items()} == {
        "twice": "direct", "later": "implicit", "getch": "implicit"}
    # `later` is defined further down: the implicit call reaches that Func; getch has no declaration at all
    assert out(g, calls["later"], M.CALL_LAYER) == [(one(g, M.FUNC, name="later"),
                                                     {"layer": "call", "certainty": "direct"})]
    assert g.nodes[calls["later"]]["declared_later"] is True
    (target, edge), = out(g, calls["getch"], M.CALL_LAYER)
    assert (g.nodes[target]["kind"], g.nodes[target].get("implicit"), edge["certainty"]) == (
        M.FUNC, True, "direct")                    # Clang's implicit FunctionDecl (spec §6.1, audit5)
    # §6.1: an identifier callee not bound to an object is a direct call, implicit ones included
    facts = {f["name"]: f["calls"] for f in facts_from_graph(g, "main.c")}
    assert facts["main"] == ["twice", "later", "getch"]
    assert [f for f in facts] == ["twice", "old", "main", "later"]


# -- src_text / src_text_exact (spec §12.3) ----------------------------------------------
SAMPLES = Path("C:/workspace/vscode-triview/samples")


def _cpp():
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


@pytest.mark.skipif(not (_cpp() and (SAMPLES / "adc.c").exists()), reason="needs cpp and the Tri-View samples")
def test_src_text_is_the_spelling_before_expansion():
    g = build_c_graph(analyze_c_unit(SAMPLES / "adc.c"))
    compare = one(g, M.OPE, name=">", text="adc > 512")
    assert (g.nodes[compare]["src_text"], g.nodes[compare]["src_text_exact"]) == ("adc > TH", False)
    sel = next(n for n, d in g.nodes(data=True) if d["kind"] == M.SEL and d["text"].startswith("if (adc > 512)"))
    assert g.nodes[sel]["src_text"].startswith("if (adc > TH) {")
    expansion = one(g, M.NUM, raw="512")
    assert (g.nodes[expansion]["src_text"], g.nodes[expansion]["src_text_exact"]) == ("TH", False)
    statement = next(n for n, d in g.nodes(data=True) if d["kind"] == M.OPE and d["text"] == "latch = adc")
    assert (g.nodes[statement]["src_text"], g.nodes[statement]["src_text_exact"]) == ("latch = adc", True)
    declaration = var(g, "acc")
    assert (g.nodes[declaration]["src_text"], g.nodes[declaration]["src_text_exact"]) == ("acc = 0", True)
    system = [d for _, d in g.nodes(data=True) if d["in_system_header"]]
    assert system and all(d["src_text"] is None and d["src_text_exact"] is False for d in system)
    assert validate_graph(g) == []


@pytest.mark.skipif(not _cpp(), reason="needs a C preprocessor")
def test_src_text_of_function_like_macro(tmp_path):
    (tmp_path / "m.c").write_text(
        "#define MAX(a, b) ((a) > (b) ? (a) : (b))\n#define LIMIT 10\n"
        "int f(int x, int y)\n{\n    return MAX(x, y) + LIMIT;\n}\n", encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(tmp_path / "m.c", root=tmp_path), root=tmp_path)
    ternary = one(g, M.OPE, type="Ternary")
    assert (g.nodes[ternary]["src_text"], g.nodes[ternary]["src_text_exact"]) == ("MAX(x, y)", False)
    plus = one(g, M.OPE, name="+")
    assert (g.nodes[plus]["src_text"], g.nodes[plus]["src_text_exact"]) == ("MAX(x, y) + LIMIT", False)
    assert g.nodes[one(g, M.NUM, raw="10")]["src_text"] == "LIMIT"
    ret = one(g, M.JUMP, type="return")
    assert g.nodes[ret]["src_text"] == "return MAX(x, y) + LIMIT;"
    x = next(n for n, d in g.nodes(data=True) if d["kind"] == M.USE and d["name"] == "x" and d["col"] > 0)
    assert (g.nodes[x]["src_text"], g.nodes[x]["src_text_exact"]) == ("x", True)


# -- re-audit: implicit calls, single designators, `static T;`, .i diagnostics ------------
def test_implicit_call_to_a_later_declaration_reaches_it(tmp_path):
    g = graph_of(tmp_path, """\
        int a(void) { return later(); }
        int later(void) { return 0; }
        int b(void) { zz(); { extern int zz(void); zz(); } return 0; }
        int c(void) { return nowhere(); }
        """, lenient=True)
    call = one(g, M.CALL, callee_name="later")
    assert (g.nodes[call]["resolved"], g.nodes[call].get("declared_later")) == ("implicit", True)
    assert out(g, call, M.CALL_LAYER) == [(one(g, M.FUNC, name="later"), {"layer": "call", "certainty": "direct"})]
    zz = [v for c in find(g, M.CALL, callee_name="zz") for v, _ in out(g, c, M.CALL_LAYER)]
    assert zz == [one(g, M.FUNC, name="zz")] * 2                  # one callee, not a Func and an Unresolved
    assert not find(g, M.UNRESOLVED)
    nowhere = one(g, M.FUNC, name="nowhere")                     # Clang's implicit FunctionDecl (audit5)
    assert g.nodes[nowhere]["implicit"] is True and (g.nodes[nowhere]["line"], g.nodes[nowhere]["col"]) == (4, 22)
    facts = {f["name"]: f["calls"] for f in facts_from_graph(g, "main.c")}
    assert facts == {"a": ["later"], "later": [], "b": ["zz", "zz"], "c": ["nowhere"]}


def test_project_links_an_implicit_call_to_another_units_definition(tmp_path):
    from orionparser.graph.project import merge_graphs
    x = graph_of(tmp_path, "int use(void) { return helper(); }\n", name="x.c", lenient=True)
    y = graph_of(tmp_path, "int helper(void) { return 1; }\n", name="y.c")
    g = merge_graphs([x, y])
    call = one(g, M.CALL, callee_name="helper")
    assert out(g, call, M.CALL_LAYER) == [("y.c::helper", {"layer": "call", "certainty": "direct"})]
    assert g.nodes[call]["linked"] is True and not find(g, M.UNRESOLVED)


def test_single_designator_is_comparable_and_conditional_folds(tmp_path):
    g = graph_of(tmp_path, """\
        int g(void);
        int f(void) { int a[3] = { [1 ?: 0] = g() }; return a[1]; }
        enum { E = 0 ?: 5, F = 2 ? 7 : 9 };
        """)
    assert not any(d.get("reordered") for _, d in g.nodes(data=True))
    assert (g.nodes[var(g, "E")]["value"], g.nodes[var(g, "F")]["value"]) == (5, 7)
    facts, = facts_from_graph(g, "main.c")
    assert facts["calls"] == ["g"] and facts["problems"] == []


def test_excess_initializers_are_marked(tmp_path):
    g = graph_of(tmp_path, """\
        int f(void); int g(void); int h(void);
        struct P { int x, y; };
        void i13(void) { int a[2] = { f(), g(), h() }; (void)a; }
        void i15(void) { int a[2][2] = { f(), g(), h() }; (void)a; }
        """)
    excess = [g.nodes[n]["text"] for n, d in g.nodes(data=True) if d.get("excess")]
    assert excess == ["h()"]                                     # i15 fills 4 slots by brace elision
    facts = {f["name"]: (f["calls"], f["syntactic_calls"]) for f in facts_from_graph(g, "main.c")}
    assert facts == {"i13": (["f", "g"], ["f", "g", "h"]), "i15": (["f", "g", "h"], ["f", "g", "h"])}


def test_static_typedef_name_declares_nothing_in_gnu_mode(tmp_path):
    g = graph_of(tmp_path, "typedef int T;\nvoid q(void) { static T; }\n")
    assert validate_graph(g) == []
    with pytest.raises(CParseError):
        CPipeline().parse("typedef int T;\nvoid q(void) { static T; }\n")


def test_i_input_errors_point_at_the_original_file(tmp_path):
    path = tmp_path / "bad.i"
    path.write_text('# 1 "orig.c"\nint a;\n# 40 "orig.c"\nint f( {\n', encoding="utf-8")
    with pytest.raises(ValueError) as failure:
        analyze_c_unit(path, root=tmp_path)
    assert str(failure.value).startswith("orig.c:40:")


# -- audit 3 ---------------------------------------------------------------------------------
def test_excess_initializers_follow_c17_6_7_9(tmp_path):
    g = graph_of(tmp_path, """\
        int f(void);
        struct P { int a, b; };
        union U { int i; char c; };
        void excess(void) { int x = { 1, f() }; }
        void elided(void) { struct P ps[2] = { 1, 2, 3, 4, f() }; }
        void strings(void) { char s[2] = "ab"; char t[2][3] = { "ab", "cd", f() }; }
        void unions(void) { union U u = { 1, f() }; union U v = { .c = 2, f() }; }
        void fits(void) { struct P ps[2] = { 1, 2, 3, f() }; int a[] = { f(), f() }; }
        """)
    facts = {f["name"]: f for f in facts_from_graph(g, "main.c")}
    for name in ("excess", "elided", "strings", "unions"):
        assert facts[name]["calls"] == [] and "f" in facts[name]["syntactic_calls"], name
    assert facts["fits"]["calls"] == facts["fits"]["syntactic_calls"] == ["f", "f", "f"]
    a = var(g, "a", role="local")
    assert g.nodes[a]["array_lengths"] == [2]            # int a[] = { f(), f() }: completed from the initializer
    assert validate_graph(g) == []


def test_labels_and_cases_followed_by_a_declaration(tmp_path):
    text = """\
        int f(int x)
        {
        top:
          int y = x;
          switch (x) { case 1: int z = 2; return z; default: int w = 3; return w; }
          if (y) goto top;
          return y;
        }
        """
    g = graph_of(tmp_path, text)                         # GNU mode (and C23) accepts them
    assert validate_graph(g) == [] and len(find(g, M.LABEL)) == 1
    with pytest.raises(CParseError):
        CPipeline().parse("int f(int x) { top: int y = x; return y; }")   # strict C17 rejects at the old place
    with pytest.raises(CParseError):
        CPipeline().parse("int f(int x) { switch (x) { case 1: int z = 2; } return 0; }")


def test_static_assert_in_for_init_rejected(tmp_path):
    # Clang 18 rejects it in every mode ("expected identifier or '('" at the keyword; C17 6.8.5p3), as Orion does
    source = 'void f(void) { for (_Static_assert(1, "one"); ;) break; }\n'
    for gnu in (True, False):
        with pytest.raises(CParseError) as error:
            CPipeline().parse_with_positions(source, gnu_extensions=gnu)
        assert (error.value.line, error.value.column) == (1, 21)


def test_preprocessed_file_with_define_lines(tmp_path):
    path = tmp_path / "m.i"
    path.write_text('# 1 "m.c"\n#define N 3\nint a[3];\n#undef N\nint f(void) { return 3; }\n',
                    encoding="utf-8", newline="\n")
    (tmp_path / "m.c").write_text("#define N 3\nint a[N];\n#undef N\nint f(void) { return 3; }\n", encoding="utf-8")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert validate_graph(g) == [] and len(find(g, M.FUNC, name="f")) == 1


def test_unusable_orion_cpp_is_an_error(monkeypatch):
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    monkeypatch.setenv("ORION_CPP", "no-such-preprocessor-xyz")
    with pytest.raises(PreprocessorNotFound, match="ORION_CPP=.*cannot be used"):
        select_preprocessor()


def _cpp_available():
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


@pytest.mark.skipif(not _cpp_available(), reason="needs a C preprocessor")
def test_src_text_stops_at_the_macro_holding_the_last_token(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "conformance"))
    from check_c_source_text import Sources, check_graph
    from collections import Counter
    source = tmp_path / "m.c"
    source.write_text("#define B 5\n#define ON (1U)\n#define MASK (0x03U)\ntypedef unsigned char u8;\n"
                      "u8 st, raw, m;\nint f(int s) {\n  if (s >= B) s -= B;\n"
                      "  if (st == ON) { m = (u8)(raw & MASK); }\n  return s;\n}\n", encoding="utf-8")
    g = build_c_graph(analyze_c_unit(source, root=tmp_path), root=tmp_path)
    conds = sorted(g.nodes[v]["src_text"] for s in find(g, M.SEL, type="if")
                   for v, d in out(g, s, M.AST) if d["role"] == "cond")
    assert conds == ["s >= B", "st == ON"]
    stats, samples = Counter(), []
    check_graph(g, Sources(), stats, samples, "m.c")
    assert samples == []
