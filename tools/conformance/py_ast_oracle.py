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


class Pseudo:
    """A PEP 695 scope that is not an ast node of its own: the type parameters of a def / class /
    type alias, the lazily evaluated bound or default of one type parameter, the value of a type alias."""

    def __init__(self, kind, name, lineno, col, node, owner=None):
        self.kind = kind          # "type params" / "type variable" / "type alias"
        self.name = name
        self.lineno = lineno
        self.col_offset = col
        self.node = node          # def / class / TypeAlias for "type params" and "type alias", the expression
        self.owner = owner        # for "type variable" the TypeVar / ParamSpec / TypeVarTuple


_PSEUDO = {}


def pseudo(kind, node, extra=None):
    key = (kind, id(node), extra)
    found = _PSEUDO.get(key)
    if found is None:
        if kind == "type params":
            found = Pseudo(kind, node.name.id if isinstance(node, ast.TypeAlias) else node.name, node.lineno,
                           node.col_offset, node)
        elif kind == "type alias":
            found = Pseudo(kind, node.name.id, node.lineno, node.col_offset, node)
        else:   # type variable: extra = the type parameter, node = its bound / default expression
            found = Pseudo(kind, extra.name, node.lineno, node.col_offset, node, extra)
        _PSEUDO[key] = found
    return found


def type_variable_scopes(params):
    out = []
    for param in params:
        bound = getattr(param, "bound", None)
        if bound is not None:
            out.append(pseudo("type variable", bound, param))
        if param.default_value is not None:
            out.append(pseudo("type variable", param.default_value, param))
    return out


def scope_kind(node):
    if isinstance(node, Pseudo):
        return node.kind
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
    if isinstance(node, Pseudo):
        if node.kind == "type params":
            return f"<generic parameters of {node.name}>"
        return node.name
    if isinstance(node, ast.Module):
        return "<module>"
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    return "<" + COMP_KIND[type(node)] + ">"


def annotations(node):
    args = node.args
    out = []
    for arg in args.posonlyargs + args.args:
        if arg.annotation is not None:
            out.append(arg.annotation)
    if args.vararg is not None and args.vararg.annotation is not None:
        out.append(args.vararg.annotation)
    if args.kwarg is not None and args.kwarg.annotation is not None:
        out.append(args.kwarg.annotation)
    for arg in args.kwonlyargs:
        if arg.annotation is not None:
            out.append(arg.annotation)
    if node.returns is not None:
        out.append(node.returns)
    return out


# -- symtable's visiting order (Python/symtable.c), used to pair ast scopes with tables ------------
def is_scope(node):
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp,
                             ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.TypeAlias))


def comp_parts(node):
    gens = node.generators
    inner = [gens[0].target] + list(gens[0].ifs)
    for gen in gens[1:]:
        inner += [gen.target, gen.iter] + list(gen.ifs)
    if isinstance(node, ast.DictComp):
        inner += [node.value, node.key]
    else:
        inner.append(node.elt)
    return gens[0].iter, inner


def inner_parts(node):
    """[(item, is_scope_itself)] visited inside ``node``'s own table, in symtable.c's order."""
    if isinstance(node, Pseudo):
        if node.kind == "type variable":
            return [(node.node, False)]
        if node.kind == "type alias":
            return [(node.node.value, False)]
        owner = node.node        # type params
        out = [(tv, True) for tv in type_variable_scopes(owner.type_params)]
        if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out += [(a, False) for a in annotations(owner)]
            out.append((owner, True))
        elif isinstance(owner, ast.ClassDef):
            out += [(b, False) for b in owner.bases] + [(k.value, False) for k in owner.keywords]
            out.append((owner, True))
        else:
            out.append((pseudo("type alias", owner), True))
        return out
    if isinstance(node, ast.Module):
        return [(s, False) for s in node.body]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [(s, False) for s in node.body]
    if isinstance(node, ast.Lambda):
        return [(node.body, False)]
    return [(x, False) for x in comp_parts(node)[1]]


def table_children(node):
    """Scopes whose symbol tables are direct children of ``node``'s table, in symtable order.

    List / set / dict comprehensions are inlined (PEP 709): they have no table and
    their own child scopes take their place.  A generic def / class / type alias is
    represented by its type-parameter scope (PEP 695).
    """
    found = []

    def visit(child):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = child.args
            for item in list(args.defaults) + [d for d in args.kw_defaults if d is not None] + \
                    list(child.decorator_list):
                visit(item)
            if child.type_params:
                found.append(pseudo("type params", child))
                return
            for item in annotations(child):
                visit(item)
            found.append(child)
            return
        if isinstance(child, ast.ClassDef):
            for item in child.decorator_list:
                visit(item)
            if child.type_params:
                found.append(pseudo("type params", child))
                return
            for item in list(child.bases) + [k.value for k in child.keywords]:
                visit(item)
            found.append(child)
            return
        if isinstance(child, ast.TypeAlias):
            found.append(pseudo("type params", child) if child.type_params else pseudo("type alias", child))
            return
        if isinstance(child, ast.Lambda):
            for item in list(child.args.defaults) + [d for d in child.args.kw_defaults if d is not None]:
                visit(item)
            found.append(child)
            return
        if isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            first, inner = comp_parts(child)
            visit(first)        # the first iterable is visited in the enclosing scope
            if isinstance(child, ast.GeneratorExp):
                found.append(child)
            else:               # inlined: its own child scopes take its place
                for item in inner:
                    visit(item)
            return
        for grandchild in ast.iter_child_nodes(child):
            visit(grandchild)

    for item, direct in inner_parts(node):
        if direct:
            found.append(item)
        else:
            visit(item)
    return found


TABLE_TYPE = {"def": "function", "async def": "function", "lambda": "function", "genexpr": "function",
              "class": "class", "type params": "type parameters", "type variable": "type variable",
              "type alias": "type alias"}


def pair_tables(node, table, out):
    """Map id(ast scope) -> symtable table, walking both trees together."""
    out[id(node)] = table
    children = table_children(node)
    tables = table.get_children()
    if len(children) != len(tables):
        raise AssertionError(f"symtable children differ under {table.get_name()}:{table.get_lineno()}: "
                             f"{len(children)} ast scopes, {len(tables)} tables")
    for child, sub in zip(children, tables):
        kind = scope_kind(child)
        expected = TABLE_TYPE[kind]
        if isinstance(child, Pseudo):
            want = child.name
        else:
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
        self.names = []           # (ast.Name, innermost scope record)
        self.by_id = {}
        # PEP 695 bounds, defaults and alias values are evaluated lazily in scopes of their own:
        # their calls / counts belong to no module / def / lambda / class
        self.sink = {"calls": [], "counts": dict.fromkeys(COUNT_KEYS, 0)}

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
            qparent = parent
            while qparent.get("transparent"):        # a type-parameter scope (compile.c skips it)
                qparent = qparent["parent"]
            if kind in ("def", "async def", "class"):
                table = qparent["symtable"]
                if table is not None:
                    try:
                        sym = table.lookup(mangle(qparent["private"], name))
                        force_global = sym._Symbol__scope == symtable.GLOBAL_EXPLICIT
                    except KeyError:
                        force_global = False
            base = None if force_global else qparent["child_base"]
            qualname = name if base is None else base + "." + name
            if kind == "type variable":
                qualname = parent["qualname"] + "." + name
            private = parent["private"]
            if kind in ("def", "async def", "lambda", "type alias", "type variable"):
                child_base = qualname + ".<locals>"
            elif kind == "genexpr":
                child_base = qualname
            elif kind == "class":
                child_base = qualname
                private = node.name
            elif kind == "type params":
                child_base = qparent["child_base"]
                if isinstance(node.node, ast.ClassDef):
                    private = node.node.name
            else:   # inlined comprehension: no code object, children see the enclosing scope
                child_base = parent["child_base"]
        record = {"node": node, "kind": kind, "qualname": qualname, "child_base": child_base,
                  "private": private, "line": getattr(node, "lineno", 0),
                  "col": getattr(node, "col_offset", -1), "calls": [], "counts": dict.fromkeys(COUNT_KEYS, 0),
                  "table_owner": id(node) in self.tables, "symtable": self.tables.get(id(node)),
                  "owner": None, "parent": parent, "transparent": kind == "type params"}
        if record["symtable"] is None and parent is not None:
            record["symtable"] = parent["symtable"]
        self.scopes.append(record)
        self.by_id[id(node)] = record
        return record

    def walk(self, node, scope, owner):
        """``scope``: innermost scope record (qualnames); ``owner``: who evaluates (calls / counts)."""
        if isinstance(node, ast.TypeAlias):
            # PEP 695: the value (and the bounds) are evaluated lazily in scopes of their own: they are
            # not counted for the statement's scope
            holder = scope
            if node.type_params:
                holder = self.type_params(node, scope)
            record = self.new_scope(pseudo("type alias", node), holder)
            record["owner"] = owner
            self.walk(node.value, record, self.sink)
            return
        if is_scope(node):
            self.enter(node, scope, owner)
            return
        if isinstance(node, ast.Name):
            self.names.append((node, scope))
        self.count(node, owner)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self.record_import(node, owner)
        for child in ast.iter_child_nodes(node):
            self.walk(child, scope, owner)

    def type_params(self, node, scope):
        record = self.new_scope(pseudo("type params", node), scope)
        for tv in type_variable_scopes(node.type_params):
            variable = self.new_scope(tv, record)
            self.walk(tv.node, variable, self.sink)
        return record

    def enter(self, node, scope, owner):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.type_params:
            holder = self.type_params(node, scope)
            record = self.new_scope(node, holder)
        else:
            holder = scope
            record = self.new_scope(node, scope)
        # annotations, defaults and bases of a generic def / class resolve in its type-parameter scope
        # (names only: calls and counts stay with the owner)
        outer_scope = holder
        inner_owner = record if record["kind"] in ("def", "async def", "lambda", "class") else owner
        record["owner"] = owner
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for d in node.decorator_list:
                self.walk(d, scope, owner)
            for d in list(args.defaults) + [d for d in args.kw_defaults if d is not None]:
                self.walk(d, scope, owner)
            outer = []
            for arg in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
                if arg is not None and arg.annotation is not None:
                    outer.append(arg.annotation)
            if node.returns is not None:
                outer.append(node.returns)
            for expr in outer:
                self.walk(expr, outer_scope, owner)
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
                self.walk(b, outer_scope, owner)
            for k in node.keywords:
                self.walk(k.value, outer_scope, owner)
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
                self.imports.append({"line": node.lineno, "col": node.col_offset, "owner": owner, "kind": "import",
                                     "module": alias.name, "name": None, "asname": alias.asname, "level": 0})
        else:
            for alias in node.names:
                self.imports.append({"line": node.lineno, "col": node.col_offset, "owner": owner, "kind": "from",
                                     "module": node.module or "", "name": alias.name, "asname": alias.asname,
                                     "level": node.level})


def oracle_for_source(source, filename="<source>"):
    tree = ast.parse(source, filename=filename)
    table = symtable.symtable(source, filename, "exec")
    tables = {}
    _PSEUDO.clear()
    pair_tables(tree, table, tables)
    stack = [table]
    while stack:
        current = stack.pop()
        for child in current.get_children():
            child._orion_parent = current
            stack.append(child)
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
    lines = source.split("\n")

    def char_col(line, byte_col):
        raw = lines[line - 1].encode("utf-8") if 0 < line <= len(lines) else b""
        return len(raw[:byte_col].decode("utf-8", errors="replace"))
    key_of_table = {}
    for record in ordered:
        if record["symtable"] is not None and (record["table_owner"] or record["kind"] == "module"):
            key_of_table.setdefault(id(record["symtable"]), record["key"])
    module_table = table

    # names a function binds in the module through `global x` (x = ..., def x, import x ...)
    bound_through_global = set()
    pending = [module_table]
    while pending:
        current = pending.pop()
        pending.extend(current.get_children())
        if current is module_table:
            continue
        for sym in current.get_symbols():
            if sym.is_declared_global():
                bound_through_global.add(sym.get_name())     # `global x`: x is the module's name

    def bound_in_module(name):
        if name in bound_through_global:
            return True
        try:
            sym = module_table.lookup(name)
        except KeyError:
            return False
        return sym.is_assigned() or sym.is_imported() or sym.is_namespace()

    def resolved_in(node, record):
        """The key of the scope whose Var binds the name, from CPython's symtable: local → this table;
        global → the module when it binds the name there, else this table (a builtin / unbound global);
        free → the enclosing function table that holds it as a cell.  "?" for a name in no table (a
        postponed annotation under ``from __future__ import annotations``): only the access is compared."""
        table_ = record["symtable"]
        name = mangle(record["private"], node.id)
        try:
            sym = table_.lookup(name)
        except (KeyError, AttributeError):
            return "?"
        here = key_of_table.get(id(table_), record["key"])
        if table_.get_type() == "module":
            return here
        if sym.is_declared_global():
            # `global x`: the name is the module's (bound there by this or another function)
            return key_of_table.get(id(module_table))
        if sym.is_global():
            return key_of_table.get(id(module_table)) if bound_in_module(node.id) else here
        if sym.is_free():
            parent = table_
            while parent is not None:
                parent = getattr(parent, "_orion_parent", None)
                if parent is None:
                    break
                if parent.get_type() == "class":
                    continue
                try:
                    psym = parent.lookup(name)
                except KeyError:
                    continue
                if (psym.is_local() or psym.is_parameter()) and not psym.is_free():
                    return key_of_table.get(id(parent), here)     # the cell's owner (nonlocal is not)
            return here
        return here
    # the run-time truth: the compiler's instruction for each Name (py_bytecode_names); symtable is not
    # used here because CPython 3.13's symtable merges inlined comprehensions into a class's table
    from py_bytecode_names import resolve_names
    try:
        by_bytecode = resolve_names(source, filename, bound_in_module)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        reason = f"compile できない: {type(error).__name__}"
        by_bytecode = lambda node, name, record: (None, reason)      # noqa: E731
    # why a Name has no instruction: an annotation the compiler does not evaluate, a target that is only
    # annotated (`x: T`), else code the compiler folded away / found unreachable
    in_annotation, annotated_only = set(), set()
    for node in ast.walk(tree):
        parts = [getattr(node, "annotation", None), getattr(node, "returns", None)]
        for part in parts:
            if part is not None:
                in_annotation.update(id(n) for n in ast.walk(part) if isinstance(n, ast.Name))
        if isinstance(node, ast.AnnAssign) and node.value is None and isinstance(node.target, ast.Name):
            annotated_only.add(id(node.target))

    # the second judge: the annotations evaluated as 3.14's __annotate__ evaluates them (lexically) = the
    # same source compiled with `from __future__ import annotations` blanked out (same lines and columns)
    unpostponed = None
    future = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "__future__"
              and any(a.name == "annotations" for a in n.names)]
    if future:
        lines_ = source.split("\n")
        for stmt in future:
            for line in range(stmt.lineno, stmt.end_lineno + 1):
                text = lines_[line - 1]
                start = stmt.col_offset if line == stmt.lineno else 0
                end = stmt.end_col_offset if line == stmt.end_lineno else len(text.encode("utf-8"))
                raw = text.encode("utf-8")
                filler = (b"pass" if line == stmt.lineno else b"") .ljust(end - start)
                lines_[line - 1] = (raw[:start] + filler + raw[end:]).decode("utf-8")
        unpostponed_source = "\n".join(lines_)
        try:
            unpostponed = resolve_names(unpostponed_source, filename, bound_in_module)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            unpostponed = None
    else:
        unpostponed_source = None
    unpostponed_names = None

    def judge(node, record):
        """(key, judge): the bytecode; else the annotations evaluated lexically; else symtable."""
        name = mangle(record["private"], node.id)
        answer = by_bytecode(node, name, record)
        if not isinstance(answer, tuple):
            return answer, "bytecode"
        if isinstance(answer, tuple) and not answer[1].startswith("バイトコードに命令が無い"):
            return answer, "bytecode"                      # an implicit cell / an ambiguous instruction
        if unpostponed is not None and id(node) in in_annotation:
            second = unpostponed(node, name, record)
            if not isinstance(second, tuple):
                return second, "annotation evaluated (bytecode without the __future__ import)"
        third = resolved_in(node, record)
        if third != "?":
            return third, "symtable"
        nonlocal unpostponed_names
        if unpostponed_source is not None:
            # a postponed annotation the compiler never evaluates (a local variable's): the whole oracle on
            # the unpostponed source (its symtable visits the annotation)
            if unpostponed_names is None:
                other = oracle_for_source(unpostponed_source, filename)
                unpostponed_names = {(n[0], n[1], n[2]): n[4] for n in other["names"] if not isinstance(n[4], tuple)}
            found = unpostponed_names.get((node.lineno, char_col(node.lineno, node.col_offset), node.id))
            if found is not None:
                return found, "symtable of the unpostponed source"
        return (None, "どの判定役も決められない"), "none"
    judged = [(node, record, *judge(node, record)) for node, record in collector.names]
    names = [(node.lineno, char_col(node.lineno, node.col_offset), node.id, type(node.ctx).__name__, key, stage)
             for node, record, key, stage in judged]
    complexity = {}
    for record in ordered:
        if record["kind"] in ("def", "async def", "lambda"):
            c = record["counts"]
            complexity[record["key"]] = 1 + sum(c[k] for k in ("if", "for", "while", "except", "case", "boolop",
                                                              "ternary", "assert", "comp_for", "comp_if"))
    ordered_imports = sorted(collector.imports, key=lambda i: (i["line"], i["col"]))
    imports = [{"line": i["line"], "owner": i["owner"]["key"], "kind": i["kind"], "module": i["module"],
                "name": i["name"], "asname": i["asname"], "level": i["level"]} for i in ordered_imports]
    return {
        "python": sys.version.split()[0],
        "scopes": scopes,
        "imports": imports,
        "classes": {record["key"]: value for record, value in collector.classes},
        "functions": {record["key"]: value for record, value in collector.functions},
        "names": names,
        "complexity": complexity,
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
