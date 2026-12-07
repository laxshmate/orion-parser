"""Small multi-file projects checked against Clang (tests/conformance/c_projects/, check_c_project.py --cases).

For every project: the cross-file direct-call edges, same-file and outside calls, the functions defined,
the static functions and the ODR / weak warnings of the merged graph equal those derived from the Clang
oracle with the linker's rules (static, inline definition, strong / weak, spec §7).
"""
import importlib.util
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
PROJECTS = Path(__file__).resolve().parent / "c_projects"
sys.path.insert(0, str(TOOLS))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cases = _load("check_c_cases")
project = _load("check_c_project")
pytestmark = pytest.mark.skipif(not cases.available(), reason="needs clang and a C preprocessor")


@pytest.mark.parametrize("name", sorted(p.name for p in PROJECTS.iterdir() if p.is_dir()))
def test_project_matches_clang(name, capsys):
    differences = project.check_case(PROJECTS / name, show=50)
    output = capsys.readouterr().out
    assert differences == 0, output
