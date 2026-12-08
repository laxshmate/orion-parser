"""The function-pointer cases (tests/conformance/c_indirect_cases/, check_c_indirect_calls.py).

Every ``/*@ f g */`` comment is the exact candidate set of the indirect call on its line (``/*@~ … */``: not closed);
this test compares them with the graph, without running anything.  The run against GCC's recording of what
is really called (``python tools/conformance/check_c_indirect_calls.py``) needs WSL and is not part of pytest.
"""
import importlib.util
from pathlib import Path
import sys
import types

import pytest

from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
CASES = Path(__file__).resolve().parent / "c_indirect_cases"
sys.path.insert(0, str(TOOLS))


def _load():
    spec = importlib.util.spec_from_file_location("check_c_indirect_calls", TOOLS / "check_c_indirect_calls.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()


def _has_cpp():
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


pytestmark = pytest.mark.skipif(not _has_cpp(), reason="needs a C preprocessor")
NAMES = sorted(entry.stem if entry.is_file() else entry.name for entry in CASES.iterdir() if entry.name != "__pycache__")


def test_there_are_at_least_sixty_cases():
    assert len(NAMES) >= 60


@pytest.mark.parametrize("name", NAMES)
def test_candidates_match_the_comments(name, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "BUILD", tmp_path)
    (target,) = [t for t in check.case_targets(name) if t.name == name]
    args = types.SimpleNamespace(no_run=True, show=50, show_unmapped=False)
    lines = []
    stats, problems = check.check_target(target, args, lines.append)
    assert stats["calls"] > 0, name
    assert not problems, "\n".join(lines)
