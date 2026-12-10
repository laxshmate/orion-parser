"""GNU mode against Clang -std=c17 -fgnu-keywords and the strict mode against Clang -std=c17 -pedantic-errors
(C spec §12.1): acceptance and the place of the first error of every file of tests/conformance/c_pedantic/
(tools/conformance/check_c_pedantic.py; its KNOWN differences carry their reasons and must still occur)."""
import importlib.util
from pathlib import Path
import shutil

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
spec = importlib.util.spec_from_file_location("check_c_pedantic", TOOLS / "check_c_pedantic.py")
pedantic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pedantic)

pytestmark = pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")


def test_both_modes_agree_with_their_clang_setting(capsys):
    assert pedantic.main([]) == 0, capsys.readouterr().out
