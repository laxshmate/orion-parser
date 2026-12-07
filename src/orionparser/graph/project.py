"""Merge per-translation-unit C graphs into one project graph (docs/specs/c-property-graph-spec.md §7).

* Func / Var with external linkage and the same name become one node; the
  definition (``is_definition``) is the representative, and every ``ref`` /
  ``call`` / ``ast`` / ``type`` edge of the other declarations is re-pointed to it.
  A Call that was ``external`` in its unit becomes ``direct`` when another unit
  defines the callee.
* ``static`` entities (and the nodes inside static functions) stay one per unit;
  if their ID is already taken by another unit, ``@<unit path>`` is appended.
* File, Type, Macro and file-scope members/enumerators coming from the same header
  are merged when ``file`` + ``line`` + ``name`` agree.
* Unresolved names (an undeclared callee or symbol) are merged by name.
"""
from __future__ import annotations

import os
from pathlib import Path
import re

import networkx as nx

from . import model as M


_NUMBERED = re.compile(r"#\d+$")


def merge_key(node, data):
    """What identifies the node across units, or None if it stays per unit."""
    kind = data["kind"]
    local = _NUMBERED.search(node) is not None   # `path::symbol#n`: inside a function or initializer
    if kind == M.FILE:
        return (kind, data["file"])
    if kind == M.FUNC:
        return None if data.get("storage") == "static" else (kind, data["name"])
    if kind == M.VAR:
        role = data.get("role")
        if role == "global":
            return None if data.get("storage") == "static" else (kind, data["name"])
        if role in ("field", "enumerator") and not local:
            return (kind, role, data["file"], data["line"], data["name"], data.get("scope"))
        return None
    if kind in (M.TYPE, M.MACRO) and not local:
        return (kind, data["file"], data["line"], data["name"], data.get("category"))
    if kind == M.UNRESOLVED and not local:
        return (kind, data["what"], data["name"])
    return None


def merge_graphs(graphs):
    """Merge unit graphs (from ``build_c_graph``) into one ``nx.MultiDiGraph``."""
    best = {}
    for position, g in enumerate(graphs):
        for node, data in g.nodes(data=True):
            key = merge_key(node, data)
            if key is None:
                continue
            current = best.get(key)
            if current is None or (data.get("is_definition") and not graphs[current[0]].nodes[current[1]].get(
                    "is_definition")):
                best[key] = (position, node)
    merged = nx.MultiDiGraph()
    representative = {}
    for key, (position, node) in best.items():
        name = node if node not in merged else f"{node}@{graphs[position].graph.get('tu', position)}"
        merged.add_node(name, **graphs[position].nodes[node])
        representative[key] = name
    seen_edges = set()
    units = []
    for position, g in enumerate(graphs):
        tu = g.graph.get("tu", str(position))
        units.append({k: g.graph.get(k) for k in ("tu", "main_file", "source", "preprocessor")})
        mapping = {}
        for node, data in g.nodes(data=True):
            key = merge_key(node, data)
            if key is not None:
                mapping[node] = representative[key]
                continue
            name = node if node not in merged else f"{node}@{tu}"
            merged.add_node(name, **data)
            mapping[node] = name
        for u, v, data in g.edges(data=True):
            attrs = dict(data)
            if "var" in attrs and attrs["var"] in mapping:
                attrs["var"] = mapping[attrs["var"]]
            signature = (mapping[u], mapping[v], tuple(sorted(attrs.items())))
            if signature in seen_edges:
                continue
            seen_edges.add(signature)
            merged.add_edge(mapping[u], mapping[v], **attrs)
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.CALL and data.get("resolved") == M.EXTERNAL:
            for _, target, edge in merged.out_edges(node, data=True):
                if edge["layer"] == M.CALL_LAYER and merged.nodes[target].get("is_definition"):
                    data["resolved"] = M.DIRECT
    merged.graph.update({"language": "c", "units": units})
    return merged


def build_project(paths, include_dirs=(), defines=(), root=None):
    """Analyze and merge several C files: (graph, {path: error message} for files that failed)."""
    from orionparser.languages.c.source_map import analyze_c_unit
    from .c_builder import build_c_graph

    paths = [Path(p) for p in paths]
    if root is None and paths:
        root = Path(os.path.commonpath([str(p.absolute().parent) for p in paths]))
    graphs, errors = [], {}
    for path in paths:
        try:
            unit = analyze_c_unit(path, include_dirs=include_dirs, defines=defines, root=root)
            graphs.append(build_c_graph(unit, root=root))
        except (ValueError, OSError) as error:
            errors[str(path)] = str(error)
    return merge_graphs(graphs), errors
