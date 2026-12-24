"""VSCode extension bridge — JSON interface for analysis results.

Usage:
    python -m orionparser.vscode_bridge <command> <file_or_dir> [options]

Files of a language whose backend reads them for the bridge (``Backend.bridge_file``) are analysed on its property
graph; Python (``graph/py_legacy.py``: the legacy JSON shapes with the
facts of the graph; what only the graph knows is in new keys: ``call_details`` / ``resolved_calls`` /
``function_details``, flowchart nodes' ``kind`` / ``unreachable`` and edges' ``kind``, DFD ``targets``,
class attributes' ``kind`` / ``assigned_in``).  Other languages use the analyses of ``analysis/``.

Commands:
    symbols <file>      Extract symbols (functions, classes, variables, imports)
    calltree <path>     Extract call tree (file or directory)
    flowchart <file>    Extract control flow (per-function flowcharts)
    dfd <file>          Extract data flow diagram
    classdiagram <file> Extract class diagram
    tokens <file>       Extract tokens
    ast <file>          Extract AST
    all <file>          All analyses at once
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _get_result(file_path: str):
    """Parse a file and return ParseResult."""
    p = Path(file_path)
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from orionparser.registry import get_pipeline
    pipeline = get_pipeline(p)
    return pipeline.analyze_file(p)


def _backend(path: str):
    """The backend whose graph reads ``path``, by the suffixes it takes, or None."""
    from orionparser.registry import backends

    return next((backend for backend in backends() if Path(str(path)).suffix in backend.graph_suffixes), None)


def _from_graph(command: str, path: str, result) -> dict | None:
    backend = _backend(path)
    return backend.bridge_file(command, path, result) if backend is not None else None


def cmd_symbols(file_path: str) -> dict:
    from orionparser.analysis.symbols import extract_symbols
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed", "errors": result.errors}
    found = _from_graph("symbols", file_path, result)
    if found is not None:
        return {"success": True, **found}
    table = extract_symbols(result.ast)
    return {"success": True, "symbols": table.to_dict()}


def cmd_calltree(path: str) -> dict:
    from orionparser.analysis.call_tree import extract_call_tree
    p = Path(path)
    if p.is_file():
        result = _get_result(path)
        if not result.ast:
            return {"error": "Parse failed"}
        found = _from_graph("calltree", path, result)
        if found is not None:
            return {"success": True, **found}
        ct = extract_call_tree(result.ast)
        return {"success": True, "functions": ct["functions"],
                "calls": ct["calls"]}
    elif p.is_dir():
        from orionparser.registry import backends, get_pipeline, supported_extensions
        all_funcs: list[str] = []
        all_calls: list[list[str]] = []
        exts = supported_extensions()
        files = [f for f in sorted(p.rglob("*")) if f.suffix in exts and f.is_file()]
        extra: dict = {}
        read: set[Path] = set()
        # a language that joins the folder's files (Python: the merged property graph, imports resolved)
        for backend in backends():
            joined = backend.bridge_folder(p, files)
            if joined is not None:
                found, mine = joined
                all_funcs.extend(found.pop("functions"))
                all_calls.extend(found.pop("calls"))
                extra.update(found)
                read |= mine
        for f in files:
            if f in read:
                continue
            r = get_pipeline(f).analyze_file(f)
            if r.ast:
                ct = extract_call_tree(r.ast)
                all_funcs.extend(ct["functions"])
                all_calls.extend(ct["calls"])
        return {"success": True, "functions": list(dict.fromkeys(all_funcs)),
                "calls": all_calls, **extra}
    return {"error": f"Path not found: {path}"}


def cmd_flowchart(file_path: str) -> dict:
    from orionparser.analysis.control_flow import extract_control_flow
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    found = _from_graph("flowchart", file_path, result)
    if found is not None:
        return {"success": True, **found}
    cf = extract_control_flow(result.ast)
    return {"success": True, "functions": cf["functions"]}


def cmd_dfd(file_path: str) -> dict:
    from orionparser.analysis.dfd import extract_dfd
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    found = _from_graph("dfd", file_path, result)
    dfd = found if found is not None else extract_dfd(result.ast)
    return {"success": True, **dfd}


def cmd_classdiagram(file_path: str) -> dict:
    from orionparser.analysis.class_diagram import extract_classes
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    found = _from_graph("classdiagram", file_path, result)
    cd = found if found is not None else extract_classes(result.ast)
    return {"success": True, **cd}


def cmd_tokens(file_path: str) -> dict:
    result = _get_result(file_path)
    return {"success": True, "tokens": result.tokens}


def cmd_ast(file_path: str) -> dict:
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    return {"success": True, "ast": result.ast}


def cmd_all(file_path: str) -> dict:
    """All analyses at once."""
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed", "errors": result.errors}

    from orionparser.analysis.symbols import extract_symbols
    from orionparser.analysis.call_tree import extract_call_tree
    from orionparser.analysis.control_flow import extract_control_flow
    from orionparser.analysis.dfd import extract_dfd
    from orionparser.analysis.class_diagram import extract_classes

    found = _from_graph("all", file_path, result)
    if found is not None:
        return found

    table = extract_symbols(result.ast)
    ct = extract_call_tree(result.ast)
    cf = extract_control_flow(result.ast)
    dfd = extract_dfd(result.ast)
    cd = extract_classes(result.ast)

    return {
        "success": True,
        "file": file_path,
        "symbols": table.to_dict(),
        "calltree": {"functions": ct["functions"], "calls": ct["calls"]},
        "flowchart": cf["functions"],
        "dfd": dfd,
        "classdiagram": cd,
        "tokens": result.tokens,
    }


def main() -> None:
    # Windows cp932 問題を回避 — stdout を UTF-8 に強制
    import io, os
    if os.name == 'nt':
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    if len(sys.argv) < 3:
        print(json.dumps({"error": "Usage: vscode_bridge <command> <file>"}))
        sys.exit(1)

    command = sys.argv[1]
    target = sys.argv[2]

    commands = {
        "symbols": cmd_symbols,
        "calltree": cmd_calltree,
        "flowchart": cmd_flowchart,
        "dfd": cmd_dfd,
        "classdiagram": cmd_classdiagram,
        "tokens": cmd_tokens,
        "ast": cmd_ast,
        "all": cmd_all,
    }

    func = commands.get(command)
    if not func:
        print(json.dumps({"error": f"Unknown command: {command}"}))
        sys.exit(1)

    try:
        result = func(target)
        print(json.dumps(result, default=str, ensure_ascii=True))
    except Exception as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)


if __name__ == "__main__":
    main()
