"""Python AST → property graph (docs/specs/python-property-graph-spec.md §3, §4).

``build_py_graph(path_or_source, root=None, module=None)`` parses one module with
the project's own Python parser (``languages/python``, positions kept outside the
AST by ``positions.parse_with_positions``) and returns a ``networkx.MultiDiGraph``
with the layers ast / ref / cfg / dfg / call / type / include.

Work is done in passes over the AST:

1. ``_Symtable`` — CPython's symbol table algorithm (Python/symtable.c, 3.13): the
   flags of every name in every block, then the analysis (local / cell / free /
   global, comprehension inlining PEP 709, ``__class__``, name mangling).  The
   graph's ``Var`` nodes are exactly the entries of these tables.
2. ``_Builder`` — nodes (one operator = one node) and ast / ref edges; names are
   resolved with the tables of pass 1; definitions and statement nodes are recorded.
3. calls are resolved (``Call.resolved`` / call edges) once all defs and classes are known.
4. ``_Flow`` — cfg per scope (module, class body, def, lambda) and reaching definitions (dfg).
"""
from __future__ import annotations

import ast as _pyast
import builtins as _builtins
from collections import Counter, defaultdict
import os
from pathlib import Path
import re
import tokenize
import warnings

import networkx as nx

from . import model as M
from . import py_model as P

# -- symtable constants (Include/internal/pycore_symtable.h) ---------------------------------
DEF_GLOBAL, DEF_LOCAL, DEF_PARAM, DEF_NONLOCAL, USE = 0x1, 0x2, 0x4, 0x8, 0x10
DEF_FREE, DEF_FREE_CLASS, DEF_IMPORT, DEF_ANNOT, DEF_COMP_ITER = 0x20, 0x40, 0x80, 0x100, 0x200
DEF_TYPE_PARAM, DEF_COMP_CELL = 0x400, 0x800
DEF_BOUND = DEF_LOCAL | DEF_PARAM | DEF_IMPORT
LOCAL, GLOBAL_EXPLICIT, GLOBAL_IMPLICIT, FREE, CELL = 1, 2, 3, 4, 5
SCOPE_NAMES = {LOCAL: P.SCOPE_LOCAL, GLOBAL_EXPLICIT: P.SCOPE_GLOBAL_EXPLICIT,
               GLOBAL_IMPLICIT: P.SCOPE_GLOBAL_IMPLICIT, FREE: P.SCOPE_FREE, CELL: P.SCOPE_CELL}
FLAG_NAMES = ((DEF_GLOBAL, "def_global"), (DEF_LOCAL, "def_local"), (DEF_PARAM, "param"),
              (DEF_NONLOCAL, "nonlocal"), (USE, "use"), (DEF_FREE, "def_free"), (DEF_FREE_CLASS, "free_class"),
              (DEF_IMPORT, "import"), (DEF_ANNOT, "annot"), (DEF_COMP_ITER, "comp_iter"),
              (DEF_TYPE_PARAM, "type_param"), (DEF_COMP_CELL, "comp_cell"))

COMP_TYPES = {"ListComp": "listcomp", "SetComp": "setcomp", "DictComp": "dictcomp", "GeneratorExp": "genexpr"}
FUNC_TYPES = ("FunctionDef", "AsyncFunctionDef")
BUILTIN_NAMES = frozenset(dir(_builtins))
TEXT_LIMIT = 120
_SPACE = re.compile(r"\s+")
_STR_START = re.compile(r"([A-Za-z]{0,2})('''|\"\"\"|'|\")")


class PyParseError(Exception):
    """The project's parser could not parse the module (``tree is None``)."""


def mangle(private, name):
    """``_Py_Mangle``: ``__x`` inside class ``C`` is ``_C__x``."""
    if private is None or not name.startswith("__") or name.endswith("__") or "." in name:
        return name
    stripped = private.lstrip("_")
    if not stripped:
        return name
    return "_" + stripped + name


def flags_text(flags):
    return "+".join(name for bit, name in FLAG_NAMES if flags & bit)


def _param_name(raw):
    if raw.startswith("**"):
        return raw[2:], "kwarg"
    if raw.startswith("*"):
        return raw[1:], "vararg"
    return raw, "normal"


# =============================================================================================
# f-strings: the replacement fields of an f-string are parsed as expressions
# =============================================================================================
def _string_parts(text, start, end):
    """[(prefix, quote, body_start, body_end)] of the string literals in ``text[start:end]``."""
    parts = []
    i = start
    while i < end:
        c = text[i]
        if c.isspace() or c == "\\":
            i += 1
            continue
        match = _STR_START.match(text, i)
        if match is None:
            break
        prefix, quote = match.group(1), match.group(2)
        j = match.end()
        while j < end:
            if text[j] == "\\":
                j += 2
                continue
            if text.startswith(quote, j):
                break
            j += 1
        parts.append((prefix, quote, match.end(), j))
        i = j + len(quote)
    return parts


def _skip_quoted(text, i, limit):
    quote = text[i]
    triple = text[i:i + 3]
    if triple in ("'''", '"""'):
        close = text.find(triple, i + 3, limit)
        return limit if close < 0 else close + 3
    close = i + 1
    while close < limit and text[close] != quote:
        if text[close] == "\\":
            close += 1
        close += 1
    return close + 1


def _fstring_fields(text, b0, b1, raw, out):
    i = b0
    while i < b1:
        c = text[i]
        if c == "\\" and not raw:
            if text.startswith("N{", i + 1):
                close = text.find("}", i, b1)
                i = b1 if close < 0 else close + 1
                continue
            i += 2
            continue
        if c == "{":
            if i + 1 < b1 and text[i + 1] == "{":
                i += 2
                continue
            i = _fstring_field(text, i + 1, b1, raw, out)
            continue
        i += 1


def _fstring_field(text, i, b1, raw, out):
    start = i
    depth = 0
    while i < b1:
        c = text[i]
        if c in "'\"":
            i = _skip_quoted(text, i, b1)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c == "!" and text[i + 1:i + 2] != "=":
            break
        elif depth == 0 and c == ":":
            break
        elif depth == 0 and c == "=" and text[i + 1:i + 2] != "=" and text[i - 1:i] not in ("=", "!", "<", ">"):
            k = i + 1
            while k < b1 and text[k] in " \t":
                k += 1
            if k < b1 and text[k] in "}!:":
                out.append((start, i))
                i = k
                start = None
                break
        i += 1
    if start is not None:
        out.append((start, i))
    if i >= b1:
        out.append((None, start))   # no closing "}": not an f-string this parser reads (PEP 701 nesting)
        return i
    if i < b1 and text[i] == "!":
        i += 2
    if i < b1 and text[i] == ":":
        i += 1
        while i < b1 and text[i] != "}":
            if text[i] == "{":
                if text[i + 1:i + 2] == "{":
                    i += 2
                    continue
                i = _fstring_field(text, i + 1, b1, raw, out)
                continue
            i += 1
    if i < b1 and text[i] == "}":
        i += 1
    return i


# =============================================================================================
# pass 1: CPython's symbol table
# =============================================================================================
class Table:
    """One block of CPython's symtable (module, function, lambda, class, comprehension)."""

    def __init__(self, kind, name, node, parent, comp=None):
        self.kind = kind            # "module" / "function" / "class"
        self.name = name            # symtable name ("top", "f", "lambda", "genexpr", "listcomp" ...)
        self.node = node            # the AST dict (Module for the top)
        self.parent = parent
        self.children = []          # original children (before PEP 709 splicing)
        self.symbols = {}           # name -> flags (insertion ordered)
        self.first = {}             # name -> AST dict of the first occurrence (for positions)
        self.comp = comp            # None / "listcomp" / "setcomp" / "dictcomp" / "genexpr"
        self.generator = False      # genexpr (symtable's ste_generator for comprehensions)
        self.comp_iter_target = False
        self.comp_iter_expr = 0
        self.inlined = False
        self.scopes = {}            # name -> LOCAL/... from this block's own analysis
        self.final = {}             # name -> (scope, flags) after update_symbols (non-inlined tables)
        self.copied = set()         # names an inlined comprehension copied into its parent's table
        self.free_flag = False
        # graph facts
        self.qualname = None
        self.child_base = None
        self.key = None
        self.graph_node = None
        self.private = None         # class name used for mangling inside this block
        self.is_async = False
        self.is_lambda = False
        self.is_generator = False
        self.first_param = None     # first parameter name of a def (``self`` / ``cls``)
        self.decorator_names = []
        self.spliced_children = []
        self.block = None           # PEP 695: "type params" / "type variable" / "type alias"
        self.can_see_class_scope = False
        self.mangled_names = None   # PEP 695 type parameters of a class: only these names are mangled
        self.owner = None           # for a "type variable" block: the type parameter dict

    @property
    def function_like(self):
        return self.kind == "function"

    def table_owner(self):
        """The table that holds this block's symbols in CPython's final view (inlined comps → parent)."""
        table = self
        while table.inlined:
            table = table.parent
        return table

    @property
    def lexical_parent(self):
        """The enclosing table, skipping a PEP 695 type-parameter scope (compile.c does the same)."""
        parent = self.parent
        while parent is not None and parent.block == "type params":
            parent = parent.parent
        return parent


class _Symtable:
    def __init__(self, tree, builder):
        self.b = builder
        self.top = Table("module", "top", tree, None)
        self.cur = self.top
        self.stack = [self.top]
        self.private = None
        self.tables = {id(tree): self.top}
        self.all = [self.top]
        self.future_annotations = builder.future_annotations

    # -- pass 1: flags ------------------------------------------------------------------------
    def add_def(self, name, flag, src, table=None):
        ste = table if table is not None else self.cur
        cur = self.cur
        if flag & DEF_TYPE_PARAM and cur.mangled_names is not None:
            cur.mangled_names.add(name)
        if cur.mangled_names is not None and name not in cur.mangled_names:
            mangled = name
        else:
            mangled = mangle(self.private, name)
        val = ste.symbols.get(mangled)
        val = flag if val is None else val | flag
        if ste.comp_iter_target:
            val |= DEF_COMP_ITER
        ste.symbols[mangled] = val
        if mangled not in ste.first and src is not None:
            ste.first[mangled] = src
        if flag & DEF_PARAM:
            return
        if flag & DEF_GLOBAL:
            glob = self.top.symbols
            glob[mangled] = flag | glob.get(mangled, 0)
            if mangled not in self.top.first and src is not None:
                self.top.first[mangled] = src

    def enter(self, kind, name, node, comp=None, key=None):
        table = Table(kind, name, node, self.cur, comp)
        if self.cur.mangled_names is not None and kind != "class":
            table.mangled_names = self.cur.mangled_names
        self.cur.children.append(table)
        self.tables[key if key is not None else id(node)] = table
        self.all.append(table)
        self.stack.append(table)
        self.cur = table
        table.private = self.private
        return table

    def exit(self):
        self.stack.pop()
        self.cur = self.stack[-1]

    def run(self):
        for stmt in self.top.node.get("body", []):
            self.stmt(stmt)
        self.analyze()
        return self

    def stmts(self, body):
        for stmt in body or ():
            self.stmt(stmt)

    def stmt(self, s):
        if not isinstance(s, dict):
            return
        kind = s.get("type")
        if kind in FUNC_TYPES:
            self.add_def(s["name"], DEF_LOCAL, s)
            for param in s.get("params") or ():
                if param.get("default") is not None:
                    self.expr(param["default"])
            for deco in s.get("decorators") or ():
                self.expr(deco)
            generic = bool(s.get("type_params"))
            if generic:
                params = s.get("params") or ()
                star = next((k for k, q in enumerate(params) if q.get("name", "").startswith("*")), len(params))
                has_defaults = True   # CPython tests `args->defaults != NULL`: an empty sequence is not NULL
                has_kwdefaults = any(q.get("default") is not None for q in params[star:])
                self.enter_type_params(s["name"], s, "def", has_defaults, has_kwdefaults)
            if not self.future_annotations:
                for param in s.get("params") or ():
                    if param.get("annotation") is not None:
                        self.expr(param["annotation"])
                if s.get("returns") is not None:
                    self.expr(s["returns"])
            table = self.enter("function", s["name"], s)
            table.is_async = kind == "AsyncFunctionDef"
            self.params(s.get("params") or (), s)
            self.stmts(s.get("body"))
            self.exit()
            if generic:
                self.exit()
        elif kind == "ClassDef":
            self.add_def(s["name"], DEF_LOCAL, s)
            for deco in s.get("decorators") or ():
                self.expr(deco)
            previous = self.private
            generic = bool(s.get("type_params"))
            if generic:
                self.enter_type_params(s["name"], s, "class", False, False)
            for base in s.get("bases") or ():
                self.call_arg(base)
            self.enter("class", s["name"], s)
            self.private = s["name"]
            self.cur.private = s["name"]
            if generic:
                self.add_def("__type_params__", DEF_LOCAL, s)
                self.add_def(".type_params", USE, s)
            self.stmts(s.get("body"))
            self.private = previous
            self.exit()
            if generic:
                self.exit()
        elif kind == "Return":
            if s.get("value") is not None:
                self.expr(s["value"])
        elif kind == "Delete":
            self.expr(s["target"], "del")
        elif kind == "Assign":
            node = s
            targets = []
            while isinstance(node, dict) and node.get("type") == "Assign":
                targets.append(node["target"])
                node = node["value"]
            for target in targets:
                self.expr(target, "store")
            self.expr(node)
        elif kind == "AugAssign":
            self.expr(s["target"], "store")
            self.expr(s["value"])
        elif kind == "AnnAssign":
            target = s["target"]
            if target.get("type") == "Name":
                if s.get("simple", 1):
                    self.add_def(target["id"], DEF_ANNOT | DEF_LOCAL, target)
                if s.get("value") is not None:
                    self.add_def(target["id"], DEF_LOCAL, target)
            else:
                self.expr(target, "store")
            if not self.future_annotations:
                self.expr(s["annotation"])
            if s.get("value") is not None:
                self.expr(s["value"])
        elif kind in ("For", "AsyncFor"):
            self.expr(s["target"], "store")
            self.expr(s["iter"])
            self.stmts(s.get("body"))
            self.stmts(s.get("orelse"))
        elif kind in ("While", "If"):
            self.expr(s["test"])
            self.stmts(s.get("body"))
            self.stmts(s.get("orelse"))
        elif kind == "Match":
            self.expr(s["subject"])
            for case in s.get("cases") or ():
                self.pattern(case["pattern"])
                if case.get("guard") is not None:
                    self.expr(case["guard"])
                self.stmts(case.get("body"))
        elif kind == "Raise":
            if s.get("exc") is not None:
                self.expr(s["exc"])
            if s.get("cause") is not None:
                self.expr(s["cause"])
        elif kind == "Try":
            self.stmts(s.get("body"))
            self.stmts(s.get("orelse"))
            for handler in s.get("handlers") or ():
                if handler.get("exc_type") is not None:
                    self.expr(handler["exc_type"])
                if handler.get("name"):
                    self.add_def(handler["name"], DEF_LOCAL, handler)
                self.stmts(handler.get("body"))
            self.stmts(s.get("finalbody"))
        elif kind == "Assert":
            self.expr(s["test"])
            if s.get("msg") is not None:
                self.expr(s["msg"])
        elif kind == "Import":
            for alias in s.get("names") or ():
                name = alias["alias"] or alias["name"]
                self.add_def(name.split(".")[0], DEF_IMPORT, alias)
        elif kind == "ImportFrom":
            for alias in s.get("names") or ():
                if alias["name"] == "*":
                    continue
                self.add_def(alias["alias"] or alias["name"], DEF_IMPORT, alias)
        elif kind == "Global":
            for name in s.get("names") or ():
                self.add_def(name, DEF_GLOBAL, s)
        elif kind == "Nonlocal":
            for name in s.get("names") or ():
                self.add_def(name, DEF_NONLOCAL, s)
        elif kind == "Expr":
            self.expr(s["value"])
        elif kind in ("Yield", "YieldFrom"):
            if s.get("value") is not None:
                self.expr(s["value"])
            self.cur.is_generator = True
        elif kind in ("With", "AsyncWith"):
            for item in s.get("items") or ():
                self.expr(item["context"])
                if item.get("alias") is not None:
                    self.expr(item["alias"], "store")
            self.stmts(s.get("body"))
        elif kind == "TypeAlias":
            self.add_def(s["name"], DEF_LOCAL, s)
            in_class = self.cur.kind == "class"
            generic = bool(s.get("type_params"))
            if generic:
                self.enter_type_params(s["name"], s, "alias", False, False)
            table = self.enter("function", s["name"], s, key=("alias", id(s)))
            table.block = "type alias"
            table.can_see_class_scope = in_class
            if in_class:
                self.add_def("__classdict__", USE, s["value"])
            self.expr(s["value"])
            self.exit()
            if generic:
                self.exit()

    def enter_type_params(self, name, node, kind, has_defaults, has_kwdefaults):
        """symtable_enter_type_param_block + the type parameters (PEP 695 / 696)."""
        in_class = self.cur.kind == "class"
        table = self.enter("function", name, node, key=("type params", id(node)))
        table.block = "type params"
        if in_class:
            table.can_see_class_scope = True
            self.add_def("__classdict__", USE, node)
        if kind == "class":
            self.add_def(".type_params", DEF_LOCAL, node)
            self.add_def(".type_params", USE, node)
            self.add_def(".generic_base", DEF_LOCAL, node)
            self.add_def(".generic_base", USE, node)
            self.private = node["name"]
            table.private = node["name"]
            table.mangled_names = set()
        if has_defaults:
            self.add_def(".defaults", DEF_PARAM, node)
        if has_kwdefaults:
            self.add_def(".kwdefaults", DEF_PARAM, node)
        for param in node.get("type_params") or ():
            self.add_def(param["name"], DEF_TYPE_PARAM | DEF_LOCAL, param)
            for which in ("bound", "default"):
                expr = param.get(which)
                if expr is None:
                    continue
                visible = self.cur.can_see_class_scope
                variable = self.enter("function", param["name"], expr, key=("type variable", id(param), which))
                variable.block = "type variable"
                variable.owner = param
                variable.can_see_class_scope = visible
                if visible:
                    self.add_def("__classdict__", USE, expr)
                self.expr(expr)
                self.exit()
        return table

    def params(self, params, src):
        for param in params:
            raw = param.get("name")
            if raw == "*" or raw is None:
                continue
            name, _ = _param_name(raw)
            self.add_def(name, DEF_PARAM, param)

    def call_arg(self, arg):
        if not isinstance(arg, dict):
            return
        kind = arg.get("type")
        if kind in ("keyword", "Starred", "DictUnpack"):
            self.expr(arg["value"])
        else:
            self.expr(arg)

    def expr(self, e, ctx="load"):
        if not isinstance(e, dict):
            return
        kind = e.get("type")
        if kind == "Name":
            self.add_def(e["id"], USE if ctx == "load" else DEF_LOCAL, e)
            if ctx == "load" and self.cur.function_like and e["id"] == "super":
                self.add_def("__class__", USE, e)
        elif kind == "Attribute":
            self.expr(e["value"])
        elif kind == "Subscript":
            self.expr(e["value"])
            self.expr(e["slice"])
        elif kind == "Starred":
            self.expr(e["value"], ctx)
        elif kind in ("Tuple", "List"):
            for elt in e.get("elts") or ():
                self.expr(elt, ctx)
        elif kind == "Set":
            for elt in e.get("elts") or ():
                self.expr(elt)
        elif kind == "Dict":
            for key in e.get("keys") or ():
                if key is not None:
                    self.expr(key)
            for value in e.get("values") or ():
                self.expr(value)
        elif kind in ("BinOp", "Compare", "BoolOp"):
            self.expr(e["left"])
            self.expr(e["right"])
        elif kind == "UnaryOp":
            self.expr(e["operand"])
        elif kind == "IfExp":
            self.expr(e["test"])
            self.expr(e["body"])
            self.expr(e["orelse"])
        elif kind == "Call":
            self.expr(e["func"])
            for arg in e.get("args") or ():
                self.call_arg(arg)
        elif kind == "Lambda":
            for param in e.get("params") or ():
                if param.get("default") is not None:
                    self.expr(param["default"])
            table = self.enter("function", "lambda", e)
            table.is_lambda = True
            self.params(e.get("params") or (), e)
            self.expr(e["body"])
            self.exit()
        elif kind == "NamedExpr":
            if self.cur.comp is not None:
                self.extend_namedexpr(e["target"])
            self.expr(e["value"])
            self.expr(e["target"], "store")
        elif kind == "Await":
            self.expr(e["value"])
        elif kind in ("Yield", "YieldFrom"):
            if e.get("value") is not None:
                self.expr(e["value"])
            self.cur.is_generator = True
        elif kind == "Slice":
            for field in ("lower", "upper", "step"):
                if e.get(field) is not None:
                    self.expr(e[field])
        elif kind == "Str":
            for field in self.b.fstring(e):
                self.expr(field)
        elif kind in ("keyword", "DictUnpack"):
            self.expr(e["value"])
        elif kind in COMP_TYPES:
            self.comprehension(e)
        elif kind == "MatchAs":
            self.expr(e["pattern"])

    def comprehension(self, e):
        kind = e["type"]
        generators = e["generators"]
        outermost = generators[0]
        self.cur.comp_iter_expr += 1
        self.expr(outermost["iter"])
        self.cur.comp_iter_expr -= 1
        table = self.enter("function", COMP_TYPES[kind], e, comp=COMP_TYPES[kind])
        self.add_def(".0", DEF_PARAM, e)
        table.comp_iter_target = True
        self.expr(outermost["target"], "store")
        table.comp_iter_target = False
        for cond in outermost.get("ifs") or ():
            self.expr(cond)
        for gen in generators[1:]:
            table.comp_iter_target = True
            self.expr(gen["target"], "store")
            table.comp_iter_target = False
            table.comp_iter_expr += 1
            self.expr(gen["iter"])
            table.comp_iter_expr -= 1
            for cond in gen.get("ifs") or ():
                self.expr(cond)
        if kind == "DictComp":
            self.expr(e["value"])
            self.expr(e["key"])
        else:
            self.expr(e["elt"])
        table.generator = kind == "GeneratorExp"
        self.exit()

    def extend_namedexpr(self, target):
        name = target.get("id")
        if name is None:
            return
        for ste in reversed(self.stack):
            if ste.comp is not None:
                continue
            if ste.kind == "function":
                if ste.symbols.get(name, 0) & DEF_GLOBAL:
                    self.add_def(name, DEF_GLOBAL, target)
                else:
                    self.add_def(name, DEF_NONLOCAL, target)
                self.add_def(name, DEF_LOCAL, target, table=ste)
                return
            if ste.kind == "module":
                self.add_def(name, DEF_GLOBAL, target)
                self.add_def(name, DEF_GLOBAL, target, table=ste)
                return
            return

    def pattern(self, p):
        if not isinstance(p, dict):
            return
        kind = p.get("type")
        if kind == "Name":
            if p["id"] != "_":
                self.add_def(p["id"], DEF_LOCAL, p)
        elif kind == "MatchAs":
            self.pattern(p["pattern"])
            self.add_def(p["name"], DEF_LOCAL, p)
        elif kind == "BinOp" and p.get("op") == "|":
            self.pattern(p["left"])
            self.pattern(p["right"])
        elif kind in ("List", "Tuple"):
            for elt in p.get("elts") or ():
                if elt.get("type") == "Starred":
                    value = elt["value"]
                    if value.get("type") == "Name" and value["id"] != "_":
                        self.add_def(value["id"], DEF_LOCAL, value)
                else:
                    self.pattern(elt)
        elif kind == "Dict":
            for key, value in zip(p.get("keys") or (), p.get("values") or ()):
                if key is None:
                    if isinstance(value, dict) and value.get("type") == "Name":
                        self.add_def(value["id"], DEF_LOCAL, value)
                    continue
                self.expr(key)
                self.pattern(value)
        elif kind == "Call":
            self.expr(p["func"])
            for arg in p.get("args") or ():
                if isinstance(arg, dict) and arg.get("type") == "keyword":
                    self.pattern(arg["value"])
                else:
                    self.pattern(arg)
        else:
            self.expr(p)

    # -- pass 2: analysis (symtable.c analyze_block & co.) --------------------------------------
    def analyze(self):
        free = set()
        glob = set()
        self.analyze_block(self.top, None, free, glob, None)

    def analyze_name(self, ste, scopes, name, flags, bound, local, free, glob, class_entry=None):
        if flags & DEF_GLOBAL:
            scopes[name] = GLOBAL_EXPLICIT
            glob.add(name)
            if bound is not None:
                bound.discard(name)
            return
        if flags & DEF_NONLOCAL:
            scopes[name] = FREE
            ste.free_flag = True
            free.add(name)
            return
        if flags & DEF_BOUND:
            scopes[name] = LOCAL
            local.add(name)
            glob.discard(name)
            return
        if class_entry is not None:
            # a PEP 695 scope that sees the class namespace: the class binding wins at run time
            class_flags = class_entry.symbols.get(name, 0)
            if class_flags & DEF_GLOBAL:
                scopes[name] = GLOBAL_EXPLICIT
                return
            if class_flags & DEF_BOUND and not class_flags & DEF_NONLOCAL:
                scopes[name] = GLOBAL_IMPLICIT
                return
        if bound is not None and name in bound:
            scopes[name] = FREE
            ste.free_flag = True
            free.add(name)
            return
        scopes[name] = GLOBAL_IMPLICIT

    def analyze_block(self, ste, bound, free, glob, class_entry):
        local = set()
        scopes = {}
        newglobal = set()
        newfree = set()
        newbound = set()
        inlined_cells = set()
        if ste.kind == "class":
            newglobal |= glob
            if bound is not None:
                newbound |= bound
        for name, flags in list(ste.symbols.items()):
            self.analyze_name(ste, scopes, name, flags, bound, local, free, glob, class_entry)
        if ste.kind != "class":
            if ste.function_like:
                newbound |= local
            if bound is not None:
                newbound |= bound
            newglobal |= glob
        else:
            newbound.add("__class__")
            newbound.add("__classdict__")
        ste.scopes = scopes
        children = list(ste.children)
        spliced = []
        for entry in children:
            new_class_entry = None
            if entry.can_see_class_scope:
                if ste.kind == "class":
                    new_class_entry = ste
                elif class_entry is not None:
                    new_class_entry = class_entry
            inline_comp = entry.comp is not None and not entry.generator and not ste.can_see_class_scope
            child_free = set(newfree)
            self.analyze_block(entry, set(newbound), child_free, set(newglobal), new_class_entry)
            if inline_comp:
                self.inline_comprehension(ste, entry, scopes, child_free, inlined_cells)
                entry.inlined = True
            newfree |= child_free
        for entry in children:
            if entry.inlined:
                spliced.extend(entry.spliced_children)
            else:
                spliced.append(entry)
        ste.spliced_children = spliced
        if ste.function_like:
            for name, scope in list(scopes.items()):
                if scope != LOCAL:
                    continue
                if name not in newfree and name not in inlined_cells:
                    continue
                scopes[name] = CELL
                newfree.discard(name)
        elif ste.kind == "class":
            newfree.discard("__class__")
            newfree.discard("__classdict__")
        self.update_symbols(ste, scopes, bound, newfree, inlined_cells,
                            ste.kind == "class" or ste.can_see_class_scope)
        free |= newfree

    def inline_comprehension(self, ste, comp, scopes, comp_free, inlined_cells):
        remove_dunder_class = False
        for name, (scope, only_flags) in list(comp.final.items()):
            if only_flags & DEF_PARAM:
                continue
            if scope == CELL or only_flags & DEF_COMP_CELL:
                inlined_cells.add(name)
            existing = ste.symbols.get(name)
            if scope == FREE and ste.kind == "class" and name == "__class__":
                scope = GLOBAL_IMPLICIT
                comp_free.discard(name)
                remove_dunder_class = True
            if existing is None:
                ste.symbols[name] = only_flags
                if name in comp.first and name not in ste.first:
                    ste.first[name] = comp.first[name]
                scopes[name] = scope
                comp.copied.add(name)
            else:
                if not self.is_free_in_any_child(comp, name):
                    if existing & DEF_BOUND and ste.kind != "class":
                        comp_free.discard(name)
        comp.free_flag = bool(comp_free)
        if remove_dunder_class:
            comp.final.pop("__class__", None)

    @staticmethod
    def is_free_in_any_child(entry, name):
        for child in entry.spliced_children:
            found = child.final.get(name)
            if found is not None and found[0] == FREE:
                return True
        return False

    def update_symbols(self, ste, scopes, bound, free, inlined_cells, classflag):
        final = {}
        for name, flags in ste.symbols.items():
            if name in inlined_cells:
                flags |= DEF_COMP_CELL
            final[name] = (scopes.get(name, GLOBAL_IMPLICIT), flags)
        for name in free:
            known = final.get(name)
            if known is not None:
                if classflag:
                    final[name] = (known[0], known[1] | DEF_FREE_CLASS)
                continue
            if bound is not None and name not in bound:
                continue
            final[name] = (FREE, 0)
            ste.symbols[name] = 0
            scopes[name] = FREE
        ste.final = final


# =============================================================================================
# pass 2: nodes and edges
# =============================================================================================
class _Def:
    """One binding of a name (for call resolution and reaching definitions)."""

    __slots__ = ("kind", "node", "table", "decorated", "info")

    def __init__(self, kind, node, table, decorated=False, info=None):
        self.kind = kind          # def / class / import / param / assign / for / with / except / del / walrus ...
        self.node = node          # graph node index of the site
        self.table = table
        self.decorated = decorated
        self.info = info          # import: ("import", dotted name, alias) / ("from", "..module", name)


class _Builder:
    def __init__(self, source, path, root=None, module=None):
        from orionparser.languages.python.positions import parse_with_positions

        self.path = path
        self.root = root
        self.file = M.id_path(str(path), root) if path is not None else "<source>"
        self.module = module
        parsed = parse_with_positions(source)
        if parsed.tree is None:
            raise PyParseError(f"{self.file}: the Python parser returned no tree")
        self.parsed = parsed
        self.tree = parsed.tree
        self.text = parsed.text
        self.source = parsed.text          # line endings normalised, as CPython reads it
        self.map = parsed.map
        self.pos = dict(parsed.positions)
        self.keep = [parsed]
        self.fstrings = {}
        self.fstring_errors = []
        self.parse_errors = []
        self.future_annotations = self._future_annotations()
        self.ids = M.IdAllocator()
        self.nodes = []
        self.node_ids = []
        self.edges = []
        self.fallbacks = 0
        self.loc_stack = []
        self.defs = defaultdict(list)        # Var node -> [_Def]
        self.var_of = {}                      # (id(table), name) -> Var node
        self.own_var = {}                     # (id(comp table), name) -> comprehension-own Var node
        self.calls = []                       # (Call node, callee AST, table, scope context)
        self.arg_funcs = []                   # (Call node, arg AST, table)
        self.stmt_uses = defaultdict(list)    # cfg node -> [(Use node, Var node, access, partial)]
        self.stmt_of = {}                     # id(AST statement) -> cfg node
        self.cur_stmt = None
        self.comp_targets = []                # stack of {name: [Use write nodes]} of enclosing comprehensions
        self.flows = []                       # (table, body statements or lambda body, entry, exit)
        self.class_tables = {}                # Type node -> Table
        self.func_tables = {}                 # Func node -> Table
        self.unresolved = {}
        self.attr_vars = {}                   # (class Type node, attr) -> Var node
        self.attr_refs = []                   # ((id(class table), attr), Ope node, access) read before written
        self.attr_owner = {}
        self.pending_binds = []               # (table, mangled name, site, kind, info, decorated, stmt)
        self.pending_uses = []                # (Use, table, mangled name, access, stmt, comprehension frame)
        self.imports_seen = []
        self.param_specs = []                 # (table, params, Func node)
        self.param_vars = defaultdict(list)   # Func node -> its parameter Vars in order
        self.first_param_of = {}              # Var of a def's first parameter -> the def's table
        self.stmt_defs = defaultdict(list)    # cfg node -> [(site, Var)] (def / class / import)
        self.walrus_vars = {}
        self.use_var = {}
        self.comp_frames = []
        self.star_import = False
        self.claim = None                     # the next node added becomes this statement's cfg node
        self.copy_of = {}                     # cfg-only copy -> original statement node
        self.assigned_value = {}              # Use(write) of a plain name -> the assigned AST value
        self.annotated = {}                   # Use / param Var -> its annotation AST
        self.all_names = None                 # module-level __all__ (a literal list of strings)
        self.receiver_of = {}                 # Call -> (class Type node, method, how): for the project
        self.type_checking = 0                # inside `if TYPE_CHECKING:` (imports only for type checkers)
        self.walrus_uses = set()              # Use nodes bound by `:=`
        self.implicit_sites = []
        self.super_of = {}                    # Call -> (class Type node, method): super().method()              # (node, receiver expr, special method, table, kind): audit L10

    # -- source & locations ------------------------------------------------------------------
    def _future_annotations(self):
        for stmt in self.tree.get("body", []):
            if not isinstance(stmt, dict):
                continue
            kind = stmt.get("type")
            if kind == "Expr" and isinstance(stmt.get("value"), dict) and stmt["value"].get("type") == "Str":
                continue
            if kind == "ImportFrom" and stmt.get("module") == "__future__":
                if any(alias["name"] == "annotations" for alias in stmt.get("names") or ()):
                    return True
                continue
            break
        return False

    def span(self, node):
        known = self.pos.get(id(node))
        if known is None:
            return None
        return known

    def loc(self, node):
        """(line, col, end_line, end_col, text) of an AST dict, or None."""
        known = self.pos.get(id(node)) if node is not None else None
        if known is None:
            return None
        return self.loc_of(*known)

    def loc_of(self, start, end):
        line, col, end_line, end_col = self.map.span(start, end)
        text = _SPACE.sub(" ", self.text[start:end]).strip()
        if len(text) > TEXT_LIMIT:
            text = text[:TEXT_LIMIT]
        return (line, col, end_line, end_col, text)

    def here(self):
        return self.loc_stack[-1] if self.loc_stack else (1, 1, 1, 1, "")

    # -- nodes / edges -------------------------------------------------------------------------
    def add(self, kind, src, node_id, loc=None, **attrs):
        if loc is None:
            loc = self.loc(src) if src is not None else None
            if loc is None:
                self.fallbacks += 1 if src is not None else 0
                loc = self.here()
        line, col, end_line, end_col, text = loc
        data = {"kind": kind, "file": self.file, "line": line, "col": col, "end_line": end_line,
                "end_col": end_col, "text": text}
        data.update(attrs)
        self.nodes.append(data)
        self.node_ids.append(node_id)
        index = len(self.nodes) - 1
        if self.claim is not None:
            self.stmt_of[self.claim] = index
            self.cur_stmt = index
            self.claim = None
        return index

    def edge(self, u, v, layer, **attrs):
        attrs["layer"] = layer
        self.edges.append((u, v, attrs))

    def ast_edge(self, u, v, role, index=0, **extra):
        attrs = {"layer": M.AST, "role": role, "index": index}
        attrs.update(extra)
        self.edges.append((u, v, attrs))

    def numbered(self, table):
        return self.ids.numbered(self.file, table.qualname if table.kind != "module" else "<module>")

    # -- f-strings ---------------------------------------------------------------------------
    def fstring(self, e):
        """The replacement-field expressions of a Str dict, format specs included (empty if not an f-string)."""
        key = id(e)
        known = self.fstrings.get(key)
        if known is not None:
            return known
        fields = []

        def collect(parts):
            for part in parts or ():
                if isinstance(part, dict) and part.get("type") == "FormattedValue":
                    fields.append(part["value"])
                    collect(part.get("format_spec"))
        collect(e.get("parts"))
        self.fstrings[key] = fields
        return fields

    # -- scopes ------------------------------------------------------------------------------
    def build_tables(self):
        self.st = _Symtable(self.tree, self).run()
        # qualnames (compile.c compiler_set_qualname) and keys
        for table in self.st.all:
            if table.kind == "module":
                table.qualname = "<module>"
                table.child_base = None
                continue
            parent = table.parent
            qparent = table.lexical_parent        # a type-parameter scope is transparent
            name = self.scope_name(table)
            force_global = False
            if table.kind in ("function", "class") and not table.is_lambda and table.comp is None \
                    and table.block is None:
                owner = qparent.table_owner()
                found = owner.final.get(mangle(qparent.private, table.node["name"]))
                force_global = found is not None and found[0] == GLOBAL_EXPLICIT
            base = None if force_global else qparent.child_base
            table.qualname = name if base is None else base + "." + name
            if table.block == "type variable":
                table.qualname = parent.qualname + "." + name
            if table.block == "type params":
                table.child_base = qparent.child_base
            elif table.comp is None and table.kind == "function":
                table.child_base = table.qualname + ".<locals>"
            elif table.comp == "genexpr" or table.kind == "class":
                table.child_base = table.qualname
            else:
                table.child_base = parent.child_base
        ordered = sorted((t for t in self.st.all if t.kind != "module"), key=self.table_order)
        seen = defaultdict(int)
        self.st.top.key = "<module>#1"
        for table in ordered:
            seen[table.qualname] += 1
            table.key = f"{table.qualname}#{seen[table.qualname]}"

    def table_order(self, table):
        span = self.scope_start(table.node)
        if span is None:
            return (0, 0)
        line, col, _, _ = self.map.span(span, span + 1)
        return (line, col)

    def scope_start(self, node):
        """Offset where CPython places a scope node (the parser already puts a sole generator
        argument at the call's "(")."""
        known = self.pos.get(id(node))
        return None if known is None else known[0]

    @staticmethod
    def scope_name(table):
        if table.block == "type params":
            return f"<generic parameters of {table.name}>"
        if table.block is not None:
            return table.name
        if table.comp is not None:
            return f"<{table.comp}>"
        if table.is_lambda:
            return "<lambda>"
        return table.node["name"]

    # -- Var nodes (the symbol tables) -------------------------------------------------------
    def make_vars(self):
        for table in self.st.all:
            if table.inlined:
                continue
            owner_node = table.graph_node
            index = 0
            for name, (scope, flags) in table.final.items():
                var = self.new_var(table, name, scope, flags)
                self.ast_edge(owner_node, var, "symbol", index)
                index += 1

    def new_var(self, table, name, scope, flags):
        src = table.first.get(name)
        loc = self.loc(src) if src is not None else None
        if loc is None:
            loc = self.nodes[table.graph_node]["line"], self.nodes[table.graph_node]["col"], \
                self.nodes[table.graph_node]["end_line"], self.nodes[table.graph_node]["end_col"], name
        else:
            loc = loc[:4] + (name,)
        if flags & DEF_PARAM:
            role = "param"
        elif scope == FREE:
            role = "free"
        elif scope == CELL:
            role = "cell"
        elif scope in (GLOBAL_EXPLICIT, GLOBAL_IMPLICIT):
            role = "global"
        elif flags & DEF_IMPORT:
            role = "import"
        elif table.kind == "module":
            role = "global"
        elif table.kind == "class":
            role = "classvar"
        else:
            role = "local"
        node_id = self.ids.scoped(self.file, f"{table.qualname}:{name}")
        var = self.add(M.VAR, None, node_id, loc=loc, name=name, role=role, scope=table.key,
                       binding=SCOPE_NAMES[scope], flags=flags_text(flags), annotation=None, param_kind=None,
                       has_default=False)
        self.var_of[(id(table), name)] = var
        return var

    def comp_own_var(self, comp, name):
        key = (id(comp), name)
        var = self.own_var.get(key)
        if var is None:
            src = comp.first.get(name)
            loc = self.loc(src) if src is not None else None
            if loc is None:
                data = self.nodes[comp.graph_node]
                loc = (data["line"], data["col"], data["end_line"], data["end_col"], name)
            else:
                loc = loc[:4] + (name,)
            node_id = self.ids.scoped(self.file, f"{comp.qualname}:{name}")
            var = self.add(M.VAR, None, node_id, loc=loc, name=name, role="local", scope=comp.key,
                           binding=P.SCOPE_LOCAL, flags="", annotation=None, param_kind=None, has_default=False,
                           comprehension=True)
            self.own_var[key] = var
        return var

    def table_var(self, table, name):
        """The Var of ``name`` in the symbol table view of ``table`` (inlined comps → their owner)."""
        if table.inlined:
            if name in table.copied:
                return self.table_var(table.parent, name)
            return self.comp_own_var(table, name)
        return self.var_of.get((id(table), name))

    @staticmethod
    def has_name(table, name):
        return name in table.scopes if table.inlined else name in table.final

    def scope_of(self, table, name):
        if table.inlined:
            return table.scopes.get(name, GLOBAL_IMPLICIT)
        found = table.final.get(name)
        return found[0] if found is not None else table.scopes.get(name, GLOBAL_IMPLICIT)

    def binder(self, table, name):
        """Where the value of ``name`` (mangled) seen from ``table`` is bound: a Var node or None."""
        scope = self.scope_of(table, name)
        if scope in (LOCAL, CELL):
            return self.table_var(table, name)
        if scope == FREE:
            outer = table.parent
            while outer is not None:
                if outer.kind != "class" and self.has_name(outer, name):
                    if self.scope_of(outer, name) in (LOCAL, CELL):
                        return self.table_var(outer, name)
                outer = outer.parent
            return None
        # global
        top = self.st.top
        found = top.final.get(name)
        if found is not None and (found[0] == LOCAL or found[1] & (DEF_BOUND | DEF_GLOBAL)):
            return self.var_of.get((id(top), name))
        return None

    # -- the walk ------------------------------------------------------------------------------
    def build(self):
        self.build_tables()
        root = self.tree
        file_loc = (1, 1, max(1, self.source.count("\n")), 1, self.file)
        self.file_node = self.add(M.FILE, None, self.ids.scoped(self.file, "@file"), loc=file_loc,
                                  path=str(self.path) if self.path is not None else "<source>",
                                  module=self.module, qualname="<module>", scope_key="<module>#1",
                                  doc=_docstring(root.get("body")))
        self.st.top.graph_node = self.file_node
        self.loc_stack.append(file_loc)
        entry = self.add(M.ENTRY, None, f"{self.file}::<module>#entry", loc=file_loc)
        last = self.last_line()
        exit_ = self.add(M.EXIT, None, f"{self.file}::<module>#exit", loc=(last, 1, last, 1, ""))
        self.ast_edge(self.file_node, entry, "entry")
        self.ast_edge(self.file_node, exit_, "exit")
        self.table = self.st.top
        body = root.get("body") or []
        # scope nodes are created during the walk; Vars once every scope node exists
        self.block(body, self.file_node, "body", 0)
        self.flows.append((self.st.top, body, entry, exit_, None))
        self.make_vars()
        self.bind_params()
        self.flush_uses()
        from .py_dynamic import scan
        is_package = self.path is not None and Path(str(self.path)).name in ("__init__.py", "__init__.pyi")
        self.dynamic = scan(self.tree, self.module, is_package)
        self.resolve_calls()
        self.type_layer()
        self.include_layer()
        for table, body, entry, exit_, lam in self.flows:
            flow = _Flow(self, table, entry, exit_)
            flow.run(body, lam)
        self.complexities()
        return self.graph()

    def last_line(self):
        return max(1, self.source.count("\n") + (0 if self.source.endswith("\n") else 1))

    # Uses are created before the Var nodes exist (Vars need every scope node first): they are
    # recorded and their ref edges laid by flush_uses().
    def block(self, body, parent, role, index):
        if not body:
            return None
        first = next((s for s in body if isinstance(s, dict) and s.get("type") != "ErrorNode"), None)
        loc = self.loc(first) if first is not None else None
        if loc is None:
            loc = self.here()
        node = self.add(M.BLOCK, None, self.numbered(self.table), loc=loc, depth=len(self.loc_stack))
        self.ast_edge(parent, node, role, index)
        for k, stmt in enumerate(body):
            child = self.stmt(stmt)
            if child is not None:
                self.ast_edge(node, child, "body", k)
        return node

    def stmt(self, s):
        if not isinstance(s, dict):
            return None
        kind = s.get("type")
        if kind == "ErrorNode":
            line = s.get("_line", 0)
            self.parse_errors.append(("ErrorNode", line))
        loc = self.loc(s)
        if loc is None and kind == "ErrorNode" and s.get("_line"):
            line = s["_line"]
            lines = self.text.split("\n")
            source = lines[line - 1] if 0 < line <= len(lines) else ""
            loc = (line, 1, line, max(1, len(source)), source.strip())
        if loc is None:
            self.fallbacks += 1
            loc = self.here()
        self.loc_stack.append(loc)
        previous = self.cur_stmt
        try:
            if kind == "ErrorNode":
                return self.error_stmt(s, loc)
            node = self._stmt(s, kind, loc)
            if node is not None and s.get("error"):
                # a header the parser put in place of a broken one (parser._recover): the block is real
                self.nodes[node]["parse_error"] = s["error"]
                self.nodes[node]["error_source"] = s.get("error_source", "")
            return node
        finally:
            self.cur_stmt = previous
            self.loc_stack.pop()

    def error_stmt(self, s, loc):
        """A statement the parser could not read (``ErrorNode``): an ``Error`` node with the syntax error
        as ``reason`` and the text as written (audit M5)."""
        num = self.numbered(self.table)
        line = s.get("_line") or loc[0]
        reason = s.get("message")
        if not reason:
            reason = next((m for l, _, m in self.parsed.errors if l >= line), None) or \
                next((m for _, _, m in self.parsed.errors), "syntax error")
        node = self.add(P.ERROR, None, num, loc=loc, reason=reason, source=s.get("source", loc[4]))
        self.begin(s, node)
        return node

    def _stmt(self, s, kind, loc):
        table = self.table
        num = self.numbered(table)
        if kind in FUNC_TYPES:
            return self.function(s, loc)
        if kind == "ClassDef":
            return self.classdef(s, loc)
        if kind == "Expr":
            value = s["value"]
            node = self.expr_stmt(value, s)
            return node
        if kind == "Assign":
            node = self.add(M.OPE, None, num, loc=loc, type="Assign", name="=")
            self.begin(s, node)
            targets = []
            value = s
            while isinstance(value, dict) and value.get("type") == "Assign":
                targets.append(value["target"])
                value = value["value"]
            for k, target in enumerate(targets):
                lhs = self.expr(target, "write")
                self.ast_edge(node, lhs, "lhs", k)
                if isinstance(target, dict) and target.get("type") == "Name":
                    self.assigned_value[lhs] = value
            self.ast_edge(node, self.expr(value), "rhs", 0)
            if self.table.kind == "module" and len(targets) == 1 and targets[0].get("type") == "Name" \
                    and targets[0]["id"] == "__all__":
                self.all_names = _string_list(value)
            return node
        if kind == "AugAssign":
            node = self.add(M.OPE, None, num, loc=loc, type="AugAssign", name=s["op"])
            self.begin(s, node)
            self.ast_edge(node, self.expr(s["target"], "readwrite"), "lhs", 0)
            self.ast_edge(node, self.expr(s["value"]), "rhs", 0)
            return node
        if kind == "AnnAssign":
            node = self.add(M.OPE, None, num, loc=loc, type="AnnAssign", name=":")
            self.begin(s, node)
            target = s["target"]
            access = "write" if s.get("value") is not None else "annotate"
            lhs = self.expr(target, access)
            self.ast_edge(node, lhs, "lhs", 0)
            if isinstance(target, dict) and target.get("type") == "Name":
                self.annotated[lhs] = s["annotation"]
                if s.get("value") is not None:
                    self.assigned_value[lhs] = s["value"]
            self.ast_edge(node, self.expr(s["annotation"], annotation=True), "annotation", 0)
            if s.get("value") is not None:
                self.ast_edge(node, self.expr(s["value"]), "rhs", 0)
            return node
        if kind == "Return":
            node = self.add(M.JUMP, None, num, loc=loc, type="return")
            self.begin(s, node)
            if s.get("value") is not None:
                self.ast_edge(node, self.expr(s["value"]), "value", 0)
            return node
        if kind == "Raise":
            node = self.add(M.JUMP, None, num, loc=loc, type="raise")
            self.begin(s, node)
            if s.get("exc") is not None:
                self.ast_edge(node, self.expr(s["exc"]), "value", 0)
            if s.get("cause") is not None:
                self.ast_edge(node, self.expr(s["cause"]), "cause", 0)
            return node
        if kind in ("Break", "Continue"):
            node = self.add(M.JUMP, None, num, loc=loc, type=kind.lower())
            self.begin(s, node)
            return node
        if kind == "Pass":
            node = self.add(P.STMT, None, num, loc=loc, type="pass")
            self.begin(s, node)
            return node
        if kind == "Delete":
            node = self.add(M.OPE, None, num, loc=loc, type="Delete", name="del")
            self.begin(s, node)
            target = s["target"]
            items = target["elts"] if target.get("type") == "Tuple" and not target.get("_paren") else [target]
            for k, item in enumerate(items):
                self.ast_edge(node, self.expr(item, "del"), "operand", k)
            return node
        if kind == "Assert":
            node = self.add(P.STMT, None, num, loc=loc, type="assert")
            self.begin(s, node)
            self.ast_edge(node, self.expr(s["test"]), "cond", 0)
            if s.get("msg") is not None:
                self.ast_edge(node, self.expr(s["msg"]), "message", 0)
            return node
        if kind in ("Global", "Nonlocal"):
            node = self.add(P.STMT, None, num, loc=loc, type=kind.lower(), names=list(s.get("names") or ()))
            self.begin(s, node)
            return node
        if kind in ("Import", "ImportFrom"):
            return self.import_stmt(s, kind, loc, num)
        if kind in ("Yield", "YieldFrom"):
            node = self.add(M.JUMP, None, num, loc=loc, type="yield" if kind == "Yield" else "yield from")
            self.begin(s, node)
            if s.get("value") is not None:
                self.ast_edge(node, self.expr(s["value"]), "value", 0)
            return node
        if kind == "If":
            return self.if_stmt(s, loc, num)
        if kind == "While":
            node = self.add(M.LOOP, None, num, loc=loc, type="while")
            self.begin(s, node)
            self.ast_edge(node, self.expr(s["test"]), "cond", 0)
            self.block(s.get("body"), node, "body", 0)
            self.block(s.get("orelse"), node, "else", 0)
            return node
        if kind in ("For", "AsyncFor"):
            node = self.add(M.LOOP, None, num, loc=loc, type="for" if kind == "For" else "async for")
            self.begin(s, node)
            self.ast_edge(node, self.expr(s["target"], "write"), "target", 0)
            self.ast_edge(node, self.expr(s["iter"]), "iter", 0)
            self.implicit_sites.append((node, s["iter"], "__aiter__" if kind == "AsyncFor" else "__iter__",
                                        self.table, None))
            self.block(s.get("body"), node, "body", 0)
            self.block(s.get("orelse"), node, "else", 0)
            return node
        if kind == "Try":
            return self.try_stmt(s, loc, num)
        if kind in ("With", "AsyncWith"):
            node = self.add(P.WITH, None, num, loc=loc, is_async=kind == "AsyncWith", part="entry")
            self.begin(s, node)
            for k, item in enumerate(s.get("items") or ()):
                self.ast_edge(node, self.expr(item["context"]), "item", k)
                for dunder in (("__aenter__", "__aexit__") if kind == "AsyncWith" else ("__enter__", "__exit__")):
                    self.implicit_sites.append((node, item["context"], dunder, self.table, None))
                if item.get("alias") is not None:
                    self.ast_edge(node, self.expr(item["alias"], "write"), "target", k)
            self.block(s.get("body"), node, "body", 0)
            # the exit of the with statement (``__exit__``): at the end of the statement
            end = self.end_loc(s, loc)
            exit_node = self.add(P.WITH, None, self.numbered(self.table), loc=end[:4] + ("",),
                                 is_async=kind == "AsyncWith", part="exit")
            self.stmt_of[("with-exit", id(s))] = exit_node
            self.ast_edge(node, exit_node, "exit", 0)
            return node
        if kind == "Match":
            return self.match_stmt(s, loc, num)
        if kind == "TypeAlias":
            alias = self.st.tables[("alias", id(s))]
            node = self.add(M.TYPE, None, num, loc=loc, name=s["name"], qualname=alias.qualname, category="alias",
                            bases=[], decorators=[], doc="")
            self.begin(s, node)
            self.bind_name(s["name"], node, "assign")
            outer = self.table
            holder = node
            if s.get("type_params"):
                self.type_param_block(s, node, loc)
                holder = self.st.tables[("type params", id(s))].graph_node
                self.table = self.st.tables[("type params", id(s))]
            block = self.add(M.BLOCK, None, self.ids.scoped(self.file, alias.qualname + "#value"), loc=loc,
                             depth=0, qualname=alias.qualname, scope_key=alias.key, scope_kind="type alias")
            alias.graph_node = block
            self.ast_edge(holder, block, "value", 0)
            # the value is evaluated lazily, in the alias's own scope
            self.table = alias
            self.ast_edge(block, self.expr(s["value"]), "value", 0)
            self.table = outer
            return node
        node = self.add(P.STMT, None, num, loc=loc, type=kind.lower())
        self.begin(s, node)
        return node

    def begin(self, s, node):
        self.stmt_of[id(s)] = node
        self.cur_stmt = node

    def parenthesized(self, e):
        span = self.pos.get(id(e))
        return span is not None and self.text[span[0]:span[0] + 1] in "(["

    def expr_stmt(self, value, s):
        if isinstance(value, dict) and value.get("type") == "Str" and not self.fstring(value):
            node = self.literal(value)
            self.begin(s, node)
            return node
        # the statement's cfg node is the expression's top node: the first node the walk adds
        self.claim = id(s)
        return self.expr(value)

    def if_stmt(self, s, loc, num):
        span = self.pos.get(id(s))
        elif_ = span is not None and self.text.startswith("elif", span[0])
        node = self.add(M.SEL, None, num, loc=loc, type="if", is_elif=elif_)
        self.begin(s, node)
        self.ast_edge(node, self.expr(s["test"]), "cond", 0)
        test = s["test"]
        typing_only = isinstance(test, dict) and _callee_spelling(test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")
        self.type_checking += typing_only
        self.block(s.get("body"), node, "then", 0)
        self.type_checking -= typing_only
        orelse = s.get("orelse") or []
        if orelse:
            self.block(orelse, node, "else", 0)
        return node

    def try_stmt(self, s, loc, num):
        node = self.add(M.SEL, None, num, loc=loc, type="try")
        self.begin(s, node)
        self.block(s.get("body"), node, "body", 0)
        for k, handler in enumerate(s.get("handlers") or ()):
            hloc = self.loc(handler) or loc
            self.loc_stack.append(hloc)
            hnode = self.add(M.SEL, None, self.numbered(self.table), loc=hloc, type="except",
                             star=bool(handler.get("star")), name=handler.get("name"))
            self.stmt_of[id(handler)] = hnode
            self.cur_stmt = hnode
            if handler.get("error"):            # a placeholder for a broken `except` line (parser._recover)
                self.nodes[hnode]["parse_error"] = handler["error"]
                self.nodes[hnode]["error_source"] = handler.get("error_source", "")
            self.ast_edge(node, hnode, "handler", k)
            if handler.get("exc_type") is not None:
                self.ast_edge(hnode, self.expr(handler["exc_type"]), "cond", 0)
            if handler.get("name"):
                use = self.name_node(handler["name"], handler, "write", hloc)
                self.ast_edge(hnode, use, "target", 0)
            self.block(handler.get("body"), hnode, "body", 0)
            self.loc_stack.pop()
        if s.get("orelse"):
            first = s["orelse"][0]
            eloc = self.loc(first) or loc
            enode = self.add(M.SEL, None, self.numbered(self.table), loc=eloc, type="else")
            self.stmt_of[("else", id(s))] = enode
            self.ast_edge(node, enode, "else", 0)
            self.block(s["orelse"], enode, "body", 0)
        if s.get("finalbody"):
            first = s["finalbody"][0]
            floc = self.loc(first) or loc
            fnode = self.add(M.SEL, None, self.numbered(self.table), loc=floc, type="finally")
            self.stmt_of[("finally", id(s))] = fnode
            self.ast_edge(node, fnode, "finally", 0)
            self.block(s["finalbody"], fnode, "body", 0)
        return node

    def match_stmt(self, s, loc, num):
        node = self.add(M.SEL, None, num, loc=loc, type="match")
        self.begin(s, node)
        self.ast_edge(node, self.expr(s["subject"]), "subject", 0)
        for k, case in enumerate(s.get("cases") or ()):
            cloc = self.loc(case) or loc
            self.loc_stack.append(cloc)
            cnode = self.add(M.SEL, None, self.numbered(self.table), loc=cloc, type="case",
                             irrefutable=case.get("guard") is None and _irrefutable(case["pattern"]))
            self.stmt_of[id(case)] = cnode
            self.cur_stmt = cnode
            self.ast_edge(node, cnode, "case", k)
            self.ast_edge(cnode, self.pattern(case["pattern"]), "pattern", 0)
            if case.get("guard") is not None:
                self.ast_edge(cnode, self.expr(case["guard"]), "guard", 0)
            self.block(case.get("body"), cnode, "body", 0)
            self.loc_stack.pop()
        return node

    def import_stmt(self, s, kind, loc, num):
        node = self._import_stmt(s, kind, loc, num)
        if self.type_checking:
            self.nodes[node]["type_checking"] = True
        return node

    def _import_stmt(self, s, kind, loc, num):
        names = [(alias["name"], alias["alias"]) for alias in s.get("names") or ()]
        if kind == "Import":
            node = self.add(P.IMPORT, None, num, loc=loc, module=None, names=names, level=0)
            self.begin(s, node)
            for alias in s.get("names") or ():
                bound = (alias["alias"] or alias["name"]).split(".")[0]
                self.bind_name(bound, node, "import", info=("import", alias["name"], alias["alias"]))
        else:
            raw = s.get("module") or ""
            level = len(raw) - len(raw.lstrip("."))
            module = raw[level:]
            node = self.add(P.IMPORT, None, num, loc=loc, module=module, names=names, level=level)
            self.begin(s, node)
            for alias in s.get("names") or ():
                if alias["name"] == "*":
                    self.star_import = True
                    continue
                self.bind_name(alias["alias"] or alias["name"], node, "import",
                               info=("from", raw, alias["name"]))
        self.imports_seen.append((node, s, kind))
        return node


    # -- definitions ---------------------------------------------------------------------------
    def bind_name(self, name, site, kind, info=None, decorated=False, table=None):
        """Record a binding of source name ``name`` in the current table (resolved later)."""
        table = table or self.table
        mangled = mangle(self.private_of(table), name)
        self.pending_binds.append((table, mangled, site, kind, info, decorated, self.cur_stmt))


    @staticmethod
    def private_of(table):
        return table.private

    def function(self, s, loc):
        outer = self.table
        table = self.st.tables[id(s)]
        decorators = s.get("decorators") or []
        name = s["name"]
        node_id = self.ids.scoped(self.file, table.qualname)
        node = self.add(M.FUNC, None, node_id, loc=loc, name=name, qualname=table.qualname, scope_key=table.key,
                        is_async=s["type"] == "AsyncFunctionDef", is_lambda=False,
                        is_method=outer.kind == "class", is_generator=table.is_generator,
                        decorators=[self.text_of(d) for d in decorators],
                        doc=_docstring(s.get("body")), complexity=1, returns=None)
        table.graph_node = node
        self.func_tables[node] = table
        self.begin(s, node)
        for k, deco in enumerate(decorators):
            self.ast_edge(node, self.expr(deco), "decorator", k)
        params = s.get("params") or []
        table.first_param = None
        for k, param in enumerate(params):
            if param.get("default") is not None:
                self.ast_edge(node, self.expr(param["default"]), "default", k)
        if s.get("type_params"):
            # PEP 695: the annotations are evaluated in the type-parameter scope
            self.table = self.type_param_block(s, node, loc)
        for k, param in enumerate(params):
            if param.get("annotation") is not None:
                self.ast_edge(node, self.expr(param["annotation"], annotation=True), "annotation", k)
        if s.get("returns") is not None:
            self.nodes[node]["returns"] = (self.loc(s["returns"]) or ("", "", "", "", ""))[4]
            self.ast_edge(node, self.expr(s["returns"], annotation=True), "returns", 0)
        self.table = outer
        self.bind_name(name, node, "def", decorated=bool(decorators))
        self.param_specs.append((table, params, node))
        # body
        self.table = table
        entry = self.add(M.ENTRY, None, f"{node_id}#entry", loc=loc)
        end = self.end_loc(s, loc)
        exit_ = self.add(M.EXIT, None, f"{node_id}#exit", loc=end)
        self.ast_edge(node, entry, "entry")
        self.ast_edge(node, exit_, "exit")
        saved_stmt = self.cur_stmt
        saved_comp = self.comp_targets
        self.comp_targets = []
        self.cur_stmt = entry
        self.block(s.get("body"), node, "body", 0)
        self.flows.append((table, s.get("body") or [], entry, exit_, None))
        self.comp_targets = saved_comp
        self.cur_stmt = saved_stmt
        self.table = outer
        return node


    def type_param_block(self, s, owner, loc):
        """The scope node of a PEP 695 type-parameter scope (and of each bound / default); returns its table."""
        table = self.st.tables[("type params", id(s))]
        node = self.add(M.BLOCK, None, self.ids.scoped(self.file, table.qualname), loc=loc, depth=0,
                        qualname=table.qualname, scope_key=table.key, scope_kind="type params")
        table.graph_node = node
        self.ast_edge(owner, node, "type_params", 0)
        outer = self.table
        self.table = table
        for k, param in enumerate(s.get("type_params") or ()):
            for which in ("bound", "default"):
                expr = param.get(which)
                if expr is None:
                    continue
                variable = self.st.tables[("type variable", id(param), which)]
                vloc = self.loc(expr) or loc
                block = self.add(M.BLOCK, None, self.ids.scoped(self.file, variable.qualname), loc=vloc, depth=0,
                                 qualname=variable.qualname, scope_key=variable.key, scope_kind="type variable",
                                 type_param=param["name"], which=which)
                variable.graph_node = block
                self.ast_edge(node, block, which, k)
                self.table = variable
                self.ast_edge(block, self.expr(expr), "value", 0)
                self.table = table
        self.table = outer
        return table

    def end_loc(self, s, loc):
        known = self.pos.get(id(s))
        if known is None:
            return loc
        line, col, end_line, end_col = self.map.span(*known)
        return (end_line, end_col, end_line, end_col, "")

    def classdef(self, s, loc):
        outer = self.table
        table = self.st.tables[id(s)]
        decorators = s.get("decorators") or []
        bases = []
        keywords = []
        for arg in s.get("bases") or ():
            if isinstance(arg, dict) and arg.get("type") in ("keyword", "DictUnpack"):
                keywords.append(arg)
            else:
                bases.append(arg)
        node_id = self.ids.scoped(self.file, table.qualname)
        node = self.add(M.TYPE, None, node_id, loc=loc, name=s["name"], qualname=table.qualname,
                        scope_key=table.key, category="class",
                        bases=[self.text_of(b) for b in bases],
                        keywords=[self.keyword_text(k) for k in keywords],
                        decorators=[self.text_of(d) for d in decorators],
                        doc=_docstring(s.get("body")))
        table.graph_node = node
        self.class_tables[node] = table
        self.begin(s, node)
        for k, deco in enumerate(decorators):
            self.ast_edge(node, self.expr(deco), "decorator", k)
        if s.get("type_params"):
            # PEP 695: the bases and keywords are evaluated in the type-parameter scope
            self.table = self.type_param_block(s, node, loc)
        for k, base in enumerate(bases):
            self.ast_edge(node, self.call_arg(base), "base", k)
        for k, keyword in enumerate(keywords):
            self.ast_edge(node, self.call_arg(keyword), "keyword", k,
                          keyword=keyword.get("arg") if keyword.get("type") == "keyword" else "**")
        self.table = outer
        self.bind_name(s["name"], node, "class", decorated=bool(decorators))
        self.table = table
        entry = self.add(M.ENTRY, None, f"{node_id}#entry", loc=loc)
        exit_ = self.add(M.EXIT, None, f"{node_id}#exit", loc=self.end_loc(s, loc))
        self.ast_edge(node, entry, "entry")
        self.ast_edge(node, exit_, "exit")
        saved_stmt = self.cur_stmt
        saved_comp = self.comp_targets
        self.comp_targets = []
        self.cur_stmt = entry
        self.block(s.get("body"), node, "body", 0)
        self.flows.append((table, s.get("body") or [], entry, exit_, None))
        self.comp_targets = saved_comp
        self.cur_stmt = saved_stmt
        self.table = outer
        return node

    def text_of(self, e):
        loc = self.loc(e)
        if loc is None:
            return ""
        known = self.pos[id(e)]
        return self.text[known[0]:known[1]]

    def keyword_text(self, k):
        if k.get("type") == "DictUnpack":
            return "**" + self.text_of(k["value"])
        return f"{k['arg']}={self.text_of(k['value'])}"

    # -- expressions -------------------------------------------------------------------------------
    def call_arg(self, arg):
        kind = arg.get("type") if isinstance(arg, dict) else None
        if kind == "keyword":
            return self.expr(arg["value"])
        if kind == "DictUnpack":
            node = self.add(M.OPE, arg, self.numbered(self.table), type="Starred", name="**")
            self.ast_edge(node, self.expr(arg["value"]), "operand", 0)
            return node
        return self.expr(arg)

    def expr(self, e, access="read", annotation=False):
        if not isinstance(e, dict):
            loc = self.here()
            return self.add(M.NUM, None, self.numbered(self.table), loc=loc, raw=repr(e), value=None)
        loc = self.loc(e)
        if loc is None:
            self.fallbacks += 1
            loc = self.here()
        self.loc_stack.append(loc)
        try:
            return self._expr(e, e.get("type"), access, loc)
        finally:
            self.loc_stack.pop()

    def _expr(self, e, kind, access, loc):
        table = self.table
        num = self.numbered(table)
        if kind == "Name":
            return self.name_node(e["id"], e, access, loc)
        if kind == "Num":
            return self.add(M.NUM, None, num, loc=loc, raw=e["value"], value=_literal(e["value"]))
        if kind == "Constant":
            raw = "..." if e["value"] == "..." else repr(e["value"])
            return self.add(M.NUM, None, num, loc=loc, raw=raw,
                            value=None if e["value"] == "..." else e["value"])
        if kind == "Str":
            fields = self.fstring(e)
            if not fields:
                return self.literal(e, loc)
            node = self.add(M.OPE, None, num, loc=loc, type="FString", name="f-string")
            for k, field in enumerate(fields):
                self.ast_edge(node, self.expr(field), "item", k)
            return node
        if kind == "Attribute":
            node = self.add(M.OPE, None, num, loc=loc, type="Attribute", name=e["attr"], access=access)
            partial = access in ("write", "del", "readwrite")
            base = self.expr(e["value"], "read")
            if partial:
                self.mark_partial(base)
            self.ast_edge(node, base, "base", 0)
            self.attribute_var(e, node, access)
            return node
        if kind == "Subscript":
            node = self.add(M.OPE, None, num, loc=loc, type="Subscript", name="[]", access=access)
            self.implicit_sites.append((node, e["value"], {"write": "__setitem__", "del": "__delitem__"}.get(
                access, "__getitem__"), self.table, None))
            base = self.expr(e["value"], "read")
            if access in ("write", "del", "readwrite"):
                self.mark_partial(base)
            self.ast_edge(node, base, "base", 0)
            self.ast_edge(node, self.expr(e["slice"]), "index", 0)
            return node
        if kind == "Slice":
            node = self.add(M.OPE, None, num, loc=loc, type="Slice", name=":")
            for field in ("lower", "upper", "step"):
                if e.get(field) is not None:
                    self.ast_edge(node, self.expr(e[field]), field, 0)
            return node
        if kind == "Starred":
            node = self.add(M.OPE, None, num, loc=loc, type="Starred", name="*")
            self.ast_edge(node, self.expr(e["value"], access), "operand", 0)
            return node
        if kind in ("Tuple", "List", "Set"):
            node = self.add(M.OPE, None, num, loc=loc, type="Display", name=kind.lower())
            for k, elt in enumerate(e.get("elts") or ()):
                self.ast_edge(node, self.expr(elt, access if kind != "Set" else "read"), "item", k)
            return node
        if kind == "Dict":
            node = self.add(M.OPE, None, num, loc=loc, type="Display", name="dict")
            for k, (key, value) in enumerate(zip(e.get("keys") or (), e.get("values") or ())):
                if key is None:
                    star = self.add(M.OPE, value, self.numbered(table), type="Starred", name="**")
                    self.ast_edge(star, self.expr(value), "operand", 0)
                    self.ast_edge(node, star, "item", k)
                    continue
                self.ast_edge(node, self.expr(key), "item", k, part="key")
                self.ast_edge(node, self.expr(value), "value", k)
            return node
        if kind == "BinOp":
            node = self.add(M.OPE, None, num, loc=loc, type="Binary", name=e["op"])
            if e["op"] in BINARY_DUNDERS:
                self.implicit_sites.append((node, e["left"], BINARY_DUNDERS[e["op"]], self.table, None))
            self.ast_edge(node, self.expr(e["left"]), "lhs", 0)
            self.ast_edge(node, self.expr(e["right"]), "rhs", 0)
            return node
        if kind == "Compare":
            node = self.add(M.OPE, None, num, loc=loc, type="Compare", name=e["op"])
            if e["op"] in COMPARE_DUNDERS:
                self.implicit_sites.append((node, e["left"], COMPARE_DUNDERS[e["op"]], self.table, None))
            elif e["op"] in ("in", "not in"):
                self.implicit_sites.append((node, e["right"], "__contains__", self.table, None))
            self.ast_edge(node, self.expr(e["left"]), "lhs", 0)
            self.ast_edge(node, self.expr(e["right"]), "rhs", 0)
            return node
        if kind == "BoolOp":
            node = self.add(M.OPE, None, num, loc=loc, type="Bool", name=e["op"])
            self.ast_edge(node, self.expr(e["left"]), "lhs", 0)
            self.ast_edge(node, self.expr(e["right"]), "rhs", 0)
            return node
        if kind == "UnaryOp":
            node = self.add(M.OPE, None, num, loc=loc, type="Unary", name=e["op"])
            self.ast_edge(node, self.expr(e["operand"]), "operand", 0)
            return node
        if kind == "IfExp":
            node = self.add(M.OPE, None, num, loc=loc, type="Ternary", name="if-else")
            self.ast_edge(node, self.expr(e["test"]), "cond", 0)
            self.ast_edge(node, self.expr(e["body"]), "then", 0)
            self.ast_edge(node, self.expr(e["orelse"]), "else", 0)
            return node
        if kind == "NamedExpr":
            node = self.add(M.OPE, None, num, loc=loc, type="NamedExpr", name=":=")
            value = self.expr(e["value"])
            target = self.walrus_target(e["target"], loc)
            self.walrus_uses.add(target)        # binds in the middle of its statement (dfg, audit M8)
            self.ast_edge(node, target, "lhs", 0)
            self.ast_edge(node, value, "rhs", 0)
            return node
        if kind == "Await":
            node = self.add(M.JUMP, None, num, loc=loc, type="await")
            self.ast_edge(node, self.expr(e["value"]), "value", 0)
            return node
        if kind in ("Yield", "YieldFrom"):
            node = self.add(M.JUMP, None, num, loc=loc, type="yield" if kind == "Yield" else "yield from")
            if e.get("value") is not None:
                self.ast_edge(node, self.expr(e["value"]), "value", 0)
            return node
        if kind == "Call":
            return self.call(e, loc, num)
        if kind == "Lambda":
            return self.lambda_(e, loc)
        if kind in COMP_TYPES:
            return self.comprehension(e, loc, num)
        if kind in ("keyword", "DictUnpack"):
            return self.call_arg(e)
        if kind == "MatchAs":
            return self.pattern(e)
        return self.add(M.OPE, None, num, loc=loc, type=kind or "?", name=kind or "?")

    def literal(self, e, loc=None):
        raw = e.get("value") or ""
        return self.add(M.STR, None if loc else e, self.numbered(self.table), loc=loc or self.loc(e) or self.here(),
                        raw=raw[:TEXT_LIMIT], value=_literal(raw))

    def mark_partial(self, node):
        data = self.nodes[node]
        if data["kind"] == M.USE:
            data["partial"] = True

    def name_node(self, name, src, access, loc):
        table = self.table
        node = self.add(M.USE, None, self.numbered(table), loc=loc, name=name, access=access)
        mangled = mangle(table.private, name)
        frame = None
        for candidate in reversed(self.comp_targets):
            if mangled in candidate["names"]:
                frame = candidate
                break
        local = None
        if frame is not None and access == "write" and frame is self.comp_targets[-1] and frame["binding"]:
            # a comprehension's iteration variable: reaching definitions stay inside the comprehension
            frame["names"][mangled].append(node)
            local = ("target", frame)
            self.bind_name(name, node, "comprehension")
        elif frame is not None and access in ("read", "call"):
            local = ("read", frame)
        elif access in ("write", "del"):
            self.bind_name(name, node, "assign" if access == "write" else "del")
        self.pending_uses.append((node, table, mangled, access, self.cur_stmt, local))
        return node

    def walrus_target(self, target, loc):
        # := binds in the nearest enclosing function (or the module), not in the comprehension
        table = self.table
        name = target.get("id")
        node = self.add(M.USE, None, self.numbered(table), loc=self.loc(target) or loc, name=name, access="write")
        owner = table
        while owner.comp is not None:
            owner = owner.parent
        mangled = mangle(owner.private, name)
        self.pending_uses.append((node, owner if owner.kind != "class" else table, mangled, "write",
                                  self.cur_stmt, None))
        self.pending_binds.append((owner, mangled, node, "walrus", None, False, self.cur_stmt))
        return node

    def attribute_var(self, e, node, access):
        """``self.x`` inside a method: the instance attribute ``x`` of the class (role attr)."""
        base = e.get("value")
        if not isinstance(base, dict) or base.get("type") != "Name":
            return
        method = self.table
        while method.comp is not None or method.is_lambda:
            method = method.parent
        if method.kind != "function" or method.lexical_parent is None or method.lexical_parent.kind != "class":
            return
        first = _first_param(method.node)
        if first is None or base["id"] != first:
            return
        cls = method.lexical_parent
        key = (id(cls), e["attr"])
        var = self.attr_vars.get(key)
        if var is None:
            if access not in ("write",):
                self.attr_refs.append((key, node, access))
                return
            loc = self.loc(e) or self.here()
            node_id = self.ids.scoped(self.file, f"{cls.qualname}.{e['attr']}")
            var = self.add(M.VAR, None, node_id, loc=loc[:4] + (e["attr"],), name=e["attr"], role="attr",
                           scope=cls.key, binding=None, flags=None, annotation=None, param_kind=None,
                           has_default=False)
            self.attr_vars[key] = var
            self.attr_owner[var] = cls
        self.edge(node, var, M.REF, access=access)


    def call(self, e, loc, num):
        func = e["func"]
        spelling = _callee_spelling(func)
        node = self.add(M.CALL, None, num, loc=loc, callee_name="" if spelling == "<expr>" else spelling,
                        callee=spelling, resolved=None, reason="")
        if isinstance(func, dict) and func.get("type") == "Name":
            callee = self.name_node(func["id"], func, "call", self.loc(func) or loc)
        else:
            callee = self.expr(func)
        self.ast_edge(node, callee, "callee", 0)
        for k, arg in enumerate(e.get("args") or ()):
            child = self.call_arg(arg)
            if isinstance(arg, dict) and arg.get("type") == "keyword":
                self.ast_edge(node, child, "arg", k, keyword=arg["arg"])
                self.arg_funcs.append((node, arg["value"], self.table))
            else:
                self.ast_edge(node, child, "arg", k)
                self.arg_funcs.append((node, arg, self.table))
        self.calls.append((node, func, self.table, callee))
        args = [a for a in e.get("args") or () if isinstance(a, dict) and a.get("type") not in ("keyword", "Starred",
                                                                                               "DictUnpack")]
        if isinstance(func, dict) and func.get("type") == "Name" and func["id"] in BUILTIN_DUNDERS and len(args) == 1:
            self.implicit_sites.append((node, args[0], BUILTIN_DUNDERS[func["id"]], self.table, "builtin"))
        return node

    def lambda_(self, e, loc):
        outer = self.table
        table = self.st.tables[id(e)]
        node_id = self.ids.scoped(self.file, table.qualname)
        node = self.add(M.FUNC, None, node_id, loc=loc, name="<lambda>", qualname=table.qualname,
                        scope_key=table.key, is_async=False, is_lambda=True, is_method=False,
                        is_generator=False, decorators=[], doc="", complexity=1, returns=None)
        table.graph_node = node
        self.func_tables[node] = table
        params = e.get("params") or []
        for k, param in enumerate(params):
            if param.get("default") is not None:
                self.ast_edge(node, self.expr(param["default"]), "default", k)
        self.param_specs.append((table, params, node))
        self.table = table
        entry = self.add(M.ENTRY, None, f"{node_id}#entry", loc=loc)
        exit_ = self.add(M.EXIT, None, f"{node_id}#exit", loc=self.end_loc(e, loc))
        self.ast_edge(node, entry, "entry")
        self.ast_edge(node, exit_, "exit")
        saved_stmt = self.cur_stmt
        saved_comp = self.comp_targets
        self.comp_targets = []
        self.claim = ("lambda", id(e))
        body = self.expr(e["body"])
        self.ast_edge(node, body, "body", 0)
        self.flows.append((table, None, entry, exit_, body))
        self.comp_targets = saved_comp
        self.cur_stmt = saved_stmt
        self.table = outer
        return node

    def comprehension(self, e, loc, num):
        table = self.st.tables[id(e)]
        start = self.scope_start(e)
        if start is not None:
            known = self.pos[id(e)]
            loc = self.loc_of(start, known[1])
        node = self.add(M.OPE, None, num, loc=loc, type="Comprehension", name=table.comp,
                        qualname=table.qualname, scope_key=table.key)
        table.graph_node = node
        generators = e["generators"]
        # the first iterable is evaluated in the enclosing scope
        first_iter = self.expr(generators[0]["iter"])
        outer = self.table
        self.table = table
        frame = {"names": {}, "binding": True}
        targets_names = set()
        for gen in generators:
            _target_names(gen["target"], targets_names)
        for name in targets_names:
            frame["names"][mangle(table.private, name)] = []
        self.comp_targets.append(frame)
        for k, gen in enumerate(generators):
            gloc = self.loc(gen) or loc
            loop = self.add(M.LOOP, None, self.numbered(table), loc=gloc, type="comprehension")
            self.ast_edge(node, loop, "generator", k)
            frame["binding"] = True
            target = self.expr(gen["target"], "write")
            frame["binding"] = False
            self.ast_edge(loop, target, "target", 0)
            if k == 0:
                self.ast_edge(loop, first_iter, "iter", 0)
            else:
                self.ast_edge(loop, self.expr(gen["iter"]), "iter", 0)
            for j, cond in enumerate(gen.get("ifs") or ()):
                cloc = self.loc(cond) or gloc
                sel = self.add(M.SEL, None, self.numbered(table), loc=cloc, type="comp-if")
                self.ast_edge(loop, sel, "cond", j)
                self.ast_edge(sel, self.expr(cond), "cond", 0)
        if e["type"] == "DictComp":
            self.ast_edge(node, self.expr(e["key"]), "item", 0, part="key")
            self.ast_edge(node, self.expr(e["value"]), "value", 0)
        else:
            self.ast_edge(node, self.expr(e["elt"]), "item", 0)
        self.comp_targets.pop()
        self.comp_frames.append(frame)
        self.table = outer
        return node


    # -- patterns (match) -------------------------------------------------------------------------
    def pattern(self, p):
        if not isinstance(p, dict):
            return self.expr(p)
        loc = self.loc(p) or self.here()
        kind = p.get("type")
        table = self.table
        if kind == "Name":
            if p["id"] == "_":
                return self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="_")
            return self.name_node(p["id"], p, "write", loc)
        if kind == "MatchAs":
            node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="as")
            self.ast_edge(node, self.pattern(p["pattern"]), "pattern", 0)
            self.ast_edge(node, self.name_node(p["name"], p, "write", loc), "target", 0)
            return node
        if kind == "BinOp" and p.get("op") == "|":
            node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="|")
            self.ast_edge(node, self.pattern(p["left"]), "pattern", 0)
            self.ast_edge(node, self.pattern(p["right"]), "pattern", 1)
            return node
        if kind in ("List", "Tuple"):
            node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="sequence")
            for k, elt in enumerate(p.get("elts") or ()):
                if isinstance(elt, dict) and elt.get("type") == "Starred":
                    value = elt["value"]
                    star = self.add(M.OPE, None, self.numbered(table), loc=self.loc(elt) or loc, type="Pattern",
                                    name="*")
                    if value.get("type") == "Name" and value["id"] != "_":
                        self.ast_edge(star, self.name_node(value["id"], value, "write",
                                                           self.loc(value) or loc), "target", 0)
                    self.ast_edge(node, star, "pattern", k)
                else:
                    self.ast_edge(node, self.pattern(elt), "pattern", k)
            return node
        if kind == "Dict":
            node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="mapping")
            for k, (key, value) in enumerate(zip(p.get("keys") or (), p.get("values") or ())):
                if key is None:
                    rest = self.add(M.OPE, None, self.numbered(table), loc=self.loc(value) or loc, type="Pattern",
                                    name="**")
                    if isinstance(value, dict) and value.get("type") == "Name":
                        self.ast_edge(rest, self.name_node(value["id"], value, "write",
                                                           self.loc(value) or loc), "target", 0)
                    self.ast_edge(node, rest, "pattern", k)
                    continue
                self.ast_edge(node, self.expr(key), "item", k, part="key")
                self.ast_edge(node, self.pattern(value), "pattern", k)
            return node
        if kind == "Call":
            node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="class")
            self.ast_edge(node, self.expr(p["func"]), "base", 0)
            for k, arg in enumerate(p.get("args") or ()):
                if isinstance(arg, dict) and arg.get("type") == "keyword":
                    self.ast_edge(node, self.pattern(arg["value"]), "pattern", k, keyword=arg["arg"])
                else:
                    self.ast_edge(node, self.pattern(arg), "pattern", k)
            return node
        node = self.add(M.OPE, None, self.numbered(table), loc=loc, type="Pattern", name="value")
        self.ast_edge(node, self.expr(p), "value", 0)
        return node

    # -- after the walk: Vars, refs, bindings ---------------------------------------------------
    def bind_params(self):
        for table, params, func in self.param_specs:
            for k, param in enumerate(params):
                raw = param.get("name")
                if raw is None or raw == "*":
                    continue
                name, pkind = _param_name(raw)
                if pkind == "normal" and any(p.get("name", "").startswith("*") for p in params[:k]):
                    pkind = "kwonly"
                elif pkind == "normal" and param.get("posonly"):
                    pkind = "posonly"
                var = self.var_of.get((id(table), mangle(table.private, name)))
                if var is None:
                    continue
                data = self.nodes[var]
                data["param_kind"] = pkind
                data["has_default"] = param.get("default") is not None
                if param.get("annotation") is not None:
                    data["annotation"] = self.text_of(param["annotation"])
                    self.annotated[var] = param["annotation"]
                self.ast_edge(func, var, "param", k)
                self.defs[var].append(_Def("param", var, table))
                if k == 0 and pkind == "normal":
                    self.first_param_of[var] = table
                self.param_vars[func].append(var)


    def table_var(self, table, name):
        """The Var of ``name`` in ``table`` (or in the table an inlined comprehension belongs to)."""
        while table is not None:
            var = self.var_of.get((id(table), name))
            if var is not None:
                return var
            if not getattr(table, "inlined", False):
                return None
            table = table.parent
        return None

    def flush_uses(self):
        # bindings first (call resolution reads them), then the uses
        for table, mangled, site, kind, info, decorated, stmt in self.pending_binds:
            var = self.binder_for_write(table, mangled)
            if var is None:
                continue
            self.defs[var].append(_Def(kind, site, table, decorated, info))
            if kind in ("def", "class", "import") and stmt is not None:
                self.stmt_defs[stmt].append((site, var))
            if kind == "walrus":
                self.walrus_vars[site] = var
        for node, table, mangled, access, stmt, local in self.pending_uses:
            if access == "write" and node in self.walrus_vars:
                var = self.walrus_vars[node]
            elif access in ("write", "del", "readwrite", "annotate"):
                var = self.binder_for_write(table, mangled)
            else:
                var = self.binder(table, mangled)
            self.use_var[node] = var
            if var is not None:
                self.edge(node, var, M.REF, access=access)
            else:
                # a name bound nowhere (a builtin, an unbound global): the ref edge still reaches the Var
                # of the symbol table the name is in (global-implicit), as CPython's symtable has it
                own = self.table_var(table, mangled)
                if own is not None:
                    self.edge(node, own, M.REF, access=access)
            if local is not None:
                if local[0] == "read":
                    for write in local[1]["names"].get(mangled, ()):
                        self.edge(write, node, M.DFG, var=None if var is None else self.node_ids[var])
                continue
            if var is not None and stmt is not None:
                partial = self.nodes[node].get("partial", False)
                self.stmt_uses[stmt].append((node, var, access, partial))
        # Var(free) -> the cell it closes over; Var(global) -> the module Var
        for table in self.st.all:
            if table.inlined:
                continue
            for name, (scope, flags) in table.final.items():
                var = self.var_of.get((id(table), name))
                if var is None:
                    continue
                if scope == FREE:
                    target = self.binder(table, name)
                    if target is not None and target != var:
                        self.edge(var, target, M.REF, access="closure")
                elif scope in (GLOBAL_EXPLICIT, GLOBAL_IMPLICIT) and table.kind != "module":
                    target = self.binder(self.st.top, name) if name in self.st.top.final else None
                    if target is not None and target != var:
                        self.edge(var, target, M.REF, access="global")
        for key, node, access in self.attr_refs:
            var = self.attr_vars.get(key)
            if var is not None:
                self.edge(node, var, M.REF, access=access)


    def binder_for_write(self, table, name):
        scope = self.scope_of(table, name)
        if scope in (LOCAL, CELL):
            return self.table_var(table, name)
        if scope == FREE:
            return self.binder(table, name)
        top = self.st.top
        return self.var_of.get((id(top), name))

    # -- call resolution (§4.2) -------------------------------------------------------------------
    def unresolved_node(self, what, name, reason, loc, per_call=None):
        if per_call is not None:
            node = self.add(M.UNRESOLVED, None, self.ids.numbered(self.file, per_call), loc=loc, name=name,
                            what=what, reason=reason)
            return node
        key = (what, name)
        node = self.unresolved.get(key)
        if node is None:
            node = self.add(M.UNRESOLVED, None, f"{self.file}::?{what}:{name}", loc=loc, name=name, what=what,
                            reason=reason)
            self.unresolved[key] = node
        return node

    def site_defs(self, var):
        return self.defs.get(var, [])

    def resolve_calls(self):
        self.class_of_table = {table: node for node, table in self.class_tables.items()}
        self.class_bases = {}
        for type_node, table in self.class_tables.items():
            self.class_bases[type_node] = self.base_classes(type_node, table)
        self.subclasses = defaultdict(set)
        for type_node, bases in self.class_bases.items():
            for base in bases:
                if base is not None:
                    self.subclasses[base].add(type_node)
        for call, func, table, callee in self.calls:
            self.resolve_call(call, func, table, callee)
        self.implicit_calls()
        for call, arg, table in self.arg_funcs:
            target = None
            if isinstance(arg, dict) and arg.get("type") == "Name":
                var = self.binder(table, mangle(table.private, arg["id"]))
                defs = self.site_defs(var) if var is not None else []
                if len(defs) == 1 and defs[0].kind == "def":
                    target = defs[0].node
            elif isinstance(arg, dict) and arg.get("type") == "Lambda":
                lam = self.st.tables.get(id(arg))
                target = lam.graph_node if lam is not None else None
            if target is not None:
                self.edge(call, target, M.CALL_LAYER, certainty=M.CANDIDATE, via="argument")

    def base_classes(self, type_node, table):
        """Type nodes of the bases written as names bound once to a class in this module (None if not)."""
        bases = []
        s = table.node
        outer = table.parent
        for arg in s.get("bases") or ():
            if not isinstance(arg, dict) or arg.get("type") in ("keyword", "DictUnpack"):
                continue
            if arg.get("type") == "Name":
                var = self.binder(outer, mangle(outer.private, arg["id"]))
                defs = self.site_defs(var) if var is not None else []
                if len(defs) == 1 and defs[0].kind == "class":
                    bases.append(defs[0].node)
                    continue
            bases.append(None)
        return bases

    def class_members(self, type_node, name):
        """Defs of ``name`` in the body of a class: (found, [Func nodes], other bindings)."""
        table = self.class_tables[type_node]
        var = self.var_of.get((id(table), mangle(table.node["name"], name)))
        if var is None:
            return False, [], False
        sites = [d for d in self.site_defs(var) if d.table is table]
        if not sites:
            return False, [], False
        funcs = [d.node for d in sites if d.kind == "def"]
        return True, funcs, len(funcs) != len(sites)

    def mro_lookup(self, type_node, name, seen=None):
        """First class in the (depth-first) MRO that binds ``name``: (funcs, complete, other)."""
        seen = seen if seen is not None else set()
        if type_node in seen:
            return [], True, False
        seen.add(type_node)
        found, funcs, other = self.class_members(type_node, name)
        if found:
            return funcs, True, other
        complete = True
        for base in self.class_bases.get(type_node, ()):
            if base is None:
                complete = False
                continue
            funcs, sub_complete, other = self.mro_lookup(base, name, seen)
            if funcs or other:
                return funcs, complete and sub_complete, other
            complete = complete and sub_complete
        return [], complete, False

    def overrides(self, type_node, name, seen=None):
        out = []
        seen = seen if seen is not None else set()
        for sub in self.subclasses.get(type_node, ()):
            if sub in seen:
                continue
            seen.add(sub)
            found, funcs, _ = self.class_members(sub, name)
            out.extend(funcs)
            out.extend(self.overrides(sub, name, seen))
        return out

    def set_call(self, call, resolved, reason=""):
        data = self.nodes[call]
        data["resolved"] = resolved
        data["reason"] = reason

    def call_unresolved(self, call, what, name, reason, per_call=True):
        data = self.nodes[call]
        loc = (data["line"], data["col"], data["end_line"], data["end_col"], data["text"])
        owner = self.ids  # noqa: F841
        if per_call:
            node = self.unresolved_node(what, name, reason, loc, per_call=f"?{what}")
        else:
            node = self.unresolved_node(what, name, reason, loc)
        self.edge(call, node, M.CALL_LAYER, certainty=M.UNRESOLVED_CALL, via=None)

    def resolve_call(self, call, func, table, callee):
        kind = func.get("type") if isinstance(func, dict) else None
        spelling = self.nodes[call]["callee"]
        if kind == "Name":
            self.resolve_name_call(call, func["id"], table, spelling)
            return
        if kind == "Attribute":
            if self.resolve_attribute_call(call, func, table, spelling):
                return
            self.set_call(call, P.R_DYNAMIC, P.REASON_RECEIVER)
            self.call_unresolved(call, P.WHAT_CALLEE, spelling, P.REASON_RECEIVER)
            return
        self.set_call(call, P.R_DYNAMIC, P.REASON_EXPRESSION)
        self.call_unresolved(call, P.WHAT_CALLEE, spelling, P.REASON_EXPRESSION)

    def dynamic_reason(self, var, name):
        """Why a module-level name may be rebound at run time (py_dynamic), or None."""
        dynamic = getattr(self, "dynamic", None)
        if not dynamic or var is None or self.nodes[var].get("scope") != "<module>#1":
            return None
        return dynamic["names"].get(name) or dynamic["all"]

    def resolve_name_call(self, call, name, table, spelling):
        mangled = mangle(table.private, name)
        var = self.binder(table, mangled)
        defs = self.site_defs(var) if var is not None else []
        if not defs:
            if name in BUILTIN_NAMES:
                self.set_call(call, P.R_BUILTIN)
                return
            if self.star_import:
                self.set_call(call, P.R_IMPORTED, P.REASON_STAR_IMPORT)
                self.call_unresolved(call, P.WHAT_CALLEE, name, P.REASON_STAR_IMPORT, per_call=False)
                return
            reason = P.REASON_GLOBAL_UNBOUND if var is not None else P.REASON_UNBOUND
            self.set_call(call, P.R_UNKNOWN, reason)
            self.call_unresolved(call, P.WHAT_CALLEE, name, reason, per_call=False)
            return
        funcs = [d for d in defs if d.kind == "def"]
        classes = [d for d in defs if d.kind == "class"]
        imports = [d for d in defs if d.kind == "import"]
        dynamic = self.dynamic_reason(var, mangled)
        if dynamic and len(defs) == 1 and len(funcs) + len(classes) == 1:
            reason = f"{P.REASON_DYNAMIC_NAMESPACE}: {dynamic}"
            self.set_call(call, P.R_CANDIDATE, reason)
            d = defs[0]
            self.edge(call, d.node, M.CALL_LAYER, certainty=M.CANDIDATE, via=None)
            if d.kind == "class":
                self.constructor_edges(call, d.node)
            elif d.decorated:
                for wrapper in self.decorator_wrappers(d.node):
                    self.edge(call, wrapper, M.CALL_LAYER, certainty=M.CANDIDATE, via="decorator")
            return
        if len(defs) == len(funcs) + len(classes):
            if len(defs) == 1 and funcs and not funcs[0].decorated:
                self.set_call(call, P.R_DIRECT)
                self.edge(call, funcs[0].node, M.CALL_LAYER, certainty=M.CERTAIN, via=None)
                return
            if len(defs) == 1 and classes and not classes[0].decorated:
                doubt, _ = self.class_call_doubt(classes[0].node)
                self.set_call(call, P.R_CLASS if not doubt else P.R_CANDIDATE, doubt or "")
                self.edge(call, classes[0].node, M.CALL_LAYER, certainty=M.CERTAIN if not doubt else M.CANDIDATE,
                          via=None)
                self.constructor_edges(call, classes[0].node)
                return
            reason = P.REASON_DECORATED if len(defs) == 1 else P.REASON_REBOUND
            self.set_call(call, P.R_CANDIDATE, reason)
            for d in defs:
                self.edge(call, d.node, M.CALL_LAYER, certainty=M.CANDIDATE, via=None)
                if d.kind == "class":
                    self.constructor_edges(call, d.node)
                elif d.decorated:
                    for wrapper in self.decorator_wrappers(d.node):
                        self.edge(call, wrapper, M.CALL_LAYER, certainty=M.CANDIDATE, via="decorator")
            return
        if imports and len(imports) == len(defs):
            self.set_call(call, P.R_IMPORTED, P.REASON_NOT_IN_MODULE)
            self.nodes[call]["origin"] = _origin(imports, [])
            self.call_unresolved(call, P.WHAT_CALLEE, self.imported_name(imports, spelling),
                                 P.REASON_NOT_IN_MODULE, per_call=False)
            return
        reason = P.REASON_PARAMETER if any(d.kind == "param" for d in defs) else P.REASON_VARIABLE
        self.set_call(call, P.R_DYNAMIC, reason)
        for d in defs:
            if d.kind in ("def", "class"):
                self.edge(call, d.node, M.CALL_LAYER, certainty=M.CANDIDATE, via=None)
        self.call_unresolved(call, P.WHAT_CALLEE, spelling, reason)

    def decorator_wrappers(self, func):
        """Defs a decorator of ``func`` (a def of this module) returns in its place: ``return wrapper``."""
        table = self.func_tables.get(func)
        if table is None:
            return []
        out = []
        for deco in table.node.get("decorators") or ():
            target = self.decorator_target(deco, table.lexical_parent)
            if target is None or self.nodes[target]["kind"] != M.FUNC:
                continue
            found = self.returned_defs(target)
            if isinstance(deco, dict) and deco.get("type") == "Call":   # a decorator factory
                found = [inner for outer in found for inner in self.returned_defs(outer)]
            out.extend(found)
        return list(dict.fromkeys(out))

    def returned_defs(self, func):
        """Defs a def returns by name (``return wrapper``), looked up in the def's own scope."""
        table = self.func_tables.get(func)
        if table is None or table.is_lambda:
            return []
        out = []
        stack = list(table.node.get("body") or ())
        while stack:
            stmt = stack.pop()
            if not isinstance(stmt, dict):
                continue
            kind = stmt.get("type")
            if kind in FUNC_TYPES or kind == "ClassDef":
                continue
            if kind == "Return":
                value = stmt.get("value")
                if isinstance(value, dict) and value.get("type") == "Name":
                    var = self.binder(table, mangle(table.private, value["id"]))
                    out.extend(d.node for d in self.site_defs(var) if d.kind == "def")
                continue
            for field in ("body", "orelse", "finalbody"):
                stack.extend(stmt.get(field) or ())
            for handler in stmt.get("handlers") or ():
                stack.extend(handler.get("body") or ())
            for case in stmt.get("cases") or ():
                stack.extend(case.get("body") or ())
        return out

    def imported_name(self, imports, spelling):
        """``mod.f`` spelled with the module the name was imported from."""
        site = self.nodes[imports[0].node]
        head, _, rest = spelling.partition(".")
        for alias_name, alias in site.get("names") or ():
            bound = (alias or alias_name).split(".")[0] if site.get("module") is None else (alias or alias_name)
            if bound != head:
                continue
            if site.get("module") is None:
                origin = alias_name if alias else head
            else:
                origin = "." * site.get("level", 0) + (site["module"] + "." if site["module"] else "") + alias_name
            return origin + ("." + rest if rest else "")
        return spelling

    def implicit_calls(self):
        """Special methods Python calls without a call in the source (``len(x)`` → ``__len__``, ``a + b`` →
        ``__add__``, ``with``, ``for``, ``x[i]``): a candidate edge (``via="implicit"``) to the method when
        the receiver's class is a class of this module (``C(...)``, a name bound once to ``C(...)``, an
        annotation).  Unknown receivers get no edge."""
        for node, expr, dunder, table, kind in self.implicit_sites:
            if kind == "builtin" and self.nodes[node].get("resolved") != P.R_BUILTIN:
                continue                       # the name is not the builtin here
            found = self.receiver_class(expr, table)
            if found is None or found[1][0] not in ("local", "local-dynamic"):
                continue
            funcs, _, _ = self.mro_lookup(found[1][1], dunder)
            for func in funcs:
                self.edge(node, func, M.CALL_LAYER, certainty=M.CANDIDATE, via="implicit")

    def constructor_edges(self, call, type_node):
        for special in ("__init__", "__new__"):
            funcs, _, _ = self.mro_lookup(type_node, special)
            for func in funcs:
                self.edge(call, func, M.CALL_LAYER, certainty=M.CANDIDATE, via=special)
        for func in self.class_call_doubt(type_node)[1]:
            self.edge(call, func, M.CALL_LAYER, certainty=M.CANDIDATE, via="metaclass")

    def class_call_doubt(self, type_node, seen=None):
        """(reason, [metaclass __call__ defs of this module]): why ``C(...)`` may run something other than
        the class's own construction (a metaclass with ``__call__``, a base outside the module whose
        metaclass is unknown), or (None, []) when the class and its bases are this module's or builtin
        types (metaclass ``type``)."""
        cache = self.__dict__.setdefault("_doubt_cache", {})
        if type_node in cache:
            return cache[type_node]
        seen = (seen or set()) | {type_node}
        cache[type_node] = (None, [])          # cycle guard
        data = self.nodes[type_node]
        reasons, calls = [], []
        table = self.class_tables.get(type_node)
        for arg in (table.node.get("bases") or ()) if table is not None else ():
            if isinstance(arg, dict) and arg.get("type") == "keyword" and arg.get("arg") == "metaclass":
                text = _callee_spelling(arg.get("value"))
                reasons.append(f"メタクラス {text} の __call__ がありうる")
                if text and "." not in text and text != "<expr>":
                    var = self.binder(table.parent, mangle(table.parent.private, text))
                    defs = self.site_defs(var) if var is not None else []
                    if len(defs) == 1 and defs[0].kind == "class":
                        funcs, _, _ = self.mro_lookup(defs[0].node, "__call__")
                        calls.extend(funcs)
        texts = data.get("bases") or []
        for index, base in enumerate(self.class_bases.get(type_node, ())):
            if base is not None:
                if base not in seen:
                    sub_reason, sub_calls = self.class_call_doubt(base, seen)
                    if sub_reason:
                        reasons.append(sub_reason)
                    calls.extend(sub_calls)
                continue
            text = texts[index] if index < len(texts) else "?"
            name = text.split("[", 1)[0].strip()
            if not _builtin_type(name) or (table is not None and self.binder(table.parent, name) is not None
                                           and self.site_defs(self.binder(table.parent, name))):
                reasons.append(f"基底クラス {text} がモジュール外 (メタクラスの __call__ がありうる)")
        result = ("; ".join(dict.fromkeys(reasons))[:200] or None, list(dict.fromkeys(calls)))
        cache[type_node] = result
        return result

    def c3(self, type_node, seen=None):
        """(C3 linearization over this module's classes, complete?) — complete is False when a base is
        not a class of this module or the hierarchy is inconsistent."""
        cache = self.__dict__.setdefault("_c3_cache", {})
        if type_node in cache:
            return cache[type_node]
        cache[type_node] = ([type_node], False)          # cycle guard
        bases = self.class_bases.get(type_node, ())
        complete = all(b is not None for b in bases)
        sequences = []
        for base in bases:
            if base is not None:
                seq, ok = self.c3(base)
                complete = complete and ok
                sequences.append(list(seq))
        sequences.append([b for b in bases if b is not None])
        result = [type_node]
        while True:
            sequences = [q for q in sequences if q]
            if not sequences:
                break
            for q in sequences:
                head = q[0]
                if not any(head in r[1:] for r in sequences):
                    break
            else:
                complete = False
                head = sequences[0][0]
            result.append(head)
            sequences = [q[1:] if q[0] == head else q for q in sequences]
        cache[type_node] = (result, complete)
        return cache[type_node]

    def super_targets(self, type_node, attr):
        """Defs ``super().attr`` in a method of ``type_node`` may reach: for the class and every subclass
        of it in this module, the first class after ``type_node`` in that class's MRO that binds ``attr``
        (python-property-graph-spec §14.2, M9).  complete is False when an MRO is not known."""
        family = [type_node]
        stack = [type_node]
        while stack:
            for sub in self.subclasses.get(stack.pop(), ()):
                if sub not in family:
                    family.append(sub)
                    stack.append(sub)
        targets, complete = [], True
        for cls in family:
            seq, ok = self.c3(cls)
            complete = complete and ok
            if type_node not in seq:
                continue
            for after in seq[seq.index(type_node) + 1:]:
                found, funcs, other = self.class_members(after, attr)
                if found:
                    targets.extend(funcs)
                    complete = complete and not other
                    break
            else:
                pass                                   # object / an unknown base defines it
        return list(dict.fromkeys(targets)), complete

    def custom_new(self, type_node):
        """A ``__new__`` of this module in the class's MRO (it may return an object of another class)."""
        funcs, _, _ = self.mro_lookup(type_node, "__new__")
        return bool(funcs)

    def resolve_attribute_call(self, call, func, table, spelling):
        base = func.get("value")
        attr = func["attr"]
        # super().m()
        if isinstance(base, dict) and base.get("type") == "Call" and isinstance(base.get("func"), dict) and \
                base["func"].get("type") == "Name" and base["func"]["id"] == "super":
            cls = self.enclosing_class(table)
            if cls is None:
                return False
            type_node = self.class_of_table.get(cls)
            self.super_of[call] = (type_node, attr)            # the project widens it (py_project)
            targets, complete = self.super_targets(type_node, attr)
            if targets:
                reason = P.REASON_SUPER_MRO if complete else f"{P.REASON_SUPER_MRO}; {P.REASON_BASE_UNKNOWN}"
                self.set_call(call, P.R_METHOD, reason)
                for target in dict.fromkeys(targets):
                    self.edge(call, target, M.CALL_LAYER, certainty=M.CANDIDATE, via="super")
                return True
            reason = P.REASON_NO_METHOD if complete else P.REASON_BASE_UNKNOWN
            self.set_call(call, P.R_DYNAMIC, reason)
            self.call_unresolved(call, P.WHAT_CALLEE, spelling, reason)
            return True
        root = base
        while isinstance(root, dict) and root.get("type") == "Attribute":
            root = root.get("value")
        if isinstance(root, dict) and root.get("type") == "Name" and root is not base:
            # mod.sub.f(): only an imported module is followed through a longer chain
            var = self.binder(table, mangle(table.private, root["id"]))
            defs = self.site_defs(var) if var is not None else []
            if defs and all(d.kind == "import" for d in defs):
                self.set_call(call, P.R_IMPORTED, P.REASON_NOT_IN_MODULE)
                self.nodes[call]["origin"] = _origin(defs, spelling.split(".")[1:])
                self.call_unresolved(call, P.WHAT_CALLEE, self.imported_name(defs, spelling),
                                     P.REASON_NOT_IN_MODULE, per_call=False)
                return True
            return False
        if isinstance(base, dict) and base.get("type") == "Call":
            return self.receiver_call(call, func, table, spelling)      # C(...).m()
        if not isinstance(base, dict) or base.get("type") != "Name":
            return False
        name = base["id"]
        mangled = mangle(table.private, name)
        var = self.binder(table, mangled)
        defs = self.site_defs(var) if var is not None else []
        # self.m() / cls.m()
        method = self.method_of_param(var)
        if method is not None and all(d.kind == "param" for d in defs):
            type_node = self.class_of_table.get(method.lexical_parent)
            attr_name = attr
            self.receiver_of[call] = (type_node, attr, "self")
            funcs, complete, other = self.mro_lookup(type_node, attr_name)
            targets = list(funcs) + self.overrides(type_node, attr_name)
            if targets:
                self.set_call(call, P.R_METHOD, "" if complete else P.REASON_BASE_UNKNOWN)
                for target in dict.fromkeys(targets):
                    self.edge(call, target, M.CALL_LAYER, certainty=M.CANDIDATE, via=name)
                return True
            reason = P.REASON_NO_METHOD if complete else P.REASON_BASE_UNKNOWN
            if other:
                reason = P.REASON_CLASS_ATTR
            self.set_call(call, P.R_DYNAMIC, reason)
            self.call_unresolved(call, P.WHAT_CALLEE, spelling, reason)
            return True
        if defs and len(defs) == 1 and defs[0].kind == "class" and not defs[0].decorated:
            funcs, complete, other = self.mro_lookup(defs[0].node, attr)
            if funcs and not other:
                self.set_call(call, P.R_METHOD, "" if complete else P.REASON_BASE_UNKNOWN)
                for target in funcs:
                    self.edge(call, target, M.CALL_LAYER, certainty=M.CANDIDATE, via=name)
                return True
            reason = P.REASON_CLASS_ATTR if other else (P.REASON_NO_METHOD if complete else P.REASON_BASE_UNKNOWN)
            self.set_call(call, P.R_DYNAMIC, reason)
            self.call_unresolved(call, P.WHAT_CALLEE, spelling, reason)
            return True
        if defs and all(d.kind == "import" for d in defs):
            self.set_call(call, P.R_IMPORTED, P.REASON_NOT_IN_MODULE)
            self.nodes[call]["origin"] = _origin(defs, [attr])
            self.call_unresolved(call, P.WHAT_CALLEE, self.imported_name(defs, spelling), P.REASON_NOT_IN_MODULE,
                                 per_call=False)
            return True
        return self.receiver_call(call, func, table, spelling)

    # -- methods of a receiver whose class is known (x: C, x = C(), C(...).m()) ------------------------
    def receiver_class(self, base, table):
        """(how, class) for the receiver expression of ``x.m()``: how = "new" (``C(...)`` itself or the only
        binding ``x = C(...)``) or "annotated" (``x: C``); class = ("local", Type node) or ("import", defs, attrs).
        None when the class is not known."""
        if isinstance(base, dict) and base.get("type") == "Call":
            found = self.class_of_expr(base.get("func"), table)
            return ("new", found) if found is not None else None
        if not isinstance(base, dict) or base.get("type") != "Name":
            return None
        var = self.binder(table, mangle(table.private, base["id"]))
        if var is None:
            return None
        defs = self.site_defs(var)
        if len(defs) != 1:
            return None
        site = defs[0]
        annotation = self.annotated.get(site.node if site.kind != "param" else var)
        if site.kind == "assign":
            value = self.assigned_value.get(site.node)
            if isinstance(value, dict) and value.get("type") == "Call":
                found = self.class_of_expr(value.get("func"), site.table)
                if found is not None:
                    return ("new", found)
        if annotation is not None and site.kind in ("param", "assign"):
            found = self.class_of_expr(annotation, site.table)
            if found is not None:
                return ("annotated", found)
        return None

    def class_of_expr(self, expr, table):
        """A class named by ``C`` / ``mod.C`` (an expression): ("local", Type) or ("import", defs, attrs)."""
        if not isinstance(expr, dict):
            return None
        attrs = []
        root = expr
        while isinstance(root, dict) and root.get("type") == "Attribute":
            attrs.insert(0, root["attr"])
            root = root.get("value")
        if not isinstance(root, dict) or root.get("type") != "Name":
            return None
        var = self.binder(table, mangle(table.private, root["id"]))
        defs = self.site_defs(var) if var is not None else []
        if not defs:
            return None
        if not attrs and len(defs) == 1 and defs[0].kind == "class" and not defs[0].decorated:
            if self.dynamic_reason(var, mangle(table.private, root["id"])):
                return ("local-dynamic", defs[0].node)      # the class name may be rebound: never direct
            return ("local", defs[0].node)
        if all(d.kind == "import" for d in defs):
            return ("import", defs, attrs)
        return None

    def receiver_call(self, call, func, table, spelling):
        found = self.receiver_class(func.get("value"), table)
        if found is None:
            return False
        how, cls = found
        attr = func["attr"]
        if cls[0] == "import":
            # the project resolves the class and its methods (py_project)
            self.nodes[call]["receiver_origin"] = dict(_origin(cls[1], cls[2]), method=attr, how=how)
            return False
        type_node = cls[1]
        self.receiver_of[call] = (type_node, attr, how)
        funcs, complete, other = self.mro_lookup(type_node, attr)
        overrides = self.overrides(type_node, attr)
        if not funcs or other:
            return False
        if how == "new" and cls[0] == "local" and complete and not overrides and len(funcs) == 1 and \
                not self.class_call_doubt(type_node)[0] and not self.custom_new(type_node):
            self.set_call(call, P.R_METHOD, "")
            self.edge(call, funcs[0], M.CALL_LAYER, certainty=M.CERTAIN, via="receiver")
            return True
        self.set_call(call, P.R_METHOD, "" if complete else P.REASON_BASE_UNKNOWN)
        for target in dict.fromkeys(list(funcs) + overrides):
            self.edge(call, target, M.CALL_LAYER, certainty=M.CANDIDATE, via="receiver")
        return True

    def enclosing_class(self, table):
        method = table
        while method is not None and (method.comp is not None or method.is_lambda):
            method = method.parent
        while method is not None and method.kind == "function" and (method.lexical_parent is not None
                                                                     and method.lexical_parent.kind != "class"):
            method = method.lexical_parent
        if method is None or method.kind != "function" or method.lexical_parent is None:
            return None
        return method.lexical_parent if method.lexical_parent.kind == "class" else None

    def method_of_param(self, var):
        """The def whose first parameter is ``var`` when that def is a method (not a staticmethod)."""
        table = self.first_param_of.get(var)
        if table is None or table.lexical_parent is None or table.lexical_parent.kind != "class" or table.is_lambda:
            return None
        decorators = [_callee_spelling(d) for d in table.node.get("decorators") or ()]
        if "staticmethod" in decorators:
            return None
        return table

    # -- type layer ----------------------------------------------------------------------------
    def type_layer(self):
        for type_node, bases in self.class_bases.items():
            table = self.class_tables[type_node]
            texts = self.nodes[type_node]["bases"]
            for k, base in enumerate(bases):
                if base is not None:
                    self.edge(type_node, base, M.TYPE_LAYER, relation=P.INHERITS, index=k)
                else:
                    text = texts[k] if k < len(texts) else "?"
                    data = self.nodes[type_node]
                    loc = (data["line"], data["col"], data["end_line"], data["end_col"], text)
                    target = self.unresolved_node(P.WHAT_TYPE, text, P.REASON_BASE_UNKNOWN, loc)
                    self.edge(type_node, target, M.TYPE_LAYER, relation=P.INHERITS, index=k)
            for k, deco in enumerate(table.node.get("decorators") or ()):
                target = self.decorator_target(deco, table.lexical_parent)
                if target is not None:
                    self.edge(type_node, target, M.TYPE_LAYER, relation=P.DECORATED_BY, index=k)
        for func_node, table in self.func_tables.items():
            if table.is_lambda:
                continue
            outer = table.parent
            for k, deco in enumerate(table.node.get("decorators") or ()):
                target = self.decorator_target(deco, outer)
                if target is not None:
                    self.edge(func_node, target, M.TYPE_LAYER, relation=P.DECORATED_BY, index=k)
            if table.node.get("returns") is not None:
                target = self.annotation_target(table.node["returns"], outer)
                if target is not None:
                    self.edge(func_node, target, M.TYPE_LAYER, relation=M.RETURNS)
            for var, param in zip(self.param_vars.get(func_node, ()), [
                    p for p in table.node.get("params") or () if p.get("name") not in (None, "*")]):
                if param.get("annotation") is not None:
                    target = self.annotation_target(param["annotation"], outer)
                    if target is not None:
                        self.edge(var, target, M.TYPE_LAYER, relation=P.ANNOTATION)

    def named_def(self, e, table):
        if not isinstance(e, dict) or e.get("type") != "Name":
            return None
        var = self.binder(table, mangle(table.private, e["id"]))
        defs = self.site_defs(var) if var is not None else []
        if len(defs) == 1 and defs[0].kind in ("def", "class"):
            return defs[0].node
        return None

    def decorator_target(self, deco, table):
        if isinstance(deco, dict) and deco.get("type") == "Call":
            return self.named_def(deco.get("func"), table)
        return self.named_def(deco, table)

    def annotation_target(self, e, table):
        target = self.named_def(e, table)
        if target is not None and self.nodes[target]["kind"] == M.TYPE:
            return target
        return None

    # -- include layer ---------------------------------------------------------------------------
    def include_layer(self):
        for node, s, kind in self.imports_seen:
            data = self.nodes[node]
            loc = (data["line"], data["col"], data["end_line"], data["end_col"], data["text"])
            if kind == "Import":
                for name, alias in data["names"]:
                    target = self.unresolved_node(P.WHAT_MODULE, name, P.REASON_NOT_IN_MODULE, loc)
                    self.edge(self.file_node, target, M.INCLUDE, line=data["line"], names=[(name, alias)])
            else:
                spelled = "." * data["level"] + data["module"]
                target = self.unresolved_node(P.WHAT_MODULE, spelled, P.REASON_NOT_IN_MODULE, loc)
                self.edge(self.file_node, target, M.INCLUDE, line=data["line"], names=list(data["names"]))

    def copy_node(self, node, label):
        """A cfg-only copy of a statement node (a finally body laid again for one kind of exit)."""
        data = dict(self.nodes[node])
        for key in ("scope_key", "qualname"):
            data.pop(key, None)
        data["copy_of"] = self.node_ids[node]
        data["copy_reason"] = label
        index = len(self.nodes)
        self.nodes.append(data)
        self.node_ids.append(self.ids.scoped(self.file, f"{self.node_ids[node].split('::', 1)[1]}@{label}"))
        self.copy_of[index] = node
        return index

    # -- complexity --------------------------------------------------------------------------------
    def complexities(self):
        children = defaultdict(list)
        for u, v, attrs in self.edges:
            if attrs["layer"] == M.AST:
                children[u].append((v, attrs["role"]))
        for func in self.func_tables:
            count = 1
            stack = [child for child, role in children[func] if role == "body"]
            while stack:
                node = stack.pop()
                data = self.nodes[node]
                kind = data["kind"]
                if kind in (M.FUNC, M.TYPE):
                    outer_roles = ("default", "decorator", "annotation", "returns", "base", "keyword")
                    stack.extend(child for child, role in children[node] if role in outer_roles)
                    continue
                if (kind == M.SEL and data["type"] in ("if", "comp-if", "except", "case")) or \
                        (kind == M.LOOP) or (kind == M.OPE and data["type"] in ("Bool", "Ternary")) or \
                        (kind == P.STMT and data["type"] == "assert"):
                    count += 1
                stack.extend(child for child, _ in children[node])
            self.nodes[func]["complexity"] = count

    # -- graph -------------------------------------------------------------------------------------
    def graph(self):
        g = nx.MultiDiGraph()
        g.graph["language"] = "python"
        g.graph["schema"] = P.PY_GRAPH_SCHEMA_VERSION
        g.graph["file"] = self.file
        g.graph["parse_errors"] = list(self.parse_errors)
        g.graph["fallbacks"] = self.fallbacks
        if self.parsed.errors:
            line, col, message = self.parsed.errors[0]
            g.graph["first_error"] = (line, col + 1)
            g.graph["parse_errors"] = list(self.parse_errors) + [
                ("syntax", line, col + 1, message) for line, col, message in self.parsed.errors]
        g.graph["future_annotations"] = self.future_annotations
        if len(set(self.node_ids)) != len(self.node_ids):
            duplicates = [k for k, n in Counter(self.node_ids).items() if n > 1]
            raise ValueError(f"{self.file}: duplicate node ids {duplicates[:5]}")
        node_ids = self.node_ids
        for var, defs in self.defs.items():
            bindings = []
            for d in defs:
                item = {"kind": d.kind}
                if d.kind in ("def", "class"):
                    item["target"] = node_ids[d.node]
                    item["decorated"] = d.decorated
                elif d.kind == "import" and d.info is not None:
                    item["import"] = list(d.info)
                    if self.nodes[d.node].get("type_checking"):
                        item["type_checking"] = True
                bindings.append(item)
            self.nodes[var]["bindings"] = bindings
        self.nodes[self.file_node]["all_names"] = self.all_names
        if self.dynamic["reasons"]:
            # python-property-graph-spec §14.7: what may rebind module names behind the static bindings
            self.nodes[self.file_node]["dynamic_namespace"] = list(self.dynamic["reasons"])
            self.nodes[self.file_node]["dynamic_names"] = (["*"] if self.dynamic["all"] else []) + sorted(
                self.dynamic["names"])
        for func, table in self.func_tables.items():
            if not table.is_lambda:
                returned = self.returned_defs(func)
                if returned:
                    self.nodes[func]["returned_defs"] = [node_ids[r] for r in returned]
        for call, (type_node, method) in self.super_of.items():
            if type_node is not None:
                self.nodes[call]["super_of"] = {"class": node_ids[type_node], "method": method}
        for call, (type_node, method, how) in self.receiver_of.items():
            if type_node is not None:
                self.nodes[call]["receiver"] = {"class": node_ids[type_node], "method": method, "how": how}
        for index, data in enumerate(self.nodes):
            g.add_node(self.node_ids[index], **data)
        for u, v, attrs in self.edges:
            g.add_edge(self.node_ids[u], self.node_ids[v], **attrs)
        return g


# =============================================================================================
# cfg and reaching definitions
# =============================================================================================
class _Flow:
    """cfg of one scope (spec §4.3, §12.7).

    ``finally`` / ``with`` are *frames*: a ``return`` / ``break`` / ``continue`` / exception inside
    them is recorded and, when the frame closes, routed through it.  A ``with`` has an exit node
    (``With(part=exit)``, ``__exit__``) for the normal way out and a cfg-only copy of it
    (``copy_of``, ``copy_reason`` = return / break / continue / raise) per other way out.  A ``finally`` body is laid once for
    the normal path and once more per kind of exit that crosses it, as cfg-only copies of its
    statement nodes (``copy_of`` = the original; no ast edges), so that each path leaves the
    ``finally`` towards its own destination.
    """

    def __init__(self, builder, table, entry, exit_):
        self.b = builder
        self.table = table
        self.entry = entry
        self.exit = exit_
        self.order = []
        self.seen = set()
        self.preds = defaultdict(list)
        self.exc_preds = defaultdict(list)   # target -> sources of its exceptional edges (an exception
        #                                      leaves a statement before its binding: dfg, audit M8)
        self.loops = []          # [head, break list, number of frames open at the loop]
        self.exc = []            # exception targets: ("handlers", first except node) / ("frame", frame)
        self.frames = []         # open finally / with frames
        self.copies = None       # original node -> copy while a finally body is laid again

    def visit(self, node):
        if node not in self.seen:
            self.seen.add(node)
            self.order.append(node)

    def link(self, preds, node):
        self.visit(node)
        for source, branch in preds:
            self.b.edges.append((source, node, {"layer": M.CFG, "branch": branch}))
            self.preds[node].append(source)

    def node_of(self, key):
        node = self.b.stmt_of.get(key)
        if node is None or self.copies is None:
            return node
        found = self.copies.get(node)
        if found is None:
            found = self.b.copy_node(node, self.copy_label)
            self.copies[node] = found
        return found

    def place(self, node, preds):
        self.link(preds, node)
        if self.exc:
            kind, target = self.exc[-1]
            if kind == "handlers":
                self.link_exc(node, target, P.EXCEPT)
                self.exc_preds[target].append(node)
            else:
                target["pending"]["raise"].append((node, P.FINALLY if target["kind"] == "finally" else P.RAISE))

    def link_exc(self, node, target, branch):
        self.visit(target)
        self.b.edges.append((node, target, {"layer": M.CFG, "branch": branch}))
        self.preds[target].append(node)

    def run(self, body, lam):
        self.visit(self.entry)
        if lam is not None:
            self.link([(self.entry, M.FLOW)], lam)
            self.link([(lam, M.RETURN)], self.exit)
        else:
            out = self.items(body, [(self.entry, M.FLOW)])
            self.link(out, self.exit)
        self.dataflow()

    def items(self, body, preds):
        for stmt in body or ():
            preds = self.stmt(stmt, preds)
        return preds

    # -- leaving a block -----------------------------------------------------------------------
    def leave(self, node, kind):
        """``node`` leaves by ``kind`` (return / break / continue / raise): through the open frames."""
        frames = self.frames
        if kind in ("break", "continue"):
            if not self.loops:
                return
            loop = self.loops[-1]
            frames = self.frames[loop[2]:]
            if not frames:
                if kind == "break":
                    loop[1].append((node, M.BREAK))
                else:
                    self.link_exc(node, loop[0], M.CONTINUE)
                return
        if kind == "raise":
            self.raise_to(node, P.RAISE)
            return
        if frames:
            frames[-1]["pending"][kind].append((node, kind))
            return
        self.link_exc(node, self.exit, M.RETURN)

    def raise_to(self, node, branch):
        if self.exc:
            kind, target = self.exc[-1]
            if kind == "handlers":
                self.link_exc(node, target, branch)
            else:
                target["pending"]["raise"].append((node, branch))
        else:
            self.link_exc(node, self.exit, branch)

    def open_frame(self, kind, node):
        frame = {"kind": kind, "node": node, "pending": defaultdict(list)}
        self.frames.append(frame)
        self.exc.append(("frame", frame))
        return frame

    def close_frame(self, frame):
        self.exc.pop()
        self.frames.pop()

    # -- statements ----------------------------------------------------------------------------------
    def stmt(self, s, preds):
        if not isinstance(s, dict):
            return preds
        kind = s.get("type")
        node = self.node_of(id(s))
        if node is None:
            return preds
        if kind == "If":
            self.place(node, preds)
            then = self.items(s.get("body"), [(node, M.TRUE)])
            orelse = s.get("orelse") or []
            other = self.items(orelse, [(node, M.FALSE)]) if orelse else [(node, M.FALSE)]
            return then + other
        if kind == "While" or kind in ("For", "AsyncFor"):
            self.place(node, preds)
            frame = [node, [], len(self.frames)]
            self.loops.append(frame)
            out = self.items(s.get("body"), [(node, M.TRUE)])
            self.link([(p, M.LOOP_BACK if br == M.FLOW else br) for p, br in out], node)
            self.loops.pop()
            orelse = s.get("orelse") or []
            if orelse:
                done = self.items(orelse, [(node, P.ELSE)])
            else:
                done = [(node, M.FALSE)]
            return done + frame[1]
        if kind in ("Break", "Continue"):
            self.place(node, preds)
            self.leave(node, kind.lower())
            return []
        if kind == "Return":
            self.place(node, preds)
            self.leave(node, "return")
            return []
        if kind == "Raise":
            self.place(node, preds)
            self.raise_to(node, P.RAISE)
            return []
        if kind == "Try":
            return self.try_stmt(s, node, preds)
        if kind in ("With", "AsyncWith"):
            self.place(node, preds)
            exit_node = self.node_of(("with-exit", id(s)))
            frame = self.open_frame("with", exit_node)
            out = self.items(s.get("body"), [(node, M.FLOW)])
            self.close_frame(frame)
            # __exit__ runs on every way out of the body
            self.link(out, exit_node)
            for pending in ("return", "break", "continue", "raise"):
                sources = frame["pending"].get(pending)
                if not sources:
                    continue
                # one __exit__ per way out, so that a return does not seem to reach the code after the
                # with (audit L15): cfg-only copies of the exit node, like the copies of a finally body
                original = self.b.copy_of.get(exit_node, exit_node)
                way_out = self.b.copy_node(original, pending)
                for source, branch in sources:
                    self.link_exc(source, way_out, branch)
                    if pending == "raise":
                        self.exc_preds[way_out].append(source)
                self.leave(way_out, pending)
            # (an __exit__ that suppresses the exception is not modelled: the exception's way out leaves
            # the with; the audit's property "a return in a with does not reach the code after it")
            return [(exit_node, M.FLOW)]
        if kind == "Match":
            self.place(node, preds)
            out = []
            irrefutable = False
            previous = None
            for case in s.get("cases") or ():
                cnode = self.node_of(id(case))
                self.link([(node, M.CASE)], cnode)
                if previous is not None:
                    # the previous case's pattern (or guard) failed: CPython tries this one next (flow
                    # runtime check, audit follow-up); the subject -> case edges stay
                    self.link([(previous, M.FALSE)], cnode)
                out += self.items(case.get("body"), [(cnode, M.TRUE)])
                if self.b.nodes[cnode].get("irrefutable"):
                    irrefutable = True
                    previous = None
                    break
                previous = cnode
            if not irrefutable:
                out.append((node, M.FALSE))
                if previous is not None:
                    out.append((previous, M.FALSE))
            return out
        self.place(node, preds)
        return [(node, M.FLOW)]

    def try_stmt(self, s, node, preds):
        self.place(node, preds)
        handlers = s.get("handlers") or []
        fin_node = self.node_of(("finally", id(s)))
        frame = self.open_frame("finally", fin_node) if fin_node is not None else None
        hnodes = [self.node_of(id(h)) for h in handlers]
        if hnodes:
            self.exc.append(("handlers", hnodes[0]))
        out = self.items(s.get("body"), [(node, M.FLOW)])
        if hnodes:
            self.exc.pop()
        else_node = self.node_of(("else", id(s)))
        if else_node is not None:
            self.link([(p, P.ELSE if br == M.FLOW else br) for p, br in out], else_node)
            out = self.items(s.get("orelse"), [(else_node, M.FLOW)])
        for k, (handler, hnode) in enumerate(zip(handlers, hnodes)):
            self.visit(hnode)
            out += self.items(handler.get("body"), [(hnode, M.TRUE)])
            if handler.get("exc_type") is not None:
                if k + 1 < len(hnodes):
                    self.link_exc(hnode, hnodes[k + 1], M.FALSE)
                else:
                    self.raise_to(hnode, P.RAISE)
        if frame is None:
            return out
        self.close_frame(frame)
        # the normal path through the finally body
        self.link([(p, P.FINALLY if br == M.FLOW else br) for p, br in out], fin_node)
        out = list(self.items(s.get("finalbody"), [(fin_node, M.FLOW)]))
        # one more copy of the finally body per kind of exit that crosses it
        for pending in ("return", "break", "continue", "raise"):
            sources = frame["pending"].get(pending)
            if not sources:
                continue
            saved_copies, saved_label = self.copies, getattr(self, "copy_label", None)
            self.copies = {}
            self.copy_label = pending
            copy_fin = self.node_of(("finally", id(s)))
            for source, branch in sources:
                self.link_exc(source, copy_fin, branch)
                if pending == "raise":
                    self.exc_preds[copy_fin].append(source)
            ends = self.items(s.get("finalbody"), [(copy_fin, M.FLOW)])
            self.copies, self.copy_label = saved_copies, saved_label
            for end, _ in ends:
                self.leave(end, pending)
        return out

    # -- reaching definitions --------------------------------------------------------------------
    def dataflow(self):
        b = self.b
        nodes = b.nodes
        defs = []
        gen = {}
        kill = {}
        masks = defaultdict(int)
        uses_at = {}
        params = b.param_vars.get(self.table.graph_node, []) if self.table.kind != "module" else []
        mid_binding = set()          # statements with a `:=`: an exception may leave after that binding
        for node in self.order:
            sites = []
            if node == self.entry:
                sites = [(var, var, True) for var in params]
            original = b.copy_of.get(node, node)
            for site, var in b.stmt_defs.get(original, ()):
                sites.append((site, var, True))
            reads = []
            for use, var, access, partial in b.stmt_uses.get(original, ()):
                if access in ("write", "del", "readwrite"):
                    sites.append((use, var, True))
                if partial:
                    sites.append((use, var, False))
                if access in ("read", "call", "readwrite") or partial:
                    reads.append((use, var))
            if reads:
                uses_at[node] = reads
            gen_bits = 0
            kill_vars = set()
            last_full = {}
            for position, (site, var, full) in enumerate(sites):
                if full:
                    last_full[var] = position
            for position, (site, var, full) in enumerate(sites):
                defs.append((site, var))
                bit = len(defs) - 1
                masks[var] |= 1 << bit
                if var in last_full and position < last_full[var]:
                    continue
                gen_bits |= 1 << bit
                if full:
                    kill_vars.add(var)
            gen[node] = gen_bits
            kill[node] = kill_vars
            if any(site in b.walrus_uses for site, _, _ in sites):
                mid_binding.add(node)
        if not defs:
            return
        kill_mask = {node: _sum_masks(masks, vars_) for node, vars_ in kill.items()}
        incoming = {node: 0 for node in self.order}
        outgoing = {node: gen.get(node, 0) for node in self.order}
        preds = self.preds
        # an exceptional edge leaves its statement before the statement's binding: it carries the
        # definitions reaching the statement (and those of a `:=` inside it), not the statement's own
        exceptional = {node: Counter(sources) for node, sources in self.exc_preds.items()}
        changed = True
        while changed:
            changed = False
            for node in self.order:
                value = 0
                exc = exceptional.get(node)
                if exc is None:
                    for pred in preds.get(node, ()):
                        value |= outgoing.get(pred, 0)
                else:
                    left = Counter(exc)
                    for pred in preds.get(node, ()):
                        if left.get(pred):
                            left[pred] -= 1
                            value |= incoming.get(pred, 0)
                            if pred in mid_binding:
                                value |= outgoing.get(pred, 0)
                        else:
                            value |= outgoing.get(pred, 0)
                if value != incoming[node]:
                    changed = True          # exceptional edges read `incoming` of their source
                incoming[node] = value
                out = gen.get(node, 0) | (value & ~kill_mask.get(node, 0))
                if out != outgoing[node]:
                    outgoing[node] = out
                    changed = True
        edges = b.edges
        node_ids = b.node_ids
        for node, reads in uses_at.items():
            reaching = incoming[node]
            original = b.copy_of.get(node, node)
            if nodes[original].get("kind") == M.SEL and nodes[original].get("type") == "case":
                reaching = outgoing[node]     # the guard runs after the pattern bound its captures
            if not reaching:
                continue
            for use, var in reads:
                bits = reaching & masks[var]
                while bits:
                    low = bits & -bits
                    bit = low.bit_length() - 1
                    bits ^= low
                    edges.append((defs[bit][0], use, {"layer": M.DFG, "var": node_ids[var]}))


def _origin(defs, attrs):
    """Where an imported name comes from: the import statements binding it, then the attribute path."""
    return {"imports": [list(d.info) for d in defs if d.info is not None], "attrs": list(attrs)}


def _string_list(value):
    """The strings of a literal list / tuple (``__all__``), or None."""
    if not isinstance(value, dict) or value.get("type") not in ("List", "Tuple"):
        return None
    out = []
    for elt in value.get("elts") or ():
        if not isinstance(elt, dict) or elt.get("type") != "Str" or not isinstance(elt.get("s"), str) or elt.get("bytes"):
            return None
        out.append(elt["s"])
    return out


def _sum_masks(masks, variables):
    total = 0
    for var in variables:
        total |= masks.get(var, 0)
    return total


# =============================================================================================
# helpers
# =============================================================================================
def _has_f_prefix(raw):
    for prefix, _q, _a, _b in _string_parts(raw, 0, len(raw)):
        if "f" in prefix.lower():
            return True
    return False


def _closing_bracket(text, start, limit):
    """Index of the bracket closing ``text[start]`` (None if ``text[start]`` is not an opening one)."""
    if start >= len(text) or text[start] not in "([{":
        return None
    depth = 0
    i = start
    while i < limit:
        c = text[i]
        if c in "'\"":
            i = _skip_quoted(text, i, limit)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _has_error(tree):
    stack = [tree]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if item.get("type") == "ErrorNode":
                return True
            stack.extend(item.values())
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return False


BUILTIN_DUNDERS = {"len": "__len__", "repr": "__repr__", "str": "__str__", "iter": "__iter__", "next": "__next__",
                   "bool": "__bool__", "hash": "__hash__", "abs": "__abs__", "format": "__format__", "int": "__int__",
                   "float": "__float__", "reversed": "__reversed__", "bytes": "__bytes__", "round": "__round__",
                   "complex": "__complex__", "dir": "__dir__", "aiter": "__aiter__", "anext": "__anext__"}
BINARY_DUNDERS = {"+": "__add__", "-": "__sub__", "*": "__mul__", "@": "__matmul__", "/": "__truediv__",
                  "//": "__floordiv__", "%": "__mod__", "**": "__pow__", "<<": "__lshift__", ">>": "__rshift__",
                  "&": "__and__", "|": "__or__", "^": "__xor__"}
COMPARE_DUNDERS = {"==": "__eq__", "!=": "__ne__", "<": "__lt__", "<=": "__le__", ">": "__gt__", ">=": "__ge__"}


def _builtin_type(name):
    """A builtins class whose metaclass is ``type`` (``Exception``, ``dict``, ``object`` …)."""
    value = getattr(_builtins, name, None)
    return isinstance(value, type) and type(value) is type


def _callee_spelling(func):
    parts = []
    node = func
    while isinstance(node, dict) and node.get("type") == "Attribute":
        parts.append(node["attr"])
        node = node.get("value")
    if isinstance(node, dict) and node.get("type") == "Name":
        parts.append(node["id"])
        return ".".join(reversed(parts))
    return "<expr>"


def _first_param(node):
    for param in node.get("params") or ():
        raw = param.get("name")
        if raw and not raw.startswith("*"):
            return raw
        return None
    return None


def _target_names(target, out):
    if not isinstance(target, dict):
        return
    kind = target.get("type")
    if kind == "Name":
        out.add(target["id"])
    elif kind in ("Tuple", "List"):
        for elt in target.get("elts") or ():
            _target_names(elt, out)
    elif kind == "Starred":
        _target_names(target.get("value"), out)


def _irrefutable(p):
    if not isinstance(p, dict):
        return False
    kind = p.get("type")
    if kind == "Name":
        return True
    if kind == "MatchAs":
        return _irrefutable(p.get("pattern")) if p.get("pattern") is not None else True
    if kind == "BinOp" and p.get("op") == "|":
        return _irrefutable(p["left"]) or _irrefutable(p["right"])
    return False


def _literal(raw):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _pyast.literal_eval(raw)
    except Exception:  # noqa: BLE001 - not a literal CPython can evaluate: no value
        return None


def _docstring(body):
    if not body:
        return ""
    first = body[0]
    if not isinstance(first, dict) or first.get("type") != "Expr":
        return ""
    value = first.get("value")
    if not isinstance(value, dict) or value.get("type") != "Str":
        return ""
    text = _literal(value.get("value") or "")
    if not isinstance(text, str):
        return ""
    for line in text.strip().splitlines():
        if line.strip():
            return line.strip()
    return ""


def read_python_source(path):
    """Text of a Python file decoded with CPython's rules (PEP 263 / BOM: languages/python/source.py)."""
    from orionparser.languages.python.source import read_source
    return read_source(path)[0]


def module_name(path, root):
    try:
        rel = Path(path).resolve().relative_to(Path(root).resolve())
    except ValueError:
        return None
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or None


def build_py_graph(path_or_source, root=None, module=None, path=None):
    """One Python module → ``nx.MultiDiGraph`` (spec §3, §4).

    ``path_or_source`` is a path (``Path`` or an existing file name) or the source text
    (then ``path`` names it).  ``root`` makes IDs and ``file`` relative; ``module`` is the
    dotted module name (derived from ``root`` when omitted).
    """
    if isinstance(path_or_source, Path) or (isinstance(path_or_source, str) and "\n" not in path_or_source
                                             and len(path_or_source) < 1024 and os.path.isfile(path_or_source)):
        file_path = Path(path_or_source)
        from orionparser.languages.python.source import read_source
        source, _, decode_error = read_source(file_path)
    else:
        source = path_or_source
        decode_error = None
        file_path = Path(path) if path is not None else None
    if module is None and root is not None and file_path is not None:
        module = module_name(file_path, root)
    from .py_deep import call_deep, deepest_line     # trees as deep as CPython accepts (spec §14.9)
    holder = {}

    def build():
        builder = _Builder(source, file_path, root, module)
        holder["tree"] = builder.tree
        return builder.build()
    graph = call_deep(build, deep_line=lambda: deepest_line(holder.get("tree")))
    if decode_error:                    # the file's bytes do not decode as CPython reads them
        graph.graph["parse_errors"] = [("encoding", 1, 1, decode_error)] + list(graph.graph.get("parse_errors") or ())
        graph.graph.setdefault("first_error", (1, 1))
    return graph


# =============================================================================================
# validation
# =============================================================================================
_EDGE_REQUIRED = {M.AST: ("role", "index"), M.CFG: ("branch",), M.REF: ("access",), M.DFG: ("var",),
                  M.CALL_LAYER: ("certainty",), M.TYPE_LAYER: ("relation",), M.INCLUDE: ("line",)}


def validate_py_graph(g):
    """Every node has the common attributes with a file, a line ≥ 1 and a col ≥ 1; edges have known layers."""
    problems = []
    kinds = set(P.PY_NODE_KINDS)
    for node, data in g.nodes(data=True):
        missing = [name for name in P.PY_COMMON_ATTRS if name not in data]
        if missing:
            problems.append(f"{node}: missing {', '.join(missing)}")
            continue
        if data["kind"] == P.ERROR and not data.get("reason"):
            problems.append(f"{node}: an Error node without the syntax error (reason)")
        if data["kind"] not in kinds:
            problems.append(f"{node}: unknown kind {data['kind']!r}")
        if not isinstance(data["file"], str) or not data["file"]:
            problems.append(f"{node}: no file")
        if not isinstance(data["line"], int) or data["line"] < 1:
            problems.append(f"{node}: no line ({data['line']!r})")
        if not isinstance(data["col"], int) or data["col"] < 1:
            problems.append(f"{node}: no col ({data['col']!r})")
    directs = Counter(u for u, v, data in g.edges(data=True) if data.get("layer") == M.CALL_LAYER
                      and data.get("certainty") == M.CERTAIN)
    for call, count in directs.items():
        if count > 1:
            problems.append(f"{call}: {count} direct call edges (direct means one target)")
    for u, v, data in g.edges(data=True):
        layer = data.get("layer")
        if layer not in _EDGE_REQUIRED:
            problems.append(f"{u} -> {v}: unknown layer {layer!r}")
            continue
        missing = [name for name in _EDGE_REQUIRED[layer] if name not in data]
        if missing:
            problems.append(f"{u} -> {v} ({layer}): missing {', '.join(missing)}")
    return problems
