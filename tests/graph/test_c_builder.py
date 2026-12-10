"""C property graph: nodes and edges per construct (docs/specs/c-property-graph-spec.md §5, §6).

Every expectation was derived by hand from the C text, not copied from the builder's output.
"""
import json
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.graph.project import merge_graphs
from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
from orionparser.languages.c.source_map import analyze_c_unit


def graph_of(tmp_path, text, name="main.c", lenient=False, tolerant=False):
    """Parse ``text`` as the .i of ``name``; the original is written too, so columns can be found."""
    path = tmp_path / (Path(name).stem + ".i")
    path.write_text(f'# 1 "{name}"\n' + textwrap.dedent(text), encoding="utf-8", newline="\n")
    (tmp_path / name).write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    return build_c_graph(analyze_c_unit(path, root=tmp_path, lenient=lenient, tolerant=tolerant), root=tmp_path)


def find(g, kind, **attrs):
    return [n for n, d in g.nodes(data=True) if d["kind"] == kind and all(d.get(k) == v for k, v in attrs.items())]


def one(g, kind, **attrs):
    found = find(g, kind, **attrs)
    assert len(found) == 1, (kind, attrs, found)
    return found[0]


def out(g, node, layer, **attrs):
    """[(target, edge data)] of one layer, ast children ordered by index."""
    edges = [(v, d) for _, v, d in g.out_edges(node, data=True)
             if d["layer"] == layer and all(d.get(k) == val for k, val in attrs.items())]
    if layer == M.AST:
        edges.sort(key=lambda e: e[1]["index"])
    return edges


def child(g, node, role):
    found = [v for v, d in out(g, node, M.AST) if d["role"] == role]
    assert len(found) == 1, (node, role, found)
    return found[0]


def ref(g, use):
    targets = [v for v, _ in out(g, use, M.REF)]
    assert len(targets) == 1
    return targets[0]


def var(g, name, **attrs):
    return one(g, M.VAR, name=name, **attrs)


# -- declarators -------------------------------------------------------------------
def test_declarators_pointer_array_function_pointer(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int a; };
        int *p;
        int m[3][4];
        int (*fp)(int, char *);
        int *(*table[2])(char);
        struct S **pp;
        """)
    assert g.nodes[var(g, "p")]["type"] == "int *" and g.nodes[var(g, "p")]["pointer_depth"] == 1
    m = g.nodes[var(g, "m")]
    assert (m["type"], m["array_dims"], m["pointer_depth"]) == ("int [3][4]", ["3", "4"], 0)
    fp = g.nodes[var(g, "fp")]
    assert (fp["type"], fp["pointer_depth"], fp["array_dims"]) == ("int (*)(int, char *)", 1, [])
    table = g.nodes[var(g, "table")]
    # array of 2 pointers to function (char) returning int *
    assert (table["type"], table["array_dims"], table["pointer_depth"]) == ("int *(*[2])(char)", ["2"], 2)
    pp = var(g, "pp")
    struct = one(g, M.TYPE, name="S", category="struct")
    assert out(g, pp, M.TYPE_LAYER) == [(struct, {"layer": "type", "relation": "pointer-to"})]
    assert g.nodes[pp]["pointer_depth"] == 2
    assert pp == "main.c::pp" and struct == "main.c::struct S"


def test_initializer_designated_and_compound_literal(tmp_path):
    g = graph_of(tmp_path, """\
        struct P { int x, y; };
        int one = 1 + 2;
        struct P p = { .y = 2, .x = 1 };
        int arr[4] = { [2] = 7 };
        int f(void) { struct P *q = &(struct P){ 3, 4 }; return q->y; }
        """)
    init = child(g, var(g, "one"), "init")
    assert g.nodes[init]["kind"] == M.OPE and g.nodes[init]["name"] == "+"
    items = child(g, var(g, "p"), "init")
    assert g.nodes[items]["kind"] == M.INIT and g.nodes[items]["type"] == "list"
    designators = [v for v, _ in out(g, items, M.AST)]
    assert [(g.nodes[d]["type"], g.nodes[d]["name"]) for d in designators] == [("field", "y"), ("field", "x")]
    assert g.nodes[child(g, designators[0], "value")]["raw"] == "2"
    index = [v for v, _ in out(g, child(g, var(g, "arr"), "init"), M.AST)][0]
    assert g.nodes[index]["type"] == "index"
    assert g.nodes[child(g, index, "index")]["raw"] == "2" and g.nodes[child(g, index, "value")]["raw"] == "7"
    address = child(g, var(g, "q"), "init")
    assert g.nodes[address]["name"] == "&"
    literal = child(g, address, "operand")
    assert (g.nodes[literal]["type"], g.nodes[literal]["name"]) == ("CompoundLiteral", "(struct P)")
    elements = [g.nodes[v]["raw"] for v, _ in out(g, child(g, literal, "init"), M.AST)]
    assert elements == ["3", "4"]
    # q->y resolves the member through the pointer to struct P
    member = one(g, M.USE, name="y", access="read")
    assert ref(g, member) == var(g, "y", role="field")


def test_one_operator_one_node(tmp_path):
    g = graph_of(tmp_path, """\
        void f(int b, int c) { int a; a = b + c * 2; }
        """)
    opes = find(g, M.OPE)
    assert sorted(g.nodes[o]["name"] for o in opes) == ["*", "+", "="]
    assign = one(g, M.OPE, name="=")
    assert g.nodes[assign]["type"] == "Assign"
    lhs, plus = child(g, assign, "lhs"), child(g, assign, "rhs")
    assert (g.nodes[lhs]["kind"], g.nodes[lhs]["name"], g.nodes[lhs]["access"]) == (M.USE, "a", "write")
    assert g.nodes[plus]["name"] == "+"
    assert g.nodes[child(g, plus, "lhs")]["name"] == "b"
    times = child(g, plus, "rhs")
    assert g.nodes[times]["name"] == "*"
    assert (g.nodes[child(g, times, "lhs")]["name"], g.nodes[child(g, times, "rhs")]["raw"]) == ("c", "2")
    # The relation is in the edges, not in a string attribute of the operator.
    assert set(g.nodes[assign]) == set(M.COMMON_ATTRS) | {"type", "name", "prefix"}


# -- control flow ------------------------------------------------------------------
def cfg(g, node):
    def label(data):
        return data.get("type", "") if data["kind"] in (M.SEL, M.LOOP, M.JUMP) else data.get("name", "")
    return sorted((g.nodes[v]["kind"], label(g.nodes[v]), d["branch"]) for v, d in out(g, node, M.CFG))


def test_goto_and_label(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int n)
        {
          if (n) goto done;
          n = 1;
        done:
          return n;
        }
        """)
    jump = one(g, M.JUMP, type="goto")
    label = one(g, M.LABEL, name="done")
    assert g.nodes[jump]["label"] == "done"
    assert out(g, jump, M.CFG) == [(label, {"layer": "cfg", "branch": "goto"})]
    # the label is also reached by falling through from `n = 1;`
    assert sorted(d["branch"] for _, _, d in g.in_edges(label, data=True) if d["layer"] == M.CFG) == ["flow", "goto"]
    ret = one(g, M.JUMP, type="return")
    assert cfg(g, ret) == [(M.EXIT, "", "return")]


def test_switch_case_fallthrough_and_break(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int x)
        {
          switch (x) {
          case 1: x++;
          case 2: x--; break;
          }
          return x;
        }
        """)
    switch = one(g, M.SEL, type="switch")
    case1, case2 = sorted(find(g, M.SEL, type="case"), key=lambda n: g.nodes[n]["text"])
    assert cfg(g, switch) == [(M.JUMP, "return", "default"), (M.SEL, "case", "case"), (M.SEL, "case", "case")]
    increment = one(g, M.OPE, name="++")
    assert out(g, increment, M.CFG) == [(case2, {"layer": "cfg", "branch": "fallthrough"})]
    brk = one(g, M.JUMP, type="break")
    assert cfg(g, brk) == [(M.JUMP, "return", "break")]
    assert g.nodes[one(g, M.FUNC, name="f")]["complexity"] == 3   # 2 cases + 1


def test_loops_cfg(tmp_path):
    g = graph_of(tmp_path, """\
        void f(int n)
        {
          for (int i = 0; i < n; i++) { if (i) continue; n--; }
          do n++; while (n < 3);
        }
        """)
    loop = one(g, M.LOOP, type="for")
    update = child(g, loop, "update")
    # true: the first statement of the body; false: the do loop's body (a do starts with its body)
    assert cfg(g, loop) == [(M.OPE, "++", "false"), (M.SEL, "if", "true")]
    branches = {d["branch"] for _, _, d in g.in_edges(update, data=True) if d["layer"] == M.CFG}
    assert branches == {"loop-back", "continue"}
    assert out(g, update, M.CFG) == [(loop, {"layer": "cfg", "branch": "flow"})]
    do = one(g, M.LOOP, type="do")
    body = one(g, M.OPE, name="++", text="n++")
    assert (body, {"layer": "cfg", "branch": "true"}) in out(g, do, M.CFG)
    assert out(g, body, M.CFG) == [(do, {"layer": "cfg", "branch": "flow"})]
    assert cfg(g, do) == [(M.EXIT, "", "false"), (M.OPE, "++", "true")]


# -- calls -------------------------------------------------------------------------
def test_function_pointer_candidate_and_unresolved(tmp_path):
    g = graph_of(tmp_path, """\
        static int h(int x) { return x; }
        struct ops { int (*cb)(int); };
        int g(int);
        int run(int (*fn)(int), struct ops *o)
        {
          int (*p)(int) = h;
          o->cb = g;
          return p(1) + o->cb(2) + fn(3) + (*h)(4) + (h)(5) + undeclared(6);
        }
        """, lenient=True)          # (an implicit function declaration: Clang's lenient tier, spec §12.8)
    calls = {g.nodes[c]["text"]: c for c in find(g, M.CALL)}
    assert {t: g.nodes[c]["resolved"] for t, c in calls.items()} == {
        "p(1)": "funcptr", "o->cb(2)": "funcptr", "fn(3)": "funcptr", "(*h)(4)": "funcptr", "(h)(5)": "direct",
        "undeclared(6)": "implicit"}
    h, gfun = one(g, M.FUNC, name="h"), one(g, M.FUNC, name="g")
    # a candidate edge is an indirect edge (§6.4): resolution, complete (is the candidate set closed?), evidence
    # (where the address was written); `run` is exported and the unit has no main, so what comes in through
    # its parameter `o` is not closed
    assert out(g, calls["p(1)"], M.CALL_LAYER) == [(h, {"layer": "call", "certainty": "candidate", "via": "p",
                                                         "resolution": "indirect", "complete": True,
                                                         "evidence": "main.c:6"})]
    assert out(g, calls["o->cb(2)"], M.CALL_LAYER) == [(gfun, {"layer": "call", "certainty": "candidate",
                                                                "via": "cb", "resolution": "indirect",
                                                                "complete": False, "evidence": "main.c:7"})]
    assert out(g, calls["(*h)(4)"], M.CALL_LAYER) == [(h, {"layer": "call", "certainty": "candidate", "via": "",
                                                            "resolution": "indirect", "complete": True,
                                                            "evidence": "main.c:8"})]
    assert out(g, calls["(h)(5)"], M.CALL_LAYER) == [(h, {"layer": "call", "certainty": "direct"})]
    # nothing is ever assigned to the parameter fn
    (target, edge), = out(g, calls["fn(3)"], M.CALL_LAYER)
    assert g.nodes[target]["kind"] == M.UNRESOLVED and edge["certainty"] == "unresolved"
    assert g.nodes[target]["reason"] == M.REASON_NO_ASSIGNMENT == g.nodes[calls["fn(3)"]]["reason"]
    # an implicit declaration: Clang's implicit FunctionDecl, an implicit Func (spec §6.1, audit5)
    (target, edge), = out(g, calls["undeclared(6)"], M.CALL_LAYER)
    assert (g.nodes[target]["kind"], g.nodes[target]["implicit"], g.nodes[target]["is_definition"]) == (
        M.FUNC, True, False)
    assert edge["certainty"] == "direct"
    assert g.nodes[calls["undeclared(6)"]]["reason"] == M.REASON_IMPLICIT


def test_external_builtin_and_argument_binding(tmp_path):
    g = graph_of(tmp_path, """\
        int ext(int);
        static int twice(int v) { return 2 * v; }
        static int apply(int (*cb)(int), int v) { return cb(v); }
        int main(void) { return apply(twice, ext(1)) + __builtin_expect(1, 1); }
        """)
    resolved = {g.nodes[c]["callee_name"]: g.nodes[c]["resolved"] for c in find(g, M.CALL)}
    assert resolved == {"cb": "funcptr", "apply": "direct", "ext": "external", "__builtin_expect": "builtin"}
    cb_call = one(g, M.CALL, callee_name="cb")
    # `twice` passed as the argument of apply's parameter cb
    assert out(g, cb_call, M.CALL_LAYER) == [(one(g, M.FUNC, name="twice"),
                                              {"layer": "call", "certainty": "candidate", "via": "cb",
                                               "resolution": "indirect", "complete": True,
                                               "evidence": "main.c:4"})]
    assert g.nodes[one(g, M.FUNC, name="__builtin_expect")]["builtin"] is True


def test_variadic_and_va_arg(tmp_path):
    g = graph_of(tmp_path, """\
        typedef __builtin_va_list va_list;
        int sum(int n, ...)
        {
          va_list ap;
          __builtin_va_start(ap, n);
          int s = __builtin_va_arg(ap, int);
          __builtin_va_end(ap);
          return s;
        }
        """)
    assert g.nodes[one(g, M.FUNC, name="sum")]["variadic"] is True
    va_arg = one(g, M.OPE, type="Builtin", name="__builtin_va_arg")
    assert g.nodes[va_arg]["operand_type"] == "int"
    assert g.nodes[child(g, va_arg, "arg")]["name"] == "ap"
    assert {g.nodes[c]["callee_name"]: g.nodes[c]["resolved"] for c in find(g, M.CALL)} == {
        "__builtin_va_start": "builtin", "__builtin_va_end": "builtin"}


def test_generic_selection(tmp_path):
    g = graph_of(tmp_path, """\
        int fi(int); int fd(double);
        int f(int x) { return _Generic(x, int: fi, default: fd)(x); }
        """)
    generic = one(g, M.OPE, type="Generic")
    assert g.nodes[child(g, generic, "operand")]["name"] == "x"
    associations = [(g.nodes[v]["name"], d["association"]) for v, d in out(g, generic, M.AST, role="value")]
    assert associations == [("fi", "int"), ("fd", "default")]
    call = one(g, M.CALL)
    assert g.nodes[call]["resolved"] == "funcptr" and child(g, call, "callee") == generic


# -- types -------------------------------------------------------------------------
def test_struct_union_enum_bitfield_typedef(tmp_path):
    g = graph_of(tmp_path, """\
        enum color { RED, GREEN = 5, BLUE };
        union num { int i; float f; };
        struct flags { unsigned ready : 1; unsigned mode : 3; union num value; struct { int inner; }; };
        typedef struct flags flags_t;
        flags_t global_flags;
        int pick(flags_t *p) { return p->inner + BLUE; }
        """)
    enum = one(g, M.TYPE, name="color", category="enum")
    members = [(g.nodes[v]["name"], g.nodes[v].get("value")) for v, _ in out(g, enum, M.TYPE_LAYER)]
    assert members == [("RED", 0), ("GREEN", 5), ("BLUE", 6)]
    union = one(g, M.TYPE, name="num", category="union")
    assert [g.nodes[v]["name"] for v, _ in out(g, union, M.TYPE_LAYER, relation="member")] == ["i", "f"]
    struct = one(g, M.TYPE, name="flags", category="struct")
    widths = {g.nodes[v]["name"]: g.nodes[v]["bit_width"] for v, _ in out(g, struct, M.TYPE_LAYER, relation="member")}
    assert widths == {"ready": 1, "mode": 3, "value": None, "": None}
    value = var(g, "value", role="field")
    assert out(g, value, M.TYPE_LAYER) == [(union, {"layer": "type", "relation": "of"})]
    typedef = one(g, M.TYPE, name="flags_t", category="typedef")
    assert out(g, typedef, M.TYPE_LAYER) == [(struct, {"layer": "type", "relation": "alias", "pointer_depth": 0})]
    assert out(g, var(g, "global_flags"), M.TYPE_LAYER) == [(typedef, {"layer": "type", "relation": "of"})]
    # p->inner goes through the typedef and the anonymous struct member; BLUE is the enumerator
    assert ref(g, one(g, M.USE, name="inner")) == var(g, "inner", role="field")
    assert ref(g, one(g, M.USE, name="BLUE")) == var(g, "BLUE", role="enumerator")


# -- names -------------------------------------------------------------------------
def test_shadowing_tags_labels_and_knr(tmp_path):
    g = graph_of(tmp_path, """\
        int x;
        struct x { int x; };
        int old(a, b) int a; char *b; { return a; }
        int f(void)
        {
          struct x s;
          int y = x;
          {
            int x = 2;
            y = x;
            int g(int);
            y = g(x);
          }
          x: s.x = x;
          return y;
        }
        """)
    outer = var(g, "x", role="global")
    inner = var(g, "x", role="local")
    field = var(g, "x", role="field")
    uses = sorted(find(g, M.USE, name="x"), key=lambda u: (g.nodes[u]["line"], u))
    targets = [(g.nodes[u]["line"], ref(g, u)) for u in uses]
    assert targets == [(7, outer), (10, inner), (12, inner), (14, field), (14, outer)]
    assert one(g, M.LABEL, name="x") and one(g, M.TYPE, name="x", category="struct")
    assert ref(g, one(g, M.USE, name="g")) == one(g, M.FUNC, name="g")
    assert g.nodes[one(g, M.CALL, callee_name="g")]["resolved"] == "external"
    # K&R parameters get their types from the declaration list
    params = [(g.nodes[v]["name"], g.nodes[v]["type"]) for v, _ in out(g, one(g, M.FUNC, name="old"), M.AST,
                                                                          role="param")]
    assert params == [("a", "int"), ("b", "char *")]


# -- data flow ---------------------------------------------------------------------
def reaching(g, use):
    return sorted(g.nodes[u]["line"] for u, _, d in g.in_edges(use, data=True) if d["layer"] == M.DFG)


def test_reaching_definitions_merge_and_loop(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int c)
        {
          int x = 0;
          if (c)
            x = 1;
          else
            x = 2;
          int i = 0;
          while (i < c)
            i = i + 1;
          int *p = &c;
          return x + i;
        }
        """)
    xs = [u for u in find(g, M.USE, name="x", access="read")]
    assert [reaching(g, u) for u in xs] == [[5, 7]]       # not the initializer on line 3
    i_reads = sorted(find(g, M.USE, name="i", access="read"), key=lambda u: (g.nodes[u]["line"], g.nodes[u]["text"]))
    # the condition (line 9) sees the initializer and the loop body; `i + 1` (line 10) as well; return after the loop
    assert [reaching(g, u) for u in i_reads] == [[8, 10], [8, 10], [8, 10]]
    edge = next(d for _, _, d in g.in_edges(xs[0], data=True) if d["layer"] == M.DFG)
    assert edge["var"] == var(g, "x")
    assert g.nodes[var(g, "c")].get("address_taken") is True
    assert g.nodes[var(g, "x")].get("address_taken") is None


# -- locations ---------------------------------------------------------------------
def test_every_node_has_file_and_line(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int a; };
        int f(struct S *s) { if (s->a) return ({ int t = 1; t; }); for (;;) break; return 0; }
        """)
    assert validate_graph(g) == []
    assert all(isinstance(d["line"], int) and d["line"] >= 1 and d["file"] for _, d in g.nodes(data=True))
    assert g.nodes[one(g, M.ENTRY)]["line"] == 2 and g.nodes[one(g, M.EXIT)]["line"] == 2
    assert g.nodes[one(g, M.FILE)]["line"] == 1
    # the GNU statement expression's declaration is part of the cfg before the return
    t = var(g, "t")
    assert any(d["layer"] == M.CFG for _, _, d in g.in_edges(t, data=True))
    broken = build_c_graph(analyze_c_unit(next(tmp_path.glob("*.i")), root=tmp_path), root=tmp_path)
    broken.add_node("bad", kind=M.USE)
    assert validate_graph(broken) == ["bad: missing file, line, col, end_line, text, variants, from_macro, "
                                      "in_system_header, src_text, src_text_exact"]


def test_counts_and_direct_calls_read_from_graph(tmp_path):
    """The §11 facts: (g)(x) and __builtin_expect count, (*g)(x) does not; preorder with duplicates."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "conformance"))
    from check_c_graph import facts_from_graph
    g = graph_of(tmp_path, """\
        int a(int, int); int b(int); int c(void);
        int n(int x)
        {
          a(b(c()), (*b)(c()));
          switch (x) { case 1: do x++; while (x < 3); default: break; }
          return (b)(x) + __builtin_expect(x, 1) + c();
        }
        """)
    facts = [{k: f[k] for k in ("name", "calls", "counts", "problems", "syntactic_calls")}
             for f in facts_from_graph(g, "main.c")]
    calls = ["a", "b", "c", "c", "b", "__builtin_expect", "c"]
    assert facts == [{"name": "n", "calls": calls,
                      "counts": {"if": 0, "switch": 1, "case": 1, "default": 1, "for": 0, "while": 0, "do": 1},
                      "problems": [], "syntactic_calls": calls}]


def preprocessor_available():
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


def _external_cpp():
    from orionparser.languages.c import preprocess
    try:
        return preprocess.select_external_preprocessor().name
    except PreprocessorNotFound:
        return None


@pytest.mark.parametrize("cpp", ["orion-cpp", "external"])
def test_macro_origin_and_variants_on_nodes(tmp_path, monkeypatch, cpp):
    if cpp == "external":
        name = _external_cpp()
        if name is None:
            pytest.skip("no external C preprocessor")
        monkeypatch.setenv("ORION_CPP", name)       # the inferred origins of the external preprocessors
    (tmp_path / "m.c").write_text(textwrap.dedent("""\
        #define LIMIT 10
        #define TWICE(v) ((v) * 2)
        int f(int b)
        {
        #ifdef FAST
            return 0;
        #else
            return TWICE(b) + LIMIT;
        #endif
        }
        """), encoding="utf-8", newline="\n")
    unit = analyze_c_unit(tmp_path / "m.c", root=tmp_path)
    g = build_c_graph(unit, root=tmp_path)
    ten = one(g, M.NUM, raw="10")
    b = one(g, M.USE, name="b")
    if cpp == "external":
        # inferred: the candidates of the line, the column not found
        assert g.graph["provenance"] == "inferred"
        assert (g.nodes[ten]["line"], g.nodes[ten]["col"], g.nodes[ten]["from_macro"]) == (8, 0, ["TWICE", "LIMIT"])
        assert (g.nodes[b]["line"], g.nodes[b]["col"], g.nodes[b]["from_macro"]) == (8, 18, [])
    else:
        # recorded: 10 comes from LIMIT at 8:23; b is written in TWICE's argument at 8:18, seen at TWICE (8:12)
        assert g.graph["provenance"] == "recorded"
        assert (g.nodes[ten]["line"], g.nodes[ten]["col"], g.nodes[ten]["from_macro"]) == (8, 23, ["LIMIT"])
        assert (g.nodes[ten]["spelling_line"], g.nodes[ten]["spelling_col"]) == (1, 15)
        assert (g.nodes[b]["line"], g.nodes[b]["col"], g.nodes[b]["from_macro"]) == (8, 12, ["TWICE"])
        assert (g.nodes[b]["spelling_line"], g.nodes[b]["spelling_col"], g.nodes[b]["from_arg"]) == (8, 18, True)
    assert g.nodes[ten]["variants"] == ["!FAST"]
    macros = {g.nodes[m]["name"]: g.nodes[m] for m in find(g, M.MACRO)}
    assert macros["TWICE"]["params"] == ["v"] and macros["LIMIT"]["line"] == 1
    file_node = one(g, M.FILE, file="m.c")
    assert g.nodes[file_node]["inactive_regions"] == [{"start_line": 6, "end_line": 6, "condition": "FAST"}]
    assert g.graph["preprocessor"]["name"] != "none"
    assert validate_graph(g) == []


# -- project and CLI ---------------------------------------------------------------
def test_project_merge_links_declaration_to_definition(tmp_path):
    a = graph_of(tmp_path, """\
        int helper(int);
        static int local(void) { return 1; }
        int main(void) { return helper(local()); }
        """, name="a.c")
    b = graph_of(tmp_path, """\
        static int local(void) { return 2; }
        int helper(int v) { return v + local(); }
        """, name="b.c")
    g = merge_graphs([a, b])
    helper = one(g, M.FUNC, name="helper")
    assert helper == "b.c::helper" and g.nodes[helper]["is_definition"] is True
    call = one(g, M.CALL, callee_name="helper")
    assert g.nodes[call]["resolved"] == "direct"
    assert out(g, call, M.CALL_LAYER) == [(helper, {"layer": "call", "certainty": "direct"})]
    assert sorted(find(g, M.FUNC, name="local")) == ["a.c::local", "b.c::local"]
    assert len(find(g, M.FILE)) == 2 and validate_graph(g) == []


def test_cli_analyze_c(tmp_path):
    source = tmp_path / "prog.i"
    source.write_text('# 1 "prog.c"\nint add(int a, int b) { int s = a + b; return s; }\n'
                      'int main(void) { int x = add(1, 2); return x; }\n', encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "orionparser", "analyze", "--all", str(source)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["call_tree"] == {"functions": ["add", "main"], "calls": [["main", "add"]],
                                 "call_details": [{"caller": "main", "callee": "add", "certainty": "direct",
                                                   "line": 2}]}
    assert data["preprocessor"] == {"name": "none"}      # a .i is not preprocessed again
    assert data["data_flow"]["variables"]["add.s"] == {"name": "s", "scope": "add", "definitions": [1],
                                                       "usages": [1]}
    assert ["add.a", "add.s", "add"] in data["data_flow"]["flows"]
    assert [f["name"] for f in data["symbols"]["functions"]] == ["add", "main"]
    bad = tmp_path / "bad.i"
    bad.write_text('# 1 "bad.c"\nint f( {\n', encoding="utf-8")
    failed = subprocess.run([sys.executable, "-m", "orionparser", "analyze", "--strict", str(tmp_path)],
                            capture_output=True, text=True, encoding="utf-8")
    assert failed.returncode == 1 and "[FAIL]" in failed.stderr
    listed = json.loads(failed.stdout)   # the good file is still reported, then the merged summary
    assert [entry["file"] for entry in listed] == [str(source), "(cross-file merged)"]


def test_gnu_forms_accepted_only_in_gnu_mode(tmp_path):
    from orionparser.languages.c.pipeline import CPipeline
    from orionparser.languages.c_family import CParseError
    text = """\
        struct E {};
        int f(int i)
        {
          static void *table[] = { &&one, &&two };
          int r[4] = { [0 ... 3] = 1 };
          struct E e = {};
          goto *table[i];
        one:
          return r[0];
        two:
          return 2;
        }
        """
    for snippet in ("struct E {};", "int r[4] = {};", "int x[4] = { [0 ... 3] = 1 };",
                    "void f(void) { void *p = &&l; l: goto *p; }", "int a;;"):
        with pytest.raises(CParseError):
            CPipeline().parse(snippet)          # strict C17 still rejects every GNU form
    g = graph_of(tmp_path, text)
    jump = one(g, M.JUMP, type="goto")
    assert g.nodes[jump]["label"] == "*"
    labels = {g.nodes[v]["name"]: d["branch"] for v, d in out(g, jump, M.CFG)}
    assert labels == {"one": "goto", "two": "goto"}
    address = [ref(g, u) for u in find(g, M.USE, access="addr")]
    assert sorted(g.nodes[a]["name"] for a in address) == ["one", "two"]
    assert g.nodes[one(g, M.TYPE, name="E")]["is_complete"] is True
    assert validate_graph(g) == []


def _dfg(g):
    """{(source kind, name, access, line), (target name, access, line)} of the dfg edges."""
    def describe(n):
        d = g.nodes[n]
        return (d["kind"], d.get("name"), d.get("access"), d["line"])
    return {(describe(u), describe(v)) for u, v, d in g.edges(data=True) if d["layer"] == M.DFG}


def test_gnu_asm_statement_operands_and_data_flow(tmp_path):
    """GNU asm (spec §12.1): an Asm node whose ast children are the output then the input expressions;
    outputs are written ("+" read and written), inputs read, in the dfg."""
    g = graph_of(tmp_path, """\
        int f(int c, int v, int *p)
        {
          int o;
          __asm__ __volatile__("op %0, %1" : "+r"(c), [out] "=r"(o) : "r"(v + 1), "m"(*p) : "cc", "memory");
          return c + o;
        }
        """)
    asm = one(g, M.ASM)
    d = g.nodes[asm]
    assert (d["type"], d["line"], d["col"], d["keyword"], d["qualifiers"]) == ("statement", 4, 3, "__asm__", ["volatile"])
    assert (d["template"], d["outputs"], d["inputs"], d["clobbers"], d["labels"], d["basic"]) == (
        '"op %0, %1"', ['"+r"', '[out] "=r"'], ['"r"', '"m"'], ['"cc"', '"memory"'], [], False)
    roles = [(e["role"], g.nodes[v]["kind"], g.nodes[v].get("name"), g.nodes[v].get("access"))
             for v, e in out(g, asm, M.AST)]
    assert roles == [("output", "Use", "c", "readwrite"), ("output", "Use", "o", "write"),
                     ("input", "Ope", "+", None), ("input", "Ope", "*", None)]
    flows = _dfg(g)
    # c: the parameter reaches the asm (read and written there), the asm's write reaches the return
    assert (("Var", "c", None, 1), ("Use", "c", "readwrite", 4)) in flows
    assert (("Use", "c", "readwrite", 4), ("Use", "c", "read", 5)) in flows
    assert (("Var", "c", None, 1), ("Use", "c", "read", 5)) not in flows      # killed by the asm's write
    # o: written by the asm only (no initializer), read by the return
    assert (("Use", "o", "write", 4), ("Use", "o", "read", 5)) in flows
    # the inputs are read at the asm: v from its parameter, p for *p
    assert (("Var", "v", None, 1), ("Use", "v", "read", 4)) in flows
    assert (("Var", "p", None, 1), ("Use", "p", "read", 4)) in flows
    cfg = [(g.nodes[u]["kind"], g.nodes[v]["kind"], e["branch"]) for u, v, e in g.edges(data=True) if e["layer"] == M.CFG]
    assert ("Asm", "Jump", "flow") in cfg and ("Var", "Asm", "flow") in cfg
    assert validate_graph(g) == []


def test_gnu_asm_goto_labels_and_other_forms(tmp_path):
    """asm goto: a goto cfg edge to each label plus the fall-through; basic asm, `__asm volatile`, `asm volatile`
    (GNU mode only), file-scope asm; an asm label of a declarator is no node (as before)."""
    from orionparser.languages.c.pipeline import CPipeline
    from orionparser.languages.c_family import CParseError
    g = graph_of(tmp_path, """\
        __asm__(".globl marker");
        extern int real(void) __asm__("real_name");
        int f(int x)
        {
          register int r __asm__("ebx") = x;
          __asm__ goto("" : : "r"(x) : : out, done);
          __asm volatile("nop");
          asm volatile("" : "+r"(r));
          __asm__("nop");
          return r;
        out:
          return 0;
        done:
          return 1;
        }
        """)
    asms = sorted((g.nodes[n]["line"], g.nodes[n]["type"], g.nodes[n]["keyword"], tuple(g.nodes[n]["qualifiers"]),
                   g.nodes[n]["basic"]) for n in find(g, M.ASM))
    assert asms == [(1, "file", "__asm__", (), True), (6, "statement", "__asm__", ("goto",), False),
                    (7, "statement", "__asm", ("volatile",), True), (8, "statement", "asm", ("volatile",), False),
                    (9, "statement", "__asm__", (), True)]
    goto = one(g, M.ASM, line=6)
    assert g.nodes[goto]["labels"] == ["out", "done"]
    edges = sorted((g.nodes[v]["kind"], g.nodes[v].get("name"), e["branch"]) for v, e in out(g, goto, M.CFG))
    assert edges == [("Asm", None, "flow"), ("Label", "done", "goto"), ("Label", "out", "goto")]
    assert g.nodes[one(g, M.FUNC, name="f")]["complexity"] == 1         # asm goto is no branch point (spec 6.2, as goto)
    assert g.nodes[one(g, M.FUNC, name="real")]["is_definition"] is False
    assert [g.nodes[v]["name"] for v in find(g, M.VAR, name="r")] == ["r"]
    assert validate_graph(g) == []
    CPipeline().parse("void f(void) { __asm__ __volatile__(\"nop\"); } int g(void) __asm__(\"h\");")  # C17 too
    CPipeline().parse("void f(void) { int asm = 1; asm = 2; }")       # strict C17: `asm` is an identifier
    with pytest.raises(CParseError):
        CPipeline().parse("void f(void) { asm volatile(\"nop\"); }")
    with pytest.raises(CParseError):
        CPipeline().parse_with_positions("void f(void) { __asm__ volatile volatile(\"\"); }", gnu_extensions=True)
    with pytest.raises(CParseError):
        CPipeline().parse_with_positions("void f(void) { __asm__(\"\" : : : : l); l:; }", gnu_extensions=True)


@pytest.mark.parametrize("snippet", [
    # an asm where no grammar takes one (Clang rejects every one of these; tests/conformance/c_cases/c1x, c2x)
    "int f(void) { return __asm__(\"x\") 1; }",
    "int g(int); int f(void) { return g(__asm__(\"x\") 1); }",
    "int f(void) { int y = __asm__(\"x\") 2; return y; }",
    "void f(int n) { while (__asm__(\"\") n) n--; }",
    "void f(int n) { if (__asm__(\"\") n) n--; }",
    "void f(void) { for (__asm__(\"nop\"); ;) break; }",
    "void g(int a __asm__(\"x\"));",
    "struct s { int a __asm__(\"x\"); };",
    "int f(void) __asm__(\"g\") { return 0; }",
    "void f(void) { __attribute__((unused)) __asm__(\"nop\"); }",
    "extern int r __asm__ volatile (\"rr\");",
    "extern int r __asm__ goto (\"rr\");",
    "int f(void) { register int r __asm__ volatile (\"ebx\") = 0; return r; }",
    "int asm = 1;",
    "void f(void (*asm)(const char *)) { asm(\"nop\"); }",
    "void f(void) { { int asm = 0; (void)asm; } asm(\"nop\"); }",
    # operands, constraints, template (Clang's Sema checks that need no target)
    "void f(int a) { __asm__(\"\" : \"=r\"(a + 1)); }",
    "void f(int a, int c) { __asm__(\"\" : \"=r\"(c ? a : c)); }",
    "void f(long a) { __asm__(\"\" : \"=r\"((int)a)); }",
    "void f(int a) { __asm__(\"\" : \"=r\"(a = 1)); }",
    "void f(int a) { __asm__(\"\" : \"r\"(a)); }",
    "void f(int a) { __asm__(\"\" : : \"=r\"(a)); }",
    "void f(int a) { __asm__(\"\" : : \"+r\"(a)); }",
    "void f(int a) { __asm__(\"%5\" : \"=r\"(a)); }",
    "void f(int a) { __asm__(\"%=\" \"%2\" : \"=r\"(a) : \"r\"(a)); }",
    "void f(int a) { __asm__(\"%\\x35\" : : \"r\"(a)); }",
    "void f(int a) { __asm__(\"%\" : : \"r\"(a)); }",
    "void f(int a) { __asm__(\"%q\" : : \"r\"(a)); }",
    "void f(int a) { __asm__(\"%[nope]\" : [x] \"=r\"(a)); }",
    "void f(int a) { __asm__(\"\" : [x] \"=r\"(a) : [x] \"r\"(a)); }",
    "void f(void) { __asm__ goto(\"\" : : : : L, L); L:; }",
    "void f(void) { __asm__(L\"nop\"); }",
    "void f(void) { __asm__(u8\"nop\"); }",
    "void f(void) { __asm__(\"\" ::: L\"cc\"); }",
    "void f(int a, int r) { __asm__(\"\" : \"+r,m\"(r), \"=&r\"(a)); }",
    "extern int x __asm__(L\"x\");",
    "void f(void) { __asm__(\"\" : : : : L); L:; }",
    "void f(void) { __asm__ goto(\"\" : : : : ); }",
    "void f(void) { __asm__ volatile volatile(\"\"); }",
    "void f(void) { __asm__ const(\"\"); }",
    "__asm__ volatile(\"x\");",
    # constraints Clang rejects on every target (TargetInfo::validateOutputConstraint / validateInputConstraint)
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"1\"(x)); }",              # matching out of range
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"r\"(x), \"1\"(x)); }",  # matching an input
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"99999999999999999999\"(x)); }",
    "void f(int x) { __asm__(\"\" : [o] \"=r\"(x) : \"[p]\"(x)); }",        # unknown name
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : [i] \"r\"(x), \"[i]\"(x)); }",   # the name of an input
    "void f(int x) { __asm__(\"\" : \"+r\"(x) : \"0\"(x)); }",              # matching a `+` output
    "void f(int x) { __asm__(\"\" : [v] \"+r\"(x) : \"\\x5bv]\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"0\"(x), \"0\"(x)); }",  # two inputs tied to one output
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"&r\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"r=\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=0\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=+r\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"==r\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=i\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"+&m\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=&\"(x)); }",
    "void f(int x) { __asm__(\"\" ::: \"cc\", \"\"); }",
    # asm labels: K&R parameters, attributes before the label of an object
    "int f(a) int a __asm__(\"x\"); { return a; }",
    "int x __attribute__((used)) __asm__(\"y\");",
    "int (*fp)(void) __attribute__((used)) __asm__(\"y\");",
    # C17 6.8.5p3, GNU local labels, jumps into protected scopes
    "void f(void) { for (static int i = 0; ;) break; }",
    "void f(void) { for (extern int i; ;) break; }",
    "void f(void) { for (typedef int T; ;) break; }",
    "void f(void) { int x = 0; __label__ l; l: ; goto l; }",
    "void f(void) { __label__ l; }",
    "void f(void) { ({ __label__ l; l: 1; }); goto l; }",
])
def test_gnu_asm_rejected_where_clang_rejects(snippet):
    from orionparser.languages.c.pipeline import CPipeline
    from orionparser.languages.c_family import CParseError
    with pytest.raises(CParseError):
        CPipeline().parse_with_positions(snippet, gnu_extensions=True)


@pytest.mark.parametrize("snippet", [
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"0\"(x), \"i\"(1)); }",
    "void f(int x) { __asm__(\"\" : [o] \"=r\"(x) : \"[o]\"(x), \"%r\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=r\"(x) : \"00\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=@ccz\"(x), \"=r#x\"(x) : \"p\"(x)); }",
    "void f(int x) { __asm__(\"\" : \"=r\"(__extension__ x), \"=r\"(_Generic(x, int: x, default: 1))); }",
    "void f(_Complex double z) { __asm__(\"\" : \"=r\"(__real__ z)); }",
    "int f(void) __attribute__((used)) __asm__(\"y\");",
    "int (*g(void))(int) __attribute__((used)) __asm__(\"y\");",
    "void f(void) { for (register int i = 0; ;) break; }",
    "void f(void) { __label__ l, m; l: ; m: ; goto l; }",
    "void f(void) { ({ __label__ l; l: 1; }); ({ __label__ l; l: 2; }); }",
    "void f(int n) { { int a[n]; l: a[0] = 1; goto l; } }",
    "void f(void) { ({ goto l; 1; }); l: ; }",
])
def test_gnu_asm_and_gnu_forms_accepted_where_clang_accepts(snippet):
    from orionparser.languages.c.pipeline import CPipeline
    CPipeline().parse_with_positions(snippet, gnu_extensions=True)


@pytest.mark.parametrize("snippet", [
    "void f(int n) { goto l; { int a[n]; l: a[0] = 1; } }",
    "void f(int n) { __asm__ goto(\"\" : : : : l); { int a[n]; l: a[0] = 1; } }",
    "void f(void) { goto l; ({ l: 1; }); }",
])
def test_jump_into_a_protected_scope_is_rejected_by_the_graph(tmp_path, snippet):
    """Clang: cannot jump from this goto statement to its label (a variable length array, a statement expression)."""
    with pytest.raises(ValueError, match="cannot jump"):
        graph_of(tmp_path, snippet + chr(10))


def test_unevaluated_operands_reach_neither_cfg_nor_dfg(tmp_path):
    """sizeof / typeof / _Generic operands are nodes of the ast layer, but no statement of theirs is a cfg node
    and no read or write in them is a dfg use (spec §12.6)."""
    g = graph_of(tmp_path, """\
        int g(int);
        int f(int x)
        {
          __typeof__(({ __asm__("" : "+r"(x)); x; })) y = 0;
          int n = sizeof(({ x = 3; g(x); }));
          int k = _Generic(x = 4, int: 1);
          return x + y + n + k;
        }
        """)
    cfg = [g.nodes[v]["text"] for _, v, e in g.edges(data=True) if e["layer"] == M.CFG]
    assert not any(t.startswith(("x = 3", "__asm__", "g(x)")) for t in cfg)
    flows = _dfg(g)
    assert (("Var", "x", None, 2), ("Use", "x", "read", 7)) in flows      # nothing in the operands wrote x
    assert not any(target[3] in (4, 5, 6) and target[1] == "x" for _, target in flows)
    assert find(g, M.ASM) and find(g, M.CALL, callee_name="g")              # the nodes are there


def test_gnu_local_labels_and_complex_parts(tmp_path):
    g = graph_of(tmp_path, """\
        double f(int x, _Complex double z)
        {
          int a = ({ __label__ out; int r_ = x; if (r_ < 0) goto out; out: r_; }),
              b = ({ __label__ out; int r_ = x + 1; if (r_ < 0) goto out; out: r_; });
          __real__ z = a + b;
          return __imag__ z;
        }
        """)
    labels = [n for n in find(g, M.LABEL) if g.nodes[n].get("declaration")]
    assert len(labels) == 2 and all(g.nodes[n]["local"] for n in labels)
    gotos = [(u, v) for u, v, e in g.edges(data=True) if e["layer"] == M.CFG and e["branch"] == "goto"]
    assert len(gotos) == 2 and len({v for _, v in gotos}) == 2          # each expansion's own `out`
    real = one(g, M.OPE, name="__real__")
    assert g.nodes[child(g, real, "operand")]["access"] == "write" and g.nodes[child(g, real, "operand")]["partial"]
    assert g.nodes[child(g, one(g, M.OPE, name="__imag__"), "operand")]["access"] == "read"


def test_gnu_asm_constraint_value_is_read_unescaped(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int x)
        {
          __asm__("" : "\\x2br"(x));
          return x;
        }
        """)
    assert [g.nodes[u]["access"] for u in find(g, M.USE, name="x", line=3)] == ["readwrite"]


def test_gnu_asm_template_references_accepted():
    from orionparser.languages.c.pipeline import CPipeline
    for snippet in ("void f(int x) { __asm__(\"nop %5 %\"); }",                # basic asm: no operand references
                    "void f(int x) { __asm__(\"%1 %% %= %c0 %[a]\" : [a] \"+r\"(x)); }",   # "+": one more operand
                    "void f(int x) { __asm__ goto(\"%l1 %l[L]\" : : \"r\"(x) : : L); L:; }",
                    "void f(int x, int y) { __asm__(\"\" : \"=r\"(*&x), \"=m\"(((y)))); }"):
        CPipeline().parse_with_positions(snippet, gnu_extensions=True)


def test_gnu_asm_output_access_follows_the_first_constraint_character(tmp_path):
    """`=` written, `+` read and written, whatever the alternatives (`"=r,+m"` is no read)."""
    g = graph_of(tmp_path, """\
        int f(int x, int y, int z)
        {
          __asm__("" : "=r"(x) : "r"(x));
          __asm__("" : "+r,m"(y), "=&r,r"(z));
          return x + y + z;
        }
        """)
    access = {(g.nodes[u]["name"], g.nodes[u]["line"]): g.nodes[u]["access"] for u in find(g, M.USE)}
    assert access[("x", 3)] in ("write", "read")
    assert sorted(g.nodes[u]["access"] for u in find(g, M.USE, name="x", line=3)) == ["read", "write"]
    assert access[("y", 4)] == "readwrite" and access[("z", 4)] == "write"
    flows = _dfg(g)
    assert (("Var", "x", None, 1), ("Use", "x", "read", 3)) in flows           # the input reads the parameter
    assert (("Use", "x", "write", 3), ("Use", "x", "read", 5)) in flows
    assert (("Var", "x", None, 1), ("Use", "x", "read", 5)) not in flows       # killed by the asm's write
    assert (("Var", "z", None, 1), ("Use", "z", "read", 5)) not in flows
    assert (("Var", "y", None, 1), ("Use", "y", "readwrite", 4)) in flows


def test_gnu_asm_goto_in_the_flowchart(tmp_path):
    """asm goto is a branch: a decision with an edge per label (`goto <label>`), counted by _structure."""
    from orionparser.graph.views import _structure, build_view
    g = graph_of(tmp_path, """\
        int f(int x)
        {
          __asm__ goto("" : : "r"(x) : : done, other);
          x = 5;
        other:
          x++;
        done:
          return x;
        }
        """)
    view = build_view(g, "flowchart", symbol="f")
    asm = next(n for n in view["nodes"] if n["label"].startswith("__asm__"))
    assert (asm["type"], asm.get("branch")) == ("decision", "asm goto")
    labels = sorted(e["label"] for e in view["edges"] if e["from"] == asm["id"])
    assert labels == ["fallthrough", "goto done", "goto other"]
    assert _structure(view)[0] == ["asm goto"]
