"""The builtin checks on the ARM / AArch64 targets against Clang (tools/conformance/check_c_target_builtins.py,
tests/conformance/c_target_builtins/; spec §12.17.1)."""
import importlib.util
from pathlib import Path
import shutil

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
spec = importlib.util.spec_from_file_location("check_c_target_builtins", TOOLS / "check_c_target_builtins.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

pytestmark = pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")


def test_arm_targets_agree_with_clang(capsys):
    assert checker.main([]) == 0, capsys.readouterr().out
