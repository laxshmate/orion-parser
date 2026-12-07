"""Does ``analyze`` on the property graph (the new default) lose anything the legacy analysis had?

For a fixed random sample of the standard library (files CPython compiles), run both engines of
``orion-parser analyze --all`` (``graph_of_file`` + ``py_legacy.analyze_graph`` = the default,
``py_legacy.analyze_legacy`` = ``--engine legacy``; the CLI calls the same functions) and judge every
difference against facts read from CPython itself (``ast`` + ``symtable``), in the legacy naming conventions
(``py_legacy`` module docstring):

* call tree: functions (FunctionDef / AsyncFunctionDef), calls (caller scope, spelling of ``Call.func``);
* data flow: per symbol table and name, the lines of the bindings and the reads (``Name.ctx``, parameters,
  def / class / import / except-as / match captures; an augmented assignment both binds and reads),
  flows (names an assignment statement reads → names it binds, same table);
* symbols: functions, classes (name, scope, line, docstring), variables (assignment targets), imports.

Every item (a name, a key, a tuple) whose old and new values differ is one of:

* 改善 (improvement): the old value is not the fact, the new one is;
* 同等 (equivalent): both equal the fact after normalisation (order, docstring indentation);
* 劣化 (regression): the old value is the fact and the new one is not, or (data flow, whose old lines are
  all 0) the old counts of definitions / usages are the fact and the new ones are not;
* 両方誤り (both wrong): neither is the fact.

Exit code 1 when there is a regression (or a both-wrong item with ``--strict``).  The facts are checked
against ``symtable`` (each name attributed to a table must be a symbol of that table).

    python tools/conformance/check_py_analyze_migration.py [--count 300] [--seed 20261208] [--files F ...]
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import random
import symtable
import sys
import sysconfig
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

CATEGORIES = ("call_tree.functions", "call_tree.calls", "data_flow.variables", "data_flow.flows",
              "symbols.functions", "symbols.classes", "symbols.variables", "symbols.imports")


# =============================================================================================
# sample
# =============================================================================================
def stdlib_files():
    lib = Path(sysconfig.get_paths()["stdlib"])
    out = []
    for path in lib.rglob("*.py"):
        parts = path.relative_to(lib).parts
        if "site-packages" in parts or "__pycache__" in parts:
            continue
        out.append(path)
    return sorted(out, key=lambda p: str(p.relative_to(lib)).replace("\\", "/"))


def accepted(path):
    """CPython reads, parses and builds the symbol table of the file."""
    try:
        data = path.read_bytes()
        tree = compile(data, str(path), "exec", ast.PyCF_ONLY_AST, dont_inherit=True)
        compile(tree, str(path), "exec", dont_inherit=True)
        import io
        import tokenize
        text = tokenize.detect_encoding(io.BytesIO(data).readline)[0]
        source = data.decode(text)
        if source.startswith("﻿"):
            source = source[1:]
        symtable.symtable(source, str(path), "exec")
        return True
    except (SyntaxError, ValueError, UnicodeDecodeError, LookupError, MemoryError, RecursionError):
        return False


def sample(count, seed):
    files = stdlib_files()
    rng = random.Random(seed)
    order = list(files)
    rng.shuffle(order)
    picked, rejected = [], []
    for path in order:
        if len(picked) >= count:
            break
        if accepted(path):
            picked.append(path)
        else:
            rejected.append(path)
    return picked, rejected, len(files)


# =============================================================================================
# facts
# =============================================================================================
class Scope:
    def __init__(self, kind, name, parent, node=None, table=None):
        self.kind, self.name, self.parent, self.node, self.table = kind, name, parent, node, table
        if kind == "module":
            self.df = "<module>"
            self.sym = "<module>"
        elif kind == "class":
            self.df = f"{parent.df}.{name}"
            self.sym = name
        else:
            self.df = name if parent.df == "<module>" else f"{parent.df}.{name}"
            self.sym = name if parent.sym == "<module>" else f"{parent.sym}.{name}"

    def caller(self):
        s = self
        while s.kind not in ("module", "def"):
            s = s.parent
        return "<module>" if s.kind == "module" else s.ct

    def class_name(self):
        s = self
        while s is not None and s.kind != "class":
            s = s.parent
        return s.name if s is not None else None


def spelling(node):
    """``analysis.call_tree._resolve_callee`` / ``analysis.symbols._extract_target_name`` on CPython's ast."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = spelling(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def mangle(name, cls):
    if cls is None or not name.startswith("__") or name.endswith("__") or "." in name:
        return name
    stripped = cls.lstrip("_")
    return f"_{stripped}{name}" if stripped else name


def docstring(node):
    return ast.get_docstring(node, clean=False)


def clean(doc):
    """A docstring compared up to the indentation and the blanks around each line (the legacy analysis kept
    the source's indentation of the second and later lines, ``ast.get_docstring`` removes it)."""
    if doc is None:
        return None
    return "\n".join(line.strip() for line in doc.strip().split("\n"))


class Facts(ast.NodeVisitor):
    def __init__(self, source, path):
        self.tree = ast.parse(source, str(path))
        self.future_annotations = any(
            isinstance(s, ast.ImportFrom) and s.module == "__future__" and any(a.name == "annotations" for a in s.names)
            for s in self.tree.body)
        self.top = symtable.symtable(source, str(path), "exec")
        self.unused_tables = defaultdict(list)
        self._index_tables(self.top)
        self.functions = []             # call-tree names
        self.calls = []                 # (caller, callee)
        self.call_lines = []            # (caller, callee, line)
        self.defs = defaultdict(list)   # key -> lines
        self.uses = defaultdict(list)
        self.flows = []
        self.sym_functions, self.sym_classes, self.sym_variables, self.sym_imports = [], [], [], []
        self.problems = []
        self.module = Scope("module", "<module>", None, self.tree, self.top)
        self.scope = self.module
        self.visit_body(self.tree.body)

    # -- symtable --------------------------------------------------------------------------
    def _index_tables(self, table):
        for child in table.get_children():
            self.unused_tables[(str(child.get_type()).rsplit(".", 1)[-1].lower(), child.get_name(),
                                child.get_lineno())].append(child)
            self._index_tables(child)

    def _table(self, kind, name, lineno):
        found = self.unused_tables.get((kind, name, lineno))
        if found:
            return found.pop(0)
        self.problems.append(f"symtable に {kind} {name}@{lineno} の表が無い")
        return None

    def _check(self, scope, name):
        if scope.table is None:
            return
        mangled = mangle(name, scope.class_name()) if scope.kind != "module" else name
        try:
            scope.table.lookup(mangled)
        except KeyError:
            self.problems.append(f"{scope.df}: symtable の表 {scope.table.get_name()} に {mangled} が無い")

    # -- bindings / reads ----------------------------------------------------------------------
    def bind(self, name, line, scope=None):
        scope = scope or self.scope
        self._check(scope, name)
        self.defs[f"{scope.df}.{name}"].append(line)

    def read(self, name, line, scope=None):
        scope = scope or self.scope
        self._check(scope, name)
        self.uses[f"{scope.df}.{name}"].append(line)

    def push(self, kind, name, node, table_name):
        table = self._table("class" if kind == "class" else "function", table_name, node.lineno)
        scope = Scope(kind, name, self.scope, node, table)
        return scope

    def within(self, scope, nodes):
        saved = self.scope
        self.scope = scope
        for n in nodes:
            if n is not None:
                self.visit(n)
        self.scope = saved

    def visit_body(self, body):
        for stmt in body:
            self.visit(stmt)

    # -- definitions ---------------------------------------------------------------------------
    def _arguments(self, args, scope):
        for a in args.posonlyargs + args.args + ([args.vararg] if args.vararg else []) + args.kwonlyargs + \
                ([args.kwarg] if args.kwarg else []):
            self.bind(a.arg, a.lineno, scope)

    def _annotations(self, args, returns):
        out = []
        if self.future_annotations:
            return out
        for a in args.posonlyargs + args.args + ([args.vararg] if args.vararg else []) + args.kwonlyargs + \
                ([args.kwarg] if args.kwarg else []):
            if a.annotation is not None:
                out.append(a.annotation)
        if returns is not None:
            out.append(returns)
        return out

    def _type_params(self, node, owner_name):
        """A PEP 695 scope for the type parameters (annotations / bases are resolved in it)."""
        if not getattr(node, "type_params", None):
            return None
        scope = Scope("typeparams", f"<generic parameters of {owner_name}>", self.scope, node, None)
        scope.table = self._table("type parameters", owner_name, node.lineno)
        for tp in node.type_params:
            self.bind(tp.name, tp.lineno, scope)
            for attr in ("bound", "default_value"):
                value = getattr(tp, attr, None)
                if value is not None:
                    inner = Scope("typevar", tp.name, scope, tp, None)
                    inner.table = self._table("type variable", tp.name, tp.lineno)
                    self.within(inner, [value])
        return scope

    def visit_FunctionDef(self, node):
        outer = self.scope
        self.within(outer, node.decorator_list)
        self.within(outer, node.args.defaults + [d for d in node.args.kw_defaults if d is not None])
        tp = self._type_params(node, node.name)
        self.within(tp or outer, self._annotations(node.args, node.returns))
        self.bind(node.name, node.lineno, outer)
        scope = self.push("def", node.name, node, node.name)
        scope.parent = outer
        scope.ct = f"{outer.name}.{node.name}" if outer.kind == "class" else node.name
        self.functions.append((scope.ct, node.lineno))
        self.sym_functions.append((node.name, outer.sym, node.lineno, clean(docstring(node))))
        self._arguments(node.args, scope)
        self.within(scope, node.body)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        outer = self.scope
        self.within(outer, node.args.defaults + [d for d in node.args.kw_defaults if d is not None])
        scope = self.push("lambda", "<lambda>", node, "lambda")
        self._arguments(node.args, scope)
        self.within(scope, [node.body])

    def visit_ClassDef(self, node):
        outer = self.scope
        self.within(outer, node.decorator_list)
        tp = self._type_params(node, node.name)
        self.within(tp or outer, node.bases + [k.value for k in node.keywords])
        self.bind(node.name, node.lineno, outer)
        self.sym_classes.append((node.name, outer.sym, node.lineno, clean(docstring(node))))
        scope = self.push("class", node.name, node, node.name)
        self.within(scope, node.body)

    def visit_TypeAlias(self, node):
        self.visit(node.name)
        tp = self._type_params(node, node.name.id)
        # the value's scope: a child of the type parameters' scope in symtable, named (like a def) through it
        inner = Scope("typealias", node.name.id, self.scope, node, None)
        inner.table = self._table("type alias", node.name.id, node.lineno)
        self.within(inner, [node.value])

    def visit_GeneratorExp(self, node):
        outer = self.scope
        self.within(outer, [node.generators[0].iter])
        scope = self.push("genexpr", "<genexpr>", node, "genexpr")
        saved = self.scope
        self.scope = scope
        for i, gen in enumerate(node.generators):
            self.visit(gen.target)
            if i:
                self.visit(gen.iter)
            for cond in gen.ifs:
                self.visit(cond)
        self.visit(node.elt)
        self.scope = saved

    # -- statements ----------------------------------------------------------------------------
    def visit_Import(self, node):
        for alias in node.names:
            self.sym_imports.append((alias.asname or alias.name, self.scope.sym, node.lineno))
            if alias.asname:
                self.bind(alias.asname, node.lineno)
            else:
                self.bind(alias.name.split(".", 1)[0], node.lineno)

    def visit_ImportFrom(self, node):
        for alias in node.names:
            self.sym_imports.append((alias.asname or alias.name, self.scope.sym, node.lineno))
            if alias.name != "*":
                self.bind(alias.asname or alias.name, node.lineno)

    def _target_names(self, target, out):
        if isinstance(target, ast.Name):
            out.append(target)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._target_names(elt, out)
        elif isinstance(target, ast.Starred):
            self._target_names(target.value, out)

    def _target_spellings(self, target, out):
        if isinstance(target, (ast.Name, ast.Attribute)):
            name = spelling(target)
            if name:
                out.append(name)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._target_spellings(elt, out)
        elif isinstance(target, ast.Starred):
            self._target_spellings(target.value, out)

    def _reads_same_table(self, value):
        """Name loads in an expression evaluated in the current table (not lambda bodies, not inside
        generator expressions except their first iterable)."""
        out = []

        def walk(n):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                out.append(n)
                return
            if isinstance(n, ast.Lambda):
                for d in n.args.defaults + [d for d in n.args.kw_defaults if d is not None]:
                    walk(d)
                return
            if isinstance(n, ast.GeneratorExp):
                walk(n.generators[0].iter)
                return
            for child in ast.iter_child_nodes(n):
                walk(child)
        walk(value)
        return out

    def _flows(self, targets, value):
        names = []
        for t in targets:
            self._target_names(t, names)
        reads = self._reads_same_table(value)
        prefix = self.scope.df
        for t in names:
            for r in reads:
                self.flows.append((f"{prefix}.{r.id}", f"{prefix}.{t.id}", prefix))

    def visit_Assign(self, node):
        spelled = []
        for t in node.targets:
            self._target_spellings(t, spelled)
        for name in spelled:
            self.sym_variables.append((name, self.scope.sym, node.lineno))
        self._flows(node.targets, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        spelled = []
        self._target_spellings(node.target, spelled)
        for name in spelled:
            self.sym_variables.append((name, self.scope.sym, node.lineno))
        if node.value is not None:
            self._flows([node.target], node.value)
        self.visit(node.target)
        if node.value is not None:
            self.visit(node.value)
        if not self.future_annotations:     # symtable records the annotation's names (3.13 symtable.c)
            self.visit(node.annotation)

    def visit_AugAssign(self, node):
        self._flows([node.target], node.value)
        if isinstance(node.target, ast.Name):
            self.bind(node.target.id, node.target.lineno)
            self.read(node.target.id, node.target.lineno)
        else:
            self.visit(node.target)
        self.visit(node.value)

    def visit_ExceptHandler(self, node):
        if node.type is not None:
            self.visit(node.type)
        if node.name:
            self.bind(node.name, node.lineno)
        self.visit_body(node.body)

    def visit_MatchAs(self, node):
        if node.pattern is not None:
            self.visit(node.pattern)
        if node.name:
            self.bind(node.name, node.lineno)

    def visit_MatchStar(self, node):
        if node.name:
            self.bind(node.name, node.lineno)

    def visit_MatchMapping(self, node):
        for k in node.keys:
            self.visit(k)
        for p in node.patterns:
            self.visit(p)
        if node.rest:
            self.bind(node.rest, node.lineno)

    # -- expressions ---------------------------------------------------------------------------
    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.bind(node.id, node.lineno)
        elif isinstance(node.ctx, ast.Load):
            self.read(node.id, node.lineno)

    def visit_Call(self, node):
        callee = spelling(node.func)
        if callee is not None:
            caller = self.scope.caller()
            self.calls.append((caller, callee))
            self.call_lines.append((caller, callee, node.lineno))
        self.generic_visit(node)



def facts_of(path):
    from orionparser.languages.python.source import read_source
    source = read_source(path)[0]
    return Facts(source, path)


# =============================================================================================
# outputs → comparable multisets
# =============================================================================================
def _ms(items):
    return Counter(items)


class _KeyedCounter(dict):
    """key -> sorted values: an item is (name, scope, line), its value the docstrings (``.get(k, 0)``
    compares the value lists; a missing key is 0)."""


def _keyed(pairs):
    out = defaultdict(list)
    for key, value in pairs:
        out[key].append("" if value is None else value)
    return _KeyedCounter({k: tuple(sorted(v)) for k, v in out.items()})


def outputs_items(output):
    """The comparable items of one ``analyze`` output (old or new): category -> Counter."""
    items = {c: Counter() for c in CATEGORIES}
    if output is None:
        return items, {}
    ct = output.get("call_tree") or {}
    items["call_tree.functions"] = _ms(ct.get("functions", []))
    items["call_tree.calls"] = _ms(tuple(c[:2]) for c in ct.get("calls", []))
    df = output.get("data_flow") or {}
    variables = {}
    for key, var in (df.get("variables") or {}).items():
        variables[key] = (tuple(sorted(var.get("definitions", []))), tuple(sorted(var.get("usages", []))))
        if var.get("name") is not None and f"{var.get('scope')}.{var.get('name')}" != key:
            variables[key] = ("bad-key",) + variables[key]
    items["data_flow.flows"] = _ms(tuple(f) for f in df.get("flows", []))
    sym = output.get("symbols") or {}
    items["symbols.functions"] = _keyed(((s["name"], s["scope"], s["line"]), clean(s.get("docstring")))
                                        for s in sym.get("functions", []))
    items["symbols.classes"] = _keyed(((s["name"], s["scope"], s["line"]), clean(s.get("docstring")))
                                      for s in sym.get("classes", []))
    items["symbols.variables"] = _ms((s["name"], s["scope"], s["line"]) for s in sym.get("variables", []))
    items["symbols.imports"] = _ms((s["name"], s["scope"], s["line"]) for s in sym.get("imports", []))
    return items, variables


def fact_items(facts):
    items = {c: Counter() for c in CATEGORIES}
    items["call_tree.functions"] = _ms(name for name, _ in facts.functions)
    items["call_tree.calls"] = _ms(facts.calls)
    items["data_flow.flows"] = _ms(facts.flows)
    items["symbols.functions"] = _keyed(((f[0], f[1], f[2]), f[3]) for f in facts.sym_functions)
    items["symbols.classes"] = _keyed(((f[0], f[1], f[2]), f[3]) for f in facts.sym_classes)
    items["symbols.variables"] = _ms(facts.sym_variables)
    items["symbols.imports"] = _ms(facts.sym_imports)
    variables = {}
    for key in set(facts.defs) | set(facts.uses):
        variables[key] = (tuple(sorted(facts.defs.get(key, []))), tuple(sorted(facts.uses.get(key, []))))
    return items, variables


# =============================================================================================
# judging
# =============================================================================================
def judge(old_ok, new_ok, differ):
    if old_ok and new_ok:
        return "same" if not differ else "equal"
    if new_ok:
        return "improved"
    if old_ok:
        return "regressed"
    return "both_wrong"


def compare(path, old, new, facts, totals, findings):
    old_items, old_vars = outputs_items(old)
    new_items, new_vars = outputs_items(new)
    fact_c, fact_vars = fact_items(facts)
    raw_old = json.dumps(old, sort_keys=True, default=str) if old else ""
    for cat in CATEGORIES:
        if cat == "data_flow.variables":
            continue
        o, n, f = old_items[cat], new_items[cat], fact_c[cat]
        for item in set(o) | set(n) | set(f):
            co, cn, cf = o.get(item, 0), n.get(item, 0), f.get(item, 0)
            if co == cn == cf:
                totals[cat]["same"] += 1
                continue
            verdict = judge(co == cf, cn == cf, co != cn)
            totals[cat][verdict] += 1
            if verdict in ("regressed", "both_wrong"):
                findings.append({"file": str(path), "category": cat, "verdict": verdict, "item": list(item)
                                 if isinstance(item, tuple) else item, "old": co, "new": cn, "fact": cf})
    cat = "data_flow.variables"
    for key in set(old_vars) | set(new_vars) | set(fact_vars):
        o, n, f = old_vars.get(key), new_vars.get(key), fact_vars.get(key)
        if o == n == f:
            totals[cat]["same"] += 1
            continue
        new_ok = n == f
        old_exact = o == f
        # the legacy lines are all 0: its counts are the information it had
        old_counts = o is not None and f is not None and len(o) == 2 and \
            (len(o[0]), len(o[1])) == (len(f[0]), len(f[1]))
        old_absent_ok = o is None and f is None
        old_ok = old_exact or old_absent_ok
        if new_ok:
            verdict = "same" if old_ok and o == n else ("equal" if old_ok else "improved")
        elif old_ok or old_counts:
            verdict = "regressed"
        else:
            verdict = "both_wrong"
        totals[cat][verdict] += 1
        if verdict in ("regressed", "both_wrong"):
            findings.append({"file": str(path), "category": cat, "verdict": verdict, "item": key,
                             "old": o, "new": n, "fact": f})


def new_key_checks(path, new, facts, totals, findings):
    """The graph-only keys: call_details (caller, callee, line) and function_details lines."""
    ct = (new or {}).get("call_tree") or {}
    got = Counter((d["caller"], d["callee"], d["line"]) for d in ct.get("call_details", []) if d.get("callee"))
    want = Counter(facts.call_lines)
    cat = "new.call_details"
    for item in set(got) | set(want):
        if got.get(item, 0) == want.get(item, 0):
            totals[cat]["same"] += 1
        else:
            totals[cat]["new_wrong"] += 1
            findings.append({"file": str(path), "category": cat, "verdict": "new_wrong", "item": list(item),
                             "new": got.get(item, 0), "fact": want.get(item, 0)})
    got = Counter((d["name"], d["line"]) for d in ct.get("function_details", []) if d.get("name"))
    want = Counter(facts.functions)
    cat = "new.function_details"
    for item in set(got) | set(want):
        if got.get(item, 0) == want.get(item, 0):
            totals[cat]["same"] += 1
        else:
            totals[cat]["new_wrong"] += 1
            findings.append({"file": str(path), "category": cat, "verdict": "new_wrong", "item": list(item),
                             "new": got.get(item, 0), "fact": want.get(item, 0)})


# =============================================================================================
# main
# =============================================================================================
def run_one(path, use_cache):
    from orionparser.graph.py_legacy import analyze_legacy, analyze_python_file

    facts = facts_of(path)
    try:
        old = analyze_legacy(path)
        old_error = None if old is not None else "parse failed"
    except RecursionError:
        old, old_error = None, "RecursionError"
    except Exception as error:      # the legacy analysis crashing is the legacy's failure
        old, old_error = None, f"{type(error).__name__}: {error}"
    new = analyze_python_file(path, use_cache=use_cache)     # what ``analyze`` (the default engine) prints
    new_error = f"parse errors: {new['parse_errors'][:1]}" if new.get("parse_errors") else None
    return facts, old, old_error, new, new_error


def self_test(path):
    """The judge sees a regression: break the new output of one file in each category and count."""
    import copy

    facts, old, _, new, _ = run_one(path, True)
    broken = copy.deepcopy(new)
    ct, df, sym = broken["call_tree"], broken["data_flow"], broken["symbols"]
    ct["functions"] = ct["functions"][1:]
    ct["calls"] = ct["calls"][1:]
    _, fact_vars = fact_items(facts)
    old_vars = (old or {}).get("data_flow", {}).get("variables", {})
    key = next(k for k in df["variables"] if df["variables"][k]["usages"] and k in old_vars and k in fact_vars
               and len(old_vars[k]["usages"]) == len(fact_vars[k][1])
               and len(old_vars[k]["definitions"]) == len(fact_vars[k][0]))
    df["variables"][key]["usages"] = df["variables"][key]["usages"][1:]
    df["flows"] = df["flows"][1:]
    for cat in ("functions", "classes", "variables", "imports"):
        if sym[cat]:
            sym[cat][0] = dict(sym[cat][0], line=sym[cat][0]["line"] + 1)
    totals, findings = defaultdict(Counter), []
    compare(path, old, broken, facts, totals, findings)
    seen = {f["category"] for f in findings if f["verdict"] == "regressed"}
    print(f"self-test on {path}: regressions found in {sorted(seen)}")
    return 0 if len(seen) == len(CATEGORIES) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20261208)
    parser.add_argument("--files", nargs="*", help="check these files instead of the sample")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--strict", action="store_true", help="also fail on both-wrong / new-key items")
    parser.add_argument("--json", help="write every finding to this file")
    parser.add_argument("--show", type=int, default=40, help="findings to print per verdict (all regressions)")
    parser.add_argument("--self-test", action="store_true", help="check that the judge reports broken output")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test(Path(sysconfig.get_paths()["stdlib"]) / "textwrap.py")
    sys.setrecursionlimit(20000)
    started = time.perf_counter()
    if args.files:
        files, rejected, total = [Path(f) for f in args.files], [], len(args.files)
    else:
        files, rejected, total = sample(args.count, args.seed)
    totals = defaultdict(Counter)
    findings, fact_problems, engine_errors = [], [], []
    for i, path in enumerate(files, 1):
        try:
            facts, old, old_error, new, new_error = run_one(path, not args.no_cache)
        except Exception:
            engine_errors.append((str(path), traceback.format_exc()))
            print(f"[{i}/{len(files)}] ERROR {path}", file=sys.stderr)
            continue
        if old_error:
            engine_errors.append((str(path), f"legacy: {old_error}"))
        if new_error:
            engine_errors.append((str(path), f"graph: {new_error}"))
        fact_problems.extend(f"{path}: {p}" for p in facts.problems)
        compare(path, old, new, facts, totals, findings)
        new_key_checks(path, new, facts, totals, findings)
        if i % 25 == 0:
            print(f"[{i}/{len(files)}] {time.perf_counter() - started:.0f}s", file=sys.stderr)
    verdicts = ("same", "improved", "equal", "regressed", "both_wrong", "new_wrong")
    print(f"files: {len(files)} (stdlib {total}, seed {args.seed}; skipped as CPython rejects: {len(rejected)})")
    for path in rejected:
        print(f"  rejected by CPython: {path}")
    print(f"{'item':24s} " + " ".join(f"{v:>10s}" for v in verdicts))
    for cat in list(CATEGORIES) + ["new.call_details", "new.function_details"]:
        row = totals[cat]
        print(f"{cat:24s} " + " ".join(f"{row.get(v, 0):10d}" for v in verdicts))
    sums = Counter()
    for row in totals.values():
        sums.update(row)
    print(f"{'total':24s} " + " ".join(f"{sums.get(v, 0):10d}" for v in verdicts))
    print("(same = 新旧とも事実どおりで同じ / improved = 改善 / equal = 同等 / regressed = 劣化 / "
          "both_wrong = 両方誤り / new_wrong = 新キーの誤り)")
    print(f"fact model problems (facts vs symtable): {len(fact_problems)}")
    for p in fact_problems[:args.show]:
        print("  " + p)
    print(f"engine errors: {len(engine_errors)}")
    for path, text in engine_errors:
        print(f"  {path}: {text.strip().splitlines()[-1]}")
    for verdict in ("regressed", "both_wrong", "new_wrong"):
        hits = [f for f in findings if f["verdict"] == verdict]
        limit = len(hits) if verdict == "regressed" else args.show
        print(f"{verdict}: {len(hits)}")
        for f in hits[:limit]:
            print(f"  {f['file']} [{f['category']}] {f['item']} old={f.get('old')} new={f.get('new')} fact={f.get('fact')}")
    if args.json:
        Path(args.json).write_text(json.dumps({"totals": {k: dict(v) for k, v in totals.items()},
                                               "findings": findings, "engine_errors": engine_errors,
                                               "fact_problems": fact_problems}, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    print(f"seconds: {time.perf_counter() - started:.0f}")
    bad = sums.get("regressed", 0)
    if args.strict:
        bad += sums.get("both_wrong", 0) + sums.get("new_wrong", 0) + len(fact_problems)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
