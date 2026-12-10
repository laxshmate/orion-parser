"""All-branch graph of a C file and the extraction of one configuration (spec §12.12).

    g = build_all_variants("a.c", include_dirs=[...], defines=[...])   # needs the built-in preprocessor
    h = select_config(g, defines=["DEBUG"])     # == the graph of a.c built with -DDEBUG, or NotExtractable

**Contract of select_config**: the graph it returns is the graph ``build_c_graph`` makes from the file
preprocessed with those definitions — the same nodes with the same IDs and attributes, the same edges with
the same attributes.  When that cannot be guaranteed it raises ``NotExtractable`` with the reasons; it
never returns an approximation.

Method (one full analysis per alternative branch, linear in the number of branches):

1. The default configuration is analyzed as usual (base run).
2. For every conditional group of the main file and the user headers reached in a run (the base run, or
   the run of the enclosing branch for a nested group), every other branch k (and "none of them" when
   there is no #else) is selected with ``Preprocessor.preprocess(force={(file, line): k})`` and the file is
   analyzed again (run R).  R is compared with the run it was derived from (P).
3. Outside the lines of the two branches, R must have the same nodes (numbered nodes by kind, place,
   spelling and names; named nodes by ID and line; Unresolved and built-in functions aside) with the same
   AST parents.  Otherwise the branch is *configuration only* (listed in ``config_only_regions`` with the
   reason; a configuration taking it is refused).
4. What R adds or removes — nodes, edges (any layer) — becomes an element of the graph that remembers the
   branches it exists with (``variant_constraints``).  Attributes of a node outside the branch that change
   (an enumerator's value, a call's resolution, a declaration's type …) are kept as overrides per group and
   branch (``variant_attrs``).  Attributes that follow from the place of a node in the preprocessed text
   (``text``, ``src_text``, ``src_text_exact``, ``end_line``, ``line``, ``col``) are not stored per
   configuration: select_config recomputes them from the configuration's own preprocessing, with the
   token range each node was made from.  AST child order (``index``) and node IDs (``#n``) are renumbered
   the way the builder numbers them, from the creation order kept for every element.
5. select_config preprocesses the file with the requested definitions (the preprocessor's own condition
   evaluation and definition table give the branch each group takes) and keeps the elements whose
   constraints hold.  It refuses when a group takes a branch not analyzed or configuration only, when a
   group outside the analyzed ones (system headers, include guards, a header read twice) changes, when a
   command-line macro whose value appears in the code changes, when two groups both override one attribute
   of a node, and — for the cfg / dfg layers — when two groups that leave their default branch change the
   same flow (an edge both remove, or a variable both use in new code).
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re

import networkx as nx

from . import model as M

_NUMBERED = re.compile(r"^(?P<base>.*::.*?)#(?P<n>\d+)$")
# attributes recomputed for each configuration (they follow from the place in the preprocessed text)
_PLACED = frozenset({"text", "src_text", "src_text_exact", "end_line", "line", "col"})
_NOT_COMPARED = _PLACED | {"complexity", "variants", "inactive_regions"}   # recomputed or per branch
_FLOW = (M.CFG, M.DFG)


class NotExtractable(ValueError):
    """The configuration cannot be taken from the all-branch graph; ``reasons`` says why (re-preprocess)."""

    def __init__(self, reasons):
        super().__init__("この構成は前処理し直す必要がある: " + "; ".join(reasons[:5]))
        self.reasons = reasons


# -- identity of elements across runs ---------------------------------------------------------------------
def _node_signatures(g):
    """{node: signature}: named nodes by ID and line, numbered ones by place and names (+ occurrence)."""
    seen = defaultdict(int)
    out = {}
    numbered = set(g.graph.get("numbered_ids", ()))
    for node, d in g.nodes(data=True):
        if node not in numbered:
            out[node] = ("id", node, d.get("file"), d.get("line"))
            continue
        base = (d["kind"], d["file"], d["line"], d["col"], d.get("spelling_file"), d.get("spelling_line"),
                d.get("spelling_col"), d.get("type"), d.get("name"), d.get("op"), d.get("callee_name"), d.get("raw"))
        seen[base] += 1
        out[node] = base + (seen[base],)
    return out


def _ast_parent(g):
    parent = {}
    for u, v, d in g.edges(data=True):
        if d["layer"] == M.AST:
            parent[v] = u
    return parent


def _token_keys(result):
    """A key per preprocessed token that is the same in every configuration where the token exists."""
    seen = defaultdict(int)
    keys = []
    for t in result.tokens:
        chain = tuple((e.macro, e.call_ref.path if e.call_ref is not None else None, e.call_line, e.call_col,
                       e.from_arg) for e in t.expansion)
        base = (t.ref.path if t.ref is not None else None, t.line, t.col, t.text, chain)
        seen[base] += 1
        keys.append(base + (seen[base],))
    return keys


# -- the groups of a run ---------------------------------------------------------------------------------------
def _groups(unit):
    """[(key, line, occurrence, group)] of the reached conditional groups of user files, in walk order."""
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
    return any(n <= len(original.code) and re.match(r"\s*#\s*error\b", original.code[n - 1])
               for n in _branch_lines(group, k))


def _branch_has_directives(unit, key, group, k):
    original = unit.original(key)
    if original is None:
        return False
    return any(n <= len(original.code) and re.match(r"\s*#\s*(define|undef|include)\b", original.code[n - 1])
               for n in _branch_lines(group, k))


def _macros_used(unit, key, lines):
    """Identifiers written on these lines of ``key`` (a superset of the macros the code there invokes: a macro
    that expands to nothing leaves no token to see)."""
    original = unit.original(key)
    found = set()
    for n in lines:
        if original is not None and n <= len(original.code) and not original.code[n - 1].lstrip().startswith("#"):
            found.update(re.findall(r"[A-Za-z_]\w*", original.code[n - 1]))
    return sorted(found)


def _macros_defined(unit, key, lines):
    """Macros a #define / #undef on these lines of ``key`` changes."""
    original = unit.original(key)
    found = set()
    for n in lines:
        if original is not None and n <= len(original.code):
            m = re.match(r"\s*#\s*(?:define|undef)\s+([A-Za-z_]\w*)", original.code[n - 1])
            if m:
                found.add(m.group(1))
    return sorted(found)


def _misaligned(parent, parent_sigs, parent_parent, run, run_sigs, key, region):
    """None if, outside the region lines of ``key``, the run has the same nodes with the same AST parents."""
    run_parent = _ast_parent(run)

    def outside(g, node):
        d = g.nodes[node]
        if d["kind"] == M.UNRESOLVED or (d["kind"] == M.FUNC and (d.get("builtin") or d.get("implicit"))):
            return False                # (an implicit Func comes and goes with a declaration of the name)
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
    # a declaration written inside the branch of a node that is outside it (its definition, an earlier
    # declaration): the ordinary analysis makes one node of them, placed where its first declaration is
    for node in mine.values():
        for decl in run.nodes[node].get("decls") or ():
            if isinstance(decl, dict) and decl.get("file") == key and decl.get("line") in region:
                d = run.nodes[node]
                return f"枝の中の宣言が枝の外のノードにまとまる {d['kind']} {d['file']}:{d['line']} '{str(d.get('name'))[:40]}'"
    return None


def _ast_group(g, u, v, d):
    """AST children are numbered per parent, the File's macros apart (like the builder does)."""
    return (u, g.nodes[v]["kind"] == M.MACRO)


# -- building ---------------------------------------------------------------------------------------------------
class _Union:
    def __init__(self):
        self.node_data = {}           # uid -> attributes (from the first run that had the node)
        self.node_allowed = {}        # uid -> {group: {branches}}
        self.node_order = {}          # uid -> creation-order key (list)
        self.node_id = {}             # uid -> the node's ID in its run (for the renumbering)
        self.node_span = {}           # uid -> (first, last, text-start) token keys
        self.node_attrs = {}          # uid -> {group: {branch: {attr: value}}}
        self.edge_data = {}           # key -> (u, v, attributes)
        self.edge_allowed = {}
        self.edge_slot = {}           # AST edge key -> order key among its siblings
        self.edge_runs = defaultdict(set)   # AST edge key -> the runs that have it
        self.sig_index = {}

    def absorb(self, run, context, group_key=None, branch=None, branch_order=0, parent=None):
        """Add the elements of a run.  ``parent``: the run it was derived from (its members get ``branch``
        added for ``group_key``; what is new gets ``context`` + {group_key: {branch}})."""
        g = run["graph"]
        sigs = run["sigs"]
        spans = g.graph.get("token_spans", {})
        keys = run["token_keys"]
        numbered = set(g.graph.get("numbered_ids", ()))
        uid_of = {}
        members = set()
        parent_members = parent["members"] if parent is not None else set()
        previous_known = None
        for index, (node, d) in enumerate(g.nodes(data=True)):
            sig = sigs[node]
            uid = self.sig_index.get(sig)
            if uid is None:
                uid = node
                extra = 0
                while uid in self.node_data:
                    extra += 1
                    uid = f"{node}~v{branch_order}" + "'" * (extra - 1)
                self.sig_index[sig] = uid
                data = {k: v for k, v in d.items()}
                self.node_data[uid] = data
                self.node_allowed[uid] = {gk: {b} for gk, b in context.items()}
                if group_key is not None:
                    self.node_allowed[uid][group_key] = {branch}
                self.node_id[uid] = (node, node in numbered)
                if group_key is None:
                    self.node_order[uid] = [index]
                elif previous_known is None:
                    self.node_order[uid] = [-1, branch_order, index]
                else:
                    self.node_order[uid] = self.node_order[previous_known] + [1, branch_order, index]
            else:
                if group_key is not None and uid in parent_members:
                    self.node_allowed[uid].setdefault(group_key, set()).add(branch)
                    before = parent["graph"].nodes[parent["node_of"][uid]]
                    changed = {k: d.get(k, _MISSING) for k in set(d) | set(before)
                               if k not in _NOT_COMPARED and k != "_tokens" and d.get(k, _MISSING) != before.get(k, _MISSING)}
                    if changed:
                        self.node_attrs.setdefault(uid, {}).setdefault(group_key, {})[str(branch)] = changed
                    if d.get("complexity") is not None and before.get("complexity") is not None \
                            and d["complexity"] != before["complexity"]:
                        self.node_data[uid].setdefault("complexity_delta", {}).setdefault(group_key, {})[
                            str(branch)] = d["complexity"] - before["complexity"]
                previous_known = uid
            if group_key is None:
                previous_known = uid
            uid_of[node] = uid
            members.add(uid)
            if uid not in self.node_span and node in spans:
                i0, i1, it = spans[node]
                self.node_span[uid] = (keys[i0], keys[i1], keys[it] if it < len(keys) else None)
        # edges
        occurrence = defaultdict(int)
        siblings = defaultdict(list)
        for u, v, d in g.edges(data=True):
            data = dict(d)
            if "var" in data and data["var"] in uid_of:
                data["var"] = uid_of[data["var"]]
            identity = json.dumps({k: x for k, x in data.items() if k != "index"}, sort_keys=True, default=str)
            base = (uid_of[u], uid_of[v], identity)
            occurrence[base] += 1
            key = base + (occurrence[base],)
            if key not in self.edge_data:
                self.edge_data[key] = (uid_of[u], uid_of[v], data)
                self.edge_allowed[key] = {gk: {b} for gk, b in context.items()}
                if group_key is not None:
                    self.edge_allowed[key][group_key] = {branch}
            elif group_key is not None and key in parent_members:
                self.edge_allowed[key].setdefault(group_key, set()).add(branch)
            members.add(key)
            if d["layer"] == M.AST:
                siblings[_ast_group(g, u, v, d)].append((d.get("index", 0), key))
                self.edge_runs[key].add(branch_order)
        for group, items in siblings.items():
            items.sort()
            previous = None
            for index, key in items:
                if key not in self.edge_slot:
                    if group_key is None:
                        self.edge_slot[key] = [2 * index]
                    elif previous is None:
                        self.edge_slot[key] = [-1, branch_order, index]
                    else:
                        self.edge_slot[key] = self.edge_slot[previous] + [1, branch_order, index]
                previous = key
        run["uid_of"] = uid_of
        run["node_of"] = {uid: node for node, uid in uid_of.items()}
        run["members"] = members


_MISSING = "\0missing"


def build_all_variants(path, include_dirs=(), defines=(), root=None, max_runs=400, **options):
    """The all-branch graph of one C file (spec §12.12).  ``options``: as analyze_c_unit."""
    from orionparser.languages.c.source_map import analyze_c_unit
    from .c_builder import build_c_graph

    path = Path(path)
    root = root if root is not None else path.absolute().parent     # as given: g.graph["root"] keeps its spelling
    settings = {"include_dirs": [str(d) for d in include_dirs], "defines": list(defines), "root": str(root),
                **{k: list(v) if isinstance(v, (list, tuple)) else v for k, v in options.items()}}

    def analyze(force):
        # (a configuration may leave a macro undefined: its identifier stays an Unresolved symbol here)
        unit = analyze_c_unit(path, include_dirs=include_dirs, defines=defines, root=root, force=force or None,
                              keep_undeclared=True, **options)
        if unit.provenance != "recorded":
            raise ValueError("the all-branch graph needs the built-in preprocessor (ORION_CPP=orion-cpp)")
        graph = build_c_graph(unit, root=root, token_spans=True)
        return {"unit": unit, "graph": graph, "sigs": _node_signatures(graph),
                "token_keys": _token_keys(unit.preprocess_result)}

    base_run = analyze({})
    union = _Union()
    union.absorb(base_run, {})
    warnings, config_only = [], []
    groups_meta = {}
    runs = 0
    branch_order = 0
    queue = [(base_run, {}, {})]
    explored_keys = set()
    fixed = _all_taken(base_run["unit"])
    occurrences = defaultdict(int)
    for key, line, occ, _ in _groups(base_run["unit"]):
        occurrences[(key, line)] = max(occurrences[(key, line)], occ)
    while queue:
        parent, force, context = queue.pop(0)
        unit, graph = parent["unit"], parent["graph"]
        parent_parent = _ast_parent(graph)
        for key, line, occ, group in _groups(unit):
            group_key = f"{key}:{line}"
            if group_key in explored_keys or group_key in context:
                continue
            explored_keys.add(group_key)
            taken = _taken(group)
            meta = {"file": key, "start_line": line, "end_line": group.end_line, "default": taken,
                    "context": dict(context), "depth": len(context),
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
            taken_lines = _branch_lines(group, taken)
            meta["macros_used"] = {str(taken): _macros_used(unit, key, taken_lines)}
            meta["macros_defined"] = {str(taken): _macros_defined(unit, key, taken_lines)}
            for uid in parent["members"]:
                allowed = union.node_allowed.get(uid) if isinstance(uid, str) else union.edge_allowed.get(uid)
                if allowed is not None:
                    allowed.setdefault(group_key, set()).add(taken)
            alternatives = [k for k in range(len(group.branches) + (0 if group.branches[-1].kind == "else" else 1))
                            if k != taken]
            for k in alternatives:
                if runs >= max_runs:
                    meta["config_only"][str(k)] = "解析の上限 (max_runs) に達した"
                    config_only.append(_region(key, group, k, meta["config_only"][str(k)]))
                    continue
                runs += 1
                run_force = dict(force)
                run_force[(group.file, line)] = k
                try:
                    run = analyze(run_force)
                except ValueError as error:
                    text = str(error)
                    if _has_error_directive(unit, key, group, k) and "error" in text:
                        reason = "到達すると #error: " + text.split("error: ", 1)[-1][:120]
                    else:
                        reason = "この枝では解析できない: " + text.splitlines()[0][:160]
                    meta["config_only"][str(k)] = reason
                    config_only.append(_region(key, group, k, reason))
                    continue
                region = _branch_lines(group, k) | _branch_lines(group, taken)
                problem = _misaligned(graph, parent["sigs"], parent_parent, run["graph"], run["sigs"], key, region)
                if problem is not None:
                    if _branch_has_directives(unit, key, group, k):
                        problem = "枝の中の #define / #include が後続に影響する: " + problem
                    meta["config_only"][str(k)] = problem
                    config_only.append(_region(key, group, k, problem))
                    continue
                branch_order += 1
                meta["macros_used"][str(k)] = _macros_used(run["unit"], key, _branch_lines(group, k))
                meta["macros_defined"][str(k)] = _macros_defined(run["unit"], key, _branch_lines(group, k))
                union.absorb(run, context, group_key, k, branch_order, parent)
                meta["explored"].append(k)
                child_context = dict(context)
                child_context[group_key] = k
                queue.append((run, run_force, child_context))
    return _assemble(base_run, union, groups_meta, fixed, config_only, warnings, runs, settings)


def _assemble(base_run, union, groups_meta, fixed, config_only, warnings, runs, settings):
    explorable = {gk: {m["default"], *m["explored"]} for gk, m in groups_meta.items()}
    default_taken = {gk: m["default"] for gk, m in groups_meta.items()}

    def trimmed(allowed):
        return {gk: sorted(b) for gk, b in allowed.items() if not (gk in explorable and b >= explorable[gk])}

    def active(constraints):
        return all(default_taken.get(gk) in b and not groups_meta.get(gk, {}).get("context")
                   for gk, b in constraints.items())

    out = nx.MultiDiGraph()
    out.graph.update({k: v for k, v in base_run["graph"].graph.items() if k != "token_spans"})
    for uid, data in union.node_data.items():
        data = {k: v for k, v in data.items() if k != "_tokens"}
        constraints = trimmed(union.node_allowed[uid])
        data["active"] = active(constraints)
        if constraints:
            data["variant_constraints"] = constraints
        if uid in union.node_attrs:
            data["variant_attrs"] = union.node_attrs[uid]
        data["_order"] = union.node_order[uid]
        data["_id"] = union.node_id[uid]
        if uid in union.node_span:
            data["_span"] = [list(k) if k is not None else None for k in union.node_span[uid]]
        out.add_node(uid, **data)
    for key, (u, v, data) in union.edge_data.items():
        constraints = trimmed(union.edge_allowed[key])
        data = dict(data)
        data["active"] = active(constraints)
        if constraints:
            data["variant_constraints"] = constraints
        if key in union.edge_slot:
            data["slot"] = union.edge_slot[key]
            data["_runs"] = sorted(union.edge_runs[key])
            data["_origin"] = min(union.edge_runs[key])
        out.add_edge(u, v, **data)
    for region in config_only:
        warnings.append({"level": "warn", "message": f"{region['file']}:{region['start_line']}-{region['end_line']} "
                         f"({region['condition']}) は構成ごとに解析する: {region['reason']}"})
    out.graph["variants"] = {"mode": "all", "groups": groups_meta, "fixed": fixed, "runs": runs,
                             "cmdline_used": _cmdline_used(base_run["unit"]), "settings": settings}
    out.graph["config_only_regions"] = config_only
    out.graph["warnings"] = list(out.graph.get("warnings") or []) + warnings
    return out


# -- selecting --------------------------------------------------------------------------------------------------------
def _configuration(graph, defines, undefines=None):
    """The configuration's preprocessing as a light CUnit (records, line map, originals)."""
    from orionparser.languages.c.preprocess import OrionCpp, select_preprocessor
    from orionparser.languages.c.source_map import CUnit, _attach_records, _build_line_map

    settings = graph.graph["variants"]["settings"]
    tool = select_preprocessor()
    if not isinstance(tool, OrionCpp):
        raise ValueError("select_config needs the built-in preprocessor (ORION_CPP=orion-cpp)")
    source = Path(graph.graph["source"])
    result = tool.preprocess(source, standard=settings.get("standard") or "c17",
                             include_dirs=settings["include_dirs"], defines=defines,
                             system_include_dirs=settings.get("system_include_dirs", ()),
                             undefines=settings.get("undefines", ()) if undefines is None else undefines,
                             forced_includes=settings.get("forced_includes", ()))
    unit = CUnit(path=source, root=Path(settings["root"]).absolute(), ast=None, source=result.text,
                 preprocessor=tool.info(), macros=[], files={}, positions={})
    base = source.absolute().parent
    _build_line_map(unit, result.text, base=base)
    _attach_records(unit, result, tool, base)
    return unit


def config_taken(graph, defines, undefines=None):
    """(taken map like ``variants.fixed``, command-line macros used, the configuration's unit)."""
    unit = _configuration(graph, defines, undefines)
    return _all_taken(unit), _cmdline_used(unit), unit


def select_config(graph, defines, undefines=None, layers=None):
    """The graph of the configuration ``defines`` (the complete -D list), taken from an all-branch graph.

    ``layers``: the edge layers wanted (default: all).  See the module docstring for the contract and the
    cases refused with NotExtractable."""
    variants = graph.graph.get("variants")
    if not variants or variants.get("mode") != "all":
        raise ValueError("select_config needs a graph from build_all_variants")
    try:
        taken, cmdline, unit = config_taken(graph, defines, undefines)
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
    if reasons:
        raise NotExtractable(reasons)
    wanted = set(layers) if layers is not None else set(M.LAYERS)

    def holds(constraints):
        for gk, branches in (constraints or {}).items():
            if gk not in groups:
                continue
            if gk not in selection or selection[gk] not in branches:
                return False
        return True

    deviating = {gk for gk, b in selection.items() if b != groups[gk]["default"]}
    reasons += _name_links(graph, groups, deviating)
    reasons += _macro_links(groups, selection, deviating)
    reasons += _flow_conflicts(graph, groups, selection, deviating, wanted)
    if reasons:
        raise NotExtractable(reasons)

    kept = [n for n, d in graph.nodes(data=True) if holds(d.get("variant_constraints"))]
    keep = set(kept)
    # attributes: the overrides of the branches taken (a nested group's after its context's)
    node_attrs = {}
    for node in kept:
        d = graph.nodes[node]
        data = {k: v for k, v in d.items() if k not in ("active", "variant_constraints", "variant_attrs",
                                                         "complexity_delta", "_order", "_id", "_span")}
        overrides = d.get("variant_attrs") or {}
        applied = {}
        for gk in sorted(overrides, key=lambda k: groups.get(k, {}).get("depth", 0)):
            branch = str(selection.get(gk))
            if gk not in deviating or branch not in overrides[gk]:
                continue
            for attr, value in overrides[gk][branch].items():
                earlier = applied.get(attr)
                if earlier is not None and earlier[1] != value and \
                        groups[earlier[0]].get("depth", 0) == groups[gk].get("depth", 0):
                    reasons.append(f"{node} の {attr} を 2 つの #if グループ ({earlier[0]}, {gk}) が書き換える")
                applied[attr] = (gk, value)
                if value == _MISSING:
                    data.pop(attr, None)
                else:
                    data[attr] = value
        for gk, deltas in (d.get("complexity_delta") or {}).items():
            if gk in deviating:
                data["complexity"] = (data.get("complexity") or 0) + deltas.get(str(selection[gk]), 0)
        node_attrs[node] = data
    if reasons:
        raise NotExtractable(reasons)
    _replace_places(graph, unit, kept, node_attrs, reasons)
    if reasons:
        raise NotExtractable(reasons)
    renamed = _renumber(graph, kept)
    out = nx.MultiDiGraph()
    out.graph.update({k: v for k, v in graph.graph.items() if k not in ("variants", "config_only_regions")})
    out.graph["warnings"] = [w for w in graph.graph.get("warnings", ()) if "は構成ごとに解析する" not in w["message"]]
    out.graph["files"] = list(unit.files)
    out.graph["selected_config"] = {"defines": list(defines), "from": "all-branch graph"}
    out.graph.pop("variants_reason", None)
    for node in sorted(kept, key=lambda n: graph.nodes[n]["_order"]):
        data = node_attrs[node]
        if data["kind"] == M.FILE and data.get("inactive_regions") is not None and data["file"] in unit.files:
            data["inactive_regions"] = unit.files[data["file"]].inactive_regions
        out.add_node(renamed[node], **data)
    children = defaultdict(list)
    sibling_runs = defaultdict(list)          # (parent, macro?) -> [(slot, runs)] of every AST child edge
    for u, v, d in graph.edges(data=True):
        if d["layer"] == M.AST:
            sibling_runs[(u, graph.nodes[v]["kind"] == M.MACRO)].append(
                (d.get("slot") or [2 * d.get("index", 0)], set(d.get("_runs") or [0])))
    for u, v, d in graph.edges(data=True):
        if u not in keep or v not in keep or d["layer"] not in wanted or not holds(d.get("variant_constraints")):
            continue
        data = {k: x for k, x in d.items() if k not in ("active", "variant_constraints", "slot")}
        if "var" in data and data["var"] in renamed:
            data["var"] = renamed[data["var"]]
        if d["layer"] == M.AST:
            data["_runs_set"] = set(d.get("_runs") or [0])
            children[(u, graph.nodes[v]["kind"] == M.MACRO)].append(
                (d.get("slot") or [2 * d.get("index", 0)], v, data))
        else:
            out.add_edge(renamed[u], renamed[v], **data)
    for (parent, _), items in children.items():
        # the index the edge had in the run it comes from, moved by the siblings this configuration adds
        # before it and those of that run it drops (fixed indices — a `default:` body is 1 — stay)
        items.sort(key=lambda item: item[0])
        all_siblings = sibling_runs[(parent, _)]
        for slot, child, data in items:
            origin = data.pop("_origin")
            data.pop("_runs")
            added = sum(1 for s, _c, other in items if s < slot and origin not in other["_runs_set"])
            dropped = sum(1 for s, runs in all_siblings if s < slot and origin in runs and
                          not any(s == s2 for s2, _c2, _o2 in items))
            data["index"] = data["index"] + added - dropped
        for slot, child, data in items:
            data.pop("_runs_set", None)
            out.add_edge(renamed[parent], renamed[child], **data)
    return out


def _name_links(graph, groups, deviating):
    """Two deviating groups where one declares (or removes) a name the other's branch code uses: each was
    analyzed with the other at its default, so the uses would keep the other configuration's meaning."""
    if len(deviating) < 2:
        return []
    declared, used = defaultdict(set), defaultdict(set)
    for _, d in graph.nodes(data=True):
        for gk in (d.get("variant_constraints") or {}):
            if gk not in deviating:
                continue
            numbered = (d.get("_id") or (None, False))[1]
            if d["kind"] in (M.FUNC, M.VAR, M.TYPE, M.MACRO) and d.get("name") and not numbered                     and not d.get("implicit"):
                declared[gk].add(d["name"])           # file-scope names only (locals are numbered nodes)
            for key in ("name", "callee_name"):
                if d["kind"] in (M.USE, M.CALL, M.UNRESOLVED) and d.get(key):
                    used[gk].add(d[key])
    for a in sorted(declared):
        for b in sorted(used):
            if a == b or a in groups[b].get("context", {}) or b in groups[a].get("context", {}):
                continue
            common = declared[a] & used[b]
            if common:
                return [f"{a} の枝が宣言する名前 ({sorted(common)[0]}) を {b} の枝が使う "
                        "(2 つの枝は互いを既定の構成のまま解析している)"]
    # the same name declared in both: an extern declaration and the definition, a type or a function declared
    # again.  The ordinary analysis merges them into one node; each group alone saw the other at its default
    for a in sorted(declared):
        for b in sorted(declared):
            if a >= b or a in groups[b].get("context", {}) or b in groups[a].get("context", {}):
                continue
            common = declared[a] & declared[b]
            if common:
                return [f"{a} と {b} の枝が同じ名前 ({sorted(common)[0]}) を宣言する "
                        "(通常の解析では 1 つのノードにまとまる)"]
    return []


def _macro_links(groups, selection, deviating):
    """A deviating group whose branches define a macro differently, and another deviating group whose code
    expands it: the second was analyzed with the first at its default."""
    for a in sorted(deviating):
        meta_a = groups[a]
        changed = set(meta_a.get("macros_defined", {}).get(str(selection[a]), ())) | \
            set(meta_a.get("macros_defined", {}).get(str(meta_a["default"]), ()))
        if not changed:
            continue
        for b in sorted(deviating):
            if a == b or a in groups[b].get("context", {}) or b in groups[a].get("context", {}):
                continue
            used = set(groups[b].get("macros_used", {}).get(str(selection[b]), ()))
            common = changed & used
            if common:
                return [f"{a} の枝が定義を変えるマクロ ({sorted(common)[0]}) を {b} の枝が使う "
                        "(2 つの枝は互いを既定の構成のまま解析している)"]
    return []


def _flow_conflicts(graph, groups, selection, deviating, wanted):
    """cfg / dfg were analyzed one group at a time: two deviating groups compose only if they do not change
    the same flow (an edge both remove; a variable both reach with new nodes).  Nested groups compose."""
    if not (wanted & set(_FLOW)) or len(deviating) < 2:
        return []

    def related(a, b):
        return a in groups[b].get("context", {}) or b in groups[a].get("context", {})

    removed = defaultdict(set)      # edge -> deviating groups whose branch removes it
    touched = defaultdict(set)      # group -> variables its new elements reference
    for u, v, d in graph.edges(data=True):
        constraints = d.get("variant_constraints") or {}
        for gk in deviating:
            if gk in constraints and selection[gk] not in constraints[gk]:
                if d["layer"] in _FLOW and groups[gk]["default"] in constraints[gk]:
                    removed[(u, v, d["layer"])].add(gk)
            if gk in constraints and selection[gk] in constraints[gk] and groups[gk]["default"] not in constraints[gk]:
                if d["layer"] == M.REF and graph.nodes[v]["kind"] == M.VAR:
                    touched[gk].add(v)
    reasons = []
    for edge, by in removed.items():
        by = sorted(by)
        for i, a in enumerate(by):
            for b in by[i + 1:]:
                if not related(a, b):
                    reasons.append(f"{a} と {b} が同じ流れ ({edge[2]}: {edge[0]} → {edge[1]}) を変える "
                                   "(cfg / dfg はグループごとにしか解析していない)")
                    return reasons
    if M.DFG in wanted:
        keys = sorted(touched)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                common = touched[a] & touched[b]
                if common and not related(a, b):
                    reasons.append(f"{a} と {b} の新しい部分が同じ変数 ({sorted(common)[0]}) を使う "
                                   "(dfg はグループごとにしか解析していない)")
                    return reasons
    return reasons


def _text_of(source, start, end):
    """c_builder.CGraphBuilder.text, on the configuration's preprocessed text."""
    from .c_builder import TEXT_LIMIT, _MARKER_LINE, _SPACE
    cut = min(end, start + 4 * TEXT_LIMIT)
    while True:
        raw = source[start:cut]
        if "#" in raw:
            raw = _MARKER_LINE.sub(" ", raw)
        text = _SPACE.sub(" ", raw).strip()
        if len(text) > TEXT_LIMIT or cut >= end:
            break
        cut = min(end, cut + 8 * TEXT_LIMIT)
    if len(text) > TEXT_LIMIT or cut < end:
        return text[:TEXT_LIMIT - 1] + "…"
    return text


def _replace_places(graph, unit, kept, node_attrs, reasons):
    """text / src_text / src_text_exact / line / col / end_line of every node, from the configuration's tokens."""
    recorded = unit.recorded
    result = unit.preprocess_result
    keys = _token_keys(result)
    index = {tuple(k): i for i, k in enumerate(keys)}
    source = result.text
    offsets = result.offsets

    def code_of(key):
        original = unit.original(key)
        return original.code if original is not None else None
    for node in kept:
        span = graph.nodes[node].get("_span")
        if span is None:
            continue
        found = [index.get(tuple(k)) if k is not None else None for k in span]
        if found[0] is None or found[1] is None:
            reasons.append(f"{node}: そのトークンがこの構成の前処理結果に無い")
            return
        i0, i1, it = found
        file, line, col, end_line, system, _, src_text, exact, _ = recorded.describe(i0, i1, code_of)
        start = offsets[i0]
        text_from = offsets[it] if it is not None else start
        end = offsets[i1] + len(result.tokens[i1].text)
        data = node_attrs[node]
        data.update({"file": file, "line": line, "col": col, "end_line": end_line, "src_text": src_text,
                     "src_text_exact": exact, "text": _text_of(source, min(start, text_from), end)})


def _renumber(graph, kept):
    """IDs as the builder gives them in this configuration: named IDs as they are, ``path::symbol#n``
    numbered again in creation order (the allocator skips IDs used by named nodes)."""
    renamed = {}
    used = set()
    numbered = defaultdict(list)
    for node in kept:
        original, is_numbered = graph.nodes[node].get("_id", (node, False))
        match = _NUMBERED.match(original)
        if is_numbered and match:
            numbered[match["base"]].append(node)
        else:
            renamed[node] = original
            used.add(original)
    for base, nodes in numbered.items():
        nodes.sort(key=lambda n: graph.nodes[n]["_order"])
        number = 0
        for node in nodes:
            while True:
                number += 1
                candidate = f"{base}#{number}"
                if candidate not in used:
                    break
            used.add(candidate)
            renamed[node] = candidate
    return renamed


# -- the one entry point ---------------------------------------------------------------------------------------------
def graph_for_config(full, defines, undefines=None, layers=None):
    """The graph of the configuration ``defines`` (the complete -D list) — never NotExtractable.

    Taken from the all-branch graph ``full`` when ``select_config`` can do it; otherwise the file is
    preprocessed again with those definitions and analyzed as usual.  Either way the result is the graph
    ``build_c_graph`` makes for that configuration (the same IDs, attributes and edges);
    ``g.graph["variants_source"]`` says which way it was made ("select_config" / "repreprocessed", with
    ``variants_reason`` for the second).  A configuration that cannot be preprocessed or parsed at all raises
    the analyzer's ValueError, as an ordinary analysis of it does.
    """
    try:
        graph = select_config(full, defines, undefines=undefines, layers=layers)
        settings = full.graph["variants"]["settings"]
        implicit_calls = bool(settings.get("lenient")) and settings.get("gnu_extensions", True) is not False
        if not _undeclared_symbol(graph, implicit_calls):
            graph.graph["variants_source"] = "select_config"
            return graph
        # an identifier this configuration leaves undeclared (the all-branch graph keeps it as Unresolved): the
        # ordinary analysis rejects the configuration, so it is analyzed again (and fails the same way)
        reason = "an undeclared identifier"
    except NotExtractable as refused:
        reason = refused.reasons[0] if refused.reasons else str(refused)
    graph = _analyze_again(full, defines, undefines)
    if layers is not None:
        wanted = set(layers)
        graph.remove_edges_from([(u, v, k) for u, v, k, d in graph.edges(keys=True, data=True)
                                 if d["layer"] not in wanted])
    graph.graph["variants_source"] = "repreprocessed"
    graph.graph["variants_reason"] = reason
    graph.graph["selected_config"] = {"defines": list(defines), "from": "preprocessed again"}
    return graph


def _undeclared_symbol(graph, implicit_calls=False):
    """Some Use reads an identifier no declaration names, or (unless ``implicit_calls``: the lenient tier,
    spec §12.8) some call declares its function implicitly."""
    for node, data in graph.nodes(data=True):
        if not implicit_calls and data.get("kind") == M.CALL and data.get("resolved") == M.IMPLICIT:
            return True
        if data.get("kind") == M.UNRESOLVED and data.get("what") == M.WHAT_SYMBOL \
                and data.get("reason") == M.REASON_UNDECLARED:
            if any(graph.nodes[u].get("kind") == M.USE and e.get("access") != "call"
                   for u, _, e in graph.in_edges(node, data=True) if e.get("layer") == M.REF):
                return True
    return False


def _analyze_again(full, defines, undefines=None):
    from orionparser.languages.c.source_map import analyze_c_unit
    from .c_builder import build_c_graph
    settings = dict(full.graph["variants"]["settings"])
    root = settings.pop("root")
    include_dirs = settings.pop("include_dirs", ())
    settings.pop("defines", None)
    if undefines is not None:
        settings["undefines"] = list(undefines)
    unit = analyze_c_unit(full.graph["source"], include_dirs=include_dirs, defines=list(defines), root=root,
                          **settings)
    return build_c_graph(unit, root=root)
