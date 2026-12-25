"""Python property graph → the common figure shape (python-property-graph-spec.md §5, §14.1).

``build_py_view(graph, kind, symbol=None, file=None, baseline=None, **options)`` returns the same JSON
shape as the C views (``views.py``, c-property-graph-spec.md §8: schemaVersion / kind / title / origin /
nodes / edges / warnings), drawn by the language-independent ``render.py``.

Kinds:

* ``calltree``: one def (``qualname``: ``Class.method``, ``outer.<locals>.inner``; ``file::qualname`` or
  ``line`` choose among several) with its callees and callers, 2 levels each by default.  Edge
  certainty direct = solid, candidate = dashed (``call-indirect``), unresolved = dotted.  builtins,
  imports from outside the project and dynamic calls are ``ghost`` boxes with the reason.  Boxes have two
  tiers (docstring first line, name).  Same 04_call_tree rules as C: the 20-node warning, ``cut`` with
  warnings, ``×N``, call order, diff marks with a baseline graph.
* ``flowchart``: the cfg of one scope (def, method, lambda, class body, ``<module>``).  ``try`` paths of
  exceptions are dotted ``exception`` edges labelled 「例外」; ``break`` / ``continue`` become labelled edges;
  a comprehension stays inside its statement's box (its loops in ``detail``).
* ``dfd``: one variable — a local / parameter (definitions → uses on the dfg layer), a module global (every
  scope that reads or writes it) or an instance variable ``Class.attr`` (``self.attr`` in the methods).
* ``classgraph``: classes with their bases (``ghost`` when outside the project), methods (static / class /
  property / async), class variables, instance variables (and the methods assigning them), decorators.
"""
from __future__ import annotations

from collections import defaultdict
import gc

from . import model as M
from . import py_model as P
from .views import (MSG_SPLIT, SCHEMA_VERSION, SPLIT_THRESHOLD, UNRESOLVED_CERTAINTY, ViewError, diff_views)

KINDS = ("calltree", "flowchart", "dfd", "classgraph")
IO_CALLS = frozenset({"print", "input", "open", "sys.stdout.write", "sys.stderr.write", "sys.stdin.read",
                      "sys.stdin.readline", "os.read", "os.write", "logging.info", "logging.warning",
                      "logging.error", "logging.debug"})
SCOPE_KINDS = (M.FILE, M.FUNC, M.TYPE)
OUTER_ROLES = {M.FUNC: ("default", "decorator", "annotation", "returns"), M.TYPE: ("base", "keyword", "decorator")}
LABEL_LIMIT = 60


# =============================================================================================
# index
# =============================================================================================
class _Index:
    def __init__(self, g, file=None):
        self.g = g
        self.file = file
        self.children = defaultdict(list)       # node -> [(role, index, child)]
        self.parent = {}
        self.out = defaultdict(list)            # (node, layer) -> [(target, data)]
        self.into = defaultdict(list)
        self.copy_of = {}
        ids = {}
        for node, data in g.nodes(data=True):
            if data.get("copy_of"):
                self.copy_of[node] = data["copy_of"]
        for u, v, data in g.edges(data=True):
            layer = data["layer"]
            if layer == M.AST:
                self.children[u].append((data["role"], data.get("index", 0), v))
                self.parent[v] = u
            else:
                self.out[(u, layer)].append((v, data))
                self.into[(v, layer)].append((u, data))
        for key in self.children:
            self.children[key].sort(key=lambda item: (item[1], ids.get(item[2], 0)))
        self._owner = None

    # -- scopes ----------------------------------------------------------------------------
    def is_scope(self, node):
        data = self.g.nodes[node]
        return data["kind"] == M.FILE or data["kind"] == M.FUNC or (
            data["kind"] == M.TYPE and data.get("category") == "class")

    def region(self, start):
        """Nodes a scope evaluates (nested defs / classes contribute their decorators, defaults, bases)."""
        g = self.g
        out = []
        kind = g.nodes[start]["kind"]
        if kind in OUTER_ROLES:
            stack = [v for role, _, v in self.children[start] if role == "body"]
        else:
            stack = [v for _, _, v in self.children[start]]
        while stack:
            node = stack.pop()
            data = g.nodes[node]
            out.append(node)
            if data["kind"] in OUTER_ROLES and (data["kind"] != M.TYPE or data.get("category") == "class"):
                stack.extend(v for role, _, v in self.children[node] if role in OUTER_ROLES[data["kind"]])
                continue
            if data["kind"] == M.BLOCK and data.get("scope_kind"):
                continue
            stack.extend(v for _, _, v in self.children[node])
        return out

    @property
    def owner(self):
        if self._owner is None:
            owner = {}
            for node, data in self.g.nodes(data=True):
                if self.is_scope(node):
                    for member in self.region(node):
                        owner.setdefault(member, node)
            for copy, original in self.copy_of.items():
                if original in owner:
                    owner[copy] = owner[original]
            self._owner = owner
        return self._owner

    def rel(self, file):
        return file

    def location(self, node):
        data = self.g.nodes[node]
        # as the C views: no endLine (Tri-View reads it as the box's own lines)
        return {"file": data["file"], "line": data["line"]}

    def name_of(self, node):
        data = self.g.nodes[node]
        kind = data["kind"]
        if kind == M.FILE:
            return "<module>"
        return data.get("qualname") or data.get("name") or data.get("text", "")

    def position(self, node):
        data = self.g.nodes[node]
        return (data["file"], data["line"], data.get("col", 0), -data.get("end_line", 0), -data.get("end_col", 0))

    def scopes(self, kinds=SCOPE_KINDS):
        out = []
        for node, data in self.g.nodes(data=True):
            if data.get("copy_of") or data["kind"] not in kinds:
                continue
            if data["kind"] == M.TYPE and data.get("category") != "class":
                continue
            if self.file and not _same_file(data["file"], self.file):
                continue
            out.append(node)
        return sorted(out, key=self.position)


def _same_file(a, b):
    a = a.replace("\\", "/").lower()
    b = str(b).replace("\\", "/").lower()
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def pick_scope(ix, symbol, line=None, kinds=SCOPE_KINDS, what="スコープ"):
    """(node, warnings) of the scope a symbol names: ``qualname``, ``file::qualname``, ``qualname#n``
    (scope key), ``<module>``; ``line`` picks the scope containing it when several match."""
    g = ix.g
    warnings = []
    if symbol and "::" in symbol:
        file, symbol = symbol.rsplit("::", 1)
        ix = _Index.__new__(_Index)
        ix.__dict__.update(_INDEX_CACHE_VIEW(g).__dict__)
        ix.file = file
    candidates = []
    for node in ix.scopes(kinds):
        data = g.nodes[node]
        name = ix.name_of(node)
        if not symbol:
            continue
        if symbol in (name, data.get("scope_key")) or (symbol == "<module>" and data["kind"] == M.FILE):
            candidates.append(node)
    if not symbol and line:
        candidates = [n for n in ix.scopes(kinds) if g.nodes[n]["kind"] != M.FILE]
    if line:
        inside = [n for n in candidates if g.nodes[n]["line"] <= line <= g.nodes[n].get("end_line", g.nodes[n]["line"])]
        if inside:
            candidates = sorted(inside, key=lambda n: -g.nodes[n]["line"])
    if not candidates:
        names = sorted({ix.name_of(n) for n in ix.scopes(kinds)})[:12]
        raise ViewError(f"{what} {symbol or ''} がグラフに無い(候補: {', '.join(names)} …)")
    if len(candidates) > 1:
        listed = ", ".join(f"{g.nodes[n]['file']}:{g.nodes[n]['line']}" for n in candidates)
        warnings.append(_warn(f"{symbol} が {len(candidates)} 個ある: {listed}。{g.nodes[candidates[0]]['file']}:"
                              f"{g.nodes[candidates[0]]['line']} を使った (file::qualname か --file・行で選べる)", "warn"))
    return candidates[0], warnings


_INDEXES = {}


def _INDEX_CACHE_VIEW(g):
    found = _INDEXES.get(id(g))
    if found is None or found.g is not g:
        found = _Index(g)
        _INDEXES.clear()
        _INDEXES[id(g)] = found
    return found


# =============================================================================================
# shape helpers (the C views' shape)
# =============================================================================================
def _node(ix, node_id, label, node_type, source=None, detail="", cut=False, metrics=None, **extra):
    item = {"id": node_id, "label": label, "detail": detail, "type": node_type,
            "variants": [], "change": "same", "metrics": dict(metrics or {})}
    if source is not None:
        item["location"] = ix.location(source)
    if cut:
        item["cut"] = "stop"
    item.update(extra)
    return item


def _edge(source, target, edge_type, label="", **extra):
    item = {"from": source, "to": target, "type": edge_type, "label": label, "variants": []}
    item.update(extra)
    return item


def _view(kind, title, origin, nodes, edges, warnings, **extra):
    view = {"schemaVersion": SCHEMA_VERSION, "kind": kind, "title": title, "origin": origin, "defines": {},
            "language": "python", "nodes": nodes, "edges": edges, "warnings": warnings}
    view.update(extra)
    return view


def _warn(message, level="warn", location=None):
    item = {"level": level, "message": message}
    if location:
        item["location"] = location
    return item


def _first_line(text):
    return (text or "").strip().split("\n", 1)[0].strip()


def _short(text, limit=LABEL_LIMIT):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _origin(ix, node):
    data = ix.g.nodes[node]
    return {"file": data["file"], "line": data["line"], "symbol": ix.name_of(node), "trigger": "command"}


# =============================================================================================
# calltree
# =============================================================================================
def _calls_of(ix, scope):
    owner = ix.owner
    calls = [n for n in ix.region(scope) if ix.g.nodes[n]["kind"] == M.CALL and owner.get(n) == scope]
    return sorted(calls, key=ix.position)


def _callees(ix, scope):
    """[(target, certainty, via, call)] in call order; builtins as ("builtin:name", …)."""
    g = ix.g
    out = []
    for call in _calls_of(ix, scope):
        edges = ix.out.get((call, M.CALL_LAYER), [])
        data = g.nodes[call]
        if not edges and data.get("resolved") == P.R_BUILTIN:
            out.append((f"builtin:{data.get('callee_name') or data.get('callee')}", "builtin", "", call))
            continue
        for target, edge in edges:
            if edge.get("via") == "argument":
                continue          # a function passed as an argument: not a call of this scope
            out.append((target, edge.get("certainty", M.CERTAIN), edge.get("via") or "", call))
    return out


def _callers(ix, func):
    out = []
    for call, edge in ix.into.get((func, M.CALL_LAYER), []):
        if edge.get("via") == "argument":
            continue
        owner = ix.owner.get(call)
        if owner is not None:
            out.append((owner, edge.get("certainty", M.CERTAIN), edge.get("via") or "", call))
    return sorted(out, key=lambda item: ix.position(item[3]))


def _box(ix, node, level, cut=False):
    number = level + 1
    metrics = {"level": number}
    if level == 0:
        metrics["center"] = 1
    if isinstance(node, str) and node.startswith("builtin:"):
        return {"id": node, "label": node[8:], "detail": "", "type": "ghost", "variants": [], "change": "same",
                "metrics": metrics, "reason": "組込み関数"}
    data = ix.g.nodes[node]
    kind = data["kind"]
    if kind == M.UNRESOLVED:
        reason = data.get("reason", "")
        if data.get("external_module"):
            reason = f"{reason}" + ("" if data["external_module"] in reason else f" ({data['external_module']})")
        return _node(ix, node, data["name"], "ghost", node, metrics=metrics, reason=reason,
                     stdlib=bool(data.get("stdlib")))
    if kind == M.FILE:
        return _node(ix, node, "<module>", "function", node, detail=data["file"], cut=cut, metrics=metrics,
                     wamei="")
    wamei = _first_line(data.get("doc"))
    if data.get("complexity"):
        metrics["complexity"] = data["complexity"]
    label = data.get("qualname") or data.get("name")
    if kind == M.TYPE:
        label = f"{label}()"
    item = _node(ix, node, label, "function", node, detail=wamei, cut=cut, metrics=metrics, wamei=wamei)
    item["drillTo"] = {"kind": "calltree", "file": data["file"], "symbol": data.get("qualname"),
                       "line": data["line"]}
    return item


def _calltree(ix, symbol, line=None, depth=2, caller_depth=2, **_):
    g = ix.g
    depth = max(0, int(depth))
    caller_depth = max(0, int(caller_depth))
    warnings = []
    levels, edges, order = {}, {}, []
    warned = set()
    counted = set()          # (call, target): the walk to the callees and the one to the callers meet on a cycle
    rank = {M.CERTAIN: 0, "builtin": 0, M.CANDIDATE: 1, UNRESOLVED_CERTAINTY: 2}

    def add_edge(source, target, certainty, via, call):
        if (call, target) in counted:
            return
        counted.add((call, target))
        key = (source, target)
        if not isinstance(target, str) or not target.startswith("builtin:"):
            if g.nodes[target]["kind"] == M.UNRESOLVED:
                certainty = UNRESOLVED_CERTAINTY
        if certainty == "builtin":
            certainty = M.CERTAIN
        if certainty not in rank:
            certainty = UNRESOLVED_CERTAINTY
        current = edges.get(key)
        if current is None:
            edges[key] = {"certainty": certainty, "via": {via} if via else set(), "count": 1, "order": len(
                [k for k in edges if k[0] == source])}
        else:
            current["count"] += 1
            if rank[certainty] < rank[current["certainty"]]:
                current["certainty"] = certainty
            if via:
                current["via"].add(via)
        if not (isinstance(target, str) and target.startswith("builtin:")) and \
                g.nodes[target]["kind"] == M.UNRESOLVED and call not in warned:
            warned.add(call)
            warnings.append(_warn(f"呼び先 {g.nodes[target]['name']} を解決できない: {g.nodes[target].get('reason', '')}",
                                  "warn" if not g.nodes[target].get("stdlib") else "info", ix.location(call)))

    def expandable(node):
        return not isinstance(node, str) or not node.startswith("builtin:") and g.nodes[node]["kind"] in (M.FUNC, M.FILE)

    def expand(node):
        if isinstance(node, str) and node.startswith("builtin:"):
            return []
        if g.nodes[node]["kind"] not in (M.FUNC, M.FILE, M.TYPE):
            return []
        if g.nodes[node]["kind"] == M.TYPE:
            return []
        return _callees(ix, node)

    if symbol or line:
        center, notes = pick_scope(ix, symbol, line, (M.FUNC, M.FILE), "関数")
        warnings.extend(notes)
        levels[center] = 0
        order.append(center)
        frontier = [center]
        cut_down, cut_up = [], []
        for level in range(1, depth + 1):
            nxt = []
            for func in frontier:
                for target, certainty, via, call in expand(func):
                    if target not in levels:
                        levels[target] = level
                        order.append(target)
                        nxt.append(target)
                    add_edge(func, target, certainty, via, call)
            frontier = [f for f in nxt if expandable(f)]
        cut_down = [f for f in frontier if expand(f)]
        frontier = [center]
        for level in range(1, caller_depth + 1):
            nxt = []
            for func in frontier:
                for caller, certainty, via, call in _callers(ix, func):
                    if caller not in levels:
                        levels[caller] = -level
                        order.append(caller)
                        nxt.append(caller)
                    add_edge(caller, func, certainty, via, call)
            frontier = nxt
        cut_up = [f for f in frontier if _callers(ix, f)]
        cut = set(cut_down) | set(cut_up)
        if cut_down:
            warnings.append(_warn(f"呼び先の深さ {depth} で切った関数(この先の呼び先は図に無い): "
                                  + ", ".join(ix.name_of(f) for f in cut_down)))
        if cut_up:
            warnings.append(_warn(f"呼び元の深さ {caller_depth} で切った関数(この先の呼び元は図に無い): "
                                  + ", ".join(ix.name_of(f) for f in cut_up)))
        origin = _origin(ix, center)
        title = f"コールツリー: {ix.name_of(center)}"
    else:
        cut = set()
        for func in ix.scopes((M.FUNC,)):
            if g.nodes[func].get("is_lambda"):
                continue
            levels.setdefault(func, 0)
            order.append(func)
        for func in list(order):
            for target, certainty, via, call in expand(func):
                if target not in levels:
                    levels[target] = 1
                    order.append(target)
                add_edge(func, target, certainty, via, call)
        for func in order:
            if levels[func] == 1 and expandable(func) and expand(func):
                cut.add(func)
        if cut:
            warnings.append(_warn("ファイル外で定義された関数の呼び先は辿っていない: "
                                  + ", ".join(ix.name_of(f) for f in order if f in cut)))
        origin = {"file": ix.file or "", "line": 1, "symbol": "", "trigger": "command"}
        title = f"コールツリー: {ix.file or 'プロジェクト'}"
    boxes = [_box(ix, node, levels[node], cut=node in cut) for node in order]
    out_edges = []
    for (source, target), info in edges.items():
        candidate = info["certainty"] == M.CANDIDATE
        parts = [("via " + ",".join(sorted(info["via"]))) if candidate and info["via"] else ""]
        if info["count"] > 1:
            parts.append(f"×{info['count']}")
        out_edges.append(_edge(source, target, "call-indirect" if candidate else "call",
                               " ".join(p for p in parts if p), certainty=info["certainty"], weight=info["count"],
                               order=info["order"]))
    ghosts = [b["label"] for b in boxes if b["type"] == "ghost"]
    if ghosts:
        warnings.append(_warn("定義がプロジェクトに無い呼び先 (ghost): " + ", ".join(ghosts), "info"))
    if len(boxes) > SPLIT_THRESHOLD:
        warnings.insert(0, _warn(MSG_SPLIT.format(count=len(boxes))))
    return _view("calltree", title, origin, boxes, out_edges, warnings,
                 options={"depth": depth, "callerDepth": caller_depth})


# =============================================================================================
# flowchart
# =============================================================================================
def _child(ix, node, role):
    return next((v for r, _, v in ix.children[node] if r == role), None)


def _children(ix, node, role):
    return [v for r, _, v in ix.children[node] if r == role]


def _text(ix, node):
    return ix.g.nodes[node].get("text", "") if node is not None else ""


def _statement_label(ix, node):
    """A readable label of one cfg statement: the source spelling of its head."""
    g = ix.g
    original = ix.copy_of.get(node, node)
    data = g.nodes[original]
    kind = data["kind"]
    t = data.get("type")
    if kind == M.SEL:
        if t == "if":
            return ("elif " if data.get("is_elif") else "if ") + _short(_text(ix, _child(ix, original, "cond")))
        if t == "match":
            return "match " + _short(_text(ix, _child(ix, original, "subject")))
        if t == "case":
            pattern = _text(ix, _child(ix, original, "pattern"))
            guard = _child(ix, original, "guard")
            return "case " + _short(pattern) + (f" if {_short(_text(ix, guard), 30)}" if guard else "")
        if t == "except":
            exc = _child(ix, original, "cond")
            name = data.get("name")
            return ("except* " if data.get("star") else "except ") + _short(_text(ix, exc)) + (
                f" as {name}" if name else "")
        return {"try": "try", "else": "else", "finally": "finally"}.get(t, t)
    if kind == M.LOOP:
        if t == "while":
            return "while " + _short(_text(ix, _child(ix, original, "cond")))
        target = _text(ix, _child(ix, original, "target"))
        iterable = _text(ix, _child(ix, original, "iter"))
        return f"{t} {_short(target, 25)} in {_short(iterable, 35)}"
    if kind == P.WITH:
        if data.get("part") == "exit":
            return "with の終わり (__exit__)"
        items = ", ".join(_text(ix, v) for v in _children(ix, original, "item"))
        return ("async with " if data.get("is_async") else "with ") + _short(items)
    if kind == M.FUNC:
        prefix = "async def " if data.get("is_async") else "def "
        return prefix + data.get("name", "") + "(…)" if not data.get("is_lambda") else "lambda"
    if kind == M.TYPE:
        return ("class " if data.get("category") == "class" else "type ") + data.get("name", "")
    return _short(data.get("text", ""))


def _is_io(ix, calls):
    return any((ix.g.nodes[c].get("callee_name") or "") in IO_CALLS for c in calls)


def _statement_calls(ix, node):
    original = ix.copy_of.get(node, node)
    g = ix.g
    out = []
    stack = [original]
    head_roles = {"cond", "subject", "pattern", "guard", "item", "target", "iter", "value", "lhs", "rhs", "operand",
                  "callee", "arg", "base", "index", "message", "cause", "decorator", "default", "keyword",
                  "annotation", "returns", "lower", "upper", "step", "generator", "format", "case"}
    while stack:
        item = stack.pop()
        data = g.nodes[item]
        if data["kind"] == M.CALL:
            out.append(item)
        for role, _, child in ix.children[item]:
            if role in ("body", "then", "else", "handler", "finally", "symbol", "entry", "exit", "param",
                        "type_params"):
                continue
            if item != original and g.nodes[child]["kind"] in (M.FUNC,) and role == "body":
                continue
            if role in head_roles or role not in ("body",):
                stack.append(child)
    return sorted(out, key=ix.position)


def _comprehensions(ix, node):
    original = ix.copy_of.get(node, node)
    out = []
    stack = [original]
    while stack:
        item = stack.pop()
        data = ix.g.nodes[item]
        if data["kind"] == M.OPE and data.get("type") == "Comprehension":
            out.append(item)
        for role, _, child in ix.children[item]:
            if role not in ("body", "then", "else", "handler", "finally", "symbol"):
                stack.append(child)
    return out


EDGE_MAP = {M.TRUE: ("true", "真"), M.FALSE: ("false", "偽"), M.LOOP_BACK: ("loop-back", ""),
            M.CONTINUE: ("loop-back", "continue"), M.BREAK: ("flow", "break"), M.RETURN: ("flow", "return"),
            M.CASE: ("flow", "case"), P.ELSE: ("flow", "else"), P.FINALLY: ("flow", "finally"),
            P.EXCEPT: ("exception", "例外"), P.RAISE: ("exception", "例外"), P.SUPPRESS: ("suppress", "握りつぶし")}


def _shown(ix, data, target, show_implicit):
    """A cfg edge of the flowchart: an implicit exception (no raise statement) is drawn only into an except
    clause, unless ``show_implicit`` (python-property-graph-spec.md §17.7)."""
    if not data.get("implicit") or show_implicit:
        return True
    tdata = ix.g.nodes[target]
    return tdata["kind"] == M.SEL and tdata.get("type") == "except"


def _flowchart(ix, symbol, line=None, show_implicit=False, **_):
    g = ix.g
    scope, warnings = pick_scope(ix, symbol or ("<module>" if not line else None), line, SCOPE_KINDS, "スコープ")
    entry = next((v for role, _, v in ix.children[scope] if role == "entry"), None)
    exit_ = next((v for role, _, v in ix.children[scope] if role == "exit"), None)
    if entry is None or exit_ is None:
        raise ViewError(f"{ix.name_of(scope)} の cfg(入口・出口)がグラフに無い")
    raise_exit = next((v for role, _, v in ix.children[scope] if role == "raise"), None)
    seen = [entry]
    members = {entry}
    stack = [entry]
    while stack:
        node = stack.pop()
        for target, data in ix.out.get((node, M.CFG), []):
            if target not in members and _shown(ix, data, target, show_implicit):
                members.add(target)
                seen.append(target)
                stack.append(target)
    owner = ix.owner
    unreachable = set()
    for node in ix.region(scope):
        if node in members or owner.get(node) != scope:
            continue
        if g.nodes[node].get("reachable") is False:
            # code CPython removes: drawn faded, marked 到達しない
            members.add(node)
            unreachable.add(node)
            warnings.append(_warn(f"到達しない文: {_statement_label(ix, node)}", "info", ix.location(node)))
        elif ix.out.get((node, M.CFG)) and not g.nodes[node].get("no_code"):
            # a handler nothing raises into (CPython keeps it): drawn with its way out
            members.add(node)
            seen.append(node)
    statements = sorted(members, key=lambda n: (n != entry, n in (exit_, raise_exit),
                                                ix.position(ix.copy_of.get(n, n)), n))
    flow = []
    for u in statements:
        for v, data in ix.out.get((u, M.CFG), []):
            if v in members and _shown(ix, data, v, show_implicit):
                edge_type, label = EDGE_MAP.get(data["branch"], ("flow", ""))
                if data.get("exc") and edge_type not in ("exception",):
                    edge_type, label = "exception", "例外"
                flow.append([u, v, edge_type, label])
    # the docstring is the box's second tier, not a statement
    sdata0 = g.nodes[scope]
    if sdata0.get("doc"):
        first = next((v for role, _, v in ix.children[scope] if role == "body"), None)
        while first is not None and g.nodes[first]["kind"] == M.BLOCK:
            first = next((v for _, _, v in ix.children[first]), None)
        if first is not None and first in members and first not in (entry, exit_) and                 g.nodes[first].get("text", "").lstrip("rRbBuUfF").startswith(("'", '"')):
            ins = [e for e in flow if e[1] == first]
            outs = [e for e in flow if e[0] == first and e[2] != "exception"]
            flow = [e for e in flow if first not in (e[0], e[1])]
            flow.extend([u, v, t, lbl] for u, _, t, lbl in ins for _, v, _, _ in outs)
            statements.remove(first)
    # break / continue boxes become edge labels (as in the C flowchart)
    for node in list(statements):
        data = g.nodes[node]
        if data["kind"] == M.JUMP and data.get("type") in ("break", "continue"):
            ins = [e for e in flow if e[1] == node]
            outs = [e for e in flow if e[0] == node and e[2] != "exception"]
            if not outs:
                continue
            flow = [e for e in flow if node not in (e[0], e[1])]
            for u, _, in_type, in_label in ins:
                for _, v, out_type, out_label in outs:
                    edge_type = in_type if in_type not in ("flow", "exception") else out_type
                    label = " / ".join(x for x in (in_label, data["type"]) if x)
                    flow.append([u, v, edge_type, label])
            statements.remove(node)
    merged = {}
    for u, v, edge_type, label in flow:
        labels = merged.setdefault((u, v, edge_type), [])
        if label and label not in labels:
            labels.append(label)
    out_edges = [_edge(u, v, t, ", ".join(labels)) for (u, v, t), labels in merged.items()]
    sdata = g.nodes[scope]
    out_nodes = []
    for node in statements:
        data = g.nodes[node]
        kind = data["kind"]
        extra = {}
        if node == entry:
            out_nodes.append(_node(ix, node, ix.name_of(scope), "start", node,
                                   detail=_first_line(sdata.get("doc")),
                                   metrics={"complexity": sdata.get("complexity") or 0}))
            continue
        if node == exit_:
            out_nodes.append(_node(ix, node, "終了", "end", node))
            continue
        if node == raise_exit:
            out_nodes.append(_node(ix, node, "例外で終了", "end", node))
            continue
        t = data.get("type")
        calls = _statement_calls(ix, node)
        if kind == M.SEL and t in ("if", "match", "case", "except"):
            node_type = "decision"
            extra["branch"] = t
        elif kind == M.SEL and t in ("else", "finally"):
            node_type = "merge"
        elif kind == M.LOOP:
            node_type = "loop-start"
            extra["loop"] = t
        elif kind == M.JUMP and t in ("return", "raise"):
            node_type = "return"
        elif calls and _is_io(ix, calls):
            node_type = "io"
        elif calls:
            node_type = "function"
        else:
            node_type = "process"
        if calls:
            extra["callees"] = [g.nodes[c].get("callee") or "" for c in calls]
            first = next((t2 for c in calls for t2, e in ix.out.get((c, M.CALL_LAYER), [])
                          if g.nodes[t2]["kind"] == M.FUNC), None)
            if first is not None:
                extra["drillTo"] = {"kind": "calltree", "file": g.nodes[first]["file"],
                                    "symbol": g.nodes[first]["qualname"], "line": g.nodes[first]["line"]}
        detail = ""
        comps = _comprehensions(ix, node)
        if comps:
            parts = []
            for comp in comps:
                loops = [_text(ix, _child(ix, loop, "target")) + " in " + _text(ix, _child(ix, loop, "iter"))
                         for loop in _children(ix, comp, "generator")]
                parts.append(f"{g.nodes[comp]['name']}: for " + "; for ".join(_short(l, 40) for l in loops))
            detail = " / ".join(parts)
        if ix.copy_of.get(node):
            how = data.get("how") or data.get("copy_reason")
            what = "with の __exit__" if kind == P.WITH else "finally の写し"
            detail = " ".join(x for x in (detail, f"({what}: {how} の経路)") if x)
        if node in unreachable:
            node_type = "ghost"
            detail = " ".join(x for x in (detail, "到達しない") if x)
        metrics = {"calls": len(calls)} if calls else {}
        out_nodes.append(_node(ix, node, _statement_label(ix, node), node_type, node, detail=detail,
                               metrics=metrics, **extra))
    origin = _origin(ix, scope)
    return _view("flowchart", f"フローチャート: {ix.name_of(scope)}", origin, out_nodes, out_edges, warnings)


# =============================================================================================
# dfd
# =============================================================================================
def _statement_of(ix, node):
    """The cfg statement holding ``node`` (an ast walk upwards)."""
    g = ix.g
    current = node
    while current is not None:
        if ix.out.get((current, M.CFG)) or ix.into.get((current, M.CFG)):
            return current
        data = g.nodes[current]
        if data["kind"] in (M.FUNC, M.TYPE, M.FILE) and current != node:
            return current
        current = ix.parent.get(current)
    return node


def _dfd_target(ix, symbol, scope=None, line=None):
    g = ix.g
    if not symbol:
        raise ViewError("DFD の対象(変数名、または Class.attr)を指定すること")
    variables = []
    owner_name, _, attr = symbol.rpartition(".")
    for node, data in g.nodes(data=True):
        if data["kind"] != M.VAR or data.get("binding") is None and data.get("role") != "attr":
            continue
        if ix.file and not _same_file(data["file"], ix.file):
            continue
        if data.get("role") == "attr":
            if owner_name and data["name"] == attr and data.get("scope", "").split("#")[0] == owner_name:
                variables.append(node)
            continue
        if data["name"] != symbol or data.get("comprehension"):
            continue
        if data.get("role") in ("free",) or data.get("binding") in (P.SCOPE_GLOBAL_IMPLICIT, P.SCOPE_GLOBAL_EXPLICIT) \
                and data.get("scope") != "<module>#1":
            continue
        variables.append(node)
    if scope:
        scoped = [v for v in variables if g.nodes[v].get("scope", "").split("#")[0] == scope or
                  g.nodes[v].get("scope") == scope]
        if not scoped:
            raise ViewError(f"{scope} に変数 {symbol} が無い")
        variables = scoped
    elif line:
        inside = []
        for v in variables:
            owner = _scope_node_of_key(ix, g.nodes[v])
            if owner is not None and g.nodes[owner]["line"] <= line <= g.nodes[owner].get("end_line", 0):
                inside.append(v)
        variables = inside or variables
    rank = {"global": 0, "import": 0, "attr": 1, "classvar": 1, "param": 2, "cell": 3, "local": 3}
    variables.sort(key=lambda v: (rank.get(g.nodes[v].get("role"), 4), g.nodes[v]["file"], g.nodes[v]["line"]))
    if not variables:
        raise ViewError(f"変数 {symbol} がグラフに無い")
    return variables[0], variables[1:]


def _scope_node_of_key(ix, data):
    key = data.get("scope")
    for node, sdata in ix.g.nodes(data=True):
        if sdata.get("scope_key") == key and sdata["file"] == data["file"] and not sdata.get("copy_of"):
            return node
    return None


def _dfd(ix, symbol, scope=None, line=None, **_):
    g = ix.g
    target, others = _dfd_target(ix, symbol, scope, line)
    tdata = g.nodes[target]
    role = tdata.get("role")
    warnings = []
    if others:
        listed = ", ".join(f"{g.nodes[o]['name']}({g.nodes[o].get('scope')}:{g.nodes[o]['line']})" for o in others[:8])
        warnings.append(_warn(f"同名の変数が他にもある(scope で選ぶ): {listed}", "info"))
    if role == "attr":
        store_label = f"{tdata.get('scope', '').split('#')[0]}.{tdata['name']}"
        store_detail = "インスタンス変数"
    else:
        store_label = tdata["name"]
        where = tdata.get("scope", "").split("#")[0]
        store_detail = {"global": "大域 (モジュール)", "import": "import した名前", "classvar": f"クラス変数 ({where})",
                        "param": f"引数 ({where})", "cell": f"局所 ({where}、内側の関数が使う)",
                        "local": f"局所 ({where})"}.get(role, role or "")
    out_nodes = {target: _node(ix, target, store_label, "store", target, detail=store_detail)}
    out_edges = {}
    process_of = {}

    def process(stmt):
        if stmt not in out_nodes:
            owner = ix.owner.get(stmt)
            detail = ix.name_of(owner) if owner is not None else ""
            out_nodes[stmt] = _node(ix, stmt, _statement_label(ix, stmt), "process", stmt, detail=detail)
        return stmt

    def add(source, dest, edge_type, label=""):
        key = (source, dest, edge_type)
        if key not in out_edges:
            out_edges[key] = _edge(source, dest, edge_type, label)
        elif label and label not in out_edges[key]["label"].split(", "):
            out_edges[key]["label"] = ", ".join(x for x in (out_edges[key]["label"], label) if x)

    # every Var that stands for this one: the target, function-level Vars that are this global / this cell
    aliases = {target}
    for source, data in ix.into.get((target, M.REF), []):
        if g.nodes[source]["kind"] == M.VAR and data.get("access") in ("global", "closure"):
            aliases.add(source)
    uses = []
    for alias in aliases:
        for use, data in ix.into.get((alias, M.REF), []):
            if g.nodes[use]["kind"] in (M.USE, M.OPE):
                uses.append((use, data.get("access", "read")))
    uses.sort(key=lambda item: ix.position(item[0]))
    for use, access in uses:
        stmt = _statement_of(ix, use)
        key = process(stmt)
        process_of[use] = key
        if access in ("write", "readwrite", "del", "annotate"):
            add(key, target, "data-write", {"del": "del", "annotate": "注釈"}.get(access, ""))
        if access in ("read", "readwrite", "call"):
            add(target, key, "data-read", "呼び出し" if access == "call" else "")
        if g.nodes[use].get("partial"):
            add(key, target, "data-write", "要素・属性の書き込み")
    for binding in tdata.get("bindings") or ():
        if binding["kind"] in ("def", "class", "import"):
            pass
    if role in ("local", "param", "cell"):
        self_loops = 0
        for use, _ in uses:
            for dest, data in ix.out.get((use, M.DFG), []):
                if dest in process_of and process_of[dest] != process_of[use]:
                    add(process_of[use], process_of[dest], "flow", "定義→使用")
                elif dest in process_of:
                    self_loops += 1
        for dest, data in ix.out.get((target, M.DFG), []):        # parameters: defined at the entry
            if dest in process_of:
                add(target, process_of[dest], "flow", "引数→使用")
        for site in [n for n, d in g.nodes(data=True) if False]:
            pass
        if self_loops:
            warnings.append(_warn(f"同じ文の中の定義→使用(ループの次の回){self_loops} 件は線を省いた", "info"))
    if role in ("global", "import", "attr", "classvar"):
        scopes = sorted({ix.name_of(ix.owner[u]) for u, _ in uses if ix.owner.get(u) is not None})
        if scopes:
            warnings.append(_warn("読み書きするスコープ: " + ", ".join(scopes), "info"))
    origin = {"file": tdata["file"], "line": tdata["line"], "symbol": store_label, "trigger": "command"}
    return _view("dfd", f"DFD: {store_label}", origin, list(out_nodes.values()), list(out_edges.values()), warnings)


# =============================================================================================
# classgraph
# =============================================================================================
def _method_kind(data):
    decorators = data.get("decorators") or []
    kinds = []
    for deco in decorators:
        name = deco.strip().split("(", 1)[0]
        if name in ("staticmethod", "classmethod", "property", "abc.abstractmethod", "abstractmethod",
                    "functools.cached_property", "cached_property"):
            kinds.append(name.rsplit(".", 1)[-1])
        elif name.endswith((".setter", ".getter", ".deleter")):
            kinds.append("property " + name.rsplit(".", 1)[-1])
    if data.get("is_async"):
        kinds.append("async")
    return kinds


def _classgraph(ix, symbol=None, max_depth=3, **_):
    g = ix.g
    warnings = []
    classes = ix.scopes((M.TYPE,))
    if symbol:
        center, notes = pick_scope(ix, symbol, None, (M.TYPE,), "クラス")
        warnings.extend(notes)
        chosen = [center]
        # ancestors (bases) up to max_depth, then the direct subclasses
        frontier = [center]
        for _ in range(max(0, int(max_depth))):
            nxt = []
            for cls in frontier:
                for base, data in ix.out.get((cls, M.TYPE_LAYER), []):
                    if data.get("relation") == P.INHERITS and base not in chosen and g.nodes[base]["kind"] == M.TYPE:
                        chosen.append(base)
                        nxt.append(base)
            frontier = nxt
        for sub, data in ix.into.get((center, M.TYPE_LAYER), []):
            if data.get("relation") == P.INHERITS and sub not in chosen:
                chosen.append(sub)
        expanded = {center}
        if frontier and any(d.get("relation") == P.INHERITS for f in frontier for _, d in ix.out.get((f, M.TYPE_LAYER), [])):
            warnings.append(_warn(f"基底クラスを {max_depth} 段で切った: " + ", ".join(ix.name_of(f) for f in frontier)))
        origin = _origin(ix, center)
        title = f"クラス図: {ix.name_of(center)}"
    else:
        if not classes:
            raise ViewError("クラスが無い")
        chosen = classes
        expanded = set(classes)
        origin = {"file": ix.file or "", "line": 1, "symbol": "", "trigger": "command"}
        title = f"クラス図: {ix.file or 'プロジェクト'}"
    out_nodes = {}
    out_edges = []
    for cls in chosen:
        data = g.nodes[cls]
        details = []
        if data.get("decorators"):
            details.append("@" + ", @".join(data["decorators"]))
        if data.get("doc"):
            details.append(_first_line(data["doc"]))
        if data.get("keywords"):
            details.append(", ".join(data["keywords"]))
        out_nodes[cls] = _node(ix, cls, f"class {data['qualname']}", "process", cls, detail=" / ".join(details),
                               cut=cls not in expanded, category="class")
    for cls in chosen:
        data = g.nodes[cls]
        bases = sorted([(d.get("index", 0), b) for b, d in ix.out.get((cls, M.TYPE_LAYER), [])
                        if d.get("relation") == P.INHERITS], key=lambda x: x[0])
        texts = data.get("bases") or []
        for index, base in bases:
            bdata = g.nodes[base]
            if bdata["kind"] != M.TYPE:
                if base not in out_nodes:
                    out_nodes[base] = _node(ix, base, bdata["name"], "ghost", base, detail=bdata.get("reason", ""),
                                            reason=bdata.get("reason", ""))
            elif base not in out_nodes:
                out_nodes[base] = _node(ix, base, f"class {bdata['qualname']}", "process", base, cut=True,
                                        category="class")
            out_edges.append(_edge(cls, base, "flow", "継承"))
        known = {i for i, _ in bases}
        for index, text in enumerate(texts):
            if index not in known and text.split("[", 1)[0] not in ("object",):
                ghost = f"{cls}#base{index}"
                out_nodes[ghost] = {"id": ghost, "label": text, "detail": "", "type": "ghost", "variants": [],
                                    "change": "same", "metrics": {}, "reason": "基底クラスを解決できない"}
                out_edges.append(_edge(cls, ghost, "flow", "継承"))
        if cls not in expanded:
            continue
        body = next((v for role, _, v in ix.children[cls] if role == "body"), None)
        methods = []
        if body is not None:
            methods = [v for _, _, v in ix.children[body] if g.nodes[v]["kind"] == M.FUNC]
            # methods inside if / try blocks of the class body
            for stmt in [v for _, _, v in ix.children[body] if g.nodes[v]["kind"] != M.FUNC]:
                methods.extend(m for m in ix.region(stmt) if g.nodes[m]["kind"] == M.FUNC
                               and ix.owner.get(m) == cls and not g.nodes[m].get("is_lambda"))
        for method in sorted(set(methods), key=ix.position):
            mdata = g.nodes[method]
            kinds = _method_kind(mdata)
            out_nodes[method] = _node(ix, method, f"{mdata['name']}()", "function", method,
                                      detail=", ".join(kinds + ([_first_line(mdata.get('doc'))] if mdata.get("doc") else [])),
                                      member="method", method_kind=kinds)
            out_edges.append(_edge(cls, method, "flow", "メソッド"))
        method_names = {g.nodes[m]["name"] for m in methods}
        for var, _ in ix.out.get((cls, M.AST), []) if False else []:
            pass
        for role, _, var in ix.children[cls]:
            vdata = g.nodes[var]
            if role != "symbol" or vdata.get("role") != "classvar" or vdata["name"] in method_names:
                continue
            if not any(b["kind"] in ("assign", "walrus") for b in vdata.get("bindings") or ()) and not \
                    vdata.get("annotation") and "annot" not in (vdata.get("flags") or ""):
                continue
            out_nodes[var] = _node(ix, var, vdata["name"], "store", var, detail="クラス変数", member="classvar")
            out_edges.append(_edge(cls, var, "data-write", "クラス変数"))
        for node, vdata in g.nodes(data=True):
            if vdata["kind"] != M.VAR or vdata.get("role") != "attr" or vdata.get("scope") != data.get("scope_key") \
                    or vdata["file"] != data["file"]:
                continue
            writers = sorted({ix.name_of(ix.owner[u]).rsplit(".", 1)[-1] for u, e in ix.into.get((node, M.REF), [])
                              if e.get("access") == "write" and ix.owner.get(u) is not None})
            out_nodes[node] = _node(ix, node, f"self.{vdata['name']}", "store", node,
                                    detail="インスタンス変数" + (f"(代入: {', '.join(writers)})" if writers else ""),
                                    member="attr", assigned_in=writers)
            out_edges.append(_edge(cls, node, "data-write", "インスタンス変数"))
    if len(out_nodes) > SPLIT_THRESHOLD:
        warnings.insert(0, _warn(MSG_SPLIT.format(count=len(out_nodes)).replace("04_call_tree §2.2 の", "")))
    return _view("classgraph", title, origin, list(out_nodes.values()), out_edges, warnings)


# =============================================================================================
# entry point
# =============================================================================================
_BUILDERS = {"calltree": _calltree, "flowchart": _flowchart, "dfd": _dfd, "classgraph": _classgraph}


def build_py_view(graph, kind, symbol=None, file=None, baseline=None, **options):
    """The common figure shape of one ``kind`` for a Python graph (a module or a project)."""
    if kind == "structgraph":
        raise ViewError("structgraph は C 専用。Python のクラスの図は classgraph")
    if kind not in _BUILDERS:
        raise ViewError(f"未対応の図の種類: {kind}(Python で使えるもの: {', '.join(KINDS)})")
    options = {k: v for k, v in options.items() if v is not None and k not in ("labels", "variants")}
    paused = gc.isenabled()
    gc.disable()
    try:
        view = _BUILDERS[kind](_Index(graph, file), symbol, **options)
        if baseline is not None:
            try:
                old = _BUILDERS[kind](_Index(baseline, file), symbol, **options)
            except ViewError as error:
                old = _view(kind, view["title"], view["origin"], [], [],
                            [_warn(f"変更前の図を作れない: {error}", "info")])
            view = diff_views(_normalise_ids(old), _normalise_ids(view))
        return view
    finally:
        if paused:
            gc.enable()


def _normalise_ids(view):
    """Diffs pair nodes by label / type: node ids of two graphs need not agree."""
    return view
