"""Script / Module / CommonJS as Node 24.20.0 reads a file.

data/node_kinds.json and data/node_commonjs_forms.json are written by tools/conformance/check_js_module_kind.py
(--write-expected): every "node" answer in them was given by Node itself.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from orionparser.languages.javascript.pipeline import (
    JavaScriptCommonJSPipeline, JavaScriptModulePipeline, JavaScriptPipeline, SourceSyntaxError)
from orionparser.registry import get_pipeline

DATA = Path(__file__).parent / "data"


def materialize(root, case):
    for name, text in case["files"].items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
    for name, target in case.get("links", {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(root / target)
        except OSError:
            pytest.skip("symbolic links are not available")
    return root / case["target"]


def orion_answer(path):
    result = get_pipeline(path).analyze_file(path)
    if not result.success and "Invalid package config" in result.errors[0]:
        return {"verdict": "config-error", "format": None}
    return {"verdict": "accept" if result.success else "reject", "format": result.stats.get("goal")}


@pytest.mark.parametrize("table", ["node_kinds.json", "node_commonjs_forms.json"])
def test_read_as_node_reads(tmp_path, table):
    differences = []
    for index, case in enumerate(json.loads((DATA / table).read_text(encoding="ascii"))):
        root = tmp_path / str(index)
        answer, expected = orion_answer(materialize(root, case)), case["node"]
        if answer != expected:
            differences.append((case["name"], expected, answer))
    assert differences == []


def test_goal_and_reason(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    for name, text, goal, reason in [("a.js", "return", "commonjs", "default"),
                                     ("b.js", "export {}", "module", "syntax-detection"),
                                     ("c.cjs", "return", "commonjs", "extension"),
                                     ("d.mjs", "export {}", "module", "extension")]:
        (tmp_path / name).write_text(text)
        result = get_pipeline(tmp_path / name).analyze_file(tmp_path / name)
        assert (result.success, result.stats) == (True, {"goal": goal, "goal_reason": reason}), name
    (tmp_path / "package.json").write_text('{"type":"module"}')
    result = get_pipeline(tmp_path / "a.js").analyze_file(tmp_path / "a.js")
    assert (result.success, result.stats) == (False, {"goal": "module", "goal_reason": "package-type"})


def test_source_type_can_be_given(tmp_path):
    path = tmp_path / "x.cjs"
    path.write_text("return new.target")
    assert get_pipeline(path).analyze_file(path).success
    for source_type, success in [("script", False), ("module", False), ("commonjs", True)]:
        result = get_pipeline(path, source_type=source_type).analyze_file(path)
        assert (result.success, result.stats) == (success, {"goal": source_type, "goal_reason": "option"})
    with pytest.raises(ValueError):
        get_pipeline(path, source_type="commonJS")


def test_direct_pipelines():
    # Without a file nothing is detected: JavaScriptPipeline stays a Script.
    with pytest.raises(SourceSyntaxError):
        JavaScriptPipeline().parse("return")
    assert JavaScriptCommonJSPipeline().parse("return")["sourceType"] == "script"
    assert JavaScriptModulePipeline().parse("export {}")["sourceType"] == "module"
    assert JavaScriptPipeline("commonjs").parse("var await; return")["body"]


def test_cli_source_type(tmp_path):
    path = tmp_path / "x.js"
    path.write_text("return 1")

    def run(*arguments):
        return subprocess.run([sys.executable, "-m", "orionparser", *arguments, str(path)],
                              capture_output=True, text=True).returncode
    assert run("parse") == 0
    assert run("parse", "--source-type", "script") != 0
    assert run("tokens", "--source-type", "commonjs") == 0
