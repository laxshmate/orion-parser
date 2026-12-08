"""The TypeScript tests written before the ESTree shape assert the grammar's own tree (``--ast-shape legacy``).

``get_pipeline`` defaults to the ESTree shape (positions, tokens, comments, typescript-estree names); these
tests keep their expectations by asking for the legacy tree.  ``test_estree_shape.py`` exercises the new shape.
"""
import os

import pytest


@pytest.fixture(autouse=True)
def legacy_tree_shape(request, monkeypatch):
    module = request.module
    if os.environ.get("ORION_TEST_ESTREE"):      # count the tests that also pass against the ESTree shape
        return
    if module.__name__.endswith("test_estree_shape") or not hasattr(module, "get_pipeline"):
        return
    original = module.get_pipeline

    def pinned(*args, **kwargs):
        kwargs.setdefault("ast_shape", "legacy")
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "get_pipeline", pinned)
