"""Python figures (python-property-graph-spec.md §14.1): the C practice rules (tests/graph/test_guidelines.py
(a)–(h)) for Python, and the Python parts (exceptions, comprehensions, classes, instance variables)."""
import textwrap
import xml.etree.ElementTree as ET

import pytest

from orionparser.graph.py_builder import build_py_graph
from orionparser.graph.py_views import build_py_view
from orionparser.graph.render import FORMATS, render
from orionparser.graph.views import MSG_NO_FIGURE, ViewError

SVG = "{http://www.w3.org/2000/svg}"


@pytest.fixture
def py_graph(tmp_path):
    def build(source, name="m.py"):
        path = tmp_path / name
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        return build_py_graph(path, root=tmp_path)
    return build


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


def edge_dashes(view):
    root = ET.fromstring(render(view, "svg"))
    return {(g.get("data-from"), g.get("data-to")): g.find(f"{SVG}polyline").get("stroke-dasharray")
            for g in root.iter(f"{SVG}g") if g.get("class") == "edge"}


CHAIN = """\
def c4(): pass
def c3(): c4()
def c2(): c3()
def c1(): c2()
def center(): c1()
def p1(): center()
def p2(): p1()
def p3(): p2()
"""


# (a) default depth: callees 2, callers 2, the third level is not drawn
def test_a_default_depth_two_callees_two_callers(py_graph):
    view = build_py_view(py_graph(CHAIN), "calltree", "center")
    assert labels(view) == {"center", "c1", "c2", "p1", "p2"}
    levels = {n["label"]: n["metrics"]["level"] for n in view["nodes"]}
    assert levels == {"center": 1, "c1": 2, "c2": 3, "p1": 0, "p2": -1}
    assert view["options"] == {"depth": 2, "callerDepth": 2}
    deeper = build_py_view(py_graph(CHAIN), "calltree", "center", depth=3, caller_depth=3)
    assert {"c3", "p3"} <= labels(deeper)


# (b) more than 20 nodes: the split warning; exactly 20: none
def test_b_split_warning_above_twenty_nodes(py_graph):
    def fan(n):
        return "".join(f"def f{i}(): pass\n" for i in range(n)) + "def hub():\n" + "".join(
            f"    f{i}()\n" for i in range(n))
    many = build_py_view(py_graph(fan(20)), "calltree", "hub")
    assert len(many["nodes"]) == 21 and "21" in many["warnings"][0]["message"]
    exact = build_py_view(py_graph(fan(19)), "calltree", "hub")
    assert len(exact["nodes"]) == 20 and not any("20 を超えた" in w["message"] for w in exact["warnings"])


# (c) two-tier box: the docstring's first line above, the def's name below
def test_c_two_tier_box_with_docstring_first_line(py_graph):
    view = build_py_view(py_graph('''\
        def helper():
            """補助する

            詳しい説明。
            """

        def run():
            helper()
        '''), "calltree", "run")
    box = node(view, "helper")
    assert box["wamei"] == "補助する" and box["detail"] == "補助する"
    assert node(view, "run")["wamei"] == ""
    texts, _ = svg_node_texts(render(view, "svg"), box["id"])
    assert texts[:2] == ["補助する", "helper"]


# (d) cut by depth: cut="stop", ⋯ on the box, names in warnings
def test_d_cut_nodes_say_so(py_graph):
    view = build_py_view(py_graph(CHAIN), "calltree", "center")
    cut = {n["label"] for n in view["nodes"] if n.get("cut") == "stop"}
    assert cut == {"c2", "p2"}
    messages = " ".join(w["message"] for w in view["warnings"])
    assert "c2" in messages and "p2" in messages
    texts, _ = svg_node_texts(render(view, "svg"), node(view, "c2")["id"])
    assert any("⋯" in (t or "") for t in texts)


OLD_TREE = """\
def keep(): pass
def gone(): pass
def main_task():
    keep()
    gone()
"""
NEW_TREE = '''\
def keep():
    """変えた"""
def fresh(): pass
def main_task():
    keep()
    fresh()
'''


# (e) diff marks with a baseline file: 04_call_tree colours for call trees, 03_dfd for the others
def test_e_calltree_diff_marks(py_graph):
    old, new = py_graph(OLD_TREE, "old.py"), py_graph(NEW_TREE, "new.py")
    view = build_py_view(new, "calltree", "main_task", baseline=old)
    change = {n["label"]: n["change"] for n in view["nodes"]}
    assert change == {"main_task": "same", "keep": "changed", "fresh": "added", "gone": "removed"}
    assert view["diff"]["added"] >= 1 and view["diff"]["removed"] >= 1
    svg = render(view, "svg")
    texts, group = svg_node_texts(svg, node(view, "fresh")["id"])
    assert "追加" in texts
    assert next(el for el in group if el.tag == f"{SVG}rect").get("fill") == "#FFE6CC"
    assert "凡例" in svg and "classDef added fill:#FFE6CC" in render(view, "mermaid")


def test_e_dfd_and_flowchart_diff(py_graph):
    old = py_graph("g = 0\ndef a():\n    global g\n    g = 1\ndef b():\n    global g\n    g = 2\n", "o.py")
    new = py_graph("g = 0\ndef a():\n    global g\n    g = 5\ndef c():\n    x = g\n", "n.py")
    view = build_py_view(new, "dfd", "g", baseline=old)
    marks = {n["label"]: n["change"] for n in view["nodes"]}
    assert marks["g = 5"] == "changed" and marks["x = g"] == "added" and marks["g = 2"] == "removed"
    assert "追加 = 緑枠" in render(view, "svg")


FLOW = """\
def step(x):
    v = sensor()
    act(v + x)
    for i in range(3):
        act(i)
"""


# (f) 12_flowchart §5: local changes keep "no figure needed"; a new branch does not
def test_f_no_figure_needed_on_structure(py_graph):
    old = py_graph(FLOW, "o.py")
    local = build_py_view(py_graph(FLOW.replace("act(v + x)", "act(v * 2 + x)"), "n.py"), "flowchart", "step",
                          baseline=old)
    assert any(n["change"] != "same" for n in local["nodes"])
    assert MSG_NO_FIGURE in [w["message"] for w in local["warnings"]]
    branch = build_py_view(py_graph(FLOW.replace("    act(v + x)\n", "    if v > 3:\n        act(v + x)\n"), "b.py"),
                           "flowchart", "step", baseline=old)
    assert node(branch, "if v > 3")["change"] == "added"
    assert MSG_NO_FIGURE not in [w["message"] for w in branch["warnings"]]


def test_call_count_is_shown_as_times_n(py_graph):
    view = build_py_view(py_graph("def f(): pass\ndef g():\n    f()\n    f()\n    f()\n"), "calltree", "g")
    edge = view["edges"][0]
    assert (edge["weight"], edge["label"]) == (3, "×3")
    assert '|"×3"|' in render(view, "mermaid") and 'label="×3"' in render(view, "dot")


# (g) candidates (a method an override may replace): dashed, distinct from direct calls
def test_g_candidate_edges_are_dashed(py_graph):
    g = py_graph("""\
        class Base:
            def run(self):
                self.hook()
                helper()
            def hook(self): pass
        class Child(Base):
            def hook(self): pass
        def helper(): pass
        """)
    view = build_py_view(g, "calltree", "Base.run")
    by_label = {node_["label"]: node_["id"] for node_ in view["nodes"]}
    edges = {e["to"]: e for e in view["edges"]}
    assert edges[by_label["Base.hook"]]["certainty"] == "candidate"
    assert edges[by_label["Child.hook"]]["type"] == "call-indirect"
    assert edges[by_label["helper"]]["certainty"] == "direct" and edges[by_label["helper"]]["type"] == "call"
    dashes = edge_dashes(view)
    center = by_label["Base.run"]
    assert dashes[(center, by_label["Child.hook"])] and not dashes[(center, by_label["helper"])]
    assert "-.->" in render(view, "mermaid") and "style=dashed" in render(view, "dot")


# (h) unresolved callees (builtins, outside modules, dynamic): ghost boxes with the reason
def test_h_unresolved_callee_is_ghost_with_reason(py_graph):
    view = build_py_view(py_graph("""\
        import json

        def run(cb, items):
            json.dumps(items)
            cb()
            len(items)
        """), "calltree", "run")
    ghosts = {n["label"]: n for n in view["nodes"] if n["type"] == "ghost"}
    assert {"json.dumps", "cb", "len"} <= set(ghosts)
    assert ghosts["len"]["reason"] == "組込み関数"
    assert ghosts["cb"]["reason"]
    certainty = {e["to"]: e["certainty"] for e in view["edges"]}
    assert certainty[ghosts["cb"]["id"]] == "unresolved"
    warning = next(w for w in view["warnings"] if w["message"].startswith("呼び先 cb を解決できない"))
    assert warning["location"]["line"] == 5
    dashes = edge_dashes(view)
    assert any(d == "1 3" for d in dashes.values())


# ------------------------------------------------------------------------------ Python parts
def test_calltree_qualnames_nested_and_file_prefix(py_graph):
    g = py_graph("""\
        def outer():
            def inner():
                return 1
            return inner()

        class K:
            def m(self):
                return outer()
        """)
    assert node(build_py_view(g, "calltree", "outer.<locals>.inner"), "outer.<locals>.inner")["metrics"]["center"] == 1
    view = build_py_view(g, "calltree", "m.py::K.m")
    assert "outer" in labels(view) and "outer.<locals>.inner" in labels(view)
    with pytest.raises(ViewError):
        build_py_view(g, "calltree", "nothere")


def test_flowchart_exceptions_loops_and_comprehension(py_graph):
    view = build_py_view(py_graph('''\
        def f(xs):
            """合計"""
            total = 0
            try:
                for x in xs:
                    if x < 0:
                        continue
                    if x > 9:
                        break
                    total += sum(y for y in range(x))
                else:
                    print("done")
            except ValueError as e:
                raise RuntimeError() from e
            finally:
                print("fin")
            with open("a") as h:
                h.write(str(total))
            match total:
                case 0:
                    return None
                case _:
                    return total
        '''), "flowchart", "f")
    names = labels(view)
    assert {"f", "total = 0", "for x in xs", "if x < 0", "except ValueError as e", "match total", "case 0",
            "with open(\"a\")", "終了"} <= names
    assert '"""合計"""' not in names and node(view, "f")["detail"] == "合計"
    assert not any(n["label"] in ("break", "continue") for n in view["nodes"])
    edge_labels = {e["label"] for e in view["edges"]}
    assert "真 / continue" in edge_labels and "真 / break" in edge_labels
    exceptions = [e for e in view["edges"] if e["type"] == "exception"]
    assert exceptions and all(e["label"] == "例外" for e in exceptions)
    assert all(edge_dashes(view)[(e["from"], e["to"])] == "1 3" for e in exceptions)
    comp = node(view, "total += sum(y for y in range(x))")
    assert "genexpr: for y in range(x)" in comp["detail"]
    assert node(view, "print(\"done\")")["type"] == "io"


def test_flowchart_module_class_body_and_lambda(py_graph):
    g = py_graph("""\
        import os
        X = 1
        class C:
            y = 2
            if X:
                z = 3
        f = lambda a: a + 1
        """)
    assert {"import os", "X = 1", "class C"} <= labels(build_py_view(g, "flowchart", "<module>"))
    assert {"y = 2", "if X", "z = 3"} <= labels(build_py_view(g, "flowchart", "C"))
    assert "a + 1" in " ".join(labels(build_py_view(g, "flowchart", "<lambda>")))


def test_dfd_local_global_and_instance_variable(py_graph):
    g = py_graph("""\
        COUNT = 0

        def bump():
            global COUNT
            COUNT += 1

        def show():
            return COUNT

        class Box:
            def __init__(self):
                self.size = 1
            def grow(self):
                self.size = self.size * 2
                n = self.size
                return n
        """)
    glob = build_py_view(g, "dfd", "COUNT")
    assert {"COUNT", "COUNT = 0", "COUNT += 1", "return COUNT"} <= labels(glob)
    kinds = {(e["type"]) for e in glob["edges"]}
    assert {"data-read", "data-write"} <= kinds
    attr = build_py_view(g, "dfd", "Box.size")
    assert {"Box.size", "self.size = 1", "self.size = self.size * 2", "n = self.size"} <= labels(attr)
    local = build_py_view(g, "dfd", "n", scope="Box.grow")
    assert any(e["type"] == "flow" for e in local["edges"])


def test_classgraph_members(py_graph):
    g = py_graph('''\
        import abc

        class Base(abc.ABC):
            """土台"""
            kind = "base"

            def __init__(self):
                self.name = "b"

            @staticmethod
            def make(): pass

            @classmethod
            def build(cls): pass

            @property
            def label(self):
                return self.name

            async def fetch(self): pass

        @dataclass_like
        class Child(Base):
            def reset(self):
                self.name = ""
                self.extra = 1
        ''')
    whole = build_py_view(g, "classgraph")
    assert {"class Base", "class Child"} <= labels(whole)
    view = build_py_view(g, "classgraph", "Child")
    assert {"class Child", "class Base", "reset()", "self.name", "self.extra"} <= labels(view)
    assert node(view, "class Base").get("cut") == "stop"
    assert any(e["label"] == "継承" for e in view["edges"])
    base = build_py_view(g, "classgraph", "Base")
    methods = {n["label"]: n.get("method_kind") for n in base["nodes"] if n.get("member") == "method"}
    assert methods["make()"] == ["staticmethod"] and methods["build()"] == ["classmethod"]
    assert methods["label()"] == ["property"] and methods["fetch()"] == ["async"]
    assert "kind" in labels(base) and "abc.ABC" in labels(base)
    assert "__init__" in node(base, "self.name")["detail"]
    assert "土台" in node(base, "class Base")["detail"]


def test_structgraph_is_c_only(py_graph):
    with pytest.raises(ViewError, match="C 専用"):
        build_py_view(py_graph("x = 1\n"), "structgraph")


@pytest.mark.parametrize("kind, symbol", [("calltree", "Base.run"), ("flowchart", "Base.run"),
                                          ("dfd", "helper"), ("classgraph", None)])
@pytest.mark.parametrize("fmt", FORMATS)
def test_every_format_renders_deterministically(py_graph, kind, symbol, fmt):
    source = """\
        class Base:
            def run(self):
                try:
                    self.hook()
                except OSError:
                    helper()
            def hook(self): pass
        def helper(): pass
        """
    view = build_py_view(py_graph(source), kind, symbol)
    text = render(view, fmt)
    assert text.strip() and render(build_py_view(py_graph(source), kind, symbol), fmt) == text
    if fmt == "svg":
        ET.fromstring(text)


# -- spec §17.7: implicit exception edges, the with that swallows, unreachable statements -------------------------
FLOW_16 = '''\
    def f(x, cm):
        y = x + 1
        try:
            z = y * 2
        except ValueError:
            z = 0
        with cm:
            w = z // x
        return w
        print("never")
    '''


def test_flowchart_hides_implicit_exception_edges_except_into_handlers(py_graph):
    g = py_graph(FLOW_16)
    view = build_py_view(g, "flowchart", "f")
    ids = {n["id"]: n["label"] for n in view["nodes"]}
    # into the except clause: drawn (the try's structure); to the function's exit by an exception: not drawn
    exc = [(ids[e["from"]], ids[e["to"]]) for e in view["edges"] if e["type"] == "exception"]
    assert ("z = y * 2", "except ValueError") in exc
    # the except clause that does not match re-raises (drawn); `y = x + 1` failing leaves the function (not drawn)
    assert ("except ValueError", "例外で終了") in exc
    assert ("y = x + 1", "例外で終了") not in exc
    full = build_py_view(g, "flowchart", "f", show_implicit=True)
    full_ids = {n["id"]: n["label"] for n in full["nodes"]}
    assert any(full_ids[e["to"]] == "例外で終了" and full_ids[e["from"]] == "y = x + 1" for e in full["edges"])


def test_flowchart_suppress_edge_is_dashed_and_labelled(py_graph):
    view = build_py_view(py_graph(FLOW_16), "flowchart", "f", show_implicit=True)
    ids = {n["id"]: n for n in view["nodes"]}
    suppress = [e for e in view["edges"] if e["type"] == "suppress"]
    assert suppress and all(e["label"] == "握りつぶし" for e in suppress)
    assert {ids[e["to"]]["label"] for e in suppress} == {"return w"}
    for fmt in FORMATS:
        out = render(view, fmt)
        assert out
    assert "stroke-dasharray" in render(view, "svg")


def test_flowchart_draws_unreachable_statements_faded(py_graph):
    view = build_py_view(py_graph(FLOW_16), "flowchart", "f")
    never = node(view, 'print("never")')
    assert never["type"] == "ghost" and "到達しない" in never.get("detail", "")
    assert any("到達しない文" in w["message"] for w in view["warnings"])


def test_calltree_counts_each_call_of_a_recursion_once(tmp_path):
    """The walk to the callees and the one to the callers both meet a call on a cycle (it was counted twice)."""
    path = tmp_path / "r.py"
    path.write_text("def a(n):\n    return a(n - 1) + b(n) if n else 0\n\n\ndef b(n):\n    return a(n) + a(n)\n",
                    encoding="utf-8")
    view = build_py_view(build_py_graph(path), "calltree", "a")
    name = {node["id"]: node["label"] for node in view["nodes"]}
    assert {(name[e["from"]], name[e["to"]]): e["weight"] for e in view["edges"]} == \
        {("a", "a"): 1, ("a", "b"): 1, ("b", "a"): 2}
