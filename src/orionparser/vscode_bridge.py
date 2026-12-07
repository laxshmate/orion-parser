"""VSCode extension bridge — JSON interface for analysis results.

Usage:
    python -m orionparser.vscode_bridge <command> <file_or_dir> [options]

Python files are analysed on the property graph (``graph/py_legacy.py``: the legacy JSON shapes with the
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


def _is_python(path: str) -> bool:
    from orionparser.graph.py_legacy import is_python
    return is_python(path)


def _graph(result):
    """(graph, LegacyIndex, File node) of a Python parse result."""
    from orionparser.graph.py_legacy import graph_of_result
    g, ix = graph_of_result(result)
    return g, ix, (ix.files[0] if ix.files else None)


def _py_symbols(result) -> dict:
    from orionparser.graph import py_legacy
    _, ix, file = _graph(result)
    return py_legacy.symbols(ix, file) if file else {"functions": [], "classes": [], "variables": [], "imports": []}


def _py_calltree(ix, files) -> dict:
    """The legacy keys (``functions``; ``calls`` = every call as [caller, spelling]) plus the graph's
    ``resolved_calls`` ([caller, callee, certainty] to defs), ``call_details`` and ``function_details``."""
    from orionparser.graph import py_legacy
    functions, calls, details, fdetails = [], [], [], []
    for file in files:
        ct = py_legacy.call_tree(ix, file)
        functions += ct["functions"]
        calls += ct["calls"]
        details += ct["call_details"]
        fdetails += ct["function_details"]
    _, resolved, certainty, _, _ = py_legacy.gui_call_tree(ix, files)
    pairs = list(dict.fromkeys(resolved))
    return {"functions": functions, "calls": calls,
            "resolved_calls": [[u, v, certainty.get((u, v), "direct")] for u, v in pairs],
            "call_details": details, "function_details": fdetails}


def _py_flowchart(result) -> dict:
    from orionparser.graph import py_legacy
    _, ix, file = _graph(result)
    return py_legacy.control_flow(ix, file)["functions"] if file else {}


def _py_dfd(result) -> dict:
    from orionparser.graph import py_legacy
    _, ix, file = _graph(result)
    return py_legacy.dfd(ix, file) if file else {"functions": {}, "cross_function_flows": []}


def _py_classes(result) -> dict:
    from orionparser.graph import py_legacy
    _, ix, file = _graph(result)
    return py_legacy.classes(ix, file) if file else {"classes": {}}


def cmd_symbols(file_path: str) -> dict:
    from orionparser.analysis.symbols import extract_symbols
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed", "errors": result.errors}
    if _is_python(file_path):
        return {"success": True, "symbols": _py_symbols(result)}
    table = extract_symbols(result.ast)
    return {"success": True, "symbols": table.to_dict()}


def cmd_calltree(path: str) -> dict:
    from orionparser.analysis.call_tree import extract_call_tree
    p = Path(path)
    if p.is_file():
        result = _get_result(path)
        if not result.ast:
            return {"error": "Parse failed"}
        if _is_python(path):
            _, ix, file = _graph(result)
            return {"success": True, **_py_calltree(ix, [file] if file else [])}
        ct = extract_call_tree(result.ast)
        return {"success": True, "functions": ct["functions"],
                "calls": ct["calls"]}
    elif p.is_dir():
        from orionparser.graph import py_legacy
        from orionparser.registry import get_pipeline, supported_extensions
        all_funcs: list[str] = []
        all_calls: list[list[str]] = []
        exts = supported_extensions()
        files = [f for f in sorted(p.rglob("*")) if f.suffix in exts and f.is_file()]
        extra: dict = {}
        # Python: the folder's merged property graph (imports resolved across files)
        project = py_legacy.project_graph(p, files)
        if project is not None:
            ix = py_legacy.LegacyIndex(project)
            extra = _py_calltree(ix, ix.files)
            all_funcs.extend(extra.pop("functions"))
            all_calls.extend(extra.pop("calls"))
        for f in files:
            if project is not None and _is_python(str(f)):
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
    if _is_python(file_path):
        return {"success": True, "functions": _py_flowchart(result)}
    cf = extract_control_flow(result.ast)
    return {"success": True, "functions": cf["functions"]}


def cmd_dfd(file_path: str) -> dict:
    from orionparser.analysis.dfd import extract_dfd
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    dfd = _py_dfd(result) if _is_python(file_path) else extract_dfd(result.ast)
    return {"success": True, **dfd}


def cmd_classdiagram(file_path: str) -> dict:
    from orionparser.analysis.class_diagram import extract_classes
    result = _get_result(file_path)
    if not result.ast:
        return {"error": "Parse failed"}
    cd = _py_classes(result) if _is_python(file_path) else extract_classes(result.ast)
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

    if _is_python(file_path):
        _, ix, file = _graph(result)
        return {
            "success": True,
            "file": file_path,
            "engine": "graph",
            "symbols": _py_symbols(result),
            "calltree": _py_calltree(ix, [file] if file else []),
            "flowchart": _py_flowchart(result),
            "dfd": _py_dfd(result),
            "classdiagram": _py_classes(result),
            "tokens": result.tokens,
        }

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
