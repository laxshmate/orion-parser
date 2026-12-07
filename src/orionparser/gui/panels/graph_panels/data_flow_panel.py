"""Data flow graph panel."""

from __future__ import annotations

from typing import Any

from orionparser.gui.panels.graph_panels.base_graph import BaseGraphPanel

try:
    import networkx as nx
    HAS_NETWORKX = True
except ImportError:
    HAS_NETWORKX = False


class DataFlowPanel(BaseGraphPanel):
    """Builds a data flow graph from analysis result."""

    graph_id = "data_flow"
    graph_name = "データフロー"

    def build_graph(self, result: Any) -> Any:
        from orionparser.graph import py_legacy

        if py_legacy.is_python(getattr(result, "file_path", "")) and HAS_NETWORKX:
            # Python: the property graph (per symbol table, lines of every binding and read)
            g, ix = py_legacy.graph_of_result(result)
            if not ix.files:
                return None
            df = py_legacy.data_flow(ix, ix.files[0])
            graph = nx.DiGraph()
            for key, var in df["variables"].items():
                graph.add_node(key, scope=var["scope"], definitions=var["definitions"], usages=var["usages"],
                               role=var.get("role", ""), binding=var.get("binding", ""))
            for src, tgt, scope in df["flows"]:
                graph.add_edge(src, tgt, scope=scope)
            return graph

        ast = getattr(result, "ast", None)
        if ast is None:
            return None

        from orionparser.analysis.data_flow import extract_data_flow

        df = extract_data_flow(ast)
        return df.get("graph")

    def get_node_colors(self, graph: Any) -> dict[str, str]:
        if not HAS_NETWORKX or graph is None:
            return {}
        colors: dict[str, str] = {}
        for node in graph.nodes:
            data = graph.nodes[node]
            defs = data.get("definitions", [])
            uses = data.get("usages", [])
            if defs and uses:
                colors[node] = "#A9DFBF"
            elif defs and not uses:
                colors[node] = "#F5B7B1"
            elif uses and not defs:
                colors[node] = "#F9E79F"
            else:
                colors[node] = "#85C1E9"
        return colors

    def get_detail_text(self, node_id: str, graph: Any) -> str:
        if not HAS_NETWORKX or graph is None:
            return node_id
        data = graph.nodes.get(node_id, {})
        lines = [node_id]
        scope = data.get("scope", "")
        if scope:
            lines = lines + [f"  スコープ: {scope}"]
        defs = data.get("definitions", [])
        lines = lines + [f"  定義: {len(defs)} 回"]
        if any(defs):
            lines = lines + [f"    行: {', '.join(str(d) for d in defs[:12])}"]
        uses = data.get("usages", [])
        lines = lines + [f"  使用: {len(uses)} 回"]
        if any(uses):
            lines = lines + [f"    行: {', '.join(str(u) for u in uses[:12])}"]
        if data.get("binding"):
            lines = lines + [f"  分類: {data.get('role', '')} ({data['binding']})"]
        successors = list(graph.successors(node_id))
        if successors:
            lines = lines + [f"  フロー先: {', '.join(str(s) for s in successors)}"]
        return "\n".join(lines)
