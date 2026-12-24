"""The JavaScript backend: ``list`` and ``analyze`` over ``graph/js_*.py`` (javascript-property-graph-spec.md).  There
are no figures yet (stage J8): ``graph`` says so."""
from __future__ import annotations

from pathlib import Path
import sys

from orionparser.registry import unsupported_message

from . import Analysis, Backend, Unit


def _fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def _say_left_out(left):
    if left:
        print(f"[WARN] JavaScript のファイル {len(left):,} 個は読んでいない"
              "(node_modules、ビルドの出力、縮小したファイル、.ts の隣の .js)", file=sys.stderr)


class JavaScriptAnalysis(Analysis):
    def __init__(self, args, files) -> None:
        from orionparser.graph.js_analyze import NOT_JOINED, SUFFIXES, select_js_files

        super().__init__()
        self.source_type = getattr(args, "source_type", "auto")
        self.not_joined = NOT_JOINED
        self.left = frozenset()
        root = Path(args.path)
        if root.is_dir():
            kept, left = select_js_files([f for f in files if f.suffix in SUFFIXES], root)
            self.left = frozenset(left)
            _say_left_out(left)
            if not kept and len(left) == len(files):        # (never an empty result with exit code 0)
                self.failures += 1
                print(f"[FAIL] {root}: 解析できる JavaScript ファイルが無い", file=sys.stderr)

    def analyze(self, path, want_ct, want_df, want_sym):
        from orionparser.graph.js_analyze import analyze_js_graph
        from orionparser.graph.js_builder import build_js_file

        if path in self.left:
            return None
        try:
            graph = build_js_file(path, source_type=self.source_type)
        except (ValueError, OSError) as error:
            self.failures += 1
            print(f"[FAIL] {path}: {error}", file=sys.stderr)
            return None
        output = analyze_js_graph(graph, path, want_ct, want_df, want_sym)
        unit = Unit(output)
        if want_ct:
            tree = output["call_tree"]
            unit.functions, unit.calls, unit.call_details = tree["functions"], tree["calls"], tree["call_details"]
        if want_df:
            unit.variables = output["data_flow"]["variables"]
        return unit


class JavaScriptBackend(Backend):
    graph_suffixes = (".js", ".mjs", ".cjs")
    engine_positions = False
    says_left_out = True

    @property
    def list_kinds(self):
        from orionparser.graph.js_lists import KINDS
        return KINDS

    # ---------------------------------------------------------------- command line
    def add_arguments(self, command, parser):
        if command != "graph":
            parser.add_argument("--source-type", choices=("auto", "script", "commonjs", "module"), default="auto",
                                help="JavaScript: how to read the file (default auto: as Node decides)")

    def claims(self, args, path):
        from orionparser.graph.js_analyze import SKIPPED_FOLDERS, js_files_below
        from orionparser.registry import default_backend

        if not path.is_dir():
            return path.is_file() and path.suffix in self.graph_suffixes
        if (path / "compile_commands.json").is_file():      # a C project, whatever else is in it
            return False
        others = default_backend().graph_suffixes
        return bool(js_files_below(path)[0]) and not any(
            p.suffix in others and p.is_file() and not any(
                part in SKIPPED_FOLDERS or part.startswith(".") for part in p.relative_to(path).parts[:-1])
            for p in path.rglob("*"))

    def graph_command(self, args):
        _fail(unsupported_message(args.path, self.language))

    def list_command(self, args):
        from orionparser.graph.js_analyze import js_files_below, relative_name
        from orionparser.graph.js_builder import build_js_file
        from orionparser.graph.js_lists import ListError, build_js_rows, render_js_rows

        for flag in ("include_dirs", "defines", "undefines", "isystem", "iquote", "idirafter", "include", "imacros",
                     "std"):
            if getattr(args, flag, None):
                _fail(f"--{flag.replace('_', '-')} は C 専用(JavaScript では使えない)")
        path = Path(args.path)
        if not path.exists():
            _fail(f"{path} not found")
        files, folder = [path], path.parent
        if path.is_dir():
            folder = path
            files, left = js_files_below(path)
            _say_left_out(left)
            if not files:
                _fail(f"{path} に解析できる JavaScript ファイル ({' '.join(self.graph_suffixes)}) が無い")
        elif path.suffix not in self.graph_suffixes:
            _fail(f"{path} は JavaScript のファイルではない ({' '.join(self.graph_suffixes)})")
        graphs, failed = [], False
        for file in files:
            try:
                graphs.append(build_js_file(file, name=relative_name(file.parent, folder) + "/" + file.name
                                            if file.parent != folder else file.name,
                                            source_type=getattr(args, "source_type", "auto")))
            except (ValueError, OSError) as error:
                failed = True
                print(f"[FAIL] {file}: {error}", file=sys.stderr)
        if not graphs:
            raise SystemExit(1)
        try:
            rows = build_js_rows(graphs, args.kind)
            text = render_js_rows(rows, args.format)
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

    def analysis(self, args, files):
        return JavaScriptAnalysis(args, files)

    # ---------------------------------------------------------------- VS Code bridge
    def bridge_file(self, command, path, result):
        """``symbols`` and ``calltree`` (the calls as written: they are not resolved yet) from the graph; the figures
        are said to be missing."""
        from orionparser.core.encoding import read_file
        from orionparser.graph.js_analyze import NO_TARGETS, call_tree, symbols
        from orionparser.graph.js_builder import graph_of_result
        from orionparser.graph.js_lists import Facts

        missing = unsupported_message(path, self.language)
        if command in ("flowchart", "dfd", "classdiagram"):
            return {"success": False, "unsupported": True, "error": missing}
        if command not in ("symbols", "calltree", "all"):
            return None
        graph = graph_of_result(result, read_file(Path(path)), Path(path).name)
        facts = Facts(graph)
        tree = {**call_tree(facts), "unavailable": {"call_targets": NO_TARGETS}}
        if command == "symbols":
            return {"symbols": symbols(graph, facts)}
        if command == "calltree":
            return tree
        return {"success": True, "file": path, "engine": "graph", "symbols": symbols(graph, facts), "calltree": tree,
                "flowchart": {}, "dfd": {"functions": {}, "cross_function_flows": []}, "classdiagram": {"classes": {}},
                "unsupported": {"kinds": ["flowchart", "dfd", "classdiagram"], "message": missing},
                "tokens": result.tokens}

    def bridge_folder(self, path, files):
        """The functions and calls of every file, one after the other (files are not joined yet).  A file that cannot
        be read adds nothing, as in the other languages."""
        from orionparser.graph.js_analyze import call_tree, select_js_files
        from orionparser.graph.js_builder import build_js_file
        from orionparser.graph.js_lists import Facts

        mine = [f for f in files if f.suffix in self.graph_suffixes]
        if not mine:
            return None
        functions, calls = [], []
        for file in select_js_files(mine, path)[0]:
            try:
                tree = call_tree(Facts(build_js_file(file)))
            except (ValueError, OSError):
                continue
            functions += tree["functions"]
            calls += tree["calls"]
        return {"functions": functions, "calls": calls}, set(mine)

    # ---------------------------------------------------------------- engine
    def engine_graph(self, server, rel, path, defines):
        from orionparser.engine.server import ANALYSIS_FAILED, RpcError, analysis_error
        from orionparser.graph.js_builder import build_js_file

        try:
            mtime = path.stat().st_mtime_ns
            hit = server._graphs.get((rel, defines))
            if hit and hit[0] == mtime:
                return hit[1]
            graph = build_js_file(path, name=rel)
        except OSError as error:
            raise analysis_error(rel, error) from error
        except ValueError as error:
            raise RpcError(ANALYSIS_FAILED, f"{rel}: {error}", {"file": rel, "kind": "syntax"}) from error
        server._graphs[(rel, defines)] = (mtime, graph)
        return graph

    def engine_symbols(self, server, graph, rel):
        from orionparser.graph.js_analyze import document_symbols
        return document_symbols(graph, rel)

    def engine_list(self, server, kind, names, include_system=False):
        from orionparser.engine.server import INVALID_PARAMS, RpcError
        from orionparser.graph.js_lists import ListError, build_js_rows, columns_of_js

        graphs = [server.graph_of(name) for name in names]
        try:
            rows = build_js_rows(graphs, kind)
        except ListError as error:
            raise RpcError(INVALID_PARAMS, str(error), {"kind": "unknown-kind"}) from error
        return {"kind": kind, "files": names, "columns": columns_of_js(rows), "rows": rows}
