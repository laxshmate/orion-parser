"""Figures from the property graph (docs/specs/c-property-graph-spec.md §8).

Expected node types, edge types and source lines were derived by hand from the C text.
"""
from pathlib import Path

import pytest

from orionparser.graph.views import ViewError, build_view


def by_label(view, label):
    found = [n for n in view["nodes"] if n["label"] == label]
    assert len(found) == 1, (label, [n["label"] for n in view["nodes"]])
    return found[0]


def edges_between(view, a, b):
    return [(e["type"], e["label"]) for e in view["edges"] if e["from"] == a["id"] and e["to"] == b["id"]]


def summary(view):
    return [(n["type"], n["label"], n["location"]["line"]) for n in view["nodes"]]


# -- flowchart --------------------------------------------------------------------------
IF_ELSE = """\
int sample(void);
void put(int v);
void f(int x)
{
    int y = 0;
    if (x > 3) {
        y = sample();
    } else {
        put(x);
    }
    return;
}
"""


def test_flowchart_if_else(c_graph):
    view = build_view(c_graph(IF_ELSE), "flowchart", "f")
    assert view["schemaVersion"] == "1.0" and view["kind"] == "flowchart"
    assert summary(view) == [
        ("start", "f", 3), ("process", "int y = 0", 5), ("decision", "x > 3", 6),
        ("function", "y = sample()", 7), ("function", "put(x)", 9), ("return", "return", 11), ("end", "終了", 12)]
    decision = by_label(view, "x > 3")
    assert edges_between(view, decision, by_label(view, "y = sample()")) == [("true", "真")]
    assert edges_between(view, decision, by_label(view, "put(x)")) == [("false", "偽")]
    assert edges_between(view, by_label(view, "return"), by_label(view, "終了")) == [("flow", "")]
    assert view["origin"] == {"file": "main.c", "line": 3, "symbol": "f", "trigger": "command"}
    assert all(n["location"]["file"] == "main.c" for n in view["nodes"])


SWITCH_GOTO = """\
int s;
void g(int n)
{
    switch (n) {
    case 1:
    case 2:
        s = 1;
    case 3:
        s++;
        break;
    default:
        goto out;
    }
    s = 5;
out:
    s = 9;
}
"""


def test_flowchart_switch_case_break_goto_become_edges(c_graph):
    view = build_view(c_graph(SWITCH_GOTO), "flowchart", "g")
    types = [n["type"] for n in view["nodes"]]
    # case/default labels and break/goto are edges, not boxes; the goto target label is a merge point
    assert summary(view) == [
        ("start", "g", 2), ("decision", "switch (n)", 4), ("process", "s = 1", 7), ("process", "s++", 9),
        ("process", "s = 5", 14), ("merge", "out:", 15), ("process", "s = 9", 16), ("end", "終了", 17)]
    assert types.count("decision") == 1
    switch = by_label(view, "switch (n)")
    assert edges_between(view, switch, by_label(view, "s = 1")) == [("flow", "case 1, case 2")]
    assert edges_between(view, switch, by_label(view, "s++")) == [("flow", "case 3")]
    assert edges_between(view, switch, by_label(view, "out:")) == [("flow", "default / goto out")]
    assert edges_between(view, by_label(view, "s = 1"), by_label(view, "s++")) == [("flow", "fallthrough")]
    assert edges_between(view, by_label(view, "s++"), by_label(view, "s = 5")) == [("flow", "break")]
    assert edges_between(view, by_label(view, "out:"), by_label(view, "s = 9")) == [("flow", "")]


LOOPS = """\
int h(int n)
{
    int s = 0;
    int i;
    for (i = 0; i < n; i++) {
        if (i == 3)
            continue;
        s += i;
    }
    while (s > 10)
        s--;
    do {
        s++;
    } while (s < 0);
    return s;
}
"""


def test_flowchart_loops_continue_loop_back(c_graph):
    view = build_view(c_graph(LOOPS), "flowchart", "h")
    loops = [(n["label"], n["location"]["line"]) for n in view["nodes"] if n["type"] == "loop-start"]
    assert loops == [("for (i < n)", 5), ("while (s > 10)", 10), ("do-while (s < 0)", 12)]
    update = by_label(view, "i++")
    assert edges_between(view, by_label(view, "s += i"), update) == [("loop-back", "")]
    assert edges_between(view, by_label(view, "i == 3"), update) == [("true", "真 (continue)")]
    assert edges_between(view, update, by_label(view, "for (i < n)")) == [("flow", "")]
    assert edges_between(view, by_label(view, "s--"), by_label(view, "while (s > 10)")) == [("loop-back", "")]
    # do-while: the condition goes back to the body on true
    assert edges_between(view, by_label(view, "do-while (s < 0)"), by_label(view, "s++")) == [("true", "真")]
    assert by_label(view, "h")["metrics"]["complexity"] == 5


def test_flowchart_io_box(c_graph):
    view = build_view(c_graph("""\
        int printf(const char *, ...);
        void p(int v) { printf("%d", v); }
        """), "flowchart", "p")
    assert [n["type"] for n in view["nodes"]] == ["start", "io", "end"]


def test_flowchart_inactive_and_active_variants(c_graph):
    text = """\
        void a(void);
        void b(void);
        void v(void)
        {
            a();
        #ifdef FEAT
            b();
        #endif
            a();
        }
        """
    view = build_view(c_graph(text, name="var.c", preprocess=True), "flowchart", "v")
    variant = [n for n in view["nodes"] if n["type"] == "variant"]
    assert [(n["label"], n["variants"], n["location"]["line"]) for n in variant] == [("#if FEAT", ["FEAT"], 7)]
    calls = [n for n in view["nodes"] if n["label"] == "a()"]
    assert edges_between(view, calls[0], variant[0]) == [("flow", "")]
    assert edges_between(view, variant[0], calls[1]) == [("false", "偽(この構成)")]
    assert any("7–7 行は前処理で無効" in w["message"] for w in view["warnings"])
    # with FEAT defined, b() is in the figure behind a variant node carrying the condition
    view = build_view(c_graph(text, name="var2.c", preprocess=True, defines=("FEAT",)), "flowchart", "v")
    b = by_label(view, "b()")
    assert b["variants"] == ["FEAT"] and b["location"]["line"] == 7
    variant = [n for n in view["nodes"] if n["type"] == "variant"]
    assert len(variant) == 1 and variant[0]["label"] == "#if FEAT"
    assert edges_between(view, variant[0], b) == [("true", "真")]
    assert edges_between(view, variant[0], [n for n in view["nodes"] if n["label"] == "a()"][1]) == [("false", "偽")]


# -- calltree ----------------------------------------------------------------------------
CALLS = """\
int ext(int);
/* 下位処理 */
static int leaf(int v) { return v + 1; }
/* 中間処理
   二行目は使わない */
int mid(int v) { return leaf(v) + ext(v); }
int top(void) { return mid(1) + missing(2); }
"""


def test_calltree_direct_ghost_and_japanese_name(c_graph):
    view = build_view(c_graph(CALLS, lenient=True), "calltree", "mid")
    nodes = {n["label"]: n for n in view["nodes"]}
    assert set(nodes) == {"mid", "leaf", "ext", "top"}
    assert (nodes["mid"]["type"], nodes["mid"]["detail"], nodes["mid"]["location"]["line"]) == ("function", "中間処理", 6)
    assert nodes["leaf"]["detail"] == "下位処理" and nodes["leaf"]["metrics"]["level"] == 2   # Tri-View L2
    assert nodes["ext"]["type"] == "ghost"                     # declared, no definition
    assert nodes["top"]["metrics"]["level"] == 0               # caller: L0
    edges = {(e["from"], e["to"]): (e["type"], e["certainty"]) for e in view["edges"]}
    assert edges == {("main.c::mid", "main.c::leaf"): ("call", "direct"),
                     ("main.c::mid", "main.c::ext"): ("call", "direct"),
                     ("main.c::top", "main.c::mid"): ("call", "direct")}
    # the unresolved callee of top is not in reach (caller side shows callers only)
    assert "missing" not in nodes


def test_calltree_whole_file(c_graph):
    view = build_view(c_graph(CALLS, lenient=True), "calltree")
    labels = [n["label"] for n in view["nodes"]]
    assert labels[:3] == ["leaf", "mid", "top"] and set(labels) == {"leaf", "mid", "top", "ext", "missing"}
    ghost = by_label(view, "missing")
    assert ghost["type"] == "ghost" and ghost["reason"] == "宣言が無い (暗黙の関数宣言)"


# -- dfd ---------------------------------------------------------------------------------
GLOBAL = """\
static int latch;
void w(int v)
{
    latch = v;
}
int r(void)
{
    return latch + 1;
}
void rw(void)
{
    latch += 2;
}
"""


def test_dfd_global_variable(c_graph):
    view = build_view(c_graph(GLOBAL), "dfd", "latch")
    store = by_label(view, "latch")
    assert (store["type"], store["location"]["line"]) == ("store", 1)
    processes = {(n["label"], n["detail"], n["location"]["line"]) for n in view["nodes"] if n["type"] == "process"}
    assert processes == {("latch = v", "w", 4), ("return latch + 1", "r", 8), ("latch += 2", "rw", 12)}
    kinds = sorted((e["type"], next(n["label"] for n in view["nodes"] if n["id"] in (e["from"], e["to"])
                                    and n["type"] == "process")) for e in view["edges"])
    assert kinds == [("data-read", "latch += 2"), ("data-read", "return latch + 1"),
                     ("data-write", "latch += 2"), ("data-write", "latch = v")]
    write = next(e for e in view["edges"] if e["type"] == "data-write" and e["to"] == store["id"]
                 and by_label(view, "latch = v")["id"] == e["from"])
    assert write


def test_dfd_local_definition_to_use(c_graph):
    view = build_view(c_graph("""\
        int f(int a)
        {
            int x = a;
            int y = x * 2;
            x = 7;
            return x + y;
        }
        """), "dfd", "x")
    store = by_label(view, "x")
    assert store["type"] == "store" and store["detail"] == "int (local: f)"
    decl = by_label(view, "int x = a")
    use = by_label(view, "int y = x * 2")
    again = by_label(view, "x = 7")
    ret = by_label(view, "return x + y")
    flows = {(e["from"], e["to"]) for e in view["edges"] if e["type"] == "flow"}
    # reaching definitions: line 3 reaches line 4, line 5 reaches line 6 (line 3 is killed by line 5)
    assert flows == {(decl["id"], use["id"]), (again["id"], ret["id"])}
    assert {(e["from"], e["to"]) for e in view["edges"] if e["type"] == "data-write"} == {
        (decl["id"], store["id"]), (again["id"], store["id"])}
    assert [n["location"]["line"] for n in (decl, use, again, ret)] == [3, 4, 5, 6]


def test_dfd_function_inputs_outputs(c_graph):
    view = build_view(c_graph(GLOBAL), "dfd", "rw")
    func = by_label(view, "rw")
    assert func["type"] == "function"
    edges = sorted((e["type"], e["from"], e["to"]) for e in view["edges"])
    assert edges == [("data-read", "main.c::latch", "main.c::rw"), ("data-write", "main.c::rw", "main.c::latch")]


# -- structgraph -------------------------------------------------------------------------
STRUCTS = """\
struct inner { int v; };
typedef struct node {
    struct node *next;
    struct inner in;
    struct inner arr[4];
    struct opaque *op;
    unsigned flag : 3;
} node_t;
enum mode { IDLE, RUN = 4 };
"""


def test_structgraph_members_and_references(c_graph):
    view = build_view(c_graph(STRUCTS), "structgraph", "node_t")
    labels = {n["label"]: n for n in view["nodes"]}
    assert labels["typedef node_t"]["detail"] == "= struct node"
    assert {"next : struct node *", "in : struct inner", "arr : struct inner [4]", "op : struct opaque *",
            "flag : unsigned : 3", "v : int"} <= set(labels)
    edge = {(e["from"], e["to"]): e["label"] for e in view["edges"]}
    assert edge[("main.c::node_t", "main.c::struct node")] == "typedef"
    assert edge[("main.c::struct node.next", "main.c::struct node")] == "ポインタ"
    assert edge[("main.c::struct node.arr", "main.c::struct inner")] == "配列"
    assert edge[("main.c::struct node.in", "main.c::struct inner")] == "型"
    assert edge[("main.c::struct node", "main.c::struct node.next")] == "メンバ"
    opaque = labels["struct opaque"]
    assert opaque["type"] == "ghost"
    assert any("struct opaque の定義が解析範囲に無い" in w["message"] and w["location"]["line"] == 6
               for w in view["warnings"])
    assert labels["struct node"]["location"]["line"] == 2


def test_structgraph_whole_file_and_enum(c_graph):
    view = build_view(c_graph(STRUCTS), "structgraph")
    labels = [n["label"] for n in view["nodes"]]
    assert "enum mode" in labels and "IDLE : enum mode = 0" in labels and "RUN : enum mode = 4" in labels
    assert labels[0] == "struct inner"


# -- common ------------------------------------------------------------------------------
@pytest.mark.parametrize("kind, symbol", [("flowchart", "mid"), ("calltree", "mid"), ("dfd", "v"),
                                          ("structgraph", None)])
def test_ids_are_relative(c_graph, kind, symbol):
    view = build_view(c_graph(CALLS + "struct s { int a; };\n", lenient=True), kind, symbol)
    for node in view["nodes"]:
        assert ":" not in node["id"].split("::")[0], node["id"]
        assert not node["id"].startswith("/"), node["id"]
        if "location" in node:
            assert not node["location"]["file"].startswith("/") and ":" not in node["location"]["file"]


def test_missing_symbol_is_an_error(c_graph):
    g = c_graph(CALLS, lenient=True)
    with pytest.raises(ViewError, match="nothing"):
        build_view(g, "flowchart", "nothing")
    with pytest.raises(ViewError, match="宣言のみ"):
        build_view(g, "flowchart", "ext")
    with pytest.raises(ViewError, match="未対応"):
        build_view(g, "macrograph", "X")


# -- certainty "unresolved" and Unresolved types (written by c_builder once it makes them) ----------
def test_calltree_unresolved_certainty_three_values(c_graph):
    from orionparser.graph.render import render
    g = c_graph("""\
        void known(void) { }
        void other(void) { }
        void (*hook)(void) = other;
        void run(void) { known(); hook(); nowhere(1); }
        """, lenient=True)
    # (a call to a function no declaration names: the implicit Func, spec §6.1, drawn as unresolved)
    view = build_view(g, "calltree", "run")
    certainty = {e["to"].split("::")[-1]: (e["type"], e["certainty"]) for e in view["edges"]}
    assert certainty == {"known": ("call", "direct"), "other": ("call-indirect", "candidate"),
                         "nowhere": ("call", "unresolved")}
    assert by_label(view, "nowhere")["type"] == "ghost"
    svg = render(view, "svg")
    import xml.etree.ElementTree as ET
    dash = {g_.get("data-certainty"): g_.find("{http://www.w3.org/2000/svg}polyline").get("stroke-dasharray")
            for g_ in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}g") if g_.get("class") == "edge"}
    assert dash["direct"] is None and dash["unresolved"] == "1 3" and dash["candidate"] == "6 4"
    assert "style=dotted" in render(view, "dot") and "-.->" in render(view, "mermaid")


def test_calltree_old_graphs_direct_to_unresolved_count_as_unresolved(c_graph):
    view = build_view(c_graph("void run(void) { nowhere(1); }\n", lenient=True), "calltree", "run")
    assert [e["certainty"] for e in view["edges"]] == ["unresolved"]


def test_structgraph_unresolved_type_is_ghost_with_reason(c_graph):
    g = c_graph("struct s { int a; int *b; };\n")
    member = "main.c::struct s.b"
    g.add_node("main.c::?type:mystery_t", kind="Unresolved", file="main.c", line=1, col=20, end_line=1,
               text="mystery_t", variants=[], from_macro=[], in_system_header=False, name="mystery_t",
               what="type", reason="型の宣言が見つからない")
    g.add_edge(member, "main.c::?type:mystery_t", layer="type", relation="pointer-to")
    view = build_view(g, "structgraph", "s")
    ghost = by_label(view, "mystery_t")
    assert ghost["type"] == "ghost" and ghost["detail"] == "型の宣言が見つからない"
    assert any(w["message"] == "型 mystery_t を解決できない: 型の宣言が見つからない" and w["location"]["line"] == 1
               for w in view["warnings"])
    assert {(e["from"], e["to"], e["label"]) for e in view["edges"]} >= {(member, ghost["id"], "ポインタ")}


def test_view_records_the_preprocessor(c_graph):
    g = c_graph(CALLS, lenient=True)
    for kind, symbol in (("flowchart", "mid"), ("calltree", "mid"), ("dfd", "v"), ("structgraph", None)):
        view = build_view(g, kind, symbol)
        assert view["preprocessor"] == {"name": g.graph["preprocessor"]["name"],
                                        "version": g.graph["preprocessor"].get("version")}


def test_flowchart_diff_pairs_only_between_unchanged_statements(c_graph):
    old = c_graph("""\
        int rd(void);
        void on(int);
        void off(int);
        int latch;
        void poll(void)
        {
            int adc = rd();
            if (adc > 5) {
                on(0);
            } else {
                off(0);
            }
            latch = adc;
        }
        """, name="p.c")
    new = c_graph("""\
        int rd(void);
        void on(int);
        void off(int);
        int latch;
        void poll(void)
        {
            off(1);
            int adc = rd();
            if (adc > 5) {
                on(0);
            }
            latch = adc + 1;
        }
        """, name="p.c")
    view = build_view(new, "flowchart", "poll", baseline=old)
    marks = {(n["label"], n["change"]) for n in view["nodes"] if n["change"] != "same"}
    # off(0) in the else branch is gone and off(1) at the top is new: not one "changed" box
    assert marks == {("off(1)", "added"), ("off(0)", "removed"), ("latch = adc + 1", "changed")}
    assert by_label(view, "latch = adc + 1")["previous"]["label"] == "latch = adc"


# -- labels from the original source (src_text) and the expanded spelling (§12.11) ---------------
LABELS = """\
void g(int);
void f(int a)
{
    if (a > 512)
        g(a);
    a = 3;
}
"""


def _with_spelling(g, spelled):
    """Hand-set src_text / src_text_exact on the nodes whose ``text`` is a key of ``spelled``."""
    for node, data in g.nodes(data=True):
        data["src_text"], data["src_text_exact"] = data["text"], True
        if data["text"] in spelled:
            data["src_text"], data["src_text_exact"] = spelled[data["text"]]
    return g


def test_labels_prefer_the_original_source_spelling(c_graph):
    from orionparser.graph.render import render
    g = _with_spelling(c_graph(LABELS), {"a > 512": ("a > TH", True), "512": ("TH", False),
                                         "g(a)": (None, False)})
    view = build_view(g, "flowchart", "f")
    # (i) src_text present: label = original spelling, expanded = text after expansion
    decision = by_label(view, "a > TH")
    assert (decision["labelSource"], decision["expanded"]) == ("source", "a > 512")
    same = by_label(view, "a = 3")
    assert same["labelSource"] == "source" and "expanded" not in same      # only when it differs
    # (ii) src_text None: the expanded text, said so
    call = by_label(view, "g(a)")
    assert call["labelSource"] == "expanded" and "expanded" not in call
    # the SVG tooltip carries the expanded spelling
    assert "展開後: a &gt; 512" in render(view, "svg")
    # (iii) labels="expanded": the old display
    old = build_view(g, "flowchart", "f", labels="expanded")
    decision = by_label(old, "a > 512")
    assert decision["labelSource"] == "expanded" and "expanded" not in decision
    with pytest.raises(ViewError, match="labels"):
        build_view(g, "flowchart", "f", labels="raw")


def test_dfd_labels_prefer_the_original_source_spelling(c_graph):
    g = _with_spelling(c_graph("int s;\nvoid f(void) { s = 512 + 1; }\n"), {"s = 512 + 1": ("s = TH + 1", True)})
    view = build_view(g, "dfd", "s")
    node = by_label(view, "s = TH + 1")
    assert (node["type"], node["expanded"], node["labelSource"]) == ("process", "s = 512 + 1", "source")


ADC = Path(r"C:\workspace\vscode-triview\samples\adc.c")


def _adc(defines=()):
    from conftest import HAS_CPP
    if not (HAS_CPP and ADC.exists()):
        pytest.skip("needs vscode-triview/samples/adc.c and a C preprocessor")
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    return build_c_graph(analyze_c_unit(ADC, root=ADC.parent, defines=defines), root=ADC.parent)


def test_adc_condition_is_labelled_with_the_macro_name():
    view = build_view(_adc(), "flowchart", "adc_poll")
    decision = next(n for n in view["nodes"] if n["type"] == "decision")
    assert (decision["label"], decision["expanded"], decision["labelSource"]) == ("adc > TH", "adc > 512", "source")
    assert decision["location"]["line"] == 63
    loop = next(n for n in build_view(_adc(), "flowchart", "filter")["nodes"] if n["type"] == "loop-start")
    assert (loop["label"], loop["expanded"]) == ("for (i < SAMPLE_MAX)", "for (i < 8)")


# -- two configurations in one figure (FEATURE_A off → on) ---------------------------------------
def test_flowchart_diff_of_two_configurations():
    view = build_view(_adc(("FEATURE_A",)), "flowchart", "adc_poll", baseline=_adc())
    marks = {(n["change"], n["type"], n["label"], n["location"]["line"]) for n in view["nodes"] if n["change"] != "same"}
    assert marks == {("added", "function", "adc = filter(adc)", 61), ("changed", "variant", "#if FEATURE_A", 61)}
    variant = by_label(view, "#if FEATURE_A")
    # the compile-time branch is the same node in both: inactive (not analysed) before, active after
    assert variant["previous"] == {"label": "#if FEATURE_A", "detail": "61–61 行は無効(解析外)"}
    assert (variant["detail"], variant["variants"]) == ("有効(この構成)", ["FEATURE_A"])
    added = by_label(view, "adc = filter(adc)")
    assert added["variants"] == ["FEATURE_A"]
    assert not [n for n in view["nodes"] if n["change"] == "removed"]
    assert view["diff"]["added"] >= 1 and view["diff"]["removed"] == 0
    assert view["kind"] == "flowchart" and view["baseKind"] == "flowchart"


def test_block_scope_extern_does_not_own_the_file_scope_initializer(c_graph):
    """`int w = sizeof(h());` is at file scope even though `a` declares w (spec §12.7)."""
    g = c_graph("""\
        int h(void) { return 1; }
        int w = sizeof(h());
        void a(void) { extern int w; }
        """)
    view = build_view(g, "calltree", "a")
    assert [n["label"] for n in view["nodes"]] == ["a"] and view["edges"] == []
    process = [n for n in build_view(g, "dfd", "w")["nodes"] if n["type"] == "process"]
    assert [n["detail"] for n in process] == ["初期化"]


def test_calltree_has_the_calls_written_in_types_declared_inside_a_function(c_graph):
    """`enum { N = sizeof(f()) };` is a call written in the function, as `list` and `analyze` count it (§12.7)."""
    g = c_graph("""\
        int f(void) { return 0; }
        void a(void) { enum { N = sizeof(f()) }; }
        """)
    assert [(e["to"].split("::")[-1], e["weight"]) for e in build_view(g, "calltree", "a")["edges"]] == [("f", 1)]
    assert [n["label"] for n in build_view(g, "calltree", "f")["nodes"]] == ["f", "a"]


def test_dfd_names_functions_on_the_same_line_in_the_order_of_their_files(tmp_path):
    (tmp_path / "a.c").write_text("extern int v; void zz(void) { v = 1; }\n", encoding="utf-8", newline="\n")
    (tmp_path / "b.c").write_text("extern int v; void mm(void) { v = 2; }\n", encoding="utf-8", newline="\n")
    (tmp_path / "c.c").write_text("extern int v; void aa(void) { v = 3; }\nint v;\n", encoding="utf-8",
                                  newline="\n")
    from orionparser.graph.project import build_project
    view = build_view(build_project(tmp_path, use_cache=False), "dfd", "v")
    assert "読み書きする関数: zz, mm, aa" in [w["message"] for w in view["warnings"]]


def test_calltree_counts_each_call_of_a_recursion_once(c_graph):
    """The walk to the callees and the one to the callers both meet a call on a cycle (it was counted twice)."""
    g = c_graph("""\
        int b(int);
        int a(int n) { return n ? a(n - 1) + b(n) : 0; }
        int b(int n) { return a(n); }
        """)
    weights = {(e["from"].split("::")[-1], e["to"].split("::")[-1]): e["weight"]
               for e in build_view(g, "calltree", "a")["edges"]}
    assert weights == {("a", "a"): 1, ("a", "b"): 1, ("b", "a"): 1}
