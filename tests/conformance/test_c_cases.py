"""Per-construct regression corpus checked against Clang (tests/conformance/c_cases/, expected.json).

Each case is preprocessed, judged by the Clang oracle (strict, then lenient), turned into a graph and
compared like check_c_graph.py with both oracles (the JSON's semantic form, libclang's syntactic form; libclang
missing = failure, not a skip).  expected.json pins the outcome of every file: match, orion-rejects,
clang-rejects.  No file may mismatch and no function is "not comparable".
"""
import importlib.util
import json
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
CASES = Path(__file__).resolve().parent / "c_cases"
spec = importlib.util.spec_from_file_location("check_c_cases", TOOLS / "check_c_cases.py")
cases = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cases)

pytestmark = pytest.mark.skipif(not cases.available(), reason="needs clang and a C preprocessor")
EXPECTED = json.loads((CASES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def results():
    return cases.run_all(CASES)


def test_every_case_has_its_expected_outcome(results):
    assert sorted(results) == sorted(EXPECTED)
    changed = {name: (EXPECTED[name], row) for name, row in results.items() if row != EXPECTED[name]}
    assert changed == {}
    assert not [name for name, row in results.items() if row["result"] == "mismatch"]
    assert not [name for name, row in results.items() if "not_comparable" in row]


def test_the_corpus_covers_gnu_conditional_and_case_range(results):
    # these two have no occurrence in the big corpora: the small cases are what guards them
    assert results["r04_elvis.c"]["result"] == "match" and results["r04_elvis.c"]["functions"] >= 5
    assert results["r05_caserange.c"]["result"] == "match"
    assert results["a18b_caserange.c"]["result"] == "match"
