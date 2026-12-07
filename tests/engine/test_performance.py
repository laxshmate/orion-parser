"""Second figure of a large file from the engine's memory cache: no whole-graph work per figure.

The file is generated (thousands of functions), so the test needs no corpus and no preprocessor (.i).
Measured on this machine: ~0.005 s per figure after the first; the threshold keeps a wide margin.
sqlite3.c (354k nodes): 2nd flowchart 0.003 s, dfd 0.08 s, the 2,986-node sqlite3VdbeExec 0.3 s.
"""
import time

from orionparser.engine import Server

FUNCTIONS = 2500
THRESHOLD = 1.0


def _source():
    parts = ["int g_total;", "struct rec { int a; struct rec *next; };"]
    for i in range(FUNCTIONS):
        callee = f"f{i - 1}(x - 1);" if i else "g_total++;"
        parts.append(f"int f{i}(int x)\n{{\n    int s = 0;\n    if (x > {i % 7}) {{\n        s = x * 2;\n"
                     f"        {callee}\n    }}\n    while (s < 10) s++;\n    g_total += s;\n    return s;\n}}")
    return "\n".join(parts) + "\n"


def test_second_figure_from_memory_is_fast(tmp_path):
    (tmp_path / "big.i").write_text('# 1 "big.c"\n' + _source(), encoding="utf-8")
    server = Server()
    server.dispatch("initialize", {"rootPath": str(tmp_path), "cacheDir": str(tmp_path / "cache")})
    first = server.dispatch("graph/build", {"kind": "flowchart", "file": "big.i", "symbol": "f10"})
    assert first["stats"]["cache"] == "miss" and len(first["nodes"]) > 5
    for kind, symbol in (("flowchart", f"f{FUNCTIONS - 5}"), ("calltree", "f1200"), ("dfd", "s"),
                         ("structgraph", "rec"), ("flowchart", "f7")):
        started = time.perf_counter()
        view = server.dispatch("graph/build", {"kind": kind, "file": "big.i", "symbol": symbol, "scope": "f7"})
        seconds = time.perf_counter() - started
        assert view["stats"]["cache"] == "memory", (kind, view["stats"])
        assert view["nodes"], (kind, view["warnings"])
        assert seconds < THRESHOLD, (kind, symbol, round(seconds, 3))
