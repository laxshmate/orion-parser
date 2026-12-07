"""The entry point graph_for_config gives, for every analyzable configuration of tests/conformance/c_variants/,
the graph built afresh: node IDs, every attribute, every edge (check_c_variants.differences), and the four
figures built from both graphs (what the engine returns on either path).  No configuration ends refused.
"""
import importlib.util
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
CASES = Path(__file__).resolve().parent / "c_variants"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("check_c_variants", TOOLS / "check_c_variants.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

from orionparser.graph import model as M  # noqa: E402
from orionparser.graph.c_builder import build_c_graph  # noqa: E402
from orionparser.graph.variants import build_all_variants, graph_for_config  # noqa: E402
from orionparser.graph.views import ViewError, build_view  # noqa: E402
from orionparser.languages.c.source_map import analyze_c_unit  # noqa: E402


def _figures(g, functions):
    out = {}
    for kind in ("flowchart", "calltree", "dfd", "structgraph"):
        for symbol in functions[:2] if kind in ("flowchart", "calltree") else [None]:
            try:
                view = build_view(g, kind, symbol)
            except ViewError as error:
                view = {"error": str(error)}
            view.pop("elapsedMs", None)
            out[(kind, symbol)] = view
    return out


@pytest.mark.parametrize("path", sorted(CASES.glob("*.c")), ids=lambda p: p.name)
def test_every_configuration_through_the_entry_point(path):
    full = build_all_variants(path, root=CASES)
    for label, defines in check.case_configs(path):
        try:
            fresh = build_c_graph(analyze_c_unit(path, defines=defines, root=CASES), root=CASES)
        except ValueError:
            with pytest.raises(ValueError):          # not analyzable at all: the entry fails the same way
                graph_for_config(full, defines)
            continue
        entry = graph_for_config(full, defines)
        assert entry.graph["variants_source"] in ("select_config", "repreprocessed")
        assert check.differences(entry, fresh) == [], label
        functions = sorted(d["name"] for _, d in fresh.nodes(data=True)
                           if d["kind"] == M.FUNC and d.get("is_definition") and d["file"] == path.name)
        assert _figures(entry, functions) == _figures(fresh, functions), label
