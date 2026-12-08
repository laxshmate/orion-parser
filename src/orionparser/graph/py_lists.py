"""Lists of what a Python file or project defines, read from the property graph
(docs/specs/python-property-graph-spec.md §18).

    rows = build_py_rows(g, "functions")                    # [{name, kind, file, line, col, type, ...}, ...]
    text = render_py_rows(rows, "csv")                       # json / csv / tsv / markdown

``kind`` is one of ``functions`` (every ``def`` / ``async def``, methods and nested ones; lambdas are no
function here), ``classes``, ``globals`` (names the module's own statements assign), ``imports`` (one row per
imported name), ``calls`` (call sites) and ``all``.

The columns every row has are those of the C lists (``lists.COMMON``): name, kind, file, line, col, type,
storage, definition, refs, callers, callees.  ``type`` is the return annotation of a function and the
annotation of a global; ``storage`` is never set.  ``refs`` is how often the entity is read: the Use nodes
that reach the Var(s) the def / class / assignment binds (through the ``global`` and ``closure`` ref edges of
the functions that use it), plus the calls (``obj.m()``, ``mod.f()``, a call of an imported name in another file) the call layer sends to it.
``callers`` / ``callees`` (functions, classes: callers only) are the numbers of distinct scopes (a def, a
lambda, a class body, ``<module>``) with a direct (certain) call into it / called by it.  Each is given on one
row per entity.  Rows of one kind carry their own columns besides (``qualname``, ``params``, ``bases`` ...).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re
import sys

from . import model as M
from .lists import FORMATS, ListError, render_rows
from .py_views import _Index

KINDS = ("functions", "classes", "globals", "imports", "calls")
PY_EXTRA = ("qualname", "scope", "class", "params", "returns", "decorators", "async", "generator", "bases",
            "metaclass", "keywords", "methods", "class_vars", "assigned_lines", "statement", "module", "imported",
            "alias", "level", "origin", "resolved_file", "type_checking", "caller", "callee", "callee_file",
            "resolved", "certainty", "direct", "targets", "via")
MODULE = "<module>"
PARAM_KINDS = {"posonly": "positional-only", "normal": "positional-or-keyword", "kwonly": "keyword-only",
               "vararg": "var-positional", "kwarg": "var-keyword"}
READS = ("read", "call", "readwrite")
STDLIB = frozenset(getattr(sys, "stdlib_module_names", ()))
_METACLASS = re.compile(r"\s*metaclass\s*=(.*)", re.S)


def _row(data, **fields):
    row = {"name": data.get("name"), "kind": None, "file": data["file"], "line": data["line"], "col": data["col"],
           "type": None, "storage": None, "definition": None, "refs": None, "callers": None, "callees": None}
    row.update(fields)
    return row


class _Facts:
    """What several kinds read from the graph, computed once."""

    def __init__(self, g):
        self.g = g
        self.ix = _Index(g)
        self.nodes = g.nodes
        self._calls = None

    def scope_name(self, node):
        if node is None:
            return None
        data = self.nodes[node]
        return MODULE if data["kind"] == M.FILE else data.get("qualname") or data.get("name")

    def uses_of(self, var):
        """Read accesses reaching ``var`` or a Var that names it through ``global`` / ``closure`` edges."""
        seen, stack, count = {var}, [var], 0
        into = self.ix.into
        while stack:
            current = stack.pop()
            for source, edge in into.get((current, M.REF), ()):
                kind = self.nodes[source]["kind"]
                if kind == M.USE:
                    if edge.get("access") in READS and not self.nodes[source].get("copy_of"):
                        count += 1
                elif kind == M.VAR and edge.get("access") in ("global", "closure") and source not in seen:
                    seen.add(source)
                    stack.append(source)
        return count

    def bound_vars(self, node):
        return [target for target, edge in self.ix.out.get((node, M.REF), ()) if edge.get("access") == "bind"]

    def attribute_calls(self, node):
        """Call nodes that reach ``node`` other than through a Use of its own name in its file: ``obj.m()``,
        ``mod.f()``, and a plain ``f()`` in another file (an imported name; its Use reaches the import's Var)."""
        count = 0
        for call, edge in self.ix.into.get((node, M.CALL_LAYER), ()):
            if edge.get("via") == "argument" or self.nodes[call].get("copy_of"):
                continue
            callee = self.nodes[call].get("callee") or ""
            if not callee.isidentifier() or self.nodes[call]["file"] != self.nodes[node]["file"]:
                count += 1
        return count

    @property
    def calls(self):
        """[(Call node, owner scope node)] in source order."""
        if self._calls is None:
            owner = self.ix.owner
            found = [(n, owner.get(n)) for n, d in self.nodes(data=True) if d["kind"] == M.CALL and not d.get("copy_of")]
            found.sort(key=lambda item: (self.nodes[item[0]]["file"], self.nodes[item[0]]["line"],
                                         self.nodes[item[0]]["col"], -self.nodes[item[0]]["end_line"],
                                         -self.nodes[item[0]]["end_col"]))
            self._calls = found
        return self._calls

    def call_tables(self):
        """({scope: set of Func / Type it calls directly}, {Func / Type: set of scopes calling it directly})."""
        callees, callers = defaultdict(set), defaultdict(set)
        for call, owner in self.calls:
            if owner is None:
                continue
            for target, edge in self.ix.out.get((call, M.CALL_LAYER), ()):
                if edge.get("via") == "argument" or edge.get("certainty") != M.CERTAIN:
                    continue
                if self.nodes[target]["kind"] in (M.FUNC, M.TYPE):
                    callees[owner].add(target)
                    callers[target].add(owner)
        return callees, callers


def _scope_nodes(g, facts, kind):
    for node, data in g.nodes(data=True):
        if data.get("copy_of") or data.get("scope_key") is None:
            continue
        if kind == "function" and data["kind"] == M.FUNC and not data.get("is_lambda"):
            yield node, data
        elif kind == "class" and data["kind"] == M.TYPE and data.get("category") == "class":
            yield node, data


def _params(facts, func):
    found = []
    for role, index, var in facts.ix.children.get(func, ()):
        if role == "param":
            found.append((index, var))
    out = []
    for _, var in sorted(found):
        data = facts.nodes[var]
        out.append({"name": data.get("written", data["name"]), "kind": PARAM_KINDS.get(data.get("param_kind"), data.get("param_kind")),
                    "default": data.get("default"), "annotation": data.get("annotation")})
    return out


def _function_rows(g, facts):
    callees, callers = facts.call_tables()
    rows = []
    for node, data in _scope_nodes(g, facts, "function"):
        refs = sum(facts.uses_of(v) for v in facts.bound_vars(node)) + facts.attribute_calls(node)
        qualname = data["qualname"]
        owner = qualname.rsplit(".", 1)[0] if data.get("is_method") and "." in qualname else None
        row = _row(data, kind="method" if data.get("is_method") else "function", type=data.get("returns"),
                   definition="definition", refs=refs, callers=len(callers.get(node, ())),
                   callees=len(callees.get(node, ())), qualname=qualname, **{"class": owner},
                   scope=_enclosing(facts, node), params=_params(facts, node), returns=data.get("returns"),
                   decorators=list(data.get("decorators") or ()), generator=bool(data.get("is_generator")))
        row["async"] = bool(data.get("is_async"))
        rows.append(row)
    return rows


def _enclosing(facts, node):
    """The scope a def / class statement is in (``<module>`` at top level): the scope whose region holds it."""
    return facts.scope_name(facts.ix.owner.get(node)) or MODULE


def _class_rows(g, facts):
    callees, callers = facts.call_tables()
    methods, class_vars = Counter(), defaultdict(list)
    owner = facts.ix.owner
    for node, data in g.nodes(data=True):
        if data["kind"] == M.FUNC and data.get("is_method") and not data.get("copy_of") and not data.get("is_lambda"):
            methods[owner.get(node)] += 1          # the class body that holds the def (not its qualname: twins)
        elif data["kind"] == M.VAR and data.get("assigned_at") and data.get("role") == "classvar":
            class_vars[(data["file"], data["scope"])].append((data["assigned_at"][0][:2], data["assigned_at"][0][4]))
    rows = []
    for node, data in _scope_nodes(g, facts, "class"):
        qualname = data["qualname"]
        metaclass, keywords = None, []
        for text in data.get("keywords") or ():
            found = _METACLASS.fullmatch(text)
            if found and metaclass is None:
                metaclass = found.group(1).strip()
            else:
                keywords.append(text)
        names = [name for _, name in sorted(class_vars.get((data["file"], data["scope_key"]), ()),
                                            key=lambda item: (item[0][0], item[1]))]
        refs = sum(facts.uses_of(v) for v in facts.bound_vars(node)) + facts.attribute_calls(node)
        rows.append(_row(data, kind="class", definition="definition", refs=refs,
                         callers=len(callers.get(node, ())), qualname=qualname, scope=_enclosing(facts, node),
                         bases=list(data.get("bases") or ()), metaclass=metaclass, keywords=keywords,
                         decorators=list(data.get("decorators") or ()), methods=methods[node],
                         class_vars=names))
    return rows


def _global_rows(g, facts):
    rows = []
    modules = {data["file"]: data["scope_key"] for _, data in g.nodes(data=True) if data["kind"] == M.FILE}
    for node, data in g.nodes(data=True):
        if data["kind"] != M.VAR or not data.get("assigned_at") or modules.get(data["file"]) != data.get("scope"):
            continue
        sites = data["assigned_at"]
        first = sites[0]
        annotation = next((s[3] for s in sites if s[3] is not None), None)
        row = _row({"name": data["name"], "file": data["file"], "line": first[0], "col": first[1]}, kind="global",
                   type=annotation, definition="definition", refs=facts.uses_of(node),
                   assigned_lines=sorted({s[0] for s in sites}))
        rows.append(row)
    return rows


def _import_rows(g, facts):
    files = {}
    for node, data in g.nodes(data=True):
        if data["kind"] == M.FILE:
            files[data["file"]] = node
    # include edges of one file: line -> [(target, names)]
    edges = defaultdict(lambda: defaultdict(list))
    for source, target, edge in g.edges(data=True):
        if edge["layer"] == M.INCLUDE and g.nodes[source]["kind"] == M.FILE:
            edges[source][edge["line"]].append((target, [n[0] for n in edge.get("names") or ()]))
    owner = facts.ix.owner
    rows = []
    for node, data in g.nodes(data=True):
        if data["kind"] != "Import" or data.get("copy_of"):
            continue
        by_line = edges[files.get(data["file"])][data["line"]] if data["file"] in files else []
        scope = facts.scope_name(owner.get(node)) or MODULE
        statement = "import" if data["module"] is None else "from"
        for name, alias in data["names"]:
            if statement == "import":
                module, imported = name, None
                bound = alias or name.split(".")[0]
            else:
                module, imported = "." * data["level"] + data["module"], name
                bound = alias or name
            candidates = [t for t, names in by_line if (name in names if statement == "from" else names == [name])]
            target = None
            if statement == "from" and len(candidates) > 1:
                target = next((t for t in candidates if g.nodes[t].get("module") == _join(g, node, data, name)),
                              candidates[0])
            elif candidates:
                target = candidates[0]
            if target is not None and g.nodes[target]["kind"] == M.FILE:
                resolved, origin = g.nodes[target]["file"], "project"
            else:
                resolved = None
                top = (module.lstrip(".") or name).split(".")[0]
                origin = "relative" if data["level"] else "stdlib" if top in STDLIB else "external"
            row = _row({"name": bound, "file": data["file"], "line": data["line"], "col": data["col"]}, kind="import",
                       scope=scope, statement=statement, module=module, imported=imported, alias=alias,
                       level=data["level"], origin=origin, resolved_file=resolved)
            if data.get("type_checking"):
                row["type_checking"] = True
            rows.append(row)
    return rows


def _join(g, node, data, name):
    """The dotted name of ``from <module> import <name>`` when ``name`` is a submodule (relative levels resolved
    against the file's module)."""
    file_node = next((n for n, d in g.nodes(data=True) if d["kind"] == M.FILE and d["file"] == data["file"]), None)
    module = g.nodes[file_node].get("module") if file_node else None
    if module is None:
        return None
    package = module if g.nodes[file_node].get("is_package") else module.rpartition(".")[0]
    parts = package.split(".") if package else []
    if data["level"]:
        parts = parts[:len(parts) - (data["level"] - 1)] if data["level"] > 1 else parts
    if data["module"]:
        parts = parts + [data["module"]]
    return ".".join(parts + [name])


def _call_rows(g, facts):
    rows = []
    nodes = g.nodes
    for call, owner in facts.calls:
        data = nodes[call]
        edges = [(t, e) for t, e in facts.ix.out.get((call, M.CALL_LAYER), ()) if e.get("via") != "argument"]
        certain = [t for t, e in edges if e.get("certainty") == M.CERTAIN]
        targets = []
        for target, _ in edges:
            tdata = nodes[target]
            name = tdata.get("qualname") or tdata.get("name")
            if name and name not in targets:
                targets.append(name)
        first = next((t for t in certain if nodes[t]["kind"] in (M.FUNC, M.TYPE)), None)
        certainty = None
        if edges:
            order = {M.CERTAIN: 0, M.CANDIDATE: 1, M.UNRESOLVED_CALL: 2}
            certainty = min((e.get("certainty") for _, e in edges), key=lambda c: order.get(c, 3))
        callee = data.get("callee")
        row = _row(data, kind="call", name=callee, caller=facts.scope_name(owner), callee=callee,
                   resolved=data.get("resolved"), certainty=certainty, direct=bool(certain),
                   targets=targets, callee_file=nodes[first]["file"] if first is not None else None)
        vias = sorted({e.get("via") for _, e in edges if e.get("via")})
        if vias:
            row["via"] = "; ".join(vias)
        rows.append(row)
    return rows


def build_py_rows(g, kind):
    """The rows of ``kind`` ('all' = every kind in turn), in source order."""
    if kind == "all":
        facts = _Facts(g)
        rows = []
        for one in KINDS:
            rows += _rows_of(g, facts, one)
        return rows
    if kind not in KINDS:
        raise ListError(f"unknown kind {kind!r} for Python: choose one of {', '.join(KINDS + ('all',))}")
    return _rows_of(g, _Facts(g), kind)


def _rows_of(g, facts, kind):
    builder = {"functions": _function_rows, "classes": _class_rows, "globals": _global_rows,
               "imports": _import_rows, "calls": _call_rows}[kind]
    rows = builder(g, facts)
    rows.sort(key=lambda r: (r["file"], r["line"], r["col"] or 0, r["name"] or ""))
    return rows


def render_py_rows(rows, fmt="json"):
    return render_rows(rows, fmt, extra=PY_EXTRA)


def columns_of_py(rows):
    from .lists import columns_of
    return columns_of(rows, PY_EXTRA)


__all__ = ("KINDS", "FORMATS", "ListError", "PY_EXTRA", "build_py_rows", "columns_of_py", "render_py_rows")
