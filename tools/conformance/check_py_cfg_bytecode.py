"""Check the cfg layer of the Python graph against CPython's bytecode (python-property-graph-spec.md §17).

    python tools/conformance/check_py_cfg_bytecode.py [--corpus NAME ...] [--file PATH ...] [--jobs N] [--show N]

Second oracle of the control flow (the first is ``check_py_flow_runtime.py``, which runs code).  For every file of
the corpora (the four of ``check_py_graph.py``; files CPython rejects are out of scope) the source is compiled
(``compile(source, path, "exec", dont_inherit=True, optimize=0)``) and every code object (module, def, lambda,
class body, generator expression, PEP 695 scopes; list / set / dict comprehensions are inlined since 3.12 and
belong to the code that contains them) is compared with the cfg of the graph scope it comes from.

The unit of comparison is a *label*: a statement is labelled by its first line (a ``match`` case by the line of its
pattern, a lambda / generator expression / PEP 695 scope by the line of its expression), the scope's entry by
``E``, its normal exit (return) by ``X`` and its exit by an exception by ``R``.  Both sides are reduced to the set
of triples ``(label A, label B, exceptional)``: "control can pass from A to B, with no other label in between":

* bytecode -- every instruction is labelled with the innermost statement of the code's own scope whose source
  range contains the instruction's position (``co_positions``); the prologue (everything up to the first
  ``RESUME``, and in a class body the ``__module__`` / ``__qualname__`` / ... stores at the ``RESUME``'s position)
  is ``E``; instructions without a position are transparent.  The successors of an instruction: the next one
  (unless it is an unconditional jump, a return, ``RAISE_VARARGS`` or ``RERAISE``), its jump target, ``X`` after
  ``RETURN_VALUE`` / ``RETURN_CONST``, and -- when it can raise (``RAISES`` below) -- the handler of the exception
  table entry that covers it, or ``R`` when none does.  A triple is recorded for every path from a labelled
  instruction to the next labelled one through transparent ones, when the labels differ; ``exceptional`` is true
  when a step of the path is an exception.
* graph -- the cfg edges of the nodes connected (either way) to the scope's ``Entry`` / ``Exit`` /
  ``Exit(how=raise)``.  A node is labelled by its ``stmt_line`` or ``line`` (``Entry`` = ``E``, ``Exit`` = ``X``,
  ``Exit(how=raise)`` = ``R``; the ``__exit__`` of a ``with`` and its copies by the line of the ``with``); nodes
  with ``no_code=True`` (``global`` / ``nonlocal``, a function's docstring, ``else:`` / ``finally:`` markers ...)
  are transparent; ``exceptional`` = an edge of the path has ``exc=True``.
* code objects are paired with graph scopes along the two trees; a def / lambda / class / generator expression in
  code CPython removes as unreachable has no code object, and the graph must say ``reachable=False`` on it.

The two sets must be equal.  Also compared, per file: the reads CPython compiles to ``LOAD_FAST_CHECK`` (the local
may be unbound there) and the graph's ``Use`` nodes with ``maybe_unbound=True`` (position and name).

Which instructions can raise (``RAISES``): CPython's own table (``HAS_ERROR_FLAG`` / ``HAS_ERROR_NO_POP_FLAG`` of
``_PyOpcode_opcode_metadata`` in ``Include/internal/pycore_opcode_metadata.h`` of 3.13.1, copied below as
``ERROR_FLAG``), minus what the cfg does not model -- asynchronous exceptions (``RESUME`` and ``JUMP_BACKWARD``
can raise only from the eval breaker: signal handlers, ``KeyboardInterrupt``) and ``MemoryError`` (instructions
whose only error is a failed allocation: ``BUILD_TUPLE`` / ``BUILD_LIST`` / ``BUILD_SLICE`` / ``BUILD_STRING`` /
``BUILD_CONST_KEY_MAP`` / ``LIST_APPEND`` / ``MAKE_FUNCTION`` / ``MAKE_CELL`` / ``RETURN_GENERATOR`` /
``STORE_GLOBAL`` / ``LOAD_LOCALS``, ``CALL_INTRINSIC_1`` with ``INTRINSIC_LIST_TO_TUPLE`` /
``INTRINSIC_ASYNC_GEN_WRAP``) -- plus ``YIELD_VALUE`` (``generator.throw()`` / ``close()`` raise at the yield).
Refined by the instruction before (``can_raise``) and, for ``DELETE_FAST``, by CPython's own unbound-local analysis
redone here (``fast_unbound``, checked against every LOAD_FAST / LOAD_FAST_CHECK of every code object).  except*:
an exception raised in a clause's body, or left by a first clause that does not match, is always re-raised (the
"nothing to re-raise" branch of PREP_RERAISE_STAR is not taken on those paths).

Exit code 1 if any code object differs, a code object has no graph scope (or the reverse), the unbound-local
analysis does not reproduce CPython's choice of an instruction, or the builder fails.
"""
from __future__ import annotations

import argparse
import ast
import bisect
import dis
import multiprocessing
import os
import sys
import time
import traceback
import types
import warnings
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

# HAS_ERROR_FLAG or HAS_ERROR_NO_POP_FLAG in _PyOpcode_opcode_metadata (CPython 3.13.1), real opcodes only
ERROR_FLAG = frozenset("""
BEFORE_ASYNC_WITH BEFORE_WITH BINARY_OP BINARY_SLICE BINARY_SUBSCR BUILD_CONST_KEY_MAP BUILD_LIST BUILD_MAP
BUILD_SET BUILD_SLICE BUILD_STRING BUILD_TUPLE CALL CALL_FUNCTION_EX CALL_INTRINSIC_1 CALL_INTRINSIC_2 CALL_KW
CHECK_EG_MATCH CHECK_EXC_MATCH CLEANUP_THROW COMPARE_OP CONTAINS_OP CONVERT_VALUE DELETE_ATTR DELETE_DEREF
DELETE_FAST DELETE_GLOBAL DELETE_NAME DELETE_SUBSCR DICT_MERGE DICT_UPDATE END_ASYNC_FOR EXIT_INIT_CHECK
FORMAT_SIMPLE FORMAT_WITH_SPEC FOR_ITER GET_AITER GET_ANEXT GET_AWAITABLE GET_ITER GET_LEN GET_YIELD_FROM_ITER
IMPORT_FROM IMPORT_NAME JUMP_BACKWARD LIST_APPEND LIST_EXTEND LOAD_ATTR LOAD_BUILD_CLASS LOAD_DEREF
LOAD_FAST_CHECK LOAD_FROM_DICT_OR_DEREF LOAD_FROM_DICT_OR_GLOBALS LOAD_GLOBAL LOAD_LOCALS LOAD_NAME
LOAD_SUPER_ATTR MAKE_CELL MAKE_FUNCTION MAP_ADD MATCH_CLASS MATCH_KEYS RAISE_VARARGS RERAISE RESUME
RETURN_GENERATOR SEND SETUP_ANNOTATIONS SET_ADD SET_UPDATE STORE_ATTR STORE_GLOBAL STORE_NAME STORE_SLICE
STORE_SUBSCR TO_BOOL UNARY_INVERT UNARY_NEGATIVE UNPACK_EX UNPACK_SEQUENCE WITH_EXCEPT_START
""".split())
ASYNCHRONOUS_ONLY = frozenset({"RESUME", "JUMP_BACKWARD"})
MEMORY_ONLY = frozenset({"BUILD_TUPLE", "BUILD_LIST", "BUILD_SLICE", "BUILD_STRING", "BUILD_CONST_KEY_MAP",
                         "LIST_APPEND", "MAKE_FUNCTION", "MAKE_CELL", "RETURN_GENERATOR", "STORE_GLOBAL",
                         "LOAD_LOCALS"})
MEMORY_ONLY_INTRINSIC_1 = frozenset({"INTRINSIC_LIST_TO_TUPLE", "INTRINSIC_ASYNC_GEN_WRAP"})
RAISES = (ERROR_FLAG - ASYNCHRONOUS_ONLY - MEMORY_ONLY) | {"YIELD_VALUE"}

RETURNS = frozenset({"RETURN_VALUE", "RETURN_CONST"})
NO_FALLTHROUGH = frozenset({"RETURN_VALUE", "RETURN_CONST", "RAISE_VARARGS", "RERAISE", "JUMP_FORWARD",
                            "JUMP_BACKWARD", "JUMP_BACKWARD_NO_INTERRUPT"})
ALWAYS_RAISES = frozenset({"RAISE_VARARGS", "RERAISE"})


def can_raise(ins, prev=None):
    """Whether the instruction can raise (``RAISES``), with what the instruction before it proves:

    * ``BUILD_MAP 0`` / ``BUILD_SET 0`` only allocate (no key is hashed);
    * ``LIST_EXTEND`` / ``SET_UPDATE`` of a constant (``LOAD_CONST`` just before: a tuple / frozenset the compiler
      made of a constant display) only allocate;

    ("just before": the only way into the instruction -- it is no jump target and no handler.)
    * ``UNPACK_SEQUENCE n`` of a tuple of n items just built (``BUILD_TUPLE n``) or loaded (``LOAD_CONST``) cannot
      fail;

    ``DELETE_FAST`` is decided by ``fast_unbound`` (it fails only on an unbound local).
    """
    name = ins.opname
    if name == "CALL_INTRINSIC_1":
        return ins.argrepr not in MEMORY_ONLY_INTRINSIC_1
    if name in ("BUILD_MAP", "BUILD_SET") and ins.arg == 0:
        return False
    if prev is not None:
        if name in ("LIST_EXTEND", "SET_UPDATE") and prev.opname == "LOAD_CONST":
            return False
        if name == "UNPACK_SEQUENCE":
            if prev.opname == "BUILD_TUPLE" and prev.arg == ins.arg:
                return False
            if prev.opname == "LOAD_CONST" and isinstance(prev.argval, tuple) and len(prev.argval) == ins.arg:
                return False
    return name in RAISES


# =============================================================================================
# the bytecode side
# =============================================================================================


class Stmt:
    __slots__ = ("start", "end", "label", "kind")

    def __init__(self, start, end, label, kind):
        self.start, self.end, self.label, self.kind = start, end, label, kind


def _stmt_lists(node):
    for field in ("body", "orelse", "finalbody"):
        value = getattr(node, field, None)
        if isinstance(value, list):
            yield value
    for handler in getattr(node, "handlers", None) or ():
        yield [handler]
    for case in getattr(node, "cases", None) or ():
        yield [case]


def _start(node):
    start = (node.lineno, node.col_offset)
    for deco in getattr(node, "decorator_list", None) or ():
        start = min(start, (deco.lineno, deco.col_offset))
    return start


class Scope:
    """An ast scope (or a PEP 695 scope) and the statements its code object's instructions are labelled with."""

    def __init__(self, kind, node, name, firstlineno, col, label=None):
        self.kind = kind
        self.node = node
        self.name = name
        self.firstlineno = firstlineno
        self.col = col
        self.stmts = []
        self.label = label         # expression scopes: the one label of all their instructions

    def index(self):
        self.stmts.sort(key=lambda s: s.start)
        self.starts = [s.start for s in self.stmts]
        self.cache = {}

    def label_of(self, pos):
        """The label of the innermost statement whose range contains ``pos`` = (line, col, end_line, end_col)."""
        if self.label is not None:
            return self.label
        found = self.cache.get(pos)
        if found is not None or pos in self.cache:
            return found
        line, col, end_line, end_col = pos
        a = (line, col if col is not None else 0)
        b = (end_line if end_line is not None else line, end_col if end_col is not None else 0)
        k = bisect.bisect_right(self.starts, a)
        result = None
        while k > 0:
            k -= 1
            s = self.stmts[k]
            if s.start <= a and b <= s.end:
                result = s.label
                break
        self.cache[pos] = result
        return result


def collect_scopes(tree):
    """Every scope of the module with its own statements (nested scopes' bodies excluded) and its parent: the
    scope whose code object holds its code object among its constants."""
    scopes = []
    module = Scope("module", tree, "<module>", 1, 0)
    module.parent = None
    scopes.append(module)

    def make(kind, node, name, first, col, parent, label=None):
        sc = Scope(kind, node, name, first, col, label=label)
        sc.parent = parent
        scopes.append(sc)
        return sc

    def add_stmts(stmts, scope):
        for s in stmts:
            if isinstance(s, ast.match_case):
                label = s.pattern.lineno
                last = s.body[-1] if s.body else s.pattern
                start = (s.pattern.lineno, s.pattern.col_offset)
                scope.stmts.append(Stmt(start, (last.end_lineno, last.end_col_offset), label, "case"))
                visit_exprs(s.pattern, scope)
                if s.guard is not None:
                    visit_exprs(s.guard, scope)
                add_stmts(s.body, scope)
                continue
            scope.stmts.append(Stmt(_start(s), (s.end_lineno, s.end_col_offset), s.lineno, type(s).__name__))
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                new_scope(s, scope)
                continue
            if isinstance(s, ast.TypeAlias):
                type_alias(s, scope)
                continue
            for child in ast.iter_child_nodes(s):
                if isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case)):
                    continue
                visit_exprs(child, scope)
            for body in _stmt_lists(s):
                add_stmts(body, scope)

    def visit_exprs(node, scope):
        """Nested lambdas / generator expressions inside the expressions of a statement."""
        stack = [node]
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.Lambda, ast.GeneratorExp)):
                expression_scope(n, scope)
                continue
            stack.extend(ast.iter_child_nodes(n))

    def expression_scope(n, outer):
        if isinstance(n, ast.Lambda):
            for d in n.args.defaults + [d for d in n.args.kw_defaults if d is not None]:
                visit_exprs(d, outer)
            sc = make("lambda", n, "<lambda>", n.lineno, n.col_offset, outer, label=n.body.lineno)
            visit_exprs(n.body, sc)
        else:
            visit_exprs(n.generators[0].iter, outer)
            sc = make("genexpr", n, "<genexpr>", n.lineno, n.col_offset, outer, label=n.lineno)
            for k, gen in enumerate(n.generators):
                if k:
                    visit_exprs(gen.iter, sc)
                visit_exprs(gen.target, sc)
                for cond in gen.ifs:
                    visit_exprs(cond, sc)
            visit_exprs(n.elt, sc)

    def type_params_scope(s, name, first, outer):
        tp = make("type params", s, f"<generic parameters of {name}>", first, s.col_offset, outer, label=s.lineno)
        for p in s.type_params:
            for which in ("bound", "default_value"):
                expr = getattr(p, which, None)
                if expr is not None:
                    sc = make("type variable", expr, p.name, expr.lineno, expr.col_offset, tp, label=expr.lineno)
                    visit_exprs(expr, sc)
        return tp

    def type_alias(s, outer):
        holder = type_params_scope(s, s.name.id, s.lineno, outer) if s.type_params else outer
        sc = make("type alias", s, s.name.id, s.lineno, s.col_offset, holder, label=s.lineno)
        visit_exprs(s.value, sc)

    def new_scope(s, outer):
        # decorators, defaults, annotations, bases: evaluated by the outer scope (statement s)
        tp_scope = type_params_scope(s, s.name, _start(s)[0], outer) if getattr(s, "type_params", None) else None
        for deco in s.decorator_list:
            visit_exprs(deco, outer)
        holder = tp_scope or outer
        if isinstance(s, ast.ClassDef):
            for b in s.bases:
                visit_exprs(b, holder)
            for kw in s.keywords:
                visit_exprs(kw.value, holder)
            sc = make("class", s, s.name, _start(s)[0], s.col_offset, holder)
        else:
            args = s.args
            for d in args.defaults + [d for d in args.kw_defaults if d is not None]:
                visit_exprs(d, outer)
            for a in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
                if a is not None and a.annotation is not None:
                    visit_exprs(a.annotation, holder)
            if s.returns is not None:
                visit_exprs(s.returns, holder)
            sc = make("function", s, s.name, _start(s)[0], s.col_offset, holder)
        add_stmts(s.body, sc)

    add_stmts(tree.body, module)
    for sc in scopes:
        sc.index()
    return scopes


def walk_codes(code, out):
    out.append(code)
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            walk_codes(const, out)
    return out


def code_sort_col(code):
    cols = [p[1] for p in code.co_positions() if p[0] == code.co_firstlineno and p[1] is not None and p[1] > 0]
    return min(cols) if cols else 0


def _by_containment(codes, candidates):
    """Order ``codes`` like ``candidates`` (scopes on one line): each code to the innermost candidate whose source
    range holds all its instructions (``lambda x=lambda y: y: x``: the inner lambda is in the outer's range)."""
    order = []
    free = list(candidates)
    for code in sorted(codes, key=lambda c: -len(list(c.co_positions()))):
        points = [(p[0], p[2] or 0, p[1] or p[0], p[3] or 0) for p in code.co_positions()
                  if p[0] is not None and p[0] > 0 and p[2] is not None and not (p[2] == 0 and p[3] == 0)]
        inside = [sc for sc in free if all((sc.node.lineno, sc.node.col_offset) <= (l, c) and
                                          (el, ec) <= (sc.node.end_lineno, sc.node.end_col_offset)
                                          for l, c, el, ec in points)]
        if not inside:
            return None
        best = max(inside, key=lambda sc: (sc.node.lineno, sc.node.col_offset))
        free.remove(best)
        order.append((candidates.index(best), code))
    return [code for _, code in sorted(order, key=lambda t: t[0])]


def pair_codes(module_code, scopes):
    """code object -> Scope, along the two trees: a code object's constants against the scopes created in its
    scope, by (name, first line), then by column."""
    children = defaultdict(list)
    for sc in scopes:
        if sc.parent is not None:
            children[id(sc.parent)].append(sc)
    pairs = []
    unpaired = []

    def walk(code, scope):
        pairs.append((code, scope))
        groups = defaultdict(list)
        for sc in children.get(id(scope), ()):
            groups[(sc.name, sc.firstlineno)].append(sc)
        code_groups = defaultdict(list)
        for const in code.co_consts:
            if isinstance(const, types.CodeType):
                code_groups[(const.co_name, const.co_firstlineno)].append(const)
        for key, group in code_groups.items():
            group.sort(key=code_sort_col)
            candidates = sorted(groups.get(key, []), key=lambda sc: sc.col)
            if 1 < len(group) == len(candidates):
                group = _by_containment(group, candidates) or group
            for k, child in enumerate(group):
                if k < len(candidates):
                    walk(child, candidates[k])
                else:
                    unpaired.append(child)
                    unpaired.extend(walk_codes(child, [])[1:])
    walk(module_code, scopes[0])
    return pairs, unpaired


def fast_unbound(code, instructions, handler):
    """CPython's analysis of possibly unbound fast locals (flowgraph.c add_checks_for_loads_of_uninitialized_variables
    and fast_scan_many_locals), redone on the final instructions.  Returns ``maybe(k, slot)`` (the local may be
    unbound before instruction k) and the loads whose LOAD_FAST / LOAD_FAST_CHECK choice it does not reproduce
    (a self-check: it must reproduce every one of them).

    Slots below 64: a dataflow over the instructions; the entry leaves the non-parameter locals unbound; DELETE_FAST,
    LOAD_FAST_AND_CLEAR and the store that restores a local an inlined comprehension saved (a STORE_FAST at the
    position of the LOAD_FAST_AND_CLEAR of the same slot: STORE_FAST_MAYBE_NULL before the pseudo-instructions are
    replaced) unbind; a store or a load binds; every instruction a handler covers passes its state to the handler.
    Slots from 64: bound only after a store or load earlier in the same basic block."""
    n = len(instructions)
    nlocals = code.co_nlocals
    nparams = code.co_argcount + code.co_kwonlyargcount + bool(code.co_flags & 0x4) + bool(code.co_flags & 0x8)
    low = min(nlocals, 64)
    start = 0
    for i in range(nparams, low):
        start |= 1 << i
    clear_pos = {(ins.arg, _pos(ins)) for ins in instructions if ins.opname == "LOAD_FAST_AND_CLEAR"}

    cells = set(code.co_cellvars) | set(code.co_freevars)

    def effects(ins):
        name, arg = ins.opname, ins.arg
        if name == "LOAD_FAST" and ins.argval in cells:
            return []          # LOAD_CLOSURE (a pseudo-instruction when CPython analyses): pushes the cell
        if name in ("LOAD_FAST", "LOAD_FAST_CHECK"):
            return [("load", arg)]
        if name == "LOAD_FAST_LOAD_FAST":
            return [("load", arg >> 4), ("load", arg & 15)]
        if name == "STORE_FAST":
            return [("null" if (arg, _pos(ins)) in clear_pos else "store", arg)]
        if name == "STORE_FAST_LOAD_FAST":
            return [("store", arg >> 4), ("load", arg & 15)]
        if name == "STORE_FAST_STORE_FAST":
            return [("store", arg >> 4), ("store", arg & 15)]
        if name in ("DELETE_FAST", "LOAD_FAST_AND_CLEAR"):
            return [("null", arg)]
        return []
    eff = [effects(ins) for ins in instructions]
    index_of = {ins.offset: k for k, ins in enumerate(instructions)}
    succ = []
    for k, ins in enumerate(instructions):
        out = []
        if ins.opname not in NO_FALLTHROUGH and k + 1 < n:
            out.append(k + 1)
        if ins.jump_target is not None:
            out.append(index_of[ins.jump_target])
        succ.append(out)
    # basic blocks: CPython scans each one at least once, from an all-bound state (a handler no instruction
    # can reach is still analysed); the entry block starts with the non-parameter locals unbound
    leaders = {0}
    for k, ins in enumerate(instructions):
        if ins.jump_target is not None:
            leaders.add(index_of[ins.jump_target])
            leaders.add(k + 1)
        if ins.opname in NO_FALLTHROUGH:
            leaders.add(k + 1)
    for e in dis._parse_exception_table(code):
        leaders.add(index_of[e.target])
    pre = [None] * n
    for k in leaders:
        if k < n:
            pre[k] = 0
    pre[0] = start
    work = sorted((k for k in leaders if k < n), reverse=True)
    while work:
        k = work.pop()
        mask = pre[k]
        h = handler(instructions[k].offset)
        if h is not None:
            old = pre[h]
            if old is None or old | mask != old:
                pre[h] = mask if old is None else old | mask
                work.append(h)
        for kind, slot in eff[k]:
            if slot >= 64:
                continue
            if kind == "null":
                mask |= 1 << slot
            else:
                mask &= ~(1 << slot)
        for t in succ[k]:
            old = pre[t]
            if old is None or old | mask != old:
                pre[t] = mask if old is None else old | mask
                work.append(t)
    high_bound = [set() for _ in range(n)]
    current = set()
    for k in range(n):
        if k in leaders:
            current = set()
        high_bound[k] = set(current)
        for kind, slot in eff[k]:
            if slot < 64:
                continue
            if kind == "null":
                current.discard(slot)
            else:
                current.add(slot)

    def maybe(k, slot):
        if slot >= 64:
            return slot not in high_bound[k]
        return pre[k] is not None and bool(pre[k] >> slot & 1)
    wrong = []
    for k, ins in enumerate(instructions):
        if pre[k] is None:
            continue
        if ins.opname == "LOAD_FAST_CHECK" and not maybe(k, ins.arg):
            wrong.append((ins.offset, ins.opname, ins.argval, "analysis: bound"))
        elif ins.opname == "LOAD_FAST" and maybe(k, ins.arg) and ins.argval not in cells:
            wrong.append((ins.offset, ins.opname, ins.argval, "analysis: maybe unbound"))
        elif ins.opname == "LOAD_FAST_LOAD_FAST":
            first, second = ins.arg >> 4, ins.arg & 15
            if maybe(k, first) or (second != first and maybe(k, second)):
                wrong.append((ins.offset, ins.opname, ins.argval, "analysis: maybe unbound"))
    return maybe, wrong


def _pos(ins):
    p = ins.positions
    return (p.lineno, p.col_offset, p.end_lineno, p.end_col_offset)


def bytecode_pairs(code, scope):
    """The triples (label A, label B, exceptional) of one code object."""
    instructions = list(dis.get_instructions(code))
    index_of = {ins.offset: k for k, ins in enumerate(instructions)}
    table = sorted(dis._parse_exception_table(code), key=lambda e: e.start)
    starts = [e.start for e in table]

    def handler(offset):
        k = bisect.bisect_right(starts, offset) - 1
        if k >= 0 and table[k].start <= offset < table[k].end:
            return index_of[table[k].target]
        return None

    # labels
    labels = [None] * len(instructions)
    first_resume = next((k for k, ins in enumerate(instructions) if ins.opname == "RESUME"), -1)
    resume_pos = _pos(instructions[first_resume]) if first_resume >= 0 else None
    prologue = True
    for k, ins in enumerate(instructions):
        pos = _pos(ins)
        if k <= first_resume:
            labels[k] = "E"
            continue
        if pos == resume_pos:
            # the class body's prologue (__module__, __qualname__ ...) and the implicit return of a body without
            # code (a def with only a docstring, an empty module) sit at the RESUME's position
            labels[k] = "E"
            continue
        if pos[0] is None:
            continue
        label = scope.label_of(pos)
        labels[k] = label if label is not None else f"?{pos[0]}"
    handler_starts = {e.target for e in table}
    maybe_unbound, wrong = fast_unbound(code, instructions, handler)
    # successors: (target index or "X" / "R", exceptional)
    succ = []
    for k, ins in enumerate(instructions):
        out = []
        name = ins.opname
        if name in RETURNS:
            out.append(("X", False))
        if name not in NO_FALLTHROUGH and k + 1 < len(instructions):
            out.append((k + 1, False))
        if ins.jump_target is not None and name != "SETUP_FINALLY":
            out.append((index_of[ins.jump_target], False))
        prev = None
        if k and not ins.is_jump_target and instructions[k - 1].opname not in NO_FALLTHROUGH                 and ins.offset not in handler_starts:
            prev = instructions[k - 1]          # the only way into the instruction
        if name == "DELETE_FAST":
            raises = maybe_unbound(k, ins.arg)      # fails only on an unbound local
        else:
            raises = name in ALWAYS_RAISES or can_raise(ins, prev)
        if raises:
            h = handler(ins.offset)
            out.append((h if h is not None else "R", True))
        succ.append(out)
    # except*: an exception raised in a clause's body is put on the list to re-raise (LIST_APPEND 3); after
    # PREP_RERAISE_STAR the list is then never empty, so POP_JUMP_IF_NOT_NONE always jumps to the re-raise
    reraise_jump = set()
    for k, ins in enumerate(instructions):
        if ins.opname == "POP_JUMP_IF_NOT_NONE" and k >= 2 and instructions[k - 1].opname == "COPY" and                 instructions[k - 2].opname == "CALL_INTRINSIC_2" and                 instructions[k - 2].argrepr == "INTRINSIC_PREP_RERAISE_STAR":
            reraise_jump.add(k)
    # ... and so does the first except* clause that does not match (the whole exception stays to re-raise): the
    # instructions of its no-match block start their walks as if an exception were on the list
    first_miss = set()
    for k, ins in enumerate(instructions):
        if ins.opname == "BUILD_LIST" and ins.arg == 0 and k + 1 < len(instructions) and                 instructions[k + 1].opname == "COPY" and instructions[k + 1].arg == 2:
            m = next((j for j in range(k + 2, len(instructions)) if instructions[j].opname == "CHECK_EG_MATCH"), None)
            if m is None or m + 2 >= len(instructions) or instructions[m + 2].opname != "POP_JUMP_IF_NONE":
                continue
            j = index_of[instructions[m + 2].jump_target]
            while j < len(instructions) and instructions[j].opname in ("POP_TOP", "LIST_APPEND", "JUMP_FORWARD",
                                                                       "JUMP_BACKWARD", "NOP"):
                first_miss.add(j)
                if instructions[j].opname.startswith("JUMP"):
                    break
                j += 1
    pairs = set()
    for k, label in enumerate(labels):
        if label is None:
            continue
        seen = set()
        start_raised = k in first_miss
        stack = [(t, exc, start_raised) for t, exc in succ[k]]
        while stack:
            t, exc, raised = stack.pop()
            if t in ("X", "R"):
                pairs.add((label, t, exc))
                continue
            if (t, exc, raised) in seen:
                continue
            seen.add((t, exc, raised))
            other = labels[t]
            if other is None:
                ins = instructions[t]
                raised = raised or (ins.opname == "LIST_APPEND" and ins.arg == 3)
                nexts = succ[t]
                if raised and t in reraise_jump:
                    nexts = [(u, e) for u, e in nexts if u != t + 1]
                stack.extend((u, exc or e, raised) for u, e in nexts)
            elif other != label:
                pairs.add((label, other, exc))
    unbound = set()
    for ins in instructions:
        if ins.opname == "LOAD_FAST_CHECK":
            unbound.add((ins.positions.lineno, ins.positions.col_offset, ins.argval))
    return pairs, unbound, wrong


def bytecode_facts(source, path):
    tree = ast.parse(source, path)
    module = compile(source, path, "exec", dont_inherit=True, optimize=0)
    scopes = collect_scopes(tree)
    pairs, unpaired = pair_codes(module, scopes)
    lines = source.split("\n")
    out = {}
    unbound = set()
    analysis_wrong = []
    for code, scope in pairs:
        p, u, wrong = bytecode_pairs(code, scope)
        analysis_wrong.extend((code.co_qualname,) + w for w in wrong)
        key = (scope.kind, code.co_qualname, scope.firstlineno, scope.col)
        out[key] = {"pairs": p, "code": code, "scope": scope}
        for line, col, name in u:
            text = lines[line - 1] if 0 < line <= len(lines) else ""
            char_col = len(text.encode("utf-8")[:col].decode("utf-8", errors="replace")) + 1
            unbound.add((line, char_col, name))
    return out, unpaired, unbound, analysis_wrong


# =============================================================================================
# the graph side
# =============================================================================================
def graph_flows(g):
    """scope node -> (entry, exit, kind) for every scope with a cfg."""
    from orionparser.graph import model as M
    flows = {}
    for n, d in g.nodes(data=True):
        entry = exit_ = None
        for _, v, e in g.out_edges(n, data=True):
            if e["layer"] == M.AST and e.get("role") == "entry":
                entry = v
            elif e["layer"] == M.AST and e.get("role") == "exit":
                exit_ = v
        if entry is not None and exit_ is not None and d["kind"] != "With":
            flows[n] = (entry, exit_)
    return flows


def graph_pairs(g, scope_node, entry, exit_):
    from orionparser.graph import model as M
    nodes = g.nodes
    succ = defaultdict(list)
    starts = [entry, exit_]
    for _, v, e in g.out_edges(scope_node, data=True):
        if e["layer"] == M.AST and e.get("role") == "raise":
            starts.append(v)
    seen = set(starts)
    stack = list(starts)
    # the scope's cfg nodes: connected to Entry / Exit / Exit(how=raise) by cfg edges in either direction (a
    # handler nothing raises into has no in-edge, but CPython keeps it and the graph keeps its out-edges)
    while stack:
        u = stack.pop()
        for _, v, d in g.out_edges(u, data=True):
            if d["layer"] != M.CFG:
                continue
            exc = bool(d.get("exc"))
            succ[u].append((v, exc))
            if v not in seen:
                seen.add(v)
                stack.append(v)
        for v, _, d in g.in_edges(u, data=True):
            if d["layer"] == M.CFG and v not in seen:
                seen.add(v)
                stack.append(v)
    label_cache = {}

    def label(n):
        if n in label_cache:
            return label_cache[n]
        d = nodes[n]
        if n == entry:
            lab = "E"
        elif n == exit_:
            lab = "X"
        elif d["kind"] == "Exit":
            lab = "R" if d.get("how") == "raise" else "X"
        elif d["kind"] == "With" and d.get("part") in ("exit",):
            original = d.get("copy_of", n)
            lab = d["line"]
            for u, _, e in g.in_edges(original, data=True):
                if e["layer"] == M.AST and e.get("role") == "exit":
                    lab = nodes[u]["line"]
        else:
            lab = d.get("stmt_line", d["line"])
        label_cache[n] = lab
        return lab

    def silent(n):
        d = nodes[n]
        if d.get("no_code"):
            return True
        return d["kind"] == "Stmt" and d.get("type") in ("global", "nonlocal")

    pairs = set()
    for u in seen:
        if silent(u) and u != entry:
            continue
        a = label(u)
        visited = set()
        work = list(succ.get(u, ()))
        while work:
            v, exc = work.pop()
            if (v, exc) in visited:
                continue
            visited.add((v, exc))
            if silent(v):
                work.extend((w, exc or e) for w, e in succ.get(v, ()))
                continue
            b = label(v)
            if b != a:
                pairs.add((a, b, exc))
    return pairs


def graph_scope_key(g, n):
    """(kind, first line, character column) of a graph scope node, as the bytecode side keys code objects."""
    from orionparser.graph import model as M
    d = g.nodes[n]
    if d["kind"] == "File":
        return ("module", 1, 0)
    first = d["line"]
    holder = n
    if d["kind"] == "Block" and d.get("scope_kind") == "type params":
        # the generic parameters' code starts where the def / class does (its first decorator)
        for u, _, e in g.in_edges(n, data=True):
            if e["layer"] == M.AST and e.get("role") == "type_params":
                holder = u
    for _, v, e in g.out_edges(holder, data=True):
        if e["layer"] == M.AST and e.get("role") == "decorator":
            first = min(first, g.nodes[v]["line"])
    if d["kind"] == "Func":
        kind = "lambda" if d.get("is_lambda") else "function"
    elif d["kind"] == "Type":
        kind = "class"
    elif d["kind"] == "Ope":
        kind = "genexpr"
    else:
        kind = d.get("scope_kind", d["kind"])
    return (kind, first, d.get("col", 1) - 1)


# =============================================================================================
# per file
# =============================================================================================
def check_one(job):
    from orionparser.graph.py_deep import call_deep
    return call_deep(_check_one, job)


def _check_one(job):
    warnings.simplefilter("ignore", SyntaxWarning)
    path, root = job
    from py_ast_oracle import read_source
    from orionparser.graph.py_builder import build_py_graph, PyParseError
    result = {"file": path, "root": root}
    try:
        source = read_source(path)
        expected, unpaired, unbound, analysis_wrong = bytecode_facts(source, path)
    except (SyntaxError, UnicodeDecodeError, LookupError, ValueError, RecursionError, MemoryError) as error:
        result["excluded"] = f"CPython が拒否: {type(error).__name__}: {error}"
        return result
    start = time.time()
    try:
        g = build_py_graph(Path(path), root=root)
    except PyParseError as error:
        result["parser_failure"] = str(error)
        return result
    except Exception:  # noqa: BLE001
        result["mismatches"] = [("<file>", "builder error", traceback.format_exc(limit=6), None)]
        return result
    result["build_seconds"] = time.time() - start
    if g.graph.get("parse_errors"):
        result["parser_failure"] = str(g.graph["parse_errors"][:1])
        return result
    mismatches = []
    flows = graph_flows(g)
    graph_keys = {}
    for n, (entry, exit_) in flows.items():
        graph_keys.setdefault(graph_scope_key(g, n), []).append((n, entry, exit_))
    lines = source.split("\n")
    codes = 0
    matched = 0
    edges = 0
    for code in unpaired:
        mismatches.append((code.co_qualname, "code without ast scope", code.co_firstlineno, None))
    used = set()
    for key, facts in expected.items():
        kind, qualname, first, col = key
        scope = facts["scope"]
        # graph keys use character columns
        text = lines[first - 1] if 0 < first <= len(lines) else ""
        gkey = ("module", 1, 0) if kind == "module" else None
        node = scope.node
        if kind != "module" and hasattr(node, "col_offset"):
            nline = node.lineno
            ntext = lines[nline - 1] if 0 < nline <= len(lines) else ""
            ccol = len(ntext.encode("utf-8")[:node.col_offset].decode("utf-8", errors="replace"))
            gkey = (kind, first, ccol)
        candidates = graph_keys.get(gkey) if gkey else None
        codes += 1
        if not candidates:
            mismatches.append((f"{qualname}@{first}", "no graph cfg", sorted(map(str, graph_keys))[:0], gkey))
            continue
        n, entry, exit_ = candidates[0]
        used.add(gkey)
        if g.nodes[n].get("reachable") is False:
            mismatches.append((f"{qualname}@{first}", "code object of a scope the graph calls unreachable", None, gkey))
            continue
        actual = graph_pairs(g, n, entry, exit_)
        exp = facts["pairs"]
        edges += len(exp)
        if actual == exp:
            matched += 1
            continue
        only_b = sorted(exp - actual, key=str)
        only_g = sorted(actual - exp, key=str)
        kinds = defaultdict(set)
        for st in scope.stmts:
            kinds[st.label].add(st.kind)

        def kind_of(label):
            if label in ("E", "X", "R"):
                return label
            return "/".join(sorted(kinds.get(label, {"?"})))
        for side, triples in (("bytecode-only", only_b), ("graph-only", only_g)):
            for a, b, exc in triples:
                result.setdefault("categories", Counter())[
                    f"{side} {kind_of(a)}->{kind_of(b)}{' exc' if exc else ''}"] += 1
        lines_involved = {x for a, b, _ in only_b + only_g for x in (a, b) if isinstance(x, int)}
        excerpt = [f"{ins.offset:>5} {ins.opname} {ins.argrepr[:24]} "
                   f"{ins.positions.lineno}:{ins.positions.col_offset}"
                   for ins in dis.get_instructions(facts["code"]) if ins.positions.lineno in lines_involved][:16]
        mismatches.append((f"{qualname}@{first}", "pairs", only_b, only_g, excerpt))
    unreachable_scopes = 0
    for gkey, found in graph_keys.items():
        if gkey not in used:
            if all(g.nodes[n].get("reachable") is False for n, _, _ in found):
                unreachable_scopes += 1      # the graph agrees: CPython built no code object (unreachable code)
                continue
            mismatches.append((f"{gkey[0]}@{gkey[1]}", "graph cfg without code object", None, gkey))
    # maybe_unbound
    graph_unbound = set()
    for n, d in g.nodes(data=True):
        if d.get("kind") == "Use" and d.get("maybe_unbound"):
            graph_unbound.add((d["line"], d["col"], d["name"]))
    if graph_unbound != unbound:
        mismatches.append(("<file>", "maybe_unbound", sorted(unbound - graph_unbound),
                           sorted(graph_unbound - unbound)))
    if analysis_wrong:
        # the oracle's own unbound-local analysis (DELETE_FAST) must reproduce every LOAD_FAST / LOAD_FAST_CHECK
        mismatches.append(("<file>", "oracle unbound analysis", analysis_wrong[:20], None))
    result["mismatches"] = mismatches
    result["codes"] = codes
    result["matched"] = matched
    result["edges"] = edges
    result["unbound"] = len(unbound)
    result["unreachable_scopes"] = unreachable_scopes
    return result


def main(argv=None):
    warnings.simplefilter("ignore", SyntaxWarning)
    from check_py_graph import corpora, corpus_files, corpus_digest
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("--corpus", action="append", choices=sorted(corpora()))
    cli.add_argument("--file", action="append")
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--show", type=int, default=20)
    cli.add_argument("--categories", type=int, default=60)
    args = cli.parse_args(argv)
    if args.file:
        plan = {"files": [(str(Path(f).resolve()), str(Path(f).resolve().parent)) for f in args.file]}
    else:
        names = args.corpus or ["repo", "fixtures", "parser_sample", "stdlib"]
        plan = {name: corpus_files(name) for name in names}
    print(f"Python {sys.version.split()[0]}  oracle: compile() + dis (exception table, co_positions)")
    jobs = [(name, job) for name, files in plan.items() for job in files]
    index = {job[0]: name for name, job in jobs}
    results = defaultdict(list)
    started = time.time()
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=50) as pool:
            for r in pool.imap_unordered(check_one, [job for _, job in jobs], chunksize=2):
                results[index[r["file"]]].append(r)
    else:
        for name, job in jobs:
            results[name].append(check_one(job))
    failed = False
    header = (f"{'corpus':<14}{'files':>7}{'codes':>8}{'match':>8}{'differ':>8}{'edges':>9}{'unbound':>9}"
              f"{'excluded':>9}{'parser-fail':>12}")
    print(header)
    print("-" * len(header))
    for name in plan:
        rows = results[name]
        compared = [r for r in rows if "mismatches" in r]
        codes = sum(r.get("codes", 0) for r in compared)
        matched = sum(r.get("matched", 0) for r in compared)
        n_mis = sum(len(r["mismatches"]) for r in compared)
        excluded = [r for r in rows if "excluded" in r]
        failures = [r for r in rows if "parser_failure" in r]
        print(f"{name:<14}{len(rows):>7}{codes:>8}{matched:>8}{n_mis:>8}{sum(r.get('edges', 0) for r in compared):>9}"
              f"{sum(r.get('unbound', 0) for r in compared):>9}{len(excluded):>9}{len(failures):>12}"
              f"  corpus {corpus_digest(plan[name])}")
        if n_mis or failures:
            failed = True
    for name in plan:
        rows = results[name]
        kinds = Counter()
        shown = 0
        for r in sorted(rows, key=lambda r: r["file"]):
            for scope, item, exp, act, *excerpt in r.get("mismatches", ()):
                kinds[item] += 1
                if shown < args.show:
                    shown += 1
                    rel = os.path.relpath(r["file"], r["root"])
                    print(f"  {rel} :: {scope} :: {item}\n      bytecode only: {str(exp)[:600]}\n"
                          f"      graph only:    {str(act)[:600]}")
                    for text in (excerpt[0] if excerpt else ()):
                        print(f"        dis {text}")
        if kinds:
            print(f"[{name}] mismatches by item: {dict(kinds)}")
        cats = Counter()
        for r in rows:
            cats.update(r.get("categories") or {})
        if cats:
            print(f"[{name}] differing triples by statement kind ({sum(cats.values())}):")
            for cat, n in cats.most_common(args.categories):
                print(f"    {n:7}  {cat}")
        for r in rows:
            if "parser_failure" in r:
                print(f"  parser failure: {r['file']}: {r['parser_failure']}")
        excluded = sorted((r for r in rows if "excluded" in r), key=lambda r: r["file"])
        if excluded:
            # one by one: only files CPython itself rejects (no bytecode exists).  check_py_graph's oracle is ast +
            # symtable: a file ast.parse accepts but compile() rejects (a misplaced ``from __future__``) is compared
            # there and out of scope here
            print(f"[{name}] out of scope (CPython rejects, no bytecode): {len(excluded)} files")
            for r in excluded:
                print(f"    {os.path.relpath(r['file'], r['root'])}: {r['excluded']}")
    print(f"time {time.time() - started:.1f}s")
    print("FAILED" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
