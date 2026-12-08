"""CLI `graph` / `analyze` options: --labels, --compare-define, --baseline-file, --no-cache, --cache-dir."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

ADC = Path("C:/workspace/vscode-triview/samples/adc.c")


def _cpp():
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


pytestmark = pytest.mark.skipif(not (_cpp() and ADC.exists()), reason="needs cpp and the Tri-View sample adc.c")


def graph(*args, cache=None):
    command = [sys.executable, "-m", "orionparser", "graph", *map(str, args)]
    command += ["--cache-dir", str(cache)] if cache else ["--no-cache"]
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")


def labels(view):
    return [node["label"] for node in view["nodes"]]


def test_labels_source_and_expanded():
    default = graph(ADC, "--kind", "flowchart", "--symbol", "adc_poll")
    assert default.returncode == 0, default.stderr
    assert "adc > TH" in labels(json.loads(default.stdout))
    expanded = graph(ADC, "--kind", "flowchart", "--symbol", "adc_poll", "--labels", "expanded")
    found = labels(json.loads(expanded.stdout))
    assert "adc > 512" in found and "adc > TH" not in found


def test_compare_define_marks_the_added_statement():
    result = graph(ADC, "--kind", "flowchart", "--symbol", "adc_poll", "--compare-define", "FEATURE_A")
    assert result.returncode == 0, result.stderr
    added = [(n["label"], n["location"]["line"]) for n in json.loads(result.stdout)["nodes"] if n.get("change") == "added"]
    assert ("adc = filter(adc)", 61) in added


def test_baseline_file(tmp_path):
    new = tmp_path / "new.c"
    new.write_text(ADC.read_text(encoding="utf-8").replace("    latch = adc;\n", "    latch = adc;\n    clear_flag(1);\n"),
                   encoding="utf-8")
    result = graph(new, "--kind", "flowchart", "--symbol", "adc_poll", "--baseline-file", ADC)
    assert result.returncode == 0, result.stderr
    added = [n["label"] for n in json.loads(result.stdout)["nodes"] if n.get("change") == "added"]
    assert any("clear_flag(1)" in label for label in added)
    broken = tmp_path / "old.c"
    broken.write_text("int f( {\n", encoding="utf-8")
    failed = graph(new, "--kind", "flowchart", "--symbol", "adc_poll", "--baseline-file", broken, "--strict")
    assert failed.returncode == 1 and "[FAIL]" in failed.stderr


def test_cache_dir_is_used(tmp_path):
    cache = tmp_path / "cache"
    first = graph(ADC, "--kind", "calltree", "--symbol", "adc_poll", cache=cache)
    assert first.returncode == 0, first.stderr
    assert list(cache.glob("*.pickle"))
    analyzed = subprocess.run([sys.executable, "-m", "orionparser", "analyze", "--call-tree", str(ADC),
                               "--cache-dir", str(cache)], capture_output=True, text=True, encoding="utf-8")
    assert analyzed.returncode == 0 and json.loads(analyzed.stdout)["call_tree"]["functions"]
    assert len(list(cache.glob("*.pickle"))) == 1          # same file, same options: the same entry
    uncached = tmp_path / "unused"
    subprocess.run([sys.executable, "-m", "orionparser", "analyze", str(ADC), "--no-cache", "--cache-dir",
                    str(uncached)], capture_output=True, text=True, encoding="utf-8")
    assert not uncached.exists()
