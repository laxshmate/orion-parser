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
def server(tmp_path_factory):
    s = Server()
    info = s.dispatch("initialize", {"rootPath": str(ROOT), "cacheDir": str(tmp_path_factory.mktemp("cache"))})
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
        "adc_poll()", "read_adc()", "set_flag()", "clear_flag()", "sensor_task()"}   # Tri-View: name()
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
    assert ("samples/adc.c", ()) in server._graphs
    assert server.dispatch("workspace/invalidate", {"file": SAMPLE})["ok"] is True
    assert not [k for k in server._graphs if k[0] == "samples/adc.c"]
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


def test_stdio_round_trip(tmp_path):
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"rootPath": str(ROOT)}},
        {"jsonrpc": "2.0", "id": 2, "method": "graph/build",
         "params": {"kind": "flowchart", "file": SAMPLE, "symbol": "sensor_task"}},
        {"jsonrpc": "2.0", "id": 3, "method": "nope/method", "params": {}},
        {"jsonrpc": "2.0", "id": 5, "method": "resolve/symbol", "params": {"file": SAMPLE}},
        {"jsonrpc": "2.0", "id": 6, "method": "graph/build", "params": {"kind": "flowchart", "file": "none.c"}},
        {"jsonrpc": "2.0", "id": 4, "method": "shutdown"},
    ]
    src = str(Path(__file__).resolve().parents[2] / "src")
    env = {**os.environ, "PYTHONPATH": src + os.pathsep + os.environ.get("PYTHONPATH", ""),
           "ORION_CACHE_DIR": str(tmp_path / "cache")}
    result = subprocess.run([sys.executable, "-m", "orionparser.engine"], input=b"".join(map(_frame, requests)),
                            capture_output=True, timeout=120, env=env)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    frames = {f["id"]: f for f in _read_frames(result.stdout)}
    assert frames[1]["result"]["capabilities"]["dfd"] is True
    graph = frames[2]["result"]
    assert graph["kind"] == "flowchart" and "loop-start" in {n["type"] for n in graph["nodes"]}
    assert any(n["label"] == "printf(\"idle %u\\n\", (unsigned)latch)" for n in graph["nodes"])
    assert frames[3]["error"]["code"] == -32601
    assert frames[5]["error"]["code"] == -32602 and "line" in frames[5]["error"]["message"]
    assert frames[6]["error"]["code"] == -32001
    assert frames[6]["error"]["data"] == {"file": "none.c", "kind": "not-found"}
    assert graph["preprocessor"]["name"] == frames[1]["result"]["preprocessor"]["name"]
    assert frames[4]["result"] == {"ok": True}


# -- error codes (JSON-RPC 2.0 §5.1) ---------------------------------------------------------------
def rpc_error(server, method, params):
    from orionparser.engine.server import RpcError
    with pytest.raises(RpcError) as caught:
        server.dispatch(method, params)
    return caught.value


def test_error_codes(server, tmp_path):
    error = rpc_error(server, "graph/unknown", {})
    assert error.code == -32601 and "graph/unknown" in error.message
    error = rpc_error(server, "resolve/symbol", {"file": SAMPLE})
    assert error.code == -32602
    assert error.message == "resolve/symbol: line が無い(期待: line: integer(1 始まり))"
    assert error.data == {"invalid": ["line"], "expected": {"line": "integer(1 始まり)"}}
    error = rpc_error(server, "graph/build", {"kind": "flowchart", "file": 3})
    assert error.code == -32602 and "file の型が違う(int)" in error.message and "string" in error.message
    error = rpc_error(server, "document/symbols", ["samples/adc.c"])
    assert error.code == -32602 and "file: string" in error.message
    error = rpc_error(server, "document/symbols", {"file": "samples/none.c"})
    assert (error.code, error.data) == (-32001, {"file": "samples/none.c", "kind": "not-found"})

    other = Server()
    other.dispatch("initialize", {"rootPath": str(tmp_path), "cacheDir": str(tmp_path / "cache"), "strict": True})
    (tmp_path / "bad.c").write_text("int ok;\nint f( {\n", encoding="utf-8")
    error = rpc_error(other, "graph/build", {"kind": "flowchart", "file": "bad.c", "symbol": "f"})
    assert (error.code, error.data) == (-32001, {"file": "bad.c", "kind": "syntax"})
    assert "bad.c:2:" in error.message                     # position in the original source
    (tmp_path / "inc.c").write_text('int a;\n#include "missing.h"\n', encoding="utf-8")
    error = rpc_error(other, "document/symbols", {"file": "inc.c"})
    assert (error.code, error.data) == (-32001, {"file": "inc.c", "kind": "preprocess"})
    assert "inc.c:2" in error.message and "missing.h" in error.message


# -- preprocessor, compile switches, files of workspace/analyze ------------------------------------
def test_graph_build_records_preprocessor(server):
    for kind, symbol in (("flowchart", "adc_poll"), ("calltree", "adc_poll"), ("dfd", "latch"),
                         ("structgraph", "sensor")):
        graph = server.dispatch("graph/build", {"kind": kind, "file": SAMPLE, "symbol": symbol})
        assert graph["preprocessor"] == {"name": server.info["preprocessor"]["name"],
                                         "version": server.info["preprocessor"]["version"]}


def test_graph_build_variants_preprocess_again(server):
    plain = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll"})
    assert "adc = filter(adc)" not in {n["label"] for n in plain["nodes"]}
    fixed = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                            "variants": {"FEATURE_A": True, "DEBUG": False}})
    node = next(n for n in fixed["nodes"] if n["label"] == "adc = filter(adc)")
    assert node["variants"] == ["FEATURE_A"] and node["location"]["line"] == 61
    assert fixed["variantState"] == {"FEATURE_A": True, "DEBUG": False}
    messages = [w["message"] for w in fixed["warnings"]]
    assert "スイッチを固定して前処理し直した: FEATURE_A=1, DEBUG=未定義" in messages
    assert any(m.startswith("false のスイッチは未定義として扱う") and "DEBUG" in m for m in messages)
    assert ("samples/adc.c", ("FEATURE_A",)) in server._graphs and ("samples/adc.c", ()) in server._graphs


def test_calltree_callers_from_analyzed_files(tmp_path):
    (tmp_path / "a.c").write_text("void g(void);\nvoid f(void) { g(); }\n", encoding="utf-8")
    (tmp_path / "b.c").write_text("void g(void) { }\nvoid local(void) { g(); }\n", encoding="utf-8")
    s = Server()
    s.dispatch("initialize", {"rootPath": str(tmp_path), "cacheDir": str(tmp_path / "cache")})
    alone = s.dispatch("graph/build", {"kind": "calltree", "file": "b.c", "symbol": "g"})
    assert {n["label"] for n in alone["nodes"]} == {"g()", "local()"}
    assert any("解析済みの 1 ファイルの範囲" in w["message"] for w in alone["warnings"])
    assert s.dispatch("workspace/analyze", {"files": ["a.c", "b.c"]}) == {"analyzed": 2, "failed": []}
    both = s.dispatch("graph/build", {"kind": "calltree", "file": "b.c", "symbol": "g"})
    assert {n["label"] for n in both["nodes"]} == {"g()", "local()", "f()"}
    f = next(n for n in both["nodes"] if n["label"] == "f()")
    assert f["location"] == {"file": "a.c", "line": 2} and f["metrics"]["level"] == 0
    assert any("解析済みの 2 ファイルの範囲" in w["message"] and "a.c" in w["message"] for w in both["warnings"])


def test_calltree_shows_indirect_candidates_across_files(tmp_path):
    (tmp_path / "a.c").write_text("typedef int (*fn_t)(int);\nint apply(fn_t cb, int v);\n"
                                  "static int k(int x) { return x; }\nint main(void) { return apply(k, 1); }\n",
                                  encoding="utf-8")
    (tmp_path / "b.c").write_text("typedef int (*fn_t)(int);\nint apply(fn_t cb, int v) { return cb(v); }\n",
                                  encoding="utf-8")
    s = Server()
    s.dispatch("initialize", {"rootPath": str(tmp_path), "cacheDir": str(tmp_path / "cache")})
    assert s.dispatch("workspace/analyze", {"files": ["a.c", "b.c"]}) == {"analyzed": 2, "failed": []}
    tree = s.dispatch("graph/build", {"kind": "calltree", "file": "b.c", "symbol": "apply"})
    (edge,) = [e for e in tree["edges"] if e["type"] == "call-indirect"]
    assert edge["resolution"] == "indirect" and edge["complete"] is True and edge["certainty"] == "candidate"
    assert edge["label"] == "via cb" and edge["to"].endswith("::k") and "note" not in edge
    # without a.c the parameter's callers are not known: the set is not closed
    alone = Server()
    alone.dispatch("initialize", {"rootPath": str(tmp_path), "cacheDir": str(tmp_path / "cache2")})
    tree = alone.dispatch("graph/build", {"kind": "calltree", "file": "b.c", "symbol": "apply"})
    assert not [e for e in tree["edges"] if e["type"] == "call-indirect"]
    assert any(e["certainty"] == "unresolved" for e in tree["edges"])
    assert any("候補は閉じていない" in w["message"] for w in tree["warnings"])


# -- two configurations in one figure, labels, cache layers ----------------------------------------
def test_graph_build_compare_two_configurations(server):
    graph = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                            "compare": {"variants": {"FEATURE_A": True}}})
    marks = {(n["change"], n["label"], n["location"]["line"]) for n in graph["nodes"] if n["change"] != "same"}
    assert marks == {("added", "adc = filter(adc)", 61), ("changed", "#if FEATURE_A", 61)}
    assert graph["compare"] == {"base": "既定の構成", "target": "FEATURE_A=1"}
    assert graph["title"] == "フローチャート: adc_poll (差分: 既定の構成 → FEATURE_A=1)"
    assert graph["diff"]["added"] >= 1 and graph["diff"]["removed"] == 0
    assert any(w["message"] == "比較の構成: FEATURE_A=1" for w in graph["warnings"])
    # the reverse direction removes the node
    back = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                           "variants": {"FEATURE_A": True}, "compare": {"variants": {}}})
    assert {(n["change"], n["label"]) for n in back["nodes"] if n["change"] == "removed"} == {
        ("removed", "adc = filter(adc)")}
    error = rpc_error(server, "graph/build", {"kind": "flowchart", "file": SAMPLE, "compare": {"variants": [1]}})
    assert error.code == -32602


def test_graph_build_labels_source_and_expanded(server):
    graph = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll"})
    decision = next(n for n in graph["nodes"] if n["type"] == "decision")
    assert (decision["label"], decision["expanded"], decision["labelSource"]) == ("adc > TH", "adc > 512", "source")
    old = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                          "labels": "expanded"})
    assert next(n for n in old["nodes"] if n["type"] == "decision")["label"] == "adc > 512"


def test_cache_layers_in_stats(tmp_path):
    import shutil
    (tmp_path / "w").mkdir()
    shutil.copy(ROOT / SAMPLE, tmp_path / "w" / "adc.c")
    cache = tmp_path / "cache"
    first = Server()
    info = first.dispatch("initialize", {"rootPath": str(tmp_path / "w"), "cacheDir": str(cache)})
    assert info["stats"]["cache"]["memory"] is True and info["stats"]["cache"]["dir"] == str(cache)
    request = {"kind": "flowchart", "file": "adc.c", "symbol": "adc_poll"}
    assert first.dispatch("graph/build", request)["stats"]["cache"] == "miss"
    assert first.dispatch("graph/build", request)["stats"]["cache"] == "memory"
    if not info["stats"]["cache"]["disk"]:
        pytest.skip("orionparser.graph.cache is not installed: the disk layer is not there")
    second = Server()                      # a new process: memory is empty, the disk cache answers
    second.dispatch("initialize", {"rootPath": str(tmp_path / "w"), "cacheDir": str(cache)})
    stats = second.dispatch("graph/build", request)["stats"]
    assert stats["cache"] == "disk" and stats["graphs"][0]["file"] == "adc.c"
    # invalidate drops both layers
    assert second.dispatch("workspace/invalidate", {"file": "adc.c"}) == {"ok": True, "disk": 1}
    assert second.dispatch("graph/build", request)["stats"]["cache"] == "miss"


def test_symbol_details_is_unsupported_so_triview_uses_its_own(server):
    assert server.dispatch("symbol/details", {"file": SAMPLE, "symbol": "latch", "kind": "variable"}) == {
        "unsupported": True}


def test_calltree_box_fields_for_triview(server):
    tree = server.dispatch("graph/build", {"kind": "calltree", "file": SAMPLE, "symbol": "adc_poll"})
    box = {n["label"]: n for n in tree["nodes"]}
    assert box["adc_poll()"]["metrics"]["center"] == 1 and box["adc_poll()"]["metrics"]["level"] == 1
    assert box["read_adc()"]["metrics"]["level"] == 2 and box["sensor_task()"]["metrics"]["level"] == 0
    assert box["read_adc()"]["wamei"] == "" and box["read_adc()"]["signature"] == "adc_t read_adc(void)"
    assert box["read_adc()"]["drillTo"] == {"kind": "calltree", "file": SAMPLE, "symbol": "read_adc", "line": 29}


def test_graph_build_variants_from_the_all_branch_graph(tmp_path):
    server = Server()
    server.dispatch("initialize", {"rootPath": str(ROOT), "cacheDir": str(tmp_path / "cache")})
    fixed = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                            "variants": {"FEATURE_A": True}})
    sources = [g["variants_source"] for g in fixed["stats"]["graphs"] if "variants_source" in g]
    assert sources == ["select_config"]                    # FEATURE_A's branch is aligned: not preprocessed again
    assert any(n["label"] == "adc = filter(adc)" for n in fixed["nodes"])
    debug = server.dispatch("graph/build", {"kind": "flowchart", "file": SAMPLE, "symbol": "adc_poll",
                                            "variants": {"DEBUG": True}})
    record = next(g for g in debug["stats"]["graphs"] if "variants_source" in g)
    # DEBUG's branch is the first statement after `case 1:` (it changes what the label holds)
    assert record["variants_source"] == "repreprocessed" and "adc.c:83" in record["variants_reason"]


@pytest.mark.parametrize("kind,symbol", [("flowchart", "adc_poll"), ("calltree", "adc_poll"), ("dfd", "latch"),
                                         ("structgraph", "sensor")])
def test_select_config_path_and_preprocessed_path_give_the_same_figure(tmp_path, kind, symbol):
    views = []
    for limit in (Server.ALL_BRANCH_MAX_NODES, 0):        # 0: never the all-branch graph
        server = Server()
        server.ALL_BRANCH_MAX_NODES = limit
        server.dispatch("initialize", {"rootPath": str(ROOT), "cacheDir": str(tmp_path / f"cache{limit}")})
        view = server.dispatch("graph/build", {"kind": kind, "file": SAMPLE, "symbol": symbol,
                                               "variants": {"FEATURE_A": True}})
        sources = {g.get("variants_source") for g in view["stats"]["graphs"]} - {None}
        assert sources == ({"select_config"} if limit else {"repreprocessed"}) or kind == "calltree"
        views.append({k: v for k, v in view.items() if k not in ("stats", "elapsedMs")})
    assert views[0] == views[1]
