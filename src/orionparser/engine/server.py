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
"""
from __future__ import annotations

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
        self._graphs: dict[str, tuple[int, Any]] = {}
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
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            self.handle(message)
            if message.get("method") == "shutdown":
                return

    def send(self, payload: dict[str, Any]) -> None:
        if self._out is None:
            if "method" in payload:
                self.notifications.append(payload)
            return
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._out.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
        self._out.write(data)
        self._out.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def handle(self, message: dict[str, Any]) -> None:
        msg_id = message.get("id")
        try:
            result = self.dispatch(message.get("method", ""), message.get("params") or {})
        except Exception as error:   # keep the process alive; report to the caller
            if msg_id is not None:
                self.send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32000, "message": str(error)}})
            return
        if msg_id is not None:
            self.send({"jsonrpc": "2.0", "id": msg_id, "result": result})

    # ---------------------------------------------------------------- dispatch
    def dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if method == "initialize":
            return self.initialize(params)
        if method == "shutdown":
            return {"ok": True}
        if method == "resolve/symbol":
            return self.resolve_symbol(params["file"], int(params["line"]), int(params.get("column", 0)))
        if method == "document/symbols":
            return self.document_symbols(params["file"])
        if method == "resolve/blockRange":
            return self.block_range(params["file"], int(params["line"]))
        if method == "graph/build":
            return self.build(params)
        if method == "workspace/analyze":
            return self.analyze(params.get("files") or [])
        if method == "workspace/invalidate":
            file = params.get("file")
            if file:
                self._graphs.pop(self.rel(file), None)
            else:
                self._graphs.clear()
            return {"ok": True}
        raise ValueError(f"未対応のメソッドです: {method}")

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

        self.root = Path(params.get("rootPath") or Path.cwd()).resolve()
        self.include_dirs = tuple(str(self.root / d) if not Path(d).is_absolute() else d
                                  for d in params.get("includeDirs") or ())
        self.defines = tuple(params.get("defines") or ())
        self._graphs.clear()
        self.warnings = []
        try:
            self.preprocessor = select_preprocessor().info()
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
        }

    # ---------------------------------------------------------------- graphs
    def rel(self, file: str) -> str:
        path = Path(file)
        if path.is_absolute():
            try:
                return path.resolve().relative_to(self.root).as_posix()
            except ValueError:
                return path.as_posix()
        return Path(file).as_posix()

    def graph_of(self, file: str):
        from orionparser.graph.c_builder import build_c_graph
        from orionparser.languages.c.source_map import analyze_c_unit

        rel = self.rel(file)
        path = self.root / rel if not Path(rel).is_absolute() else Path(rel)
        mtime = path.stat().st_mtime_ns
        hit = self._graphs.get(rel)
        if hit and hit[0] == mtime:
            return hit[1]
        unit = analyze_c_unit(path, include_dirs=self.include_dirs, defines=self.defines, root=self.root)
        graph = build_c_graph(unit, root=self.root)
        self._graphs[rel] = (mtime, graph)
        return graph

    def analyze(self, files: list[str]) -> dict[str, Any]:
        total = len(files)
        failed = []
        for index, file in enumerate(files):
            self.notify("$/progress", {"message": file, "percentage": int(index * 100 / total) if total else 100})
            try:
                self.graph_of(file)
            except (ValueError, OSError) as error:
                failed.append({"file": file, "message": str(error)})
        self.notify("$/progress", {"message": "done", "percentage": 100})
        return {"analyzed": total - len(failed), "failed": failed}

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

    def document_symbols(self, file: str) -> list[dict[str, Any]]:
        g = self.graph_of(file)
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
        from orionparser.graph.views import ViewError, build_view

        kind = request.get("kind")
        if kind not in SUPPORTED_KINDS:
            return {"unsupported": True, "kind": kind}
        started = time.perf_counter()
        file = request.get("file", "")
        symbol = request.get("symbol") or None
        options: dict[str, Any] = {"file": self.rel(file)}
        if request.get("line"):
            options["line"] = int(request["line"])
        if kind == "calltree":
            depth = request.get("depth", 2)
            caller_depth = request.get("callerDepth", 2)
            mode = request.get("mode", "both")
            options["depth"] = 0 if mode == "parent" else depth
            options["caller_depth"] = 0 if mode == "child" else caller_depth
        if kind == "dfd" and request.get("scope") and request["scope"] != "(global)":
            options["scope"] = request["scope"]
        try:
            g = self.graph_of(file)
            view = build_view(g, kind, symbol, **options)
        except (ViewError, ValueError, OSError) as error:
            view = {"schemaVersion": "1.0", "kind": kind, "title": f"{kind}: {symbol or file}",
                    "origin": {"file": self.rel(file), "line": int(request.get("line") or 1), "symbol": symbol or "",
                               "trigger": request.get("trigger", "command")},
                    "defines": {}, "nodes": [], "edges": [],
                    "warnings": [{"level": "error", "message": str(error)}]}
        if request.get("trigger"):
            view["origin"]["trigger"] = request["trigger"]
        view["elapsedMs"] = round((time.perf_counter() - started) * 1000, 1)
        return view


def main() -> None:
    os.environ.setdefault("PYTHONUTF8", "1")
    Server().run()
