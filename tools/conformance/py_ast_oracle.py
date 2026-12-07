"""CPython's own answer for the Python property graph check (docs/specs/python-property-graph-spec.md §6).

    python tools/conformance/py_ast_oracle.py FILE [FILE ...]      # JSON per file on stdout

Reads the file with CPython's rules (PEP 263 encoding), parses it with ``ast`` and
``symtable`` and prints, per file:

  scopes   every scope (module, def, async def, lambda, class, listcomp, setcomp,
           dictcomp, genexpr) in source order with
             key        ``qualname#n`` (n counts scopes of the same qualname in source order)
             kind, qualname, line
             calls      (module / def / lambda / class only) the callee spellings of the
                        ``ast.Call`` nodes the scope evaluates, in textual preorder
             counts     the number of if / for / while / try / except / with / match / case /
                        return / raise / yield / yield from / await / assert / break /
                        continue / ternary / and-or operators / comprehensions / comprehension
                        for and if clauses, same ownership as ``calls``
             symbols    (scopes that own a symbol table) name -> "scope:flag+flag"
  imports  every import alias: line, owner scope key, module, name, asname, level
  classes  per class key: bases, keywords, decorators (``ast.unparse``)
  functions per def key: decorators (``ast.unparse``)
  features constructs the graph does not model (PEP 695 type parameters / ``type`` statements)

Ownership ("which scope evaluates it"): decorators, default values, annotations,
base classes and class keywords belong to the enclosing scope; a function / lambda /
class body to the function / lambda / class; a comprehension (all of it) to the
nearest enclosing module / def / lambda / class.

This file does not import anything from ``orionparser``: it is the independent side.
"""
from __future__ import annotations

import ast
import json
import symtable
import sys
import tokenize

SCOPE_NAMES = {1: "local", 2: "global-explicit", 3: "global-implicit", 4: "free", 5: "cell"}
FLAG_NAMES = ((0x1, "def_global"), (0x2, "def_local"), (0x4, "param"), (0x8, "nonlocal"), (0x10, "use"),
              (0x20, "def_free"), (0x40, "free_class"), (0x80, "import"), (0x100, "annot"),
              (0x200, "comp_iter"), (0x400, "type_param"), (0x800, "comp_cell"))
COUNT_KEYS = ("if", "for", "while", "try", "except", "with", "match", "case", "return", "raise", "yield",
              "yield from", "await", "assert", "break", "continue", "ternary", "boolop", "comprehension",
              "comp_for", "comp_if")
COMP_KIND = {ast.ListComp: "listcomp", ast.SetComp: "setcomp", ast.DictComp: "dictcomp",
             ast.GeneratorExp: "genexpr"}
FUNCTION_LIKE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def read_source(path):
    with tokenize.open(path) as handle:
        return handle.read()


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


def describe_symbol(sym):
    scope = SCOPE_NAMES.get(sym._Symbol__scope, str(sym._Symbol__scope))
    flags = sym._Symbol__flags
    names = [name for bit, name in FLAG_NAMES if flags & bit]
    return scope + ":" + "+".join(names)


def scope_kind(node):
    if isinstance(node, ast.Module):
        return "module"
    if isinstance(node, ast.AsyncFunctionDef):
        return "async def"
    if isinstance(node, ast.FunctionDef):
        return "def"
    if isinstance(node, ast.Lambda):
        return "lambda"
    if isinstance(node, ast.ClassDef):
        return "class"
    return COMP_KIND.get(type(node))


def scope_name(node):
    if isinstance(node, ast.Module):
        return "<module>"
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    return "<" + COMP_KIND[type(node)] + ">"


# -- symtable's visiting order (Python/symtable.c), used to pair ast scopes with tables ------------
def symtable_order(node):
    """(child, enters_block) in the order symtable.c visits them; block bodies are marked."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = node.args
        out = [(d, False) for d in args.defaults]
        out += [(d, False) for d in args.kw_defaults if d is not None]
        out += [(d, False) for d in node.decorator_list]
        for arg in args.posonlyargs + args.args:
            if arg.annotation is not None:
                out.append((arg.annotation, False))
        if args.vararg is not None and args.vararg.annotation is not None:
            out.append((args.vararg.annotation, False))
        if args.kwarg is not None and args.kwarg.annotation is not None:
            out.append((args.kwarg.annotation, False))
        for arg in args.kwonlyargs:
            if arg.annotation is not None:
                out.append((arg.annotation, False))
        if node.returns is not None:
            out.append((node.returns, False))
        out += [(s, True) for s in node.body]
        return out
    if isinstance(node, ast.Lambda):
        args = node.args
        out = [(d, False) for d in args.defaults]
        out += [(d, False) for d in args.kw_defaults if d is not None]
        return out + [(node.body, True)]
    if isinstance(node, ast.ClassDef):
        out = [(b, False) for b in node.bases]
        out += [(k.value, False) for k in node.keywords]
        out += [(d, False) for d in node.decorator_list]
        return out + [(s, True) for s in node.body]
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        gens = node.generators
        out = [(gens[0].iter, False)]
        inner = [gens[0].target] + list(gens[0].ifs)
        for gen in gens[1:]:
            inner += [gen.target, gen.iter] + list(gen.ifs)
        if isinstance(node, ast.DictComp):
            inner += [node.value, node.key]
        else:
            inner.append(node.elt)
        return out + [(x, True) for x in inner]
    return [(child, False) for child in ast.iter_child_nodes(node)]


def is_scope(node):
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp,
                             ast.SetComp, ast.DictComp, ast.GeneratorExp))


def table_children(node):
    """Scopes whose symbol tables are direct children of ``node``'s table, in symtable order.

    List / set / dict comprehensions are inlined (PEP 709): they have no table and
    their own child scopes take their place.
    """
    found = []

    def visit(child):
        if is_scope(child):
            if isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                # the first iterable is visited in the enclosing scope before the block is entered
                order = symtable_order(child)
                visit(order[0][0])
                if isinstance(child, ast.GeneratorExp):
                    found.append(child)
                else:   # inlined: its own child scopes take its place
                    for grandchild, _ in order[1:]:
                        visit(grandchild)
            else:
                # decorators, defaults, annotations, bases: visited in the enclosing table first
                for grandchild, inner in symtable_order(child):
                    if not inner:
                        visit(grandchild)
                found.append(child)
            return
        for grandchild, _ in symtable_order(child):
            visit(grandchild)

    for child, inner in symtable_order(node):
        if inner or isinstance(node, ast.Module):
            visit(child)
    return found


def pair_tables(node, table, out):
    """Map id(ast scope) -> symtable table, walking both trees together."""
    out[id(node)] = table
    children = table_children(node)
    tables = table.get_children()
    if len(children) != len(tables):
        raise AssertionError(f"symtable children differ under {table.get_name()}:{table.get_lineno()}: "
                             f"{len(children)} ast scopes, {len(tables)} tables")
    for child, sub in zip(children, tables):
        expected = {"def": "function", "async def": "function", "lambda": "function", "genexpr": "function",
                    "class": "class"}[scope_kind(child)]
        name = scope_name(child)
        want = {"<lambda>": "lambda", "<genexpr>": "genexpr"}.get(name, name)
        if sub.get_type() != expected or sub.get_name() != want or sub.get_lineno() != child.lineno:
            raise AssertionError(f"symtable pairing: {sub.get_type()} {sub.get_name()}:{sub.get_lineno()} vs "
                                 f"{expected} {want}:{child.lineno}")
        pair_tables(child, sub, out)


# -- qualnames (Python/compile.c compiler_set_qualname) ---------------------------------------
def mangle(private, name):
    if private is None or not name.startswith("__") or name.endswith("__") or "." in name:
        return name
    stripped = private.lstrip("_")
    if not stripped:
        return name
    return "_" + stripped + name


class Collector:
    def __init__(self, tables):
        self.tables = tables
        self.scopes = []          # dicts in creation order
        self.imports = []
        self.classes = []         # (scope record, facts)
        self.functions = []
        self.features = set()
        self.by_id = {}

    # A scope record: qualname, the "locals" prefix its children use, private name for mangling.
    def new_scope(self, node, parent):
        kind = scope_kind(node)
        name = scope_name(node)
        if parent is None:
            qualname = "<module>"
            child_base = None
            private = None
        else:
            force_global = False
            if kind in ("def", "async def", "class"):
                table = parent["symtable"]
                if table is not None:
                    try:
                        sym = table.lookup(mangle(parent["private"], name))
                        force_global = sym._Symbol__scope == symtable.GLOBAL_EXPLICIT
                    except KeyError:
                        force_global = False
            base = None if force_global else parent["child_base"]
            qualname = name if base is None else base + "." + name
            private = parent["private"]
            if kind in ("def", "async def", "lambda"):
                child_base = qualname + ".<locals>"
            elif kind == "genexpr":
                child_base = qualname
            elif kind == "class":
                child_base = qualname
                private = node.name
            else:   # inlined comprehension: no code object, children see the enclosing scope
                child_base = parent["child_base"]
        record = {"node": node, "kind": kind, "qualname": qualname, "child_base": child_base,
                  "private": private, "line": getattr(node, "lineno", 0),
                  "col": getattr(node, "col_offset", -1), "calls": [], "counts": dict.fromkeys(COUNT_KEYS, 0),
                  "table_owner": id(node) in self.tables, "symtable": self.tables.get(id(node)),
                  "owner": None}
        if record["symtable"] is None and parent is not None:
            record["symtable"] = parent["symtable"]
        self.scopes.append(record)
        self.by_id[id(node)] = record
        return record

    def walk(self, node, scope, owner):
        """``scope``: innermost scope record (qualnames); ``owner``: who evaluates (calls / counts)."""
        if is_scope(node):
            self.enter(node, scope, owner)
            return
        self.count(node, owner)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self.record_import(node, owner)
        if isinstance(node, ast.TypeAlias):
            self.features.add("PEP 695 type 文")
        for child in ast.iter_child_nodes(node):
            self.walk(child, scope, owner)

    def enter(self, node, scope, owner):
        record = self.new_scope(node, scope)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.type_params:
            self.features.add("PEP 695 型引数")
        inner_owner = record if record["kind"] in ("def", "async def", "lambda", "class") else owner
        record["owner"] = owner
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for d in node.decorator_list:
                self.walk(d, scope, owner)
            outer = list(args.defaults) + [d for d in args.kw_defaults if d is not None]
            for arg in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
                if arg is not None and arg.annotation is not None:
                    outer.append(arg.annotation)
            if node.returns is not None:
                outer.append(node.returns)
            for expr in outer:
                self.walk(expr, scope, owner)
            for stmt in node.body:
                self.walk(stmt, record, inner_owner)
            self.functions.append((record, [ast.unparse(d) for d in node.decorator_list]))
        elif isinstance(node, ast.Lambda):
            args = node.args
            for d in list(args.defaults) + [d for d in args.kw_defaults if d is not None]:
                self.walk(d, scope, owner)
            self.walk(node.body, record, inner_owner)
        elif isinstance(node, ast.ClassDef):
            for d in node.decorator_list:
                self.walk(d, scope, owner)
            for b in node.bases:
                self.walk(b, scope, owner)
            for k in node.keywords:
                self.walk(k.value, scope, owner)
            for stmt in node.body:
                self.walk(stmt, record, inner_owner)
            self.classes.append((record, {
                "bases": [ast.unparse(b) for b in node.bases],
                "keywords": [ast.unparse(k) for k in node.keywords],
                "decorators": [ast.unparse(d) for d in node.decorator_list]}))
        else:   # comprehension: counted in the owner
            self.count(node, owner)
            gens = node.generators
            self.walk(gens[0].iter, scope, owner)
            for index, gen in enumerate(gens):
                if index:
                    self.walk(gen.iter, record, owner)
                self.walk(gen.target, record, owner)
                for cond in gen.ifs:
                    self.walk(cond, record, owner)
            if isinstance(node, ast.DictComp):
                self.walk(node.key, record, owner)
                self.walk(node.value, record, owner)
            else:
                self.walk(node.elt, record, owner)

    def count(self, node, owner):
        counts = owner["counts"]
        if isinstance(node, ast.Call):
            owner["calls"].append((node.lineno, node.col_offset, -node.end_lineno, -node.end_col_offset,
                                   callee_spelling(node.func)))
        kind = None
        if isinstance(node, ast.If):
            kind = "if"
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            kind = "for"
        elif isinstance(node, ast.While):
            kind = "while"
        elif isinstance(node, (ast.Try, ast.TryStar)):
            kind = "try"
        elif isinstance(node, ast.ExceptHandler):
            kind = "except"
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            kind = "with"
        elif isinstance(node, ast.Match):
            kind = "match"
        elif isinstance(node, ast.match_case):
            kind = "case"
        elif isinstance(node, ast.Return):
            kind = "return"
        elif isinstance(node, ast.Raise):
            kind = "raise"
        elif isinstance(node, ast.Yield):
            kind = "yield"
        elif isinstance(node, ast.YieldFrom):
            kind = "yield from"
        elif isinstance(node, ast.Await):
            kind = "await"
        elif isinstance(node, ast.Assert):
            kind = "assert"
        elif isinstance(node, ast.Break):
            kind = "break"
        elif isinstance(node, ast.Continue):
            kind = "continue"
        elif isinstance(node, ast.IfExp):
            kind = "ternary"
        elif isinstance(node, ast.BoolOp):
            counts["boolop"] += len(node.values) - 1
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            kind = "comprehension"
            counts["comp_for"] += len(node.generators)
            counts["comp_if"] += sum(len(g.ifs) for g in node.generators)
        if kind is not None:
            counts[kind] += 1

    def record_import(self, node, owner):
        if isinstance(node, ast.Import):
            for alias in node.names:
                self.imports.append({"line": node.lineno, "owner": owner, "kind": "import", "module": alias.name,
                                     "name": None, "asname": alias.asname, "level": 0})
        else:
            for alias in node.names:
                self.imports.append({"line": node.lineno, "owner": owner, "kind": "from",
                                     "module": node.module or "", "name": alias.name, "asname": alias.asname,
                                     "level": node.level})


def oracle_for_source(source, filename="<source>"):
    tree = ast.parse(source, filename=filename)
    table = symtable.symtable(source, filename, "exec")
    tables = {}
    pep695 = any(isinstance(node, ast.TypeAlias) or (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                       ast.ClassDef)) and node.type_params)
                 for node in ast.walk(tree))
    if not pep695:   # PEP 695 annotation scopes have tables of their own (not modelled; file is out of scope)
        pair_tables(tree, table, tables)
    collector = Collector(tables)
    module = collector.new_scope(tree, None)
    module["owner"] = None
    for stmt in tree.body:
        collector.walk(stmt, module, module)
    # keys: qualname#n in source order
    ordered = sorted(collector.scopes, key=lambda r: (r["line"], r["col"]) if r["kind"] != "module" else (0, -1))
    seen = {}
    for record in ordered:
        seen[record["qualname"]] = seen.get(record["qualname"], 0) + 1
        record["key"] = f"{record['qualname']}#{seen[record['qualname']]}"
    scopes = []
    for record in ordered:
        entry = {"key": record["key"], "kind": record["kind"], "qualname": record["qualname"],
                 "line": record["line"] if record["kind"] != "module" else 1}
        if record["kind"] in ("module", "def", "async def", "lambda", "class"):
            entry["calls"] = [c[4] for c in sorted(record["calls"])]
            entry["counts"] = {k: v for k, v in record["counts"].items() if v}
        own = tables.get(id(record["node"]))
        if own is not None:
            entry["symbols"] = {sym.get_name(): describe_symbol(sym) for sym in own.get_symbols()}
        scopes.append(entry)
    imports = [{"line": i["line"], "owner": i["owner"]["key"], "kind": i["kind"], "module": i["module"],
                "name": i["name"], "asname": i["asname"], "level": i["level"]} for i in collector.imports]
    return {
        "python": sys.version.split()[0],
        "scopes": scopes,
        "imports": imports,
        "classes": {record["key"]: value for record, value in collector.classes},
        "functions": {record["key"]: value for record, value in collector.functions},
        "features": sorted(collector.features),
    }


def oracle_for_file(path):
    try:
        source = read_source(path)
    except (SyntaxError, UnicodeDecodeError, LookupError) as error:
        return {"python": sys.version.split()[0], "error": f"{type(error).__name__}: {error}"}
    try:
        return oracle_for_source(source, str(path))
    except SyntaxError as error:
        return {"python": sys.version.split()[0], "error": f"SyntaxError: {error.msg} (line {error.lineno})"}
    except (ValueError, RecursionError) as error:
        return {"python": sys.version.split()[0], "error": f"{type(error).__name__}: {error}"}
    except AssertionError as error:   # the oracle could not pair ast scopes with symtable tables
        return {"python": sys.version.split()[0], "oracle_error": str(error)}


def main(argv=None):
    for path in (argv if argv is not None else sys.argv[1:]):
        print(json.dumps({"file": path, **oracle_for_file(path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
