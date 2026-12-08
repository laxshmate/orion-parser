"""The Python side of the command line (python-property-graph-spec.md §14.5).

``cli.py`` hands over with a few lines:

* ``orion-parser graph`` → ``wants_python(args)`` / ``cmd_graph_python(args)``: a ``.py`` / ``.pyi`` file, a
  folder holding ``.py`` files and no C file, or ``--lang python``;
* ``orion-parser analyze`` on ``.py`` files reads the property graph by default (``py_legacy.analyze_python_file``:
  the legacy keys and shapes, made from the graph); ``--engine legacy`` (or ``ORION_PY_ENGINE=legacy``) keeps
  the legacy analysis.  ``analyze_python`` below is the earlier graph summary (kept for callers of it).
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

PY_SUFFIXES = (".py", ".pyi")
C_SUFFIXES = (".c", ".i", ".h")
ENGINE_ENV = "ORION_PY_ENGINE"


# =============================================================================================
# graph
# =============================================================================================
def wants_python(args):
    """Should ``orion-parser graph`` take the Python path?"""
    lang = getattr(args, "lang", None) or "auto"
    if lang != "auto":
        return lang == "python"
    path = Path(args.path)
    if path.is_file():
        return path.suffix in PY_SUFFIXES
    if path.is_dir():
        from .py_project import collect_files

        files, _ = collect_files(path)
        if not files:
            return False
        return not any(p.suffix in C_SUFFIXES for p in path.rglob("*") if p.is_file()
                       and not any(part.startswith(".") or part in ("__pycache__",) for part in p.parts))
    return False


def _fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def _python_graph(path, args, use_cache, cache_dir):
    """(graph, failed units) of a file (with its folder as the import root) or a folder (a project)."""
    from .py_project import build_py_project, failed_units

    if not path.exists():
        _fail(f"{path} not found")
    target = path if path.is_dir() else [path]
    try:
        g = build_py_project(target, jobs=max(1, getattr(args, "jobs", 1) or 1), use_cache=use_cache,
                             cache_dir=cache_dir)
    except (ValueError, OSError) as error:
        print(f"[FAIL] {path}: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    failed = failed_units(g)
    for unit in failed:
        print(f"[FAIL] {unit['file']}: {unit['error']}", file=sys.stderr)
    if not any(d["kind"] == "File" for _, d in g.nodes(data=True)):
        _fail(f"{path} に解析できる Python ファイル (.py) が無い")
    return g, failed


def cmd_graph_python(args):
    """``orion-parser graph`` for Python: one figure of a file or a project."""
    from .py_views import build_py_view
    from .render import render
    from .views import ViewError

    if args.kind == "structgraph":
        _fail("--kind structgraph は C 専用(Python のクラスの図は --kind classgraph)")
    for flag in ("all_variants", "compare_define", "include_dirs", "defines"):
        if getattr(args, flag, None):
            _fail(f"--{flag.replace('_', '-')} は C 専用(Python では使えない)")
    use_cache = not getattr(args, "no_cache", False)
    cache_dir = getattr(args, "cache_dir", None)
    path = Path(args.path)
    g, failed = _python_graph(path, args, use_cache, cache_dir)
    baseline = None
    if getattr(args, "baseline_file", None):
        old = Path(args.baseline_file)
        if not old.is_file():
            _fail(f"{old} not found")
        baseline, _ = _python_graph(old, args, use_cache, cache_dir)
    symbol = args.symbol
    file = getattr(args, "file", None)
    if symbol and "::" in symbol and file is None:
        file, symbol = symbol.rsplit("::", 1)
    if file is None and path.is_file() and baseline is None:
        file = None          # one file: every node is in it
    options = {"depth": args.depth, "caller_depth": args.caller_depth, "scope": getattr(args, "scope", None),
               "line": getattr(args, "line", None)}
    try:
        view = build_py_view(g, args.kind, symbol, file=file, baseline=baseline, **options)
    except ViewError as error:
        _fail(str(error))
    view.setdefault("warnings", [])
    view["warnings"] += [{"level": w.get("level", "warn"), "message": w["message"]} for w in g.graph.get("warnings", ())]
    text = render(view, args.format)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"Output written to {out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(text)
    if failed:
        raise SystemExit(1)


def cmd_list_python(args):
    """``orion-parser list`` for Python: the functions / classes / globals / imports / calls of a file or project."""
    from .lists import ListError
    from .py_lists import build_py_rows, render_py_rows

    for flag in ("include_dirs", "defines", "undefines", "isystem", "iquote", "idirafter", "include", "imacros",
                 "std"):
        if getattr(args, flag, None):
            _fail(f"--{flag.replace('_', '-')} は C 専用(Python では使えない)")
    path = Path(args.path)
    g, failed = _python_graph(path, args, not getattr(args, "no_cache", False), getattr(args, "cache_dir", None))
    try:
        rows = build_py_rows(g, args.kind)
        text = render_py_rows(rows, args.format)
    except ListError as error:
        _fail(str(error))
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="")
        print(f"Output written to {out} ({len(rows)} rows)")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(text)
    if failed:
        raise SystemExit(1)


# =============================================================================================
# analyze --engine graph
# =============================================================================================
def engine_of(args):
    return getattr(args, "engine", None) or os.environ.get(ENGINE_ENV) or "graph"


def analyze_python(path, args, want_ct=True, want_df=True, want_sym=True):
    """The ``analyze`` output of one Python file read from its property graph (same keys as the legacy
    analysis; lines are real; ``call_details`` lists every call with its certainty)."""
    from . import model as M
    from .py_cache import load_or_build
    from .py_views import _Index

    path = Path(path)
    g = load_or_build(path, root=path.parent, use_cache=not getattr(args, "no_cache", False),
                      cache_dir=getattr(args, "cache_dir", None))
    ix = _Index(g)
    output = {"file": str(path), "engine": "graph"}
    scope_name = {}
    for node, data in g.nodes(data=True):
        if data["kind"] == M.FILE:
            scope_name["<module>#1"] = "<module>"
        elif data.get("scope_key") and not data.get("copy_of"):
            scope_name[data["scope_key"]] = data.get("qualname") or data.get("name")
    funcs = [n for n in ix.scopes((M.FUNC,)) if not g.nodes[n].get("is_lambda")]
    if want_ct:
        calls, details = [], []
        seen = set()
        for node in ix.scopes((M.FILE, M.FUNC)):
            caller = ix.name_of(node)
            if g.nodes[node].get("is_lambda"):
                continue
            from .py_views import _calls_of
            for call in _calls_of(ix, node):
                data = g.nodes[call]
                edges = ix.out.get((call, M.CALL_LAYER), [])
                targets = [(t, e) for t, e in edges if e.get("via") != "argument"]
                if not targets:
                    callee = data.get("callee_name") or data.get("callee")
                    details.append({"caller": caller, "callee": callee, "certainty": "direct",
                                    "resolved": data.get("resolved"), "line": data["line"]})
                    if (caller, callee) not in seen:
                        seen.add((caller, callee))
                        calls.append([caller, callee])
                    continue
                for target, edge in targets:
                    tdata = g.nodes[target]
                    name = tdata.get("qualname") or tdata.get("name")
                    certainty = edge.get("certainty")
                    if tdata["kind"] == M.UNRESOLVED:
                        certainty = "unresolved"
                    details.append({"caller": caller, "callee": name, "certainty": certainty,
                                    "resolved": data.get("resolved"), "line": data["line"]})
                    if certainty == M.CERTAIN and (caller, name) not in seen:
                        seen.add((caller, name))
                        calls.append([caller, name])
        output["call_tree"] = {"functions": [ix.name_of(f) for f in funcs], "calls": calls, "call_details": details}
    if want_df:
        variables, flows = {}, []
        for node, data in g.nodes(data=True):
            if data["kind"] != M.VAR or data.get("binding") is None:
                continue
            scope = scope_name.get(data.get("scope"), data.get("scope", ""))
            key = f"{scope}.{data['name']}"
            defs, uses = [], []
            for use, edge in ix.into.get((node, M.REF), []):
                access = edge.get("access", "read")
                line = g.nodes[use]["line"]
                if access in ("write", "readwrite", "del", "annotate"):
                    defs.append(line)
                if access in ("read", "readwrite", "call"):
                    uses.append(line)
            if data.get("role") == "param":
                defs.insert(0, data["line"])
            variables[key] = {"name": data["name"], "scope": scope, "role": data.get("role"),
                              "definitions": sorted(defs), "usages": sorted(uses)}
        for u, v, edge in g.edges(data=True):
            if edge["layer"] == M.DFG and g.nodes[u]["kind"] == M.USE and g.nodes[v]["kind"] == M.USE:
                flows.append({"variable": g.nodes[u]["name"], "from": g.nodes[u]["line"], "to": g.nodes[v]["line"]})
        flows.sort(key=lambda f: (f["from"], f["to"], f["variable"]))
        output["data_flow"] = {"variables": variables, "flows": flows}
    if want_sym:
        symbols = {"functions": [], "classes": [], "variables": [], "imports": []}
        for node in funcs:
            data = g.nodes[node]
            parent = data["qualname"].rsplit(".", 1)[0] if "." in data["qualname"] else "<module>"
            item = {"name": data["name"], "kind": "function", "scope": parent, "line": data["line"]}
            if data.get("doc"):
                item["docstring"] = data["doc"]
            symbols["functions"].append(item)
        for node in ix.scopes((M.TYPE,)):
            data = g.nodes[node]
            parent = data["qualname"].rsplit(".", 1)[0] if "." in data["qualname"] else "<module>"
            symbols["classes"].append({"name": data["name"], "kind": "class", "scope": parent, "line": data["line"],
                                       "bases": list(data.get("bases") or ())})
        for node, data in g.nodes(data=True):
            if data["kind"] == M.VAR and data.get("binding") is not None and data.get("role") in (
                    "local", "global", "cell", "classvar") and \
                    not any(b["kind"] in ("def", "class", "import") for b in data.get("bindings") or ()):
                if not data.get("bindings"):
                    continue
                symbols["variables"].append({"name": data["name"], "kind": "variable",
                                             "scope": scope_name.get(data.get("scope"), data.get("scope")),
                                             "line": data["line"]})
            elif data["kind"] == "Import":
                symbols["imports"].append({"text": data.get("text", ""), "line": data["line"]})
        symbols["variables"].sort(key=lambda v: (v["line"], v["name"]))
        symbols["imports"].sort(key=lambda v: v["line"])
        output["symbols"] = symbols
    return output
