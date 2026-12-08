"""Check the Python lists (``orion-parser list`` on Python, graph/py_lists.py) against CPython.

    python tools/conformance/check_py_lists.py [--corpus NAME ...] [--file PATH ...] [--jobs N] [--show N]

For every ``.py`` of the corpora of check_py_graph.py (repo, fixtures, parser_sample, stdlib) the graph is built,
the rows of every kind are made (``build_py_rows``) and compared, exactly, with what CPython's ``ast`` and
``symtable`` say of the same source:

  functions  every def / async def (not lambdas): qualname, line, column, async, the class it is a method of, the
             scope it is in, parameters (name, kind, default, annotation, in order), return annotation, decorators,
             generator or not (a yield in its own body)
  classes    qualname, line, column, scope, bases, metaclass, other keywords, decorators, number of methods (defs
             directly in the class body, in any if / try / with there), class variables (names the class body
             assigns: Name targets, for / with / except / match / walrus ones, not defs, classes, imports)
  globals    names the module's own statements assign (not those a ``global`` statement lets a function assign, not
             a comprehension's iteration variable): the first site (line, and column when the site is a Name), the
             lines of all sites, the annotation
  imports    one row per imported name: line, column, statement, module, imported name, alias, level, bound name,
             the scope it is in, origin (relative / stdlib / external; project folders need a project: tests)
  calls      every ast.Call: the scope it is evaluated in (caller), line, column, callee spelling
  symtable   functions: the (name, line, parameters) of the function tables = the rows; every function name is bound (assigned) in its
             parent table; globals: each is a symbol of the module table that is assigned /
             annotated (or declared global for a walrus in a comprehension), and every assigned module symbol that
             is no import / def / class is a global row or an inlined comprehension variable (a function's local
             never reaches the globals); class variables: symbols of the class table
  formats    json / csv / tsv / markdown render every kind and read back with the same number of rows

Exit code 1 if any file differs, the builder fails, or the project's parser fails on a file CPython accepts.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import csv
import io
import json
import multiprocessing
import os
from pathlib import Path
import re
import sys
import symtable
import time
import traceback
import warnings

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

from check_py_graph import (classify_failure, corpora, corpus_digest, corpus_files, normalise_expr,  # noqa: E402
                            normalise_keyword, short, FSTRING_PEP701)

MODULE = "<module>"
KINDS = ("functions", "classes", "globals", "imports", "calls")
KIND_NAMES = {"posonly": "positional-only", "args": "positional-or-keyword", "kwonly": "keyword-only",
              "vararg": "var-positional", "kwarg": "var-keyword"}
STDLIB = frozenset(sys.stdlib_module_names)


def callee_spelling(func):
    parts = []
    node = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return "<expr>"


# =============================================================================================
# the answer from ast
# =============================================================================================
class Scope:
    def __init__(self, kind, qualname, parent):
        self.kind = kind                  # module / function / lambda / class
        self.qualname = qualname
        self.parent = parent
        self.sites = defaultdict(list) if kind in ("module", "class") else None    # name -> [(line, col|None, ann)]
        self.methods = 0
        self.declared = set()             # class body: names its global / nonlocal statements declare
        self.globals = set()              # names a ``global`` statement of this function declares
        self.private = parent.private if parent is not None else None      # the class names are mangled with
        self.real = self                  # a genexpr only names what is defined in it: its names, calls go to ``real``


class Oracle:
    def __init__(self, tree, source):
        self.lines = re.split(r"\r\n|\r|\n", source)
        self.functions, self.classes, self.imports, self.calls = [], [], [], []
        self.class_scopes = {}
        self.comp_targets = set()
        self.module = Scope("module", MODULE, None)
        self.skip_store = 0
        for stmt in tree.body:
            self.visit(stmt, self.module)

    def col(self, node):
        """The 1-based column in characters (ast counts UTF-8 bytes)."""
        line = self.lines[node.lineno - 1] if node.lineno - 1 < len(self.lines) else ""
        return len(line.encode("utf-8")[:node.col_offset].decode("utf-8", "ignore")) + 1

    # -- naming (CPython's __qualname__) ---------------------------------------------------------
    @staticmethod
    def qualname(scope, name):
        if scope.kind == "module":
            return name
        if scope.kind in ("function", "lambda") and name in scope.globals:
            return name                    # declared ``global`` in the enclosing function: no prefix
        if scope.kind in ("function", "lambda"):
            return f"{scope.qualname}.<locals>.{name}"
        return f"{scope.qualname}.{name}"

    @staticmethod
    def scope_label(scope):
        """What the lists call the scope a def / class is in (``f`` for ``f.<locals>.g``)."""
        return scope.qualname

    def visit_all(self, nodes, scope):
        for node in nodes:
            if node is not None:
                self.visit(node, scope)

    def visit(self, node, scope):
        method = getattr(self, "visit_" + type(node).__name__, None)
        if method is not None:
            method(node, scope)
        else:
            self.visit_all(ast.iter_child_nodes(node), scope)

    def add_site(self, scope, name, line, col, annotation=None):
        scope = scope.real
        if scope.sites is not None and name not in scope.declared:     # a global / nonlocal name binds elsewhere
            scope.sites[name].append((line, col, annotation))

    # -- scopes ----------------------------------------------------------------------------------
    def visit_arguments_outer(self, args, scope):
        self.visit_all(args.defaults, scope)
        self.visit_all([d for d in args.kw_defaults if d is not None], scope)
        for arg in args.posonlyargs + args.args + args.kwonlyargs + [a for a in (args.vararg, args.kwarg) if a]:
            if arg.annotation is not None:
                self.visit(arg.annotation, scope)

    def visit_FunctionDef(self, node, scope):
        qualname = self.qualname(scope, node.name)
        self.visit_all(node.decorator_list, scope)
        self.visit_arguments_outer(node.args, scope)
        if node.returns is not None:
            self.visit(node.returns, scope)
        inner = Scope("function", qualname, scope)
        inner.private = scope.private
        inner.globals = declared_globals(node.body)
        if scope.kind == "class":
            scope.methods += 1
        self.functions.append((node, qualname, scope, inner))
        self.visit_all(node.body, inner)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node, scope):
        self.visit_all(node.args.defaults, scope)
        self.visit_all([d for d in node.args.kw_defaults if d is not None], scope)
        self.visit(node.body, Scope("lambda", self.qualname(scope, "<lambda>"), scope))

    def visit_ClassDef(self, node, scope):
        qualname = self.qualname(scope, node.name)
        self.visit_all(node.decorator_list, scope)
        self.visit_all(node.bases, scope)
        self.visit_all([k.value for k in node.keywords], scope)
        inner = Scope("class", qualname, scope)
        inner.private = node.name
        inner.declared = declared_globals(node.body, nonlocal_too=True)
        self.classes.append((node, qualname, scope, inner))
        self.visit_all(node.body, inner)

    def visit_TypeAlias(self, node, scope):
        if isinstance(node.name, ast.Name):
            self.add_site(scope, node.name.id, node.lineno, None)

    # -- comprehensions (no scope of their own here) -----------------------------------------------
    def comprehension(self, node, scope):
        first = node.generators[0]
        if isinstance(node, ast.GeneratorExp):
            # a generator expression is a function of its own: what is defined in it is qualified by <genexpr>
            self.visit(first.iter, scope)
            inner = Scope("genexpr", self.qualname(scope, "<genexpr>"), scope)
            inner.real = scope.real
            self.skip_store += 1
            self.visit(first.target, inner)
            self.skip_store -= 1
            self.visit_all(first.ifs, inner)
            for generator in node.generators[1:]:
                self.visit(generator.iter, inner)
                self.skip_store += 1
                self.visit(generator.target, inner)
                self.skip_store -= 1
                self.visit_all(generator.ifs, inner)
            self.visit(node.elt, inner)
            return
        for generator in node.generators:
            self.visit(generator.iter, scope)
            self.skip_store += 1
            self.visit(generator.target, scope)
            self.skip_store -= 1
            self.visit_all(generator.ifs, scope)
        if isinstance(node, ast.DictComp):
            self.visit(node.key, scope)
            self.visit(node.value, scope)
        else:
            self.visit(node.elt, scope)

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = comprehension

    def visit_NamedExpr(self, node, scope):
        saved, self.skip_store = self.skip_store, 0
        self.visit(node.target, scope)
        self.skip_store = saved
        self.visit(node.value, scope)

    # -- names and binders -----------------------------------------------------------------------
    def visit_Name(self, node, scope):
        if isinstance(node.ctx, ast.Store):
            if self.skip_store:
                self.comp_targets.add(node.id)
            else:
                self.add_site(scope, node.id, node.lineno, self.col(node))

    def visit_AnnAssign(self, node, scope):
        if isinstance(node.target, ast.Name):
            self.add_site(scope, node.target.id, node.target.lineno, self.col(node.target),
                          ast.unparse(node.annotation))
            self.visit(node.annotation, scope)
            if node.value is not None:
                self.visit(node.value, scope)
        else:
            self.visit_all(ast.iter_child_nodes(node), scope)

    def visit_ExceptHandler(self, node, scope):
        if node.name:
            self.add_site(scope, node.name, node.lineno, None)
        self.visit_all(ast.iter_child_nodes(node), scope)

    def visit_MatchAs(self, node, scope):
        if node.name:
            self.add_site(scope, node.name, node.lineno, None)
        self.visit_all(ast.iter_child_nodes(node), scope)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node, scope):
        if node.rest:
            self.add_site(scope, node.rest, node.lineno, None)
        self.visit_all(ast.iter_child_nodes(node), scope)

    def visit_Import(self, node, scope):
        for alias in node.names:
            self.imports.append({"line": node.lineno, "col": self.col(node), "scope": scope.qualname,
                                 "statement": "import", "module": alias.name, "imported": None,
                                 "alias": alias.asname, "level": 0,
                                 "name": alias.asname or alias.name.split(".")[0]})

    def visit_ImportFrom(self, node, scope):
        for alias in node.names:
            self.imports.append({"line": node.lineno, "col": self.col(node), "scope": scope.qualname,
                                 "statement": "from", "module": "." * node.level + (node.module or ""),
                                 "imported": alias.name, "alias": alias.asname, "level": node.level,
                                 "name": alias.asname or alias.name})

    def visit_Call(self, node, scope):
        self.calls.append((scope.real.qualname, node.lineno, self.col(node), callee_spelling(node.func)))
        self.visit_all(ast.iter_child_nodes(node), scope)


def declared_globals(body, nonlocal_too=False):
    """Names a ``global`` statement in this function's own body declares."""
    found, stack = set(), list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Global, ast.Nonlocal)) and (nonlocal_too or isinstance(node, ast.Global)):
            found.update(node.names)
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))
    return found


def has_yield(function):
    """A yield / yield from in the function's own body (not in a nested def / lambda / class)."""
    stack = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def expected_params(args):
    out = []
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults):
        out.append((arg.arg, "positional-only" if arg in args.posonlyargs else "positional-or-keyword", default, arg))
    if args.vararg:
        out.append((args.vararg.arg, "var-positional", None, args.vararg))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        out.append((arg.arg, "keyword-only", default, arg))
    if args.kwarg:
        out.append((args.kwarg.arg, "var-keyword", None, args.kwarg))
    return [{"name": name, "kind": kind, "default": None if default is None else ast.unparse(default),
             "annotation": None if arg.annotation is None else ast.unparse(arg.annotation)}
            for name, kind, default, arg in out]


def expected_facts(source):
    tree = ast.parse(source)
    oracle = Oracle(tree, source)
    facts = {"functions": [], "classes": [], "globals": {}, "imports": oracle.imports, "calls": oracle.calls}
    for node, qualname, scope, inner in oracle.functions:
        facts["functions"].append({
            "qualname": qualname, "name": node.name, "line": node.lineno, "col": oracle.col(node),
            "async": isinstance(node, ast.AsyncFunctionDef), "class": scope.qualname if scope.kind == "class" else None,
            "scope": scope.qualname, "params": expected_params(node.args),
            "returns": None if node.returns is None else ast.unparse(node.returns),
            "decorators": [ast.unparse(d) for d in node.decorator_list], "generator": has_yield(node),
            "private": inner.private})
    for node, qualname, scope, inner in oracle.classes:
        metaclass, keywords = None, []
        for keyword in node.keywords:
            if keyword.arg == "metaclass" and metaclass is None:
                metaclass = ast.unparse(keyword.value)
            else:
                keywords.append(ast.unparse(keyword))
        names = sorted(inner.sites, key=lambda n: (min(s[0] for s in inner.sites[n]), n))
        facts["classes"].append({
            "qualname": qualname, "name": node.name, "line": node.lineno, "col": oracle.col(node),
            "scope": scope.qualname, "bases": [ast.unparse(b) for b in node.bases], "metaclass": metaclass,
            "keywords": keywords, "decorators": [ast.unparse(d) for d in node.decorator_list],
            "methods": inner.methods, "class_vars": names})
    facts["globals"] = {name: sites for name, sites in oracle.module.sites.items()}
    facts["class_sites"] = {qualname: inner.sites for _, qualname, _, inner in oracle.classes}
    facts["comp_targets"] = oracle.comp_targets
    return facts


# =============================================================================================
# the answer from symtable
# =============================================================================================
def mangle_name(private, name):
    """``__x`` written in a class ``private`` is stored as ``_private__x``."""
    if private and name.startswith("__") and not name.endswith("__") and "." not in name:
        stripped = private.lstrip("_")
        if stripped:
            return f"_{stripped}{name}"
    return name


def mangled(parent, name):
    """The name as the class table of ``parent`` stores it (private names: ``_Class__name``)."""
    if parent.get_type() == "class" and name.startswith("__") and not name.endswith("__"):
        private = parent.get_name().lstrip("_")
        if private:
            return f"_{private}{name}"
    return name


def table_walk(table, parent=None):
    """(table, the table whose names it binds in): a PEP 695 ``type parameters`` table is passed over."""
    yield table, parent
    for child in table.get_children():
        yield from table_walk(child, parent if table.get_type() == "type parameters" else table)


def symtable_facts(source, path):
    top = symtable.symtable(source, path, "exec")
    functions, classes = [], {}
    for table, parent in table_walk(top):
        kind = table.get_type()
        if kind == "function" and table.get_name() != "lambda" and ".0" not in table.get_parameters():   # not a comprehension
            namespace = False
            if parent is not None:
                try:
                    symbol = parent.lookup(mangled(parent, table.get_name()))
                    namespace = symbol.is_assigned() or symbol.is_declared_global()
                except KeyError:
                    namespace = False
            functions.append((table.get_name(), table.get_lineno(), tuple(sorted(table.get_parameters())), namespace))
        elif kind == "class":
            classes[(table.get_name(), table.get_lineno())] = table
    return top, functions, classes


# =============================================================================================
# compare
# =============================================================================================
def norm_expr(text):
    return None if text is None else normalise_expr(text)


def rows_of(graph):
    from orionparser.graph.py_lists import build_py_rows
    return {kind: build_py_rows(graph, kind) for kind in KINDS}


def compare(source, path, graph, rows):
    mismatches = []
    expected = expected_facts(source)
    try:
        top, sym_functions, sym_classes = symtable_facts(source, path)
    except SyntaxError as error:
        return None, f"symtable が拒否: {error.msg} (line {error.lineno})"

    def miss(key, item, exp, act):
        mismatches.append((key, item, exp, act))

    # functions ------------------------------------------------------------------------------
    graph_rows = rows["functions"]
    want = Counter()
    have = Counter()
    for f in expected["functions"]:
        want[(f["qualname"], f["line"], f["col"])] += 1
    for r in graph_rows:
        have[(r["qualname"], r["line"], r["col"])] += 1
    if want != have:
        miss("functions", "set", sorted(want - have)[:6], sorted(have - want)[:6])
    by_key = {(r["qualname"], r["line"], r["col"]): r for r in graph_rows}
    for f in expected["functions"]:
        r = by_key.get((f["qualname"], f["line"], f["col"]))
        if r is None:
            continue
        key = f["qualname"]
        actual = {"name": r["name"], "async": r["async"], "class": r["class"], "scope": r["scope"],
                  "returns": norm_expr(r["returns"]), "decorators": [norm_expr(d) for d in r["decorators"]],
                  "generator": r["generator"], "type": norm_expr(r["type"]),
                  "kind": r["kind"],
                  "params": [{"name": p["name"], "kind": p["kind"], "default": norm_expr(p["default"]),
                              "annotation": norm_expr(p["annotation"])} for p in r["params"]]}
        wanted = {"name": f["name"], "async": f["async"], "class": f["class"], "scope": f["scope"],
                  "returns": f["returns"], "decorators": f["decorators"], "generator": f["generator"],
                  "type": f["returns"], "kind": "method" if f["class"] else "function", "params": f["params"]}
        for field in wanted:
            if wanted[field] != actual[field]:
                miss(key, "function " + field, wanted[field], actual[field])
    private = {(f["qualname"], f["line"], f["col"]): f["private"] for f in expected["functions"]}
    sym_want = Counter((r["name"], r["line"], tuple(sorted(
        mangle_name(private.get((r["qualname"], r["line"], r["col"])), p["name"]) for p in r["params"])))
        for r in graph_rows)
    sym_have = Counter((n, l, p) for n, l, p, _ in sym_functions)
    if sym_want != sym_have:
        miss("functions", "symtable function tables", sorted(sym_have - sym_want)[:6], sorted(sym_want - sym_have)[:6])
    for n, l, p, namespace in sym_functions:
        if not namespace:
            miss(n, "symtable: the function's name is no name bound in its parent table", True, False)

    # classes --------------------------------------------------------------------------------
    graph_rows = rows["classes"]
    by_key = {(r["qualname"], r["line"], r["col"]): r for r in graph_rows}
    want = Counter((c["qualname"], c["line"], c["col"]) for c in expected["classes"])
    have = Counter((r["qualname"], r["line"], r["col"]) for r in graph_rows)
    if want != have:
        miss("classes", "set", sorted(want - have)[:6], sorted(have - want)[:6])
    for c in expected["classes"]:
        r = by_key.get((c["qualname"], c["line"], c["col"]))
        if r is None:
            continue
        actual = {"name": r["name"], "scope": r["scope"], "bases": [norm_expr(b) for b in r["bases"]],
                  "metaclass": norm_expr(r["metaclass"]),
                  "keywords": [normalise_keyword(k) for k in r["keywords"]],
                  "decorators": [norm_expr(d) for d in r["decorators"]], "methods": r["methods"],
                  "class_vars": r["class_vars"]}
        for field in actual:
            if c[field] != actual[field]:
                miss(c["qualname"], "class " + field, c[field], actual[field])
        table = sym_classes.get((c["name"], c["line"]))
        if table is None:
            miss(c["qualname"], "symtable: no class table", True, None)
            continue
        for name in c["class_vars"]:
            try:
                symbol = table.lookup(mangled(table, name))
            except KeyError:
                miss(c["qualname"], f"symtable: class variable {name} not in the class table", True, False)
                continue
            if not (symbol.is_assigned() or symbol.is_annotated()):
                miss(c["qualname"], f"symtable: class variable {name} is not assigned", True, False)
    # globals --------------------------------------------------------------------------------
    graph_rows = {r["name"]: r for r in rows["globals"]}
    if len(graph_rows) != len(rows["globals"]):
        miss("globals", "a name twice", None, [r["name"] for r in rows["globals"]][:6])
    wanted_names = set(expected["globals"])
    if wanted_names != set(graph_rows):
        miss("globals", "names", sorted(wanted_names - set(graph_rows))[:8], sorted(set(graph_rows) - wanted_names)[:8])
    for name in wanted_names & set(graph_rows):
        sites, r = expected["globals"][name], graph_rows[name]
        lines = sorted({s[0] for s in sites})
        if lines != r["assigned_lines"]:
            miss(name, "global assigned_lines", lines, r["assigned_lines"])
        first = min(s[0] for s in sites)
        if r["line"] != first:
            miss(name, "global line", first, r["line"])
        else:
            cols = [s[1] for s in sites if s[0] == first]
            if None not in cols and r["col"] != min(cols):
                miss(name, "global col", min(cols), r["col"])
        notes = sorted((s[0], s[1] or 0, s[2]) for s in sites if s[2] is not None)
        note = notes[0][2] if notes else None
        if norm_expr(r["type"]) != note:
            miss(name, "global annotation", note, norm_expr(r["type"]))
    module_symbols = {s.get_name(): s for s in top.get_symbols()}
    for name in graph_rows:
        symbol = module_symbols.get(name)
        if symbol is None:
            miss(name, "symtable: global not a symbol of the module table", True, False)
        elif not (symbol.is_assigned() or symbol.is_annotated() or symbol.is_declared_global() or symbol.is_namespace()):
            miss(name, "symtable: global is not assigned in the module table", True, False)
    for name, symbol in module_symbols.items():
        if (symbol.is_assigned() or symbol.is_annotated()) and not symbol.is_imported() and not symbol.is_namespace():
            if name not in graph_rows and name not in expected["comp_targets"]:
                miss(name, "symtable: assigned module symbol missing from the globals", True, False)
    # imports --------------------------------------------------------------------------------
    def import_key(r):
        return (r["line"], r["col"], r["scope"], r["statement"], r["module"], r["imported"] or "", r["alias"] or "",
                r["level"], r["name"])

    wanted = sorted(import_key(r) for r in expected["imports"])
    actual = sorted(import_key(r) for r in rows["imports"])
    if wanted != actual:
        miss("imports", "rows", [r for r in wanted if r not in actual][:4], [r for r in actual if r not in wanted][:4])
    for r in rows["imports"]:
        top_name = (r["module"].lstrip(".") or r["imported"] or "").split(".")[0]
        origin = "relative" if r["level"] else "stdlib" if top_name in STDLIB else "external"
        if r["origin"] != origin:
            miss("imports", f"origin of {r['name']} line {r['line']}", origin, r["origin"])
    # calls ----------------------------------------------------------------------------------
    wanted = sorted(expected["calls"])
    actual = sorted((r["caller"], r["line"], r["col"], r["callee"]) for r in rows["calls"])
    if wanted != actual:
        miss("calls", "rows", [c for c in wanted if c not in actual][:4], [c for c in actual if c not in wanted][:4])
    for r in rows["calls"]:
        if r["direct"] != (r["certainty"] == "direct"):
            miss("calls", f"direct of line {r['line']}", r["certainty"] == "direct", r["direct"])
    # formats --------------------------------------------------------------------------------
    from orionparser.graph.py_lists import render_py_rows
    for kind in KINDS:
        data = rows[kind]
        try:
            if json.loads(render_py_rows(data, "json")) != json.loads(json.dumps(data)):
                miss(kind, "json round trip", len(data), None)
            if len(list(csv.reader(io.StringIO(render_py_rows(data, "csv"), newline="")))) != len(data) + 1:
                miss(kind, "csv rows", len(data) + 1, None)
            if len(render_py_rows(data, "tsv").split("\n")) != len(data) + 2:
                miss(kind, "tsv rows", len(data) + 1, None)
            if len(render_py_rows(data, "markdown").split("\n")) != len(data) + 3:
                miss(kind, "markdown rows", len(data) + 2, None)
        except Exception as error:  # noqa: BLE001
            miss(kind, "render", None, repr(error))
    return mismatches, None


# =============================================================================================
# one file
# =============================================================================================
def check_one(job):
    from orionparser.graph.py_deep import call_deep
    return call_deep(_check_one, job)


def _check_one(job):
    warnings.simplefilter("ignore", SyntaxWarning)
    path, root = job
    from orionparser.graph.py_builder import PyParseError, build_py_graph, read_python_source

    result = {"file": path, "root": root}
    start = time.time()
    try:
        from py_ast_oracle import read_source
        source = read_source(path)          # as the oracle of check_py_graph reads it (coding cookie, BOM)
        ast.parse(source)
    except (SyntaxError, UnicodeDecodeError, LookupError, ValueError, RecursionError) as error:
        result["excluded"] = f"CPython が拒否: {type(error).__name__}: {error}"[:200]
        return result
    try:
        graph = build_py_graph(Path(path), root=root)
    except PyParseError as error:
        result["parser_failure"] = ("構文木なし", 0, 0, str(error))
        return result
    except Exception:  # noqa: BLE001
        result["mismatches"] = [("<module>#1", "builder error", None, traceback.format_exc(limit=6))]
        return result
    errors = graph.graph.get("parse_errors") or []
    if errors:
        first = errors[0]
        line, col = graph.graph.get("first_error", (first[1], 1))
        if first[0] == "f-string" and "first_error" not in graph.graph:
            category, line, col = FSTRING_PEP701, first[1], 1
        else:
            category = classify_failure(source, line, col)
        result["parser_failure"] = (category, line, col, f"{len(errors)} 箇所")
        return result
    try:
        rows = rows_of(graph)
        mismatches, excluded = compare(source, path, graph, rows)
    except Exception:  # noqa: BLE001
        result["mismatches"] = [("<module>#1", "list error", None, traceback.format_exc(limit=6))]
        return result
    if excluded:
        result["excluded"] = excluded
        return result
    result["mismatches"] = mismatches
    result["rows"] = {kind: len(rows[kind]) for kind in KINDS}
    result["seconds"] = round(time.time() - start, 2)
    return result


def main(argv=None):
    warnings.simplefilter("ignore", SyntaxWarning)
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--corpus", action="append", choices=sorted(corpora()), help="corpus (repeatable; default all)")
    cli.add_argument("--file", action="append", help="check these files only")
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--show", type=int, default=30, help="mismatches shown per corpus")
    cli.add_argument("--limit", type=int, default=0)
    args = cli.parse_args(argv)
    started = time.time()
    if args.file:
        plan = {"files": [(str(Path(f).resolve()), str(Path(f).resolve().parent)) for f in args.file]}
    else:
        names = args.corpus or ["repo", "fixtures", "parser_sample", "stdlib"]
        plan = {name: corpus_files(name) for name in names}
        if args.limit:
            plan = {name: files[:args.limit] for name, files in plan.items()}
    print(f"Python {sys.version.split()[0]} ({sys.executable})  oracle: ast + symtable")
    jobs = [(name, job) for name, files in plan.items() for job in files]
    results = defaultdict(list)
    index = {job[0]: name for name, job in jobs}
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=50) as pool:
            for result in pool.imap_unordered(check_one, [job for _, job in jobs], chunksize=2):
                results[index[result["file"]]].append(result)
    else:
        for name, job in jobs:
            results[name].append(check_one(job))
    failed = False
    total = Counter()
    header = f"{'corpus':<14} {'files':>6} {'match':>6} {'differ':>6} {'mismatch':>8} {'excluded':>8} {'parser-fail':>11}" \
             f" {'functions':>9} {'classes':>8} {'globals':>8} {'imports':>8} {'calls':>8}"
    print(header)
    print("-" * len(header))
    for name in plan:
        rows = results[name]
        compared = [r for r in rows if "mismatches" in r]
        matched = [r for r in compared if not r["mismatches"]]
        count = sum(len(r["mismatches"]) for r in compared)
        excluded = [r for r in rows if "excluded" in r]
        failures = [r for r in rows if "parser_failure" in r]
        counts = Counter()
        for r in compared:
            counts.update(r.get("rows", {}))
        total.update(counts)
        total["files"] += len(compared)
        total["mismatch"] += count
        total["excluded"] += len(excluded)
        total["parser-fail"] += len(failures)
        print(f"{name:<14} {len(rows):>6} {len(matched):>6} {len(compared) - len(matched):>6} {count:>8} "
              f"{len(excluded):>8} {len(failures):>11} " + " ".join(f"{counts[k]:>{w}}" for k, w in (
                  ("functions", 9), ("classes", 8), ("globals", 8), ("imports", 8), ("calls", 8)))
              + f"  corpus {corpus_digest(plan[name])}")
        if count or failures:
            failed = True
    for name in plan:
        rows = results[name]
        root_of = {r["file"]: r["root"] for r in rows}

        def rel(path):
            try:
                return os.path.relpath(path, root_of[path]).replace("\\", "/")
            except ValueError:
                return path

        compared = [r for r in rows if "mismatches" in r]
        kinds = Counter()
        for r in compared:
            for key, item, _, _ in r["mismatches"]:
                kinds[" ".join(item.split(" ")[:2])] += 1
        if kinds:
            print(f"\n[{name}] mismatches by item: {dict(kinds.most_common())}")
            shown = 0
            for r in sorted(compared, key=lambda r: r["file"]):
                for key, item, exp, act in r["mismatches"]:
                    if shown >= args.show:
                        break
                    print(f"  {rel(r['file'])} :: {key} :: {item}\n      CPython: {short(exp)}\n      list:    {short(act)}")
                    shown += 1
            files = Counter(rel(r["file"]) for r in compared for _ in r["mismatches"])
            print(f"  files with mismatches ({len(files)}): " + ", ".join(f"{f} ({n})" for f, n in files.most_common(40)))
        excluded = [r for r in rows if "excluded" in r]
        if excluded:
            print(f"\n[{name}] out of scope: {len(excluded)} files")
            for r in sorted(excluded, key=lambda r: r["file"]):
                print(f"    {rel(r['file'])}: {r['excluded']}")
        failures = [r for r in rows if "parser_failure" in r]
        if failures:
            by_cat = Counter(r["parser_failure"][0] for r in failures)
            print(f"\n[{name}] the project's parser fails: {len(failures)} files, by syntax:")
            for category, number in by_cat.most_common():
                print(f"  {number:>5}  {category}")
                for r in sorted((r for r in failures if r["parser_failure"][0] == category), key=lambda r: r["file"]):
                    _, line, col, detail = r["parser_failure"]
                    print(f"           {rel(r['file'])}:{line}:{col} ({detail})")
    print(f"\nelapsed {time.time() - started:.1f}s  jobs {args.jobs}  files {total['files']}  "
          f"functions {total['functions']}  classes {total['classes']}  globals {total['globals']}  "
          f"imports {total['imports']}  calls {total['calls']}  mismatch {total['mismatch']}  "
          f"excluded {total['excluded']}  parser-fail {total['parser-fail']}  exit {1 if failed else 0}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
