"""Check the Python project graph against the real import system and real calls (python-property-graph-spec.md §14.6).

    python tools/conformance/check_py_project.py [--project DIR ...] [--orion] [--pytest PATH ...] [--show N]

(a) Import resolution.  For every module M of a project, every module-level name N bound by an import
    statement (and every name a ``from x import *`` brings in) is looked up twice:
      * the real import system: M is imported (``importlib.import_module``, the project's import roots on
        ``sys.path``) and ``getattr(M, N)`` gives a module (``__name__``), a function or class
        (``__module__``, ``__qualname__``) or another value;
      * the graph: ``py_project.Resolver.resolve_name(M, N)``.
    They match when the graph names the same module / definition (one of its candidates, when it has
    several), when both say "outside the project", or when both say "a value".
(b) Calls.  ``main()`` of each project is run under ``sys.setprofile``; every call between two functions of
    the project is looked up in the graph as in check_py_calls_runtime.py: (i) explained by a call edge or by
    a Call that admits it does not know (dynamic / unknown), or by an implicit call the graph backs;
    (ii) a ``direct`` edge never contradicted.
(c) ``--pytest PATH``: the same (i) / (ii) for the calls inside ``src/orionparser`` recorded while pytest runs
    the given tests in this process (a plugin passed to ``pytest.main``; the repository's conftest is not
    touched).

Projects: ``tests/conformance/py_projects/*`` (each run in its own subprocess: they reuse module names)
and, with ``--orion``, ``src/orionparser`` (import resolution only; modules that cannot be imported here,
e.g. without the GUI toolkit, are listed with the reason).  Exit code 1 if (a) has a mismatch or (b)/(c)
fails (i) or (ii).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

PROJECTS = REPO / "tests" / "conformance" / "py_projects"
CACHE = Path(os.environ.get("ORION_CHECK_CACHE", "C:/tmp/orion-py/cache"))
CO_GENERATOR = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR


def norm(path):
    return os.path.normcase(os.path.abspath(path))


# =============================================================================================
# (a) imports
# =============================================================================================
def graph_target(resolver, module, name):
    """[normalised descriptors] of the graph's answer for module.name."""
    g = resolver.g
    out = []
    for target in resolver.resolve_name(module, name):
        kind = target[0]
        if kind == "module":
            out.append(("module", target[1]))
        elif kind in ("func", "class"):
            data = g.nodes[target[1]]
            out.append(("def", resolver.module_of_file.get(data["file"]), data["qualname"], bool(target[2])))
        elif kind == "value":
            out.append(("value",))
        elif kind == "external":
            out.append(("external", target[1]))
        else:
            out.append(("unresolved", target[1]))
    return out


def runtime_target(obj, project_modules):
    if isinstance(obj, types.ModuleType):
        name = obj.__name__
        return ("module", name) if name in project_modules else ("external", name)
    if isinstance(obj, (types.FunctionType, type)) or inspect.isclass(obj):
        module = getattr(obj, "__module__", None)
        if module in project_modules:
            return ("def", module, obj.__qualname__)
        return ("external", f"{module}.{getattr(obj, '__qualname__', '?')}")
    if callable(obj) and getattr(obj, "__module__", None) not in project_modules:
        return ("external", f"{getattr(obj, '__module__', '?')}.{getattr(obj, '__qualname__', '?')}")
    return ("value",)


def external_identity(dotted, obj):
    """Is ``obj`` the object named ``dotted`` outside the project (module prefix imported, then getattr)?"""
    parts = dotted.split(".")
    for cut in range(len(parts), 0, -1):
        try:
            value = importlib.import_module(".".join(parts[:cut]))
        except BaseException:  # noqa: BLE001 - not a module name: try a shorter prefix
            continue
        try:
            for attr in parts[cut:]:
                value = getattr(value, attr)
        except AttributeError:
            return False
        return value is obj
    return False


def compare(graph_answer, runtime, obj=None):
    kinds = {g[0] for g in graph_answer}
    if "external" in kinds and runtime[0] in ("external", "value"):
        same = [g for g in graph_answer if g[0] == "external" and external_identity(g[1], obj)]
        if same:
            return "一致 (プロジェクト外、同じオブジェクト)" + ("" if len(graph_answer) == 1 else "、候補の 1 つ")
    if runtime[0] == "def":
        exact = [g for g in graph_answer if g[0] == "def" and g[1] == runtime[1] and g[2] == runtime[2]]
        if exact:
            return "一致" if len(graph_answer) == 1 else "一致 (グラフの候補の 1 つ)"
        if any(g[0] == "def" and g[3] for g in graph_answer):
            return "デコレータが置き換えた (グラフは元の def を候補に持つ)"
        return None
    if runtime[0] == "module":
        if ("module", runtime[1]) in graph_answer:
            return "一致" if len(graph_answer) == 1 else "一致 (グラフの候補の 1 つ)"
        return None
    if runtime[0] == "external":
        if "external" in kinds:
            return "一致 (プロジェクト外)" if len(graph_answer) == 1 else "一致 (プロジェクト外、候補の 1 つ)"
        return None
    if "value" in kinds:
        return "一致 (値)"
    return None


def check_imports(graph, roots, only=None):
    from orionparser.graph.py_project import resolver_of

    resolver = resolver_of(graph)
    project_modules = set(resolver.modules)
    for name in list(project_modules):          # namespace packages (folders without __init__.py)
        parts = name.split(".")
        project_modules.update(".".join(parts[:k]) for k in range(1, len(parts)))
    for root in reversed(roots):
        sys.path.insert(0, str(root))
    rows = []
    import_failures = []
    for module in sorted(resolver.modules):
        if only is not None and not only(module):
            continue
        names = {n for n, bindings in resolver.names.get(module, {}).items()
                 if any(b["kind"] == "import" for b in bindings)}
        for raw, _ in resolver.stars.get(module, ()):
            full = resolver.absolute(module, raw)
            if full in resolver.modules:
                names |= resolver.public_names(full)
        if not names:
            continue
        try:
            loaded = importlib.import_module(module)
        except BaseException as error:  # noqa: BLE001 - a module that cannot be imported here is listed
            import_failures.append((module, f"{type(error).__name__}: {str(error)[:120]}"))
            continue
        for name in sorted(names):
            if not hasattr(loaded, name):
                bindings = resolver.names.get(module, {}).get(name, ())
                typing_only = bindings and all(b.get("type_checking") for b in bindings if b["kind"] == "import")
                rows.append({"module": module, "name": name, "runtime": ("absent",),
                             "graph": graph_target(resolver, module, name),
                             "verdict": "if TYPE_CHECKING の中の import (実行時には束縛されない。グラフも印を持つ)"
                             if typing_only else None})
                continue
            runtime = runtime_target(getattr(loaded, name), project_modules)
            answer = graph_target(resolver, module, name)
            rows.append({"module": module, "name": name, "runtime": runtime, "graph": answer,
                         "verdict": compare(answer, runtime, getattr(loaded, name))})
    return rows, import_failures


# =============================================================================================
# (b) calls
# =============================================================================================
class Recorder:
    def __init__(self, files):
        self.files = {norm(f) for f in files}
        self.events = Counter()
        self._known = {}

    def inside(self, code):
        name = code.co_filename
        found = self._known.get(name)
        if found is None:
            found = norm(name) in self.files
            self._known[name] = found
        return found

    def __call__(self, frame, event, arg):
        if event != "call":
            return
        code = frame.f_code
        if not self.inside(code):
            return
        caller = frame.f_back
        if caller is None or not self.inside(caller.f_code):
            return
        positions = caller.f_code.co_positions()
        index = caller.f_lasti // 2
        site = None
        for k, item in enumerate(positions):
            if k == index:
                site = item
                break
        resumed = bool(code.co_flags & CO_GENERATOR) and frame.f_lasti > 0
        self.events[(norm(caller.f_code.co_filename), caller.f_code.co_qualname, caller.f_code.co_firstlineno,
                     site, norm(code.co_filename), code.co_qualname, code.co_firstlineno, resumed)] += 1


class Index:
    def __init__(self, g):
        from orionparser.graph import model as M

        self.g = g
        root = Path(g.graph.get("root") or ".")
        self.abs = {}
        self.scopes = defaultdict(list)
        self.calls_at = {}
        self.call_out = defaultdict(list)
        self.children = defaultdict(list)
        self.parent = {}
        self.decorated_by = defaultdict(set)
        self.lines = {}
        for node, data in g.nodes(data=True):
            if data.get("copy_of"):
                continue
            path = self.abs.setdefault(data["file"], norm(root / data["file"]))
            kind = data["kind"]
            if kind == "Func" or (kind == "Type" and data.get("category") == "class") or (
                    kind == "Ope" and data.get("type") == "Comprehension"):
                self.scopes[(path, data["qualname"])].append((data["line"], node))
            elif kind == "File":
                self.scopes[(path, "<module>")].append((1, node))
            elif kind == "Call":
                self.calls_at[(path, data["line"], data["col"], data["end_line"], data["end_col"])] = node
        for u, v, data in g.edges(data=True):
            layer = data["layer"]
            if layer == M.CALL_LAYER:
                self.call_out[u].append((v, data["certainty"]))
            elif layer == M.AST:
                self.children[u].append(v)
                self.parent[v] = u
            elif layer == M.TYPE_LAYER and data.get("relation") == "decorated-by":
                self.decorated_by[v].add(u)

    def char_col(self, path, line, byte_col):
        lines = self.lines.get(path)
        if lines is None:
            import tokenize
            try:
                with tokenize.open(path) as handle:
                    lines = handle.read().splitlines()
            except (OSError, SyntaxError):
                lines = []
            self.lines[path] = lines
        if not 0 < line <= len(lines):
            return byte_col
        return len(lines[line - 1].encode("utf-8")[:byte_col].decode("utf-8", errors="replace"))

    def scope(self, path, qualname, firstlineno):
        found = self.scopes.get((path, qualname)) or []
        exact = [n for line, n in found if line == firstlineno]
        if exact:
            return exact[0]
        later = sorted((line, n) for line, n in found if line >= firstlineno)
        return later[0][1] if later else None

    def below(self, node):
        out, stack = set(), [node]
        while stack:
            item = stack.pop()
            out.add(item)
            stack.extend(self.children.get(item, ()))
        return out

    def region_calls(self, scope):
        out, stack = [], list(self.children.get(scope, ()))
        while stack:
            item = stack.pop()
            kind = self.g.nodes[item]["kind"]
            if kind in ("Func", "Type") and item != scope:
                continue
            if kind == "Call":
                out.append(item)
            stack.extend(self.children.get(item, ()))
        return out

    def owner_type(self, func):
        node = self.parent.get(func)
        while node is not None:
            kind = self.g.nodes[node]["kind"]
            if kind == "Type":
                return node
            if kind in ("Func", "File"):
                return None
            node = self.parent.get(node)
        return None


def classify(g, index, events):
    rows = []
    for (cfile, cq, cline, site, efile, eq, eline, resumed), count in events.items():
        caller = index.scope(cfile, cq, cline)
        callee = index.scope(efile, eq, eline)
        row = {"caller": cq, "site": site, "callee": eq, "count": count, "file": cfile}
        call = None
        if site is not None and site[0] is not None and site[2] is not None:
            # co_positions columns are UTF-8 byte offsets; the graph counts characters
            start = index.char_col(cfile, site[0], site[2]) + 1
            end = index.char_col(cfile, site[1], site[3])
            call = index.calls_at.get((cfile, site[0], start, site[1], end))
        if callee is None:
            row["class"], row["ok"] = "呼び先がグラフに無い", False
            rows.append(row)
            continue
        cdata = g.nodes[callee]
        dunder = eq.rsplit(".", 1)[-1].startswith("__") and eq.endswith("__")
        if call is not None:
            data = g.nodes[call]
            targets = dict(index.call_out.get(call, []))
            direct_funcs = [t for t, c in targets.items() if c == "direct" and g.nodes[t]["kind"] == "Func"]
            if callee in targets:
                row["class"], row["ok"] = f"call 辺 ({targets[callee]})", True
            elif cdata["kind"] == "Ope" and callee in index.below(call):
                row["class"], row["ok"] = "ジェネレータ式の実行 (Call の引数の中)", True
            elif dunder and index.owner_type(callee) in targets:
                row["class"], row["ok"] = "暗黙の呼び出し (特殊メソッド: Call が作るクラスのもの)", True
            elif data.get("resolved") in ("dynamic", "unknown"):
                row["class"], row["ok"] = f"未解決と申告 ({data['resolved']})", True
            elif any(callee in {t for t, _ in index.call_out.get(inner, [])} for inner in index.below(call)
                     if g.nodes[inner]["kind"] == "Call"):
                row["class"], row["ok"] = "引数の中の Call の call 辺 (組込み・別の呼び出し経由)", True
            elif resumed and caller is not None and any(
                    callee in {t for t, _ in index.call_out.get(c, [])} for c in index.region_calls(caller)):
                row["class"], row["ok"] = "ジェネレータの再開 (生成した Call の call 辺あり)", True
            elif dunder or cdata.get("decorators"):
                row["class"], row["ok"] = "暗黙の呼び出し (with・プロパティ・特殊メソッド)", True
            else:
                row["class"], row["ok"] = f"説明できない (resolved={data.get('resolved')})", False
            if direct_funcs and callee not in targets:
                row["direct_wrong"] = [g.nodes[t]["qualname"] for t in direct_funcs]
        elif cdata["kind"] == "Type":
            row["class"], row["ok"] = "クラス本体の実行 (class 文)", True
        elif cdata["kind"] == "File":
            row["class"], row["ok"] = "モジュールの実行 (import)", True
        elif resumed:
            created = caller is not None and any(callee in {t for t, _ in index.call_out.get(c, [])}
                                                 for c in index.region_calls(caller))
            row["class"] = "ジェネレータの再開 (for 文)" + ("" if created else " — 生成する Call の辺が無い")
            row["ok"] = created
        elif index.decorated_by.get(callee):
            row["class"], row["ok"] = "デコレータの適用 (decorated-by 辺)", True
        elif dunder or cdata.get("decorators"):
            row["class"], row["ok"] = "暗黙の呼び出し (with・プロパティ・特殊メソッド)", True
        else:
            row["class"], row["ok"] = "説明できない (位置に Call が無い)", False
        rows.append(row)
    return rows


# =============================================================================================
# one project in a subprocess
# =============================================================================================
def run_one(directory):
    from orionparser.graph.py_project import build_py_project

    graph = build_py_project(directory, cache_dir=CACHE)
    roots = [Path(r) for r in graph.graph["import_roots"]]
    imports, failures = check_imports(graph, roots)
    files = [Path(graph.graph["root"]) / graph.nodes[n]["file"] for n, d in graph.nodes(data=True) if d["kind"] == "File"]
    recorder = Recorder(files)
    main = importlib.import_module("main")
    sys.setprofile(recorder)
    try:
        main.main()
    finally:
        sys.setprofile(None)
    rows = classify(graph, Index(graph), recorder.events)
    return {"project": Path(directory).name, "modules": len(graph.graph["modules"]), "imports": imports,
            "import_failures": failures, "calls": rows}


def report_imports(results, show):
    verdicts = Counter()
    bad = []
    unresolved = Counter()
    for result in results:
        for row in result["imports"]:
            verdict = row["verdict"]
            verdicts[verdict or "不一致"] += 1
            if verdict is None:
                bad.append((result["project"], row))
            for g in row["graph"]:
                if g[0] == "unresolved":
                    unresolved[g[1][:80]] += 1
    total = sum(verdicts.values())
    print(f"  names compared: {total}")
    for verdict, count in verdicts.most_common():
        print(f"    {count:>5}  {verdict}")
    if unresolved:
        print("  graph answers that stayed unresolved (reason):")
        for reason, count in unresolved.most_common(20):
            print(f"    {count:>5}  {reason}")
    for project, row in bad[:show]:
        print(f"  MISMATCH {project}: {row['module']}.{row['name']}  runtime {row['runtime']}  graph {row['graph']}")
    failures = [(r["project"], m, e) for r in results for m, e in r["import_failures"]]
    if failures:
        print(f"  modules that cannot be imported here (not compared): {len(failures)}")
        for project, module, error in failures:
            print(f"    {project}: {module}: {error}")
    return len(bad)


def report_calls(rows, show, label):
    classes = Counter()
    for row in rows:
        classes[row["class"]] += row.get("count", 1) if False else 1
    bad_i = [r for r in rows if not r["ok"]]
    bad_ii = [r for r in rows if r.get("direct_wrong")]
    print(f"  {label}: distinct runtime calls {len(rows)}, events {sum(r.get('count', 1) for r in rows)}")
    for name, count in classes.most_common():
        print(f"    {count:>6}  {name}")
    print(f"  (i)  not explained by the graph: {len(bad_i)}")
    for r in bad_i[:show]:
        print(f"       {Path(r['file']).name}: {r['caller']} line {r['site'][0] if r['site'] else '?'} -> {r['callee']}: "
              f"{r['class']}")
    print(f"  (ii) direct edges contradicted at runtime: {len(bad_ii)}")
    for r in bad_ii[:show]:
        print(f"       {Path(r['file']).name}: {r['caller']} -> {r['callee']} (graph direct: {r['direct_wrong']})")
    return len(bad_i) + len(bad_ii)


def run_pytest(paths, show):
    import pytest
    from orionparser.graph.py_project import build_py_project

    graph = build_py_project(REPO / "src" / "orionparser", cache_dir=CACHE, jobs=3)
    files = [Path(graph.graph["root"]) / graph.nodes[n]["file"] for n, d in graph.nodes(data=True) if d["kind"] == "File"]
    recorder = Recorder(files)

    class Plugin:
        def pytest_sessionstart(self, session):
            sys.setprofile(recorder)

        def pytest_sessionfinish(self, session, exitstatus):
            sys.setprofile(None)

    code = pytest.main(list(paths) + ["-q", "-p", "no:cacheprovider"], plugins=[Plugin()])
    rows = classify(graph, Index(graph), recorder.events)
    print(f"\n(c) pytest {' '.join(paths)} (exit {int(code)}) with the calls inside src/orionparser recorded")
    return report_calls(rows, show, "src/orionparser")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--project", action="append", help="one project folder (default: all of py_projects)")
    cli.add_argument("--orion", action="store_true", help="also resolve the imports of src/orionparser")
    cli.add_argument("--pytest", nargs="*", help="(c): run these tests under the recorder")
    cli.add_argument("--show", type=int, default=20)
    cli.add_argument("--one", help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    if args.one:
        print(json.dumps(run_one(args.one), ensure_ascii=False, default=list))
        return 0
    started = time.time()
    print(f"Python {sys.version.split()[0]}  oracle: importlib + getattr, sys.setprofile")
    projects = [Path(p) for p in args.project] if args.project else sorted(p for p in PROJECTS.iterdir() if p.is_dir())
    results = []
    for project in projects:
        done = subprocess.run([sys.executable, __file__, "--one", str(project)], capture_output=True, text=True,
                              encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        if done.returncode != 0:
            print(f"[FAIL] {project.name}: {done.stderr[-800:]}")
            results.append({"project": project.name, "modules": 0, "imports": [], "import_failures": [], "calls": [],
                            "error": True})
            continue
        results.append(json.loads(done.stdout.strip().splitlines()[-1]))
    failed = sum(1 for r in results if r.get("error"))
    print(f"\n(a) imports of {len(results)} projects ({sum(r['modules'] for r in results)} modules)")
    failed += report_imports(results, args.show)
    print(f"\n(b) calls while main() runs ({len(results)} projects)")
    rows = [dict(row, file=row["file"]) for r in results for row in r["calls"]]
    for r in results:
        bad = [row for row in r["calls"] if not row["ok"] or row.get("direct_wrong")]
        print(f"    {r['project']:<24} distinct calls {len(r['calls']):>3}  failing {len(bad)}")
    failed += report_calls(rows, args.show, "projects")
    if args.orion:
        from orionparser.graph.py_project import build_py_project
        graph = build_py_project(REPO / "src" / "orionparser", cache_dir=CACHE, jobs=3)
        imports, failures = check_imports(graph, [Path(r) for r in graph.graph["import_roots"]])
        print(f"\n(a') imports of src/orionparser ({len(graph.graph['modules'])} modules)")
        failed += report_imports([{"project": "orionparser", "imports": imports, "import_failures": failures}],
                                 args.show)
    if args.pytest is not None:
        failed += run_pytest(args.pytest or ["tests/core", "tests/analysis"], args.show)
    print(f"\nelapsed {time.time() - started:.1f}s  exit {1 if failed else 0}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
