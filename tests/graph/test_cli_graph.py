"""`orion-parser graph` (docs/specs/c-property-graph-spec.md §9)."""
import subprocess
import sys

import pytest

SOURCE = """\
struct pt { int x; struct pt *next; };
static struct pt g_pt;
int add(int a, int b) { return a + b; }
void run(int n)
{
    if (n > 0)
        g_pt.x = add(n, 1);
}
"""
SYMBOL = {"calltree": "run", "flowchart": "run", "dfd": "g_pt", "structgraph": "pt"}


def orion(*args):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True,
                          env={**__import__("os").environ, "PYTHONUTF8": "1"})


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cli")
    (folder / "prog.c").write_text(SOURCE, encoding="utf-8")
    path = folder / "prog.i"
    path.write_text('# 1 "prog.c"\n' + SOURCE, encoding="utf-8")
    return path


@pytest.mark.parametrize("kind", sorted(SYMBOL))
@pytest.mark.parametrize("fmt", ["json", "mermaid", "dot", "svg"])
def test_graph_kinds_and_formats(source, kind, fmt, tmp_path):
    out = tmp_path / f"fig.{fmt}"
    result = orion("graph", source, "--kind", kind, "--symbol", SYMBOL[kind], "--format", fmt, "-o", out)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert out.read_text(encoding="utf-8").strip()


def test_graph_to_stdout_with_depth(source):
    result = orion("graph", source, "--kind", "calltree", "--symbol", "add", "--format", "json", "--depth", "1",
                   "--caller-depth", "1")
    assert result.returncode == 0
    text = result.stdout.decode("utf-8")
    assert '"callerDepth": 1' in text and '"label": "run"' in text


def test_missing_symbol_exits_1_with_reason(source):
    result = orion("graph", source, "--kind", "flowchart", "--symbol", "nothing_here", "--format", "svg")
    assert result.returncode == 1
    assert "nothing_here" in result.stderr.decode("utf-8", "replace")
    assert not result.stdout.strip()


def test_syntax_error_exits_1(tmp_path):
    bad = tmp_path / "bad.i"
    bad.write_text('# 1 "bad.c"\nint f( {\n', encoding="utf-8")
    result = orion("graph", bad, "--kind", "calltree", "--format", "json", "--strict")
    assert result.returncode == 1
    assert "bad" in result.stderr.decode("utf-8", "replace")
