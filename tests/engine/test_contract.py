"""Tri-View engine contract (docs/specs/c-property-graph-spec.md §10).

The same steps as vscode-triview/engine/test_engine.py, run against OrionParser's engine on
samples/adc.c.  Only the last step differs: ``graph/build kind=dfd symbol=latch`` is not unsupported
but returns a graph with a store and data-read/data-write edges.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.engine import Server
from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

ROOT = Path(r"C:\workspace\vscode-triview")
SAMPLE = "samples/adc.c"


def _ready():
    if not (ROOT / SAMPLE).exists():
        return "vscode-triview (samples/adc.c) is not here"
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return "no C preprocessor"
    return None


pytestmark = pytest.mark.skipif(_ready() is not None, reason=str(_ready()))


@pytest.fixture(scope="module")
def server():
    s = Server()
    info = s.dispatch("initialize", {"rootPath": str(ROOT)})
    s.info = info
    return s


def test_initialize(server):
    info = server.info
    assert info["capabilities"]["flowchart"] and info["capabilities"]["calltree"]
    assert info["capabilities"]["dfd"] and info["capabilities"]["structgraph"]
    assert info["engine"] == {"name": "orionparser", "version": info["engine"]["version"]}
    assert info["preprocessor"]["name"] and info["warnings"] == []
    assert Path(info["scripts"]).is_dir()


def test_same_steps_as_triview_engine_test(server):
    symbols = server.dispatch("document/symbols", {"file": SAMPLE})
    names = {s["name"] for s in symbols if s["kind"] == "function"}
    assert {"adc_poll", "sensor_task", "read_adc"} <= names, names

    src = (ROOT / SAMPLE).read_text(encoding="utf8").split("\n")
    line = next(i for i, t in enumerate(src, 1) if "adc = read_adc();" in t)
    col = src[line - 1].index("adc")
    resolved = server.dispatch("resolve/symbol", {"file": SAMPLE, "line": line, "column": col})
    assert resolved is not None and resolved["name"] == "adc", resolved
    assert (resolved["kind"], resolved["scope"], resolved["line"]) == ("variable", "adc_poll", 57)

    block = server.dispatch("resolve/blockRange", {"file": SAMPLE, "line": line})
    assert block and block["startLine"] <= line <= block["endLine"], block

    graph = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll"})
    assert graph["schemaVersion"] == "1.0", graph["schemaVersion"]
    assert graph["nodes"], "ノードが空"
    types = {n["type"] for n in graph["nodes"]}
    assert "start" in types and "end" in types, types
    assert "decision" in types, types
    lines = [n["location"]["line"] for n in graph["nodes"]]
    assert max(lines) > 1
    variant = [n for n in graph["nodes"] if n["variants"]]
    assert [n["variants"] for n in variant] == [["FEATURE_A"]]

    # the difference: dfd is supported
    dfd = server.dispatch("graph/build", {"kind": "dfd", "file": SAMPLE, "symbol": "latch"})
    assert not dfd.get("unsupported"), dfd
    assert [n["label"] for n in dfd["nodes"] if n["type"] == "store"] == ["latch"]
    edge_types = {e["type"] for e in dfd["edges"]}
    assert {"data-read", "data-write"} <= edge_types, edge_types
    writer = next(n for n in dfd["nodes"] if n["label"] == "latch = adc")
    assert writer["location"] == {"file": SAMPLE, "line": 68}


def test_calltree_structgraph_supported_and_others_not(server):
    tree = server.dispatch("graph/build", {"kind": "calltree", "file": SAMPLE, "symbol": "adc_poll"})
    assert not tree.get("unsupported") and {n["label"] for n in tree["nodes"]} == {
        "adc_poll", "read_adc", "set_flag", "clear_flag", "sensor_task"}
    struct = server.dispatch("graph/build", {"kind": "structgraph", "file": SAMPLE, "symbol": "sensor"})
    assert not struct.get("unsupported") and "struct sensor" in {n["label"] for n in struct["nodes"]}
    for kind in ("macrograph", "typegraph", "filegraph", "dossier", "difflens", "testitems"):
        assert server.dispatch("graph/build", {"kind": kind, "file": SAMPLE, "symbol": "TH"}) == {
            "unsupported": True, "kind": kind}


def test_resolve_symbol_kinds(server):
    src = (ROOT / SAMPLE).read_text(encoding="utf8").split("\n")

    def at(word, needle):
        line = next(i for i, t in enumerate(src, 1) if needle in t)
        return server.dispatch("resolve/symbol", {"file": SAMPLE, "line": line,
                                                  "column": src[line - 1].index(word)})

    assert at("read_adc", "adc = read_adc();")["kind"] == "function"
    assert at("latch", "latch = adc;")["kind"] == "variable"
    assert at("bit", "g_sensor.flags |= (1 << bit);")["kind"] == "parameter"
    assert at("flags", "g_sensor.flags |= (1 << bit);")["kind"] == "field"
    assert at("TH", "if (adc > TH)")["kind"] == "macro"
    assert at("sensor", "static struct sensor g_sensor;")["kind"] == "struct"
    assert at("adc_t", "static adc_t latch;")["kind"] == "typedef"
    assert at("if", "if (adc > TH)") is None


def test_cache_invalidate_and_analyze_progress(server):
    server.dispatch("document/symbols", {"file": SAMPLE})
    assert "samples/adc.c" in server._graphs
    assert server.dispatch("workspace/invalidate", {"file": SAMPLE}) == {"ok": True}
    assert "samples/adc.c" not in server._graphs
    server.notifications.clear()
    assert server.dispatch("workspace/analyze", {"files": [SAMPLE]}) == {"analyzed": 1, "failed": []}
    progress = [n for n in server.notifications if n["method"] == "$/progress"]
    assert progress and progress[-1]["params"]["percentage"] == 100
    assert server.dispatch("shutdown", {}) == {"ok": True}


def _frame(message):
    body = json.dumps(message).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def _read_frames(data):
    frames = []
    while data:
        header, _, rest = data.partition(b"\r\n\r\n")
        length = int(header.split(b":")[1])
        frames.append(json.loads(rest[:length].decode("utf-8")))
        data = rest[length:]
    return frames


def test_stdio_round_trip():
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"rootPath": str(ROOT)}},
        {"jsonrpc": "2.0", "id": 2, "method": "graph/build",
         "params": {"kind": "flowchart", "file": SAMPLE, "symbol": "sensor_task"}},
        {"jsonrpc": "2.0", "id": 3, "method": "nope/method", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "shutdown"},
    ]
    src = str(Path(__file__).resolve().parents[2] / "src")
    env = {**os.environ, "PYTHONPATH": src + os.pathsep + os.environ.get("PYTHONPATH", "")}
    result = subprocess.run([sys.executable, "-m", "orionparser.engine"], input=b"".join(map(_frame, requests)),
                            capture_output=True, timeout=120, env=env)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    frames = {f["id"]: f for f in _read_frames(result.stdout)}
    assert frames[1]["result"]["capabilities"]["dfd"] is True
    graph = frames[2]["result"]
    assert graph["kind"] == "flowchart" and "loop-start" in {n["type"] for n in graph["nodes"]}
    assert any(n["label"] == "printf(\"idle %u\\n\", (unsigned)latch)" for n in graph["nodes"])
    assert frames[3]["error"]["code"] == -32000
    assert frames[4]["result"] == {"ok": True}
