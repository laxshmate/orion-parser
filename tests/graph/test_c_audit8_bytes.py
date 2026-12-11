"""Audit8 R15 (C spec §12.21.3): a source that is not UTF-8 (Latin-1 bytes) is analyzed without a crash - the values
take the bytes, and every output can be written."""
import json
import os
from pathlib import Path
import subprocess
import sys

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

LATIN1 = b'const char *s = "caf\xe9";\nenum { L = sizeof("caf\xe9"), C = \'\xe9\', T = \'a\xe9\' };\n' \
         b'/* caf\xe9 */ int use(void) { return L + C + T + s[0]; }\n'


def _values(graph):
    return {d.get("name"): d.get("value") for _, d in graph.nodes(data=True) if d.get("role") == "enumerator"}


def test_latin1_values_are_the_bytes(tmp_path):
    source = tmp_path / "l.c"
    source.write_bytes(LATIN1)
    graph = build_c_graph(analyze_c_unit(source, root=tmp_path), root=tmp_path)
    assert _values(graph) == {"L": 5, "C": -23, "T": 25065}


def test_latin1_outputs_are_written(tmp_path):
    source = tmp_path / "l.c"
    source.write_bytes(LATIN1)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    for fmt in ("json", "mermaid", "dot"):
        run = subprocess.run([sys.executable, "-m", "orionparser", "graph", "--kind", "dfd", "--symbol", "s",
                              "--no-cache", "--format", fmt, str(source)], capture_output=True, env=env)
        assert run.returncode == 0, run.stderr.decode("utf-8", "replace")[-400:]
        if fmt == "json":
            json.loads(run.stdout.decode("utf-8"))
    run = subprocess.run([sys.executable, "-m", "orionparser", "list", "--kind", "globals", "--format", "json",
                          str(source)], capture_output=True, env=env)
    assert run.returncode == 0, run.stderr.decode("utf-8", "replace")[-400:]
