"""The C backend: the command line's and the engine's side of the C property graph
(docs/specs/c-property-graph-spec.md §9, §10).  The analysis itself is in ``graph/c_*.py`` and ``languages/c/``."""
from __future__ import annotations

import argparse
import gc
import os
from pathlib import Path
import sys
import time
from typing import Any

from . import Analysis, Backend, Unit
from .legacy import analyze_legacy


def _encodable(text, fmt):
    """Text that UTF-8 can write: a byte of the source that is not UTF-8 (a Latin-1 file, kept as a surrogate escape
    U+DC80..U+DCFF, C spec §12.21.3) is written ``\\udcXX`` in JSON (the same string when read back) and ``\\xXX``
    in the other formats."""
    if not any("\udc80" <= c <= "\udcff" for c in text):
        return text
    form = "\\u%04x" if fmt == "json" else None
    return "".join((form % ord(c) if form else "\\x%02X" % (ord(c) - 0xDC00)) if "\udc80" <= c <= "\udcff" else c
                   for c in text)


_C_SUFFIXES = (".c", ".i")


def _project_calls(g) -> dict[str, Any]:
    """Defined functions and calls of a merged project graph (spec §7): resolved pairs and every edge."""
    from orionparser.graph import model as M

    nodes = g.nodes
    defined = sorted((d["file"], d["line"], n) for n, d in nodes(data=True)
                     if d["kind"] == M.FUNC and d.get("is_definition") and not d.get("in_system_header"))
    calls: list[list[str]] = []
    details: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, _, func in defined:
        name = nodes[func]["name"]
        stack = [func]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            children = []
            for order, (_, child, data) in enumerate(g.out_edges(node, data=True)):
                if data["layer"] == M.AST:
                    children.append((data["index"], order, child))
                elif data["layer"] == M.CALL_LAYER and nodes[node]["kind"] == M.CALL:
                    callee = nodes[child]
                    details.append({"caller": name, "callee": callee["name"], "certainty": data["certainty"],
                                    "line": nodes[node]["line"], "caller_file": nodes[func]["file"],
                                    "callee_file": callee["file"] if callee["kind"] == M.FUNC else None})
                    pair = [name, callee["name"]]
                    if data["certainty"] == M.CERTAIN and nodes[node]["resolved"] in M.RESOLVED_TO_FUNC \
                            and pair not in calls:
                        calls.append(pair)
                    elif data.get("resolution") == M.INDIRECT:
                        # a function-pointer candidate (§6.4): marked, so a reader of `calls` can tell it apart
                        details[-1].update(resolution=M.INDIRECT, complete=data["complete"])
                        if pair + [M.INDIRECT] not in calls:
                            calls.append(pair + [M.INDIRECT])
            stack.extend(child for _, _, child in sorted(children, reverse=True))
    return {"functions": list(dict.fromkeys(nodes[f]["name"] for _, _, f in defined)), "calls": calls,
            "call_details": details}


def _c_summary(path: Path, args: argparse.Namespace, root: Path, options: dict | None = None) -> dict[str, Any]:
    """call_tree / data_flow / symbols of one C file, read from its property graph (spec §9)."""
    from orionparser.graph import model as M
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit

    options = dict(options or {})
    include_dirs = options.pop("include_dirs", None)
    defines = options.pop("defines", None)
    from orionparser.graph.cache import load_or_build

    g = load_or_build(path, include_dirs=getattr(args, "include_dirs", ()) if include_dirs is None else include_dirs,
                      defines=getattr(args, "defines", ()) if defines is None else defines, root=root,
                      use_cache=not getattr(args, "no_cache", False), cache_dir=getattr(args, "cache_dir", None),
                      tolerant=not getattr(args, "strict", False),
                      **{k: v for k, v in options.items() if v and k != "tolerant"})
    _report_errors(g)
    nodes = g.nodes
    main = g.graph["main_file"]
    main_file = next(n for n, d in nodes(data=True) if d["kind"] == M.FILE and d["file"] == main)
    defined = sorted((d["index"], v) for _, v, d in g.out_edges(main_file, data=True)
                     if d["layer"] == M.AST and d.get("definition") and nodes[v]["file"] == main)
    owner: dict[str, str] = {}
    calls: list[list[str]] = []          # resolved calls only (direct / external / builtin)
    call_details: list[dict[str, Any]] = []   # every call edge: certainty direct / candidate / unresolved
    for _, func in defined:
        name = nodes[func]["name"]
        stack = [func]
        while stack:   # preorder over the ast layer, children by their index
            node = stack.pop()
            owner[node] = name
            children = []
            for order, (_, child, data) in enumerate(g.out_edges(node, data=True)):
                if data["layer"] == M.AST and child not in owner:
                    children.append((data["index"], order, child))
                elif data["layer"] == M.CALL_LAYER and nodes[node]["kind"] == M.CALL:
                    callee = nodes[child]["name"]
                    # §6.1/§8: the edge to Clang's implicit FunctionDecl (no declaration anywhere) is not resolved
                    certainty = M.UNRESOLVED_CALL if nodes[child].get("implicit") else data["certainty"]
                    call_details.append({"caller": name, "callee": callee, "certainty": certainty,
                                         "line": nodes[node]["line"]})
                    pair = [name, callee]
                    resolved = data["certainty"] == M.CERTAIN and nodes[node]["resolved"] in M.RESOLVED_TO_FUNC
                    if resolved and pair not in calls:
                        calls.append(pair)
                    elif data.get("resolution") == M.INDIRECT:
                        # a function-pointer candidate (§6.4): marked, so a reader of `calls` can tell it apart
                        call_details[-1].update(resolution=M.INDIRECT, complete=data["complete"])
                        if pair + [M.INDIRECT] not in calls:
                            calls.append(pair + [M.INDIRECT])
            stack.extend(child for _, _, child in sorted(children, reverse=True))

    def var_key(var: str) -> str:
        data = nodes[var]
        return data["name"] if data["role"] == "global" else f"{data['scope']}.{data['name']}"

    variables: dict[str, dict[str, Any]] = {}
    for var, data in nodes(data=True):
        if data["kind"] == M.VAR and data["role"] in ("global", "local", "param") and data["file"] == main \
                and not data.get("implicit"):
            entry = variables.setdefault(var_key(var), {"name": data["name"],
                                                        "scope": data["scope"] if data["role"] != "global" else "<file>",
                                                        "definitions": [], "usages": []})
            if data["role"] == "param" or any(d["layer"] == M.AST and d["role"] == "init"
                                              for _, _, d in g.out_edges(var, data=True)):
                entry["definitions"].append(data["line"])
    flows: list[list[str]] = []
    for use, var, data in g.edges(data=True):
        if data["layer"] != M.REF or nodes[var]["kind"] != M.VAR or nodes[var]["role"] not in ("global", "local", "param"):
            continue
        entry = variables.get(var_key(var))
        if entry is None:
            continue
        line = nodes[use]["line"]
        if data["access"] in ("write", "readwrite"):
            entry["definitions"].append(line)
        if data["access"] != "write":
            entry["usages"].append(line)
    for entry in variables.values():
        entry["definitions"] = sorted(set(entry["definitions"]))
        entry["usages"] = sorted(set(entry["usages"]))

    def read_vars(root_node: str) -> list[str]:
        found, stack = [], [root_node]
        while stack:
            node = stack.pop()
            for _, child, data in g.out_edges(node, data=True):
                if data["layer"] == M.AST:
                    stack.append(child)
                elif data["layer"] == M.REF and nodes[child]["kind"] == M.VAR and data["access"] != "write" \
                        and nodes[child]["role"] in ("global", "local", "param"):
                    found.append(var_key(child))
        return found

    for node, data in nodes(data=True):
        target = source = None
        if data["kind"] == M.OPE and data["type"] == "Assign" and node in owner:
            parts = {d["role"]: v for _, v, d in g.out_edges(node, data=True) if d["layer"] == M.AST}
            lhs = parts.get("lhs")
            refs = [v for _, v, d in g.out_edges(lhs, data=True) if d["layer"] == M.REF] if lhs else []
            if refs and nodes[refs[0]]["kind"] == M.VAR and nodes[refs[0]]["role"] in ("global", "local", "param"):
                target, source = var_key(refs[0]), parts.get("rhs")
        elif data["kind"] == M.VAR and node in owner and data["role"] == "local":
            source = next((v for _, v, d in g.out_edges(node, data=True) if d["layer"] == M.AST and d["role"] == "init"),
                          None)
            target = var_key(node)
        if target is not None and source is not None:
            for name in read_vars(source):
                flow = [name, target, owner.get(node, "<file>")]
                if flow not in flows:
                    flows.append(flow)

    def symbol(name: str, kind: str, scope: str, line: int, doc: str | None = None) -> dict[str, Any]:
        entry = {"name": name, "kind": kind, "scope": scope, "line": line}
        if doc:
            entry["docstring"] = doc
        return entry

    symbols = {"functions": [], "classes": [], "variables": [], "imports": []}
    for node, data in nodes(data=True):
        if data["file"] != main:
            continue
        if data["kind"] == M.FUNC and not data.get("builtin"):
            symbols["functions"].append(symbol(data["name"], "function", "<file>", data["line"], data["doc"]))
        elif data["kind"] == M.TYPE and data["category"] in ("struct", "union", "enum"):
            symbols["classes"].append(symbol(data["name"] or "<anonymous>", data["category"], "<file>", data["line"]))
        elif data["kind"] == M.VAR and data["role"] in ("global", "local", "param") and not data.get("implicit"):
            symbols["variables"].append(symbol(data["name"], "variable" if data["role"] != "param" else "parameter",
                                               "<file>" if data["role"] == "global" else data["scope"], data["line"]))
    for _, target, data in g.out_edges(main_file, data=True):
        if data["layer"] == M.INCLUDE:
            symbols["imports"].append(symbol(nodes[target]["file"], "include", "<file>", data["line"]))
    return {"functions": [nodes[f]["name"] for _, f in defined], "calls": calls, "call_details": call_details,
            "variables": variables, "flows": flows, "symbols": symbols,
            "preprocessor": g.graph.get("preprocessor", {}), "graph": g}


def _pick_symbol(g, symbol, file):
    """(symbol, file, warnings): ``a.c::helper`` or --file pick the file; with several definitions of the
    name and no file, the external-linkage one is used and every candidate is listed in a warning."""
    from orionparser.graph import model as M

    if symbol and "::" in symbol and file is None:
        file, symbol = symbol.rsplit("::", 1)
    if not symbol:
        return symbol, file, []
    found = [d for _, d in g.nodes(data=True) if d["kind"] == M.FUNC and d["name"] == symbol and d.get("is_definition")]
    if file is not None:
        wanted = os.path.normcase(str(file).replace("\\", "/"))
        matching = [d for d in found if os.path.normcase(d["file"].replace("\\", "/")).endswith(wanted)]
        file = matching[0]["file"] if matching else file
        return symbol, file, []
    if len(found) <= 1:
        return symbol, None, []
    chosen = sorted(found, key=lambda d: (d.get("storage") == "static", d["file"], d["line"]))[0]
    where = ", ".join(f"{d['file']}:{d['line']}" + (" (static)" if d.get("storage") == "static" else "")
                      for d in sorted(found, key=lambda d: (d["file"], d["line"])))
    return symbol, chosen["file"], [{"level": "warn",
                                     "message": f"{symbol} の定義が {len(found)} 個ある: {where}。{chosen['file']}:"
                                                f"{chosen['line']} を使った (--file か ファイル::{symbol} で選べる)"}]


def _c_cli_options(args):
    """The C preprocessor options of the command line other than -I / -D (as analyze_c_unit takes them)."""
    found = {"undefines": getattr(args, "undefines", None), "system_include_dirs": getattr(args, "isystem", None),
             "quote_dirs": getattr(args, "iquote", None), "after_dirs": getattr(args, "idirafter", None),
             "forced_includes": getattr(args, "include", None), "imacros": getattr(args, "imacros", None),
             "standard": getattr(args, "std", None), "tolerant": not getattr(args, "strict", False),
             "lenient": getattr(args, "lenient", False)}
    return {k: v for k, v in found.items() if v}


def _report_errors(g):
    """Tolerant mode (spec §13): one warning line per range that could not be analyzed, on stderr."""
    for error in g.graph.get("errors", ()):
        where = f"{error['file']}:{error['line']}:{error['col']}"
        print(f"[WARN] {where}: {error['message']} ({error['stage']}, {error['granularity']}"
              + (f", in {error['function']}" if error.get("function") else "") + ")", file=sys.stderr)
    # (a name taken for a type is one of the errors above: "assumed type name 'x'")


def add_c_options(command):
    command.add_argument("-U", dest="undefines", action="append", default=[], metavar="NAME",
                         help="C: undefine a macro (applied before every -D, as the preprocessor does)")
    command.add_argument("-std", "--std", dest="std", metavar="STD", help="C: language standard (c17, gnu11, c89 …)")
    command.add_argument("-iquote", dest="iquote", action="append", default=[], metavar="DIR",
                         help='C: search DIR for #include "..." only')
    command.add_argument("-isystem", dest="isystem", action="append", default=[], metavar="DIR",
                         help="C: system header directory (searched after -I)")
    command.add_argument("-idirafter", dest="idirafter", action="append", default=[], metavar="DIR",
                         help="C: directory searched after the system directories")
    command.add_argument("-include", dest="include", action="append", default=[], metavar="FILE",
                         help="C: process FILE first, as if #included")
    command.add_argument("-imacros", dest="imacros", action="append", default=[], metavar="FILE",
                         help="C: take the macros of FILE (its output is discarded)")
    command.add_argument("--lenient", action="store_true",
                         help="C: accept C89 code as Clang's lenient tier does (-ffreestanding -Wno-error=implicit-int "
                              "-Wno-error=implicit-function-declaration -Wno-error=return-type "
                              "-Wno-error=int-conversion -Wno-error=incompatible-pointer-types): implicit int, "
                              "implicit function declarations, mismatched returns, no checks on main (default: "
                              "reject them, as Clang 18 does by default)")
    command.add_argument("--strict", action="store_true",
                         help="C: fail on the first syntax / preprocessing error (default: skip what cannot be "
                              "analyzed, warn on stderr and continue)")


def graph_command(args: argparse.Namespace) -> None:
    """Draw one figure of a C file, or of a whole project, from its property graph (spec §7, §8, §9)."""
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.render import render
    from orionparser.graph.views import ViewError, build_view
    from orionparser.languages.c.source_map import analyze_c_unit

    from orionparser.graph.cache import load_or_build

    if args.kind == "classgraph":
        print("Error: --kind classgraph は Python 専用(C の構造体の図は --kind structgraph)", file=sys.stderr)
        raise SystemExit(1)
    path = Path(args.path)
    if path.is_file() and path.suffix not in (".c", ".i", ".h") and path.name != "compile_commands.json":
        print(f"Error: {path} は対応していない言語のファイル ({path.suffix or '拡張子なし'}): orion-parser graph は "
              "C (.c / .i / .h、フォルダ、compile_commands.json) だけを扱う", file=sys.stderr)
        raise SystemExit(1)
    failed = []
    use_cache = not getattr(args, "no_cache", False)
    cache_dir = getattr(args, "cache_dir", None)

    def single(source, defines):
        """One file's graph (through the cache); exit code 1 with the message if it cannot be built."""
        try:
            built = load_or_build(source, include_dirs=args.include_dirs, defines=defines, root=source.parent,
                                  **_c_cli_options(args),
                                  use_cache=use_cache, cache_dir=cache_dir)
        except (ValueError, OSError) as error:
            print(f"[FAIL] {source}: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        _report_errors(built)
        return built

    baseline = None
    if path.is_dir() or path.name == "compile_commands.json" or getattr(args, "project", False):
        from orionparser.graph.project import build_project, failed_units
        if not path.exists():
            print(f"Error: {path} not found", file=sys.stderr)
            raise SystemExit(1)
        g = build_project(path if path.is_dir() or path.name == "compile_commands.json" else [path],
                          include_dirs=args.include_dirs, defines=args.defines, jobs=getattr(args, "jobs", 1),
                          **_c_cli_options(args),
                          use_cache=use_cache, cache_dir=cache_dir)
        failed = failed_units(g)
        for unit in failed:
            print(f"[FAIL] {unit['file']}: {unit['error']}", file=sys.stderr)
        _report_errors(g)
        if not g.graph["units"]:
            print(f"Error: {path} に解析する C ファイル (.c) が無い", file=sys.stderr)
            raise SystemExit(1)
        if not any(not unit.get("error") for unit in g.graph["units"]):
            print(f"Error: {path} のどの翻訳単位も解析できなかった", file=sys.stderr)
            raise SystemExit(1)
    else:
        if not path.is_file():
            print(f"Error: {path} not found", file=sys.stderr)
            raise SystemExit(1)
        if getattr(args, "compare_define", None):
            # two configurations of one file: baseline = -D only, compared = -D plus --compare-define
            baseline = single(path, args.defines)
            g = single(path, list(args.defines) + list(args.compare_define))
        elif getattr(args, "all_variants", False):
            # the all-branch graph (spec §12.12): every analyzable #if branch of the file and its user headers
            from orionparser.graph.variants import build_all_variants
            try:
                g = build_all_variants(path, include_dirs=args.include_dirs, defines=args.defines, root=path.parent,
                                       **_c_cli_options(args))
            except (ValueError, OSError) as error:
                print(f"[FAIL] {path}: {error}", file=sys.stderr)
                raise SystemExit(1) from error
        else:
            g = single(path, args.defines)
    if getattr(args, "baseline_file", None):
        old = Path(args.baseline_file)
        if not old.is_file():
            print(f"Error: {old} not found", file=sys.stderr)
            raise SystemExit(1)
        baseline = single(old, args.defines)
    options = {"depth": args.depth, "caller_depth": args.caller_depth, "scope": args.scope,
               "labels": getattr(args, "labels", "source")}
    if getattr(args, "all_variants", False) and args.kind == "flowchart":
        options["variants"] = "all"
    symbol, file, notes = _pick_symbol(g, args.symbol, getattr(args, "file", None))
    try:
        view = build_view(g, args.kind, symbol, file=file, baseline=baseline, **options)
    except ViewError as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    # project warnings (ODR, skipped configurations …) and the choice among same-named symbols
    view.setdefault("warnings", [])
    view["warnings"] += notes + [{"level": w["level"], "message": w["message"]} for w in g.graph.get("warnings", ())]
    text = _encodable(render(view, args.format), args.format)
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


def list_command(args: argparse.Namespace) -> None:
    """List what a C file or project declares (functions, globals, macros, typedefs, structs, enums, includes, calls)."""
    from orionparser.graph.cache import load_or_build
    from orionparser.graph.lists import KINDS, ListError, build_rows, render_rows

    path = Path(args.path)
    if not path.exists():
        print(f"Error: {path} not found", file=sys.stderr)
        raise SystemExit(1)
    if path.is_file() and path.suffix not in (".c", ".i", ".h") and path.name != "compile_commands.json":
        print(f"Error: {path} は対応していない言語のファイル ({path.suffix or '拡張子なし'}): orion-parser list は "
              "C (.c / .i / .h、フォルダ、compile_commands.json) だけを扱う", file=sys.stderr)
        raise SystemExit(1)
    use_cache = not getattr(args, "no_cache", False)
    cache_dir = getattr(args, "cache_dir", None)
    failed = []
    if path.is_dir() or path.name == "compile_commands.json" or getattr(args, "project", False):
        from orionparser.graph.project import build_project, failed_units
        g = build_project(path if path.is_dir() or path.name == "compile_commands.json" else [path],
                          include_dirs=args.include_dirs, defines=args.defines, jobs=getattr(args, "jobs", 1),
                          **_c_cli_options(args), use_cache=use_cache, cache_dir=cache_dir)
        failed = failed_units(g)
        for unit in failed:
            print(f"[FAIL] {unit['file']}: {unit['error']}", file=sys.stderr)
        _report_errors(g)
        if not g.graph["units"]:
            print(f"Error: {path} に解析する C ファイル (.c) が無い", file=sys.stderr)
            raise SystemExit(1)
        if not any(not unit.get("error") for unit in g.graph["units"]):
            print(f"Error: {path} のどの翻訳単位も解析できなかった", file=sys.stderr)
            raise SystemExit(1)
    else:
        try:
            g = load_or_build(path, include_dirs=args.include_dirs, defines=args.defines, root=path.parent,
                              **_c_cli_options(args), use_cache=use_cache, cache_dir=cache_dir)
        except (ValueError, OSError) as error:
            print(f"[FAIL] {path}: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        _report_errors(g)
    try:
        rows = build_rows(g, args.kind, include_system=args.include_system)
        text = _encodable(render_rows(rows, args.format), args.format)
    except ListError as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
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


def _disk_cache():
    """orionparser.graph.cache when it is installed (it is optional), else None."""
    try:
        from orionparser.graph import cache
    except ImportError:
        return None
    return cache if hasattr(cache, "load_or_build") else None


def engine_graph(server, rel: str, path: Path, defines: tuple[str, ...]):
    """The graph of one file (cached by path, defines and mtime); analysis failures raise -32001."""
    from orionparser.engine.server import analysis_error
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit

    started = time.perf_counter()
    try:
        mtime = path.stat().st_mtime_ns
        hit = server._graphs.get((rel, defines))
        if hit and hit[0] == mtime:
            server._last.append({"file": rel, "cache": "memory",
                               "seconds": round(time.perf_counter() - started, 4)})
            return hit[1]
        if tuple(defines) != tuple(server.defines):
            # another configuration (graph/build variants): through the one entry point
            # graph.variants.graph_for_config (taken from the all-branch graph when it can be, else
            # preprocessed again; stats.graphs[].variants_source says which)
            full, note = all_branch_graph(server, rel, path, mtime)
            if full is not None:
                from orionparser.graph.variants import graph_for_config
                graph = graph_for_config(full, list(defines))
                server._graphs[(rel, defines)] = (mtime, graph)
                record = {"file": rel, "cache": "all-branch", "variants_source": graph.graph["variants_source"],
                          "seconds": round(time.perf_counter() - started, 4)}
                if graph.graph.get("variants_reason"):
                    record["variants_reason"] = graph.graph["variants_reason"][:200]
                server._last.append(record)
                return graph
            server._variant_note = note
        disk = _disk_cache() if server.use_cache else None
        if disk is not None:          # layer 2: the on-disk cache (headers are checked by it)
            graph = disk.load_or_build(path, include_dirs=server.include_dirs, defines=defines, root=server.root,
                                       cache_dir=server.cache_dir, use_cache=True, tolerant=not server.strict)
            layer = "disk" if (graph.graph.get("cache") or {}).get("hit") else "miss"
        else:
            unit = analyze_c_unit(path, include_dirs=server.include_dirs, defines=defines, root=server.root,
                                  tolerant=not server.strict)
            graph = build_c_graph(unit, root=server.root)
            layer = "miss"
    except (ValueError, OSError) as error:
        raise analysis_error(rel, error) from error
    server._graphs[(rel, defines)] = (mtime, graph)
    gc.collect()
    gc.freeze()    # the cached graph is long-lived: keep it out of later collections (sqlite3.c: ~1M objects)
    record = {"file": rel, "cache": layer, "seconds": round(time.perf_counter() - started, 4)}
    if tuple(defines) != tuple(server.defines):
        record["variants_source"] = "repreprocessed"
        note = getattr(server, "_variant_note", None)
        if note:
            record["variants_reason"] = note
    server._variant_note = None
    server._last.append(record)
    return graph


def all_branch_graph(server, rel, path, mtime):
    """(the file's all-branch graph, None), or (None, why there is none)."""
    try:
        from orionparser.graph.variants import build_all_variants
        from orionparser.languages.c.preprocess import OrionCpp, select_preprocessor
    except ImportError:
        return None, "全分岐グラフが使えない"
    if not isinstance(select_preprocessor(), OrionCpp):
        return None, "全分岐グラフは組込みの前処理系でだけ作る"
    cache = server.__dict__.setdefault("_all_branches", {})
    hit = cache.get(rel)
    if hit is None or hit[0] != mtime:
        default = server.graph_of(rel, tuple(server.defines))       # cached; its size decides
        if default.number_of_nodes() > server.ALL_BRANCH_MAX_NODES:
            return None, f"ノード数 {default.number_of_nodes()} の大きなファイルは全分岐グラフを作らない"
        try:
            full = build_all_variants(path, include_dirs=server.include_dirs, defines=list(server.defines),
                                      root=server.root, max_runs=64)
        except (ValueError, OSError) as error:
            return None, f"全分岐グラフを作れない: {str(error)[:160]}"
        cache[rel] = hit = (mtime, full)
    return hit[1], None


class CAnalysis(Analysis):
    """``analyze`` of C files: each file from its graph, a folder's calls from the merged project graph."""

    def __init__(self, args, files) -> None:
        super().__init__()
        self.args = args
        path = Path(args.path)
        self.root = path if path.is_dir() else path.parent
        self.graphs = []
        self.options: dict[str, dict] = {}
        if path.is_dir() and any(f.suffix in _C_SUFFIXES for f in files):
            # per-file flags of the folder's compile_commands.json (if any), plus -I / -D of the command line
            from orionparser.graph.project import collect_units
            units, _, _ = collect_units(path, getattr(args, "include_dirs", ()), getattr(args, "defines", ()),
                                        **_c_cli_options(args))
            self.options = {os.path.normcase(str(p.absolute())): options for p, options in units}

    def analyze(self, f, want_ct, want_df, want_sym):
        if f.suffix not in _C_SUFFIXES:
            return analyze_legacy(f, self.args, want_ct, want_df, want_sym)
        try:
            summary = _c_summary(f, self.args, self.root, self.options.get(os.path.normcase(str(f.absolute()))))
        except (ValueError, OSError) as error:
            self.failures += 1
            print(f"[FAIL] {f}: {error}", file=sys.stderr)
            return None
        output = {"file": str(f), "preprocessor": summary["preprocessor"]}
        unit = Unit(output)
        if want_ct:
            output["call_tree"] = {"functions": summary["functions"], "calls": summary["calls"],
                                   "call_details": summary["call_details"]}
        self.graphs.append(summary["graph"])
        if summary["graph"].graph.get("errors"):
            output["errors"] = summary["graph"].graph["errors"]     # tolerant mode: what was skipped (spec §13)
        if want_df:
            output["data_flow"] = {"variables": summary["variables"], "flows": summary["flows"]}
            unit.variables, unit.flows = summary["variables"], summary["flows"]
        if want_sym:
            output["symbols"] = summary["symbols"]
        return unit

    def finish(self):
        if not self.graphs:
            return None
        # from the merged project graph (spec §7), so a call reaches the definition in its own file
        from orionparser.graph.project import merge_graphs
        return _project_calls(merge_graphs(self.graphs))


class CBackend(Backend):
    graph_suffixes = (".c", ".i", ".h")
    view_kinds = ("calltree", "flowchart", "dfd", "structgraph")
    engine_kinds = ("flowchart", "calltree", "dfd", "structgraph")

    @property
    def list_kinds(self):
        from orionparser.graph.lists import CHOICES
        return CHOICES

    def add_arguments(self, command, parser):
        add_c_options(parser)

    def graph_command(self, args):
        graph_command(args)

    def list_command(self, args):
        list_command(args)

    def analysis(self, args, files):
        return CAnalysis(args, files)

    def engine_initialize(self, server):
        from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

        try:
            server.preprocessor = select_preprocessor().info()
            if server.preprocessor.get("warning"):          # orion-cpp without a target profile
                server.warnings.append(server.preprocessor["warning"])
            if server.preprocessor.get("note"):             # orion-cpp with the built-in target
                server.warnings.append(server.preprocessor["note"])
        except PreprocessorNotFound as error:
            server.preprocessor = None
            server.warnings.append(f"前処理系が見つからない(.c は解析できない、.i は可): {error}")

    def engine_graph(self, server, rel, path, defines):
        return engine_graph(server, rel, path, defines)

    def engine_merge(self, graphs):
        from orionparser.graph.project import merge_graphs
        return merge_graphs(graphs)

    def engine_view(self, graph, kind, symbol, **options):
        from orionparser.graph.views import build_view
        return build_view(graph, kind, symbol, **options)

    def engine_list(self, server, kind, names, include_system=False):
        from orionparser.engine.server import INVALID_PARAMS, RpcError
        from orionparser.graph.lists import ListError, build_rows, columns_of
        from orionparser.graph.project import merge_graphs

        graphs = [server.graph_of(name) for name in names]
        graph = graphs[0] if len(graphs) == 1 else merge_graphs(graphs)
        try:
            rows = build_rows(graph, kind, include_system=include_system)
        except ListError as error:
            raise RpcError(INVALID_PARAMS, str(error), {"kind": "unknown-kind"}) from error
        result = {"kind": kind, "files": names, "columns": columns_of(rows), "rows": rows}
        if graph.graph.get("errors"):
            result["errors"] = graph.graph["errors"]
        return result

    def engine_cache_info(self, server):
        disk = _disk_cache()
        info: dict[str, Any] = {"memory": True, "disk": bool(disk is not None and server.use_cache)}
        if disk is not None:
            info["dir"] = str(server.cache_dir or disk.default_cache_dir())
        return info

    def engine_invalidate(self, server, path):
        disk = _disk_cache()
        if disk is None:
            return None
        return disk.invalidate(path, cache_dir=server.cache_dir)
