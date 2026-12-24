"""The Python backend: a thin layer over ``graph/py_*.py`` (python-property-graph-spec.md)."""
from __future__ import annotations

from pathlib import Path

from orionparser.registry import DEFAULT_LANGUAGE

from . import Analysis, Backend, Unit
from .legacy import analyze_legacy


class PythonAnalysis(Analysis):
    def __init__(self, args, files) -> None:
        super().__init__()
        self.args, self.files = args, files
        self.project = None      # the folder's merged property graph (built at the first .py file)

    def analyze(self, f, want_ct, want_df, want_sym):
        args = self.args
        if f.suffix != ".py" or getattr(args, "engine", "graph") != "graph":
            return analyze_legacy(f, args, want_ct, want_df, want_sym)
        # the legacy keys and shapes made from the property graph (graph/py_legacy.py); a folder's files are read
        # from its merged graph (imports resolved across files)
        from orionparser.graph import py_legacy
        if self.project is None:
            self.project = py_legacy.project_graph(args.path, self.files) or False
        output = py_legacy.analyze_python_file(f, want_ct, want_df, want_sym, project=self.project or None)
        unit = Unit(output)
        if want_ct:
            tree = output["call_tree"]
            unit.functions, unit.calls, unit.call_details = tree["functions"], tree["calls"], tree["call_details"]
        if want_df:
            unit.variables, unit.flows = output["data_flow"]["variables"], output["data_flow"]["flows"]
        return unit


class PythonBackend(Backend):
    graph_suffixes = (".py", ".pyi")
    view_kinds = ("calltree", "flowchart", "dfd", "classgraph")
    # The engine has no Python graph: graph/build and the symbol methods read a .py file with the default
    # language's analyzer, as they did before the registry (only workspace/list reads Python).
    engine = DEFAULT_LANGUAGE

    @property
    def list_kinds(self):
        from orionparser.graph.py_lists import KINDS
        return KINDS

    def claims(self, args, path):
        from orionparser.graph.py_cli import wants_python
        return wants_python(args)

    def graph_command(self, args):
        from orionparser.graph.py_cli import cmd_graph_python
        cmd_graph_python(args)

    def list_command(self, args):
        from orionparser.graph.py_cli import cmd_list_python
        cmd_list_python(args)

    def analysis(self, args, files):
        return PythonAnalysis(args, files)

    # ---------------------------------------------------------------- VS Code bridge
    def bridge_file(self, command, path, result):
        """The legacy JSON shapes made from the graph of the parse result (``graph/py_legacy.py``)."""
        from orionparser.graph import py_legacy

        g, ix = py_legacy.graph_of_result(result)
        file = ix.files[0] if ix.files else None

        def symbols():
            return py_legacy.symbols(ix, file) if file else {"functions": [], "classes": [], "variables": [],
                                                             "imports": []}

        def calltree():
            return _calltree(ix, [file] if file else [])

        def flowchart():
            return py_legacy.control_flow(ix, file)["functions"] if file else {}

        def dfd():
            return py_legacy.dfd(ix, file) if file else {"functions": {}, "cross_function_flows": []}

        def classes():
            return py_legacy.classes(ix, file) if file else {"classes": {}}

        if command == "symbols":
            return {"symbols": symbols()}
        if command == "calltree":
            return calltree()
        if command == "flowchart":
            return {"functions": flowchart()}
        if command == "dfd":
            return dfd()
        if command == "classdiagram":
            return classes()
        if command == "all":
            return {"success": True, "file": path, "engine": "graph", "symbols": symbols(), "calltree": calltree(),
                    "flowchart": flowchart(), "dfd": dfd(), "classdiagram": classes(), "tokens": result.tokens}
        return None

    def bridge_folder(self, path, files):
        from orionparser.graph import py_legacy

        project = py_legacy.project_graph(path, files)
        if project is None:
            return None
        ix = py_legacy.LegacyIndex(project)
        return _calltree(ix, ix.files), {f for f in files if f.suffix in self.graph_suffixes}

    # ---------------------------------------------------------------- engine
    def engine_list(self, server, kind, names, include_system=False):
        """One project of the files (graph/py_lists.py; ``file`` in the rows is relative to the folder the files
        share, as ``orion-parser list`` prints it)."""
        from orionparser.engine.server import INVALID_PARAMS, RpcError, analysis_error
        from orionparser.graph.lists import ListError, columns_of
        from orionparser.graph.py_lists import PY_EXTRA, build_py_rows
        from orionparser.graph.py_project import build_py_project

        paths = [server.root / n if not Path(n).is_absolute() else Path(n) for n in names]
        try:
            graph = build_py_project(paths, use_cache=server.use_cache, cache_dir=server.cache_dir)
            rows = build_py_rows(graph, kind)
        except ListError as error:
            raise RpcError(INVALID_PARAMS, str(error), {"kind": "unknown-kind"}) from error
        except (ValueError, OSError) as error:
            raise analysis_error(names[0], error) from error
        return {"kind": kind, "files": names, "columns": columns_of(rows, PY_EXTRA), "rows": rows}


def _calltree(ix, files) -> dict:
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
