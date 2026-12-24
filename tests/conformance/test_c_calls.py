"""The caller / callee relations ``list``, ``analyze`` and the call tree report equal Clang's where the code has
block-scope declarations (tools/conformance/check_c_calls.py, spec §12.7)."""
import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("check_c_calls", TOOLS / "check_c_calls.py")
calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calls)

# every c_cases file with a block-scope declaration that Clang accepts (it rejects a9m_decl_builtin_conflict_local and
# r03d_implicit_blockvar, so there is no answer to compare with)
NAMES = ["a04_blockextern.c", "a7_decl_an_block_proto.c", "a7_decl_an_return_bound.c",
         "a7_decl_nm_block_nested.c", "a9m_builtins_ok.c",
         "b13_later_ok.c", "b15_block_storage.c", "c05_asm_labels.c", "k04_block_extern.c",
         "k05_composite_arrays.c", "r03_implicit_call.c", "r10_shadow.c",
         "bd1_block_decl_later_def.c", "bd2_block_decl_many.c", "bd3_block_decl_knr_pointer.c",
         "bd4_block_extern_var_init.c"]
pytestmark = pytest.mark.skipif(not (shutil.which("clang") and calls.TARGET.is_dir()),
                                reason="needs clang and the target profile")


@pytest.mark.parametrize("name", NAMES + ["p14_block_extern"])
def test_reported_calls_match_clang(name):
    target = calls.CASES / name if name.endswith(".c") else calls.project.CASES / name
    with tempfile.TemporaryDirectory() as work:
        status, differences = calls.check_target(target, work)
    assert (status, differences) == ("compared", {})
