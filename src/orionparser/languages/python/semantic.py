"""The errors (and warnings) of CPython's stages after parsing: future imports, ast_opt, symtable, compiler.

``check(tree, positions, text)`` → ``[(line, col, message)]`` (``col`` 0-based, like the parser's errors):
the error ``compile()`` raises after a successful parse, if any — CPython stops at the first one.  With
``detailed=True`` (and the parse ``outcome`` and its ``source``) → ``(error, warnings)``: the error as
CPython's six items (``{"type", "msg", "lineno", "offset", "end_lineno", "end_offset"}``, offsets in
UTF-8 bytes + 1 as the later stages report them) and every SyntaxWarning they emit, in order.

The stages are ports of CPython 3.13's C sources (``compile_stage.py``: Python/future.c, ast_opt.c,
symtable.c and the error / warning paths of compile.c) run on the CPython-shaped tree of the project's
tree (``to_cpython_ast.py``); python-property-graph-spec.md §16.4.
"""
from __future__ import annotations


def check(tree, positions, text, *, outcome=None, source=None, detailed=False):
    if detailed:
        from orionparser.languages.python import verdict

        return verdict.compile_stages(outcome, source)
    if tree is None:
        return []
    from orionparser.languages.python import verdict
    from orionparser.languages.python.parser import ParseOutcome

    stub = ParseOutcome(tree, positions or {}, [], [], text or "")
    error, _ = verdict.compile_stages(stub, text or "")
    if error is None:
        return []
    line = error.get("lineno") or 1
    offset = error.get("offset")
    return [(line, offset - 1 if isinstance(offset, int) and offset > 0 else 0, error.get("msg") or "")]
