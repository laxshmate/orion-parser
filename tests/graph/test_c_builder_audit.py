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
from check_c_graph import HIDDEN_BOUND, REORDERED, compare, facts_from_graph  # noqa: E402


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
    assert g.nodes[width]["type"] == "Sizeof" and g.nodes[var(g, "b", role="field")]["bit_width"] is None
    typedef = one(g, M.TYPE, name="T", category="typedef")
    (bound, edge), = out(g, typedef, M.AST, role="size")
    assert g.nodes[bound]["callee_name"] == "dim2" and edge["derivation"] == "[]"
    sizeof = one(g, M.OPE, type="Sizeof", operand_type="int [dim(n + 1)]")
    assert [g.nodes[v]["callee_name"] for v, _ in out(g, sizeof, M.AST, role="size")] == ["dim"]
    # Clang 18.1.8 lists exactly these calls for this body (StaticAssertDecl, EnumConstantDecl,
    # FieldDecl width, TypedefDecl's VariableArrayType, sizeof's VLA bound).
    facts, = facts_from_graph(g, "main.c")
    assert facts["calls"] == ["f", "f", "f", "dim2", "dim"] and facts["incomparable"] == []


def test_vla_declarator_and_reordered_initializers_are_not_comparable(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int); int g(int); int dim(int);
        struct P { int a, b, c; };
        int vla(int n) { int a[dim(n)]; return sizeof a; }
        int reorder(void) { struct P s = { .b = f(1), .a = g(2) }; return s.a; }
        int override(void) { struct P s = { .a = f(1), .a = g(2) }; return s.a; }
        int ordered(void) { struct P s = { .a = f(1), .c = g(2) }; int x[3] = { [0] = f(3), g(4) }; return s.a + x[0]; }
        """)
    facts = {f["name"]: f for f in facts_from_graph(g, "main.c")}
    assert facts["vla"]["incomparable"] == [HIDDEN_BOUND]
    assert facts["reorder"]["incomparable"] == [REORDERED]
    assert facts["override"]["incomparable"] == [REORDERED]
    assert facts["ordered"]["incomparable"] == []
    lists = {g.nodes[n]["text"]: g.nodes[n].get("reordered", False) for n in find(g, M.INIT, type="list")}
    assert lists["{ .b = f(1), .a = g(2) }"] is True and lists["{ .a = f(1), .c = g(2) }"] is False
    # compare() does not count an incomparable function as a match: it is reported separately
    expected = [{"name": n, "calls": [], "counts": dict.fromkeys(["if", "switch", "case", "default", "for",
                                                                    "while", "do"], 0)} for n in facts]
    skipped = []
    mismatches = compare(expected, list(facts.values()), skipped)
    assert sorted(name for name, _ in skipped) == ["override", "reorder", "vla"]
    assert mismatches == [("ordered", "calls", [], ["f", "g", "f", "g"])]


# -- 4. unresolved types and values that are not solved -----------------------------
def test_unresolved_types_and_unsolved_values(tmp_path):
    g = graph_of(tmp_path, """\
        struct Undef;
        struct Undef *p;
        extern struct Opaque o;
        int use(struct Missing *m) { return m->field; }
        enum { A = sizeof(int), B };
        struct W { unsigned w : sizeof(int); unsigned k : 3; };
        __typeof__(1) t;
        int n = 0x10;
        """)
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
    assert [(g.nodes[v]["kind"], g.nodes[v]["reason"]) for v in typeof] == [(M.UNRESOLVED, M.REASON_TYPEOF)]
    # values are given only when solved: no guessing
    assert "value" not in g.nodes[var(g, "A")] and "value" not in g.nodes[var(g, "B")]
    assert g.nodes[var(g, "w", role="field")]["bit_width"] is None
    assert g.nodes[var(g, "k", role="field")]["bit_width"] == 3
    assert g.nodes[one(g, M.NUM, raw="0x10")]["value"] == 16
    assert validate_graph(g) == []


# -- 5. GNU forms ----------------------------------------------------------------------
def test_gnu_conditional_case_range_and_types_compatible(tmp_path):
    for snippet in ("int f(int x) { return x ?: 1; }",
                    "int f(int x) { switch (x) { case 1 ... 3: return 1; } return 0; }",
                    "int f(void) { return __builtin_types_compatible_p(int, long); }"):
        with pytest.raises(CParseError):
            CPipeline().parse(snippet)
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
        """)
    assert [g.nodes[v]["type"] for v in (var(g, "counter"), var(g, "total"))] == ["int", "int"]
    assert g.nodes[one(g, M.FUNC, name="twice")]["ret_type"] == "int"
    params = {g.nodes[v]["name"]: g.nodes[v]["type"] for v in find(g, M.VAR, role="param")}
    assert params == {"a": "int", "b": "char *", "x": "int"}   # undeclared K&R parameters are int
    calls = {g.nodes[c]["callee_name"]: c for c in find(g, M.CALL)}
    assert {n: g.nodes[c]["resolved"] for n, c in calls.items()} == {
        "twice": "direct", "later": "implicit", "getch": "implicit"}
    for name in ("later", "getch"):
        (target, edge), = out(g, calls[name], M.CALL_LAYER)
        assert (g.nodes[target]["kind"], g.nodes[target]["reason"], edge["certainty"]) == (
            M.UNRESOLVED, M.REASON_IMPLICIT, "unresolved")
    # §6.1: an identifier callee not bound to an object is a direct call, implicit ones included
    facts = {f["name"]: f["calls"] for f in facts_from_graph(g, "main.c")}
    assert facts["main"] == ["twice", "later", "getch"]
    assert [f for f in facts] == ["twice", "old", "main", "later"]
