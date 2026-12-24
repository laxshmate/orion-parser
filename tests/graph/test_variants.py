"""All-branch graph and select_config (spec §12.12)."""
from pathlib import Path
import sys
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.graph.variants import NotExtractable, build_all_variants, select_config
from orionparser.graph.views import build_view
from orionparser.languages.c.source_map import analyze_c_unit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "conformance"))
from check_c_graph import facts_from_graph  # noqa: E402

SOURCE = textwrap.dedent("""\
    int g(int);
    int h(int);
    #ifdef EXTRA
    int extra(void) { return g(9); }
    #endif
    int f(int x)
    {
        int r = 0;
    #if LEVEL > 1
        r = g(1);
        if (x) r += h(2);
    #elif defined(FAST)
        r = h(3);
    #else
        r = g(4);
    #endif
    #ifdef TRACE
        g(5);
    #ifdef DEEP
        h(6);
    #endif
    #endif
        switch (x) {
        case 1:
    #ifdef LOUD
            g(7);
    #endif
            h(8);
            break;
        }
    #ifdef BROKEN
    #error "no BROKEN builds"
    #endif
        return r;
    }
    """)


def facts(g, file):
    return [(f["name"], f["calls"], f["counts"]) for f in facts_from_graph(g, file)]


@pytest.fixture()
def source(tmp_path):
    path = tmp_path / "v.c"
    path.write_text(SOURCE, encoding="utf-8")
    return path


def fresh(path, defines):
    return build_c_graph(analyze_c_unit(path, defines=defines, root=path.parent), root=path.parent)


def test_select_config_equals_preprocessing_again(source):
    full = build_all_variants(source)
    assert full.graph["variants"]["runs"] >= 6
    inactive = [d for _, d in full.nodes(data=True) if not d["active"]]
    assert {d.get("callee_name") for d in inactive if d["kind"] == M.CALL} >= {"g", "h"}
    for defines in ([], ["EXTRA"], ["LEVEL=2"], ["FAST"], ["TRACE"], ["TRACE", "DEEP"], ["EXTRA", "FAST"],
                    ["LEVEL=2", "TRACE"]):
        selected = select_config(full, defines, layers=[M.AST, M.CALL_LAYER])
        assert facts(selected, str(source)) == facts(fresh(source, defines), str(source)), defines
    # the default configuration with every layer is the ordinary graph
    assert facts(select_config(full, []), str(source)) == facts(fresh(source, []), str(source))


def test_regions_that_cannot_be_taken_apart(source):
    full = build_all_variants(source)
    regions = {(r["start_line"], r["condition"]): r["reason"] for r in full.graph["config_only_regions"]}
    # the statement after `case 1:` belongs to the label: switching it changes the tree around it
    assert any(line == 25 and "LOUD" in cond for line, cond in regions)
    assert any("#error" in reason for reason in regions.values())
    with pytest.raises(NotExtractable) as refused:
        select_config(full, ["LOUD"])
    assert "v.c:25" in refused.value.reasons[0]
    with pytest.raises(NotExtractable):
        select_config(full, ["BROKEN"])


def test_cfg_needs_one_group_per_function(source):
    full = build_all_variants(source)
    select_config(full, ["FAST", "TRACE"], layers=[M.AST, M.CALL_LAYER])        # the tree combines
    with pytest.raises(NotExtractable) as refused:
        select_config(full, ["FAST", "TRACE"])                                   # the flow was analyzed per group
    assert "cfg" in refused.value.reasons[0]
    assert facts(select_config(full, ["TRACE"]), str(source)) == facts(fresh(source, ["TRACE"]), str(source))


def test_flowchart_with_inactive_branches(source):
    full = build_all_variants(source)
    plain = build_view(full, "flowchart", "f")
    every = build_view(full, "flowchart", "f", variants="all")
    labels = {n["label"]: n for n in every["nodes"]}
    assert "r = h(3)" in labels and labels["r = h(3)"]["type"] == "variant" and labels["r = h(3)"]["variants"]
    assert "r = h(3)" not in {n["label"] for n in plain["nodes"]}


def test_block_scope_declarations_in_a_branch_keep_one_all_branch_graph(tmp_path):
    """The block that declares something defined outside is not its AST parent (spec §12.7)."""
    path = tmp_path / "v.c"
    path.write_text("int g;\nvoid a(void) {\n#ifdef X\n    extern int g;\n    g = 1;\n#endif\n}\n"
                    "int q(void);\nvoid b(void) {\n#ifdef Y\n    extern int q(void);\n#endif\n    q();\n}\n"
                    "int q(void) { return 0; }\n", encoding="utf-8")
    full = build_all_variants(path)
    assert not [w for w in full.graph.get("warnings", ()) if "構成ごとに解析する" in w["message"]]
