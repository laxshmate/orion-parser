"""CPython 3.13's syntax errors, reproduced (python-property-graph-spec.md §16).

Every input of ``tests/conformance/py_invalid_cases/*.jsonl`` is given to the project
(``verdict.cpython_view``: CPython's parser stage ported in ``syntax_errors/``, its later stages in
``compile_stage.py``) and the exception ``compile(source, "<file>", "exec")`` raises is compared item by
item — type, line, column, end line, end column, message — together with the warnings it emits.

Two answer keys:

* the values CPython 3.13.1 gave, stored in ``tests/conformance/py_invalid_cases/expected.json`` (the test
  runs on any Python: the project must give them);
* CPython itself, at run time.  On another version than 3.13 that test fails with a message that says so
  (the answer key is a different language then) instead of being skipped.

``ORION_REGEN_EXPECTED=1 python -m pytest tests/languages/python/test_syntax_errors.py`` rewrites the
stored values (on CPython 3.13 only).
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sys
import warnings

import pytest

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "tests" / "conformance" / "py_invalid_cases"
EXPECTED = CASES / "expected.json"
ITEMS = ("type", "lineno", "offset", "end_lineno", "end_offset", "msg")


def _load():
    out = []
    for path in sorted(CASES.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                source = base64.b64decode(row["source_b64"]) if "source_b64" in row else row["source"]
                out.append((f"{path.stem}:{row['id']}", source))
    return out


CASE_LIST = _load()


def _cpython(source):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compile(source, "<file>", "exec", dont_inherit=True)
            error = None
        except SyntaxError as exc:
            error = {"type": type(exc).__name__, "msg": exc.msg, "lineno": exc.lineno, "offset": exc.offset,
                     "end_lineno": exc.end_lineno, "end_offset": exc.end_offset}
        except Exception as exc:  # noqa: BLE001 - MemoryError, RecursionError, ...
            error = {"type": type(exc).__name__, "msg": str(exc), "lineno": None, "offset": None,
                     "end_lineno": None, "end_offset": None}
    return error, [[w.category.__name__, str(w.message), w.lineno if w.filename == "<file>" else None]
                   for w in caught]


def _project(source):
    sys.path.insert(0, str(ROOT / "src"))
    from orionparser.languages.python import verdict

    error, warns, _ = verdict.cpython_view(source)
    if error is not None:
        error = {k: error.get(k) for k in ITEMS}
    return error, [list(w) for w in warns]


def _same(expected, got):
    exp_error, exp_warnings = expected
    got_error, got_warnings = got
    if (exp_error is None) != (got_error is None):
        return False
    if exp_error is not None and any(exp_error[k] != got_error.get(k) for k in ITEMS):
        return False
    return [list(w) for w in exp_warnings] == [list(w) for w in got_warnings]


def test_there_are_enough_cases():
    assert len(CASE_LIST) >= 300


@pytest.mark.parametrize("case_id,source", CASE_LIST, ids=[c[0] for c in CASE_LIST])
def test_against_stored_cpython_3_13(case_id, source):
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert case_id in expected, f"{case_id}: no stored answer (regenerate expected.json on CPython 3.13)"
    stored = expected[case_id]
    got = _project(source)
    assert _same((stored["error"], stored["warnings"]), got), f"{case_id}: CPython 3.13.1 {stored} / project {got}"


@pytest.mark.parametrize("case_id,source", CASE_LIST, ids=[c[0] for c in CASE_LIST])
def test_against_running_cpython(case_id, source):
    if sys.version_info[:2] != (3, 13):
        pytest.fail(f"版が違う: the running Python is {sys.version.split()[0]}, the answer key is CPython 3.13 "
                    f"(test_against_stored_cpython_3_13 checks the stored 3.13.1 values)")
    expected = _cpython(source)
    got = _project(source)
    assert _same(expected, got), f"{case_id}: CPython {expected} / project {got}"


def test_regenerate_expected():
    if os.environ.get("ORION_REGEN_EXPECTED") != "1":
        return
    assert sys.version_info[:2] == (3, 13), "the stored answers are CPython 3.13's"
    out = {}
    for case_id, source in CASE_LIST:
        error, warns = _cpython(source)
        out[case_id] = {"error": error, "warnings": warns}
    EXPECTED.write_text(json.dumps(out, ensure_ascii=True, indent=0, sort_keys=True) + "\n", encoding="utf-8")
