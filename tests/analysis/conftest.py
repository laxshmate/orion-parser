"""Every test here runs on both engines of the Python analysis: the legacy analysis (``analysis/*.py`` on the
parser's AST) and the property graph in the legacy shapes (``graph/py_legacy.py``, what ``analyze``, the GUI
and the VS Code bridge use).  The expectations are the same for both."""

from __future__ import annotations

import sys

import pytest


@pytest.fixture(params=["legacy", "graph"], autouse=True)
def engine(request, monkeypatch):
    monkeypatch.setattr(sys.modules[request.module.__name__], "ENGINE", request.param, raising=False)
    return request.param
