"""Run tools/conformance/check_py_flow_runtime.py on tests/conformance/py_flow_cases (cfg and dfg against real runs).

The two graph defects the checker found when it was written are fixed (a failed ``case`` goes on to the next
``case``; a guard reads the captures of its own pattern) and stay covered here: test_match_cases_* fail if they
come back.  Since python-property-graph-spec.md §17 the check asks for equality both ways (every cfg transition and
dfg edge of the cases is taken by some input) and has no classified-apart counts.
"""
import importlib.util
from pathlib import Path
import shutil

REPO = Path(__file__).resolve().parents[2]
CHECKER = REPO / "tools" / "conformance" / "check_py_flow_runtime.py"
CASES = REPO / "tests" / "conformance" / "py_flow_cases"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_py_flow_runtime", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_flow_runtime_all_cases(capsys):
    rc = load_checker().main([])
    out = capsys.readouterr().out
    assert rc == 0, out


def test_match_cases_alone(tmp_path, capsys):
    shutil.copy(CASES / "f05_match.py", tmp_path / "f05_match.py")
    shutil.copy(CASES / "_helpers.py", tmp_path / "_helpers.py")
    rc = load_checker().main(["--cases", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "NOT OK 0" in out, out


def test_ref_layer_and_one_line_loops_alone(tmp_path, capsys):
    # §17.7: globals / cells / attributes judged by the write sites of the ref layer, names unbound at the read,
    # A -> A re-entries of one-line loops; every reading instruction that ran is judged
    shutil.copy(CASES / "f17_refs.py", tmp_path / "f17_refs.py")
    shutil.copy(CASES / "_helpers.py", tmp_path / "_helpers.py")
    rc = load_checker().main(["--cases", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "loop on one line (cfg loop_back): 8" in out and "not judged 0" in out, out
    ref = next(line for line in out.splitlines() if "ref layer (write sites)" in line)
    assert "NOT OK 0" in ref and int(ref.split(":")[1].split("(")[0]) > 0, out
