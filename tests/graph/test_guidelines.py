"""Practice rules of the figures (docs/specs/c-property-graph-spec.md §8.1).

Sources: generate-change-design-doc guidelines 04_call_tree.md (§2.2 depth 1–2, 20 nodes, change marks),
03_dfd.md (§2.2 legend 追加=緑枠 / 削除=赤取り消し線 / 変更=黄注記, colour and text),
12_flowchart.md (§5 図不要), calltree/banded_layout.py (two-tier box: 和名 above, function name below),
and vscode-triview docs/engine-contract.md §7 (cut → ⋯ and the names in the warnings).
"""
import xml.etree.ElementTree as ET

from orionparser.graph.render import render
from orionparser.graph.views import MSG_NO_FIGURE, build_view, diff_views

SVG = "{http://www.w3.org/2000/svg}"


def labels(view):
    return {n["label"] for n in view["nodes"]}


def node(view, label):
    found = [n for n in view["nodes"] if n["label"] == label]
    assert len(found) == 1, (label, labels(view))
    return found[0]


def svg_node_texts(svg, node_id):
    root = ET.fromstring(svg)
    for group in root.iter(f"{SVG}g"):
        if group.get("class") == "node" and group.get("data-id") == node_id:
            return [t.text for t in group.iter(f"{SVG}text")], group
    raise AssertionError(node_id)


CHAIN = """\
void c4(void) { }
void c3(void) { c4(); }
void c2(void) { c3(); }
void c1(void) { c2(); }
void center(void) { c1(); }
void p1(void) { center(); }
void p2(void) { p1(); }
void p3(void) { p2(); }
"""


# (a) default depth: callees 2, callers 2, the third level is not drawn
def test_a_default_depth_two_callees_two_callers(c_graph):
    view = build_view(c_graph(CHAIN), "calltree", "center")
    assert labels(view) == {"center", "c1", "c2", "p1", "p2"}
    assert "c3" not in labels(view) and "p3" not in labels(view)
    assert view["options"] == {"depth": 2, "callerDepth": 2}
    assert {n["label"]: n["metrics"]["level"] for n in view["nodes"]} == {
        "center": 1, "c1": 2, "c2": 3, "p1": 0, "p2": -1}   # Tri-View graphs.ts: centre L1, callers L0, L-1
    deeper = build_view(c_graph(CHAIN), "calltree", "center", depth=3, caller_depth=3)
    assert {"c3", "p3"} <= labels(deeper)


def fan(count):
    callees = "".join(f"void f{i}(void) {{ }}\n" for i in range(count))
    body = " ".join(f"f{i}();" for i in range(count))
    return callees + f"void hub(void) {{ {body} }}\n"


# (b) more than 20 nodes: the split warning; exactly 20: none
def test_b_split_warning_above_twenty_nodes(c_graph):
    view = build_view(c_graph(fan(20)), "calltree", "hub")
    assert len(view["nodes"]) == 21
    split = [w for w in view["warnings"] if "分割" in w["message"]]
    assert len(split) == 1 and "21" in split[0]["message"] and "20 を超えた" in split[0]["message"]
    view = build_view(c_graph(fan(19)), "calltree", "hub")
    assert len(view["nodes"]) == 20
    assert not [w for w in view["warnings"] if "分割" in w["message"]]


# (c) two-tier box: Japanese name (doc, first line) above, function name below
def test_c_two_tier_box_with_japanese_name(c_graph):
    g = c_graph("""\
        /* センサ値を読む
           (2 行目は箱に出さない) */
        int read_sensor(void) { return 1; }
        void poll(void) { read_sensor(); }
        """)
    view = build_view(g, "calltree", "poll")
    box = node(view, "read_sensor")
    assert (box["label"], box["detail"], box["wamei"]) == ("read_sensor", "センサ値を読む", "センサ値を読む")
    svg = render(view, "svg")
    texts, group = svg_node_texts(svg, box["id"])
    assert texts == ["センサ値を読む", "read_sensor"]           # upper tier, then lower tier
    ys = [float(t.get("y")) for t in group.iter(f"{SVG}text")]
    divider = [float(line.get("y1")) for line in group.iter(f"{SVG}line") if line.get("y1") == line.get("y2")]
    assert len(divider) == 1 and ys[0] < divider[0] < ys[1]
    # a function without a comment keeps the empty upper tier (no 和名 is said, not invented)
    texts, _ = svg_node_texts(svg, node(view, "poll")["id"])
    assert texts == ["poll"] and node(view, "poll")["detail"] == "" and node(view, "poll")["wamei"] == ""   # Tri-View: 和名未取得
    mermaid = render(view, "mermaid")
    assert '"センサ値を読む<br/>read_sensor"' in mermaid
    assert "センサ値を読む\\nread_sensor" in render(view, "dot")


# (d) cut by depth: cut="stop" (Tri-View GraphNode.cut: そこから先を辿っていない), ⋯ on the box, names in warnings
def test_d_cut_nodes_say_so(c_graph):
    view = build_view(c_graph(CHAIN), "calltree", "center")
    cut = {n["label"]: n["cut"] for n in view["nodes"] if "cut" in n}
    assert cut == {"c2": "stop", "p2": "stop"}
    messages = " / ".join(w["message"] for w in view["warnings"])
    assert "呼び先の深さ 2 で切った関数(この先の呼び先は図に無い): c2" in messages
    assert "呼び元の深さ 2 で切った関数(この先の呼び元は図に無い): p2" in messages
    svg = render(view, "svg")
    texts, _ = svg_node_texts(svg, node(view, "c2")["id"])
    assert "⋯" in texts
    texts, _ = svg_node_texts(svg, node(view, "c1")["id"])
    assert "⋯" not in texts
    assert "c2 ⋯" in render(view, "mermaid") and "c2 ⋯" in render(view, "dot")
    # a leaf at the depth limit is not cut (nothing was left out)
    view = build_view(c_graph(CHAIN), "calltree", "c2")
    assert "cut" not in node(view, "c4") and not any("呼び先の深さ" in w["message"] for w in view["warnings"])


OLD_TREE = """\
/* 旧名 */
void keep(void) { }
void gone(void) { }
void main_task(void) { keep(); gone(); }
"""
NEW_TREE = """\
/* 新名 */
void keep(void) { }
void fresh(void) { }
void main_task(void) { keep(); fresh(); }
"""

# 04_call_tree §7 (追加=橙 #FFE6CC / 変更=黄 #FFF2CC / 削除=グレー #D5DBDB); frames as calltree/banded_geometry.py
CALLTREE_MARKS = {"fresh": ("追加", "#FFE6CC", "#FF8800"), "keep": ("変更", "#FFF2CC", "#CCCC00"),
                  "gone": ("削除", "#D5DBDB", "#888888")}
# 03_dfd §2.2 (追加=緑枠 / 削除=赤取り消し線 / 変更=黄注記)
DFD_STROKES = {"added": "#2e7d32", "removed": "#c62828", "changed": "#f9a825"}


def legend_texts(svg):
    root = ET.fromstring(svg)
    return " ".join(t.text for g in root.iter(f"{SVG}g") if g.get("class") == "legend" for t in g.iter(f"{SVG}text"))


# (e) diff marks: colour and text, with a legend; the colours of 04 §7 for call trees
def test_e_calltree_diff_uses_04_call_tree_colours_and_words(c_graph):
    old, new = c_graph(OLD_TREE, name="t.c"), c_graph(NEW_TREE, name="t.c")
    view = build_view(new, "calltree", "main_task", baseline=old)
    change = {n["label"]: n["change"] for n in view["nodes"]}
    assert change == {"main_task": "same", "keep": "changed", "fresh": "added", "gone": "removed"}
    assert view["diff"] == {"baseline": "コールツリー: main_task", "added": 2, "removed": 2, "changed": 1,
                            "reordered": 0, "moved": 0}
    svg = render(view, "svg")
    for label, (word, fill, stroke) in CALLTREE_MARKS.items():
        texts, group = svg_node_texts(svg, node(view, label)["id"])
        assert word in texts, (label, texts)                                         # text
        shape = next(el for el in group if el.tag in (f"{SVG}rect", f"{SVG}polygon"))
        assert (shape.get("fill"), shape.get("stroke")) == (fill, stroke), label        # colour
    _, gone = svg_node_texts(svg, node(view, "gone")["id"])
    assert next(el for el in gone if el.tag == f"{SVG}rect").get("stroke-dasharray")   # 削除 = dashed frame
    root = ET.fromstring(svg)
    removed_edge = next(g for g in root.iter(f"{SVG}g") if g.get("class") == "edge" and g.get("data-change") == "removed")
    line = removed_edge.find(f"{SVG}polyline")
    assert line.get("stroke") == "#888888" and line.get("stroke-dasharray")            # RAIL_STYLE 呼出削除
    added_edge = next(g for g in root.iter(f"{SVG}g") if g.get("class") == "edge" and g.get("data-change") == "added")
    assert added_edge.find(f"{SVG}polyline").get("stroke") == "#FF8800"                # RAIL_STYLE 呼出追加
    legend = legend_texts(svg)
    for text in ("凡例", "追加 = 橙 #FFE6CC", "変更 = 黄 #FFF2CC", "削除 = グレー #D5DBDB", "順序変更", "移動"):
        assert text in legend, text
    mermaid = render(view, "mermaid")
    assert "【追加】" in mermaid and "【削除】" in mermaid and "【変更】" in mermaid and '"凡例"' in mermaid
    assert "classDef added fill:#FFE6CC" in mermaid and "classDef removed fill:#D5DBDB" in mermaid
    dot = render(view, "dot")
    assert 'fillcolor="#FFE6CC"' in dot and 'fillcolor="#D5DBDB"' in dot and 'fillcolor="#FFF2CC"' in dot
    # diff_views on two prepared views gives the same marks
    assert diff_views(build_view(old, "calltree", "main_task"), build_view(new, "calltree", "main_task")) == \
        {k: v for k, v in view.items() if k != "preprocessor"} | {"preprocessor": view["preprocessor"]}


def test_e_dfd_and_flowchart_diff_use_03_dfd_legend(c_graph):
    old = c_graph("int g;\nvoid a(void) { g = 1; }\nvoid b(void) { g = 2; }\n", name="d.c")
    new = c_graph("int g;\nvoid a(void) { g = 5; }\nvoid c(void) { int x = g; }\n", name="d.c")
    view = build_view(new, "dfd", "g", baseline=old)
    marks = {n["label"]: n["change"] for n in view["nodes"]}
    assert marks == {"g": "same", "g = 5": "changed", "int x = g": "added", "g = 2": "removed"}
    svg = render(view, "svg")
    for label, change in (("g = 5", "changed"), ("int x = g", "added"), ("g = 2", "removed")):
        texts, group = svg_node_texts(svg, node(view, label)["id"])
        assert {"changed": "変更", "added": "追加", "removed": "削除"}[change] in texts
        shape = next(el for el in group if el.tag == f"{SVG}rect")
        assert shape.get("stroke") == DFD_STROKES[change]
    _, gone = svg_node_texts(svg, node(view, "g = 2")["id"])
    assert any(t.get("text-decoration") == "line-through" for t in gone.iter(f"{SVG}text"))
    legend = legend_texts(svg)
    assert "追加 = 緑枠" in legend and "削除 = 赤・取り消し線" in legend and "変更 = 黄(注記)" in legend
    assert "#FFE6CC" not in svg
    flow = build_view(c_graph(FLOW_BRANCH, name="s.c"), "flowchart", "step", baseline=c_graph(FLOW, name="s.c"))
    svg = render(flow, "svg")
    _, group = svg_node_texts(svg, node(flow, "v > 3")["id"])
    assert next(el for el in group if el.tag == f"{SVG}polygon").get("stroke") == DFD_STROKES["added"]
    assert "追加 = 緑枠" in legend_texts(svg)


# 04_call_tree §2.1/§2.2/§5: 順序変更 and 移動 are shown with colour and a note
def test_e_calltree_reorder_and_move(c_graph):
    old = c_graph("""\
        void a(void) { }
        void b(void) { }
        void c(void) { }
        void m(void) { }
        void x(void) { m(); }
        void y(void) { }
        void top(void) { a(); b(); c(); x(); }
        """, name="r.c")
    new = c_graph("""\
        void a(void) { }
        void b(void) { }
        void c(void) { }
        void m(void) { }
        void x(void) { }
        void y(void) { m(); }
        void top(void) { c(); a(); b(); x(); y(); }
        """, name="r.c")
    view = build_view(new, "calltree", "top", baseline=old)
    marks = {n["label"]: n["change"] for n in view["nodes"]}
    assert marks["c"] == "reordered" and marks["a"] == "same" and marks["b"] == "same"
    assert marks["m"] == "moved" and node(view, "m")["note"] == "移動(旧呼び元: x)"
    reordered = [e for e in view["edges"] if e["change"] == "reordered"]
    assert [(e["to"].split("::")[1], e["note"]) for e in reordered] == [("c", "順序変更 3→1")]
    assert view["diff"]["reordered"] == 2 and view["diff"]["moved"] == 1
    svg = render(view, "svg")
    texts, group = svg_node_texts(svg, node(view, "c")["id"])
    assert "順序変更" in texts
    assert next(el for el in group if el.tag == f"{SVG}rect").get("fill") == "#FFF2CC"
    texts, _ = svg_node_texts(svg, node(view, "m")["id"])
    assert "移動" in texts and "移動(旧呼び元: x)" in texts
    root = ET.fromstring(svg)
    edge_texts = [t.text for g in root.iter(f"{SVG}g") if g.get("class") == "edge" for t in g.iter(f"{SVG}text")]
    assert "順序変更 3→1" in edge_texts
    mermaid = render(view, "mermaid")
    assert "【順序変更】" in mermaid and "【移動】" in mermaid and "順序変更 3→1" in mermaid


FLOW = """\
int sensor(void);
void act(int);
void step(int x)
{
    int v = sensor();
    act(v + x);
    for (x = 0; x < 3; x++)
        act(x);
}
"""
FLOW_BRANCH = FLOW.replace("    act(v + x);\n", "    if (v > 3)\n        act(v + x);\n")


def no_figure(view):
    return [w["message"] for w in view["warnings"] if "図不要" in w["message"]]


# (f) 12_flowchart §2.2 / §5: local changes keep "no figure needed"; structural changes do not
def test_f_no_figure_needed_on_structure(c_graph):
    old = c_graph(FLOW, name="s.c")
    same = build_view(c_graph(FLOW, name="s.c"), "flowchart", "step", baseline=old)
    assert all(n["change"] == "same" for n in same["nodes"]) and no_figure(same) == [MSG_NO_FIGURE]
    # (i) only the right-hand side of an assignment changes (an initial value / a constant)
    local = build_view(c_graph(FLOW.replace("act(v + x);", "act(v * 2 + x);").replace("x < 3", "x < 4"),
                               name="s.c"), "flowchart", "step", baseline=old)
    assert any(n["change"] != "same" for n in local["nodes"]) and no_figure(local) == [MSG_NO_FIGURE]
    # (ii) a branch is added
    branch = build_view(c_graph(FLOW_BRANCH, name="s.c"), "flowchart", "step", baseline=old)
    assert node(branch, "v > 3")["change"] == "added" and not no_figure(branch)
    # (iii) the order of two calls is swapped
    swapped = FLOW.replace("int v = sensor();\n    act(v + x);", "act(x);\n    int v = sensor();")
    assert not no_figure(build_view(c_graph(swapped, name="s.c"), "flowchart", "step", baseline=old))
    # (iv) for becomes while
    looped = FLOW.replace("for (x = 0; x < 3; x++)\n        act(x);", "while (x < 3)\n        act(x++);")
    assert not no_figure(build_view(c_graph(looped, name="s.c"), "flowchart", "step", baseline=old))


# 04_call_tree: several calls between the same two functions are one line with ×N, in every format
def test_call_count_is_shown_as_times_n(c_graph):
    view = build_view(c_graph("void f(void) { }\nvoid g(void) { f(); f(); f(); }\n"), "calltree", "g")
    edge = view["edges"][0]
    assert (edge["weight"], edge["label"]) == (3, "×3")
    assert '"×3"' in render(view, "json")
    assert '|"×3"|' in render(view, "mermaid")
    assert 'label="×3"' in render(view, "dot")
    root = ET.fromstring(render(view, "svg"))
    group = next(g for g in root.iter(f"{SVG}g") if g.get("class") == "edge")
    assert group.get("data-weight") == "3" and [t.text for t in group.iter(f"{SVG}text")] == ["×3"]
    one = build_view(c_graph("void f(void) { }\nvoid g(void) { f(); }\n"), "calltree", "g")
    assert (one["edges"][0]["weight"], one["edges"][0]["label"]) == (1, "")


# (g) function pointer candidates: dashed and distinct from direct calls
def test_g_candidate_edges_are_dashed(c_graph):
    g = c_graph("""\
        void on_a(int v) { }
        void on_b(int v) { }
        static void (*handler)(int) = on_a;
        void set(int k) { if (k) handler = on_b; }
        void fire(void) { handler(1); on_a(2); }
        """)
    view = build_view(g, "calltree", "fire")
    edges = {(e["to"].split("::")[1], e["certainty"]): e for e in view["edges"] if e["from"].endswith("::fire")}
    assert set(edges) == {("on_a", "direct"), ("on_b", "candidate")}
    assert edges[("on_b", "candidate")]["type"] == "call-indirect"
    assert edges[("on_b", "candidate")]["label"] == "via handler"
    assert edges[("on_a", "direct")]["type"] == "call"
    root = ET.fromstring(render(view, "svg"))
    dashes = {}
    for group in root.iter(f"{SVG}g"):
        if group.get("class") == "edge":
            dashes[group.get("data-to").split("::")[1]] = group.find(f"{SVG}polyline").get("stroke-dasharray")
    assert dashes["on_b"] and not dashes["on_a"]
    assert "-.->" in render(view, "mermaid") and "style=dashed" in render(view, "dot")


# (h) unresolved callee: ghost box and a warning with the reason and the place
def test_h_unresolved_callee_is_ghost_with_reason(c_graph):
    g = c_graph("""\
        void run(void (*cb)(void))
        {
            nowhere(1);
            cb();
        }
        """, lenient=True)
    view = build_view(g, "calltree", "run")
    ghosts = {n["label"]: n for n in view["nodes"] if n["type"] == "ghost"}
    assert set(ghosts) == {"nowhere", "cb"}
    assert ghosts["nowhere"]["reason"] == "宣言が無い (暗黙の関数宣言)"
    certainty = {e["to"]: e["certainty"] for e in view["edges"]}
    assert certainty[ghosts["nowhere"]["id"]] == "unresolved"       # never "direct" (dotted line, not solid)
    assert certainty[ghosts["cb"]["id"]] == "unresolved"         # a pointer with no assignment is not a candidate
    warnings = {w["message"]: w.get("location") for w in view["warnings"]}
    assert warnings["呼び先 nowhere を解決できない: 宣言が無い (暗黙の関数宣言)"] == {"file": "main.c", "line": 3}
    assert warnings["呼び先 cb を解決できない: 関数ポインタの代入元が見つからない"] == {"file": "main.c", "line": 4}
    _, group = svg_node_texts(render(view, "svg"), ghosts["nowhere"]["id"])
    assert group.get("data-type") == "ghost"
    assert any(el.get("stroke-dasharray") for el in group.iter())
