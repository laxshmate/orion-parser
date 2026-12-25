"""JavaScript name resolution (graph layers ``ast`` / ``ref``, stage J2) against V8 and eslint-scope.

    python tools/conformance/check_js_names.py CASES.json --state OUT.jsonl [--jobs 2] [--start N] [--end N] [--step N]
    python tools/conformance/check_js_names.py --report OUT.jsonl [OUT2.jsonl …]

CASES.json: a list of {name, path, source, goal} (js_ast_cases.py; js_scope_cases.py --names).  Files acorn 8.14.1
rejects are counted and left out; ``auto`` is a script when acorn accepts it as one, else a module.  The run is
resumable: a case is one line of --state, and a rerun skips the cases that are there.

For every file (docs/specs/javascript-property-graph-spec.md §15.2):

* the graph is built and ``validate_js_graph`` and the positions are checked;
* the identifiers acorn's tree has are the ones the graph has a ``Use`` or a declaration for;
* **eslint-scope 9.1.2**: the binding of every name, whether it is read, written or both there (``access``; of the
  private names, which it leaves out, check_js_graph.py compares it), and every declaration;
* **V8**: the file is rewritten so that every binding of the graph has a name of its own, both are compiled, the
  instructions must be the same, and the names of the global loads / stores must be names the graph has in the global
  scope.  A third form with a name of its own for every *use* tells which uses V8 generates code for (the others have
  no answer from V8);
* the uses ``eval`` / ``with`` can redirect (``certainty=candidate``) are the ones V8 looks up by name at run time;
* ``maybe_tdz`` is where V8 checks for the hole (``ThrowReferenceErrorIfHole``, redundant checks not removed);
* the uses in code that cannot be reached, when eslint-scope is known to be wrong about them, are asked of V8 again in a
  form of the file in which every statement can be reached (mode ``alive`` of js_names_oracle.cjs).

``--answers FILE`` keeps the confirmed bindings (tests/graph_js/answers.json is made with it from the case files).

Exit code 1 when there is an unexplained difference or a name no reference has an answer for.
"""
from __future__ import annotations

import argparse
import collections
import json
import multiprocessing
import os
import re
from pathlib import Path
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

from orionparser.graph import js_model as J  # noqa: E402
from orionparser.graph import model as M  # noqa: E402
from orionparser.graph.js_builder import build_js_graph, parse_js  # noqa: E402
from orionparser.graph.js_globals import builtin_of  # noqa: E402

ORACLE = HERE / "js_names_oracle.cjs"
# names V8 treats specially are not renamed: undefined (only as a global), eval, the arguments object, and __proto__
# (``{__proto__: x}`` is not ``{__proto__}``)
KEEP = ("undefined", "eval", "arguments", "__proto__")


def node_json(mode, payload, work):
    source, target = work + ".in.json", work + ".out.json"
    Path(source).write_text(json.dumps(payload), encoding="utf-8")
    run = subprocess.run(["node", "--stack-size=30000", "--max-old-space-size=3072", str(ORACLE), mode, source, target],
                         cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if run.returncode:
        raise RuntimeError(f"{mode}: {run.stderr[-1500:]}")
    out = json.loads(Path(target).read_text(encoding="utf-8"))
    os.unlink(source)
    os.unlink(target)
    return out


def mark(name):
    """What tells a new name from the others: its number (V8 does not print every character of a name)."""
    found = re.search(r"\$_\d+_$", name or "")
    return found.group() if found else name


class Names:
    """What the graph says about names, read from its nodes and edges only."""

    def __init__(self, g):
        self.g = g
        self.parent = {}
        self.uses = {}              # start -> node of the Use
        self.target = {}            # Use -> its Var (or Unresolved: undeclared)
        self.edge = {}              # Use -> the ref edge
        self.container = {}         # start of a declaration -> the node it is written in
        self.sites = {}             # start of a declaration -> [Var]
        self.var_sites = collections.defaultdict(list)      # Var -> [(start, annexb site?)]
        self.writes = {}            # start of a declaration -> (Var, edge): the initializing write goes elsewhere
        self.vars = {}              # (scope node, name) -> Var
        annexb = collections.defaultdict(set)
        nodes = g.nodes
        self.root = next(n for n, d in nodes(data=True) if d["kind"] == M.FILE)
        for node, data in nodes(data=True):
            if data["kind"] == M.VAR and data["role"] != J.R_ATTR and data["decl_kind"] not in (J.D_IMPLICIT, J.D_UNDECLARED):
                self.vars[data["scope"], data["name"]] = node
            elif data["kind"] == M.USE:
                self.uses[data["range"][0]] = node
        for u, v, data in g.edges(data=True):
            if data["layer"] == M.AST:
                self.parent[v] = u
            elif data["access"] == J.A_ANNEXB:
                annexb[v].add(u)
        self.annexb = annexb
        for u, v, data in g.edges(data=True):
            if data["layer"] != M.REF:
                continue
            if nodes[u]["kind"] == M.USE:
                if nodes[v]["kind"] == M.UNRESOLVED and nodes[v]["reason"] == J.REASON_WITH:
                    continue
                self.target[u] = v
                self.edge[u] = data
            elif data["access"] == J.A_BIND:
                self.sites.setdefault(data["range"][0], []).append(v)
                if not nodes[v].get("annexb"):
                    self.container[data["range"][0]] = self.parent[u] if nodes[u]["kind"] in (M.FUNC, M.TYPE) and \
                        nodes[v]["decl_kind"] in (J.D_FUNCTION, J.D_CLASS) else u
                self.var_sites[v].append(data["range"][0])
            elif data["access"] == J.A_WRITE and nodes[v]["kind"] == M.VAR:
                self.writes[data["range"][0]] = (v, data)

    def is_global(self, var):
        data = self.g.nodes[var]
        return data["kind"] == M.UNRESOLVED or data["role"] == J.R_GLOBAL

    def undeclared(self, var):
        data = self.g.nodes[var]
        return data["kind"] == M.UNRESOLVED or data["decl_kind"] in (J.D_IMPLICIT, J.D_UNDECLARED)

    def key(self, var):
        """The identity of a binding in positions of the source, comparable with a reference's."""
        data = self.g.nodes[var]
        if self.undeclared(var):
            return ("global", data["name"])
        if data["decl_kind"] == J.D_WRAPPER and not self.var_sites[var]:
            return ("wrapper", data["name"])
        starts = self.var_sites[var]
        if data["decl_kind"] == J.D_ARGUMENTS and not starts:
            return ("arguments", self.g.nodes[data["scope"]]["range"][1])
        if data.get("annexb"):
            return ("annexb", min(starts))
        return ("var", min(starts), data["decl_kind"] == J.D_CLASS_NAME)

    def scope_chain(self, node):
        nodes = self.g.nodes
        while node is not None:
            data = nodes[node]
            if data["kind"] in (M.FILE, M.FUNC, M.TYPE) or data.get("scope_kind"):
                yield node
            node = self.parent.get(node)

    def refused_hoist(self, var):
        """A function in a block of sloppy code that is no ``var`` (ES §B.3.2) because of bindings of its name:
        those bindings.  With a name of its own V8 would hoist it."""
        data = self.g.nodes[var]
        scope = self.g.nodes[data["scope"]] if data["kind"] == M.VAR else {}
        if data.get("decl_kind") != J.D_FUNCTION or scope.get("scope_kind") not in (J.S_BLOCK, J.S_SWITCH):
            return []
        out = []
        for outer in self.scope_chain(self.parent[data["scope"]]):
            other = self.vars.get((outer, data["name"]))
            if other is not None:
                out.append(other)
            if self.g.nodes[outer]["kind"] in (M.FILE, M.FUNC):
                return out
        return out

    def parameter_twin(self, var):
        """The parameter a ``var`` of a separate function body has the name of (ES §10.2.11 step 28), or None."""
        data = self.g.nodes[var]
        if data["kind"] == M.VAR and self.g.nodes[data["scope"]].get("scope_kind") == J.S_BODY:
            twin = self.vars.get((self.parent[data["scope"]], data["name"]))
            if twin is not None:
                return twin
        return None

    # what eslint-scope is known to do differently, computed from the graph's scopes
    def eslint_scope(self, scope):
        """(the scope eslint-scope has for a scope of the graph, why it is another one)."""
        data = self.g.nodes[scope]
        if data["kind"] == M.BLOCK and data.get("scope_kind") == J.S_BODY:
            return self.parent[scope], "param-shadow"
        if data.get("implicit"):
            return next(self.scope_chain(self.parent[scope])), "if-function"
        return scope, None

    def eslint_table(self):
        """(scope, name) -> (key, why it is not the graph's), as eslint-scope would have it."""
        table = {}
        for (scope, name), var in self.vars.items():
            data = self.g.nodes[var]
            starts = self.var_sites[var]
            if data.get("annexb") or not starts:
                continue
            inner = data["decl_kind"] == J.D_CLASS_NAME
            theirs, why = self.eslint_scope(scope)
            while why == "if-function" and self.eslint_scope(theirs)[1]:
                theirs, _ = self.eslint_scope(theirs)
            entry = table.setdefault((theirs, name, inner), [[], set()])
            entry[0].extend(starts)
            if why:
                entry[1].add(why)
        return table

    def body_start(self, func):
        """Where the body of a function starts: its Block, or the expression of an arrow (0: not known)."""
        return next((self.g.nodes[v]["range"][0] for v, d in ((v, d) for _, v, d in self.g.out_edges(func, data=True)
                                                              if d["layer"] == M.AST)
                     if self.g.nodes[v]["kind"] == M.BLOCK and d["role"] == "body"), 0)

    def eslint_declaration(self, var):
        """(key, why) of the variable eslint-scope puts a declaration of ``var`` in."""
        if not hasattr(self, "_eslint"):
            self._eslint = self.eslint_table()
        data = self.g.nodes[var]
        inner = data["decl_kind"] == J.D_CLASS_NAME
        scope = data["scope"]
        while self.eslint_scope(scope)[1]:
            scope = self.eslint_scope(scope)[0]
        starts, reasons = self._eslint[scope, data["name"], inner]
        return ("var", min(starts), inner), "+".join(sorted(reasons)) or None

    def eslint_key(self, node, name, position=None):
        """eslint-scope's answer if the only differences are the known ones: (key, reason)."""
        if not hasattr(self, "_eslint"):
            self._eslint = self.eslint_table()
        nodes = self.g.nodes
        reasons = set()
        position = nodes[node]["range"][0] if position is None else position
        for scope in self.scope_chain(node):
            data = nodes[scope]
            var = self.vars.get((scope, name))
            if var is not None and nodes[var].get("annexb"):
                reasons.add("annexb")
            if var is not None and nodes[var]["decl_kind"] == J.D_WRAPPER and not self.var_sites[var] and \
                    (scope, name, False) not in self._eslint:
                reasons.add("cjs-wrapper")
                continue
            if data["kind"] == M.BLOCK and self.eslint_scope(scope)[1]:
                continue
            entry = self._eslint.get((scope, name, data["kind"] == M.TYPE))
            if entry is not None:
                body = self.body_start(scope) if data["kind"] == M.FUNC else 0
                if position < body and min(entry[0]) >= body:       # a parameter does not see the body's names
                    if name == "arguments" and data["func_kind"] != J.F_ARROW:
                        reasons.add("arguments-in-default")
                    continue
                return ("var", min(entry[0]), data["kind"] == M.TYPE), "+".join(sorted(reasons | entry[1])) or None
            if name == "arguments" and (data["kind"] == M.FUNC and data["func_kind"] not in (
                    J.F_ARROW, J.F_FIELD, J.F_STATIC) or data["kind"] == M.FILE and data["goal"] == J.COMMONJS):
                if data["kind"] == M.FUNC and position < self.body_start(scope):
                    reasons.add("arguments-in-default")     # eslint-scope looks for it outside the function
                    continue
                return ("arguments", data["range"][1]), "+".join(sorted(reasons)) or None
        return ("global", name), "+".join(sorted(reasons)) or None


def positions_wrong(g, source):
    """Nodes whose line / col / text does not follow from ``range`` (computed here again, in UTF-16 directly)."""
    raw = source.encode("utf-16-le", "surrogatepass")
    breaks = re.compile("\r\n|[\n\r\u2028\u2029]")
    items = sorted((d["range"][0], d["range"][1], n) for n, d in g.nodes(data=True))
    points = sorted({p for s, e, _ in items for p in (s, max(s, e - 1))})
    where, line, col, at = {}, 1, 1, 0
    for point in points:
        piece = raw[2 * at:2 * point].decode("utf-16-le", "surrogatepass")
        # a \r\n split by the cut would be two breaks
        if piece.endswith("\r") and raw[2 * point:2 * point + 2] == b"\n\0":
            where[point] = (line + len(breaks.findall(piece[:-1])),
                            (col if not breaks.search(piece[:-1]) else 1) + len(breaks.split(piece[:-1])[-1]) + 1)
            continue
        cuts = breaks.findall(piece)
        tail = breaks.split(piece)[-1]
        low = bool(tail) and "\udc00" <= tail[0] <= "\udfff"        # the second half of a character already counted
        high = bool(tail) and "\ud800" <= tail[-1] <= "\udbff"      # ``point`` is inside a character
        line += len(cuts)
        col = (1 if cuts else col) + len(tail) - low - high
        where[point] = (line, col)
        at = point
        if high:
            col += 1
    bad = []
    for start, end, node in items:
        data = g.nodes[node]
        if where[start] != (data["line"], data["col"]) or where[max(start, end - 1)] != (data["end_line"], data["end_col"]):
            bad.append(f"{node}: {data['line']}:{data['col']}-{data['end_line']}:{data['end_col']} "
                       f"expected {where[start]}-{where[max(start, end - 1)]}")
    return bad


READS, WRITES = 1, 2
ACCESS = {J.A_READ: READS, J.A_CALL: READS, J.A_DEL: READS, J.A_WRITE: WRITES, J.A_READWRITE: READS | WRITES}
LIMIT_SECONDS = 120     # for parsing and building one file
ANSWERS = False         # --answers: keep the confirmed binding of every use in the state (before the workers fork)


class Case:
    def __init__(self, case, scan):
        self.case = case
        self.scan = scan
        self.row = {"goal": scan["goal"]}
        self.problems = []              # unexplained: (what, detail)
        self.note = collections.Counter()

    def problem(self, what, detail):
        self.note["bad:" + what] += 1
        if len(self.problems) < 6:
            self.problems.append([what, str(detail)[:400]])

    def build(self):
        source, goal = self.case["source"], self.scan["goal"]
        started = time.perf_counter()
        tree = parse_js(source, goal)
        parsed = time.perf_counter()
        self.g = build_js_graph(source, path="case.js", goal=goal, tree=tree)
        self.row["parse_seconds"] = round(parsed - started, 3)
        self.row["build_seconds"] = round(time.perf_counter() - parsed, 3)
        self.row["nodes"] = self.g.number_of_nodes()
        if self.row["parse_seconds"] + self.row["build_seconds"] > LIMIT_SECONDS:
            self.problem("time", f"{self.row['parse_seconds']} + {self.row['build_seconds']} s")
        for text in J.validate_js_graph(self.g)[:5]:
            self.problem("graph", text)
        for text in positions_wrong(self.g, source)[:5]:
            self.problem("position", text)
        self.names = Names(self.g)

    # -- identifiers ----------------------------------------------------------------------------
    def coverage(self):
        names = self.names
        self.how = {}
        for start, end, name, how in self.scan["names"]:
            self.how[start] = how
            node = names.uses.get(start)
            if node is not None:
                data = self.g.nodes[node]
                spelled = data["name"].lstrip("#") if data.get("private") else data["name"]
                if spelled != name or data["range"] != [start, end]:
                    self.problem("identifier", f"{name}@{start}: the graph has {data['name']} {data['range']}")
            elif start not in names.sites:
                self.problem("identifier", f"{name}@{start}: not in the graph")
        mine = [s for s, vs in names.sites.items() if any(self.g.nodes[v]["name"] == J.DEFAULT_EXPORT for v in vs)]
        if mine != self.scan["defaults"]:
            self.problem("identifier", f"export default at {self.scan['defaults']}: the graph has {mine}")
        known = {row[0] for row in self.scan["names"]}
        for start in list(names.uses) + [s for s, vs in names.sites.items()
                                         if any(self.g.nodes[v]["name"] != J.DEFAULT_EXPORT for v in vs)]:
            if start not in known:
                self.problem("identifier", f"@{start}: in the graph only")

    # -- eslint-scope ---------------------------------------------------------------------------
    def eslint(self):
        names, scan = self.names, self.scan
        self.by_eslint = set()
        if "eslintError" in scan:
            self.problem("eslint-error", scan["eslintError"])
            return
        keys = []
        for name, starts, kind, start, end in scan["variables"]:
            if starts:
                keys.append(("var", min(starts), kind == "class"))
            else:
                keys.append(("arguments", end) if name == "arguments" else ("global", name))
        # declarations
        for index, (name, starts, kind, _, _) in enumerate(scan["variables"]):
            for start in starts:
                self.note["eslint-declarations"] += 1
                mine = [v for v in names.sites.get(start, ()) if not self.g.nodes[v].get("annexb")]
                found = {names.key(v) for v in mine}
                if keys[index] in found:
                    continue
                expected = [names.eslint_declaration(v) for v in mine]
                why = next((why for key, why in expected if key == keys[index] and why), None)
                if why:
                    self.note["eslint-declaration:" + why] += 1
                else:
                    self.problem("eslint-declaration", f"{name}@{start}: eslint {keys[index]} graph {sorted(map(str, found))}")
        # globals an assignment makes (the graph keeps the known names of the global object apart)
        mine = {d["name"] for _, d in self.g.nodes(data=True)
                if d["kind"] == M.VAR and d["decl_kind"] == J.D_IMPLICIT}
        # …and eslint-scope knows no ``var`` made for a function in a block: its assignment looks like a global's
        annexb = {d["name"] for _, d in self.g.nodes(data=True) if d.get("annexb")}
        others = {name for name in scan["implicit"] if name not in mine and name not in annexb and name != "arguments"}
        if self.scan["goal"] == J.COMMONJS:         # ``exports = module.exports = …``: eslint-scope knows no wrapper
            self.note["eslint-implicit:cjs-wrapper"] += len(others & set(J.WRAPPER_NAMES))
            others -= set(J.WRAPPER_NAMES)
        self.note["eslint-implicit-globals"] += len(scan["implicit"])
        if mine - set(scan["implicit"]) or any(builtin_of(name) is None for name in others):
            self.problem("eslint-implicit", f"eslint {scan['implicit']} graph {sorted(mine)}")
        theirs = collections.defaultdict(set)
        how = collections.Counter()
        for start, index, access, init in scan["refs"]:
            theirs[start].add(keys[index] if index >= 0 else None)
            how[start] |= access
        for start, access in how.items():
            if start in names.uses:
                self.note["eslint-accesses"] += 1
                mine = self.g.nodes[names.uses[start]]["access"]
                if ACCESS[mine] != access:
                    self.problem("eslint-access", f"@{start}: the graph has {mine}, eslint "
                                 + " and ".join(w for bit, w in ((READS, "reads"), (WRITES, "writes")) if access & bit))
        self.eslint_reason = {}
        for start, node in names.uses.items():
            data = self.g.nodes[node]
            answers = theirs.pop(start, None)
            if answers is None:
                reason = "private" if data.get("private") else None
                if reason is None:
                    self.problem("eslint-missing", f"{data['name']}@{start}")
                self.eslint_reason[start] = reason
                continue
            answer = answers.pop() if len(answers) == 1 else ("several", len(answers))
            answer = answer or ("global", data["name"])
            var = names.target[node]
            if answer == names.key(var):
                self.by_eslint.add(start)
                continue
            expected, reason = names.eslint_key(node, data["name"])
            if expected == answer and reason is not None:
                self.eslint_reason[start] = reason
            else:
                self.problem("eslint", f"{data['name']}@{start}: eslint {answer} graph {names.key(var)}")
        for start, answers in theirs.items():           # initializing writes, at a declaration
            if start not in names.sites:
                self.problem("eslint-extra", f"@{start}")
                continue
            if start in names.writes:
                target = names.writes[start][0]
                wanted = {names.key(target)}
                if names.var_sites[target]:
                    wanted.add(names.eslint_declaration(target)[0])
            else:
                wanted = {names.key(v) for v in names.sites[start] if not self.g.nodes[v].get("annexb")}
                wanted |= {names.eslint_declaration(v)[0] for v in names.sites[start]
                           if not self.g.nodes[v].get("annexb") and self.g.nodes[v]["name"] != J.DEFAULT_EXPORT}
            self.note["eslint-initializers"] += 1
            if not answers <= wanted:
                name = self.g.nodes[names.sites[start][0]]["name"]
                expected, why = names.eslint_key(names.container[start], name, start)
                if why and answers == {expected}:
                    self.note["eslint-initializer:" + why] += 1
                    continue
            if not answers <= wanted:
                self.problem("eslint-initializer", f"@{start}: eslint {answers} graph {wanted}")

    # -- the renamed forms ----------------------------------------------------------------------
    def groups(self, spelled_out=()):
        """(label, members, group): a new name for every binding.  Bindings that one identifier declares or writes
        share a name, unless the reason is in ``spelled_out`` (then the file is rewritten to say it in full)."""
        leader = {}

        def find(v):
            while leader.get(v, v) != v:
                v = leader[v]
            return v
        members = collections.defaultdict(set)
        for a, b, why in self.pairs:
            if why not in spelled_out:
                a, b = find(a), find(b)
                if a != b:
                    leader[a] = b
        self.reasons = collections.defaultdict(set)
        for a, b, why in self.pairs:
            if why not in spelled_out:
                members[find(a)].update((a, b))
                self.reasons[find(a)].add(why)
        names = self.names
        by_name = {}                    # undeclared names: one group per name
        number = {}

        def group(var):
            if names.undeclared(var):
                return by_name.setdefault(self.g.nodes[var]["name"], var)
            return find(var)

        def label(var):
            root = group(var)
            name = self.g.nodes[root]["name"]
            if name == "arguments" and "param-shadow" in spelled_out and names.parameter_twin(var):
                pass        # ``var arguments`` of a separate body: spelled out as a copy of the object
            elif name == "arguments" and not any(self.is_object(v) for v in members.get(root, {root})):
                pass        # a parameter, a let …: a name like the others
            elif name in ("eval", "arguments", "__proto__") or name == "undefined" and any(
                    names.is_global(v) for v in members.get(root, {root})):
                return None
            index = number.setdefault(root, len(number) + 1)
            return f"{name.lstrip('#')}$_{index}_"
        return label, members, group

    def is_object(self, var):
        """Does the ``arguments`` object come into this binding (ES §10.2.11 steps 15 to 22)?"""
        data = self.g.nodes[var]
        if self.names.undeclared(var) or data["decl_kind"] == J.D_ARGUMENTS:
            return True
        scope = self.g.nodes[data["scope"]]
        inside = scope["kind"] == M.FUNC and scope["func_kind"] != J.F_ARROW or scope.get("scope_kind") == J.S_BODY \
            or scope["kind"] == M.FILE and scope["goal"] == J.COMMONJS
        # (V8 makes the object beside a parameter of that name when the parameters are not plain names)
        return inside and (data["decl_kind"] in (J.D_VAR, J.D_FUNCTION)
                           or data["decl_kind"] == J.D_PARAM and not scope["simple_params"])

    def pairs_of_one_identifier(self):
        """[(Var, Var, why)]: bindings that one identifier of the source stands for."""
        names, nodes = self.names, self.g.nodes
        pairs, links = [], []
        hoisted = set()
        for var, blocks in names.annexb.items():
            for block in blocks:
                hoisted.add(block)
                pairs.append((var, block, "annexb"))
                links.append((block, var))
        for start, group in names.sites.items():
            plain = [v for v in group if not nodes[v].get("annexb")]
            pairs.extend((plain[0], v, "class") for v in plain[1:])
        for start, (var, data) in names.writes.items():
            pairs.extend((var, own, "catch-var") for own in names.sites[start]
                         if own != var and not names.undeclared(var))
        self.twins = []
        for var in list(names.var_sites):
            twin = names.parameter_twin(var)
            if twin is not None:
                pairs.append((var, twin, "param-shadow"))
                self.twins.append((var, twin))
            if var in hoisted:
                continue
            others = names.refused_hoist(var)
            if len(others) > 1 and nodes[others[-1]].get("annexb") and all(
                    nodes[v]["decl_kind"] == J.D_FUNCTION for v in others[:-1]):
                # V8 hoists it although a function of an outer block has the name (against ES §B.3.2.1: Test262's
                # block-decl-nested-blocks-with-fun-decl.js, which V8 fails)
                self.note["v8-hoists-nested-function"] += 1
                pairs.append((var, others[-1], "annexb"))
                links.append((var, others[-1]))
            else:
                pairs.extend((var, other, "not-hoisted") for other in others)
        self.pairs, self.links = pairs, links

    def renaming(self, label, spelled_out=False):
        """[(start of an identifier, its new name)]"""
        names, rename = self.names, {}
        for start, group in names.sites.items():
            for var in group:
                data = self.g.nodes[var]
                if data["name"] == J.DEFAULT_EXPORT or spelled_out and data.get("annexb"):
                    continue
                if spelled_out and len(group) > 1 and names.annexb.get(var) and data["decl_kind"] != J.D_FUNCTION:
                    continue
                new = label(var)
                if new is not None:
                    rename[start] = new
        for start, node in names.uses.items():
            new = label(names.target[node])
            if new is not None:
                rename[start] = new
        return sorted(rename.items())

    def wrapper(self, label):
        """The names of the parameters Node wraps a CommonJS file in, after the renaming."""
        if self.scan["goal"] != J.COMMONJS:
            return None
        return [label(self.names.vars[self.names.root, name]) for name in J.WRAPPER_NAMES]

    def rename_job(self):
        names = self.names
        self.pairs_of_one_identifier()
        self.label, self.members, self.group = self.groups()
        probe = [(start, f"{'w' if self.g.nodes[node].get('private') else 'u'}$_{start}_")
                 for start, node in names.uses.items()
                 if not self.g.nodes[node].get("export") and self.g.nodes[node]["name"] != "__proto__"]
        rename = self.renaming(self.label)
        job = {"source": self.case["source"], "goal": self.scan["goal"], "rename": rename, "probe": probe,
               "writes": [(start, f"u$_{start}_") for start, (_, data) in names.writes.items()
                          if data.get("basis") == J.BASIS_DYNAMIC],
               "dynamic": rename, "wrapper": self.wrapper(self.label)}
        self.spelled = None
        if self.links or self.twins:
            why = ("annexb", "param-shadow")
            self.spelled = label, members, group = self.groups(why)
            links = []
            for block, var in self.links:
                if label(block) and label(var):
                    links.extend([start, "annexb", label(block), label(var), names.is_global(var)]
                                 for start in names.var_sites[block])
            for var, twin in self.twins:
                if label(var) and (label(twin) or self.g.nodes[twin]["name"] == "arguments") and self.g.nodes[var]["decl_kind"] == J.D_VAR and not self.g.nodes[var].get("annexb"):
                    links.append([min(names.var_sites[var]), "param", label(twin) or "arguments", label(var)])
            job["forms"] = [("spelled-out", self.renaming(label, True), links, self.wrapper(label))]
        return job

    def v8(self, answer):
        names = self.names
        self.by_v8 = set()
        self.v8_reason = {}
        if "original" in answer["errors"]:
            self.row["v8_rejects"] = answer["errors"]["original"][:160]
            for start in names.uses:
                self.v8_reason[start] = "rejected"
            return
        live = {int(name[3:-1]) for name in answer.get("live", ()) if name[1:3] == "$_"}
        if "probe" in answer["errors"]:
            self.problem("v8-probe", answer["errors"]["probe"])
        result = answer["renamed"]
        if result["diff"]:
            self.problem("v8-renamed", result["diff"])
        if result.get("renumbered"):
            self.note["v8-cells-renumbered"] += 1
        self.row["instructions"] = answer["instructions"]
        if self.spelled is not None:
            spelled = answer["forms"]["spelled-out"]
            self.note["spelled-out:" + ("different" if spelled["diff"] else "same")] += 1
            if spelled["diff"]:
                self.row["spelled_out"] = [str(x)[:300] for x in spelled["diff"]]
        self.makers = set(answer.get("makers", ()))
        with_object = set()
        for node, data in self.g.nodes(data=True):
            if data["kind"] == M.VAR and data["name"] == "arguments" and not names.undeclared(node):
                scope = self.g.nodes[data["scope"]]
                with_object.add(0 if scope["kind"] == M.FILE else scope["range"][1])
        if self.makers - with_object - {scope["range"][1] for scope in map(self.g.nodes.get, self.g.nodes)
                                        if scope["kind"] == M.FUNC and not scope["simple_params"]}:
            self.problem("arguments", f"V8 makes the object in the functions that end at {sorted(self.makers)}, "
                                      f"the graph has it at {sorted(with_object)}")
        global_names = set()
        for var in names.g.nodes:
            if names.g.nodes[var]["kind"] in (M.VAR, M.UNRESOLVED) and names.is_global(var):
                global_names.add(mark(self.label(var)) or names.g.nodes[var]["name"])
        for name in result.get("globals", {}):
            if name == "?":
                self.note["v8-unreadable-global-names"] += 1
            elif mark(name) not in global_names and name not in ("eval_", "this"):
                self.problem("v8-global", f"{name} is loaded / stored as a global")
        for start, node in names.uses.items():
            data = self.g.nodes[node]
            var = names.target[node]
            if data.get("export"):
                reason = "export-list"
            elif start not in live:
                reason = "no-code"
            elif data["name"] == "arguments" and self.g.nodes[var].get("decl_kind") == J.D_ARGUMENTS:
                scope = self.g.nodes[self.g.nodes[var]["scope"]]
                if (0 if scope["kind"] == M.FILE else scope["range"][1]) not in self.makers:
                    self.problem("arguments", f"arguments@{start}: V8 makes no object in the function of the graph")
                    reason = "different"
                else:
                    reason = None
            elif self.label(var) is None and data["name"] != "undefined" and not (
                    data["name"] == "arguments" and self.told_apart(var, answer, "arguments")):
                reason = "special-name"
            elif data["access"] == J.A_DEL and not data.get("private") and not names.is_global(var):
                reason = "delete"
            elif self.members.get(self.group(var)) and not self.told_apart(var, answer):
                # V8 confirms that it is one of the bindings that share the name: the use sees the innermost
                # of them around it (their scopes' ranges are taken from acorn's tree)
                around = [(end - begin, v) for v in self.members[self.group(var)]
                          for begin, end in (self.g.nodes[self.g.nodes[v]["scope"]]["range"],)
                          if begin <= start < end and [begin, end] in self.scan["ranges"]]
                if result["diff"] or not around or min(around)[1] != var:
                    reason = "two-bindings"
                else:
                    reason = None
                    self.note["v8-agrees-by-nesting"] += 1
            elif result["diff"]:
                reason = "different"
            else:
                reason = None
            if reason is None:
                self.by_v8.add(start)
            else:
                self.v8_reason[start] = reason
        self.function_names(answer["functions"])
        self.arguments_objects(answer["arguments"])
        self.tdz(result, live)
        if "lookups" in answer:
            self.dynamic(answer["lookups"], live, set(answer["unmarked"]))
        elif any(d["certainty"] == M.CANDIDATE for d in names.edge.values()):
            self.problem("dynamic", "candidates in a file without eval / with")

    def function_names(self, theirs):
        """The names V8 gives the functions it compiled (ES §8.4.5) are names the graph has, as many times at least."""
        mine = collections.Counter()
        for _, data in self.g.nodes(data=True):
            if data["kind"] == M.FUNC and data["func_kind"] not in (J.F_FIELD, J.F_STATIC, J.F_CONSTRUCTOR):
                computed = data["computed"] or data["name"] == "[computed]"
                name = "" if computed else data["name"]
                accessor = {J.F_GETTER: "get ", J.F_SETTER: "set "}.get(data["func_kind"], "") if not computed else ""
                mine[accessor + name] += 1
        classes = {data["name"] for _, data in self.g.nodes(data=True) if data["kind"] == M.TYPE}
        own = {"", *classes, "<static_initializer>", "<instance_members_initializer>"}
        for name, count in collections.Counter(theirs).items():
            if name is None or not name.isascii() or not name.isprintable():
                continue
            self.note["function-names"] += count
            if count > mine[name] and name not in own:
                self.problem("function-name", f"{name!r}: V8 has {count}, the graph {mine[name]}")
        unnamed = sum(1 for name in theirs if name == "")
        # the file itself, and the classes' own functions, have none either
        if unnamed > mine[""] + 1 + (self.scan["goal"] == J.COMMONJS) + 3 * sum(1 for _, d in self.g.nodes(data=True) if d["kind"] == M.TYPE):
            self.problem("function-name", f"without a name: V8 has {unnamed}, the graph {mine['']}")

    def arguments_objects(self, theirs):
        """V8 links ``arguments`` to the parameters (a mapped object, ES §10.4.4) where the graph says so."""
        mine = [0, 0]
        evals = False
        used = set(self.names.target.values())
        for node, data in self.g.nodes(data=True):
            if data["kind"] == M.VAR and data["name"] == "arguments" and not self.names.undeclared(node):
                scope = self.g.nodes[data["scope"]]
                if scope["kind"] in (M.FUNC, M.FILE) and data["decl_kind"] != J.D_PARAM:
                    mine[0 if not scope["strict"] and scope.get("simple_params", True) else 1] += 1
                params = [d for (s, _), v in self.names.vars.items() if s == data["scope"]
                          for d in (self.g.nodes[v],) if d["decl_kind"] == J.D_PARAM]
                # (``var arguments`` starts with the object, ES §10.2.11 step 28)
                mapped = not scope.get("strict", True) and scope.get("simple_params", True) and (
                    data["decl_kind"] in (J.D_ARGUMENTS, J.D_VAR)) and node in used and scope.get(
                        "func_kind") != J.F_ARROW
                if data["scope"] == self.names.root:
                    params = [self.g.nodes[self.names.vars[self.names.root, name]] for name in J.WRAPPER_NAMES
                              if (self.names.root, name) in self.names.vars]
                if any(bool(d.get("aliased_by_arguments")) != mapped for d in params):
                    self.problem("arguments", f"{node}: aliased_by_arguments")
            elif data["kind"] == M.FUNC and not data["simple_params"] and data["func_kind"] != J.F_ARROW:
                var = self.names.vars.get((node, "arguments"))
                if var is None or self.g.nodes[var]["decl_kind"] == J.D_PARAM:
                    mine[1] += 1        # V8 can make one nobody can see: beside a parameter or a body's name of it
            evals = evals or bool(data.get("has_direct_eval"))
        self.note["arguments-objects"] += sum(theirs)
        if not evals and (theirs[0] > mine[0] or theirs[1] > mine[1]):
            self.problem("arguments", f"V8 makes {theirs} (mapped, not mapped) objects, the graph has {mine}")

    def told_apart(self, var, answer, name=None):
        """Bindings that share a name in the renamed file, but have their own in the spelled-out one."""
        if self.spelled is None or answer["forms"]["spelled-out"]["diff"]:
            return False
        _, members, group = self.spelled
        if name is not None:            # ``arguments``: apart from the body's ``var arguments`` only
            return any(var in pair for pair in self.twins)
        return not members.get(group(var))

    def tdz(self, result, live):
        expected = collections.Counter()
        spare = collections.Counter()
        for start, node in self.names.uses.items():
            data = self.g.nodes[node]
            if data.get("maybe_tdz") and start in live:
                expected[mark(self.label(self.names.target[node])) or data["name"]] += (
                    2 if data["access"] == J.A_READWRITE and self.g.nodes[self.names.target[node]].get("role") != J.R_IMPORT
                    else 1)
                self.note["tdz-uses"] += 1
                var = self.g.nodes[self.names.target[node]]
                if data["access"] in (J.A_WRITE, J.A_READWRITE) and var.get("decl_kind") == J.D_CONST and \
                        self.scan["goal"] == J.MODULE and self.g.nodes[var["scope"]]["kind"] == M.FILE:
                    # a write to an exported const: V8 throws the TypeError without looking whether it is initialized
                    # (ES §9.1.1.1.5 looks first: a ReferenceError)
                    spare[mark(self.label(self.names.target[node]))] += 1
        found = collections.Counter()
        for name, count in result.get("holes", {}).items():
            found[mark(name)] += count
        if "holes" in result and expected != found:
            for name in expected.keys() | found.keys():
                if 0 < expected[name] - found[name] <= spare[name]:
                    self.note["v8-unchecked-const-writes"] += expected[name] - found[name]
                elif expected[name] != found[name]:
                    self.problem("tdz", f"{name}: V8 checks {found[name]} graph {expected[name]}")

    def dynamic(self, lookups, live, unmarked):
        expected = collections.Counter()
        for start, node in self.names.uses.items():
            data = self.g.nodes[node]
            name = mark(self.label(self.names.target[node]))
            if name is not None and start in live and data["access"] == J.A_DEL and self.names.is_global(
                    self.names.target[node]) and not self.names.edge[node].get("basis"):
                expected[name] += 1         # V8 deletes a global by its name, whatever surrounds it
            if name is not None and start in live and self.names.edge[node].get("basis") == J.BASIS_DYNAMIC:
                expected[name] += 2 if data["access"] == J.A_READWRITE else 1
                self.note["dynamic-uses"] += 1
        for start, (var, data) in self.names.writes.items():
            if data.get("basis") == J.BASIS_DYNAMIC and self.label(var) and (start in live or start in unmarked):
                expected[mark(self.label(var))] += 1
        # (V8 finds new.target and this by names of its own, which start with a dot)
        self.note["v8-looks-up-its-own-names"] += sum(v for k, v in lookups.items() if k.startswith("."))
        found = {mark(k): v for k, v in lookups.items() if k not in KEEP and not k.startswith(".")}
        spare = collections.Counter()       # see below
        for start, node in self.names.uses.items():
            var = self.names.target[node]
            data = self.g.nodes[var]
            func = self.g.nodes[data["scope"]] if data["kind"] == M.VAR else {}
            if start in live and func.get("kind") == M.FUNC and not func["simple_params"] and "eval" in func.get(
                    "dynamic_scope", ()) and not self.names.edge[node].get("basis"):
                # V8 has a scope of its own for the body whenever the parameters are not plain names, and an eval in it
                # then stands between; for the language it is one scope (no expression, ES §10.2.11 step 27)
                spare[mark(self.label(var))] += 2 if self.g.nodes[node]["access"] == J.A_READWRITE else 1
        for name in expected.keys() | found.keys():
            extra = found.get(name, 0) - expected.get(name, 0)
            if 0 < extra <= spare.get(name, 0):
                self.note["v8-looks-up-parameters"] += extra
            elif extra:
                self.problem("dynamic", f"{name}: V8 looks it up {found.get(name, 0)} times, graph {expected.get(name, 0)}")

    # -- code that cannot be reached -----------------------------------------------------------
    def unanswered(self):
        return [start for start in self.names.uses if start not in self.by_v8 and start not in self.by_eslint
                and self.v8_reason[start] == "no-code"]

    def answered_when_reached(self, other, moved):
        """``other``: this file with all of it reachable; ``moved``: where its names are there."""
        for start in self.unanswered():
            there = moved.get(start)
            if there not in other.by_v8:
                self.v8_reason[start] = other.v8_reason.get(there, "no-code")
                continue
            mine = self.names.key(self.names.target[self.names.uses[start]])
            theirs = other.names.key(other.names.target[other.names.uses[there]])
            if (mine[0], moved.get(mine[1], mine[1]), *mine[2:]) == theirs:
                self.by_v8.add(start)
                self.note["v8-agrees-when-reached"] += 1

    # -- the verdict ----------------------------------------------------------------------------
    def finish(self):
        names = self.names
        note = self.note
        note["uses"] = len(names.uses)
        note["declarations"] = len(names.sites)
        for start, node in names.uses.items():
            by_v8, by_eslint = start in self.by_v8, start in self.by_eslint
            note["v8:" + ("agrees" if by_v8 else self.v8_reason[start])] += 1
            note["eslint:" + ("agrees" if by_eslint else str(self.eslint_reason.get(start, "different")))] += 1
            if not by_v8 and not by_eslint and self.v8_reason[start] == "special-name" and self.eslint_reason.get(start):
                # ``arguments`` cannot be renamed; eslint-scope says what it says when it is wrong in the known way only
                note["known-difference-only:" + self.eslint_reason[start]] += 1
            elif not by_v8 and not by_eslint:
                data = self.g.nodes[node]
                self.problem("no-answer", f"{data['name']}@{start} v8: {self.v8_reason[start]} "
                                          f"eslint: {self.eslint_reason.get(start)}")
            elif by_v8 and not by_eslint:
                note["only-v8"] += 1
            elif by_eslint and not by_v8:
                note["only-eslint"] += 1
        if ANSWERS and not self.problems:
            self.row["answers"] = {f"{self.g.nodes[node]['name']}@{start}": [
                *names.key(names.target[node]), names.edge[node]["certainty"],
                *(["maybe_tdz"] if self.g.nodes[node].get("maybe_tdz") else [])]
                for start, node in sorted(names.uses.items())}
        self.row["note"] = dict(note)
        self.row["problems"] = self.problems
        return self.row


def reach(items, work):
    """Ask V8 again about the uses nobody has an answer for because V8 drops the code they are in."""
    items = [item for item in items if item.unanswered()]
    if not items:
        return
    forms = node_json("alive", [{"source": item.case["source"], "goal": item.scan["goal"]} for item in items], work)
    again = [{"name": item.case["name"], "source": form["source"], "goal": item.scan["goal"]}
             for item, form in zip(items, forms)]
    others = []
    for case, scan in zip(again, node_json("scan", again, work)):
        other = Case(case, scan)
        other.build()
        other.coverage()
        other.eslint()
        others.append((other, other.rename_job()))
    for item, form, (other, _), answer in zip(items, forms, others, node_json(
            "bytecode", [job for _, job in others], work)):
        other.v8(answer)
        item.answered_when_reached(other, dict(map(tuple, form["moved"])))


def check_chunk(job):
    """The rows of some cases (in a worker, in a thread with a large stack: the parser's trees nest deeply)."""
    numbers, cases, work = job
    rows = {}
    scans = node_json("scan", cases, work)
    todo = []
    for number, case, scan in zip(numbers, cases, scans):
        base = {"i": number, "name": case["name"]}
        if not scan["ok"]:
            rows[number] = {**base, "status": "rejected"}
            continue
        item = Case(case, scan)
        item.row.update(base, status="compared")
        try:
            item.build()
            item.coverage()
            item.eslint()
            todo.append((item, item.rename_job()))
        except Exception as error:  # noqa: BLE001 - a result of the check
            import traceback
            rows[number] = {**base, "status": "exception", "error": f"{type(error).__name__}: {error}"[:300],
                            "trace": traceback.format_exc()[-600:]}
    if todo:
        answers = node_json("bytecode", [job for _, job in todo], work)
        for (item, _), answer in zip(todo, answers):
            item.v8(answer)
        reach([item for item, _ in todo], work)
        for item, _ in todo:
            rows[item.row["i"]] = item.finish()
    return [rows[n] for n in numbers]


def _worker(job):
    out = []
    thread = threading.Thread(target=lambda: out.append(check_chunk(job)))
    thread.start()
    thread.join()
    if not out:
        raise RuntimeError("the worker failed (see its output)")
    return out[0]


def _init():
    threading.stack_size(512 * 1024 * 1024)
    sys.setrecursionlimit(1_000_000)


def load(path):
    rows = {}
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            rows[row["i"]] = row
    return rows


def report(label, rows, show=30):
    status = collections.Counter(r["status"] for r in rows)
    note = collections.Counter()
    for row in rows:
        note.update(row.get("note", {}))
    print(f"== {label}: {len(rows)} files, {dict(status)}")
    compared = [r for r in rows if r["status"] == "compared"]
    print(f"   nodes {sum(r['nodes'] for r in compared)}  parse {sum(r['parse_seconds'] for r in compared):.0f} s  "
          f"build {sum(r['build_seconds'] for r in compared):.0f} s  longest file "
          f"{max((r['parse_seconds'] + r['build_seconds'] for r in compared), default=0):.2f} s")
    print(f"   goals {dict(collections.Counter(r['goal'] for r in compared))}  "
          f"V8 rejects {sum(1 for r in compared if 'v8_rejects' in r)}")
    for key in sorted(k for k in note if not k.startswith("bad:")):
        print(f"   {key:36s}{note[key]:10d}")
    bad = collections.Counter()
    files = collections.Counter()
    examples = collections.defaultdict(list)
    for row in rows:
        for key, count in row.get("note", {}).items():
            if key.startswith("bad:"):
                bad[key[4:]] += count
                files[key[4:]] += 1
        for what, detail in row.get("problems", ()):
            examples[what].append(f"{row['name']}#{row['i']}: {detail}")
        if row["status"] == "exception":
            examples["exception"].append(f"{row['name']}#{row['i']}: {row['error']}")
    for what in sorted(examples):
        print(f" ! {what}: {bad[what]} in {files[what]} files")
        for text in examples[what][:show]:
            print("     " + text)
    failed = sum(1 for r in rows if r["status"] == "exception" or r.get("problems"))
    print(f"RESULT {label}: files={len(rows)} compared={len(compared)} rejected={status.get('rejected', 0)} "
          f"exceptions={status.get('exception', 0)} uses={note['uses']} unexplained_files={failed} "
          f"unexplained={sum(bad.values())} no_answer={bad['no-answer']}")
    return failed == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="?")
    parser.add_argument("--state")
    parser.add_argument("--report", nargs="+")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--chunk", type=int, default=100)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=10**9)
    parser.add_argument("--step", type=int, default=1, help="every STEP-th case only")
    parser.add_argument("--only", type=int, nargs="+", help="these case numbers")
    parser.add_argument("--show", type=int, default=12)
    parser.add_argument("--answers", help="write the bindings the references confirmed: {case: {use: binding}}")
    args = parser.parse_args()
    if args.report:
        ok = [report(path, list(load(path).values()), args.show) for path in args.report]
        return 0 if all(ok) else 1
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    selected = args.only or [i for i in range(args.start, min(args.end, len(cases)), args.step)]
    state = Path(args.state).resolve()
    state.parent.mkdir(parents=True, exist_ok=True)
    done = load(state)
    todo = [i for i in selected if i not in done]
    print(f"{len(selected)} cases selected, {len(todo)} to do", flush=True)
    jobs = []
    for start in range(0, len(todo), args.chunk):
        part = todo[start:start + args.chunk]
        jobs.append((part, [{k: cases[i][k] for k in ("name", "source", "goal")} for i in part],
                     str(state.with_suffix("")) + f".{os.getpid()}.{start}"))
    started = time.time()
    if args.answers:
        global ANSWERS
        ANSWERS = True

    def save(rows):
        with state.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")
                done[row["i"]] = row
    if args.jobs == 1:
        _init()
        for number, job in enumerate(jobs):
            save(_worker(job))
    elif jobs:
        with multiprocessing.Pool(args.jobs, _init, maxtasksperchild=20) as pool:
            for number, rows in enumerate(pool.imap_unordered(_worker, jobs)):
                save(rows)
                if number % 10 == 9:
                    print(f"  {number + 1}/{len(jobs)} chunks, {time.time() - started:.0f} s", flush=True)
    if args.answers:
        answers = {done[i]["name"]: done[i]["answers"] for i in selected if "answers" in done.get(i, ())}
        lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in answers.items())
        Path(args.answers).write_text("{\n" + lines + "\n}\n", encoding="utf-8")
    return 0 if report(Path(args.cases).stem, [done[i] for i in selected if i in done], args.show) else 1


if __name__ == "__main__":
    raise SystemExit(main())
