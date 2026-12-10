"""Fixtures for the figure tests: a C text → its property graph (no preprocessor needed for `.i`)."""
from pathlib import Path
import shutil
import textwrap

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
from orionparser.languages.c.source_map import analyze_c_unit


def _preprocessor():
    try:
        select_preprocessor()
        return True
    except PreprocessorNotFound:
        return False


HAS_CPP = _preprocessor()
DOT = shutil.which("dot") or next((p for p in (r"C:\Program Files\Graphviz\bin\dot.exe",) if Path(p).exists()), None)
TRIVIEW = Path(r"C:\workspace\vscode-triview")


@pytest.fixture
def c_graph(tmp_path):
    """make(text, name="main.c", preprocess=False, defines=(), lenient=False) → graph (``lenient``: C89 code such as
    a call of an undeclared function, Clang's lenient tier, spec §12.8).

    Without ``preprocess`` the text is written as ``<name>.i`` behind a line marker (and also as
    ``<name>`` so that comments can be read back); with it, the ``.c`` file goes through the
    preprocessor (``#if`` regions, macros).
    """
    def make(text, name="main.c", preprocess=False, defines=(), lenient=False):
        text = textwrap.dedent(text)
        source = tmp_path / name
        source.write_text(text, encoding="utf-8", newline="\n")
        if preprocess:
            if not HAS_CPP:
                pytest.skip("no C preprocessor")
            path = source
        else:
            path = tmp_path / (Path(name).stem + ".i")
            path.write_text(f'# 1 "{name}"\n' + text, encoding="utf-8", newline="\n")
        return build_c_graph(analyze_c_unit(path, root=tmp_path, defines=defines, lenient=lenient), root=tmp_path)
    return make
