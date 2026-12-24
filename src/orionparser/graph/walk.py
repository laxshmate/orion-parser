"""Which ast edges of a C property graph mean "is part of" (docs/specs/c-property-graph-spec.md §12.4, §12.7).

A block-scope declaration of something declared elsewhere (``void a(void) { extern int q(void); }``) has an
ast ``decl`` edge from the block to the one node of the entity, with the place of this declaration in
``decl_place``.  That edge is a reference: the target may be the definition of another function (its body is
not part of ``a``) or a file-scope variable (its initializer is not either).  Every walk that collects what a
function holds, and every "which node holds this one" lookup, goes through here.  (The expressions written in
the block declaration itself — array sizes — are not ast children: ``decl_children`` of the same edge.)
"""
from __future__ import annotations

from . import model as M


def is_reference(data):
    """Whether this ast edge only declares its target, which is declared elsewhere."""
    return "decl_place" in data


def contains(data):
    """Whether ``data`` (an edge's attributes) is an ast edge by which the source holds the target."""
    return data["layer"] == M.AST and "decl_place" not in data


def ast_parents(g):
    """{node: the node that holds it}; a node only block declarations name has the first of those blocks."""
    held, declared = {}, {}
    for u, v, data in g.edges(data=True):
        if data["layer"] != M.AST:
            continue
        if is_reference(data):
            declared.setdefault(v, u)
        else:
            held[v] = u
    return {**declared, **held}
