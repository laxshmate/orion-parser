"""Check the call layer of the Python graph by running code (docs/specs/python-property-graph-spec.md §6 (b)).

    python tools/conformance/check_py_calls_runtime.py [--cases DIR] [--verbose]

Every module of ``tests/conformance/py_runtime_cases`` (small, side-effect free, ASCII) is
imported and its ``main()`` called under ``sys.setprofile``.  Each Python-level call whose
callee is defined in the module is recorded as

    caller (code qualname, the exact call instruction: line / end line / col / end col)
      -> callee (code qualname, first line)

and looked up in the graph of the same file (``build_py_graph``):

  (i)  every runtime call must be explained by the graph: the Call node at that position
       (or a Call inside its arguments) has a call edge (direct / candidate) to the callee,
       or the Call says ``resolved`` = dynamic / unknown (the graph admits it does not know).
       Calls with no Call node at the position are classified (decorator application,
       generator resumed by ``for`` / a builtin, implicit dunder call) and must still be
       backed by the graph (decorated-by edge, a call edge to the generator, a method of the
       class of the Call) — otherwise they count as "not explained".
  (ii) a Call with a ``direct`` edge to a def must never be seen calling another def at runtime.

Exit code 1 if (i) or (ii) has any failure.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import inspect
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

CASES = REPO / "tests" / "conformance" / "py_runtime_cases"
CO_GENERATOR = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR


def record_calls(path):
    """Import ``path`` and run ``main()``; returns the call events (and main's result)."""
    filename = str(path)
    events = []

    def profiler(frame, event, arg):
        if event != "call":
            return
        code = frame.f_code
        if code.co_filename != filename:
            return
        caller = frame.f_back
        if caller is None or caller.f_code.co_filename != filename:
            return
        positions = list(caller.f_code.co_positions())
        index = caller.f_lasti // 2
        site = positions[index] if 0 <= index < len(positions) else (None, None, None, None)
        resumed = bool(code.co_flags & CO_GENERATOR) and frame.f_lasti > 0
        events.append(((caller.f_code.co_qualname, caller.f_code.co_firstlineno), site,
                       (code.co_qualname, code.co_firstlineno), resumed))

    name = "orion_runtime_case_" + path.stem
    spec = importlib.util.spec_from_file_location(name, filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    sys.setprofile(profiler)
    try:
        spec.loader.exec_module(module)
        result = module.main()
    finally:
        sys.setprofile(None)
        sys.modules.pop(name, None)
    return events, result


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
            elif layer == M.AST:
                self.ast_children[u].append(v)
                self.ast_parent[v] = u
            elif layer == M.TYPE_LAYER and data.get("relation") == "decorated-by":
                self.decorated_by[v].add(u)

    def scope(self, qualname, firstlineno):
        """The Func / Type / File node of a code object (decorated defs start at their first decorator)."""
        found = self.scopes.get(qualname) or []
        if not found:
            return None
        exact = [node for line, node, _ in found if line == firstlineno]
        if exact:
            return exact[0]
        later = sorted((line, node) for line, node, _ in found if line >= firstlineno)
        return later[0][1] if later else None

    def call_node(self, site):
        line, end_line, col, end_col = site
        if line is None:
            return None
        return self.calls_at.get((line, col + 1, end_line, end_col))

    def below(self, node):
        out = set()
        stack = [node]
        while stack:
            item = stack.pop()
            out.add(item)
            stack.extend(self.ast_children.get(item, ()))
        return out

    def owner_type(self, func):
        """The class a method belongs to (Type -ast body-> Block -> Func)."""
        node = self.ast_parent.get(func)
        while node is not None:
            kind = self.g.nodes[node]["kind"]
            if kind == "Type":
                return node
            if kind in ("Func", "File"):
                return None
            node = self.ast_parent.get(node)
        return None

    def calls_below(self, node):
        out = []
        stack = [node]
        while stack:
            item = stack.pop()
            if self.g.nodes[item]["kind"] == "Call":
                out.append(item)
            stack.extend(self.ast_children.get(item, ()))
        return out

    def region_calls(self, scope):
        """Call nodes evaluated by a scope (its body, not nested defs)."""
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


def _dunder(qualname):
    name = qualname.rsplit(".", 1)[-1]
    return name.startswith("__") and name.endswith("__")


def check_case(path):
    from orionparser.graph.py_builder import build_py_graph

    g = build_py_graph(path, root=path.parent)
    index = GraphIndex(g)
    events, _ = record_calls(path)
    rows = []
    for (caller_q, caller_line), site, (callee_q, callee_line), resumed in events:
        caller = index.scope(caller_q, caller_line)
        callee = index.scope(callee_q, callee_line)
        call = index.call_node(site)
        row = {"caller": caller_q, "site": site, "callee": callee_q, "resumed": resumed, "call": call}
        if callee is None:
            row["class"], row["ok"] = "呼び先の Func がグラフに無い", False
            rows.append(row)
            continue
        if call is not None:
            data = g.nodes[call]
            edges = index.call_out.get(call, [])
            targets = {target: certainty for target, certainty, _ in edges}
            direct_funcs = [t for t, c in targets.items() if c == "direct" and g.nodes[t]["kind"] == "Func"]
            row["resolved"] = data["resolved"]
            owner = index.owner_type(callee)
            if callee in targets:
                row["class"] = f"call 辺 ({targets[callee]})"
                row["ok"] = True
            elif g.nodes[callee]["kind"] == "Ope" and callee in index.below(call):
                row["class"] = "ジェネレータ式の実行 (Call の引数の中)"
                row["ok"] = True
            elif _dunder(callee_q) and owner is not None and owner in targets:
                row["class"] = "暗黙の呼び出し (特殊メソッド: Call が作るクラスのもの)"
                row["ok"] = True
            elif data["resolved"] in ("dynamic", "unknown"):
                row["class"] = f"未解決と申告 ({data['resolved']})"
                row["ok"] = True
            elif any(callee in {t for t, _, _ in index.call_out.get(inner, [])}
                     for inner in index.calls_below(call)):
                row["class"] = "引数の中の Call の call 辺 (組込み・別の呼び出し経由)"
                row["ok"] = True
            elif resumed and any(callee in {t for t, _, _ in index.call_out.get(c, [])}
                                 for c in index.region_calls(caller)):
                row["class"] = "ジェネレータの再開 (生成した Call の call 辺あり)"
                row["ok"] = True
            else:
                row["class"] = f"説明できない (resolved={data['resolved']})"
                row["ok"] = False
            if direct_funcs and callee not in targets and callee not in direct_funcs:
                row["direct_wrong"] = [g.nodes[t]["qualname"] for t in direct_funcs]
            rows.append(row)
            continue
        # no Call node at the instruction: an implicit call
        if g.nodes[callee]["kind"] == "Type":
            # the class statement runs its body: the Type must be a statement of the caller's scope
            row["class"] = "クラス本体の実行 (class 文)"
            row["ok"] = caller is not None and callee in index.below(caller)
        elif resumed:
            created = any(callee in {t for t, _, _ in index.call_out.get(c, [])} for c in index.region_calls(caller))
            row["class"] = "ジェネレータの再開 (for 文)" + ("" if created else " — 生成する Call の辺が無い")
            row["ok"] = created
        elif index.decorated_by.get(callee):
            row["class"] = "デコレータの適用 (decorated-by 辺)"
            row["ok"] = True
        elif callee_q.rsplit(".", 1)[-1].startswith("__") or g.nodes[callee].get("decorators"):
            row["class"] = "暗黙の呼び出し (with・プロパティ・特殊メソッド)"
            row["ok"] = True
        else:
            row["class"] = "説明できない (位置に Call が無い)"
            row["ok"] = False
        rows.append(row)
    return g, rows


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--cases", type=Path, default=CASES)
    cli.add_argument("--verbose", action="store_true")
    args = cli.parse_args(argv)
    files = sorted(args.cases.glob("*.py"))
    print(f"Python {sys.version.split()[0]}  cases: {args.cases}  modules: {len(files)}")
    total = Counter()
    failures_i = []
    failures_ii = []
    unique_total = 0
    header = f"{'module':<26} {'events':>6} {'unique':>6} {'edge':>5} {'declared':>8} {'implicit':>8} {'(i) NG':>6} {'(ii) NG':>7}"
    print(header)
    print("-" * len(header))
    for path in files:
        g, rows = check_case(path)
        unique = {}
        for row in rows:
            key = (row["caller"], row["site"], row["callee"])
            unique.setdefault(key, row)
        unique_total += len(unique)
        classes = Counter(row["class"] for row in unique.values())
        total.update(classes)
        edge = sum(n for c, n in classes.items() if c.startswith("call 辺") or c.startswith("引数の中"))
        declared = sum(n for c, n in classes.items() if c.startswith("未解決と申告"))
        implicit = sum(n for c, n in classes.items() if c.startswith(("ジェネレータ", "デコレータ", "暗黙", "クラス本体")))
        bad_i = [row for row in unique.values() if not row["ok"]]
        bad_ii = [row for row in unique.values() if row.get("direct_wrong")]
        failures_i += [(path.name, row) for row in bad_i]
        failures_ii += [(path.name, row) for row in bad_ii]
        print(f"{path.stem:<26} {len(rows):>6} {len(unique):>6} {edge:>5} {declared:>8} {implicit:>8} "
              f"{len(bad_i):>6} {len(bad_ii):>7}")
        if args.verbose:
            for row in unique.values():
                print(f"    {row['caller']} {row['site'][0]}:{row['site'][2]} -> {row['callee']}: {row['class']}")
    print(f"\nunique runtime calls: {unique_total}")
    for name, count in total.most_common():
        print(f"  {count:>4}  {name}")
    print(f"\n(i)  runtime calls not explained by the graph: {len(failures_i)}")
    for name, row in failures_i:
        print(f"    {name}: {row['caller']} line {row['site'][0]} -> {row['callee']}: {row['class']}")
    print(f"(ii) direct edges contradicted at runtime: {len(failures_ii)}")
    for name, row in failures_ii:
        print(f"    {name}: {row['caller']} line {row['site'][0]} -> {row['callee']} (graph direct: {row['direct_wrong']})")
    return 1 if failures_i or failures_ii else 0


if __name__ == "__main__":
    sys.exit(main())
