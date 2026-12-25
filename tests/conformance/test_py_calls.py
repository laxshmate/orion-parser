"""The caller / callee relations ``list``, ``analyze`` and the call tree report for Python equal what CPython's
``ast`` says is written (tools/conformance/check_py_calls.py)."""
import importlib.util
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
CASES = Path(__file__).resolve().parent / "py_call_cases"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("check_py_calls", TOOLS / "check_py_calls.py")
calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calls)


@pytest.mark.parametrize("path", sorted(CASES.glob("*.py")), ids=lambda p: p.stem)
def test_reported_calls_match_ast(path):
    result = calls.check_file(path)
    assert result["differences"] == []
    assert result["known_posonly_self"] == (1 if path.stem == "posonly_self" else 0)
