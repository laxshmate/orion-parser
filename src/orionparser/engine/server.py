"""Tri-View external engine on the C property graph (docs/specs/c-property-graph-spec.md §10).

JSON-RPC 2.0 over stdio with ``Content-Length`` framing (vscode-triview docs/engine-contract.md §6), the
same frame as vscode-triview's ``triview_engine``.  One process per workspace; the graph of each file is
cached (keyed by its mtime) until ``workspace/invalidate``.  ``Server().dispatch(method, params)`` runs a
method without a process, which is how the contract tests call it.

Methods:
  initialize            {rootPath, includeDirs?, defines?} → {engine, capabilities, scripts, warnings, preprocessor}
  resolve/symbol        {file, line, column}              → SymbolInfo | null   (column is 0-based)
  document/symbols      {file}                            → SymbolInfo[]
  resolve/blockRange    {file, line}                      → {startLine, endLine} | null
  graph/build           VisualizeRequest                  → Graph (flowchart/calltree/dfd/structgraph) or
                                                            {unsupported: true}
  workspace/analyze     {files}                           → {analyzed, failed}; progress as $/progress
  workspace/invalidate  {file?}                           → {ok}
  shutdown                                                → {ok}

Errors (JSON-RPC 2.0 §5.1): -32700 broken frame, -32601 unknown method, -32602 missing or ill-typed
parameter (the message names the parameter and the expected shape), -32001 the file could not be
analysed (``data: {file, kind}`` with kind ``not-found`` / ``preprocessor-missing`` / ``preprocess`` /
``syntax``; the message carries the original-source position the analyser reported), -32603 anything else.
"""
from __future__ import annotations

import gc
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

from orionparser import __version__
from orionparser.graph import model as M

SUPPORTED_KINDS = ("flowchart", "calltree", "dfd", "structgraph")
ENGINE_NAME = "orionparser"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# SymbolInfo.kind for a Type node, in Tri-View's vocabulary (src/model/Graph.ts SymbolKind, spec 4.1).
# JSON-RPC error codes
PARSE_ERROR, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32601, -32602, -32603
ANALYSIS_FAILED = -32001        # application defined: the C file could not be analysed

# Parameters per method: name → (expected type(s), shape written in the error message, required)
PARAMS = {
    "resolve/symbol": {"file": (str, "string(ワークスペース相対パス)", True), "line": (int, "integer(1 始まり)", True),
                       "column": (int, "integer(0 始まり)", False)},
    "document/symbols": {"file": (str, "string(ワークスペース相対パス)", True)},
    "resolve/blockRange": {"file": (str, "string(ワークスペース相対パス)", True), "line": (int, "integer(1 始まり)", True)},
    "graph/build": {"kind": (str, "string(flowchart/calltree/dfd/structgraph …)", True),
                    "file": (str, "string(ワークスペース相対パス)", True), "symbol": (str, "string", False),
                    "line": (int, "integer", False), "depth": (int, "integer", False),
                    "callerDepth": (int, "integer", False), "scope": (str, "string", False),
                    "variants": (dict, "object {スイッチ名: boolean}", False),
                    "compare": (dict, "object {variants: {スイッチ名: boolean}}", False),
                    "labels": (str, "string(source / expanded)", False)},
    "document/errors": {"file": (str, "string(ワークスペース相対パス)", True)},
    "workspace/analyze": {"files": (list, "string[]", False)},
    "workspace/invalidate": {"file": (str, "string", False)},
    "workspace/list": {"kind": (str, "string(C: functions/globals/macros/typedefs/structs/enums/includes/calls/errors, "
                                      "Python: functions/classes/globals/imports/calls; all)", True),
                       "files": (list, "string[](既定: workspace/analyze 済みのファイル)", False),
                       "includeSystem": (bool, "boolean", False)},
    "symbol/details": {},
    "initialize": {"rootPath": (str, "string", False), "includeDirs": (list, "string[]", False),
                   "defines": (list, "string[]", False), "cacheDir": (str, "string", False),
                   "useCache": (bool, "boolean", False), "strict": (bool, "boolean", False)},
}


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code, self.message, self.data = code, message, data

    def payload(self) -> dict[str, Any]:
        error = {"code": self.code, "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return error


def check_params(method: str, params: Any) -> dict[str, Any]:
    """-32602 with the missing / ill-typed parameter names and the expected shape."""
    spec = PARAMS.get(method, {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise RpcError(INVALID_PARAMS, f"{method}: params はオブジェクトであること(期待: "
                       + ", ".join(f"{k}: {v[1]}" for k, v in spec.items()) + ")",
                       {"expected": {k: v[1] for k, v in spec.items()}})
    problems, expected = [], {}
    for name, (kind, shape, required) in spec.items():
        value = params.get(name)
        if value is None:
            if required:
                problems.append(f"{name} が無い")
                expected[name] = shape
            continue
        if kind is int and isinstance(value, bool) or not isinstance(value, kind):
            problems.append(f"{name} の型が違う({type(value).__name__})")
            expected[name] = shape
    if problems:
        raise RpcError(INVALID_PARAMS, f"{method}: " + "、".join(problems) + "(期待: "
                       + ", ".join(f"{k}: {v}" for k, v in expected.items()) + ")",
                       {"invalid": sorted(expected), "expected": expected})
    return params


def analysis_error(file: str, error: Exception) -> RpcError:
    """The analysis of ``file`` failed: -32001 with ``data: {file, kind}``."""
    from orionparser.languages.c.preprocess import PreprocessorNotFound
    from orionparser.languages.c_family import CParseError

    if isinstance(error, FileNotFoundError):
        kind, message = "not-found", f"{file}: ファイルが無い"
    elif isinstance(error, PreprocessorNotFound):
        kind, message = "preprocessor-missing", f"{file}: 前処理系が見つからない: {error}"
    elif isinstance(error.__cause__, CParseError):
        kind, message = "syntax", str(error)
    elif isinstance(error, OSError):
        kind, message = "io", f"{file}: {error}"
    else:
        kind, message = "preprocess", str(error)
    return RpcError(ANALYSIS_FAILED, message, {"file": file, "kind": kind})


def _disk_cache():
    """orionparser.graph.cache when it is installed (it is optional), else None."""
    try:
        from orionparser.graph import cache
    except ImportError:
        return None
    return cache if hasattr(cache, "load_or_build") else None


def _triview_labels(view: dict[str, Any]) -> None:
    """Tri-View's vocabulary: call-tree boxes of functions are labelled ``name()`` (graphs.ts addFn)."""
    if view.get("kind") != "calltree":
        return
    for node in view["nodes"]:
        if node["type"] in ("function", "ghost") and not node["label"].endswith(")"):
            node["label"] += "()"
            if isinstance(node.get("previous"), dict) and node["previous"].get("label"):
                node["previous"]["label"] += "()"


def _describe(variants: dict[str, Any]) -> str:
    if not variants:
        return "既定の構成"
    return ", ".join(f"{k}={'1' if v else '未定義'}" for k, v in sorted(variants.items()))


TYPE_KIND = {"struct": "struct", "union": "struct", "enum": "enum", "typedef": "typedef"}
VAR_KIND = {"global": "variable", "local": "variable", "param": "parameter", "field": "field",
            "enumerator": "enumerator"}


class Server:
    def __init__(self) -> None:
        self.root = Path.cwd().resolve()
        self.include_dirs: tuple[str, ...] = ()
        self.defines: tuple[str, ...] = ()
        self.preprocessor: dict[str, Any] | None = None
        self.warnings: list[str] = []
        self._graphs: dict[tuple[str, tuple[str, ...]], tuple[int, Any]] = {}
        self._merged: dict[tuple, Any] = {}
        self.analyzed: list[str] = []            # files given to workspace/analyze (relative paths)
        self.cache_dir: str | None = None        # disk cache (orionparser.graph.cache); None = its default
        self.use_cache = True
        self.strict = False                      # False: a syntax error skips the broken range (spec §13)
        self._envelope: dict[str, Any] = {}      # extra members of the response being built (``errors``)
        self._last: list[dict[str, Any]] = []    # what graph_of did for the current request
        self._lines: dict[str, tuple[Any, dict]] = {}
        self._out = None
        self.notifications: list[dict[str, Any]] = []   # notifications sent while not on stdio

    # ---------------------------------------------------------------- stdio
    def run(self) -> None:
        stdin = sys.stdin.buffer
        self._out = sys.stdout.buffer
        while True:
            headers: dict[str, str] = {}
            while True:
                raw = stdin.readline()
                if not raw:
                    return
                text = raw.decode("ascii", "replace").strip()
                if not text:
                    break
                if ":" in text:
                    key, value = text.split(":", 1)
                    headers[key.strip().lower()] = value.strip()
            length = int(headers.get("content-length", 0) or 0)
            if length <= 0:
                continue
            body = stdin.read(length).decode("utf-8")
            try:
                message = json.loads(body)
            except json.JSONDecodeError:
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": PARSE_ERROR, "message": "parse error"}})
                continue
            self.handle(message)
            if message.get("method") == "shutdown":
                return

    def send(self, payload: dict[str, Any]) -> None:
        if self._out is None:
            if "method" in payload:
                self.notifications.append(payload)
            return
        text = json.dumps(payload, ensure_ascii=False)
        # (a byte of a C source that is not UTF-8 is a surrogate escape: written as the JSON escape \udcXX, C spec
        # §12.21.3; UTF-8 cannot encode it)
        data = text.encode("utf-8", "backslashreplace") if any("\udc80" <= c <= "\udcff" for c in text) \
            else text.encode("utf-8")
        self._out.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
        self._out.write(data)
        self._out.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def _log(self, message: dict[str, Any], outcome: str, seconds: float) -> None:
        """ORION_ENGINE_LOG=<file>: one line per request (time, method, kind/symbol, outcome, ms)."""
        target = os.environ.get("ORION_ENGINE_LOG")
        if not target:
            return
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        fields = [time.strftime("%Y-%m-%dT%H:%M:%S"), str(message.get("method", ""))]
        for key in ("kind", "file", "symbol"):
            if params.get(key) is not None:
                fields.append(f"{key}={params[key]}")
        fields += [outcome, f"{seconds * 1000:.1f}ms"]
        try:
            with open(target, "a", encoding="utf-8") as log:
                log.write("\t".join(fields) + "\n")
        except OSError:
            pass

    def handle(self, message: dict[str, Any]) -> None:
        started = time.perf_counter()
        try:
            self._handle(message)
        finally:
            self._log(message, getattr(self, "_outcome", "?"), time.perf_counter() - started)

    def _handle(self, message: dict[str, Any]) -> None:
        msg_id = message.get("id")
        self._outcome = "ok"
        self._envelope = {}
        try:
            result = self.dispatch(message.get("method", ""), message.get("params"))
        except RpcError as error:
            self._outcome = f"error {error.code}"
            if msg_id is not None:
                self.send({"jsonrpc": "2.0", "id": msg_id, "error": error.payload()})
            return
        except Exception as error:   # keep the process alive; report to the caller
            self._outcome = f"error {INTERNAL_ERROR} {type(error).__name__}"
            if msg_id is not None:
                self.send({"jsonrpc": "2.0", "id": msg_id,
                           "error": {"code": INTERNAL_ERROR, "message": f"{type(error).__name__}: {error}"}})
            return
        if isinstance(result, dict) and result.get("unsupported"):
            self._outcome = "unsupported"
        if msg_id is not None:
            self.send({"jsonrpc": "2.0", "id": msg_id, "result": result, **self._envelope})

    # ---------------------------------------------------------------- dispatch
    def dispatch(self, method: str, params: Any = None) -> Any:
        if method != "shutdown" and method not in PARAMS:
            raise RpcError(METHOD_NOT_FOUND, f"未対応のメソッドです: {method}", {"method": method})
        if method == "shutdown":
            return {"ok": True}
        params = check_params(method, params)
        if method == "initialize":
            return self.initialize(params)
        if method == "resolve/symbol":
            return self.resolve_symbol(params["file"], params["line"], params.get("column", 0))
        if method == "document/symbols":
            return self.document_symbols(params["file"])
        if method == "document/errors":
            return self.document_errors(params["file"])
        if method == "resolve/blockRange":
            return self.block_range(params["file"], params["line"])
        if method == "graph/build":
            return self.build(params)
        if method == "workspace/analyze":
            return self.analyze(params.get("files") or [])
        if method == "workspace/list":
            return self.list_symbols(params["kind"], params.get("files") or [], bool(params.get("includeSystem")))
        if method == "symbol/details":
            # triview_engine's contract: not provided here, so Tri-View uses its built-in details
            return {"unsupported": True}
        file = params.get("file")      # workspace/invalidate: memory and disk
        disk = _disk_cache()
        removed = 0
        if file:
            rel = self.rel(file)
            for key in [k for k in self._graphs if k[0] == rel]:
                del self._graphs[key]
            self._merged.clear()
            if disk is not None:
                removed = disk.invalidate(self.root / rel, cache_dir=self.cache_dir)
        else:
            self._graphs.clear()
            self._merged.clear()
            self.analyzed = []
            if disk is not None:
                removed = disk.invalidate(None, cache_dir=self.cache_dir)
        return {"ok": True, "disk": removed if disk is not None else None}

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

        self.root = Path(params.get("rootPath") or Path.cwd()).resolve()
        self.include_dirs = tuple(str(self.root / d) if not Path(d).is_absolute() else d
                                  for d in params.get("includeDirs") or ())
        self.defines = tuple(params.get("defines") or ())
        self.cache_dir = params.get("cacheDir") or None
        self.use_cache = params.get("useCache", True)
        self.strict = bool(params.get("strict", False))
        self._graphs.clear()
        self._merged.clear()
        self.warnings = []
        started = time.perf_counter()
        try:
            self.preprocessor = select_preprocessor().info()
            if self.preprocessor.get("warning"):          # orion-cpp without a target profile
                self.warnings.append(self.preprocessor["warning"])
            if self.preprocessor.get("note"):             # orion-cpp with the built-in target
                self.warnings.append(self.preprocessor["note"])
        except PreprocessorNotFound as error:
            self.preprocessor = None
            self.warnings.append(f"前処理系が見つからない(.c は解析できない、.i は可): {error}")
        return {
            "engine": {"name": ENGINE_NAME, "version": __version__},
            "schemaVersion": "1.0",
            "scripts": str(Path(__file__).resolve().parent.parent),
            "capabilities": {kind: True for kind in SUPPORTED_KINDS} | {
                "resolveSymbol": True, "documentSymbols": True, "blockRange": True},
            "preprocessor": self.preprocessor,
            "warnings": list(self.warnings),
            "stats": {"cache": self.cache_info(), "seconds": round(time.perf_counter() - started, 3)},
        }

    def cache_info(self) -> dict[str, Any]:
        """The cache layers: process memory always, the disk cache when orionparser.graph.cache is there."""
        disk = _disk_cache()
        info: dict[str, Any] = {"memory": True, "disk": bool(disk is not None and self.use_cache)}
        if disk is not None:
            info["dir"] = str(self.cache_dir or disk.default_cache_dir())
        return info

    # ---------------------------------------------------------------- graphs
    def rel(self, file: str) -> str:
        path = Path(file)
        if path.is_absolute():
            try:
                return path.resolve().relative_to(self.root).as_posix()
            except ValueError:
                return path.as_posix()
        return Path(file).as_posix()

    def graph_of(self, file: str, defines: tuple[str, ...] | None = None):
        """The graph of one file (cached by path, defines and mtime); analysis failures raise -32001."""
        from orionparser.graph.c_builder import build_c_graph
        from orionparser.languages.c.source_map import analyze_c_unit

        rel = self.rel(file)
        defines = self.defines if defines is None else defines
        path = self.root / rel if not Path(rel).is_absolute() else Path(rel)
        started = time.perf_counter()
        try:
            mtime = path.stat().st_mtime_ns
            hit = self._graphs.get((rel, defines))
            if hit and hit[0] == mtime:
                self._last.append({"file": rel, "cache": "memory",
                                   "seconds": round(time.perf_counter() - started, 4)})
                return hit[1]
            if tuple(defines) != tuple(self.defines):
                # another configuration (graph/build variants): through the one entry point
                # graph.variants.graph_for_config (taken from the all-branch graph when it can be, else
                # preprocessed again; stats.graphs[].variants_source says which)
                full, note = self._all_branch_graph(rel, path, mtime)
                if full is not None:
                    from orionparser.graph.variants import graph_for_config
                    graph = graph_for_config(full, list(defines))
                    self._graphs[(rel, defines)] = (mtime, graph)
                    record = {"file": rel, "cache": "all-branch", "variants_source": graph.graph["variants_source"],
                              "seconds": round(time.perf_counter() - started, 4)}
                    if graph.graph.get("variants_reason"):
                        record["variants_reason"] = graph.graph["variants_reason"][:200]
                    self._last.append(record)
                    return graph
                self._variant_note = note
            disk = _disk_cache() if self.use_cache else None
            if disk is not None:          # layer 2: the on-disk cache (headers are checked by it)
                graph = disk.load_or_build(path, include_dirs=self.include_dirs, defines=defines, root=self.root,
                                           cache_dir=self.cache_dir, use_cache=True, tolerant=not self.strict)
                layer = "disk" if (graph.graph.get("cache") or {}).get("hit") else "miss"
            else:
                unit = analyze_c_unit(path, include_dirs=self.include_dirs, defines=defines, root=self.root,
                                      tolerant=not self.strict)
                graph = build_c_graph(unit, root=self.root)
                layer = "miss"
        except (ValueError, OSError) as error:
            raise analysis_error(rel, error) from error
        self._graphs[(rel, defines)] = (mtime, graph)
        gc.collect()
        gc.freeze()    # the cached graph is long-lived: keep it out of later collections (sqlite3.c: ~1M objects)
        record = {"file": rel, "cache": layer, "seconds": round(time.perf_counter() - started, 4)}
        if tuple(defines) != tuple(self.defines):
            record["variants_source"] = "repreprocessed"
            note = getattr(self, "_variant_note", None)
            if note:
                record["variants_reason"] = note
        self._variant_note = None
        self._last.append(record)
        return graph

    ALL_BRANCH_MAX_NODES = 60000      # larger files are preprocessed again (the all-branch graph is too slow)

    def _all_branch_graph(self, rel, path, mtime):
        """(the file's all-branch graph, None), or (None, why there is none)."""
        try:
            from orionparser.graph.variants import build_all_variants
            from orionparser.languages.c.preprocess import OrionCpp, select_preprocessor
        except ImportError:
            return None, "全分岐グラフが使えない"
        if not isinstance(select_preprocessor(), OrionCpp):
            return None, "全分岐グラフは組込みの前処理系でだけ作る"
        cache = self.__dict__.setdefault("_all_branches", {})
        hit = cache.get(rel)
        if hit is None or hit[0] != mtime:
            default = self.graph_of(rel, tuple(self.defines))       # cached; its size decides
            if default.number_of_nodes() > self.ALL_BRANCH_MAX_NODES:
                return None, f"ノード数 {default.number_of_nodes()} の大きなファイルは全分岐グラフを作らない"
            try:
                full = build_all_variants(path, include_dirs=self.include_dirs, defines=list(self.defines),
                                          root=self.root, max_runs=64)
            except (ValueError, OSError) as error:
                return None, f"全分岐グラフを作れない: {str(error)[:160]}"
            cache[rel] = hit = (mtime, full)
        return hit[1], None

    def project_graph(self, file: str, defines: tuple[str, ...]):
        """The file merged with every file of workspace/analyze (§7), and how many files that is."""
        from orionparser.graph.project import merge_graphs

        rel = self.rel(file)
        files = list(dict.fromkeys(self.analyzed + [rel]))
        if len(files) == 1:
            return self.graph_of(rel, defines), files
        graphs, used = [], []
        for name in files:
            try:
                graphs.append(self.graph_of(name, defines))
                used.append(name)
            except RpcError:
                if name == rel:
                    raise
        key = (defines,) + tuple((name, self._graphs[(name, defines)][0]) for name in used)
        merged = self._merged.get(key)
        if merged is None:
            merged = merge_graphs(graphs)
            merged.graph["root"] = str(self.root)
            self._merged = {key: merged}
        return merged, used

    def analyze(self, files: list[str]) -> dict[str, Any]:
        total = len(files)
        failed = []
        for index, file in enumerate(files):
            self.notify("$/progress", {"message": file, "percentage": int(index * 100 / total) if total else 100})
            try:
                self.graph_of(file)
                if self.rel(file) not in self.analyzed:
                    self.analyzed.append(self.rel(file))
            except RpcError as error:
                failed.append({"file": file, "message": error.message, "kind": error.data["kind"]})
        self.notify("$/progress", {"message": "done", "percentage": 100})
        errors = {}
        for file in files:
            hit = self._graphs.get((self.rel(file), tuple(self.defines)))
            if hit and hit[1].graph.get("errors"):
                errors[self.rel(file)] = hit[1].graph["errors"]
        result = {"analyzed": total - len(failed), "failed": failed}
        if errors:
            result["errors"] = errors        # files with ranges that could not be analyzed (spec §13)
        return result

    def list_symbols(self, kind: str, files: list[str], include_system: bool) -> dict[str, Any]:
        """``workspace/list``: the rows ``orion-parser list --kind`` prints (graph/lists.py), of ``files``
        (default: every file given to workspace/analyze) merged as one project."""
        from orionparser.graph.lists import ListError, build_rows, columns_of
        from orionparser.graph.project import merge_graphs

        names = list(dict.fromkeys(self.rel(f) for f in files)) or list(self.analyzed)
        if not names:
            raise RpcError(INVALID_PARAMS, "一覧にするファイルが無い: files を渡すか、先に workspace/analyze を呼ぶ",
                           {"kind": "no-files"})
        python = [n.lower().endswith((".py", ".pyi")) for n in names]
        if any(python):
            return self._list_python(kind, names, all(python))
        graphs = [self.graph_of(name) for name in names]
        graph = graphs[0] if len(graphs) == 1 else merge_graphs(graphs)
        try:
            rows = build_rows(graph, kind, include_system=include_system)
        except ListError as error:
            raise RpcError(INVALID_PARAMS, str(error), {"kind": "unknown-kind"}) from error
        result = {"kind": kind, "files": names, "columns": columns_of(rows), "rows": rows}
        if graph.graph.get("errors"):
            result["errors"] = graph.graph["errors"]
        return result

    def _list_python(self, kind: str, names: list[str], only_python: bool) -> dict[str, Any]:
        """``workspace/list`` of Python files: one project of them (graph/py_lists.py; ``file`` in the rows is
        relative to the folder the files share, as ``orion-parser list`` prints it)."""
        from orionparser.graph.lists import ListError, columns_of
        from orionparser.graph.py_lists import PY_EXTRA, build_py_rows
        from orionparser.graph.py_project import build_py_project

        if not only_python:
            raise RpcError(INVALID_PARAMS, "C と Python のファイルは同時に一覧にできない", {"kind": "mixed-languages"})
        paths = [self.root / n if not Path(n).is_absolute() else Path(n) for n in names]
        try:
            graph = build_py_project(paths, use_cache=self.use_cache, cache_dir=self.cache_dir)
            rows = build_py_rows(graph, kind)
        except ListError as error:
            raise RpcError(INVALID_PARAMS, str(error), {"kind": "unknown-kind"}) from error
        except (ValueError, OSError) as error:
            raise analysis_error(names[0], error) from error
        return {"kind": kind, "files": names, "columns": columns_of(rows, PY_EXTRA), "rows": rows}

    # ---------------------------------------------------------------- symbols
    def _symbol(self, g, node: str, rel: str) -> dict[str, Any] | None:
        data = g.nodes[node]
        kind = data["kind"]
        file = M.id_path(data["file"], self.root)
        start, end = data["line"], data.get("end_line") or data["line"]
        if kind == M.FUNC:
            info = {"name": data["name"], "kind": "function", "scope": file, "detail": data.get("type", "")}
            if data.get("doc"):
                info["wamei"] = data["doc"].split("\n", 1)[0].strip()
        elif kind == M.VAR:
            role = data.get("role")
            if role not in VAR_KIND:
                return None
            scope = data.get("scope") if role in ("local", "param", "field") else file
            info = {"name": data["name"], "kind": VAR_KIND[role], "scope": scope or file,
                    "detail": data.get("type", "")}
        elif kind == M.TYPE:
            if not data["name"]:
                return None
            info = {"name": data["name"], "kind": TYPE_KIND.get(data["category"], "typedef"), "scope": file,
                    "detail": f"{data['category']} {data['name']}"}
        elif kind == M.MACRO:
            info = {"name": data["name"], "kind": "macro", "scope": file, "detail": data.get("text", "")}
        else:
            return None
        info.update({"line": start, "endLine": end, "file": file, "range": {"startLine": start, "endLine": end},
                     "id": node})
        if kind == M.VAR and data.get("role") in ("local", "param"):
            owner = self._owner_range(g, data.get("scope"), file)
            if owner:
                info["range"] = {"startLine": owner[0], "endLine": owner[1]}
        return info

    @staticmethod
    def _owner_range(g, name, file):
        for node, data in g.nodes(data=True):
            if data["kind"] == M.FUNC and data["name"] == name and data.get("is_definition"):
                return data["line"], data["end_line"]
        return None

    def document_errors(self, file: str) -> dict[str, Any]:
        """``document/errors``: what the tolerant mode skipped in ``file`` (spec §13)."""
        g = self.graph_of(file)
        return {"file": self.rel(file), "errors": list(g.graph.get("errors", ())),
                "assumedTypes": list(g.graph.get("assumed_types", ()))}

    def document_symbols(self, file: str) -> list[dict[str, Any]]:
        g = self.graph_of(file)
        if g.graph.get("errors"):
            self._envelope["errors"] = list(g.graph["errors"])    # the result stays a list; errors ride beside it
        rel = self.rel(file)
        out = []
        for node, data in g.nodes(data=True):
            if data.get("in_system_header") or M.id_path(data["file"], self.root) != rel:
                continue
            kind = data["kind"]
            if kind == M.FUNC and data.get("builtin"):
                continue
            if kind == M.VAR and data.get("role") not in ("global", "enumerator"):
                continue
            if kind not in (M.FUNC, M.VAR, M.TYPE, M.MACRO):
                continue
            info = self._symbol(g, node, rel)
            if info is not None:
                out.append(info)
        out.sort(key=lambda s: (s["line"], s["name"]))
        return out

    def resolve_symbol(self, file: str, line: int, column: int) -> dict[str, Any] | None:
        """The identifier at (line, 0-based column), resolved through the graph (Use → ref target first)."""
        rel = self.rel(file)
        g = self.graph_of(file)
        path = self.root / rel
        try:
            text = path.read_text(encoding="utf-8", errors="replace").split("\n")[line - 1]
        except (OSError, IndexError):
            return None
        matches = list(_IDENT.finditer(text))
        hit = next((m for m in matches if m.start() <= column < m.end()), None) or             next((m for m in matches if m.end() == column), None)    # cursor just after the word
        if hit is None:
            return None
        name, start = hit[0], hit.start() + 1
        here = self._line_index(rel, g).get(line, [])
        # 1. a use of the name on this line: follow its ref edge
        uses = sorted((abs((d.get("col") or 0) - start), n) for n, d in here if d["kind"] == M.USE and d["name"] == name)
        for _, use in uses:
            for _, target, edge in g.out_edges(use, data=True):
                if edge["layer"] == M.REF:
                    if g.nodes[target]["kind"] == M.UNRESOLVED:
                        return None
                    found = self._symbol(g, target, rel)
                    if found is not None:
                        found["column"] = start - 1
                        return found
        # 2. a declaration of the name on this line
        for node, data in here:
            if data["kind"] in (M.FUNC, M.VAR, M.TYPE, M.MACRO) and data.get("name") == name:
                found = self._symbol(g, node, rel)
                if found is not None:
                    found["column"] = start - 1
                    return found
        # 3. scope lookup: locals of the enclosing function, then file scope, then types and macros
        host = None
        for node, data in g.nodes(data=True):
            if data["kind"] == M.FUNC and data.get("is_definition") and \
                    M.id_path(data["file"], self.root) == rel and data["line"] <= line <= data["end_line"]:
                host = data["name"]
        candidates = []
        for node, data in g.nodes(data=True):
            if data.get("name") != name or data["kind"] not in (M.FUNC, M.VAR, M.TYPE, M.MACRO):
                continue
            rank = 9
            if data["kind"] == M.VAR and data.get("role") in ("local", "param"):
                rank = 0 if data.get("scope") == host else 9
            elif data["kind"] == M.VAR and data.get("role") in ("global", "enumerator"):
                rank = 1
            elif data["kind"] == M.FUNC:
                rank = 2
            elif data["kind"] == M.TYPE:
                rank = 3 if data["category"] == "typedef" else 4
            elif data["kind"] == M.MACRO:
                rank = 5
            if rank < 9:
                candidates.append((rank, data["line"], node))
        for _, _, node in sorted(candidates):
            found = self._symbol(g, node, rel)
            if found is not None:
                found["column"] = start - 1
                return found
        return None

    def _line_index(self, rel: str, g) -> dict[int, list]:
        cached = self._lines.get(rel)
        if cached is not None and cached[0] is g:
            return cached[1]
        index: dict[int, list] = {}
        for node, data in g.nodes(data=True):
            if not data.get("in_system_header") and M.id_path(data["file"], self.root) == rel:
                index.setdefault(data["line"], []).append((node, data))
        self._lines[rel] = (g, index)
        return index

    def block_range(self, file: str, line: int) -> dict[str, int] | None:
        """The innermost block (function, compound statement, if/switch/loop) containing ``line``."""
        g = self.graph_of(file)
        rel = self.rel(file)
        best = None
        for _, data in g.nodes(data=True):
            if data["kind"] not in (M.BLOCK, M.SEL, M.LOOP) and not (data["kind"] == M.FUNC
                                                                    and data.get("is_definition")):
                continue
            if data["kind"] == M.SEL and data.get("type") in ("case", "default"):
                continue
            if M.id_path(data["file"], self.root) != rel:
                continue
            start, end = data["line"], data.get("end_line") or data["line"]
            if start <= line <= end and (best is None or end - start <= best[1] - best[0]):
                best = (start, end)
        return {"startLine": best[0], "endLine": best[1]} if best else None

    # ---------------------------------------------------------------- figures
    def build(self, request: dict[str, Any]) -> dict[str, Any]:
        """graph/build: the four figures; other kinds are {unsupported: true}.

        ``variants`` ({switch: bool}, Tri-View VisualizeRequest) fixes compile switches: true ones are
        defined (-D) and the file is preprocessed again (cached per set of defines); false ones are left
        undefined, which cannot undo a ``#define`` in the source (said in the warnings).  Call trees look
        through every file of workspace/analyze merged with this one (§7).
        """
        from orionparser.graph.views import ViewError, _preprocessor, build_view

        kind = request["kind"]
        if kind not in SUPPORTED_KINDS:
            return {"unsupported": True, "kind": kind}
        started = time.perf_counter()
        rel = self.rel(request["file"])
        symbol = request.get("symbol") or None
        options: dict[str, Any] = {"file": rel}
        if request.get("line"):
            options["line"] = request["line"]
        if kind == "calltree":
            mode = request.get("mode", "both")
            options["depth"] = 0 if mode == "parent" else request.get("depth", 2)
            options["caller_depth"] = 0 if mode == "child" else request.get("callerDepth", 2)
        if kind == "dfd" and request.get("scope") and request["scope"] != "(global)":
            options["scope"] = request["scope"]
        if request.get("labels"):
            options["labels"] = request["labels"]
        variants = request.get("variants") or {}
        compare = request.get("compare")
        notes = []
        self._last = []
        defines = self._defines(variants, notes, "スイッチを固定して前処理し直した")
        if compare is not None:
            other = compare.get("variants") or {}
            if not isinstance(other, dict):
                raise RpcError(INVALID_PARAMS, "graph/build: compare.variants の型が違う(期待: object {スイッチ名: boolean})",
                               {"invalid": ["compare.variants"]})
            compare_defines = self._defines(other, notes, "比較の構成")
        g, files = self._figure_graph(kind, rel, defines)
        if kind == "calltree":
            notes.append({"level": "info", "message": f"呼び元・呼び先は解析済みの {len(files)} ファイルの範囲"
                          "(workspace/analyze で範囲を足せる): " + ", ".join(files)})
        try:
            if compare is not None:
                target, _ = self._figure_graph(kind, rel, compare_defines)
                view = build_view(target, kind, symbol, baseline=g, **options)
                view["compare"] = {"base": _describe(variants), "target": _describe(other)}
                view["title"] += f" (差分: {_describe(variants)} → {_describe(other)})"
            else:
                view = build_view(g, kind, symbol, **options)
        except ViewError as error:
            view = {"schemaVersion": "1.0", "kind": kind, "title": f"{kind}: {symbol or rel}",
                    "origin": {"file": rel, "line": int(request.get("line") or 1), "symbol": symbol or "",
                               "trigger": "command"},
                    "defines": {}, "nodes": [], "edges": [],
                    "warnings": [{"level": "error", "message": str(error)}],
                    "preprocessor": _preprocessor(g)}
        view["warnings"] = list(view["warnings"]) + notes
        if g.graph.get("errors"):
            errors = g.graph["errors"]
            view["errors"] = list(errors)
            view["warnings"].append({"level": "warn", "message": f"解析できない範囲が {len(errors)} 箇所あり飛ばした: "
                                     + ", ".join(f"{e['file']}:{e['line']}" for e in errors[:5])
                                     + (" …" if len(errors) > 5 else "")})
        if variants:
            view["variantState"] = {name: bool(value) for name, value in variants.items()}
            view["defines"] = {name: "1" for name, value in variants.items() if value}
        if request.get("trigger"):
            view["origin"]["trigger"] = request["trigger"]
        _triview_labels(view)
        view["elapsedMs"] = round((time.perf_counter() - started) * 1000, 1)
        layers = [item["cache"] for item in self._last]
        view["stats"] = {"cache": "miss" if "miss" in layers else ("disk" if "disk" in layers else "memory"),
                         "graphs": list(self._last), "seconds": round(time.perf_counter() - started, 4)}
        return view

    def _defines(self, variants: dict[str, Any], notes: list, title: str) -> tuple[str, ...]:
        """The defines of one configuration: true switches are -D, false ones stay undefined."""
        if not variants:
            return self.defines
        on = sorted(name for name, value in variants.items() if value)
        off = sorted(name for name, value in variants.items() if not value)
        notes.append({"level": "info", "message": f"{title}: " + ", ".join(
            [f"{n}=1" for n in on] + [f"{n}=未定義" for n in off])})
        if off:
            notes.append({"level": "info", "message": "false のスイッチは未定義として扱う(ソース内の #define は"
                                                      "打ち消せない): " + ", ".join(off)})
        return tuple(self.defines) + tuple(name for name in on if name not in self.defines)

    def _figure_graph(self, kind: str, rel: str, defines: tuple[str, ...]):
        if kind == "calltree":
            return self.project_graph(rel, defines)
        return self.graph_of(rel, defines), [rel]


def main() -> None:
    os.environ.setdefault("PYTHONUTF8", "1")
    Server().run()
