"""CLI entry point for OrionParser."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from orionparser.backends import pipeline_for
from orionparser.registry import (VIEWS, backend_named, backends, default_backend, get_language, language_of,
                                  languages, supported_extensions, unsupported_message)


def _collect_files(path: Path) -> list[Path]:
    """Resolve path to a list of parseable files."""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(f for f in path.rglob("*") if get_language(f) and f.is_file())
    print(f"Error: {path} not found", file=sys.stderr)
    sys.exit(1)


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
        result = pipeline_for(file, args).analyze_file(file)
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
    failures = 0

    for f in files:
        pipeline = pipeline_for(f, args)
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

        if getattr(language_of(f), "lenient_lexer", False):
            # (the lexers accept most syntax errors: for these languages the parser says whether the file is one)
            result = pipeline_for(f, args).analyze_file(f)
            if not result.success:
                failures += 1
                for error in result.errors or ["parse failed"]:
                    print(f"{f}: {error}", file=sys.stderr)
    if failures:
        raise SystemExit(1)


def _lacks_backend(path: Path, figures: bool = False):
    """The language of ``path`` if it is one without a property graph (``figures``: or without figures), else None."""
    language = language_of(path)
    if language is None or language.backend is not None and (not figures or VIEWS in language.capabilities):
        return None
    return language


def _without_backend(files, figures: bool = False) -> dict:
    """The files of languages without a property graph (``figures``: or without figures), by language name."""
    found: dict[str, list[Path]] = {}
    for f in files:
        language = _lacks_backend(f, figures)
        if language is not None:
            found.setdefault(language.name, []).append(f)
    return found


def _refuse(skipped: dict) -> None:
    """Nothing here can be analyzed (a named file, or a folder with no file of a language that has a graph): one
    error line per language, exit code 1."""
    for files in skipped.values():
        more = f" (ほか {len(files) - 1:,} 個)" if len(files) > 1 else ""
        print(f"Error: {unsupported_message(files[0], language_of(files[0]))}{more}", file=sys.stderr)
    raise SystemExit(1)


def _warn_skipped(skipped: dict) -> None:
    """A folder that also holds files of languages without a graph: the others are analyzed (the exit code is
    theirs), and one line per language says what was left out (``node_modules`` holds thousands)."""
    for files in skipped.values():
        print(f"[WARN] {language_of(files[0]).label} のファイル {len(files):,} 個は解析していない(まだ対応していない言語)",
              file=sys.stderr)


def cmd_analyze(args: argparse.Namespace) -> None:
    """Analyze file(s): call tree, data flow, symbols."""
    files = _collect_files(Path(args.path))
    skipped = _without_backend(files)
    if skipped and sum(map(len, skipped.values())) == len(files):
        _refuse(skipped)
    sessions: dict[str, Any] = {}       # language → its state of this run
    for f in files:
        language = language_of(f)
        if language is None:            # (a file named on the command line: its parser says it is unsupported)
            continue
        if language.backend is not None and language.name not in sessions:
            sessions[language.name] = backend_named(language.name).analysis(args, files)
    _warn_skipped(skipped)
    want_ct = args.call_tree or args.all or not (args.call_tree or args.data_flow or args.symbols)
    want_df = args.data_flow or args.all or not (args.call_tree or args.data_flow or args.symbols)
    want_sym = args.symbols or args.all or not (args.call_tree or args.data_flow or args.symbols)

    all_output: list[dict[str, Any]] = []
    # For cross-file merge
    all_functions: list[str] = []
    all_calls: list[list[str]] = []
    all_variables: dict[str, Any] = {}
    all_flows: list[Any] = []
    file_call_details: list[Any] = []

    for f in files:
        if _lacks_backend(f) is not None:   # no property graph: no entry (never an empty result), said above
            continue
        language = language_of(f)
        if language is None:
            pipeline_for(f, args)       # (raises "Unsupported extension")
        unit = sessions[language.name].analyze(f, want_ct, want_df, want_sym)
        if unit is None:
            continue
        all_output.append(unit.output)
        all_functions = all_functions + unit.functions
        all_calls = all_calls + unit.calls
        file_call_details = file_call_details + unit.call_details
        all_variables.update(unit.variables)
        all_flows = all_flows + unit.flows

    # For directories with multiple files, add a merged cross-file summary
    if len(files) > 1 and all_output:
        merged: dict[str, Any] = {"file": "(cross-file merged)"}
        joined = []                     # what a language found across its files (C: the merged project graph)
        for session in sessions.values():
            found = session.finish()
            if found is not None:
                joined.append(found)
                all_functions = all_functions + found["functions"]
                all_calls = all_calls + found["calls"]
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
            if joined:
                merged["call_tree"]["call_details"] = [d for found in joined for d in found["call_details"]]
            if file_call_details:
                merged["call_tree"]["call_details"] = merged["call_tree"].get("call_details", []) + file_call_details
        if want_df:
            merged["data_flow"] = {"variables": all_variables, "flows": all_flows}
        not_joined = {name: session.not_joined for name, session in sessions.items() if session.not_joined}
        if not_joined:
            merged["cross_file"] = {"unavailable": not_joined}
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
    if any(session.failures for session in sessions.values()):
        raise SystemExit(1)


def _backend_for(args, figures: bool = False):
    """The backend that ``graph`` / ``list`` of ``args.path`` goes to.  A file, or a folder, with nothing but
    languages without a property graph (``figures``: or without figures) is an error; a folder that holds some of
    them besides is said to."""
    path = Path(args.path)
    if path.is_file():
        if _lacks_backend(path, figures) is not None:
            _refuse(_without_backend([path], figures))
        return _chosen_backend(args, path)
    if not path.is_dir():
        return _chosen_backend(args, path)
    found = [f for f in sorted(path.rglob("*")) if f.is_file()]
    skipped = _without_backend(found, figures)
    if skipped:
        readable = [f for f in found if f.name == "compile_commands.json"
                    or any(f.suffix in backend.graph_suffixes for backend in backends()
                           if not figures or backend.view_kinds)]
        if not readable:
            _refuse(skipped)
    backend = _chosen_backend(args, path, figures)
    _warn_skipped(skipped)
    for other in backends():
        left = [f for f in found if f.suffix in other.graph_suffixes]
        if left and other is not backend and other.says_left_out and not figures:
            print(f"[WARN] {other.language.label} のファイル {len(left):,} 個は一覧に入れていない"
                  f"(--lang {other.language.name} で出せる)", file=sys.stderr)
    return backend


def _chosen_backend(args, path: Path, figures: bool = False):
    """``--lang``, else the file's or the folder's language, else the default one (which reports what it cannot
    read)."""
    if args.lang != "auto":
        return backend_named(args.lang)
    default = default_backend()
    for backend in backends():
        if backend is not default and (backend.view_kinds or not figures) and backend.claims(args, path):
            return backend
    return default


def cmd_graph(args: argparse.Namespace) -> None:
    """Draw one figure of a file, or of a whole project, from its property graph."""
    _backend_for(args, figures=True).graph_command(args)


def cmd_list(args: argparse.Namespace) -> None:
    """List what a file or project declares."""
    _backend_for(args).list_command(args)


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
    if args.json:
        print(json.dumps([{"language": lang.name, "label": lang.label, "extensions": sorted(lang.pipelines),
                           "can": list(lang.capabilities)} for lang in languages()], indent=2))
        return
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

    for command in (p_parse, p_tokens):
        command.add_argument("--source-type", choices=("auto", "script", "commonjs", "module"), default="auto",
                             help="JavaScript: how to read the file (default auto: as Node decides from the "
                                  "extension, package.json \"type\" and the syntax)")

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
    graph_languages = ("auto",) + tuple(backend.language.name for backend in backends())
    p_graph.add_argument("--kind", required=True,
                         choices=tuple(dict.fromkeys(k for backend in backends() for k in backend.view_kinds)))
    p_graph.add_argument("--lang", choices=graph_languages, default="auto",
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

    from orionparser.languages.c.targets import target_help
    for name, command in (("analyze", p_analyze), ("graph", p_graph)):
        for backend in backends():
            backend.add_arguments(name, command)
    for command in (p_parse, p_tokens, p_analyze, p_graph):
        command.add_argument("--target", metavar="DIR",
                             help=target_help())

    # list
    from orionparser.graph.lists import FORMATS as list_formats
    p_list = sub.add_parser("list", help="List the functions, globals, macros, typedefs, structs, enums, includes "
                                         "or calls of a C file / project; the functions, classes, globals, imports "
                                         "or calls of a Python file / project; the same and the exports of a "
                                         "JavaScript file / folder")
    p_list.add_argument("path", help="C source file (.c, .i, .h), Python file (.py), JavaScript file (.js, .mjs, .cjs), "
                                     "a folder (project) or compile_commands.json")
    p_list.add_argument("--kind", required=True,
                        choices=tuple(dict.fromkeys(k for backend in backends() for k in backend.list_kinds)) + ("all",),
                        help="C: functions globals macros typedefs structs enums includes calls; "
                             "Python: functions classes globals imports calls; "
                             "JavaScript: functions classes globals imports exports calls; all")
    p_list.add_argument("--lang", choices=graph_languages, default="auto",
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
    for backend in backends():
        backend.add_arguments("list", p_list)
    p_list.add_argument("--target", metavar="DIR",
                        help=target_help())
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
    p_langs.add_argument("--json", action="store_true",
                         help="one entry per language: its extensions and what it can do")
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
