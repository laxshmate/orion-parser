"""Lists of what a JavaScript file or folder defines, read from the property graph
(docs/specs/javascript-property-graph-spec.md §14.1).

    rows = build_js_rows([g, …], "functions")                # [{name, kind, file, line, col, type, ...}, ...]
    text = render_js_rows(rows, "csv")                       # json / csv / tsv / markdown

``kind`` is one of ``functions`` (every function that is written, methods and anonymous ones too), ``classes``,
``globals`` (the ``var`` / ``let`` / ``const`` of the file's top level), ``imports`` (one row per name an ``import``,
``require("…")`` or ``import("…")`` takes; one without a name when it takes none), ``exports`` (one row per exported
name), ``calls`` and ``all``.

The columns every row has are those of the C lists (``lists.COMMON``).  ``type`` and ``storage`` are never set.
``refs`` is how often the name is read or called in the file (functions and classes: the names they are bound to;
none when they have none, e.g. methods).  Which function a call reaches is not resolved yet (stage J6): ``callers``,
``callees``, ``resolved`` and ``certainty`` are null, and files are not joined (stage J7): ``resolved_file`` is null.
"""
from __future__ import annotations

from collections import defaultdict

from . import js_model as J
from . import model as M
from .lists import ANONYMOUS, FORMATS, ListError, columns_of, render_rows

KINDS = ("functions", "classes", "globals", "imports", "exports", "calls")
JS_EXTRA = ("qualname", "func_kind", "scope", "class", "params", "async", "generator", "static", "bases", "methods",
            "fields", "decl_kind", "mutable", "statement", "module", "imported", "alias", "local", "origin",
            "resolved_file", "caller", "callee", "call_kind", "optional", "conditional", "resolved", "certainty", "doc")
MODULE = "<module>"
READS = (J.A_READ, J.A_READWRITE, J.A_CALL)
METHODS = (J.F_METHOD, J.F_GETTER, J.F_SETTER, J.F_CONSTRUCTOR)
# require("module").builtinModules of Node 24.20.0; the ones that need "node:" are known by it
BUILTIN_MODULES = frozenset("""
    _http_agent _http_client _http_common _http_incoming _http_outgoing _http_server _stream_duplex
    _stream_passthrough _stream_readable _stream_transform _stream_wrap _stream_writable _tls_common _tls_wrap assert
    assert/strict async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns
    dns/promises domain events fs fs/promises http http2 https inspector inspector/promises module net os path
    path/posix path/win32 perf_hooks process punycode querystring readline readline/promises repl stream
    stream/consumers stream/promises stream/web string_decoder sys timers timers/promises tls trace_events tty url
    util util/types v8 vm wasi worker_threads zlib
""".split())


class Facts:
    """What several kinds read from the graph of one file, computed once."""

    def __init__(self, g):
        self.g = g
        self.nodes = g.nodes
        self.parent = {}
        self.children = defaultdict(list)
        self.reads = defaultdict(int)           # Var → reads and calls of it
        self.bound = defaultdict(list)          # node → the Vars it binds
        self.binders = defaultdict(list)        # Var → the nodes that bind it
        for u, v, data in g.edges(data=True):
            if data["layer"] == M.AST:
                self.parent[v] = u
                self.children[u].append(v)
            elif data["layer"] == M.REF:
                if data["access"] == J.A_BIND:
                    self.bound[u].append(v)
                    self.binders[v].append(u)
                elif data["access"] in READS and not self.nodes[u].get("export"):
                    self.reads[v] += 1

    def of(self, *kinds):
        """The nodes of these kinds in source order."""
        found = [(d["range"][0], -d["range"][1], i, n) for i, (n, d) in enumerate(self.nodes(data=True))
                 if d["kind"] in kinds]
        return [n for _, _, _, n in sorted(found)]

    def scope(self, node, kinds=(M.FUNC, M.TYPE)):
        """The function (or class) a node is written in, None for the file."""
        node = self.parent.get(node)
        while node is not None and self.nodes[node]["kind"] not in kinds:
            node = self.parent.get(node)
        return node

    def scope_name(self, node, kinds=(M.FUNC, M.TYPE)):
        found = self.scope(node, kinds)
        return MODULE if found is None else self.nodes[found]["qualname"]

    def is_written(self, func):
        """A function of the source, not a field's initializer or a static block."""
        return self.nodes[func]["func_kind"] not in (J.F_FIELD, J.F_STATIC)

    def names_of(self, node):
        """The Vars a function or class is known by: its declaration's, or that of ``const f = () => …``."""
        found = [v for v in self.bound.get(node, ()) if self.nodes[v]["decl_kind"] != J.D_PARAM]
        up = self.parent[node]
        if self.nodes[up].get("scope_kind") == J.S_FN_NAME:
            node, up = up, self.parent[up]
        data = self.nodes[up]
        if data["kind"] == M.OPE and data["type"] == J.OPE_ASSIGN and data.get("declared") and not any(
                self.nodes[c]["type"] == J.OPE_PATTERN for c in self.children[up] if self.nodes[c]["kind"] == M.OPE):
            found += self.bound.get(up, ())
        elif data["kind"] == J.EXPORT and data["form"] == J.E_DEFAULT:
            found += self.bound.get(up, ())
        return found

    def refs(self, node):
        names = self.names_of(node)
        return sum(self.reads[v] for v in names) if names else None


def _row(data, **fields):
    row = {"name": data.get("name"), "kind": None, "file": data["file"], "line": data["line"], "col": data["col"],
           "type": None, "storage": None, "definition": None, "refs": None, "callers": None, "callees": None}
    row.update(fields)
    return row


def _function_rows(facts):
    rows = []
    for node in facts.of(M.FUNC):
        data = facts.nodes[node]
        if not facts.is_written(node):
            continue
        owner = facts.scope(node)
        in_class = data["func_kind"] in METHODS and owner is not None and facts.nodes[owner]["kind"] == M.TYPE
        row = _row(data, name=data["name"] or ANONYMOUS, kind="method" if data["func_kind"] in METHODS else "function",
                   definition="definition", refs=facts.refs(node), qualname=data["qualname"],
                   func_kind=data["func_kind"], scope=facts.scope_name(node),
                   params=list(data["params"]), generator=data["is_generator"], static=data["is_static"],
                   doc=data["doc"] or None)
        row["class"] = facts.nodes[owner]["qualname"] if in_class else None
        row["async"] = data["is_async"]
        rows.append(row)
    return rows


def _class_rows(facts):
    rows = []
    for node in facts.of(M.TYPE):
        data = facts.nodes[node]
        members = [facts.nodes[c] for c in facts.children[node]]
        fields = sorted((d["range"][0], d["name"]) for d in members
                        if d["kind"] == M.OPE and d.get("declared") == J.FIELD)
        rows.append(_row(data, name=data["name"] or ANONYMOUS, kind="class", definition="definition",
                         refs=facts.refs(node), qualname=data["qualname"], scope=facts.scope_name(node),
                         bases=[data["extends"]] if data["extends"] is not None else [],
                         methods=sum(1 for d in members if d["kind"] == M.FUNC and d["func_kind"] in METHODS),
                         fields=[name for _, name in fields], doc=data["doc"] or None))
    return rows


def _global_rows(facts):
    rows = []
    file = next(n for n, d in facts.nodes(data=True) if d["kind"] == M.FILE)
    for node in facts.of(M.VAR):
        data = facts.nodes[node]
        if data["scope"] != file or data.get("annexb"):
            continue
        binders = [facts.nodes[n] for n in facts.binders[node]]
        declared = [d["declared"] for d in binders if d["kind"] == M.OPE]
        if declared and not any(d["kind"] == M.FUNC for d in binders):
            rows.append(_row(data, kind="global", definition="definition", refs=facts.reads[node],
                             decl_kind=declared[0], mutable=data["mutable"]))
    return rows


def origin_of(module):
    """Where a module specifier leads, as far as its spelling says."""
    if module is None:
        return None
    if module in (".", "..") or module.startswith(("./", "../", "/")):
        return "relative"
    if module.startswith("node:") or module in BUILTIN_MODULES:
        return "builtin"
    return "package-imports" if module.startswith("#") else "external"


def _import_rows(facts):
    rows = []
    for node in facts.of(J.IMPORT):
        data = facts.nodes[node]
        for imported, local in data["names"] or ((None, None),):
            rows.append(_row(data, name=local, kind="import", scope=facts.scope_name(node), statement=data["form"],
                             module=data["module"], imported=imported,
                             alias=local if imported not in (None, "*", "default", local) else None,
                             origin=origin_of(data["module"]), resolved_file=None))
    return rows


def _export_rows(facts):
    return [_row(facts.nodes[node], name=name, kind="export", local=local, statement=facts.nodes[node]["form"],
                 module=facts.nodes[node]["module"])
            for node in facts.of(J.EXPORT) for local, name in facts.nodes[node]["names"]]


def _call_rows(facts):
    rows = []
    for node in facts.of(M.CALL):
        data = facts.nodes[node]
        rows.append(_row(data, name=data["callee"], kind="call", caller=facts.scope_name(node, (M.FUNC,)),
                         callee=data["callee"], call_kind=data["call_kind"], optional=data["optional"],
                         conditional=data["conditional"], resolved=data["resolved"], certainty=None))
    return rows


_BUILDERS = {"functions": _function_rows, "classes": _class_rows, "globals": _global_rows, "imports": _import_rows,
             "exports": _export_rows, "calls": _call_rows}


def build_js_rows(graphs, kind):
    """The rows of ``kind`` ('all' = every kind in turn) of the graphs of some files, file by file in source order."""
    if kind != "all" and kind not in KINDS:
        raise ListError(f"unknown kind {kind!r} for JavaScript: choose one of {', '.join(KINDS + ('all',))}")
    facts = [Facts(g) for g in graphs]
    return [row for one in (KINDS if kind == "all" else (kind,)) for f in facts for row in _BUILDERS[one](f)]


def render_js_rows(rows, fmt="json"):
    return render_rows(rows, fmt, extra=JS_EXTRA)


def columns_of_js(rows):
    return columns_of(rows, JS_EXTRA)


__all__ = ("KINDS", "FORMATS", "ListError", "JS_EXTRA", "build_js_rows", "columns_of_js", "render_js_rows")
