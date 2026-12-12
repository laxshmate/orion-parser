"""CLI entry point for OrionParser."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from orionparser.registry import get_language, get_pipeline, supported_extensions



def _encodable(text, fmt):
    """Text that UTF-8 can write: a byte of the source that is not UTF-8 (a Latin-1 file, kept as a surrogate escape
    U+DC80..U+DCFF, C spec §12.21.3) is written ``\\udcXX`` in JSON (the same string when read back) and ``\\xXX``
    in the other formats."""
    if not any("\udc80" <= c <= "\udcff" for c in text):
        return text
    form = "\\u%04x" if fmt == "json" else None
    return "".join((form % ord(c) if form else "\\x%02X" % (ord(c) - 0xDC00)) if "\udc80" <= c <= "\udcff" else c
                   for c in text)


def _collect_files(path: Path) -> list[Path]:
    """Resolve path to a list of parseable files."""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(f for f in path.rglob("*") if get_language(f) and f.is_file())
    print(f"Error: {path} not found", file=sys.stderr)
    sys.exit(1)


def _pipeline(path, args):
    return get_pipeline(path, typescript_options=getattr(args, "tsconfig", None),
                        c_includes=getattr(args, "include_dirs", ()), c_defines=getattr(args, "defines", ()),
                        ast_shape=getattr(args, "ast_shape", "estree"))


def _null_non_finite(tree) -> None:
    """JSON has no Infinity: a numeric literal such as 1e999 gets `value: null`, as JSON.stringify writes it."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                    node[key] = None
                elif isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                    node[index] = None
                elif isinstance(value, (dict, list)):
                    stack.append(value)


def cmd_parse(args: argparse.Namespace) -> None:
    """Parse file(s) and display the AST."""
    files = _collect_files(Path(args.path))

    structured = args.json or args.output
    entries = []
    failures = 0
    for file in files:
        result = _pipeline(file, args).analyze_file(file)
        if not result.success:
            failures += 1
        if structured:
            entry = {"file": str(file), "success": result.success, "ast": result.ast}
            if not result.success:
                entry["errors"] = result.errors
                for error in result.errors or ["parse failed"]:
                    print(f"{file}: {error}", file=sys.stderr)
            entries.append(entry)
        else:
            _print_result(result)

    if structured:
        payload = entries[0]["ast"] if len(entries) == 1 else entries
        _null_non_finite(payload)
        from orionparser.graph.py_deep import dumps_deep   # deep trees too (python spec §14.9)
        text = dumps_deep(payload, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"Output written to {out}")
        else:
            print(text)
    elif len(files) > 1:
        print(f"\n{len(files) - failures}/{len(files)} files parsed successfully")
    if failures:
        raise SystemExit(1)


def cmd_tokens(args: argparse.Namespace) -> None:
    """Tokenize file(s) and display tokens."""
    files = _collect_files(Path(args.path))

    for f in files:
        pipeline = _pipeline(f, args)
        try:
            tokens = pipeline.tokenize(pipeline.preprocess_file(f))
        except (ValueError, OSError) as error:
            raise SystemExit(f"{f}: {error}") from error

        if len(files) > 1:
            print(f"--- {f} ---")

        if args.json:
            print(json.dumps(tokens, indent=2))
        else:
            for tok in tokens:
                print(f"{tok.get('type', '?'):20s} {tok.get('value', '')!r}")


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


def cmd_analyze(args: argparse.Namespace) -> None:
    """Analyze file(s): call tree, data flow, symbols."""
    files = _collect_files(Path(args.path))
    c_root = Path(args.path) if Path(args.path).is_dir() else Path(args.path).parent
    c_failures = 0
    c_graphs = []
    c_options: dict[str, dict] = {}
    if Path(args.path).is_dir() and any(f.suffix in _C_SUFFIXES for f in files):
        # per-file flags of the folder's compile_commands.json (if any), plus -I / -D of the command line
        from orionparser.graph.project import collect_units
        units, _, _ = collect_units(Path(args.path), getattr(args, "include_dirs", ()), getattr(args, "defines", ()),
                                    **_c_cli_options(args))
        c_options = {os.path.normcase(str(p.absolute())): options for p, options in units}
    want_ct = args.call_tree or args.all or not (args.call_tree or args.data_flow or args.symbols)
    want_df = args.data_flow or args.all or not (args.call_tree or args.data_flow or args.symbols)
    want_sym = args.symbols or args.all or not (args.call_tree or args.data_flow or args.symbols)

    all_output: list[dict[str, Any]] = []
    # For cross-file merge
    all_functions: list[str] = []
    all_calls: list[list[str]] = []
    all_variables: dict[str, Any] = {}
    all_flows: list[Any] = []
    py_project = None          # Python: the folder's merged property graph (built at the first .py file)
    py_call_details: list[Any] = []

    for f in files:
        if f.suffix in _C_SUFFIXES:
            try:
                summary = _c_summary(f, args, c_root, c_options.get(os.path.normcase(str(f.absolute()))))
            except (ValueError, OSError) as error:
                c_failures += 1
                print(f"[FAIL] {f}: {error}", file=sys.stderr)
                continue
            output = {"file": str(f), "preprocessor": summary["preprocessor"]}
            if want_ct:
                output["call_tree"] = {"functions": summary["functions"], "calls": summary["calls"],
                                       "call_details": summary["call_details"]}
            c_graphs.append(summary["graph"])
            if summary["graph"].graph.get("errors"):
                output["errors"] = summary["graph"].graph["errors"]     # tolerant mode: what was skipped (spec §13)
            if want_df:
                output["data_flow"] = {"variables": summary["variables"], "flows": summary["flows"]}
                all_variables.update(summary["variables"])
                all_flows = all_flows + summary["flows"]
            if want_sym:
                output["symbols"] = summary["symbols"]
            all_output.append(output)
            continue
        if f.suffix == ".py" and getattr(args, "engine", "graph") == "graph":
            # Python: the legacy keys and shapes made from the property graph (graph/py_legacy.py); a folder's
            # files are read from its merged graph (imports resolved across files)
            from orionparser.graph import py_legacy
            if py_project is None:
                py_project = py_legacy.project_graph(args.path, files) or False
            output = py_legacy.analyze_python_file(f, want_ct, want_df, want_sym, project=py_project or None)
            all_output.append(output)
            if want_ct:
                all_functions = all_functions + output["call_tree"]["functions"]
                all_calls = all_calls + output["call_tree"]["calls"]
                py_call_details = py_call_details + output["call_tree"]["call_details"]
            if want_df:
                all_variables.update(output["data_flow"]["variables"])
                all_flows = all_flows + output["data_flow"]["flows"]
            continue
        pipeline = _pipeline(f, args)
        result = pipeline.analyze_file(f)
        if not result.ast:
            print(f"[FAIL] {f}: parse failed", file=sys.stderr)
            continue

        output: dict[str, Any] = {"file": str(f)}

        if want_ct:
            from orionparser.analysis.call_tree import extract_call_tree
            ct = extract_call_tree(result.ast)
            output["call_tree"] = {"functions": ct["functions"], "calls": ct["calls"]}
            all_functions = all_functions + ct["functions"]
            all_calls = all_calls + ct["calls"]

        if want_df:
            from orionparser.analysis.data_flow import extract_data_flow
            df = extract_data_flow(result.ast)
            output["data_flow"] = {"variables": df["variables"], "flows": df["flows"]}
            all_variables.update(df["variables"])
            all_flows = all_flows + df["flows"]

        if want_sym:
            from orionparser.analysis.symbols import extract_symbols
            st = extract_symbols(result.ast)
            output["symbols"] = st.to_dict()

        all_output.append(output)

    # For directories with multiple files, add a merged cross-file summary
    if len(files) > 1 and all_output:
        merged: dict[str, Any] = {"file": "(cross-file merged)"}
        project = None
        if c_graphs:
            # C: from the merged project graph (spec §7), so a call reaches the definition in its own file
            from orionparser.graph.project import merge_graphs
            project = _project_calls(merge_graphs(c_graphs))
            all_functions = all_functions + project["functions"]
            all_calls = all_calls + project["calls"]
        if want_ct:
            unique_funcs = list(dict.fromkeys(all_functions))
            seen_calls: set[tuple[str, str]] = set()
            unique_calls = []
            for c in all_calls:
                key = (c[0], c[1]) if isinstance(c, list) else c
                if key not in seen_calls:
                    seen_calls.add(key)
                    unique_calls = unique_calls + [c]
            merged["call_tree"] = {"functions": unique_funcs, "calls": unique_calls}
            if project is not None:
                merged["call_tree"]["call_details"] = project["call_details"]
            if py_call_details:
                merged["call_tree"]["call_details"] = merged["call_tree"].get("call_details", []) + py_call_details
        if want_df:
            merged["data_flow"] = {"variables": all_variables, "flows": all_flows}
        all_output = all_output + [merged]

    if len(all_output) == 1:
        text = json.dumps(all_output[0], indent=2)
    else:
        text = json.dumps(all_output, indent=2)

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"Output written to {out}")
    else:
        print(text)
    if c_failures:
        raise SystemExit(1)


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


def cmd_graph(args: argparse.Namespace) -> None:
    """Draw one figure of a C file, or of a whole project, from its property graph (spec §7, §8, §9)."""
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.render import render
    from orionparser.graph.views import ViewError, build_view
    from orionparser.languages.c.source_map import analyze_c_unit

    from orionparser.graph.cache import load_or_build

    from orionparser.graph.py_cli import cmd_graph_python, wants_python
    if wants_python(args):      # Python: graph/py_cli.py (python-property-graph-spec §13.5)
        return cmd_graph_python(args)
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


def cmd_list(args: argparse.Namespace) -> None:
    """List what a C file or project declares (functions, globals, macros, typedefs, structs, enums, includes, calls)."""
    from orionparser.graph.cache import load_or_build
    from orionparser.graph.lists import KINDS, ListError, build_rows, render_rows

    from orionparser.graph.py_cli import cmd_list_python, wants_python
    if wants_python(args):      # Python: graph/py_cli.py + graph/py_lists.py (python-property-graph-spec §18)
        return cmd_list_python(args)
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


def cmd_gui(args: argparse.Namespace) -> None:
    """Launch the GUI application."""
    try:
        from orionparser.gui.app import launch
    except ImportError:
        print("GUI dependencies not installed. Run: pip install orion-parser[gui]", file=sys.stderr)
        sys.exit(1)
    sys.exit(launch(path=args.path))


def cmd_langs(args: argparse.Namespace) -> None:
    """List supported languages."""
    for ext in supported_extensions():
        print(ext)


def _print_result(result) -> None:
    """Pretty-print a ParseResult."""
    status = "OK" if result.success else "FAIL"
    print(f"[{status}] {result.file_path}")
    used = (getattr(result, "stats", None) or {}).get("preprocessor")
    if used:
        print(f"  preprocessor: {used.get('name', '')} {used.get('version', '')}".rstrip())
    if result.errors:
        for err in result.errors:
            print(f"  ERROR: {err}")


def cmd_target(args: argparse.Namespace) -> None:
    """``target make`` / ``target list``: target profiles of the built-in C preprocessor (spec §3)."""
    from orionparser.languages.c.targets import default_targets_dir, find_target, list_builtin_targets, list_targets
    if args.action == "make":
        from orionparser.languages.c.cpp.make_target import make_target
        try:
            out = make_target(Path(args.out) if args.out else None, reuse_sysroot=args.reuse_sysroot,
                              scan=args.scan)
        except (RuntimeError, OSError) as error:
            print(f"Error: ターゲット設定を作れなかった: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        print(f"ターゲット設定: {out}")
        return
    directory = default_targets_dir()
    try:
        chosen, how = find_target()
    except ValueError as error:
        chosen, how = None, str(error)
    print(f"targets folder: {directory}")
    for name, folder in list_targets(directory):
        mark = "*" if chosen is not None and Path(chosen).resolve() == folder.resolve() else " "
        print(f" {mark} {name}  ({folder})")
    for name, folder in list_builtin_targets():
        mark = "*" if chosen is not None and Path(chosen).resolve() == folder.resolve() else " "
        print(f" {mark} {name}  ({folder})  [built-in, musl]")
    print(f"in use: {chosen if chosen is not None else 'minimal (no system headers)'}  [{how}]")


_ASCII_PUNCTUATION = {"\u2014": "-", "\u2013": "-", "\u2012": "-", "\u2212": "-", "\u2018": "'", "\u2019": "'",
                      "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u2192": "->", "\u00a0": " "}


def _console_fallback(error):
    """Encoding error handler of the console streams: a character the console's code page (cp932 ...) cannot show
    is written as plain ASCII punctuation (an em dash as ``-``), else as ``\\uXXXX`` — never an exception."""
    if not isinstance(error, UnicodeEncodeError):
        raise error
    out = []
    for ch in error.object[error.start:error.end]:
        code = ord(ch)
        out.append(_ASCII_PUNCTUATION.get(ch) or (f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"))
    return "".join(out), error.end


def _tolerant_console() -> None:
    """``python -m orionparser --help`` on a cp932 console wrote an em dash and died with UnicodeEncodeError: the
    standard streams keep their encoding but no longer fail on what it cannot encode."""
    import codecs
    codecs.register_error("orion_console", _console_fallback)
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            if (getattr(stream, "errors", "strict") or "strict") in ("strict", "surrogateescape"):
                reconfigure(errors="orion_console")
        except (ValueError, OSError):
            pass


def main() -> None:
    _tolerant_console()
    parser = argparse.ArgumentParser(
        prog="orion-parser",
        description="OrionParser — Multi-language source code analysis engine",
    )
    sub = parser.add_subparsers(dest="command")

    # parse
    p_parse = sub.add_parser("parse", help="Parse file or directory into AST")
    p_parse.add_argument("path", help="Source file or directory")
    p_parse.add_argument("--json", action="store_true", help="JSON output")
    p_parse.add_argument("-o", "--output", help="Write JSON to file instead of stdout")
    p_parse.add_argument("--ast-shape", choices=("estree", "legacy"), default="estree",
                         help="JavaScript/TypeScript tree: estree (acorn / typescript-estree shape with range and loc, "
                              "tokens, comments; default) or legacy (the earlier internal shape)")
    p_parse.set_defaults(func=cmd_parse)

    # tokens
    p_tokens = sub.add_parser("tokens", help="Tokenize file or directory")
    p_tokens.add_argument("path", help="Source file or directory")
    p_tokens.add_argument("--json", action="store_true", help="JSON output")
    p_tokens.set_defaults(func=cmd_tokens)

    # analyze
    p_analyze = sub.add_parser("analyze", help="Analyze call tree, data flow, symbols")
    p_analyze.add_argument("path", help="Source file or directory")
    p_analyze.add_argument("--call-tree", action="store_true", help="Extract call tree")
    p_analyze.add_argument("--data-flow", action="store_true", help="Extract data flow")
    p_analyze.add_argument("--symbols", action="store_true", help="Extract symbols")
    p_analyze.add_argument("--all", action="store_true", help="All analyses")
    p_analyze.add_argument("-o", "--output", help="Write JSON to file instead of stdout")
    p_analyze.add_argument("--engine", choices=("legacy", "graph"), default=os.environ.get("ORION_PY_ENGINE") or "graph",
                           help="Python: the property graph (default) or the legacy analysis ($ORION_PY_ENGINE)")
    p_analyze.set_defaults(func=cmd_analyze)

    from orionparser.languages.typescript.options import project_argument
    for command in (p_parse, p_tokens, p_analyze):
        command.add_argument("-I", dest="include_dirs", action="append", default=[], metavar="DIR",
                             help="Add a C/C++ header search directory (repeatable)")
        command.add_argument("-D", dest="defines", action="append", default=[], metavar="NAME[=VALUE]",
                             help="Define a C/C++ preprocessor macro (repeatable)")
        command.add_argument("--tsconfig", type=project_argument, metavar="PATH",
                             help="TypeScript project file or directory for syntax and module options")

    # graph
    p_graph = sub.add_parser("graph", help="Draw a figure of a C file (calltree, flowchart, dfd, structgraph)")
    p_graph.add_argument("path", help="C source file (.c or .i), a folder (project) or compile_commands.json")
    p_graph.add_argument("--project", action="store_true",
                         help="treat a single file as a one-file project (folders and compile_commands.json always are)")
    p_graph.add_argument("--jobs", type=int, default=1, help="project: translation units built in parallel")
    p_graph.add_argument("--file", help="the file the --symbol is defined in (or write --symbol FILE::NAME)")
    p_graph.add_argument("--all-variants", action="store_true",
                         help="C file: analyze every #if branch too (all-branch graph); flowcharts show the "
                              "inactive branches in variant colour")
    p_graph.add_argument("--labels", choices=("source", "expanded"), default="source",
                         help="node labels: source spelling before macro expansion (default) or the expanded text")
    p_graph.add_argument("--compare-define", action="append", default=[], metavar="NAME[=VALUE]",
                         help="diff against the same file built with these extra -D (repeatable)")
    p_graph.add_argument("--baseline-file", metavar="OLD.c", help="diff against this older version of the file")
    p_graph.add_argument("--kind", required=True, choices=("calltree", "flowchart", "dfd", "structgraph", "classgraph"))
    p_graph.add_argument("--lang", choices=("auto", "c", "python"), default="auto",
                         help="language of a folder (default: by the files; .py files and no C file = python)")
    p_graph.add_argument("--symbol", help="Function, variable or type name (calltree/structgraph: optional)")
    p_graph.add_argument("--scope", help="dfd: the function owning a local variable")
    p_graph.add_argument("--format", default="json", choices=("json", "mermaid", "dot", "svg"))
    p_graph.add_argument("-o", "--output", help="Write to file instead of stdout")
    p_graph.add_argument("-I", dest="include_dirs", action="append", default=[], metavar="DIR",
                         help="Add a C header search directory (repeatable)")
    p_graph.add_argument("-D", dest="defines", action="append", default=[], metavar="NAME[=VALUE]",
                         help="Define a preprocessor macro (repeatable)")
    p_graph.add_argument("--depth", type=int, default=2, help="calltree: callee levels (default 2)")
    p_graph.add_argument("--caller-depth", type=int, default=2, help="calltree: caller levels (default 2)")
    p_graph.set_defaults(func=cmd_graph)
    for command in (p_analyze, p_graph):
        command.add_argument("--no-cache", action="store_true", help="C: do not read or write the graph cache")
        command.add_argument("--cache-dir", metavar="DIR",
                             help="C: graph cache folder (default: $ORION_CACHE_DIR or the user cache folder)")

    for command in (p_analyze, p_graph):
        add_c_options(command)
    for command in (p_parse, p_tokens, p_analyze, p_graph):
        command.add_argument("--target", metavar="DIR",
                             help="C: target profile of the built-in preprocessor: a folder or builtin:x86_64 / "
                                  "builtin:arm / builtin:aarch64 (default: $ORION_C_TARGET, else the targets folder, "
                                  "else builtin:x86_64; with $ORION_CLANG_TARGET the built-in profile of its "
                                  "architecture unless one is named, and a named profile of another architecture "
                                  "is an error; see 'orion-parser target list')")

    # list
    from orionparser.graph.lists import FORMATS as list_formats, CHOICES as list_kinds
    from orionparser.graph.py_lists import KINDS as py_list_kinds
    p_list = sub.add_parser("list", help="List the functions, globals, macros, typedefs, structs, enums, includes "
                                         "or calls of a C file / project; the functions, classes, globals, imports "
                                         "or calls of a Python file / project")
    p_list.add_argument("path", help="C source file (.c, .i, .h), Python file (.py), a folder (project) or "
                                     "compile_commands.json")
    p_list.add_argument("--kind", required=True,
                        choices=tuple(dict.fromkeys(list_kinds + py_list_kinds)) + ("all",),
                        help="C: functions globals macros typedefs structs enums includes calls; "
                             "Python: functions classes globals imports calls; all")
    p_list.add_argument("--lang", choices=("auto", "c", "python"), default="auto",
                        help="language of a folder (default: by the files; .py files and no C file = python)")
    p_list.add_argument("--format", default="json", choices=list_formats)
    p_list.add_argument("-o", "--output", help="Write to file instead of stdout")
    p_list.add_argument("--include-system", action="store_true", help="also list what the system headers declare")
    p_list.add_argument("--project", action="store_true", help="treat a single file as a one-file project")
    p_list.add_argument("--jobs", type=int, default=1, help="project: translation units built in parallel")
    p_list.add_argument("-I", dest="include_dirs", action="append", default=[], metavar="DIR",
                        help="Add a C header search directory (repeatable)")
    p_list.add_argument("-D", dest="defines", action="append", default=[], metavar="NAME[=VALUE]",
                        help="Define a preprocessor macro (repeatable)")
    p_list.add_argument("--no-cache", action="store_true", help="C: do not read or write the graph cache")
    p_list.add_argument("--cache-dir", metavar="DIR",
                        help="C: graph cache folder (default: $ORION_CACHE_DIR or the user cache folder)")
    add_c_options(p_list)
    p_list.add_argument("--target", metavar="DIR",
                        help="C: target profile of the built-in preprocessor: a folder or builtin:x86_64 / "
                             "builtin:arm / builtin:aarch64 (default: $ORION_C_TARGET, else the targets folder, "
                             "else builtin:x86_64; with $ORION_CLANG_TARGET the built-in profile of its "
                             "architecture unless one is named, and a named profile of another architecture is "
                             "an error; see 'orion-parser target list')")
    p_list.set_defaults(func=cmd_list)

    # target
    p_target = sub.add_parser("target", help="Make or list target profiles of the built-in C preprocessor")
    p_target.add_argument("action", choices=("make", "list"))
    p_target.add_argument("--out", metavar="DIR", help="make: where to write it (default: the targets folder)")
    p_target.add_argument("--reuse-sysroot", action="store_true", help="make: keep an existing sysroot/")
    p_target.add_argument("--scan", action="append", default=[], metavar="DIR",
                          help="make: also query the __has_* names used in these sources (repeatable)")
    p_target.set_defaults(func=cmd_target)

    # langs
    p_langs = sub.add_parser("langs", help="List supported languages")
    p_langs.set_defaults(func=cmd_langs)

    # gui
    p_gui = sub.add_parser("gui", help="Launch GUI application")
    p_gui.add_argument("path", nargs="?", help="File or directory to open")
    p_gui.set_defaults(func=cmd_gui)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    if hasattr(args, "target") and args.target is not None:
        args.target = args.target.strip() or None   # (as ORION_C_TARGET: surrounding blanks are no part of it)
    if hasattr(args, "target") and (args.target or os.environ.get("ORION_CLANG_TARGET", "").strip()):
        # (the profile and ORION_CLANG_TARGET must be of one architecture: TargetMismatch otherwise, spec §3.1)
        from orionparser.languages.c.targets import BUILTIN_PREFIX, TARGET_ENVIRONMENT, TargetNotFound, find_target
        try:
            find_target(args.target)
        except TargetNotFound as error:
            print(f"Error: {error}", file=sys.stderr)
            sys.exit(1)
        if args.target:
            os.environ[TARGET_ENVIRONMENT] = args.target if args.target.startswith(BUILTIN_PREFIX) \
                else str(Path(args.target).absolute())   # project workers inherit it
    args.func(args)
