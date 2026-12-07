"""Python property graph → the shapes of the legacy analysis (``analysis/*.py``).

The command ``analyze``, the GUI and the VS Code bridge read the call tree / data flow / symbols (and the GUI
the flowchart, DFD and class diagram) in the shapes the legacy analysis made in April.  This module makes
those shapes from the property graph (python-property-graph-spec.md), so every consumer keeps its keys while
the facts come from the graph (real lines, every call, every binding, CPython's scope rules).  What only the
graph knows goes into new keys (``call_details``, ``function_details``, ``qualname``, ``col`` …).

Naming conventions of the legacy shapes (kept as they were; ``tools/conformance/check_py_analyze_migration.py``
derives the same names from CPython's ``ast`` / ``symtable`` to judge both engines):

* call tree: a def directly in a class is ``Class.method`` (the innermost class), any other def its bare name;
  the caller of a call is the innermost enclosing def (class bodies, lambdas and comprehensions are
  transparent), else ``<module>``; the callee is the spelling of ``func`` (``a.b.c``; an attribute of a
  call / subscript keeps only the attribute name); calls whose ``func`` is no name / attribute are not listed.
* data flow: variables ``<scope>.<name>`` per symbol table (``<module>``; a def ``f`` at the top, ``f.g``
  inside ``f``; a class ``<module>.C``; its methods ``<module>.C.m``; a lambda ``….<lambda>``; a generator
  expression ``….<genexpr>``); ``definitions`` / ``usages`` are the lines of the bindings / reads.
  ``flows`` are ``[source, target, scope]`` from the names an assignment statement reads to the names it binds.
* symbols: a class body's scope is the bare class name, a def's ``<scope>.<name>`` (bare at the top).
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from . import model as M
from . import py_model as P

ENGINES = ("graph", "legacy")
_DEF_ACCESS = ("write", "readwrite", "bind", "annotate")
_USE_ACCESS = ("read", "readwrite", "call")


# =============================================================================================
# index: tables, names
# =============================================================================================
class LegacyIndex:
    """Ast children, the symbol table each node is evaluated in, and the legacy names of the scopes."""

    def __init__(self, g):
        self.g = g
        self.children = defaultdict(list)
        self.parent = {}
        self.out = defaultdict(list)
        self.into = defaultdict(list)
        for u, v, data in g.edges(data=True):
            layer = data["layer"]
            if layer == M.AST:
                self.children[u].append((data["role"], data.get("index", 0), v))
                self.parent[v] = u
            else:
                self.out[(u, layer)].append((v, data))
                self.into[(v, layer)].append((u, data))
        for key in self.children:
            self.children[key].sort(key=lambda item: (item[1], self._pos(item[2])))
        self.files = [n for n, d in g.nodes(data=True) if d["kind"] == M.FILE]
        self.table = {}                     # node -> the scope node (table) it is evaluated in
        self.postponed = set()              # nodes in annotations under ``from __future__ import annotations``
        self.scope_parent = {}              # scope node -> enclosing scope node
        self.scope_by_key = {}
        for node, data in g.nodes(data=True):
            if data.get("scope_key") and not data.get("copy_of"):
                self.scope_by_key[data["scope_key"] + "@" + data["file"]] = node
        for file in self.files:
            self._assign(file)
        self._df, self._sym, self._ct = {}, {}, {}

    def _pos(self, node):
        data = self.g.nodes[node]
        return (data["line"], data.get("col", 0), -data.get("end_line", 0), -data.get("end_col", 0))

    def position(self, node):
        data = self.g.nodes[node]
        return (data["file"], data["line"], data.get("col", 0), -data.get("end_line", 0), -data.get("end_col", 0))

    def child(self, node, role):
        return next((v for r, _, v in self.children[node] if r == role), None)

    def kids(self, node, role=None):
        return [v for r, _, v in self.children[node] if role is None or r == role]

    # -- tables ------------------------------------------------------------------------------
    def is_table(self, node):
        data = self.g.nodes[node]
        kind = data["kind"]
        if kind in (M.FILE, M.FUNC):
            return True
        if kind == M.TYPE:
            return data.get("category") == "class"
        if kind == M.OPE and data.get("type") == "Comprehension":
            return data.get("name") == "genexpr"           # PEP 709: list / set / dict comprehensions are inlined
        if kind == M.BLOCK and data.get("scope_kind"):
            return True
        return False

    def _future_annotations(self, file):
        for _, _, stmt in self.children[file]:
            for _, _, kid in self.children[stmt]:
                data = self.g.nodes[kid]
                if data["kind"] == P.IMPORT and data.get("module") == "__future__" and \
                        any(name == "annotations" for name, _ in data.get("names") or ()):
                    return True
        return False

    def _assign(self, file):
        """The table of every node (CPython's symtable.c: decorators, defaults, annotations, bases in the
        enclosing scope — or the PEP 695 type parameters' scope —, a generator's first iterable outside it)."""
        g = self.g
        future = self._future_annotations(file)
        self.table[file] = file
        stack = [(file, file, False)]
        while stack:
            node, table, postponed = stack.pop()
            data = g.nodes[node]
            if postponed:
                self.postponed.add(node)
            own = table
            if node != file and self.is_table(node):
                parent = table
                if data.get("scope_kind") == "type alias" and g.nodes[parent].get("scope_kind") == "type params":
                    parent = self.scope_parent.get(parent, parent)     # named through the type parameters
                self.scope_parent[node] = parent
                own = node
            kind = data["kind"]
            type_params = self.child(node, "type_params") if kind in (M.FUNC, M.TYPE) else None
            first_generator = None
            if kind == M.OPE and data.get("type") == "Comprehension" and own is node:
                gens = self.kids(node, "generator")
                first_generator = gens[0] if gens else None
            for role, _, kid in self.children[node]:
                if kid in self.table:
                    continue
                kid_table = own
                if role == "type_params":
                    kid_table = table
                elif own is node and node != file:
                    if kind == M.FUNC and role in ("default", "decorator"):
                        kid_table = table
                    elif kind == M.FUNC and role in ("annotation", "returns"):
                        kid_table = type_params or table
                    elif kind == M.TYPE and role == "decorator":
                        kid_table = table
                    elif kind == M.TYPE and role in ("base", "keyword"):
                        kid_table = type_params or table
                kid_postponed = postponed or (future and role in ("annotation", "returns"))
                self.table[kid] = kid_table
                if kid == first_generator:
                    # the first iterable of a generator expression is evaluated in the enclosing scope
                    for r2, _, it in self.children[kid]:
                        if r2 == "iter" and it not in self.table:
                            self.table[it] = table
                            stack.append((it, table, kid_postponed))
                stack.append((kid, kid_table, kid_postponed))

    def table_of_var(self, var):
        data = self.g.nodes[var]
        return self.scope_by_key.get(f"{data.get('scope')}@{data['file']}")

    # -- names ---------------------------------------------------------------------------------
    def kind_of(self, scope):
        data = self.g.nodes[scope]
        if data["kind"] == M.FILE:
            return "module"
        if data["kind"] == M.FUNC:
            return "lambda" if data.get("is_lambda") else "def"
        if data["kind"] == M.TYPE:
            return "class"
        if data["kind"] == M.OPE:
            return "genexpr"
        return "typeparams"

    def short_name(self, scope):
        data = self.g.nodes[scope]
        kind = self.kind_of(scope)
        if kind == "lambda":
            return "<lambda>"
        if kind == "genexpr":
            return "<genexpr>"
        if kind == "typeparams":
            return (data.get("qualname") or "").rsplit(".", 1)[-1] or "<type params>"
        return data.get("name") or ""

    def df_scope(self, scope):
        """The legacy data-flow scope string of a table."""
        found = self._df.get(scope)
        if found is not None:
            return found
        kind = self.kind_of(scope)
        if kind == "module":
            text = "<module>"
        else:
            parent = self.df_scope(self.scope_parent[scope])
            name = self.short_name(scope)
            if kind == "class":
                text = f"{parent}.{name}"
            else:
                text = name if parent == "<module>" else f"{parent}.{name}"
        self._df[scope] = text
        return text

    def sym_scope(self, scope):
        """The legacy symbols scope string of a table (a class body: its bare name)."""
        found = self._sym.get(scope)
        if found is not None:
            return found
        kind = self.kind_of(scope)
        if kind == "module":
            text = "<module>"
        elif kind == "class":
            text = self.short_name(scope)
        else:
            parent = self.sym_scope(self.scope_parent[scope])
            name = self.short_name(scope)
            text = name if parent == "<module>" else f"{parent}.{name}"
        self._sym[scope] = text
        return text

    def ct_name(self, func):
        """The legacy call-tree name of a def: ``Class.method`` directly in a class, else the bare name."""
        found = self._ct.get(func)
        if found is not None:
            return found
        data = self.g.nodes[func]
        parent = self.table.get(func)
        name = data.get("name") or ""
        if parent is not None and self.kind_of(parent) == "class":
            name = f"{self.g.nodes[parent].get('name')}.{name}"
        self._ct[func] = name
        return name

    def caller_def(self, node):
        """The innermost enclosing def (not lambda) of a node's table, or the File."""
        scope = self.table.get(node)
        while scope is not None and self.kind_of(scope) not in ("module", "def"):
            scope = self.scope_parent.get(scope)
        return scope

    def caller_name(self, node):
        scope = self.caller_def(node)
        if scope is None or self.kind_of(scope) == "module":
            return "<module>"
        return self.ct_name(scope)

    def unmangle(self, name, scope):
        """CPython's private-name mangling undone (``_C__x`` → ``__x`` inside class C)."""
        if not name.startswith("_") or "__" not in name:
            return name
        node = scope
        while node is not None and self.kind_of(node) != "class":
            node = self.scope_parent.get(node)
        if node is None:
            return name
        cls = (self.g.nodes[node].get("name") or "").lstrip("_")
        prefix = f"_{cls}"
        if cls and name.startswith(prefix + "__"):
            return name[len(prefix):]
        return name

    def spelling(self, node):
        """The legacy spelling of an expression (``_resolve_callee`` / ``_extract_target_name``)."""
        if node is None:
            return None
        data = self.g.nodes[node]
        if data["kind"] == M.USE:
            return data.get("name")
        if data["kind"] == M.OPE and data.get("type") == "Attribute":
            base = self.spelling(self.child(node, "base"))
            attr = data.get("name") or ""
            return f"{base}.{attr}" if base else attr
        return None

    def docstring(self, scope):
        """The docstring of a def / class body (the string's value, stripped as the legacy analysis did)."""
        body = self.child(scope, "body")
        if body is None:
            return None
        first = next(iter(self.kids(body, "body")), None)
        if first is None:
            return None
        data = self.g.nodes[first]
        if data["kind"] != M.STR or data.get("bytes"):
            return None
        value = data.get("value")
        if not isinstance(value, str):
            return None
        return value.strip()        # as the legacy analysis (it stripped the source text between the quotes)

    def nodes_of_file(self, file, kinds):
        fdata = self.g.nodes[file]["file"]
        out = [n for n, d in self.g.nodes(data=True)
               if d["kind"] in kinds and d["file"] == fdata and not d.get("copy_of")]
        return sorted(out, key=self.position)


# =============================================================================================
# the three analyze shapes
# =============================================================================================
def _file_of(ix, path):
    """The File node of a path (one file graph: its only File)."""
    if path is None or len(ix.files) == 1:
        return ix.files[0] if ix.files else None
    want = Path(path).resolve()
    for file in ix.files:
        data = ix.g.nodes[file]
        try:
            if Path(data.get("path") or data["file"]).resolve() == want:
                return file
        except OSError:
            continue
    return None


def call_tree(ix, file):
    """``{"functions", "calls", "function_details", "call_details"}`` of one file."""
    g = ix.g
    functions, details = [], []
    for func in ix.nodes_of_file(file, (M.FUNC,)):
        data = g.nodes[func]
        lam = bool(data.get("is_lambda"))
        if not lam:
            functions.append(ix.ct_name(func))
        details.append({"name": None if lam else ix.ct_name(func), "qualname": data.get("qualname"),
                        "kind": "lambda" if lam else ("method" if data.get("is_method") else "function"),
                        "line": data["line"], "col": data.get("col"), "end_line": data.get("end_line"),
                        "is_async": bool(data.get("is_async")), "is_generator": bool(data.get("is_generator")),
                        "decorators": list(data.get("decorators") or ()), "doc": data.get("doc") or "",
                        "complexity": data.get("complexity")})
    calls, call_details = [], []
    for call in ix.nodes_of_file(file, (M.CALL,)):
        data = g.nodes[call]
        caller = ix.caller_name(call)
        callee = ix.spelling(ix.child(call, "callee"))
        if callee is not None:
            calls.append((caller, callee))
        scope = ix.table.get(call)
        targets = []
        for target, edge in ix.out.get((call, M.CALL_LAYER), []):
            tdata = g.nodes[target]
            certainty = edge.get("certainty") or M.CERTAIN
            if tdata["kind"] == M.UNRESOLVED:
                certainty = "unresolved"
            item = {"kind": tdata["kind"], "qualname": tdata.get("qualname") or tdata.get("name"),
                    "certainty": certainty, "via": edge.get("via") or "", "file": tdata.get("file")}
            if tdata["kind"] == M.FUNC and not tdata.get("is_lambda"):
                item["name"] = ix.ct_name(target)
            if tdata["kind"] == M.UNRESOLVED:
                item["reason"] = tdata.get("reason", "")
                if tdata.get("external_module"):
                    item["external_module"] = tdata["external_module"]
            targets.append(item)
        if not targets:
            certainty = "builtin" if data.get("resolved") == P.R_BUILTIN else "unresolved"
        elif any(t["certainty"] == M.CERTAIN for t in targets if t["via"] != "argument"):
            certainty = M.CERTAIN
        elif any(t["certainty"] == M.CANDIDATE for t in targets if t["via"] != "argument"):
            certainty = M.CANDIDATE
        else:
            certainty = "unresolved"
        call_details.append({"caller": caller, "caller_qualname": _qualname(ix, scope), "callee": callee,
                             "text": data.get("callee") or "", "line": data["line"], "col": data.get("col"),
                             "resolved": data.get("resolved"), "certainty": certainty, "targets": targets})
    return {"functions": functions, "calls": calls, "function_details": details, "call_details": call_details}


def _qualname(ix, scope):
    if scope is None:
        return "<module>"
    data = ix.g.nodes[scope]
    if data["kind"] == M.FILE:
        return "<module>"
    return data.get("qualname") or data.get("name") or ""


def _bound_import_names(data):
    out = []
    for name, asname in data.get("names") or ():
        if name == "*":
            continue
        if asname:
            out.append(asname)
        elif data.get("module") is None and int(data.get("level") or 0) == 0:
            out.append(name.split(".", 1)[0])          # import a.b binds a
        else:
            out.append(name)
    return out


def _target_uses(ix, node, out):
    """Use nodes a target binds (through tuple / list displays and starred), not attributes / subscripts."""
    if node is None:
        return
    data = ix.g.nodes[node]
    if data["kind"] == M.USE:
        out.append(node)
    elif data["kind"] == M.OPE and data.get("type") in ("Display", "Starred"):
        for kid in ix.kids(node):
            _target_uses(ix, kid, out)


def _subtree(ix, node):
    out, stack = [], [node]
    while stack:
        n = stack.pop()
        out.append(n)
        stack.extend(ix.kids(n))
    return out


def data_flow(ix, file):
    """``{"variables", "flows"}`` of one file (plus ``dfg`` def→use edges with lines)."""
    g = ix.g
    fdata = g.nodes[file]["file"]
    variables = {}
    deletions = []

    def entry(scope, name):
        key = f"{ix.df_scope(scope)}.{name}"
        item = variables.get(key)
        if item is None:
            item = variables[key] = {"name": name, "scope": ix.df_scope(scope), "definitions": [], "usages": []}
        return item

    for node, data in g.nodes(data=True):
        if data["file"] != fdata or data.get("copy_of"):
            continue
        kind = data["kind"]
        if kind == M.USE:
            scope = ix.table.get(node)
            access = data.get("access")
            refs = ix.out.get((node, M.REF), ())
            if scope is None or not refs:
                continue
            if node in ix.postponed or all(g.nodes[t].get("postponed") for t, _ in refs):
                continue        # an annotation under ``from __future__ import annotations``: never evaluated
            if access in ("del",):
                deletions.append((scope, data["name"], data["line"]))
                continue
            if access not in _DEF_ACCESS and access not in _USE_ACCESS:
                continue
            item = entry(scope, data["name"])
            if access in _DEF_ACCESS:
                item["definitions"].append(data["line"])
            if access in _USE_ACCESS:
                item["usages"].append(data["line"])
        elif kind == M.VAR and data.get("binding") is not None and (
                data.get("role") == "param" or "type_param" in (data.get("flags") or "").split("+")):
            scope = ix.table_of_var(node)
            if scope is None or data["name"].startswith("."):
                continue
            entry(scope, ix.unmangle(data["name"], scope))["definitions"].append(data["line"])
        elif kind in (M.FUNC, M.TYPE) and not data.get("is_lambda"):
            scope = ix.table.get(node)
            if scope is not None:
                entry(scope, data["name"])["definitions"].append(data["line"])
        elif kind == P.IMPORT:
            scope = ix.table.get(node)
            if scope is not None:
                for name in _bound_import_names(data):
                    entry(scope, name)["definitions"].append(data["line"])
    for scope, name, line in deletions:        # ``del x``: neither a binding nor a read
        key = f"{ix.df_scope(scope)}.{name}"
        if key in variables:
            variables[key].setdefault("deletions", []).append(line)
    for item in variables.values():
        item["definitions"].sort()
        item["usages"].sort()
        if "deletions" in item:
            item["deletions"].sort()
    # Var attributes of the symbol table (role, binding) where one matches
    for node, data in g.nodes(data=True):
        if data["kind"] != M.VAR or data["file"] != fdata or data.get("binding") is None:
            continue
        scope = ix.table_of_var(node)
        if scope is None:
            continue
        key = f"{ix.df_scope(scope)}.{ix.unmangle(data['name'], scope)}"
        if key in variables and "role" not in variables[key]:
            variables[key]["role"] = data.get("role")
            variables[key]["binding"] = data.get("binding")
    flows = []
    for stmt in ix.nodes_of_file(file, (M.OPE,)):
        sdata = g.nodes[stmt]
        if sdata.get("type") not in ("Assign", "AugAssign", "AnnAssign"):
            continue
        scope = ix.table.get(stmt)
        if scope is None:
            continue
        targets = []
        for kid in ix.kids(stmt, "lhs"):
            _target_uses(ix, kid, targets)
        targets.sort(key=ix.position)
        reads = []
        for kid in ix.kids(stmt, "rhs"):
            for n in _subtree(ix, kid):
                nd = g.nodes[n]
                if nd["kind"] == M.USE and nd.get("access") in ("read", "call") and ix.table.get(n) == scope:
                    reads.append(n)
        reads.sort(key=ix.position)
        prefix = ix.df_scope(scope)
        for target in targets:
            for read in reads:
                flows.append((f"{prefix}.{g.nodes[read]['name']}", f"{prefix}.{g.nodes[target]['name']}", prefix))
    dfg = []
    for u, v, edge in g.edges(data=True):
        if edge["layer"] == M.DFG and g.nodes[v]["kind"] == M.USE and g.nodes[v]["file"] == fdata:
            dfg.append({"variable": g.nodes[v]["name"], "from": g.nodes[u]["line"], "to": g.nodes[v]["line"]})
    dfg.sort(key=lambda f: (f["from"], f["to"], f["variable"]))
    return {"variables": variables, "flows": flows, "dfg": dfg}


def symbols(ix, file):
    """``{"functions", "classes", "variables", "imports"}`` of one file (the SymbolTable.to_dict shape)."""
    g = ix.g
    out = {"functions": [], "classes": [], "variables": [], "imports": []}
    for node in ix.nodes_of_file(file, (M.FUNC, M.TYPE, M.OPE, P.IMPORT)):
        data = g.nodes[node]
        kind = data["kind"]
        scope = ix.table.get(node)
        if scope is None:
            continue
        where = ix.sym_scope(scope)
        if kind == M.FUNC and not data.get("is_lambda"):
            item = {"name": data["name"], "kind": "function", "scope": where, "line": data["line"]}
            doc = ix.docstring(node)
            if doc is not None:
                item["docstring"] = doc
            item.update(qualname=data.get("qualname"), col=data.get("col"))
            out["functions"].append(item)
        elif kind == M.TYPE and data.get("category") == "class":
            item = {"name": data["name"], "kind": "class", "scope": where, "line": data["line"]}
            doc = ix.docstring(node)
            if doc is not None:
                item["docstring"] = doc
            item.update(qualname=data.get("qualname"), col=data.get("col"), bases=list(data.get("bases") or ()))
            out["classes"].append(item)
        elif kind == M.OPE and data.get("type") in ("Assign", "AnnAssign"):
            for target in ix.kids(node, "lhs"):
                for name in _target_spellings(ix, target):
                    out["variables"].append({"name": name, "kind": "variable", "scope": where, "line": data["line"]})
        elif kind == P.IMPORT:
            for name, asname in data.get("names") or ():
                out["imports"].append({"name": asname or name, "kind": "import", "scope": where, "line": data["line"]})
    return out


def _target_spellings(ix, node):
    data = ix.g.nodes[node]
    if data["kind"] == M.USE or (data["kind"] == M.OPE and data.get("type") == "Attribute"):
        name = ix.spelling(node)
        return [name] if name else []
    if data["kind"] == M.OPE and data.get("type") in ("Display", "Starred"):
        names = []
        for kid in ix.kids(node):
            names.extend(_target_spellings(ix, kid))
        return names
    return []


# =============================================================================================
# entry points
# =============================================================================================
def graph_of_file(path, use_cache=True, cache_dir=None):
    """The property graph of one Python file (its folder as the import root), from the cache when unchanged."""
    from .py_cache import load_or_build

    path = Path(path)
    return load_or_build(path, root=path.parent, use_cache=use_cache, cache_dir=cache_dir)


def analyze_graph(g, path=None, want_ct=True, want_df=True, want_sym=True, ix=None):
    """The ``analyze`` output of one file of a graph in the legacy shape (with the graph's extra keys)."""
    ix = ix or LegacyIndex(g)
    file = _file_of(ix, path)
    output = {"file": str(path) if path is not None else g.nodes[file].get("path", ""), "engine": "graph"}
    if file is None:
        return output
    if want_ct:
        output["call_tree"] = call_tree(ix, file)
    if want_df:
        output["data_flow"] = data_flow(ix, file)
    if want_sym:
        output["symbols"] = symbols(ix, file)
    return output


def parse_failed(g):
    """The parse errors of a graph (the legacy analysis skipped such files: ``[FAIL] … parse failed``)."""
    return list(g.graph.get("parse_errors") or ())


def analyze_legacy(path, want_ct=True, want_df=True, want_sym=True):
    """The legacy ``analyze`` output of one file (as ``cli.cmd_analyze`` made it), or None if parsing failed."""
    from orionparser.registry import get_pipeline

    path = Path(path)
    result = get_pipeline(path).analyze_file(path)
    if not result.ast:
        return None
    output = {"file": str(path)}
    if want_ct:
        from orionparser.analysis.call_tree import extract_call_tree
        ct = extract_call_tree(result.ast)
        output["call_tree"] = {"functions": ct["functions"], "calls": ct["calls"]}
    if want_df:
        from orionparser.analysis.data_flow import extract_data_flow
        df = extract_data_flow(result.ast)
        output["data_flow"] = {"variables": df["variables"], "flows": df["flows"]}
    if want_sym:
        from orionparser.analysis.symbols import extract_symbols
        output["symbols"] = extract_symbols(result.ast).to_dict()
    return output


def project_graph(path, files, use_cache=True, cache_dir=None):
    """The merged property graph of the Python files of a folder (imports resolved across files), or None."""
    from .py_project import build_py_project

    if not Path(path).is_dir() or not any(Path(f).suffix == ".py" for f in files):
        return None
    try:
        return build_py_project(Path(path), use_cache=use_cache, cache_dir=cache_dir)
    except (ValueError, OSError):
        return None


def analyze_python_file(path, want_ct=True, want_df=True, want_sym=True, project=None, use_cache=True,
                        cache_dir=None):
    """``analyze`` of one ``.py`` file on the property graph (the default engine): the legacy keys and shapes,
    with the graph's extra keys.  A file of a folder is read from the folder's merged graph (``project``)
    when it holds it.  Syntax errors: the part the parser recovered, and ``parse_errors``."""
    path = Path(path)
    g = None
    if project is not None:
        ix = getattr(project, "_legacy_index", None)
        if ix is None:
            ix = LegacyIndex(project)
            project._legacy_index = ix
        if _file_of(ix, path) is not None:
            g = project
    if g is None:
        g = graph_of_file(path, use_cache=use_cache, cache_dir=cache_dir)
        ix = LegacyIndex(g)
    output = analyze_graph(g, path, want_ct, want_df, want_sym, ix=ix)
    output["file"] = str(path)
    errors = parse_failed(g) if g is not project else []
    if errors:
        output["parse_errors"] = [{"kind": e[0], "line": e[1], "col": e[2], "message": e[3]} for e in errors
                                  if len(e) >= 4]
    return output



# =============================================================================================
# the GUI / VS Code shapes: flowchart (analysis.control_flow), DFD (analysis.dfd), classes (analysis.class_diagram)
# =============================================================================================
_TRUE, _FALSE = "真", "偽"          # 真 / 偽: the edge labels of py_views
_SHORT = 40


def _short(text, limit=_SHORT):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _func_nodes(ix, file):
    """Defs of a file (not lambdas) with their keys: the legacy name, or the qualname when two share it."""
    funcs = [f for f in ix.nodes_of_file(file, (M.FUNC,)) if not ix.g.nodes[f].get("is_lambda")]
    names = defaultdict(list)
    for f in funcs:
        names[ix.ct_name(f)].append(f)
    keys = {}
    for f in funcs:
        name = ix.ct_name(f)
        if len(names[name]) == 1:
            keys[f] = name
        else:
            qual = ix.g.nodes[f].get("qualname") or name
            same = [x for x in names[name] if (ix.g.nodes[x].get("qualname") or name) == qual]
            keys[f] = qual if len(same) == 1 else f"{qual}#{same.index(f) + 1}"
    return funcs, keys


def _params(ix, func):
    """The parameter Vars of a def in order."""
    g = ix.g
    key = g.nodes[func].get("scope_key")
    out = [v for v in ix.kids(func, "symbol") if g.nodes[v].get("role") == "param"
           and not g.nodes[v]["name"].startswith(".")]
    if not out:     # symbols hang from the scope node
        out = [n for n, d in g.nodes(data=True) if d["kind"] == M.VAR and d.get("role") == "param"
               and d.get("scope") == key and d["file"] == g.nodes[func]["file"] and not d["name"].startswith(".")]
    return sorted(out, key=lambda v: (g.nodes[v]["line"], g.nodes[v].get("col", 0)))


def _signature(ix, func):
    g = ix.g
    data = g.nodes[func]
    defaults = sorted(ix.kids(func, "default"), key=ix.position)
    with_default = [v for v in _params(ix, func) if g.nodes[v].get("has_default")]
    default_of = dict(zip(with_default, defaults))
    parts = []
    for var in _params(ix, func):
        vd = g.nodes[var]
        name = ix.unmangle(vd["name"], ix.table_of_var(var) or func)
        prefix = {"vararg": "*", "kwarg": "**"}.get(vd.get("param_kind"), "")
        text = prefix + name
        if vd.get("annotation"):
            text += f": {vd['annotation']}"
        if var in default_of:
            text += f"={_short(g.nodes[default_of[var]].get('text'), 20)}"
        parts.append(text)
    return f"{data.get('name')}({', '.join(parts)})"


def _edge_label(label):
    if label == _TRUE:
        return "True"
    if label == _FALSE:
        return "False"
    if label == "return":
        return ""
    return (label or "").replace(_TRUE, "YES").replace(_FALSE, "NO")


def flowchart_of(ix, scope, vix=None):
    """One scope's flowchart in the shape of ``analysis.control_flow`` (``{"nodes", "edges"}``, JIS symbols:
    a loop is a ``loop_start`` / ``loop_end`` pair, the loop's exit leaves from its end), made from the
    graph's cfg (``py_views`` flowchart: exceptions, ``finally`` copies, unreachable statements …)."""
    from .py_views import _Index, _flowchart

    g = ix.g
    vix = vix or _Index(g)
    data = g.nodes[scope]
    symbol = data.get("scope_key") or "<module>"
    if data["kind"] == M.FILE:
        symbol = f"{data['file']}::<module>" if len(ix.files) > 1 else "<module>"
    elif len(ix.files) > 1:
        symbol = f"{data['file']}::{symbol}"
    view = _flowchart(vix, symbol)
    ids, nodes = {}, []
    for i, item in enumerate(view["nodes"], 1):
        ids[item["id"]] = f"n{i}"
    loops = []
    for item in view["nodes"]:
        nid = ids[item["id"]]
        line = (item.get("location") or {}).get("line", 0)
        vtype = item["type"]
        label = item["label"]
        tooltip = label
        extra = {"graph_id": item["id"], "kind": vtype}
        if vtype == "start":
            sig = _signature(ix, scope) if data["kind"] == M.FUNC else "<module>"
            label = f"開始: {sig}"
            doc = ix.docstring(scope) if data["kind"] != M.FILE else ""
            tooltip = f"{sig}\n{doc[:100]}" if doc else sig
            ntype = "start"
        elif vtype == "end":
            ntype = "end"
        elif vtype == "loop-start":
            ntype = "loop_start"
            loops.append(item)
        elif vtype == "return" and item["id"] in g and g.nodes[item["id"]].get("type") == "raise":
            ntype = "process"       # a raise statement: a process box, as the legacy flowchart drew it
            extra["kind"] = "raise"
        elif vtype in ("decision", "io", "return"):
            ntype = vtype
        elif vtype == "ghost":
            ntype = "process"
            extra["unreachable"] = True
            tooltip = f"{label}\n(到達しない)"
        else:
            ntype = "process"
        if item.get("detail") and vtype != "start":
            tooltip = f"{tooltip}\n{item['detail']}"
        nodes.append({"id": nid, "type": ntype, "label": label, "line": line, "tooltip": tooltip, **extra})
    edges = []
    loop_ids = {ids[item["id"]] for item in loops}
    end_of = {lid: f"{lid}e" for lid in loop_ids}
    for e in view["edges"]:
        u, v = ids.get(e["from"]), ids.get(e["to"])
        if u is None or v is None:
            continue
        label = _edge_label(e.get("label"))
        kind = e["type"]
        if v in loop_ids and (kind == "loop-back" or "continue" in (e.get("label") or "")):
            v = end_of[v]           # back to the loop: through its end symbol
        elif u in loop_ids and kind == "false":
            u = end_of[u]           # the loop is exhausted: out of its end symbol
            label = ""
        if u in loop_ids and kind == "true":
            label = label.replace("True", "").replace("YES", "").strip(" /")   # into the body: no YES on a loop
        edges.append({"from": u, "to": v, "label": label, "kind": kind})
    # the loop end symbols, after the last statement of each loop's body (outer loops first)
    order = [n["id"] for n in nodes]
    by_id = {n["id"]: n for n in nodes}
    graph_of = {ids[item["id"]]: item["id"] for item in view["nodes"]}
    span = {}
    for nid, gid in graph_of.items():
        if gid in g:
            span[nid] = g.nodes[gid]["line"]
    for item in sorted(loops, key=lambda it: ix.position(it["id"])):
        lid = ids[item["id"]]
        gid = item["id"]
        first = g.nodes[gid]["line"]
        # the body's lines: the loop statement's, without its ``else`` clause
        last = g.nodes[gid].get("end_line", first)
        other = [k for r, _, k in ix.children[gid] if r not in ("target", "iter", "test", "body")]
        if other:
            last = min(last, min(g.nodes[k]["line"] for k in other) - 1)
        start = order.index(lid)
        pos = start
        for i in range(start + 1, len(order)):
            nid = order[i]
            inner = nid[:-1] if nid in end_of.values() else nid
            if by_id[nid]["type"] != "end" and inner in span and first <= span[inner] <= last:
                pos = i
        end = {"id": end_of[lid], "type": "loop_end", "label": by_id[lid]["label"], "line": by_id[lid]["line"],
               "tooltip": by_id[lid]["label"], "kind": "loop-end"}
        order.insert(pos + 1, end["id"])
        by_id[end["id"]] = end
    nodes = [by_id[n] for n in order]
    return {"nodes": nodes, "edges": edges}


def control_flow(ix, file, include_module=True):
    """``{"functions": {name: {"nodes", "edges"}}}`` (``analysis.control_flow.extract_control_flow``) of one
    file: every def (methods ``Class.method``, nested defs ``outer.<locals>.inner``), then ``<module>``."""
    from .py_views import _Index

    vix = _Index(ix.g)
    out = {}
    funcs = [f for f in ix.nodes_of_file(file, (M.FUNC,)) if not ix.g.nodes[f].get("is_lambda")]
    seen = defaultdict(int)
    for func in funcs:
        name = ix.g.nodes[func].get("qualname") or ix.g.nodes[func].get("name")
        seen[name] += 1
        key = name if seen[name] == 1 else f"{name}#{seen[name]}"
        out[key] = flowchart_of(ix, func, vix)
    if include_module:
        out["<module>"] = flowchart_of(ix, file, vix)
    return {"functions": out}


def _statement(ix, node):
    """The statement (a node with cfg edges) holding a node."""
    current = node
    while current is not None:
        if ix.out.get((current, M.CFG)) or ix.into.get((current, M.CFG)):
            return current
        current = ix.parent.get(current)
    return None


def _uses_under(ix, node, table):
    out = []
    for n in _subtree(ix, node):
        d = ix.g.nodes[n]
        if d["kind"] == M.USE and d.get("access") in ("read", "call", "readwrite") and ix.table.get(n) == table:
            out.append(n)
    return sorted(out, key=ix.position)


def _call_info(ix, call):
    """(callee spelling, [positional argument texts])."""
    g = ix.g
    callee = ix.spelling(ix.child(call, "callee")) or _short(g.nodes[call].get("callee") or "")
    args = [_short(g.nodes[a].get("text"), 30) for a in ix.kids(call, "arg")]
    return callee, args


def dfd(ix, file):
    """``analysis.dfd.extract_dfd`` of one file from the graph: per def its parameters (not ``self``), local
    variables with every binding (``defined_at``) and read (``used_at``: ``→ target`` / ``→ func()`` /
    ``return`` / the statement), calls with their argument texts and result variable, returned names, and
    the flows between defs along the graph's resolved calls (``cross_function_flows``)."""
    g = ix.g
    funcs, keys = _func_nodes(ix, file)
    result = {"functions": {}, "cross_function_flows": []}
    call_targets = {}
    for func in funcs:
        key = keys[func]
        params = [ix.unmangle(g.nodes[v]["name"], func) for v in _params(ix, func)]
        params = [p for p in params if p != "self"]
        variables = {p: {"defined_at": [{"expr": "parameter", "line": g.nodes[v]["line"]}], "used_at": [],
                         "passed_to": []}
                     for p, v in zip(params, [v for v in _params(ix, func)
                                              if ix.unmangle(g.nodes[v]["name"], func) != "self"])}

        def var(name):
            return variables.setdefault(name, {"defined_at": [], "used_at": [], "passed_to": []})

        calls, returns = [], []
        region = [n for n in _subtree(ix, func) if ix.table.get(n) == func]
        for n in sorted(region, key=ix.position):
            d = g.nodes[n]
            if d["kind"] == M.USE and d.get("access") in ("write", "readwrite", "annotate"):
                stmt = _statement(ix, n)
                sd = g.nodes[stmt] if stmt is not None else d
                rhs = ix.child(stmt, "rhs") if stmt is not None else None
                expr = _short(g.nodes[rhs].get("text")) if rhs is not None and sd.get("type") == "Assign" \
                    else _short(sd.get("text"))
                var(d["name"])["defined_at"].append({"expr": expr, "line": d["line"]})
            elif d["kind"] == M.CALL and n not in call_targets:
                stmt = _statement(ix, n)
                sd = g.nodes[stmt] if stmt is not None else {}
                result_var = ""
                if sd.get("kind") == M.OPE and sd.get("type") in ("Assign", "AnnAssign") and \
                        ix.child(stmt, "rhs") == n:
                    targets = []
                    for t in ix.kids(stmt, "lhs"):
                        _target_uses(ix, t, targets)
                    result_var = g.nodes[targets[0]]["name"] if len(targets) == 1 else ""
                elif stmt != n:
                    continue                # a call inside an expression: not a DFD process
                callee, args = _call_info(ix, n)
                resolved = [t for t, e in ix.out.get((n, M.CALL_LAYER), [])
                            if g.nodes[t]["kind"] == M.FUNC and e.get("via") != "argument"]
                call_targets[n] = resolved
                info = {"func": callee, "args": args, "result_var": result_var, "line": d["line"]}
                if resolved:
                    info["targets"] = [g.nodes[t].get("qualname") for t in resolved]
                calls.append((n, info))
                for i, a in enumerate(ix.kids(n, "arg")):
                    ad = g.nodes[a]
                    if ad["kind"] == M.USE and ad["name"] in variables:
                        variables[ad["name"]]["passed_to"].append({"func": callee, "arg_pos": i})
        for n in sorted(region, key=ix.position):
            d = g.nodes[n]
            if d["kind"] != M.USE or d.get("access") not in ("read", "readwrite") or d["name"] not in variables:
                continue
            stmt = _statement(ix, n)
            if stmt is None:
                continue
            sd = g.nodes[stmt]
            if sd["kind"] == M.JUMP and sd.get("type") == "return":
                expr = "return"
                returns.append(d["name"])
            elif sd["kind"] == M.OPE and sd.get("type") in ("Assign", "AnnAssign", "AugAssign"):
                targets = []
                for t in ix.kids(stmt, "lhs"):
                    _target_uses(ix, t, targets)
                parent = ix.parent.get(n)
                if parent is not None and g.nodes[parent]["kind"] == M.CALL and n in ix.kids(parent, "arg"):
                    expr = f"→ {_call_info(ix, parent)[0]}()"
                elif targets and n not in targets:
                    expr = f"→ {g.nodes[targets[0]]['name']}"
                else:
                    expr = _short(sd.get("text"))
            else:
                expr = _short(sd.get("text"))
            variables[d["name"]]["used_at"].append({"expr": expr, "line": d["line"]})
        result["functions"][key] = {"params": params, "returns": list(dict.fromkeys(returns)),
                                    "variables": variables, "calls": [info for _, info in calls],
                                    "qualname": g.nodes[func].get("qualname"), "line": g.nodes[func]["line"]}
        for n, info in calls:
            info["_node"] = n
    # flows between defs: along the resolved calls (argument -> parameter, returned name -> result variable)
    flows = []
    key_of = dict(keys)
    for func in funcs:
        finfo = result["functions"][keys[func]]
        for info in finfo["calls"]:
            n = info.pop("_node")
            for target in call_targets.get(n, ()):
                called = key_of.get(target)
                if called is None:
                    continue
                tinfo = result["functions"][called]
                tparams = tinfo["params"]
                for i, arg in enumerate(info["args"]):
                    if i < len(tparams):
                        flows.append({"from_func": keys[func], "from_var": arg, "to_func": called,
                                      "to_param": tparams[i]})
                if info["result_var"] and tinfo["returns"]:
                    for ret in tinfo["returns"]:
                        flows.append({"from_func": called, "from_var": ret, "to_func": keys[func],
                                      "to_param": info["result_var"]})
    result["cross_function_flows"] = flows
    return result


def classes(ix, file):
    """``analysis.class_diagram.extract_classes`` of one file from the graph: every class (nested ones by
    qualname) with its bases, docstring, attributes (class variables and the instance variables
    ``self.x = …`` of all its methods, ``kind`` and ``assigned_in``) and methods (decorators as prefixes)."""
    g = ix.g
    out = {}
    for cls in ix.nodes_of_file(file, (M.TYPE,)):
        data = g.nodes[cls]
        if data.get("category") != "class":
            continue
        name = data.get("name")
        key = name if ix.table.get(cls) == file else (data.get("qualname") or name)
        attributes, methods = [], []
        key_scope = data.get("scope_key")
        for n, d in g.nodes(data=True):
            if d["kind"] != M.VAR or d["file"] != data["file"]:
                continue
            if d.get("scope") == key_scope and d.get("role") == "classvar" and \
                    not any(b.get("kind") in ("def", "class", "import") for b in d.get("bindings") or ()):
                default, annotation, bound = "", d.get("annotation") or "", False
                for use, edge in ix.into.get((n, M.REF), []):
                    if edge.get("access") not in ("write", "readwrite", "annotate"):
                        continue
                    bound = True
                    stmt = _statement(ix, use)
                    if stmt is None:
                        continue
                    rhs = ix.child(stmt, "rhs")
                    ann = ix.child(stmt, "annotation")
                    if ann is not None and not annotation:
                        annotation = _short(g.nodes[ann].get("text"), 30)
                    if rhs is not None and not default:
                        default = _short(g.nodes[rhs].get("text"), 30)
                if not bound:
                    continue
                attributes.append({"name": ix.unmangle(d["name"], cls), "type": annotation,
                                   "default": default, "kind": "class", "line": d["line"]})
            elif d.get("scope") == key_scope and d.get("role") == "attr":
                default, assigned = "", []
                for src, edge in ix.into.get((n, M.REF), []):
                    if edge.get("access") not in ("write", "readwrite"):
                        continue
                    owner = ix.caller_def(src)
                    if owner is not None and g.nodes[owner]["kind"] == M.FUNC:
                        assigned.append(g.nodes[owner]["name"])
                    stmt = _statement(ix, src)
                    rhs = ix.child(stmt, "rhs") if stmt is not None else None
                    if rhs is not None and not default:
                        default = _short(g.nodes[rhs].get("text"), 30)
                attributes.append({"name": d["name"], "type": "", "default": default, "kind": "instance",
                                   "assigned_in": list(dict.fromkeys(assigned)), "line": d["line"]})
        attributes.sort(key=lambda a: (a["kind"] != "class", a["line"]))
        for func in ix.nodes_of_file(file, (M.FUNC,)):
            fd = g.nodes[func]
            if fd.get("is_lambda") or ix.table.get(func) != cls:
                continue
            params = [ix.unmangle(g.nodes[v]["name"], func) for v in _params(ix, func)]
            params = [p for p in params if p not in ("self", "cls")]
            decorators = [str(x) for x in fd.get("decorators") or ()]
            prefix = " ".join(f"@{d}" for d in decorators)
            methods.append({"name": f"{prefix} {fd['name']}" if prefix else fd["name"], "params": ", ".join(params),
                            "returns": fd.get("returns") or "", "docstring": ix.docstring(func) or "",
                            "decorators": decorators, "is_async": bool(fd.get("is_async")), "line": fd["line"]})
        out[key] = {"name": name, "bases": [str(b) for b in data.get("bases") or ()],
                    "docstring": ix.docstring(cls) or "", "attributes": attributes, "methods": methods,
                    "line": data["line"], "qualname": data.get("qualname")}
    return {"classes": out}


# =============================================================================================
# a parse result (GUI / VS Code) → its graph
# =============================================================================================
_GRAPHS = {}


def is_python(path):
    return Path(str(path)).suffix in (".py", ".pyi")


def source_from_tokens(tokens):
    """The text of a file rebuilt from its tokens (each token at its line / column; ``\\`` where a logical
    line continues outside brackets).  Used when the file is gone (a parse result kept after the file was
    deleted); the rebuilt text has the same tokens at the same positions, so the same graph."""
    out, line, col, depth, last = [], 1, 0, 0, None
    for t in tokens:
        typ, val = t.get("type"), t.get("value") or ""
        if typ in ("INDENT", "DEDENT", "ENDMARKER"):
            continue
        tl, tc = t.get("line", line), t.get("col", 0)
        if tl > line:
            cont = depth == 0 and last not in (None, "NEWLINE", "NL", "COMMENT")
            out.append((" \\" if cont else "") + "\n" * (tl - line))
            line, col = tl, 0
        if tc > col:
            out.append(" " * (tc - col))
            col = tc
        out.append(val)
        if "\n" in val:
            line += val.count("\n")
            col = len(val.rsplit("\n", 1)[1])
        else:
            col += len(val)
        if typ in ("LPAREN", "LSQB", "LBRACE", "LPAR"):
            depth += 1
        elif typ in ("RPAREN", "RSQB", "RBRACE", "RPAR"):
            depth = max(0, depth - 1)
        last = typ
    return "".join(out)


def graph_of_result(result, source=None):
    """(graph, LegacyIndex) of a Python parse result: the file (from the cache when unchanged), the given
    source text, or the text rebuilt from the result's tokens when the file is gone."""
    from .py_builder import build_py_graph

    path = Path(getattr(result, "file_path", "") or "")
    if path.is_file():
        import hashlib
        key = ("file", str(path.resolve()), hashlib.sha1(path.read_bytes()).hexdigest())
        found = _GRAPHS.get(key)
        if found is None:
            g = graph_of_file(path)
            found = _GRAPHS[key] = (g, LegacyIndex(g))
        return found
    if source is None:
        source = source_from_tokens(getattr(result, "tokens", None) or [])
    key = ("text", str(path), hash(source))
    found = _GRAPHS.get(key)
    if found is None:
        g = build_py_graph(source, path=str(path) if str(path) else None)
        found = _GRAPHS[key] = (g, LegacyIndex(g))
    if len(_GRAPHS) > 64:
        for old in list(_GRAPHS)[:-32]:
            _GRAPHS.pop(old, None)
    return found


def project_of_results(results):
    """(graph, LegacyIndex) of several Python files (a folder in the GUI) merged with imports resolved."""
    from .py_project import build_py_project

    paths = [Path(r[2]) for r in results if is_python(r[2]) and Path(r[2]).is_file()]
    if not paths:
        return None, None
    key = ("project",) + tuple(sorted((str(p.resolve()), p.stat().st_mtime_ns) for p in paths))
    found = _GRAPHS.get(key)
    if found is None:
        g = build_py_project(paths)
        found = _GRAPHS[key] = (g, LegacyIndex(g))
    return found


_RANK = {M.CERTAIN: 0, M.CANDIDATE: 1, "name": 2, "unresolved": 2}


def gui_call_tree(ix, files, defined_elsewhere=()):
    """For the GUI's call tree of one or several files: (functions, calls, certainty, docstrings, file_of).

    ``calls`` are (caller, callee) of legacy names in call order: the graph's resolved calls to defs (direct /
    candidate, imports across the files of a project), and — as the legacy analysis matched names — a call
    the graph cannot resolve whose spelling is the name of a def of these files (``certainty`` "name")."""
    g = ix.g
    functions, docs, file_of = [], {}, {}
    for file in files:
        stem = Path(g.nodes[file]["file"]).stem
        for func in ix.nodes_of_file(file, (M.FUNC,)):
            if g.nodes[func].get("is_lambda"):
                continue
            name = ix.ct_name(func)
            functions.append(name)
            file_of.setdefault(name, stem)
            doc = ix.docstring(func)
            if doc:
                docs[name] = doc
                docs.setdefault(g.nodes[func].get("name"), doc)
    defined = set(functions) | set(defined_elsewhere)
    calls, certainty = [], {}
    for file in files:
        for call in ix.nodes_of_file(file, (M.CALL,)):
            caller = ix.caller_name(call)
            targets = []
            for target, edge in ix.out.get((call, M.CALL_LAYER), []):
                if edge.get("via") == "argument" or g.nodes[target]["kind"] != M.FUNC or \
                        g.nodes[target].get("is_lambda"):
                    continue
                targets.append((ix.ct_name(target), edge.get("certainty") or M.CERTAIN))
            if not targets and g.nodes[call].get("resolved") != P.R_BUILTIN:
                spelled = ix.spelling(ix.child(call, "callee"))
                if spelled in defined:
                    targets.append((spelled, "name"))
            for name, how in targets:
                calls.append((caller, name))
                key = (caller, name)
                if key not in certainty or _RANK.get(how, 2) < _RANK.get(certainty[key], 2):
                    certainty[key] = how
    return functions, calls, certainty, docs, file_of


def symbols_of_result(result):
    """``SymbolTable.to_dict()`` of a Python parse result from its graph."""
    g, ix = graph_of_result(result)
    if not ix.files:
        return {"functions": [], "classes": [], "variables": [], "imports": []}
    return symbols(ix, ix.files[0])


def symbol_table(symbols_dict):
    """The ``analysis.symbols.SymbolTable`` object of a ``symbols()`` dict (for callers of that API)."""
    from orionparser.analysis.symbols import Symbol, SymbolTable

    table = SymbolTable()
    for kind in ("functions", "classes", "variables", "imports"):
        setattr(table, kind, [Symbol(name=s["name"], kind=s["kind"], scope=s["scope"], line=s["line"],
                                     docstring=s.get("docstring")) for s in symbols_dict[kind]])
    return table


def analyze_source(source, path=None):
    """(LegacyIndex, File node) of a source text (tests, the GUI's unsaved text)."""
    from .py_builder import build_py_graph

    g = build_py_graph(source, path=path)
    ix = LegacyIndex(g)
    return ix, ix.files[0]
