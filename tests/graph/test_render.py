"""Rendering the common shape (docs/specs/c-property-graph-spec.md §9): json / mermaid / dot / svg."""
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

import pytest

from conftest import DOT, HAS_CPP, TRIVIEW
from orionparser.graph.c_builder import build_c_graph
from orionparser.graph.render import FORMATS, dot_text, mermaid_text, render
from orionparser.graph.views import build_view
from orionparser.languages.c.source_map import analyze_c_unit

SVG = "{http://www.w3.org/2000/svg}"

SAMPLE = """\
int printf(const char *, ...);
struct pt { int x; struct pt *next; };
static struct pt g_pt;
/* 加算する */
int add(int a, int b) { return a + b; }
void run(int n)
{
    int i;
    for (i = 0; i < n; i++) {
        if (i < 2 && n > 3) {
            g_pt.x = add(i, n);
        } else {
            printf("a<b & \\"q\\" | {x}\\n");
        }
    }
}
"""

VIEWS = [("flowchart", "run"), ("calltree", "run"), ("dfd", "g_pt"), ("structgraph", "pt")]


def parse_svg(text):
    return ET.fromstring(text)


def node_boxes(root):
    boxes = {}
    for group in root.iter(f"{SVG}g"):
        if group.get("class") == "node":
            x, y, w, h = (float(v) for v in group.get("data-bbox").split())
            boxes[group.get("data-id")] = (x, y, w, h)
    return boxes


def assert_layout_sound(svg_text, view):
    """No two node boxes intersect, and every edge starts on its source box and ends on its target box."""
    root = parse_svg(svg_text)
    boxes = node_boxes(root)
    assert set(boxes) == {n["id"] for n in view["nodes"]}
    items = sorted(boxes.items())
    for i, (a, (ax, ay, aw, ah)) in enumerate(items):
        for b, (bx, by, bw, bh) in items[i + 1:]:
            overlap = ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah
            assert not overlap, (a, b)

    def on_border(point, box):
        (px, py), (x, y, w, h) = point, box
        inside = x - 0.6 <= px <= x + w + 0.6 and y - 0.6 <= py <= y + h + 0.6
        border = min(abs(px - x), abs(px - x - w), abs(py - y), abs(py - y - h)) <= 0.6
        return inside and border

    count = 0
    for group in root.iter(f"{SVG}g"):
        if group.get("class") != "edge":
            continue
        line = group.find(f"{SVG}polyline")
        points = [tuple(float(v) for v in p.split(",")) for p in line.get("points").split()]
        source, target = boxes[group.get("data-from")], boxes[group.get("data-to")]
        assert on_border(points[0], source), (group.get("data-from"), points[0], source)
        assert on_border(points[-1], target), (group.get("data-to"), points[-1], target)
        count += 1
    assert count == len(view["edges"])


@pytest.fixture
def sample(c_graph):
    return c_graph(SAMPLE)


@pytest.mark.parametrize("kind, symbol", VIEWS)
@pytest.mark.parametrize("fmt", FORMATS)
def test_every_format_is_not_empty_and_deterministic(sample, kind, symbol, fmt):
    view = build_view(sample, kind, symbol)
    text = render(view, fmt)
    assert text.strip()
    assert render(build_view(sample, kind, symbol), fmt) == text
    if fmt == "json":
        assert json.loads(text) == view
    if fmt == "svg":
        parse_svg(text)
    if fmt == "mermaid":
        assert text.startswith("flowchart TD\n")


@pytest.mark.parametrize("kind, symbol", VIEWS)
def test_svg_layout_has_no_overlap_and_edges_hit_their_nodes(sample, kind, symbol):
    view = build_view(sample, kind, symbol)
    assert_layout_sound(render(view, "svg"), view)


@pytest.mark.skipif(DOT is None, reason="Graphviz dot not installed")
@pytest.mark.parametrize("kind, symbol", VIEWS)
def test_dot_is_accepted_by_graphviz(sample, kind, symbol, tmp_path):
    view = build_view(sample, kind, symbol)
    source = tmp_path / "g.dot"
    source.write_text(render(view, "dot"), encoding="utf-8")
    result = subprocess.run([DOT, "-Tsvg", str(source)], capture_output=True)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    out = ET.fromstring(result.stdout)
    titles = [t.text for t in out.iter(f"{SVG}title")]
    assert set(n["id"] for n in view["nodes"]) <= set(titles)
    if kind == "flowchart":
        # the label with quotes, '<', '&', '|', '{' survives the round trip through dot
        texts = "".join(t.text or "" for t in out.iter(f"{SVG}text"))
        assert 'printf("a<b & \\"q\\" | {x}\\n")' in texts


def test_svg_escapes_labels_and_keeps_japanese(sample):
    view = build_view(sample, "flowchart", "run")
    text = render(view, "svg")
    root = parse_svg(text)        # well-formed despite '<' '&' '"' in labels
    texts = [t.text for t in root.iter(f"{SVG}text") if t.text]
    assert any('printf("a<b &' in t for t in texts)
    assert "i &lt; 2 &amp;&amp; n &gt; 3" in text and "i < 2 && n > 3" not in text
    assert "フローチャート: run" in texts and "真" in texts and "偽" in texts


def test_mermaid_escapes_dangerous_characters(sample):
    view = build_view(sample, "flowchart", "run")
    text = render(view, "mermaid")
    for line in text.splitlines()[2:]:
        if line.strip().startswith(("%%", "classDef", "class ", "linkStyle", "subgraph", "end")):
            continue
        for label in re.findall(r'"([^"]*)"', line):
            raw = re.sub(r"#\w+;", "", label.replace("<br/>", ""))     # entity codes are the escapes
            assert not set(raw) & set('"<>&|{}[];`#'), (line, label)
    assert mermaid_text('a<b & "q" | {x}') == "a#lt;b #amp; #quot;q#quot; #124; #123;x#125;"
    shapes = {n["type"]: n for n in view["nodes"]}
    assert '{"i #lt; 2 #amp;#amp; n #gt; 3"}' in text        # decision = rhombus
    assert '(["run"])' in text                               # start = stadium
    assert any(line.strip().endswith('"]]') for line in text.splitlines())   # function = subroutine
    assert shapes["loop-start"]


def test_dot_text_escapes_backslash_then_quote():
    assert dot_text('a\\n"b"\nc') == 'a\\\\n\\"b\\"\\nc'


def test_shapes_by_type_in_svg(sample):
    view = build_view(sample, "flowchart", "run")
    root = parse_svg(render(view, "svg"))
    shape = {}
    for group in root.iter(f"{SVG}g"):
        if group.get("class") == "node":
            first = next(child for child in group if child.tag != f"{SVG}title")
            shape[group.get("data-type")] = (first.tag.replace(SVG, ""), first.get("rx"),
                                             len((first.get("points") or "").split()))
    assert shape["decision"] == ("polygon", None, 4)            # diamond
    assert shape["loop-start"] == ("polygon", None, 6)          # hexagon
    assert shape["io"] == ("polygon", None, 4)                  # parallelogram
    assert shape["start"][0] == "rect" and float(shape["start"][1]) > 4   # stadium


@pytest.mark.skipif(not (HAS_CPP and (TRIVIEW / "samples" / "adc.c").exists()),
                    reason="needs vscode-triview samples and a C preprocessor")
@pytest.mark.parametrize("kind, symbol", [("flowchart", "sensor_task"), ("flowchart", "adc_poll"),
                                          ("calltree", "adc_poll"), ("calltree", "sensor_task"),
                                          ("dfd", "latch"), ("structgraph", "sensor")])
def test_triview_sample_layout(kind, symbol):
    path = TRIVIEW / "samples" / "adc.c"
    g = build_c_graph(analyze_c_unit(path, root=path.parent), root=path.parent)
    view = build_view(g, kind, symbol)
    assert_layout_sound(render(view, "svg"), view)
