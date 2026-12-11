"""The built-in C preprocessor on the fixed regression cases of tests/conformance/c_pp_cases/.

pp/ (55 files of the third audit: macros, #if, #include search, #line, pragmas, -iquote/-imacros, ...; 118 a8i_*
of audit8: line markers, splices and trigraphs, Latin-1 bytes, unterminated macro calls),
hdr/ (43 standard headers x 7 configurations), hdr9/ (headers whose names differ only in case) and std/
(6 files x 14 -std= values x with/without -pedantic: trigraphs, // in C90, digraphs, UCNs, variadic
macros, GNU's ", ## __VA_ARGS__", predefined macros) and dirs/ (-iquote / -I / -isystem / -idirafter search
order with duplicates and #include_next, 4 command lines) are
preprocessed and compared with expected/expected.json, which holds GNU cpp 11.4's own result for each run
(token sequence with file/line, diagnostics with columns; written by
``check_c_preprocessor.py --cases --regenerate``).  GNU cpp is not needed here; with it,
``check_c_preprocessor.py --cases`` also compares with a live GNU run.
"""
import importlib.util
import json
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
CASES = Path(__file__).resolve().parent / "c_pp_cases"
spec = importlib.util.spec_from_file_location("check_c_preprocessor_cases", TOOLS / "check_c_preprocessor.py")
ccp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ccp)

TARGET = ccp.default_cases_target()
pytestmark = pytest.mark.skipif(TARGET is None, reason="the gnu-11.4-glibc-2.35 target profile is not installed")
EXPECTED = json.loads((CASES / "expected" / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def results():
    out, _ = ccp.run_cases(CASES, TARGET, use_gnu=False, jobs=1)
    return out


def test_every_case_has_an_expected_entry(results):
    assert sorted(results) == sorted(EXPECTED)
    groups = {}
    for key in results:
        groups[key.split("/")[0]] = groups.get(key.split("/")[0], 0) + 1
    assert groups == {"pp": 55 + 118, "hdr": 301, "hdr9": 18, "std": 9 * 14 * 2, "dirs": 4}


@pytest.mark.parametrize("group", ["pp", "hdr", "hdr9", "std", "dirs"])
def test_same_as_gnu_cpp(results, group):
    bad = {k: r["vs_expected"] for k, r in results.items() if k.startswith(group + "/") and r["vs_expected"]}
    assert not bad, json.dumps(bad, indent=1, ensure_ascii=False)[:4000]
