"""All-branch graph of a C file and the extraction of one configuration (spec §12.12).

    g = build_all_variants("a.c", include_dirs=[...], defines=[...])   # needs the built-in preprocessor
    h = select_config(g, defines=["DEBUG"])     # == the graph of a.c built with -DDEBUG, or NotExtractable

Method (one full analysis per alternative branch, linear in the number of branches):

1. The default configuration is analyzed as usual (base run).
2. For every conditional group of the main file and the user headers that is reached in a run (base run,
   or the run of the enclosing branch for a nested group), every other branch k (and "none of them" when
   there is no #else) is selected with ``Preprocessor.preprocess(force={(file, line): k})`` and the file
   is analyzed again (run R).  R is compared with the run it was derived from (P): outside the lines of
   the two branches, the nodes (by place and text; named nodes by ID) and their AST parents must be the
   same.  If they are, the group is *aligned* for that branch: the nodes and edges R adds are added to
   the graph, each element remembering the branches of the group it exists with.  If they are not (the
   branch is not whole declarations / statements, or a ``#define`` / ``#include`` / type in it changes
   what follows), the branch is "configuration only": the graph keeps the default branch, the region is
   listed in ``g.graph["config_only_regions"]`` with the reason.  A branch with ``#error`` is recorded as
   such and not analyzed.
3. Every node and edge has ``active`` (it exists in the default configuration) and, when it does not
   exist with every branch of a group, ``variant_constraints`` {group: [branch indices]}.

``select_config`` preprocesses the file with the requested definitions (the built-in preprocessor's own
expression evaluation and definition table give the branch each group takes) and keeps the elements whose
constraints hold.  It refuses (``NotExtractable`` with the reasons) when a group takes a branch that was not
analyzed or is configuration only, when a group outside the analyzed ones (system headers, include guards,
a header read twice) changes, when a command-line macro whose value appears in the code changes, and —
for the cfg and dfg layers — when two groups of one function leave their default branch together (their
control / data flow was analyzed one group at a time).
"""
from __future__ import annotations

from collections import defaultdict
import json
import os
from pathlib import Path
import re

import networkx as nx

from . import model as M

_NUMBERED = re.compile(r"#\d+$")


class NotExtractable(ValueError):
    """The configuration cannot be taken from the all-branch graph; ``reasons`` says why (re-preprocess)."""

    def __init__(self, reasons):
        super().__init__("この構成は前処理し直す必要がある: " + "; ".join(reasons[:5]))
        self.reasons = reasons


# -- identity of elements across runs ---------------------------------------------------------------------
def _node_signatures(g):
    """{node: signature}: named nodes by ID, numbered ones by place, text and kind (+ occurrence)."""
    seen = defaultdict(int)
    out = {}
    for node, d in g.nodes(data=True):
        if not _NUMBERED.search(node):
            out[node] = ("id", node)
            continue
        # not the text nor the end: an enclosing block's text (and a label's extent) change with a branch
        base = (d["kind"], d["file"], d["line"], d["col"], d.get("spelling_file"),
                d.get("spelling_line"), d.get("spelling_col"), d.get("type"), d.get("name"), d.get("op"),
                d.get("callee_name"), d.get("raw"))
        seen[base] += 1
        out[node] = base + (seen[base],)
    return out


def _edge_key(data):
    return json.dumps({k: v for k, v in data.items() if k not in ("index", "slot")}, sort_keys=True, default=str)


def _ast_children(g):
    kids = defaultdict(list)
    for u, v, d in g.edges(data=True):
        if d["layer"] == M.AST:
            kids[u].append((d.get("index", 0), v, d))
    for u in kids:
        kids[u].sort(key=lambda item: item[0])
    return kids


def _ast_parent(g):
    parent = {}
    for u, v, d in g.edges(data=True):
        if d["layer"] == M.AST:
            parent[v] = u
    return parent


# -- the groups of a run ---------------------------------------------------------------------------------------
def _groups(unit):
    """[(key, occurrence, group)] of the reached conditional groups of user files, in walk order."""
    recorded = unit.recorded
    out = []
    occurrence = defaultdict(int)
    stack = list(reversed(unit.preprocess_result.conditionals))
    while stack:
        group = stack.pop()
        key = recorded.key_of_host(group.file)
        info = unit.files.get(key)
        if group.active and key is not None and not key.startswith("<") and info is not None and not info.system:
            occurrence[(key, group.start_line)] += 1
            out.append((key, group.start_line, occurrence[(key, group.start_line)], group))
        for branch in reversed(group.branches):
            stack.extend(reversed(branch.children))
    return out


def _taken(group):
    for index, branch in enumerate(group.branches):
        if branch.taken:
            return index
    return len(group.branches)


def _all_taken(unit):
    """{"file:line#occurrence": taken branch} of every reached group (system headers included)."""
    recorded = unit.recorded
    out = {}
    occurrence = defaultdict(int)
    stack = list(reversed(unit.preprocess_result.conditionals))
    while stack:
        group = stack.pop()
        if group.active:
            key = recorded.key_of_host(group.file)
            occurrence[(key, group.start_line)] += 1
            out[f"{key}:{group.start_line}#{occurrence[(key, group.start_line)]}"] = _taken(group)
        for branch in reversed(group.branches):
            stack.extend(reversed(branch.children))
    return out


def _is_guard(unit, key, group):
    """``#ifndef X`` / ``#define X`` … ``#endif`` around a whole header (an include guard)."""
    if key == unit.recorded.key_of_host(str(unit.path.absolute())) or len(group.branches) != 1:
        return False
    branch = group.branches[0]
    if branch.kind not in ("ifndef", "if"):
        return False
    name = re.sub(r"^!\s*(?:defined\s*\(?\s*)?|\s*\)?\s*$", "", branch.normalized)
    if not any(m.name == name and m.file == key and m.line == group.start_line + 1 for m in unit.macros):
        return False
    # it must enclose the whole header: nothing but blank lines (or comments) before it and after its #endif
    original = unit.original(key)
    if original is None or group.end_line is None:
        return False
    code = original.code
    return all(not line.strip() for line in code[:group.start_line - 1]) and \
        all(not line.strip() for line in code[group.end_line:])


def _cmdline_used(unit):
    """{name: body} of the command-line macros expanded into the token stream."""
    used = {}
    bodies = {m.name: " ".join(t.text for t in m.body_tokens) for m in unit.preprocess_result.macros
              if m.file == "<command-line>"}
    for token in unit.preprocess_result.tokens:
        for e in token.expansion:
            if e.def_file == "<command-line>" and e.macro in bodies:
                used[e.macro] = bodies[e.macro]
    return used


def _branch_lines(group, index):
    if index >= len(group.branches):
        return set()
    branch = group.branches[index]
    end = branch.end_line if branch.end_line is not None else branch.start_line
    return set(range(branch.start_line + 1, end))


# -- building ---------------------------------------------------------------------------------------------------
def build_all_variants(path, include_dirs=(), defines=(), root=None, max_runs=400, **options):
    """The all-branch graph of one C file (spec §12.12).  ``options``: as analyze_c_unit."""
    from orionparser.languages.c.source_map import analyze_c_unit
    from .c_builder import build_c_graph

    path = Path(path)
    root = Path(root) if root is not None else path.absolute().parent
    settings = {"include_dirs": [str(d) for d in include_dirs], "defines": list(defines), "root": str(root),
                **{k: list(v) if isinstance(v, (list, tuple)) else v for k, v in options.items()}}

    def analyze(force):
        unit = analyze_c_unit(path, include_dirs=include_dirs, defines=defines, root=root, force=force or None,
                              **options)
        if unit.provenance != "recorded":
            raise ValueError("the all-branch graph needs the built-in preprocessor (ORION_CPP=orion-cpp)")
        return unit, build_c_graph(unit, root=root)

    base_unit, base = analyze({})
    union = nx.MultiDiGraph()
    union.graph.update(base.graph)
    # element tables: node uid -> data / constraints; edge key -> (u, v, data) / constraints
    node_data, node_allowed = {}, {}
    edge_data, edge_allowed = {}, {}
    warnings, config_only = [], []
    groups_meta = {}
    runs = 0

    complexity = {}

    def absorb(g, run_name, parent_members, context, group_key, branch_index, region_lines, file_key,
               parent_complexity=None):
        """Add a run's elements; returns the set of element ids present in it (for nested runs)."""
        sigs = _node_signatures(g)
        uid_of = {}
        members = set()
        for node, d in g.nodes(data=True):
            sig = sigs[node]
            uid = sig_index.get(sig)
            if uid is None:
                uid = node if sig[0] == "id" or node not in node_data else f"{node}~{run_name}"
                while uid in node_data:
                    uid += "'"
                sig_index[sig] = uid
                node_data[uid] = dict(d)
                node_allowed[uid] = {gk: {b} for gk, b in context.items()}
                if group_key is not None:
                    node_allowed[uid][group_key] = {branch_index}
            elif group_key is not None and uid in parent_members:
                node_allowed[uid].setdefault(group_key, set()).add(branch_index)
            uid_of[node] = uid
            members.add(uid)
            if d.get("complexity") is not None:
                complexity[uid] = d["complexity"]
                if group_key is not None and parent_complexity and uid in parent_complexity:
                    # complexity is a sum over the decisions: the branch's share is kept per group / branch
                    delta = d["complexity"] - parent_complexity[uid]
                    if delta:
                        node_data[uid].setdefault("complexity_delta", {}).setdefault(group_key, {})[
                            str(branch_index)] = delta
        kids = _ast_children(g)
        occurrence = defaultdict(int)
        for u, v, d in g.edges(data=True):
            base_key = (uid_of[u], uid_of[v], _edge_key(d))
            occurrence[base_key] += 1
            key = base_key + (occurrence[base_key],)
            if key not in edge_data:
                data = dict(d)
                if d["layer"] == M.AST:
                    data["slot"] = None      # filled below
                edge_data[key] = (uid_of[u], uid_of[v], data)
                edge_allowed[key] = {gk: {b} for gk, b in context.items()}
                if group_key is not None:
                    edge_allowed[key][group_key] = {branch_index}
            elif group_key is not None and key in parent_edges:
                edge_allowed[key].setdefault(group_key, set()).add(branch_index)
            members.add(key)
        # AST order: a new child goes right after the nearest earlier sibling already known
        for parent, children in kids.items():
            previous = None
            for index, (_, child, d) in enumerate(children):
                key = (uid_of[parent], uid_of[child], _edge_key(d), 1)
                data = edge_data[key][2]
                if data.get("slot") is None:
                    if group_key is None:
                        data["slot"] = [2 * index]
                    elif previous is None:
                        data["slot"] = [-1, branch_order, index]
                    else:
                        data["slot"] = list(edge_data[previous][2]["slot"]) + [1, branch_order, index]
                previous = key
        return members, dict(complexity_of(g, uid_of))

    def complexity_of(g, uid_of):
        for node, d in g.nodes(data=True):
            if d.get("complexity") is not None:
                yield uid_of[node], d["complexity"]

    sig_index = {}
    parent_edges = set()
    branch_order = 0
    base_members, base_complexity = absorb(base, "base", set(), {}, None, None, set(), None)
    # explore: (unit, graph, members, force, context) of runs whose groups are to be tried
    queue = [(base_unit, base, base_members, {}, {}, base_complexity)]
    explored_keys = set()
    fixed = _all_taken(base_unit)
    occurrences = defaultdict(int)
    for key, line, occ, _ in _groups(base_unit):
        occurrences[(key, line)] = max(occurrences[(key, line)], occ)
    while queue:
        unit, graph, members, force, context, parent_complexity = queue.pop(0)
        parent_nodes = _node_signatures(graph)
        parent_parent = _ast_parent(graph)
        for key, line, occ, group in _groups(unit):
            group_key = f"{key}:{line}"
            if group_key in explored_keys or group_key in context:
                continue
            explored_keys.add(group_key)
            taken = _taken(group)
            meta = {"file": key, "start_line": line, "end_line": group.end_line, "default": taken,
                    "context": {k: v for k, v in context.items()},
                    "branches": [{"kind": b.kind, "condition": b.normalized, "start_line": b.start_line,
                                  "end_line": b.end_line} for b in group.branches],
                    "explored": [], "config_only": {}}
            groups_meta[group_key] = meta
            if _is_guard(unit, key, group):
                meta["status"] = "include guard"
                continue
            if occurrences[(key, line)] > 1 or occ > 1:
                meta["status"] = "header read more than once"
                config_only.append({"file": key, "start_line": line, "end_line": group.end_line,
                                    "condition": group.branches[0].normalized,
                                    "reason": "同じヘッダが複数回取り込まれる (取り込みごとに枝が違いうる)"})
                continue
            meta["status"] = "explored"
            for gk_ in [group_key]:
                for uid in members:
                    if uid in node_allowed:
                        node_allowed[uid].setdefault(gk_, set()).add(taken)
                    elif uid in edge_allowed:
                        edge_allowed[uid].setdefault(gk_, set()).add(taken)
            host = group.file
            alternatives = [k for k in range(len(group.branches) + (0 if group.branches[-1].kind == "else" else 1))
                            if k != taken]
            for k in alternatives:
                if runs >= max_runs:
                    meta["config_only"][str(k)] = "解析の上限 (max_runs) に達した"
                    config_only.append(_region(key, group, k, "解析の上限 (max_runs) に達した"))
                    continue
                runs += 1
                run_force = dict(force)
                run_force[(host, line)] = k
                try:
                    run_unit, run_graph = analyze(run_force)
                except ValueError as error:
                    text = str(error)
                    reason = ("到達すると #error: " + text.split("error: ", 1)[-1][:120]) if "#error" in text or \
                        ": error: " in text and _has_error_directive(unit, key, group, k) else \
                        "この枝では解析できない: " + text.splitlines()[0][:160]
                    meta["config_only"][str(k)] = reason
                    config_only.append(_region(key, group, k, reason))
                    continue
                region = _branch_lines(group, k) | _branch_lines(group, taken)
                problem = _misaligned(graph, parent_nodes, parent_parent, run_graph, key, region)
                if problem is not None:
                    reason = problem
                    if _branch_has_directives(unit, run_unit, key, group, k):
                        reason = "枝の中の #define / #include が後続に影響する: " + problem
                    meta["config_only"][str(k)] = reason
                    config_only.append(_region(key, group, k, reason))
                    continue
                branch_order += 1
                parent_edges.clear()
                parent_edges.update(m for m in members if m in edge_allowed)
                run_members, run_complexity = absorb(run_graph, f"v{runs}", members, context, group_key, k, region,
                                                     key, parent_complexity)
                meta["explored"].append(k)
                child_context = dict(context)
                child_context[group_key] = k
                queue.append((run_unit, run_graph, run_members, run_force, child_context, run_complexity))
    # constraints that every analyzed branch satisfies say nothing
    explorable = {gk: {m["default"], *m["explored"]} for gk, m in groups_meta.items()}

    def trimmed(allowed):
        out = {}
        for gk, branches in allowed.items():
            if gk in explorable and branches >= explorable[gk]:
                continue
            out[gk] = sorted(branches)
        return out

    default_taken = {gk: m["default"] for gk, m in groups_meta.items()}

    def active(allowed):
        return all(default_taken.get(gk) in branches and not groups_meta.get(gk, {}).get("context")
                   for gk, branches in allowed.items())   # a nested group is only reached off the default

    for uid, data in node_data.items():
        constraints = trimmed(node_allowed[uid])
        data["active"] = active(constraints)
        if constraints:
            data["variant_constraints"] = constraints
        union.add_node(uid, **data)
    for key, (u, v, data) in edge_data.items():
        constraints = trimmed(edge_allowed[key])
        data = dict(data)
        data["active"] = active(constraints)
        if constraints:
            data["variant_constraints"] = constraints
        union.add_edge(u, v, **data)
    for region in config_only:
        warnings.append({"level": "warn", "message": f"{region['file']}:{region['start_line']}-{region['end_line']} "
                         f"({region['condition']}) は構成ごとに解析する: {region['reason']}"})
    union.graph["variants"] = {"mode": "all", "groups": groups_meta, "fixed": fixed, "runs": runs,
                               "cmdline_used": _cmdline_used(base_unit), "settings": settings}
    union.graph["config_only_regions"] = config_only
    union.graph.setdefault("warnings", [])
    union.graph["warnings"] = list(union.graph["warnings"]) + warnings
    return union


def _region(key, group, k, reason):
    branch = group.branches[k] if k < len(group.branches) else None
    return {"file": key, "start_line": branch.start_line if branch else group.start_line,
            "end_line": branch.end_line if branch else group.end_line,
            "condition": branch.normalized if branch else "(どの枝も選ばない: " + group.branches[-1].normalized + ")",
            "reason": reason}


def _has_error_directive(unit, key, group, k):
    original = unit.original(key)
    if original is None or k >= len(group.branches):
        return False
    lines = _branch_lines(group, k)
    return any(re.match(r"\s*#\s*error\b", original.code[n - 1] if n <= len(original.code) else "") for n in lines)


def _branch_has_directives(unit, run_unit, key, group, k):
    original = unit.original(key)
    if original is None:
        return False
    for n in _branch_lines(group, k):
        if n <= len(original.code) and re.match(r"\s*#\s*(define|undef|include)\b", original.code[n - 1]):
            return True
    return False


def _misaligned(parent, parent_sigs, parent_parent, run, key, region):
    """None if, outside the region lines of ``key``, the run has the same nodes with the same AST parents."""
    run_sigs = _node_signatures(run)
    run_parent = _ast_parent(run)

    def outside(g, node):
        d = g.nodes[node]
        if d["kind"] in (M.UNRESOLVED,) or (d["kind"] == M.FUNC and d.get("builtin")):
            return False
        return not (d["file"] == key and d["line"] in region)

    mine = {run_sigs[n]: n for n in run.nodes if outside(run, n)}
    theirs = {parent_sigs[n]: n for n in parent.nodes if outside(parent, n)}
    for sig in mine.keys() - theirs.keys():
        d = run.nodes[mine[sig]]
        return f"枝の外に新しいノード {d['kind']} {d['file']}:{d['line']} '{str(d.get('text'))[:40]}'"
    for sig in theirs.keys() - mine.keys():
        d = parent.nodes[theirs[sig]]
        return f"枝の外のノードが消える {d['kind']} {d['file']}:{d['line']} '{str(d.get('text'))[:40]}'"
    for sig, node in mine.items():
        a = run_parent.get(node)
        b = parent_parent.get(theirs[sig])
        if (run_sigs.get(a) if a is not None else None) != (parent_sigs.get(b) if b is not None else None):
            d = run.nodes[node]
            return f"枝の外のノードの親が変わる {d['kind']} {d['file']}:{d['line']} '{str(d.get('text'))[:40]}'"
    return None


# -- selecting --------------------------------------------------------------------------------------------------------
def config_taken(graph, defines, undefines=None):
    """(taken map like ``variants.fixed``, command-line macros used) of the file under ``defines``."""
    from orionparser.languages.c.source_map import analyze_c_unit  # noqa: F401  (keeps the import order)
    from orionparser.languages.c.preprocess import OrionCpp, select_preprocessor
    from orionparser.languages.c.recorded import Recorded
    from orionparser.languages.c.source_map import _file_key

    variants = graph.graph["variants"]
    settings = variants["settings"]
    tool = select_preprocessor()
    if not isinstance(tool, OrionCpp):
        raise ValueError("select_config needs the built-in preprocessor (ORION_CPP=orion-cpp)")
    source = graph.graph["source"]
    result = tool.preprocess(source, standard=settings.get("standard") or "c17",
                             include_dirs=settings["include_dirs"], defines=defines,
                             system_include_dirs=settings.get("system_include_dirs", ()),
                             undefines=settings.get("undefines", ()) if undefines is None else undefines,
                             forced_includes=settings.get("forced_includes", ()))

    class _Unit:                       # just enough of a CUnit for the record helpers
        root = Path(settings["root"]).absolute()
        files = {}
    unit = _Unit()
    base = Path(source).absolute().parent
    recorded = Recorded(result, tool, lambda name: _file_key(unit, name, base)[0])
    unit.recorded = recorded
    unit.preprocess_result = result
    return _all_taken(unit), _cmdline_used(unit), recorded


def select_config(graph, defines, undefines=None, layers=None):
    """The graph of the configuration ``defines`` (the complete -D list), taken from an all-branch graph.

    ``layers``: the edge layers wanted (default: all).  Raises NotExtractable with the reasons when the
    configuration has to be preprocessed again (see the module docstring)."""
    variants = graph.graph.get("variants")
    if not variants or variants.get("mode") != "all":
        raise ValueError("select_config needs a graph from build_all_variants")
    try:
        taken, cmdline, recorded = config_taken(graph, defines, undefines)
    except ValueError as error:          # #error, a missing header … in this configuration
        raise NotExtractable([f"この構成は前処理できない: {str(error).splitlines()[0][:200]}"]) from error
    groups = variants["groups"]
    reasons = []
    selection = {}
    for occurrence_key, branch in taken.items():
        group_key = occurrence_key.rsplit("#", 1)[0]
        meta = groups.get(group_key)
        if meta is not None and meta.get("status") == "explored":
            selection[group_key] = branch
            if branch != meta["default"] and branch not in meta["explored"]:
                why = meta["config_only"].get(str(branch), "解析していない枝")
                reasons.append(f"{group_key} の枝 {branch}: {why}")
            continue
        if variants["fixed"].get(occurrence_key) != branch:
            if meta is not None:
                why = meta.get("status")
            elif occurrence_key in variants["fixed"]:
                why = "全分岐の対象外 (システムヘッダ等)"
            else:
                why = "既定の構成では到達しない条件 (解析していない)"
            reasons.append(f"{occurrence_key} が既定と違う枝 {branch} を取る ({why})")
    if cmdline != variants["cmdline_used"]:
        changed = sorted(set(cmdline.items()) ^ set(variants["cmdline_used"].items()))
        reasons.append("コードに展開されるコマンドラインのマクロの値が違う: " + ", ".join(f"{n}={b}" for n, b in changed[:5]))
    wanted = set(layers) if layers is not None else set(M.LAYERS)
    if wanted & {M.CFG, M.DFG}:
        deviating = [gk for gk, b in selection.items() if b != groups[gk]["default"]]
        owners = defaultdict(list)
        for gk in deviating:
            owners[_owner_function(graph, groups[gk])].append(gk)
        for owner, keys in owners.items():
            if owner is not None and len(keys) > 1:
                reasons.append(f"{owner} の中の {len(keys)} 個の #if グループ ({', '.join(keys)}) が同時に既定と違う枝を取る "
                               "(cfg / dfg はグループごとにしか解析していない)")
    if reasons:
        raise NotExtractable(reasons)

    def holds(constraints):
        for gk, branches in (constraints or {}).items():
            meta = groups.get(gk)
            if meta is None:
                continue
            if gk not in selection:
                # the group is not reached in this configuration: its elements cannot be there
                return False
            if selection[gk] not in branches:
                return False
        return True

    out = nx.MultiDiGraph()
    out.graph.update({k: v for k, v in graph.graph.items() if k not in ("variants", "config_only_regions")})
    out.graph["selected_config"] = {"defines": list(defines), "from": "all-branch graph"}
    for node, d in graph.nodes(data=True):
        if holds(d.get("variant_constraints")):
            data = {k: v for k, v in d.items() if k not in ("active", "variant_constraints", "complexity_delta")}
            for gk, deltas in (d.get("complexity_delta") or {}).items():
                if gk in selection:
                    data["complexity"] = (data.get("complexity") or 0) + deltas.get(str(selection[gk]), 0)
            if d["kind"] == M.FILE and d.get("inactive_regions") is not None and not d["file"].startswith("/"):
                data["inactive_regions"] = recorded.inactive_regions(d["file"])   # those of this configuration
            out.add_node(node, **data)
    children = defaultdict(list)
    for u, v, d in graph.edges(data=True):
        if u not in out or v not in out or d["layer"] not in wanted or not holds(d.get("variant_constraints")):
            continue
        data = {k: v_ for k, v_ in d.items() if k not in ("active", "variant_constraints", "slot")}
        if d["layer"] == M.AST:
            children[u].append((d.get("slot") or [d.get("index", 0) * 2], v, data))
        else:
            out.add_edge(u, v, **data)
    for parent, items in children.items():
        items.sort(key=lambda item: item[0])
        for index, (_, child, data) in enumerate(items):
            data["index"] = index
            out.add_edge(parent, child, **data)
    return out


def _owner_function(graph, meta):
    """The function whose body holds the group (None at file scope)."""
    for node, d in graph.nodes(data=True):
        if d["kind"] == M.FUNC and d.get("is_definition") and d["file"] == meta["file"] \
                and d["line"] <= meta["start_line"] <= (d.get("end_line") or d["line"]):
            return node
    return None
