"""Where each ``Name`` of a module is bound, as CPython's compiler decides it (check_py_graph "names").

``resolve_names(source, filename, module_binds)`` → ``resolve(node, mangled name, record)`` → scope key, or
``(None, reason)``.

The source is compiled (``compile(..., "exec")``) and the instruction at the Name's exact position (line,
column, end line, end column) is read with ``dis``.  Its kind is the run-time truth:

* ``*_FAST``: a local of the scope that owns the code (an inlined list / set / dict comprehension has no code
  object of its own: its names are the enclosing scope's, as CPython 3.12+ compiles them);
* ``*_DEREF`` / ``LOAD_FROM_DICT_OR_DEREF``: a cell, owned by the nearest enclosing function scope where the
  name is a local (``symtable`` of that scope: cell, not free);
* ``*_GLOBAL``: the module when the module binds the name (directly or through ``global`` in a function),
  else the scope itself (a builtin / unbound name: the graph's Var of that scope);
* ``*_NAME`` / ``LOAD_FROM_DICT_OR_GLOBALS``: at module level the module; in a class body the class when the
  class body stores the name (``STORE_NAME``), else as a global.

This differs from reading ``symtable`` alone where CPython 3.13's symtable merges an inlined comprehension
into a class's table: ``x = "g"; class C: x = "c"; y = [x for _ in range(1)]`` — symtable says ``x`` is local
to C, the compiler emits ``LOAD_GLOBAL x`` at 4:9, and ``C.y == ["g"]`` at run time.

A Name with no instruction at its position (the second operand of a superinstruction such as
``LOAD_FAST_LOAD_FAST``) takes the kind of the other instructions for that name in the innermost code object
whose lines contain it, when they agree.  Names the compiler emits no instruction for (code it removes as
unreachable, annotations it does not evaluate) are "not comparable" with that reason.
"""
from __future__ import annotations

import ast
import dis
import types

FAST = {"LOAD_FAST", "STORE_FAST", "DELETE_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_AND_CLEAR", "LOAD_FAST_LOAD_FAST",
        "STORE_FAST_STORE_FAST", "STORE_FAST_LOAD_FAST", "STORE_FAST_MAYBE_NULL"}
DEREF = {"LOAD_DEREF", "STORE_DEREF", "DELETE_DEREF", "LOAD_FROM_DICT_OR_DEREF"}
GLOBAL = {"LOAD_GLOBAL", "STORE_GLOBAL", "DELETE_GLOBAL"}
NAME = {"LOAD_NAME", "STORE_NAME", "DELETE_NAME", "LOAD_FROM_DICT_OR_GLOBALS"}
INLINED = ("listcomp", "setcomp", "dictcomp")


def _codes(code, out, parent=None, parents=None):
    out.append(code)
    if parents is not None:
        parents[id(code)] = parent
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            _codes(const, out, code, parents)
    return out


def _names(instruction):
    value = instruction.argval
    return list(value) if isinstance(value, tuple) else [value]


def _is_free_slot(code, oparg):
    """``*_DEREF`` operands index the "locals plus" slots: locals, then cell-only names, then free names."""
    if oparg is None:
        return False
    own = len(code.co_varnames) + sum(1 for name in code.co_cellvars if name not in code.co_varnames)
    return oparg >= own


def resolve_names(source, filename, module_binds):
    module = compile(source, filename, "exec", dont_inherit=True)
    parents = {}
    codes = _codes(module, [], None, parents)
    code_by_id = {id(code): code for code in codes}
    supers = {}
    by_position = {}
    by_code_name = {}
    spans = {}
    stores = {}
    for code in codes:
        instructions = list(dis.get_instructions(code))
        lines = [i.positions.lineno for i in instructions if i.positions and i.positions.lineno]
        if lines:
            spans[id(code)] = (min(lines), max(lines))
        stores[id(code)] = {n for i in instructions if i.opname in ("STORE_NAME", "DELETE_NAME") for n in _names(i)}
        rebound = {}          # free slot -> span of the inlined comprehension that made it its own cell
        for ins in instructions:
            pos = ins.positions
            if pos is not None and pos.lineno is not None and rebound:
                here = (pos.lineno, pos.col_offset)
                for slot, (start, end) in list(rebound.items()):
                    if not (start <= here and (pos.end_lineno, pos.end_col_offset) <= end):
                        del rebound[slot]       # out of the comprehension: the slot is the free variable again
            if ins.opname == "MAKE_CELL" and pos is not None and pos.lineno is not None \
                    and _is_free_slot(code, ins.arg):
                # an inlined comprehension turns a free slot into its own cell for its duration (the first
                # iterable was read before this instruction)
                rebound[ins.arg] = ((pos.lineno, pos.col_offset), (pos.end_lineno, pos.end_col_offset))
            if ins.opname not in FAST | DEREF | GLOBAL | NAME:
                continue
            for name in _names(ins):
                if not isinstance(name, str):
                    continue
                pos = ins.positions
                op = ins.opname
                if op == "LOAD_FAST" and ins.arg is not None and ins.arg >= len(code.co_varnames) and (
                        name in code.co_cellvars or name in code.co_freevars):
                    continue        # LOAD_CLOSURE compiled to LOAD_FAST (3.13): the cell for a closure, not a read
                if op in DEREF and _is_free_slot(code, ins.arg) and ins.arg not in rebound:
                    op = "FREE:" + op            # the free variable of that name, not the code's own cell
                if pos and pos.lineno is not None:
                    by_position.setdefault((pos.lineno, pos.col_offset, pos.end_lineno, pos.end_col_offset, name),
                                           set()).add((op, id(code)))
                by_code_name.setdefault((id(code), name), set()).add(ins.opname)
                if isinstance(ins.argval, tuple) and pos and pos.lineno is not None:
                    # the second operand of a superinstruction has no position of its own
                    for line in range(pos.lineno, (pos.end_lineno or pos.lineno) + 1):
                        supers.setdefault((line, name), set()).add((ins.opname, id(code)))

    def code_owner(record):
        """The record whose code object runs this record's names (inlined comprehensions are transparent;
        a type-parameter scope is transparent for the qualname but has a code object of its own)."""
        while record is not None and record["kind"] in INLINED:
            record = record["parent"]
        return record

    def module_record(record):
        while record["parent"] is not None:
            record = record["parent"]
        return record

    def cell_owner(record, name, code_id, free):
        """The scope of the code object that owns the cell: up the code chain to ``co_cellvars`` (from the
        parent when the instruction names the free variable), counting the steps; then as many steps up the
        scope records that have a code object of their own (inlined comprehensions have none)."""
        code = code_by_id[code_id]
        steps = 0
        if free:
            code = parents.get(id(code))
            steps = 1
        while code is not None and name not in code.co_cellvars:
            code = parents.get(id(code))
            steps += 1
        if code is None:
            return None
        current = code_owner(record)
        for _ in range(steps):
            current = code_owner(current["parent"]) if current["parent"] is not None else None
            if current is None:
                return None
        return current["key"]

    def comprehension_binds(record, name):
        """An inlined comprehension that binds ``name`` (its iteration targets), from ``record`` outwards."""
        current = record
        while current is not None and current["kind"] in INLINED:
            node = current["node"]
            for gen in getattr(node, "generators", ()):
                for target in ast.walk(gen.target):
                    if isinstance(target, ast.Name) and target.id == name:
                        return current
            current = current["parent"]
        return None

    def kind_to_key(op, code_id, name, record):
        free = op.startswith("FREE:")
        op = op[5:] if free else op
        own = code_owner(record)
        if op in FAST:
            # an inlined comprehension has no code object: its fast locals are slots of the enclosing code
            # object (LOAD_FAST_AND_CLEAR saves and restores them around the comprehension)
            return own["key"]
        if op in DEREF:
            # __class__ / __classdict__: the cell the compiler makes in the class body's code (co_cellvars)
            return cell_owner(record, name, code_id, free) or own["key"]
        if op in GLOBAL:
            return module_record(record)["key"] if module_binds(name) else own["key"]
        if own["parent"] is None:                       # *_NAME at module level
            return own["key"]
        if own["kind"] == "class" and name in stores.get(code_id, ()):
            return own["key"]
        return module_record(record)["key"] if module_binds(name) else own["key"]

    def resolve(node, name, record):
        hits = by_position.get((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, name))
        if hits:
            answers = {kind_to_key(op, code_id, name, record) for op, code_id in hits if op != "MAKE_CELL"}
            if not answers:
                answers = {kind_to_key(op, code_id, name, record) for op, code_id in hits}
            return answers.pop() if len(answers) == 1 else (None, "その位置の命令が複数のスコープを指す")
        operands = supers.get((node.lineno, name))
        if not operands:
            return (None, "バイトコードに命令が無い (定数で畳まれた・到達しないコード、評価されない注釈)")
        answers = {kind_to_key(op, code_id, name, record) for op, code_id in operands}
        if len(answers) == 1:
            return answers.pop()
        return (None, "その位置に命令が無く、同じ行の命令が複数のスコープを指す")

    return resolve
