"""The caller / callee relations ``list``, ``analyze`` and the call tree report equal Clang's where the code has
block-scope declarations (tools/conformance/check_c_calls.py, spec §12.7)."""
import importlib.util
from pathlib import Path
import shutil
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("check_c_calls", TOOLS / "check_c_calls.py")
calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calls)

# c_cases with block-scope declarations Clang accepts (it rejects a9m_decl_builtin_conflict_local and
# r03d_implicit_blockvar), with calls written where the semantic AST has none, through expressions, and the
# projects whose callee the linker picks (inline, weak); the whole set is `check_c_calls.py` with no argument
NAMES = ["a04_blockextern.c", "a7_decl_an_block_proto.c", "a7_decl_an_return_bound.c",
         "a7_decl_nm_block_nested.c", "a9m_builtins_ok.c", "b13_later_ok.c", "b15_block_storage.c",
         "c05_asm_labels.c", "k04_block_extern.c", "k05_composite_arrays.c", "r03_implicit_call.c", "r10_shadow.c",
         "bd1_block_decl_later_def.c", "bd2_block_decl_many.c", "bd3_block_decl_knr_pointer.c",
         "bd4_block_extern_var_init.c", "bd5_calls_as_written.c", "a9u_builtin_types.c", "b10_align.c",
         "r08_vla.c", "r09_callshapes.c", "r24_mix.c", "a15_misc.c", "bd6_recursion.c",
         "p2_inline", "p10_weak", "p12_inline_in_c", "p13_gnu_inline", "p14_block_extern"]
pytestmark = pytest.mark.skipif(not (shutil.which("clang") and shutil.which("llvm-nm") and calls.TARGET.is_dir()),
                                reason="needs clang, llvm-nm and the target profile")


@pytest.mark.parametrize("name", NAMES)
def test_reported_calls_match_clang(name, capsys):
    """Exit code 0: no difference but the ones KNOWN names for the target, and none of those is gone."""
    assert calls.main(["--only", name]) == 0, capsys.readouterr().out
