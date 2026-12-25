"""C property graph → the common figure shape (docs/specs/c-property-graph-spec.md §8).

``build_view(graph, kind, symbol=None, file=None, **options)`` returns a JSON-able dict in the
Tri-View data model (schemaVersion 1.0): ``nodes`` / ``edges`` / ``warnings`` plus ``origin`` and
``title``.  Everything shown is read from the graph (no AST, no source text): labels are the node
``text`` attributes, the Japanese name of a function is the first line of ``Func.doc``.

Kinds: ``flowchart`` (cfg layer of one function), ``calltree`` (call layer around one function),
``dfd`` (ref/dfg layers of one variable or function) and ``structgraph`` (type layer).

The practice rules of §8.1 (generate-change-design-doc guidelines 03/04/12) are applied here:
call tree depth 2/2, the 20-node warning, two-tier boxes (``label`` = name, ``detail`` = Japanese
name), ``cut`` + warning whenever something is left out, the diff marks (``diff_views`` /
``baseline=``) and the "no figure needed" warning of 12_flowchart §5.
"""
from __future__ import annotations

from collections import defaultdict
import difflib
import gc
import weakref

from . import model as M
from .walk import is_reference

SCHEMA_VERSION = "1.0"
KINDS = ("calltree", "flowchart", "dfd", "structgraph")
TITLES = {"calltree": "コールツリー", "flowchart": "フローチャート", "dfd": "DFD", "structgraph": "構造体関連図"}

# 04_call_tree §2.2: 20 nodes is the readability warning value.
SPLIT_THRESHOLD = 20
MSG_SPLIT = ("ノード数 {count} が 20 を超えた(04_call_tree §2.2 の可読性の警告値)。"
             "判読できなければ深さを下げるか、変更因果ごとに図を分割すること")
MSG_NO_FIGURE = ("図不要の条件を満たす(12_flowchart §2.2・§5: 条件分岐の追加/削除なし・関数呼び出しの追加/削除/"
                 "順序変更なし・for/while/do-while の変化なし。主変更が初期値変更/LSB変更/変数名置換であること、"
                 "状態遷移・割込み入出口・ビット操作に伴う経路の増減が無いことは人が確かめる)")

# Calls to these make a statement an ``io`` box in the flowchart.
IO_FUNCTIONS = frozenset({
    "printf", "fprintf", "vprintf", "vfprintf", "puts", "fputs", "putchar", "putc", "fputc", "perror",
    "scanf", "fscanf", "vscanf", "vfscanf", "getchar", "getc", "fgetc", "fgets", "gets", "ungetc",
    "fread", "fwrite", "fopen", "freopen", "fclose", "fflush", "fseek", "ftell", "rewind",
    "read", "write", "open", "close",
})

BRANCH_LABEL = {M.TRUE: "真", M.FALSE: "偽"}

# call-edge certainty of a call whose callee could not be resolved (c_builder writes it once the
# builder distinguishes it from ``direct``; older graphs use ``direct`` towards an Unresolved node).
UNRESOLVED_CERTAINTY = "unresolved"


class ViewError(ValueError):
    """The requested figure cannot be built (unknown kind, symbol not in the graph …)."""


# ----------------------------------------------------------------------------- index
class _Shared:
    """Lookups over one graph, built lazily and kept while the graph is unchanged.

    Nothing here walks the whole graph per figure: edges are read from the graph's adjacency when a
    node is asked about, a function body is walked once when first needed, and the by-name tables
    (functions, variables, types, files) are one node scan each, on first use.  The object is kept
    per graph (weak reference) and rebuilt when the node count changes (``len`` is O(1); networkx counts
    edges by walking every node, 0.2 s on sqlite3.c).  After changing only edges of a graph that was
    already drawn, call ``forget(g)``.
    """

    def __init__(self, g):
        self.g = g
        self.signature = len(g)
        self._out, self._in = {}, {}
        self._children, self._parent, self._cfg = {}, {}, {}
        self._body, self._body_set, self._position, self._owner = {}, {}, {}, {}
        self._calls, self._call_set = {}, {}
        self._funcs = self._vars = self._types = self._files = None

    # -- adjacency, per node and layer ---------------------------------------------------------
    def out(self, node, layer):
        cached = self._out.get((node, layer))
        if cached is None:
            cached = [(v, d) for v, keyed in self.g._succ.get(node, {}).items() for d in keyed.values()
                      if d["layer"] == layer]
            self._out[(node, layer)] = cached
        return cached

    def into(self, node, layer):
        cached = self._in.get((node, layer))
        if cached is None:
            cached = [(u, d) for u, keyed in self.g._pred.get(node, {}).items() for d in keyed.values()
                      if d["layer"] == layer]
            self._in[(node, layer)] = cached
        return cached

    def ast_children(self, node):
        cached = self._children.get(node)
        if cached is None:
            cached = [(d.get("index", 0), k, v, d) for k, (v, d) in enumerate(self.out(node, M.AST))
                      if not is_reference(d)]
            cached.sort(key=lambda item: (item[0], item[1]))
            self._children[node] = cached
        return cached

    def parent(self, node):
        if node not in self._parent:
            found = self.into(node, M.AST)       # (the holder; failing that, a block that only declares it)
            held = [u for u, d in found if not is_reference(d)] or [u for u, _ in found]
            self._parent[node] = held[0] if held else None
        return self._parent[node]

    def is_cfg(self, node):
        cached = self._cfg.get(node)
        if cached is None:
            cached = bool(self.out(node, M.CFG) or self.into(node, M.CFG))
            self._cfg[node] = cached
        return cached

    # -- functions -----------------------------------------------------------------------------
    def body(self, func):
        """Preorder of the ast below one function definition (not into nested Func/Type, not type roles)."""
        cached = self._body.get(func)
        if cached is None:
            nodes = self.g.nodes
            cached, seen, stack = [], set(), [func]
            while stack:
                node = stack.pop()
                if node in seen:
                    continue
                seen.add(node)
                cached.append(node)
                stack.extend(child for _, _, child, data in reversed(self.ast_children(node))
                             if data.get("role") != "type" and child not in seen
                             and nodes[child]["kind"] not in (M.FUNC, M.TYPE))
            cached = cached[1:]                    # the Func itself is not part of its body
            self._body[func] = cached
            self._body_set[func] = set(cached)
            for position, node in enumerate(cached):
                self._position.setdefault(node, position)
        return cached

    def owner(self, node):
        """The function definition whose body holds ``node``, or None (file scope, types …)."""
        if node in self._owner:
            return self._owner[node]
        nodes = self.g.nodes
        found, current = None, node
        while True:
            up = self.parent(current)
            if up is None:
                break
            data = nodes[up]
            if data["kind"] == M.FUNC:
                if data.get("is_definition"):
                    self.body(up)
                    found = up if node in self._body_set[up] else None
                break
            current = up
        self._owner[node] = found
        return found

    def position(self, node):
        owner = self.owner(node)
        return self._position.get(node, 0) if owner is not None else 0

    def calls_in(self, func):
        """The Calls the definition holds, in preorder.  Unlike ``body`` (the boxes of a figure) this goes into the
        types declared inside it: ``enum { N = sizeof(f()) };`` is a call written in the function (spec §12.7)."""
        cached = self._calls.get(func)
        if cached is None:
            nodes = self.g.nodes
            cached, seen, stack = [], set(), [func]
            while stack:
                node = stack.pop()
                if node in seen:
                    continue
                seen.add(node)
                if nodes[node]["kind"] == M.CALL:
                    cached.append(node)
                stack.extend(child for _, _, child, _ in reversed(self.ast_children(node))
                             if child not in seen and nodes[child]["kind"] != M.FUNC)
            self._calls[func] = cached
            self._call_set[func] = {call: position for position, call in enumerate(cached)}
        return cached

    def caller(self, call):
        """(the function definition whose ``calls_in`` has ``call``, the call's position there), or None."""
        nodes, current = self.g.nodes, call
        while (current := self.parent(current)) is not None:
            if nodes[current]["kind"] == M.FUNC:
                if nodes[current].get("is_definition"):
                    self.calls_in(current)
                    position = self._call_set[current].get(call)
                    return None if position is None else (current, position)
                return None
        return None

    # -- by-name tables (one node scan each) ---------------------------------------------------
    def _scan(self):
        funcs, variables, types, files = defaultdict(list), defaultdict(list), [], {}
        for node, data in self.g.nodes(data=True):
            kind = data["kind"]
            if kind == M.FUNC:
                funcs[data["name"]].append(node)
            elif kind == M.VAR:
                variables[data.get("name")].append(node)
            elif kind == M.TYPE:
                types.append(node)
            elif kind == M.FILE:
                files.setdefault(data["file"], node)
        self._funcs, self._vars, self._types, self._files = funcs, variables, types, files

    @property
    def funcs(self):
        if self._funcs is None:
            self._scan()
        return self._funcs

    @property
    def variables(self):
        if self._vars is None:
            self._scan()
        return self._vars

    @property
    def types(self):
        if self._types is None:
            self._scan()
        return self._types

    @property
    def files(self):
        if self._files is None:
            self._scan()
        return self._files


_SHARED = weakref.WeakKeyDictionary()


def _shared(g):
    found = _SHARED.get(g)
    if found is None or found.signature != len(g):
        found = _SHARED[g] = _Shared(g)
    return found


def forget(g):
    """Drop the lookups kept for ``g`` (needed only after adding or removing edges of a drawn graph)."""
    _SHARED.pop(g, None)


class _Index:
    """One figure's view of a graph: the shared lookups plus the file and label mode of the request."""

    def __init__(self, g, file=None):
        self.g = g
        self.root = g.graph.get("root")
        self.s = _shared(g)
        self.funcs = self.s.funcs
        main = g.graph.get("main_file")
        self.file = self._rel(file) if file else (self._rel(main) if main else None)
        self.labels = "source"

    # adjacency by layer, as the builders use them
    def call_edges_of(self, call):
        return self.s.out(call, M.CALL_LAYER)

    def calls_to_of(self, target):
        return self.s.into(target, M.CALL_LAYER)

    def refs_to_of(self, target):
        return [(u, d.get("access")) for u, d in self.s.into(target, M.REF)]

    def ref_of(self, use):
        found = self.s.out(use, M.REF)
        return found[-1][0] if found else None

    def type_out(self, node):
        return self.s.out(node, M.TYPE_LAYER)

    def dfg_out(self, node):
        return self.s.out(node, M.DFG)

    def is_cfg(self, node):
        return self.s.is_cfg(node)

    def owner(self, node):
        return self.s.owner(node)

    def position(self, node):
        return self.s.position(node)

    def body(self, func):
        return self.s.body(func)

    def _rel(self, file):
        return M.id_path(str(file), self.root) if file else file

    def location(self, node):
        data = self.g.nodes[node]
        # No endLine: Tri-View reads Location.endLine as the box's own lines (traceLines), and the
        # graph's end_line of an if/loop is the end of the whole statement (measured: 2 itests broke).
        return {"file": self._rel(data["file"]), "line": data["line"]}

    def children(self, node, role=None):
        return [child for _, _, child, data in self.s.ast_children(node) if role is None or data.get("role") == role]

    def child(self, node, role):
        found = self.children(node, role)
        return found[0] if found else None

    def subtree(self, node, stop=None):
        """Preorder over the ast layer below ``node``; does not descend into nodes where ``stop(n)`` holds."""
        out, stack = [], [node]
        while stack:
            current = stack.pop()
            out.append(current)
            stack.extend(child for child in reversed(self.children(current))
                         if not (stop and stop(child)) and self.g.nodes[child]["kind"] not in (M.FUNC, M.TYPE))
        return out

    def statement_of(self, node):
        """The cfg statement containing ``node`` (or the file-scope declaration for an initializer)."""
        nodes = self.g.nodes
        current = node
        while not self.s.is_cfg(current):
            up = self.s.parent(current)
            if up is None or nodes[up]["kind"] in (M.FILE, M.FUNC, M.TYPE):
                return current
            current = up
        return current

    def func(self, name, file=None, definition_only=True):
        """The Func node of ``name``: the definition, preferring the given file."""
        found = self.funcs.get(name) or []
        nodes = self.g.nodes
        # the definition in the given file first; otherwise the external-linkage one before statics
        ranked = sorted(found, key=lambda f: (not nodes[f].get("is_definition"),
                                              self._rel(nodes[f]["file"]) != (file or self.file),
                                              nodes[f].get("storage") == "static", f))
        if not ranked:
            return None
        if definition_only and not nodes[ranked[0]].get("is_definition"):
            return None
        return ranked[0]

    def defined_funcs(self, file=None):
        """Functions defined in ``file`` (default: the main file), in source order."""
        nodes = self.g.nodes
        want = file or self.file
        found = [f for fl in self.funcs.values() for f in fl
                 if nodes[f].get("is_definition") and self._rel(nodes[f]["file"]) == want]
        return sorted(found, key=lambda f: (nodes[f]["line"], f))

    def entry_exit(self, func):
        data = self.g.nodes[func]
        base = f"{self._rel(data['file'])}::{data['name']}"
        found = []
        for kind, suffix in ((M.ENTRY, "#entry"), (M.EXIT, "#exit")):
            node = base + suffix
            if node not in self.g:
                tu = func.rsplit("@", 1)[1] if "@" in func else None
                node = f"{node}@{tu}" if tu else None
            if node is None or node not in self.g or self.g.nodes[node]["kind"] != kind:
                candidates = [n for n, d in self.g.nodes(data=True) if d["kind"] == kind and d["file"] == data["file"]
                              and d["line"] == (data["line"] if kind == M.ENTRY else data["end_line"])]   # rare
                node = candidates[0] if candidates else None
            found.append(node)
        return found

    def calls_in(self, func):
        """Call nodes of one function body, in source (preorder) order."""
        return self.s.calls_in(func)

    def caller(self, call):
        return self.s.caller(call)


def _first_line(text):
    return (text or "").strip().split("\n", 1)[0].strip()


def _strip_semicolon(text):
    text = (text or "").strip()
    return text[:-1].rstrip() if text.endswith(";") else text


def _node(ix, node_id, label, node_type, source=None, detail="", variants=None, cut=False, metrics=None, **extra):
    data = ix.g.nodes[source] if source is not None else None
    item = {
        "id": node_id,
        "label": label,
        "detail": detail,
        "type": node_type,
        "location": ix.location(source) if source is not None else None,
        "variants": list(variants if variants is not None else (data.get("variants") or [] if data else [])),
        "cut": "stop" if cut else None,
        "change": "same",
        "metrics": dict(metrics or {}),
    }
    item.update(extra)
    if item["location"] is None:
        del item["location"]
    if item["cut"] is None:
        del item["cut"]
    return item


def _edge(source, target, edge_type, label="", variants=(), **extra):
    item = {"from": source, "to": target, "type": edge_type, "label": label, "variants": list(variants)}
    item.update(extra)
    return item


def _view(kind, title, origin, nodes, edges, warnings, **extra):
    view = {"schemaVersion": SCHEMA_VERSION, "kind": kind, "title": title, "origin": origin, "defines": {},
            "nodes": nodes, "edges": edges, "warnings": warnings}
    view.update(extra)
    return view


def _warn(message, level="warn", location=None):
    item = {"level": level, "message": message}
    if location:
        item["location"] = location
    return item


# ----------------------------------------------------------------------------- statement labels
LABEL_MODES = ("source", "expanded")


def _statement_text(ix, node, spell):
    """A readable label for one cfg statement; ``spell(node)`` gives the spelling of one graph node."""
    data = ix.g.nodes[node]
    kind = data["kind"]
    if kind == M.SEL:
        cond = ix.child(node, "cond")
        cond_text = spell(cond) if cond else ""
        if data["type"] == "if":
            return cond_text
        if data["type"] == "switch":
            return f"switch ({cond_text})"
        if data["type"] == "case":
            value = ix.child(node, "value")
            return "case " + (spell(value) if value else "")
        return "default"
    if kind == M.LOOP:
        cond = ix.child(node, "cond")
        cond_text = spell(cond) if cond else ""
        if data["type"] == "for":
            return f"for ({cond_text})" if cond else "for (;;)"
        if data["type"] == "do":
            return f"do-while ({cond_text})"
        return f"while ({cond_text})"
    if kind == M.VAR:
        text = spell(node)
        declarator = text.split("=", 1)[0]
        if "(" in declarator or "[" in declarator:
            return text                     # the declarator spells the derivations itself
        base = data.get("type", "")
        if declarator.lstrip().startswith("*"):
            base = base.rstrip(" *")
        return f"{base} {text}".strip()
    if kind == M.LABEL:
        return f"{data['name']}:"
    if kind == M.ERROR:
        first, last = data["line"], data.get("end_line") or data["line"]
        return f"解析できない範囲（行 {first}–{last}）" if last != first else f"解析できない範囲（行 {first}）"
    if kind == M.JUMP and data["type"] == "goto":
        return f"goto {data.get('label', '')}".strip()
    return _strip_semicolon(spell(node))


def statement_spelling(ix, node):
    """(label, expanded spelling or None, labelSource) of one statement (§12.11).

    The label is the original-source spelling (``src_text``, before macro expansion) when every node it
    is made of has one, else the expanded spelling (``text``) with labelSource ``"expanded"``.  With
    ``labels="expanded"`` the expanded spelling is always used.
    """
    nodes = ix.g.nodes
    expanded = _statement_text(ix, node, lambda n: nodes[n]["text"])
    if ix.labels == "expanded":
        return expanded, None, "expanded"
    missing = []

    def source(n):
        value = nodes[n].get("src_text")
        if value is None:
            missing.append(n)
            return nodes[n]["text"]
        return value

    label = _statement_text(ix, node, source)
    if missing:
        return expanded, None, "expanded"
    return label, (expanded if expanded != label else None), "source"


def statement_label(ix, node):
    return statement_spelling(ix, node)[0]


def _spelling_fields(ix, node):
    label, expanded, origin = statement_spelling(ix, node)
    fields = {"labelSource": origin}
    if expanded is not None:
        fields["expanded"] = expanded
    return label, fields


def _calls_below(ix, node):
    """Call nodes inside one statement (for Sel/Loop only the condition)."""
    data = ix.g.nodes[node]
    roots = [node]
    if data["kind"] in (M.SEL, M.LOOP):
        roots = [c for c in (ix.child(node, "cond"),) if c]
    found = []
    for root in roots:
        for item in ix.subtree(root, stop=lambda n, root=root: n != root and ix.is_cfg(n)):
            if ix.g.nodes[item]["kind"] == M.CALL:
                found.append(item)
    return found


def _is_io(ix, call):
    """A call of a standard I/O function that is not defined in the analysed code."""
    if ix.g.nodes[call].get("callee_name") not in IO_FUNCTIONS:
        return False
    return not any(ix.g.nodes[t].get("is_definition") for t, _ in ix.call_edges_of(call))


# ----------------------------------------------------------------------------- flowchart
_COLLAPSE_SEL = ("case", "default")
_COLLAPSE_JUMP = ("break", "continue", "goto")


def _flowchart(ix, symbol, line=None, **_):
    g = ix.g
    nodes = g.nodes
    func = _target_function(ix, symbol, line)
    fdata = nodes[func]
    entry, exit_ = ix.entry_exit(func)
    if entry is None or exit_ is None:
        raise ViewError(f"関数 {fdata['name']} の cfg(入口・出口)がグラフに無い")
    body = [n for n in ix.body(func) if ix.is_cfg(n)]
    statements = [entry] + body + [exit_]
    members = set(statements)
    edges = []
    for u in statements:
        for _, v, data in g.out_edges(u, data=True):
            if data["layer"] == M.CFG and v in members:
                edges.append([u, v, data["branch"]])
    warnings = []

    def mapped(u, v, branch):
        if branch == M.CASE:
            return "flow", statement_label(ix, v) if nodes[v]["kind"] == M.SEL else "case"
        if branch == M.DEFAULT:
            return "flow", "default"
        if branch == M.FALLTHROUGH:
            return "flow", "fallthrough"
        if branch == M.LOOP_BACK:
            return "loop-back", ""
        if branch == M.CONTINUE:
            return "loop-back", "continue"
        if branch == M.BREAK:
            return "flow", "break"
        if branch == M.GOTO:
            if nodes[u]["kind"] == M.ASM:       # asm goto: the edge to each of its labels
                return "flow", f"goto {nodes[v].get('name', '')}".strip()
            return "flow", f"goto {nodes[u].get('label', '')}".strip()
        if branch in (M.TRUE, M.FALSE):
            return branch, BRANCH_LABEL[branch]
        if nodes[u]["kind"] == M.ASM and nodes[u].get("labels"):
            return "flow", "fallthrough"        # asm goto: the way on when it jumps to none of its labels
        return "flow", ""

    flow = [[u, v, *mapped(u, v, b)] for u, v, b in edges]

    # case/default labels and break/continue/goto become edges (their label moves onto the edge).
    def collapsible(node):
        data = nodes[node]
        return (data["kind"] == M.SEL and data["type"] in _COLLAPSE_SEL) or \
            (data["kind"] == M.JUMP and data["type"] in _COLLAPSE_JUMP)

    removed = set()
    for node in statements:
        if not collapsible(node):
            continue
        ins = [e for e in flow if e[1] == node and e[0] != node]
        outs = [e for e in flow if e[0] == node and e[1] != node]
        if not outs:
            continue
        flow = [e for e in flow if node not in (e[0], e[1])]
        for u, _, in_type, in_label in ins:
            for _, v, out_type, out_label in outs:
                edge_type = in_type if in_type != "flow" else out_type
                if in_label.startswith(("case", "default")) and out_label == "fallthrough":
                    label = in_label
                elif in_label and out_label and in_type != "flow":
                    label = f"{in_label} ({out_label})"
                else:
                    label = " / ".join(x for x in (in_label, out_label) if x)
                flow.append([u, v, edge_type, label])
        removed.add(node)
    statements = [s for s in statements if s not in removed]

    # parallel edges with the same type: one edge, labels joined
    merged = {}
    for u, v, edge_type, label in flow:
        key = (u, v, edge_type)
        if key in merged:
            if label and label not in merged[key]:
                merged[key].append(label)
        else:
            merged[key] = [label] if label else []
    order = {s: i for i, s in enumerate(statements)}
    for labels in merged.values():
        if len(labels) > 1 and all(x.startswith(("case ", "default")) for x in labels):
            labels.sort(key=lambda x: (x.startswith("default"), len(x), x))
    flow = sorted(([u, v, t, ", ".join(labels)] for (u, v, t), labels in merged.items()),
                  key=lambda e: (order.get(e[0], 0), order.get(e[1], 0), e[2]))

    out_nodes = []
    for node in statements:
        data = nodes[node]
        kind = data["kind"]
        metrics = {}
        if node == entry:
            item = _node(ix, node, fdata["name"], "start", node, detail=_first_line(fdata.get("doc")),
                         metrics={"complexity": fdata.get("complexity") or 0})
            out_nodes.append(item)
            continue
        if node == exit_:
            out_nodes.append(_node(ix, node, "終了", "end", node))
            continue
        if (kind == M.SEL and data["type"] in ("if", "switch")) or (kind == M.ASM and data.get("labels")):
            node_type = "decision"          # asm goto branches to its labels (or falls through)
        elif kind == M.LOOP:
            node_type = "loop-start"
        elif kind == M.JUMP and data["type"] == "return":
            node_type = "return"
        elif kind == M.LABEL:
            node_type = "merge"
        elif kind == M.ERROR:
            node_type = "error"
        else:
            calls = _calls_below(ix, node)
            if any(_is_io(ix, c) for c in calls):
                node_type = "io"
            elif calls:
                node_type = "function"
            else:
                node_type = "process"
        calls = _calls_below(ix, node)
        extra = {}
        if calls:
            metrics["calls"] = len(calls)
            extra["callees"] = [nodes[c].get("callee_name", "") for c in calls]
        if kind == M.LOOP:
            extra["loop"] = data["type"]
        elif node_type == "decision":
            extra["branch"] = "asm goto" if kind == M.ASM else data["type"]
        label, spelled = _spelling_fields(ix, node)
        if kind == M.ERROR:
            extra["detail"] = f"{data.get('message', '')} ({data.get('stage')}, {data.get('granularity')})"
        if calls and node_type in ("function", "io"):
            first = next((t for c in calls for t, _ in ix.call_edges_of(c)
                          if nodes[t]["kind"] == M.FUNC and nodes[t].get("is_definition")), None)
            if first is not None:
                extra["drillTo"] = {"kind": "calltree", "file": ix._rel(nodes[first]["file"]),
                                    "symbol": nodes[first]["name"], "line": nodes[first]["line"]}
        out_nodes.append(_node(ix, node, label, node_type, node, metrics=metrics, **extra, **spelled))

    # compile-time branches: inactive #if regions inside the function, active runs with extra conditions
    out_nodes, flow = _variant_nodes(ix, func, entry, exit_, out_nodes, flow, warnings)
    out_edges = [_edge(u, v, t, label) for u, v, t, label in flow]
    origin = {"file": ix._rel(fdata["file"]), "line": fdata["line"], "symbol": fdata["name"], "trigger": "command"}
    return _view("flowchart", f"フローチャート: {fdata['name']}", origin, out_nodes, out_edges, warnings)


def _variant_nodes(ix, func, entry, exit_, out_nodes, flow, warnings):
    g = ix.g
    nodes = g.nodes
    fdata = nodes[func]
    base_variants = list(fdata.get("variants") or [])
    by_id = {n["id"]: n for n in out_nodes}
    order = [n["id"] for n in out_nodes]
    file_node = ix.s.files.get(fdata["file"])
    regions = nodes[file_node].get("inactive_regions") or [] if file_node else []
    first, last = fdata["line"], fdata["end_line"]
    line_of = {n["id"]: n["location"]["line"] for n in out_nodes if "location" in n}
    inserted = []
    for region in regions:
        start, end = region["start_line"], region["end_line"]
        if not (first < start and end < last):
            continue
        following = next((n for n in order[1:] if line_of.get(n, 0) > end), exit_)
        variant_id = f"{func}#if@{start}"
        cond = region["condition"]
        branch_nodes = _inactive_statements(ix, fdata["file"], start, end)
        detail = f"{start}–{end} 行は無効(解析外)" if branch_nodes is None else \
            f"{start}–{end} 行は既定の構成では無効(全分岐で解析済み)"
        item = _node(ix, variant_id, f"#if {cond}", "variant", None, detail=detail,
                     variants=base_variants + [cond])
        item["location"] = {"file": ix._rel(fdata["file"]), "line": start}
        line_of[variant_id] = start
        if branch_nodes:
            # the statements of the inactive branch, in variant colour, between the #if and what follows
            previous = variant_id
            for index, (node, data) in enumerate(branch_nodes):
                statement_id = f"{variant_id}/{index}"
                label = data.get("src_text") or data.get("text") or ""
                statement = _node(ix, statement_id, label, "variant", None, detail="無効側の文",
                                  variants=base_variants + [cond])
                statement["location"] = {"file": ix._rel(data["file"]), "line": data["line"]}
                line_of[statement_id] = data["line"]          # inside the region: not re-routed below
                inserted.append((following, statement))
                flow.append([previous, statement_id, "true" if index == 0 else "flow",
                             "真(この構成では無効)" if index == 0 else ""])
                previous = statement_id
            flow.append([previous, following, "flow", ""])
        new_flow = []
        for edge in flow:
            u, v = edge[0], edge[1]
            if v == following and (u == entry or line_of.get(u, 0) < start) and u != variant_id:
                new_flow.append([u, variant_id, edge[2], edge[3]])
            else:
                new_flow.append(edge)
        new_flow.append([variant_id, following, "false", "偽(この構成)"])
        flow = new_flow
        inserted.append((following, item))
        warnings.append(_warn(f"#if {cond} の {start}–{end} 行は前処理で無効のため図に無い(variant ノードで位置を示す)",
                              "info", item["location"]))
    # active statements under an extra #if condition
    runs, current = [], None
    for node_id in order:
        if node_id in (entry, exit_):
            current = None
            continue
        extra = tuple(by_id[node_id]["variants"][len(base_variants):]) \
            if by_id[node_id]["variants"][:len(base_variants)] == base_variants else ()
        if extra and current is not None and current[0] == extra:
            current[1].append(node_id)
        elif extra:
            current = (extra, [node_id])
            runs.append(current)
        else:
            current = None
    for extra, run in runs:
        head = run[0]
        members = set(run)
        variant_id = f"{head}#if"
        item = _node(ix, variant_id, f"#if {extra[-1]}", "variant", head, detail="有効(この構成)",
                     variants=base_variants + list(extra))   # like the inactive form: its own condition included
        exits = [e[1] for e in flow if e[0] == run[-1] and e[1] not in members] or \
                [e[1] for e in flow if e[0] in members and e[1] not in members]
        new_flow = []
        for edge in flow:
            if edge[1] == head and edge[0] not in members:
                new_flow.append([edge[0], variant_id, edge[2], edge[3]])
            else:
                new_flow.append(edge)
        new_flow.append([variant_id, head, "true", "真"])
        if exits:
            new_flow.append([variant_id, exits[0], "false", "偽"])
        flow = new_flow
        inserted.append((head, item))
    result = []
    for node in out_nodes:
        for before, item in inserted:
            if before == node["id"]:
                result.append(item)
        result.append(node)
    return result, flow


def _inactive_statements(ix, file, start, end):
    """[(node, data)] of the top-level statements of an inactive branch in the all-branch graph (None when
    the view is not drawn from one, or the branch was not analyzed)."""
    full = getattr(ix, "full", None)
    if full is None:
        return None
    nodes = full.nodes
    found = []
    for node, data in nodes(data=True):
        if data.get("active", True) or data["file"] != file or not start <= data["line"] <= end:
            continue
        parents = [u for u, _, d in full.in_edges(node, data=True) if d["layer"] == M.AST]
        statement = any(d["layer"] == M.CFG for _, _, d in full.out_edges(node, data=True)) or \
            any(d["layer"] == M.CFG for _, _, d in full.in_edges(node, data=True))
        if parents and statement and all(nodes[p].get("active", True) for p in parents):
            found.append((node, data))
    if not found:
        return None
    found.sort(key=lambda item: (item[1]["line"], item[1]["col"]))
    return found


def _target_function(ix, symbol, line=None):
    nodes = ix.g.nodes
    if symbol:
        func = ix.func(symbol)
        if func is None:
            declared = ix.func(symbol, definition_only=False)
            if declared is not None:
                raise ViewError(f"関数 {symbol} の定義が解析範囲に無い(宣言のみ)")
            raise ViewError(f"関数 {symbol} がグラフに無い")
        return func
    if line:
        candidates = [f for f in ix.defined_funcs() if nodes[f]["line"] <= line <= nodes[f]["end_line"]]
        if candidates:
            return candidates[0]
        raise ViewError(f"{ix.file} の {line} 行を含む関数が無い")
    raise ViewError("対象の関数(symbol)を指定すること")


# ----------------------------------------------------------------------------- calltree
def _signature(data):
    """``ret name(params)`` from Func.type (``ret (params)``); the type itself when it does not split."""
    spelled, ret = data.get("type") or "", data.get("ret_type") or ""
    if ret and spelled.startswith(ret + " ("):
        return f"{ret} {data['name']}{spelled[len(ret) + 1:]}"
    return spelled


def _func_box(ix, node, level, cut=False):
    """One call-tree box.  ``metrics.level`` uses Tri-View's numbering (graphs.ts: the centre is L1,
    callees L2, L3 …, callers L0, L-1 …); ``wamei`` is ``''`` when there is no comment (Tri-View then
    says 「和名未取得」) and absent only on boxes that have no 和名 tier (ghosts of Unresolved)."""
    data = ix.g.nodes[node]
    kind = data["kind"]
    number = level + 1
    if kind == M.UNRESOLVED:
        return _node(ix, node, data["name"], "ghost", node, detail="", metrics={"level": number},
                     reason=data.get("reason", ""))
    ghost = not data.get("is_definition")
    wamei = _first_line(data.get("doc"))
    metrics = {"level": number}
    if data.get("complexity"):
        metrics["complexity"] = data["complexity"]
    if level == 0:
        metrics["center"] = 1
    item = _node(ix, node, data["name"], "ghost" if ghost else "function", node, detail=wamei, cut=cut,
                 metrics=metrics)
    item["wamei"] = wamei
    if data.get("type"):
        item["signature"] = _signature(data)
    if ghost:
        item["reason"] = "組込み関数" if data.get("builtin") else M.REASON_IMPLICIT if data.get("implicit") else \
            "定義が解析範囲に無い"
    else:
        item["drillTo"] = {"kind": "calltree", "file": ix._rel(data["file"]), "symbol": data["name"],
                           "line": data["line"]}
    return item


def _callees(ix, func):
    """[(target, certainty, via, call node)] of one function, in call order."""
    out = []
    for call in ix.calls_in(func):
        for target, data in ix.call_edges_of(call):
            out.append((target, data.get("certainty", M.CERTAIN), data.get("via", ""), call))
    return out


def _call_order(ix, func):
    """{callee: position of its first call} in one function body (the call order of 04 §2.2)."""
    order = {}
    for target, _, _, _ in _callees(ix, func):
        order.setdefault(target, len(order))
    return order


def _callers(ix, func):
    """[(caller function, certainty, via, call node)] in caller source order."""
    out = []
    for call, data in ix.calls_to_of(func):
        found = ix.caller(call)
        if found is not None:
            out.append((found[1], (found[0], data.get("certainty", M.CERTAIN), data.get("via", ""), call)))
    out.sort(key=lambda item: (ix.g.nodes[item[1][0]]["file"], ix.g.nodes[item[1][0]]["line"], item[0]))
    return [item for _, item in out]


def _calltree(ix, symbol, line=None, depth=2, caller_depth=2, **_):
    nodes = ix.g.nodes
    depth = max(0, int(depth))
    caller_depth = max(0, int(caller_depth))
    warnings = []
    boxes, levels, edges = {}, {}, {}
    warned_calls = set()
    open_calls = set()
    counted = set()          # (call, target): the walk to the callees and the one to the callers meet on a cycle

    rank = {M.CERTAIN: 0, M.CANDIDATE: 1, UNRESOLVED_CERTAINTY: 2}

    def add_edge(source, target, certainty, via, call):
        if (call, target) in counted:
            return
        counted.add((call, target))
        key = (source, target)
        current = edges.get(key)
        if certainty not in rank:
            certainty = UNRESOLVED_CERTAINTY
        if nodes[target]["kind"] == M.UNRESOLVED or nodes[target].get("implicit"):
            # a call to an Unresolved node, or to a function no declaration names (the implicit declaration
            # Clang makes, spec §6.1), is never resolved
            certainty = UNRESOLVED_CERTAINTY
        if current is None:
            current = edges[key] = {"certainty": certainty, "via": set([via] if via else []), "count": 1,
                                    "order": _call_order(ix, source).get(target, 0), "open": set()}
        else:
            current["count"] += 1
            if rank[certainty] < rank[current["certainty"]]:
                current["certainty"] = certainty
            if via:
                current["via"].add(via)
        verdict = nodes[call].get("indirect") if certainty == M.CANDIDATE else None
        if verdict is not None and not verdict["complete"]:
            current["open"].update(verdict["reasons"])      # the candidate set of this call is not closed (§6.4)
            if call not in open_calls:
                open_calls.add(call)
                warnings.append(_warn(f"間接呼び出し {nodes[call]['text']} の候補は閉じていない"
                                      f"({' / '.join(verdict['reasons'])})。型の合う予備の候補 "
                                      f"{len(verdict['fallback'])} 件(Call.indirect.fallback)",
                                      "info", ix.location(call)))
        target_data = nodes[target]
        verdict = nodes[call].get("indirect") if target_data["kind"] == M.UNRESOLVED else None
        if verdict is not None and not verdict["complete"] and call not in open_calls:
            open_calls.add(call)
            warnings.append(_warn(f"間接呼び出し {nodes[call]['text']} の候補は閉じていない"
                                  f"({' / '.join(verdict['reasons'])})。型の合う予備の候補 "
                                  f"{len(verdict['fallback'])} 件(Call.indirect.fallback)",
                                  "info", ix.location(call)))
        if verdict is not None and verdict["complete"] and call not in open_calls:
            open_calls.add(call)
            warnings.append(_warn(f"間接呼び出し {nodes[call]['text']} の候補は 0 件で、集合は閉じている"
                                  "(解析範囲に代入が無い)", "info", ix.location(call)))
        if (target_data["kind"] == M.UNRESOLVED or target_data.get("implicit")) and call not in warned_calls:
            warned_calls.add(call)
            reason = M.REASON_IMPLICIT if target_data.get("implicit") else target_data.get("reason", "")
            warnings.append(_warn(f"呼び先 {target_data['name']} を解決できない: {reason}", "warn",
                                  ix.location(call)))

    def expandable(func):
        return nodes[func]["kind"] == M.FUNC and nodes[func].get("is_definition")

    if symbol or line:
        center = _target_function(ix, symbol, line)
        levels[center] = 0
        order = [center]
        cut_down, cut_up = [], []
        frontier = [center]
        for level in range(1, depth + 1):
            nxt = []
            for func in frontier:
                for target, certainty, via, call in _callees(ix, func):
                    if target not in levels:
                        levels[target] = level
                        order.append(target)
                        nxt.append(target)
                    add_edge(func, target, certainty, via, call)
            frontier = [f for f in nxt if expandable(f)]
        for func in frontier:
            if _callees(ix, func):
                cut_down.append(func)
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
        for func in frontier:
            if _callers(ix, func):
                cut_up.append(func)
        cut = set(cut_down) | set(cut_up)
        if cut_down:
            names = ", ".join(nodes[f]["name"] for f in cut_down)
            warnings.append(_warn(f"呼び先の深さ {depth} で切った関数(この先の呼び先は図に無い): {names}"))
        if cut_up:
            names = ", ".join(nodes[f]["name"] for f in cut_up)
            warnings.append(_warn(f"呼び元の深さ {caller_depth} で切った関数(この先の呼び元は図に無い): {names}"))
        fdata = nodes[center]
        origin = {"file": ix._rel(fdata["file"]), "line": fdata["line"], "symbol": fdata["name"], "trigger": "command"}
        title = f"コールツリー: {fdata['name']}"
    else:
        order, cut = [], set()
        for func in ix.defined_funcs():
            if func not in levels:
                levels[func] = 0
                order.append(func)
        for func in list(order):
            for target, certainty, via, call in _callees(ix, func):
                if target not in levels:
                    levels[target] = 1
                    order.append(target)
                add_edge(func, target, certainty, via, call)
        for func in order:
            if levels[func] == 1 and expandable(func) and _callees(ix, func):
                cut.add(func)
        if cut:
            names = ", ".join(nodes[f]["name"] for f in order if f in cut)
            warnings.append(_warn(f"ファイル外で定義された関数の呼び先は辿っていない: {names}"))
        origin = {"file": ix.file, "line": 1, "symbol": "", "trigger": "command"}
        title = f"コールツリー: {ix.file}"
    for func in order:
        boxes[func] = _func_box(ix, func, levels[func], cut=func in cut)
    externals = [f for f in order if nodes[f]["kind"] == M.FUNC and not nodes[f].get("is_definition")]
    if externals:
        names = ", ".join(nodes[f]["name"] for f in externals)
        warnings.append(_warn(f"定義が解析範囲に無い関数(ghost): {names}", "info"))
    out_edges = []
    for (source, target), info in edges.items():
        candidate = info["certainty"] == M.CANDIDATE
        parts = [("via " + ",".join(sorted(info["via"]))) if candidate and info["via"] else ""]
        if info["count"] > 1:
            parts.append(f"×{info['count']}")     # several calls between the same two functions
        extra = {}
        if candidate:
            extra["resolution"] = M.INDIRECT
            extra["complete"] = not info["open"]
            if info["open"]:
                extra["note"] = "候補が閉じていない: " + " / ".join(sorted(info["open"]))
        out_edges.append(_edge(source, target, "call-indirect" if candidate else "call",
                               " ".join(x for x in parts if x), certainty=info["certainty"],
                               weight=info["count"], order=info["order"], **extra))
    if len(boxes) > SPLIT_THRESHOLD:
        warnings.insert(0, _warn(MSG_SPLIT.format(count=len(boxes))))
    return _view("calltree", title, origin, list(boxes.values()), out_edges, warnings,
                 options={"depth": depth, "callerDepth": caller_depth})


# ----------------------------------------------------------------------------- dfd
_DATA_ROLES = ("global", "local", "param", "field")


def _dfd_target(ix, symbol, scope=None, line=None):
    nodes = ix.g.nodes
    if not symbol:
        raise ViewError("DFD の対象(変数名または関数名)を指定すること")
    variables = [n for n in ix.s.variables.get(symbol, ()) if (d := nodes[n]) is not None
                 and d.get("role") in _DATA_ROLES and not d.get("implicit") and not d.get("in_system_header")]
    if scope:
        scoped = [v for v in variables if nodes[v].get("scope") == scope]
        if scoped:
            variables = scoped
    elif line:
        inside = [v for v in variables if nodes[v].get("role") in ("local", "param")
                  and (lambda f: f is not None and nodes[f]["line"] <= line <= nodes[f]["end_line"])(
                      ix.func(nodes[v].get("scope") or "") if nodes[v].get("scope") else None)]
        if inside:
            variables = inside
    rank = {"global": 0, "field": 1, "param": 2, "local": 3}
    variables.sort(key=lambda v: (rank[nodes[v]["role"]], ix._rel(nodes[v]["file"]) != ix.file, nodes[v]["line"], v))
    if variables:
        return "var", variables[0], variables[1:]
    func = ix.func(symbol)
    if func is not None:
        return "func", func, []
    raise ViewError(f"変数・関数 {symbol} がグラフに無い")


def _dfd(ix, symbol, scope=None, line=None, **_):
    nodes = ix.g.nodes
    mode, target, others = _dfd_target(ix, symbol, scope, line)
    warnings = []
    if others:
        listed = ", ".join(f"{nodes[o]['name']}({nodes[o].get('scope')}:{nodes[o]['line']})" for o in others)
        warnings.append(_warn(f"同名の変数が他にもある(scope で選ぶ): {listed}", "info"))
    if mode == "func":
        return _dfd_function(ix, target, warnings)
    tdata = nodes[target]
    role = tdata["role"]
    store_label = tdata["name"] if role != "field" else f"{tdata.get('scope', '')}.{tdata['name']}"
    store_detail = f"{tdata.get('type', '')}" + ("" if role == "global" else f" ({role}: {tdata.get('scope', '')})")
    out_nodes = {target: _node(ix, target, store_label, "store", target, detail=store_detail.strip())}
    out_edges = {}
    process_of = {}

    def process(stmt, use=None):
        key = stmt
        if stmt == target:          # the declaration of a local with an initializer
            key = f"{target}@decl"
        if key not in out_nodes:
            owner = ix.owner(stmt)
            detail = nodes[owner]["name"] if owner else "ファイルスコープ"
            label, spelled = _spelling_fields(ix, stmt)
            if stmt == target or (nodes[stmt]["kind"] == M.VAR and nodes[stmt].get("role") == "global"):
                detail = (detail + " 初期化") if owner else "初期化"
            out_nodes[key] = _node(ix, key, label, "process", stmt, detail=detail, **spelled)
        return key

    def add(source, dest, edge_type, label=""):
        key = (source, dest, edge_type)
        if key not in out_edges:
            out_edges[key] = _edge(source, dest, edge_type, label)
        elif label and label not in out_edges[key]["label"].split(", "):
            out_edges[key]["label"] = ", ".join(x for x in (out_edges[key]["label"], label) if x)

    if role in ("local", "global") and ix.child(target, "init"):
        key = process(target)
        add(key, target, "data-write", "初期化")
    uses = sorted(ix.refs_to_of(target), key=lambda u: (nodes[u[0]]["file"], nodes[u[0]]["line"],
                                                            nodes[u[0]]["col"], u[0]))
    for use, access in uses:
        stmt = ix.statement_of(use)
        key = process(stmt)
        process_of[use] = key
        if access in ("write", "readwrite"):
            add(key, target, "data-write")
        if access in ("read", "readwrite"):
            add(target, key, "data-read")
        elif access == "addr":
            add(target, key, "data-read", "&(アドレス)")
        elif access == "call":
            add(target, key, "data-read", "呼び出し")
    # reaching definitions (locals and parameters): definition statement -> using statement
    self_loops = 0
    if role in ("local", "param"):
        defs = [target] + [u for u, a in uses if a in ("write", "readwrite")]
        for definition in defs:
            for use, data in ix.dfg_out(definition):
                if data.get("var") != target or use not in process_of:
                    continue
                source = target if definition == target and role == "param" else (
                    f"{target}@decl" if definition == target else process_of.get(definition))
                if source is None or source == target or source not in out_nodes:
                    continue
                if source == process_of[use]:
                    self_loops += 1
                    continue
                add(source, process_of[use], "flow", "定義→使用")
    if self_loops:
        warnings.append(_warn(f"同じ文の定義が自分自身の読みに届く流れ(ループの次の回){self_loops} 件は線を省いた", "info"))
    if tdata.get("address_taken"):
        warnings.append(_warn(f"{tdata['name']} はアドレスを取られているため、ポインタ経由の読み書きは図に無い(§6.3)",
                              "warn", ix.location(target)))
    if role == "global":
        funcs = sorted({ix.owner(u) for u, _ in uses if ix.owner(u) is not None},
                       key=lambda f: (nodes[f]["line"], nodes[f]["file"], f))
        if funcs:
            warnings.append(_warn("読み書きする関数: " + ", ".join(nodes[f]["name"] for f in funcs), "info"))
    origin = {"file": ix._rel(tdata["file"]), "line": tdata["line"], "symbol": tdata["name"], "trigger": "command"}
    return _view("dfd", f"DFD: {store_label}", origin, list(out_nodes.values()), list(out_edges.values()), warnings)


def _dfd_function(ix, func, warnings):
    nodes = ix.g.nodes
    fdata = nodes[func]
    center = _node(ix, func, fdata["name"], "function", func, detail=_first_line(fdata.get("doc")))
    out_nodes = {func: center}
    out_edges = {}

    def add(source, dest, edge_type, label=""):
        key = (source, dest, edge_type)
        if key not in out_edges:
            out_edges[key] = _edge(source, dest, edge_type, label)

    params = [v for v in ix.children(func, "param") if nodes[v]["kind"] == M.VAR] or \
        [n for n in ix.body(func) if nodes[n]["kind"] == M.VAR and nodes[n].get("role") == "param"]
    for param in sorted(params, key=lambda p: ix.position(p)):
        pdata = nodes[param]
        out_nodes[param] = _node(ix, param, pdata["name"], "store", param, detail=f"{pdata.get('type', '')} (引数)")
        add(param, func, "data-read", "引数")
    uses = [n for n in ix.body(func) if nodes[n]["kind"] == M.USE]
    unresolved = set()
    for use in uses:
        target = ix.ref_of(use)
        if target is None:
            continue
        tdata = nodes[target]
        access = nodes[use].get("access")
        if tdata["kind"] == M.UNRESOLVED and tdata.get("what") == M.WHAT_SYMBOL:
            if target not in out_nodes:
                out_nodes[target] = _node(ix, target, tdata["name"], "ghost", use, detail=tdata.get("reason", ""))
            if target not in unresolved:
                unresolved.add(target)
                warnings.append(_warn(f"{tdata['name']} を解決できない: {tdata.get('reason', '')}", "warn",
                                      ix.location(use)))
            add(target, func, "data-read")
            continue
        if tdata["kind"] != M.VAR or tdata.get("role") != "global":
            continue
        if target not in out_nodes:
            out_nodes[target] = _node(ix, target, tdata["name"], "store", target, detail=tdata.get("type", ""))
        if access in ("write", "readwrite"):
            add(func, target, "data-write")
        if access in ("read", "readwrite", "addr", "call"):
            add(target, func, "data-read", {"addr": "&(アドレス)", "call": "呼び出し"}.get(access, ""))
    origin = {"file": ix._rel(fdata["file"]), "line": fdata["line"], "symbol": fdata["name"], "trigger": "command"}
    return _view("dfd", f"DFD: {fdata['name']}", origin, list(out_nodes.values()), list(out_edges.values()), warnings)


# ----------------------------------------------------------------------------- structgraph
_RELATION_LABEL = {M.OF: "型", M.POINTER_TO: "ポインタ", M.ARRAY_OF: "配列", M.ALIAS: "typedef", M.MEMBER: "メンバ",
                   M.RETURNS: "戻り値"}


def _type_label(data):
    if data["kind"] == M.UNRESOLVED:
        return data["name"]
    if data["category"] == "typedef":
        return f"typedef {data['name']}"
    name = data["name"] or f"(無名)@{data['line']}"
    return f"{data['category']} {name}"


def _structgraph(ix, symbol, max_depth=3, **_):
    nodes = ix.g.nodes
    warnings = []
    types = list(ix.s.types)
    if symbol:
        name = symbol.split()[-1]
        category = symbol.split()[0] if " " in symbol.strip() else None
        targets = [t for t in types if nodes[t]["name"] == name and (category is None or nodes[t]["category"] == category)
                   and not nodes[t].get("in_system_header")]
        targets.sort(key=lambda t: (ix._rel(nodes[t]["file"]) != ix.file, not nodes[t].get("is_complete"),
                                    nodes[t]["line"], t))
        if not targets:
            raise ViewError(f"型 {symbol} がグラフに無い")
        targets = targets[:1]
    else:
        targets = sorted((t for t in types if ix._rel(nodes[t]["file"]) == ix.file
                          and not nodes[t].get("in_system_header")), key=lambda t: (nodes[t]["line"], t))
    out_nodes, out_edges = {}, []
    levels = {}
    cut_depth, cut_system = [], []
    queue = [(t, 0) for t in targets]
    for t in targets:
        levels[t] = 0
    index = 0
    while index < len(queue):
        type_node, level = queue[index]
        index += 1
        data = nodes[type_node]
        if data["kind"] == M.UNRESOLVED:
            out_nodes[type_node] = _node(ix, type_node, data["name"], "ghost", type_node, detail=data.get("reason", ""))
            warnings.append(_warn(f"型 {data['name']} を解決できない: {data.get('reason', '')}", "warn",
                                  ix.location(type_node)))
            continue
        detail = ""
        node_type = "store"
        if data["category"] == "typedef":
            detail = f"= {data.get('type', '')}"
        if not data.get("is_complete", True):
            node_type = "ghost"
            detail = "定義が解析範囲に無い(不完全型)"
            warnings.append(_warn(f"{_type_label(data)} の定義が解析範囲に無い(不完全型)", "warn", ix.location(type_node)))
        out_nodes[type_node] = _node(ix, type_node, _type_label(data), node_type, type_node, detail=detail,
                                     metrics={"level": level})
        if node_type == "ghost":
            continue
        if data.get("in_system_header") and level > 0:
            if ix.children(type_node) or ix.type_out(type_node):
                cut_system.append(type_node)
            continue
        refs = []           # (holder node, relation, target type)
        members = [m for m in ix.children(type_node) if nodes[m]["kind"] == M.VAR]
        for member in members:
            mdata = nodes[member]
            label = mdata["name"] + (f" : {mdata['type']}" if mdata.get("type") else "")
            if mdata.get("bit_width") not in (None, ""):
                label += f" : {mdata['bit_width']}"
            if mdata.get("role") == "enumerator" and mdata.get("value") is not None:
                label += f" = {mdata['value']}"
            out_nodes[member] = _node(ix, member, label, "store", member, detail=mdata.get("role", ""),
                                      metrics={"level": level})
            out_edges.append(_edge(type_node, member, "flow", "メンバ"))
            for target, edge in ix.type_out(member):
                if edge.get("relation") != M.MEMBER:
                    refs.append((member, edge.get("relation"), target))
        for target, edge in ix.type_out(type_node):
            if edge.get("relation") not in (M.MEMBER,):
                refs.append((type_node, edge.get("relation"), target))
        for holder, relation, target in refs:
            if target not in levels:
                if level + 1 > max_depth:
                    cut_depth.append(type_node)
                    continue
                levels[target] = level + 1
                queue.append((target, level + 1))
            out_edges.append(_edge(holder, target, "flow", _RELATION_LABEL.get(relation, relation or "")))
    for type_node in dict.fromkeys(cut_depth + cut_system):
        if type_node in out_nodes:
            out_nodes[type_node]["cut"] = "stop"
    if cut_depth:
        names = ", ".join(_type_label(nodes[t]) for t in dict.fromkeys(cut_depth))
        warnings.append(_warn(f"参照の深さ {max_depth} で切った型(この先の型は図に無い): {names}"))
    if cut_system:
        names = ", ".join(_type_label(nodes[t]) for t in dict.fromkeys(cut_system))
        warnings.append(_warn(f"システムヘッダの型は展開していない: {names}"))
    # drop edges to nodes that were cut away
    out_edges = [e for e in out_edges if e["from"] in out_nodes and e["to"] in out_nodes]
    if symbol:
        tdata = nodes[targets[0]]
        origin = {"file": ix._rel(tdata["file"]), "line": tdata["line"], "symbol": symbol, "trigger": "command"}
        title = f"構造体関連図: {_type_label(tdata)}"
    else:
        origin = {"file": ix.file, "line": 1, "symbol": "", "trigger": "command"}
        title = f"構造体関連図: {ix.file}"
    if not targets:
        warnings.append(_warn(f"{ix.file} に型の定義が無い", "info"))
    return _view("structgraph", title, origin, list(out_nodes.values()), out_edges, warnings)


# ----------------------------------------------------------------------------- entry point
def _preprocessor(graph):
    """{name, version} of the preprocessor the graph was made with (merged graphs: the units' one)."""
    info = graph.graph.get("preprocessor")
    if info is None:
        units = [u.get("preprocessor") for u in graph.graph.get("units") or () if u.get("preprocessor")]
        info = units[0] if units else None
    if not info:
        return None
    return {"name": info.get("name"), "version": info.get("version")}


_BUILDERS = {"flowchart": _flowchart, "calltree": _calltree, "dfd": _dfd, "structgraph": _structgraph}


def build_view(graph, kind, symbol=None, file=None, baseline=None, **options):
    """The common figure shape of one ``kind`` (§8); see ``_build_view`` for the options.

    The cyclic garbage collector is paused while the figure is made: a graph of sqlite3.c is about a
    million objects, and a full collection that happens to run during the walk costs 0.2 s.
    """
    paused = gc.isenabled()
    gc.disable()
    try:
        return _build_view(graph, kind, symbol, file, baseline, **options)
    finally:
        if paused:
            gc.enable()


def _build_view(graph, kind, symbol=None, file=None, baseline=None, **options):
    """The common figure shape of one ``kind`` (§8).

    Options: ``depth`` / ``caller_depth`` (calltree, default 2/2), ``scope`` / ``line`` (pick a local
    variable or the function at a line), ``max_depth`` (structgraph, default 3).  With ``baseline``
    (the graph before a change) the result carries the diff marks of ``diff_views``.
    """
    if kind not in _BUILDERS:
        raise ViewError(f"未対応の図の種類: {kind}(対応: {', '.join(KINDS)})")
    options = {k: v for k, v in options.items() if v is not None}
    labels = options.pop("labels", "source") or "source"
    if labels not in LABEL_MODES:
        raise ViewError(f"labels は {' / '.join(LABEL_MODES)} のどちらか: {labels}")

    variants = options.pop("variants", "active") or "active"
    full = None
    if variants == "all":
        # an all-branch graph (spec §12.12): draw the default configuration, plus the analyzed inactive
        # branches in variant colour
        if not (graph.graph.get("variants") or {}).get("mode") == "all":
            raise ViewError("variants=all には全分岐グラフ (build_all_variants / --all-variants) が要る")
        from .variants import graph_for_config
        full = graph
        graph = graph_for_config(full, full.graph["variants"]["settings"]["defines"])
    elif variants != "active":
        raise ViewError(f"variants は active / all のどちらか: {variants}")
    elif (graph.graph.get("variants") or {}).get("mode") == "all":
        from .variants import graph_for_config  # an all-branch graph drawn as usual: its default configuration
        graph = graph_for_config(graph, graph.graph["variants"]["settings"]["defines"])

    def index(g):
        ix = _Index(g, file)
        ix.labels = labels
        ix.full = full
        return ix

    view = _BUILDERS[kind](index(graph), symbol, **options)
    view["preprocessor"] = _preprocessor(graph)
    if baseline is not None:
        try:
            old = _BUILDERS[kind](index(baseline), symbol, **options)
        except ViewError as error:
            old = _view(kind, view["title"], view["origin"], [], [], [_warn(f"変更前の図を作れない: {error}", "info")])
        view = diff_views(old, view)
    return view


# ----------------------------------------------------------------------------- diff
def _diff_key(kind, node):
    if kind == "calltree":
        return (node["label"],)
    if kind == "structgraph":
        return (node["id"],)
    if kind == "dfd":
        return (node["type"], node["label"], node.get("detail", ""))
    return (node["type"], node["label"])


def _match(kind, old_nodes, new_nodes):
    """old id -> new id, and the old ids paired as 'changed'.

    Keys that occur once on both sides are anchors.  The whole sequences are then aligned with the
    anchors as fixed points (difflib), so that the remaining nodes are only paired between the same
    anchors: equal keys map, and inside a replaced stretch nodes of one type (DFD: also one function)
    are paired as 'changed'.  Call trees pair by name only.
    """
    old_keys = [_diff_key(kind, n) for n in old_nodes]
    new_keys = [_diff_key(kind, n) for n in new_nodes]
    old_count, new_count = defaultdict(int), defaultdict(int)
    for k in old_keys:
        old_count[k] += 1
    for k in new_keys:
        new_count[k] += 1
    mapping, paired = {}, set()
    new_by_key = {k: n["id"] for k, n in zip(new_keys, new_nodes)}
    for key, node in zip(old_keys, old_nodes):
        if old_count[key] == 1 and new_count[key] == 1:
            mapping[node["id"]] = new_by_key[key]
    anchored = set(mapping.values())
    a = [("#anchor", mapping[n["id"]]) if n["id"] in mapping else k for k, n in zip(old_keys, old_nodes)]
    b = [("#anchor", n["id"]) if n["id"] in anchored else k for k, n in zip(new_keys, new_nodes)]
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                old, new = old_nodes[i1 + offset], new_nodes[j1 + offset]
                if old["id"] not in mapping and new["id"] not in anchored:
                    mapping[old["id"]] = new["id"]
        elif tag == "replace" and kind != "calltree":
            used = set()
            for old in old_nodes[i1:i2]:
                if old["id"] in mapping:
                    continue
                for j in range(j1, j2):
                    new = new_nodes[j]
                    if j in used or new["id"] in anchored or new["type"] != old["type"]:
                        continue
                    if kind == "dfd" and new.get("detail") != old.get("detail"):
                        continue
                    used.add(j)
                    mapping[old["id"]] = new["id"]
                    paired.add(old["id"])
                    break
    return mapping, paired


def _structure(view):
    """What 12_flowchart §5 compares: branches, the call sequence and the loops, in source order."""
    branches = [n.get("branch", "if") for n in view["nodes"] if n["type"] == "decision"]
    calls = [c for n in view["nodes"] if n["type"] in ("function", "io") for c in n.get("callees", [n["label"]])]
    loops = [n.get("loop", n["label"].split(" ", 1)[0]) for n in view["nodes"] if n["type"] == "loop-start"]
    return branches, calls, loops


def _lcs_keep(old, new):
    """Indexes of ``new`` that keep their relative order with ``old`` (longest common subsequence)."""
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    keep = set()
    for block in matcher.get_matching_blocks():
        keep.update(range(block.b, block.b + block.size))
    return keep


def diff_views(old_view, new_view):
    """``new_view`` with ``change`` marks on nodes and edges.

    Node/edge ``change``: ``added`` / ``removed`` / ``changed`` / ``same`` (03_dfd §2.2), and for call
    trees also ``reordered`` (the caller calls it at another position: 04_call_tree §2.1 順序変更) and
    ``moved`` (its callers changed: 移動).  Removed nodes and edges are kept from ``old_view`` so that
    the figure can show them.  For flowcharts the 12_flowchart §5 check is made on the structure
    (branches, call sequence, loops): when it is unchanged, the "no figure needed" warning is added,
    whatever local changes (an initial value, a constant, a name) there are.
    """
    kind = new_view["kind"]
    old_nodes, new_nodes = old_view["nodes"], new_view["nodes"]
    mapping, paired = _match(kind, old_nodes, new_nodes)
    reverse = {v: k for k, v in mapping.items()}
    old_by_id = {n["id"]: n for n in old_nodes}
    nodes = []
    for node in new_nodes:
        item = dict(node)
        old = old_by_id.get(reverse.get(node["id"]))
        if old is None:
            item["change"] = "added"
        elif old["id"] in paired or any(old.get(k) != node.get(k) for k in ("type", "label", "detail", "variants")):
            item["change"] = "changed"
            item["previous"] = {"label": old["label"], "detail": old.get("detail", "")}
        else:
            item["change"] = "same"
        nodes.append(item)
    used_ids = {n["id"] for n in new_nodes}
    removed_id = {}
    for node in old_nodes:
        if node["id"] in mapping:
            continue
        new_id = node["id"] if node["id"] not in used_ids else f"{node['id']}@old"
        used_ids.add(new_id)
        removed_id[node["id"]] = new_id
        nodes.append(dict(node, id=new_id, change="removed"))

    def old_to_new(node_id):
        return mapping.get(node_id) or removed_id.get(node_id)

    old_edges = {}
    for edge in old_view["edges"]:
        old_edges[(old_to_new(edge["from"]), old_to_new(edge["to"]), edge["type"])] = edge
    old_edge_list = dict(old_edges)
    edges = []
    for edge in new_view["edges"]:
        key = (edge["from"], edge["to"], edge["type"])
        item = dict(edge)
        old = old_edges.pop(key, None)
        if old is None:
            item["change"] = "added"
        elif old.get("label", "") != edge.get("label", "") or old.get("certainty") != edge.get("certainty"):
            item["change"] = "changed"
            item["previous"] = {"label": old.get("label", ""), "certainty": old.get("certainty")}
        else:
            item["change"] = "same"
        edges.append(item)
    for (source, target, _), edge in old_edges.items():
        edges.append(dict(edge, **{"from": source, "to": target, "change": "removed"}))
    if kind == "calltree":
        _mark_order_and_moves(nodes, edges, old_edge_list)
    counts = {c: 0 for c in ("added", "removed", "changed", "reordered", "moved")}
    for item in nodes + edges:
        if item["change"] in counts:
            counts[item["change"]] += 1
    warnings = list(new_view.get("warnings", []))
    if kind == "flowchart" and _structure(old_view) == _structure(new_view):
        warnings.append(_warn(MSG_NO_FIGURE, "info"))
    view = dict(new_view, nodes=nodes, edges=edges, warnings=warnings)
    view["diff"] = {"baseline": old_view.get("title", ""), **counts}
    view["baseKind"] = kind
    return view


def _mark_order_and_moves(nodes, edges, old_edges):
    """Call tree only: 順序変更 (reordered) per caller, 移動 (moved) per callee (04_call_tree §2.1, §2.2)."""
    by_id = {n["id"]: n for n in nodes}
    # reordered: among callees kept by one caller, those that left the common order
    callers = {e["from"] for e in edges if e["change"] in ("same", "changed")}
    for caller in sorted(callers):
        kept = [e for e in edges if e["from"] == caller and e["change"] in ("same", "changed")]
        old_order = {}
        for (source, target, _), old in old_edges.items():
            if source == caller:
                old_order[target] = old.get("order", 0)
        if len(kept) < 2 or not all(e["to"] in old_order for e in kept):
            continue
        new_seq = [e["to"] for e in sorted(kept, key=lambda e: e.get("order", 0))]
        old_seq = sorted(new_seq, key=lambda t: old_order[t])
        keep = _lcs_keep(old_seq, new_seq)
        for index, target in enumerate(new_seq):
            if index in keep:
                continue
            edge = next(e for e in kept if e["to"] == target)
            old_pos, new_pos = old_seq.index(target) + 1, index + 1
            edge["change"] = "reordered"
            edge["note"] = f"順序変更 {old_pos}→{new_pos}"
            edge["label"] = " ".join(x for x in (edge.get("label", ""), edge["note"]) if x)
            if by_id[target]["change"] == "same":
                by_id[target]["change"] = "reordered"
    # moved: a callee present before and after whose callers are all new
    for node in nodes:
        if node["change"] not in ("same", "changed", "reordered"):
            continue
        before = {e["from"] for e in edges if e["to"] == node["id"] and e["change"] == "removed"}
        stayed = {e["from"] for e in edges if e["to"] == node["id"] and e["change"] not in ("removed", "added")}
        after = {e["from"] for e in edges if e["to"] == node["id"] and e["change"] == "added"}
        if before and after and not stayed:
            node["change"] = "moved"
            names = sorted(by_id[c]["label"] for c in before if c in by_id)
            node["note"] = "移動(旧呼び元: " + ", ".join(names) + ")"
