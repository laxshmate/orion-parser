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
        "center": 0, "c1": 1, "c2": 2, "p1": -1, "p2": -2}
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
    assert texts == ["poll"] and node(view, "poll")["detail"] == "" and "wamei" not in node(view, "poll")
    mermaid = render(view, "mermaid")
    assert '"センサ値を読む<br/>read_sensor"' in mermaid
    assert "センサ値を読む\\nread_sensor" in render(view, "dot")


# (d) cut by depth: cut=true, ⋯ on the box, the names in the warnings
def test_d_cut_nodes_say_so(c_graph):
    view = build_view(c_graph(CHAIN), "calltree", "center")
    cut = {n["label"] for n in view["nodes"] if n["cut"]}
    assert cut == {"c2", "p2"}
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
    assert not node(view, "c4")["cut"] and not any("呼び先の深さ" in w["message"] for w in view["warnings"])


# (e) diff marks: colour and text, with a legend inside the figure
def test_e_diff_marks_colour_and_text_with_legend(c_graph):
    old = c_graph("""\
        /* 旧名 */
        void keep(void) { }
        void gone(void) { }
        void main_task(void) { keep(); gone(); }
        """, name="old.c")
    new = c_graph("""\
        /* 新名 */
        void keep(void) { }
        void fresh(void) { }
        void main_task(void) { keep(); fresh(); }
        """, name="old.c")
    view = build_view(new, "calltree", "main_task", baseline=old)
    change = {n["label"]: n["change"] for n in view["nodes"]}
    assert change == {"main_task": "same", "keep": "changed", "fresh": "added", "gone": "removed"}
    assert view["diff"] == {"baseline": "コールツリー: main_task", "added": 2, "removed": 2, "changed": 1}
    svg = render(view, "svg")
    for label, word, colour in (("fresh", "追加", "#2e7d32"), ("gone", "削除", "#c62828"),
                                ("keep", "変更", "#f9a825")):
        texts, group = svg_node_texts(svg, node(view, label)["id"])
        assert word in texts, (label, texts)                                   # text
        assert any(el.get("stroke") == colour for el in group.iter() if el.get("stroke")), label   # colour
    _, gone = svg_node_texts(svg, node(view, "gone")["id"])
    assert any(t.get("text-decoration") == "line-through" for t in gone.iter(f"{SVG}text"))
    assert any(el.tag == f"{SVG}line" and el.get("stroke") == "#c62828" for el in gone.iter())   # strike line
    root = ET.fromstring(svg)
    legend = [g for g in root.iter(f"{SVG}g") if g.get("class") == "legend"]
    legend_text = " ".join(t.text for g in legend for t in g.iter(f"{SVG}text"))
    assert "凡例" in legend_text and "追加 = 緑枠" in legend_text and "削除 = 赤・取り消し線" in legend_text \
        and "変更 = 黄" in legend_text
    mermaid = render(view, "mermaid")
    assert "【追加】" in mermaid and "【削除】" in mermaid and "【変更】" in mermaid and '"凡例"' in mermaid
    # diff_views on two prepared views gives the same marks
    assert diff_views(build_view(old, "calltree", "main_task"), build_view(new, "calltree", "main_task")) == view


FLOW = """\
int sensor(void);
void act(int);
void step(int x)
{
    int v = sensor();
    act(v + x);
}
"""
FLOW_BRANCH = """\
int sensor(void);
void act(int);
void step(int x)
{
    int v = sensor();
    if (v > 3)
        act(v + x);
}
"""


# (f) zero diff: "no figure needed"; adding a branch: no such warning
def test_f_no_figure_needed_only_without_changes(c_graph):
    old = c_graph(FLOW, name="s.c")
    view = build_view(c_graph(FLOW, name="s.c"), "flowchart", "step", baseline=old)
    assert all(n["change"] == "same" for n in view["nodes"])
    assert [w["message"] for w in view["warnings"] if "図不要" in w["message"]] == [MSG_NO_FIGURE]
    changed = build_view(c_graph(FLOW_BRANCH, name="s.c"), "flowchart", "step", baseline=old)
    assert node(changed, "v > 3")["change"] == "added"
    assert not [w for w in changed["warnings"] if "図不要" in w["message"]]
    # a reordered call is a change too
    swapped = FLOW.replace("int v = sensor();\n    act(v + x);", "act(x);\n    int v = sensor();")
    view = build_view(c_graph(swapped, name="s.c"), "flowchart", "step", baseline=old)
    assert not [w for w in view["warnings"] if "図不要" in w["message"]]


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
        """)
    view = build_view(g, "calltree", "run")
    ghosts = {n["label"]: n for n in view["nodes"] if n["type"] == "ghost"}
    assert set(ghosts) == {"nowhere", "cb"}
    assert ghosts["nowhere"]["reason"] == "宣言が見つからない"
    warnings = {w["message"]: w.get("location") for w in view["warnings"]}
    assert warnings["呼び先 nowhere を解決できない: 宣言が見つからない"] == {"file": "main.c", "line": 3}
    assert warnings["呼び先 cb を解決できない: 関数ポインタの代入元が見つからない"] == {"file": "main.c", "line": 4}
    _, group = svg_node_texts(render(view, "svg"), ghosts["nowhere"]["id"])
    assert group.get("data-type") == "ghost"
    assert any(el.get("stroke-dasharray") for el in group.iter())
