"""Check the call layer of the Python graph by running code (docs/specs/python-property-graph-spec.md §6 (b), §14.8).

    python tools/conformance/check_py_calls_runtime.py [--cases DIR] [--verbose]

Every module of ``tests/conformance/py_runtime_cases`` with a ``main()`` (small, side-effect free; files
without ``main`` are helpers they import) is imported and ``main()`` called under ``sys.setprofile``.
Recorded at every call *instruction of the module* (line / end line / col / end col of the caller's
current instruction):

* ``call`` events — the Python callee, in any file (``co_filename``, ``co_qualname``, first line);
* ``c_call`` events — the C function (``__module__`` / ``__qualname__``);
* at every event in the module's frames, the identity of each module-level ``def`` name in the module's
  globals (to know which names stayed bound to their ``def`` during the run).

The graph of the file (``build_py_graph``) is then judged per (call site, runtime callee):

(i)   explained — strictly:
      * a ``direct`` edge: the runtime callee is that def (a class: one of its own methods, the
        construction); a C callee or another def at a direct site is a failure of (ii);
      * a ``candidate`` edge: the runtime callee is in the candidate set;
      * ``resolved`` = builtin: the runtime callee is a C function (a def of the module there is (ii));
      * ``dynamic`` / ``unknown`` / ``imported`` with an Unresolved node: the reason must fit — a
        parameter reason only when the callee name is a parameter of the calling code, an import reason
        only when the callee is in another module or C;
      * no Call node at the instruction: class body / module execution, generator resumption (the
        generator's creating Call has an edge), decorator application (``decorated-by``), an implicit
        special-method call (a dunder; with an ``implicit`` edge when the graph knows the receiver,
        else counted as "受け手の型が不明"), a property (a def decorated with property & co.).
(ii)  a ``direct`` edge (or a builtin resolution) contradicted at run time.
(iii) a call that should have been direct: a bare-name call to a module-level ``def`` that is the only
      binding of the name in the module (CPython ``ast``: no other def / class / assignment / import /
      ``del`` / ``global`` rebinding, no decorator) and whose global binding never changed during the run.
      A ``candidate`` that names a run-time rewrite of the module's namespace (§14.7: star import,
      ``globals()``, ``exec`` …) is counted apart ("動的な書き換えのため candidate"), not as a failure.

Exit code 1 if (i), (ii) or (iii) has any failure.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import importlib.util
import inspect
import os
from pathlib import Path
import sys
import symtable

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

CASES = REPO / "tests" / "conformance" / "py_runtime_cases"
CO_GENERATOR = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
PROPERTY_DECORATORS = ("property", "cached_property", "functools.cached_property")


def norm(path):
    return os.path.normcase(os.path.abspath(path))


# =============================================================================================
# the module's own facts (CPython ast / symtable): names a call "should" resolve directly
# =============================================================================================
def single_def_names(text):
    """Module-level names bound exactly once, by an undecorated ``def`` (no other binding anywhere)."""
    tree = ast.parse(text)
    bindings = Counter()
    defs = {}
    globals_in_functions = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            globals_in_functions.update(node.names)
    module_level = set()
    for stmt in ast.walk(tree):
        pass

    def walk_scope(body, at_module):
        stack = list(body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if at_module:
                    bindings[node.name] += 1
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.decorator_list:
                        defs[node.name] = node.lineno
                    else:
                        defs.pop(node.name, None) if bindings[node.name] > 1 else None
                continue        # nested scopes: only their `global` stores count (below)
            if isinstance(node, (ast.Import, ast.ImportFrom)) and at_module:
                for alias in node.names:
                    bindings[(alias.asname or alias.name).split(".")[0]] += 1
                    if alias.name == "*":
                        bindings["*"] += 1
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and at_module:
                bindings[node.id] += 1
            if isinstance(node, ast.MatchAs) and node.name and at_module:
                bindings[node.name] += 1
            if isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                continue
            stack.extend(ast.iter_child_nodes(node))

    walk_scope(tree.body, True)
    # stores to `global` names inside functions rebind module names
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            declared = {n for g in ast.walk(node) if isinstance(g, ast.Global) for n in g.names}
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)) and sub.id in declared:
                    bindings[sub.id] += 1
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and sub is not node \
                        and sub.name in declared:
                    bindings[sub.name] += 1
    return {name: line for name, line in defs.items() if bindings[name] == 1}


def name_call_sites(text):
    """{(line, col, end_line, end_col): (name, scope is module or the name is global there)} for bare-name
    calls (``f(...)``); the name's scope comes from ``symtable``."""
    tree = ast.parse(text)
    table = symtable.symtable(text, "<case>", "exec")
    tables = {}

    def index(t):
        tables.setdefault((t.get_lineno(), t.get_name()), []).append(t)
        for child in t.get_children():
            index(child)
    index(table)
    out = {}

    def visit(node, scope):
        stack = [(node, scope)]
        while stack:
            item, current = stack.pop()
            inner = current
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                name = getattr(item, "name", "lambda")
                found = [t for t in tables.get((item.lineno, name), []) if t.get_type() in ("function", "class")]
                if not found and item.decorator_list if hasattr(item, "decorator_list") else False:
                    found = [t for key, ts in tables.items() for t in ts if key[1] == name]
                inner = found[0] if found else current
                # decorators, defaults, bases belong to the outer scope
                outer_parts = list(getattr(item, "decorator_list", [])) + list(getattr(item, "bases", [])) + \
                    list(getattr(item, "keywords", []))
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    outer_parts += list(item.args.defaults) + [d for d in item.args.kw_defaults if d is not None]
                stack.extend((p, current) for p in outer_parts)
                body = item.body if isinstance(item.body, list) else [item.body]
                stack.extend((b, inner) for b in body)
                continue
            if isinstance(item, ast.Call) and isinstance(item.func, ast.Name):
                name = item.func.id
                try:
                    symbol = current.lookup(name)
                    is_global = current.get_type() == "module" or symbol.is_global()
                except KeyError:
                    is_global = False
                out[(item.lineno, item.col_offset, item.end_lineno, item.end_col_offset)] = (name, is_global)
            if isinstance(item, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                # the first iterable runs in the enclosing scope, the rest in the comprehension's: the
                # names used are the same globals either way
                pass
            stack.extend((child, current) for child in ast.iter_child_nodes(item))
    visit(tree, table)
    return out


# =============================================================================================
# recording
# =============================================================================================
def record_calls(path, watch):
    """Import ``path`` and run ``main()``: (events, stable names)."""
    filename = norm(path)
    events = []
    seen_ids = defaultdict(set)
    module_dict = {}

    def site_of(frame):
        index = frame.f_lasti // 2
        for k, item in enumerate(frame.f_code.co_positions()):
            if k == index:
                return item
        return (None, None, None, None)

    def sample(frame):
        if frame.f_globals is module_dict.get("d"):
            g = frame.f_globals
            for name in watch:
                if name in g:
                    seen_ids[name].add(id(g[name]))

    def profiler(frame, event, arg):
        if event == "call":
            caller = frame.f_back
            sample(frame)
            if caller is None or norm(caller.f_code.co_filename) != filename:
                return
            code = frame.f_code
            resumed = bool(code.co_flags & CO_GENERATOR) and frame.f_lasti > 0
            events.append(((caller.f_code.co_qualname, caller.f_code.co_firstlineno), site_of(caller),
                           ("py", norm(code.co_filename), code.co_qualname, code.co_firstlineno), resumed,
                           tuple(caller.f_code.co_varnames[:caller.f_code.co_argcount
                                                           + caller.f_code.co_kwonlyargcount
                                                           + bool(caller.f_code.co_flags & inspect.CO_VARARGS)
                                                           + bool(caller.f_code.co_flags & inspect.CO_VARKEYWORDS)])
                           + caller.f_code.co_freevars))
        elif event == "c_call":
            if norm(frame.f_code.co_filename) != filename:
                return
            sample(frame)
            name = getattr(arg, "__qualname__", None) or getattr(arg, "__name__", repr(arg))
            events.append(((frame.f_code.co_qualname, frame.f_code.co_firstlineno), site_of(frame),
                           ("c", getattr(arg, "__module__", None) or "", name, None), False, ()))
        elif event == "return":
            sample(frame)

    sys.path.insert(0, str(Path(path).parent))
    name = "orion_runtime_case_" + Path(path).stem
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    module_dict["d"] = module.__dict__
    sys.modules[name] = module
    sys.setprofile(profiler)
    try:
        spec.loader.exec_module(module)
        module.main()
    finally:
        sys.setprofile(None)
        sys.path.remove(str(Path(path).parent))
    final = module.__dict__
    stable = {n for n in watch if n in final and seen_ids[n] <= {id(final[n])}}
    return events, stable


# =============================================================================================
# the graph
# =============================================================================================
class GraphIndex:
    def __init__(self, g):
        from orionparser.graph import model as M

        self.g = g
        self.M = M
        self.scopes = defaultdict(list)      # qualname -> [(line, node)]
        self.calls_at = {}                   # (line, col, end_line, end_col) -> Call node
        self.call_out = defaultdict(list)    # Call node -> [(target, certainty, via)]
        self.ast_children = defaultdict(list)
        self.ast_parent = {}
        self.decorated_by = defaultdict(set)  # decorator Func -> decorated nodes
        self.implicit = defaultdict(set)      # special method -> nodes with an implicit edge to it (L10)
        self.file = next((d for _, d in g.nodes(data=True) if d["kind"] == "File"), {})
        for node, data in g.nodes(data=True):
            if data.get("copy_of"):
                continue        # cfg-only copies of finally bodies
            kind = data["kind"]
            if kind == "Func" or (kind == "Type" and data.get("category") == "class") or (
                    kind == "Ope" and data.get("type") == "Comprehension"):
                self.scopes[data["qualname"]].append((data["line"], node, data))
            elif kind == "File":
                self.scopes["<module>"].append((1, node, data))
            elif kind == "Call":
                self.calls_at[(data["line"], data["col"], data["end_line"], data["end_col"])] = node
        for u, v, data in g.edges(data=True):
            layer = data["layer"]
            if layer == M.CALL_LAYER:
                self.call_out[u].append((v, data["certainty"], data.get("via")))
                if data.get("via") == "implicit":
                    self.implicit[v].add(u)
            elif layer == M.AST:
                self.ast_children[u].append(v)
                self.ast_parent[v] = u
            elif layer == M.TYPE_LAYER and data.get("relation") == "decorated-by":
                self.decorated_by[v].add(u)

    def scope(self, qualname, firstlineno):
        """The Func / Type / File node of a code object (decorated defs start at their first decorator)."""
        found = self.scopes.get(qualname) or []
        exact = [node for line, node, _ in found if line == firstlineno]
        if exact:
            return exact[0]
        later = sorted((line, node) for line, node, _ in found if line >= firstlineno)
        return later[0][1] if later else None

    def call_node(self, site, lines):
        line, end_line, col, end_col = site
        if line is None or col is None:
            return None
        return self.calls_at.get((line, _chars(lines, line, col) + 1, end_line, _chars(lines, end_line, end_col)))

    def below(self, node):
        out = set()
        stack = [node]
        while stack:
            item = stack.pop()
            out.add(item)
            stack.extend(self.ast_children.get(item, ()))
        return out

    def owner_type(self, func):
        node = self.ast_parent.get(func)
        while node is not None:
            kind = self.g.nodes[node]["kind"]
            if kind == "Type":
                return node
            if kind in ("Func", "File"):
                return None
            node = self.ast_parent.get(node)
        return None

    def region_calls(self, scope):
        out = []
        stack = list(self.ast_children.get(scope, ()))
        while stack:
            item = stack.pop()
            kind = self.g.nodes[item]["kind"]
            if kind in ("Func", "Type") and item != scope:
                continue
            if kind == "Call":
                out.append(item)
            stack.extend(self.ast_children.get(item, ()))
        return out


def _chars(lines, line, byte_col):
    """co_positions columns are UTF-8 byte offsets; the graph counts characters."""
    if not 0 < line <= len(lines):
        return byte_col
    return len(lines[line - 1].encode("utf-8")[:byte_col].decode("utf-8", errors="replace"))


def _dunder(qualname):
    last = qualname.rsplit(".", 1)[-1]
    return last.startswith("__") and last.endswith("__")


# =============================================================================================
# judging one module
# =============================================================================================
def check_case(path):
    from orionparser.graph import py_model as P
    from orionparser.graph.py_builder import build_py_graph

    text = Path(path).read_text(encoding="utf-8")
    lines = text.splitlines()
    g = build_py_graph(path, root=Path(path).parent)
    index = GraphIndex(g)
    should = single_def_names(text)
    name_sites = name_call_sites(text)
    events, stable = record_calls(path, set(should))
    me = norm(path)
    rows = {}
    for (caller_q, caller_line), site, callee_info, resumed, params in events:
        kind, callee_file, callee_q, callee_line = callee_info
        key = (caller_q, site, kind, callee_file, callee_q)
        if key in rows:
            rows[key]["count"] += 1
            continue
        row = {"caller": caller_q, "site": site, "callee": callee_q, "kind": kind, "count": 1,
               "other_file": kind == "py" and callee_file != me}
        rows[key] = row
        caller = index.scope(caller_q, caller_line)
        callee = index.scope(callee_q, callee_line) if kind == "py" and callee_file == me else None
        call = index.call_node(site, lines)
        if kind == "py" and callee_file == me and callee is None:
            row["class"], row["ok"] = "呼び先の Func がグラフに無い", False
            continue
        if call is not None:
            judge_call(index, g, P, row, call, callee, kind, resumed, caller, params)
        else:
            judge_implicit(index, g, row, callee, kind, resumed, caller, callee_q)
    # (iii) calls that should have been direct
    for (line, col, end_line, end_col), (name, is_global) in name_sites.items():
        if not is_global or name not in should or name not in stable:
            continue
        site_rows = [r for r in rows.values() if r["site"] == (line, end_line, col, end_col) and r["kind"] == "py"
                     and not r["other_file"] and r["callee"] == name]
        if not site_rows:
            continue                 # not run
        call = index.call_node((line, end_line, col, end_col), lines)
        if call is None:
            continue
        edges = index.call_out.get(call, [])
        direct = [t for t, c, _ in edges if c == "direct" and g.nodes[t].get("qualname") == name]
        if direct:
            continue
        reason = g.nodes[call].get("reason") or ""
        for row in site_rows:
            if reason.startswith(P.REASON_DYNAMIC_NAMESPACE):
                row["class"] = "動的な書き換えのため candidate (" + reason[:60] + ")"
            else:
                row["should_be_direct"] = f"resolved={g.nodes[call].get('resolved')} reason={reason[:60]}"
    return g, list(rows.values())


def judge_call(index, g, P, row, call, callee, kind, resumed, caller, params):
    data = g.nodes[call]
    edges = index.call_out.get(call, [])
    targets = {t: c for t, c, _ in edges}
    directs = [t for t, c in targets.items() if c == "direct" and g.nodes[t]["kind"] in ("Func", "Type")]
    resolved = data.get("resolved")
    reason = data.get("reason") or ""

    def own_method(type_node, func):
        return func is not None and index.owner_type(func) == type_node

    if len(directs) > 1:
        # "direct" means one known target: several are a contradiction whatever ran
        row["class"], row["ok"] = "direct の辺が複数", True
        row["direct_wrong"] = [g.nodes[t].get("qualname") for t in directs]
        return
    if directs:
        ok = callee is not None and any(callee == t or own_method(t, callee) for t in directs)
        if ok:
            row["class"], row["ok"] = "call 辺 (direct)", True
        elif kind == "py" and callee is not None and g.nodes[callee]["kind"] == "Ope" and callee in index.below(call):
            row["class"], row["ok"] = "ジェネレータ式の実行 (Call の引数の中)", True
        elif kind == "py" and callee is not None and any(callee in {t for t, _, _ in index.call_out.get(inner, [])}
                                                          for inner in index.below(call) if inner != call
                                                          and g.nodes[inner]["kind"] == "Call"):
            row["class"], row["ok"] = "引数の中の Call の call 辺", True
        elif kind == "py" and callee is not None and _dunder(row["callee"]) and any(
                own_method(t, callee) or index.owner_type(callee) in targets for t in directs):
            row["class"], row["ok"] = "call 辺 (direct のクラスの特殊メソッド)", True
        else:
            row["class"], row["ok"] = "direct の辺と食い違う", True
            row["direct_wrong"] = [g.nodes[t].get("qualname") for t in directs]
        return
    if resolved == P.R_BUILTIN:
        if kind == "c" or row["other_file"]:
            row["class"], row["ok"] = "組込み (実行時も C / 別モジュール)", True
            return
        # a def of this module run by the builtin: through an argument, a generator, a special method
        if callee in targets or any(callee in {t for t, _, _ in index.call_out.get(inner, [])}
                                    for inner in index.below(call) if g.nodes[inner]["kind"] == "Call"):
            row["class"], row["ok"] = "組込みが引数の関数を呼ぶ (argument 辺)", True
        elif g.nodes[callee]["kind"] == "Ope" and callee in index.below(call):
            row["class"], row["ok"] = "組込みがジェネレータ式を回す", True
        elif resumed and caller is not None and any(
                callee in {t for t, _, _ in index.call_out.get(c, [])} for c in index.region_calls(caller)):
            row["class"], row["ok"] = "組込みがジェネレータを回す (生成した Call の辺あり)", True
        elif _dunder(row["callee"]):
            implicit = any(t == callee for t, _, via in edges if via == "implicit")
            row["class"] = "組込みが呼ぶ特殊メソッド" + (" (implicit 辺)" if implicit else " (implicit 辺なし: 受け手の型が不明)")
            row["ok"] = True
        else:
            row["class"], row["ok"] = "組込みと解決したが実行時はこのモジュールの def", True
            row["direct_wrong"] = [f"builtin {data.get('callee')}"]
        return
    if callee is not None and callee in targets:
        row["class"], row["ok"] = f"call 辺 ({targets[callee]})", True
        return
    if callee is not None and g.nodes[callee]["kind"] == "Ope" and callee in index.below(call):
        row["class"], row["ok"] = "ジェネレータ式の実行 (Call の引数の中)", True
        return
    if callee is not None and any(callee in {t for t, _, _ in index.call_out.get(inner, [])}
                                  for inner in index.below(call) if inner != call and g.nodes[inner]["kind"] == "Call"):
        row["class"], row["ok"] = "引数の中の Call の call 辺", True
        return
    if callee is not None and _dunder(row["callee"]) and index.owner_type(callee) in targets:
        row["class"], row["ok"] = "特殊メソッド (Call が作る / 呼ぶクラスのもの)", True
        return
    if resumed and caller is not None and callee is not None and any(
            callee in {t for t, _, _ in index.call_out.get(c, [])} for c in index.region_calls(caller)):
        row["class"], row["ok"] = "ジェネレータの再開 (生成した Call の call 辺あり)", True
        return
    unresolved = [t for t in targets if g.nodes[t]["kind"] == "Unresolved"]
    if reason.startswith(P.REASON_DYNAMIC_NAMESPACE):
        row["class"], row["ok"] = "名前空間の書き換えを理由にした candidate (候補の外も許す)", True
        return
    candidate_funcs = [t for t, c in targets.items() if c == "candidate" and g.nodes[t]["kind"] in ("Func", "Type")]
    if kind == "c" or row["other_file"]:
        # outside the module: an unresolved / imported / dynamic call, or a candidate set that is not closed
        if unresolved or resolved in (P.R_IMPORTED, P.R_DYNAMIC, P.R_UNKNOWN):
            row["class"], row["ok"] = f"モジュール外の呼び先 (解決: {resolved})", True
        elif candidate_funcs and reason:
            row["class"], row["ok"] = f"候補の外 (理由つき candidate: {reason[:40]})", True
        else:
            row["class"], row["ok"] = f"モジュール外の呼び先なのに辺が閉じている (resolved={resolved})", False
        return
    # a def of this module that no edge names
    if resolved in (P.R_DYNAMIC, P.R_UNKNOWN, P.R_IMPORTED) and unresolved:
        callee_name = (data.get("callee") or "").split(".")[0]
        if reason == P.REASON_PARAMETER and callee_name not in params and "." not in (data.get("callee") or ""):
            row["class"], row["ok"] = f"理由が合わない (引数と言うが {callee_name} は引数でない)", False
        elif resolved == P.R_IMPORTED and reason == P.REASON_NOT_IN_MODULE:
            row["class"], row["ok"] = "理由が合わない (import と言うが呼び先はこのモジュールの def)", False
        else:
            row["class"], row["ok"] = f"未解決と申告 ({resolved}: {reason[:40]})", True
        return
    row["class"], row["ok"] = f"説明できない (resolved={resolved})", False


def judge_implicit(index, g, row, callee, kind, resumed, caller, callee_q):
    if kind == "c":
        row["class"], row["ok"] = "C の暗黙の呼び出し (Call の外)", True
        return
    if row["other_file"]:
        row["class"], row["ok"] = "別モジュールの暗黙の呼び出し (import の実行など)", True
        return
    data = g.nodes[callee]
    if data["kind"] == "Type":
        row["class"] = "クラス本体の実行 (class 文)"
        row["ok"] = caller is not None and callee in index.below(caller)
    elif data["kind"] == "File":
        row["class"], row["ok"] = "モジュールの実行", True
    elif resumed:
        created = caller is not None and any(callee in {t for t, _, _ in index.call_out.get(c, [])}
                                             for c in index.region_calls(caller))
        row["class"] = "ジェネレータの再開 (for 文・組込み)" + ("" if created else " — 生成する Call の辺が無い")
        row["ok"] = created
    elif index.decorated_by.get(callee):
        row["class"], row["ok"] = "デコレータの適用 (decorated-by 辺)", True
    elif any(str(d).split("(")[0].strip() in PROPERTY_DECORATORS or str(d).endswith((".setter", ".getter", ".deleter"))
             for d in data.get("decorators") or ()):
        row["class"], row["ok"] = "プロパティ (property の def)", True
    elif _dunder(callee_q):
        implicit = caller is not None and bool(index.implicit.get(callee, set()) & index.below(caller))
        row["class"] = "暗黙の特殊メソッド (implicit 辺)" if implicit else "暗黙の特殊メソッド (implicit 辺なし: 受け手の型が不明、または属性参照・真偽判定)"
        row["ok"] = True
    else:
        row["class"], row["ok"] = "説明できない (位置に Call が無い)", False


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--cases", type=Path, default=CASES)
    cli.add_argument("--verbose", action="store_true")
    args = cli.parse_args(argv)
    files = [p for p in sorted(args.cases.glob("*.py")) if "def main(" in p.read_text(encoding="utf-8")]
    print(f"Python {sys.version.split()[0]}  cases: {args.cases}  modules: {len(files)}")
    total = Counter()
    failures = {"i": [], "ii": [], "iii": []}
    header = (f"{'module':<30} {'events':>6} {'unique':>6} {'py':>4} {'c':>4} {'(i) NG':>6} {'(ii) NG':>7} "
              f"{'(iii) NG':>8}")
    print(header)
    print("-" * len(header))
    events_total = unique_total = 0
    for path in files:
        g, rows = check_case(path)
        unique_total += len(rows)
        events = sum(r["count"] for r in rows)
        events_total += events
        total.update(r["class"] for r in rows)
        bad_i = [r for r in rows if not r["ok"]]
        bad_ii = [r for r in rows if r.get("direct_wrong")]
        bad_iii = [r for r in rows if r.get("should_be_direct")]
        for name, bad in (("i", bad_i), ("ii", bad_ii), ("iii", bad_iii)):
            failures[name] += [(path.name, r) for r in bad]
        py = sum(1 for r in rows if r["kind"] == "py")
        print(f"{path.stem:<30} {events:>6} {len(rows):>6} {py:>4} {len(rows) - py:>4} {len(bad_i):>6} "
              f"{len(bad_ii):>7} {len(bad_iii):>8}")
        if args.verbose:
            for r in rows:
                print(f"    {r['caller']} {r['site'][0]}:{r['site'][2]} -> {r['kind']} {r['callee']}: {r['class']}")
    print(f"\nevents {events_total}, unique (site, callee) {unique_total}")
    for name, count in total.most_common():
        print(f"  {count:>4}  {name}")
    print(f"\n(i)   runtime calls not explained by the graph: {len(failures['i'])}")
    for name, r in failures["i"]:
        print(f"    {name}: {r['caller']} line {r['site'][0]} -> {r['kind']} {r['callee']}: {r['class']}")
    print(f"(ii)  direct edges contradicted at runtime: {len(failures['ii'])}")
    for name, r in failures["ii"]:
        print(f"    {name}: {r['caller']} line {r['site'][0]} -> {r['kind']} {r['callee']} (graph: {r['direct_wrong']})")
    print(f"(iii) calls that should have been direct: {len(failures['iii'])}")
    for name, r in failures["iii"]:
        print(f"    {name}: {r['caller']} line {r['site'][0]} -> {r['callee']} ({r['should_be_direct']})")
    return 1 if any(failures.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
