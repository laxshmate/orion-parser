"""Script / Module / CommonJS as Node 24.20.0 reads a file.

The files in data/ are written by tools/conformance/check_js_module_kind.py (--write-expected): the answers in them
were given by Node itself, and in line_ends.json by acorn 8.14.1.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from orionparser.languages.javascript.pipeline import (
    JavaScriptCommonJSPipeline, JavaScriptModulePipeline, JavaScriptPipeline, SourceSyntaxError)
from orionparser.languages.javascript.node_format import has_esm_syntax, may_be_module
from orionparser.languages.javascript.v8_commonjs import first_error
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
    if not result.success and "package.json: " in result.errors[0]:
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


def test_words_after_a_line_break():
    """What a line that starts with await, yield, let, static, … means depends on whether the statement before it ended."""
    differences = []
    for case in json.loads((DATA / "line_ends.json").read_text(encoding="ascii")):
        try:
            JavaScriptPipeline(case["goal"]).parse(case["source"])
            accepted = True
        except SourceSyntaxError:
            accepted = False
        if accepted != case["accept"]:
            differences.append(case)
    assert differences == []


def test_await_at_a_line_start_after_an_arrow_function(tmp_path):
    def last(source, goal):
        return JavaScriptPipeline(goal).parse(source)["body"][-1]["expression"]["type"]
    assert last("const g = () => 1\nawait g()", "module") == "AwaitExpression"
    assert last("const g = async () => 1\nawait (1)", "script") == "CallExpression"
    with pytest.raises(SourceSyntaxError):
        JavaScriptPipeline("script").parse("const g = async () => b\nawait g()")
    path = tmp_path / "x.js"
    path.write_text("const g = async () => 1\nawait g()")
    assert get_pipeline(path).analyze_file(path).stats["goal"] == "module"


@pytest.mark.parametrize("source, script, module", [
    ("class C { x = await 1 }", False, False), ("async () => { class C { x = await } }", True, False),
    ("async () => { class C { x = () => await } }", True, False), ("async () => { class C { x = async () => await 1 } }", True, True),
    ("async () => { class C { [await 1] = 1 } }", True, True), ("function* g() { class C { x = yield } }", False, False),
    ("function* g() { class C { [yield] = 1 } }", True, True), ("class C { x = () => arguments }", False, False),
    ("class C { static { () => await } }", True, False), ("class C { static { await } }", False, False), ("class C { static { function f() { await } } }", True, False),
    ("async () => function await() {}", True, False), ("async () => { function await() {} }", False, False),
])
def test_await_yield_and_arguments_in_class_elements(source, script, module):   # acorn 8.14.1
    for goal, accepted in (("script", script), ("module", module)):
        try:
            JavaScriptPipeline(goal).parse(source)
            assert accepted, goal
        except SourceSyntaxError:
            assert not accepted, goal


def test_syntax_detection_uses_the_first_error_of_v8(tmp_path):
    def kind(message):
        return "accept" if message is None else "module" if has_esm_syntax(message) else "retry" if may_be_module(message) else "keep"
    differences = []
    path = tmp_path / "x.js"
    for case in json.loads((DATA / "node_detection.json").read_text(encoding="ascii")):
        if case["message"] != "":           # the files that compile as modules
            error = first_error(case["source"])
            if kind(error and error.message) != kind(case["message"]):
                differences.append((case, error and error.message))
        path.write_bytes(case["source"].encode())
        answer = orion_answer(path)
        if (answer["format"] if answer["verdict"] == "accept" else "reject") != case["verdict"]:
            differences.append((case, answer))
    assert differences == []


def test_deep_nesting_in_syntax_detection():
    assert first_error("(" * 1500 + "1" + ")" * 1500) is None
    assert first_error("(" * 100_000).message == "Maximum call stack size exceeded"


def test_every_file_has_its_own_goal(tmp_path):
    for name, text in [("a.mjs", "export {}"), ("b.cjs", "return"), ("c.js", "await 1")]:
        (tmp_path / name).write_text(text)
    for pipeline in (JavaScriptPipeline("auto"), get_pipeline(tmp_path / "a.mjs")):
        goals = [pipeline.analyze_file(tmp_path / name).stats["goal"] for name in ("a.mjs", "b.cjs", "c.js", "a.mjs")]
        assert goals == ["module", "commonjs", "module", "module"]


def test_exports_are_parsed_only_for_a_module(tmp_path):
    (tmp_path / "package.json").write_text('{"exports":[1,]}')
    for text, success in [("return", True), ("export {}", False)]:
        (tmp_path / "x.js").write_text(text)
        assert get_pipeline(tmp_path / "x.js").analyze_file(tmp_path / "x.js").success == success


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
