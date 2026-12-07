"""Check the cfg and dfg layers of the Python graph by running code (python-property-graph-spec.md §4.3, §4.4, §17.6).

    python tools/conformance/check_py_flow_runtime.py [--cases DIR] [--verbose] [--show N]

Every module of ``tests/conformance/py_flow_cases`` (files not starting with ``_``; ``_helpers.py`` there is importable)
defines small functions and ``CALLS = [(function_name, args_tuple[, kwargs_dict]), ...]``: several inputs per
function, so that every path runs -- the exceptional ones too (an input that makes a statement raise).  A call
that raises is fine (the checker catches it); a generator is consumed with ``list()``, a coroutine is run with
``asyncio.run``.  For each module the graph is built (``build_py_graph(path, root=path.parent)``), the module
compiled, every code object of it put under ``sys.monitoring`` INSTRUCTION, the module executed and every call run
under ``sys.settrace`` (frames of that file only).  Each frame of a function (a generator / coroutine frame is one
frame across its resumptions) gives a sequence of labels: ``E`` (the call), the line of every ``line`` event, then
``X`` (``return`` event, no exception pending) or ``R`` (``return`` event while an exception leaves the frame); a
frame suspended at a ``yield`` / ``await`` has no end.  An exception in the frame between two labels
(``sys.monitoring`` RAISE / RERAISE / PY_THROW: settrace's ``exception`` event misses a re-raise and reports the
StopIteration a ``yield from`` handles itself) makes the transition *exceptional*; a ``return`` event at a
RETURN_VALUE / RETURN_CONST ends with X, at any other instruction (the frame unwinds) with R.

(i) cfg, both ways -- per function, the set of observed transitions (label A, label B, exceptional; A != B) must be
    EQUAL to the graph's set (``check_py_cfg_bytecode.graph_pairs``: the cfg edges between the nodes of different
    labels, through ``no_code`` nodes; ``__exit__`` nodes carry the ``with``'s line): a transition the cfg does not
    have is unexplained, a cfg transition no run took is uncovered (an edge no input can take is a graph error).
    Swallowed exceptions are transitions like any other (the ``suppress`` edge).
    A -> A (a line event of the line just left) is judged by its cause, by column: a backward jump at the event
    (the jump and its target located by ``co_positions``) re-enters the innermost loop of the line that holds them
    -- a ``for`` / ``while`` needs a cfg ``loop_back`` / ``continue`` edge into it from a node of the same label, a
    comprehension's loop / an ``await`` / ``yield from`` (their SEND loop) / an ``async with`` / ``async for``'s
    implicit await need that node in the graph; an exception handled inside the label (EXCEPTION_HANDLED) needs a
    cfg exception path from a node of the label to a node of the label.
(ii) dfg -- every read that RAN (its LOAD instruction executed: sys.monitoring INSTRUCTION) is judged, by one of:
    * in-function dfg, line level: a local of the function (or a global / free variable the function itself
      bound) read at the line event of line B: the run-time "last assignment" (the line whose execution made
      ``f_locals[v]`` a different object or newly bound; ``param`` when never rebound) must be the line of a dfg
      in-edge source of the use (``param`` = a ``Var`` source); a name bound during the line event itself (a
      ``:=``, a capture, a one-line loop) is judged by the binding of its line;
    * in-function dfg, instruction level: a comprehension variable (a local of the function since PEP 709), and a
      local read on a line that also binds it (a one-line loop): the STORE_FAST that last bound it in the frame
      must be a dfg in-edge source of the read (none: the parameter, a ``Var`` source);
    * ref layer: a global (LOAD_GLOBAL / LOAD_NAME), a free or cell variable (LOAD_DEREF), a class-body name, a
      ``self.x`` with a ``Var(role=attr)``: the instruction that made the value (STORE_GLOBAL / STORE_NAME /
      STORE_DEREF anywhere in the module, any frame; an attribute: the statement whose ``obj.x = ...`` ran last
      for that object -- every class of the module gets a recording ``__setattr__``) must lie in a write site of
      the use's Var (``ref`` in-edges with access write / readwrite / bind); a builtin / a module attribute the
      import system set must have no write site; a cell parameter must be ``Var(role=param)``;
    * unbound claim: a read that raised NameError / UnboundLocalError (the name was unbound) must be a
      ``Use(maybe_unbound=True)`` for a local, else its statement must have an implicit exception edge.
    Closure: every reading instruction that ran (LOAD_FAST* / LOAD_DEREF / LOAD_GLOBAL / LOAD_NAME /
    LOAD_FROM_DICT_*, LOAD_ATTR of a ``self.x`` with a Var) was judged by one of these, except the compiler's own
    loads that no source ``Name`` reads (a class body's ``__name__``, super()'s ``__class__`` and implicit first
    argument, a generator expression's ``.0``, the cell a closure is built from).  A use of a line event whose
    LOAD did not run in that event (the other arm of a conditional expression, a short-circuited operand) is no
    read; it is counted apart, not judged.
(iii) dfg coverage -- every dfg edge into a checkable use must have been observed.

Exit code 1 if anything is unexplained, uncovered or wrong, or a function of the cases never ran.
"""
from __future__ import annotations

import argparse
import asyncio
import builtins
import copy
import dis
import inspect
import os
import sys
import types
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

from orionparser.graph import model as M          # noqa: E402
from orionparser.graph.py_builder import build_py_graph   # noqa: E402
from check_py_cfg_bytecode import graph_pairs   # noqa: E402

CASES = REPO / "tests" / "conformance" / "py_flow_cases"
RESUME = dis.opmap["RESUME"]
SEND = dis.opmap["SEND"]
YIELD_VALUE = dis.opmap["YIELD_VALUE"]
RETURNS = (dis.opmap["RETURN_VALUE"], dis.opmap["RETURN_CONST"])
JUMP_BACKWARD = dis.opmap["JUMP_BACKWARD"]
JUMP_BACKWARD_NI = dis.opmap["JUMP_BACKWARD_NO_INTERRUPT"]
MONITOR_TOOL = 4      # sys.monitoring tool id for RAISE / RERAISE / PY_THROW (settrace's 'exception' misses a
#                       re-raise and reports the StopIteration of a finished ``yield from``)
REF_ROLES = ("free", "attr", "classvar")              # Vars whose reads only the ref layer judges
REF_BINDINGS = ("free", "global-implicit")
WRITE_ACCESS = ("write", "readwrite", "bind", "maybe-write")
MISSING = object()
COMPILER_NAMES = ("__name__", "__class__")     # a class body's ``__module__ = __name__``, super()'s cell
NAME_LOADS = ("LOAD_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_LOAD_FAST", "STORE_FAST_LOAD_FAST", "LOAD_DEREF",
              "LOAD_GLOBAL", "LOAD_NAME", "LOAD_FROM_DICT_OR_DEREF", "LOAD_FROM_DICT_OR_GLOBALS")
IMPORT_SYSTEM = ("__name__", "__file__", "__doc__", "__spec__", "__loader__", "__package__", "__builtins__",
                 "__cached__")


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def span_of(d):
    """(line, col0, end_line, end_col0 exclusive) of a node."""
    return d["line"], d["col"] - 1, d["end_line"], d["end_col"]


def contains(span, pos):
    l1, c1, l2, c2 = span
    pl, pc, pel, pec = pos
    if pl is None or pc is None:
        return False
    pel = pl if pel is None else pel
    pec = pc if pec is None else pec
    return (l1, c1) <= (pl, pc) and (pel, pec) <= (l2, c2)


# =============================================================================================
# the static side
# =============================================================================================
class Static:
    """Indexes of the graph of one module: reads by position, ref targets, write sites, dfg sources."""

    def __init__(self, g):
        self.g = g
        self.at = defaultdict(list)          # (line, col0) -> [Use / Ope(Attribute)]
        self.by_line = defaultdict(list)
        self.ref = {}                        # read node -> Var
        self.writes = defaultdict(list)      # Var -> [(node, span)] (ref access write / readwrite / bind)
        self.dfg_in = defaultdict(set)
        self.parent = {}
        self.cfg_out = defaultdict(list)
        self.classvars = defaultdict(list)   # name -> [Var(role=classvar)]
        self.line_reads = set()              # reads judged at instruction level (FuncInfo.line_reads)
        for n, d in g.nodes(data=True):
            if d["kind"] == "Var" and d.get("role") == "classvar":
                self.classvars[d["name"]].append(n)
            if d["kind"] == "Use" or (d["kind"] == "Ope" and d.get("type") == "Attribute"):
                self.at[(d["line"], d["col"] - 1)].append(n)
                self.by_line[d["line"]].append(n)
        for u, v, e in g.edges(data=True):
            layer = e["layer"]
            if layer == M.REF:
                if g.nodes[v]["kind"] == "Var" and g.nodes[u]["kind"] != "Var":
                    if e.get("access") != "bind":
                        self.ref.setdefault(u, v)
                    if e.get("access") in WRITE_ACCESS:
                        self.writes[v].append((u, span_of(g.nodes[u])))
            elif layer == M.DFG:
                self.dfg_in[v].add(u)
            elif layer == M.CFG:
                self.cfg_out[u].append(e)
            elif layer == M.AST and v not in self.parent:
                self.parent[v] = u

    def name_of(self, n):
        d = self.g.nodes[n]
        var = self.ref.get(n)
        return d["name"], (self.g.nodes[var]["name"] if var is not None else d["name"])

    def node_at(self, pos, name, access=None, attr=False, after=False):
        """The Use (Ope(Attribute) when ``attr``) named ``name`` at instruction position ``pos``; with ``after``
        (the second operand of a superinstruction, no position of its own) the nearest one after it on its line."""
        line, col = pos[0], pos[1]
        if line is None:
            return None

        def fits(n):
            d = self.g.nodes[n]
            if attr != (d["kind"] == "Ope"):
                return False
            if name not in self.name_of(n):
                return False
            return access is None or d.get("access") in access
        if not after:
            for n in self.at.get((line, col), ()):
                if fits(n):
                    return n
        cands = sorted((self.g.nodes[n]["col"], n) for n in self.by_line.get(line, ()) if fits(n))
        later = [n for c, n in cands if c - 1 > col] if after else []
        if later:
            return later[0]
        return cands[0][1] if (after and cands) else None

    def stmt_of(self, n):
        """The cfg node of the statement a node is in."""
        cur = n
        while cur is not None:
            if self.cfg_out.get(cur):
                return cur
            cur = self.parent.get(cur)
        return None


# =============================================================================================
# the static side: one function of the graph
# =============================================================================================
class FuncInfo:
    def __init__(self, g, func_id, owners):
        self.g = g
        self.id = func_id
        data = g.nodes[func_id]
        self.qualname = data["qualname"]
        self.scope_key = data.get("scope_key")
        self.line = data["line"]
        self.entry = self.exit = None
        for _, v, d in g.out_edges(func_id, data=True):
            if d["layer"] == M.AST and d["role"] == "entry":
                self.entry = v
            elif d["layer"] == M.AST and d["role"] == "exit":
                self.exit = v
        self.triples = graph_pairs(g, func_id, self.entry, self.exit)
        self.self_exc, self.self_loops = same_label_facts(g, func_id, self.entry, self.exit)
        self.case_lines = set()
        for n, d in g.nodes(data=True):
            if d["kind"] == "Sel" and d.get("type") == "case" and n.startswith(func_id + "#"):
                self.case_lines.add(d["line"])
        self.uses_at = defaultdict(list)       # line -> [(use id, name, source lines, has param source)]
        self.names_at = defaultdict(set)
        self.dfg_edges = set()                 # (source label: line or "param", use id)
        self.globals = set()                   # names declared global here (their values: frame.f_globals)
        self.comp_edges = set()                # (definition, read) of comprehension variables
        self.free = set()                      # free variables read here (their values: frame.f_locals)
        self.walrus = set()                    # (line, name): read on a line whose := binds it
        self.line_reads = set()                # reads of a local on a line that also binds it
        self._uses(owners.get(func_id, ()))

    def _uses(self, use_ids):
        g = self.g
        walrus_lines = set()
        infos = []
        for u in use_ids:
            d = g.nodes[u]
            var = None
            for _, v, e in g.out_edges(u, data=True):
                if e["layer"] == M.REF:
                    var = v
            if var is None:
                continue
            if d["access"] == "write" and any(
                    e["layer"] == M.AST and g.nodes[p]["kind"] == "Ope" and g.nodes[p].get("type") == "NamedExpr"
                    for p, _, e in g.in_edges(u, data=True)):
                walrus_lines.add((d["line"], var))
            infos.append((u, d, var))
        bound_lines = {(d["line"], var) for u, d, var in infos if d["access"] in ("write", "readwrite")}
        for u, d, var in infos:
            if d["access"] not in ("read", "call", "readwrite"):
                continue
            vd = g.nodes[var]
            flags = vd.get("flags") or ""
            if "comp_iter" in flags or vd.get("comprehension"):
                # a comprehension's own variable: judged per read at instruction level (its STORE_FAST)
                for s_, _, e in g.in_edges(u, data=True):
                    if e["layer"] == M.DFG and e.get("var") == var:
                        self.comp_edges.add((s_, u))
                continue
            if vd.get("role") in REF_ROLES or vd.get("binding") in REF_BINDINGS:
                continue        # judged by the ref layer (its LOAD_GLOBAL / LOAD_DEREF)
            if vd.get("scope") != self.scope_key and vd.get("binding") not in ("cell", "global-explicit"):
                continue        # a name of another scope (a module global, a builtin): the ref layer
            if vd.get("binding") == "cell" and vd.get("scope") != self.scope_key:
                # a free variable (nonlocal): bound outside until this function assigns it (like a global)
                self.globals.add(d["name"])
                self.free.add(d["name"])
            if (d["line"], var) in walrus_lines:
                self.walrus.add((d["line"], d["name"]))
            if vd.get("binding") == "global-explicit":
                self.globals.add(d["name"])
            lines = set()
            param = False
            for s, _, e in g.in_edges(u, data=True):
                if e["layer"] == M.DFG and e.get("var") == var:
                    if g.nodes[s]["kind"] == "Var":
                        param = True
                        self.dfg_edges.add(("param", u))
                    else:
                        lines.add(g.nodes[s]["line"])
                        self.dfg_edges.add((g.nodes[s]["line"], u))
            self.uses_at[d["line"]].append((u, d["name"], lines, param))
            if (d["line"], var) in bound_lines and vd.get("binding") == "local":
                self.line_reads.add(u)
            self.names_at[d["line"]].add(d["name"])


def same_label_facts(g, scope_node, entry, exit_):
    """What re-enters a label inside the graph: labels with a cfg exception path from a node of the label to a node
    of the label, and label -> the loop nodes a ``loop_back`` / ``continue`` edge from a node of the label enters
    (through ``no_code`` nodes; the labels of ``graph_pairs``)."""
    nodes = g.nodes
    succ = defaultdict(list)
    starts = [entry, exit_]
    for _, v, e in g.out_edges(scope_node, data=True):
        if e["layer"] == M.AST and e.get("role") == "raise":
            starts.append(v)
    seen = set(starts)
    stack = list(starts)
    while stack:
        u = stack.pop()
        for _, v, d in g.out_edges(u, data=True):
            if d["layer"] != M.CFG:
                continue
            succ[u].append((v, bool(d.get("exc")), d.get("branch")))
            if v not in seen:
                seen.add(v)
                stack.append(v)
        for v, _, d in g.in_edges(u, data=True):
            if d["layer"] == M.CFG and v not in seen:
                seen.add(v)
                stack.append(v)

    def label(n):
        d = nodes[n]
        if n == entry:
            return "E"
        if n == exit_ or d["kind"] == "Exit":
            return "X"
        if d["kind"] == "With" and d.get("part") == "exit":
            original = d.get("copy_of", n)
            for u, _, e in g.in_edges(original, data=True):
                if e["layer"] == M.AST and e.get("role") == "exit":
                    return nodes[u]["line"]
            return d["line"]
        return d.get("stmt_line", d["line"])

    def silent(n):
        d = nodes[n]
        return bool(d.get("no_code")) or (d["kind"] == "Stmt" and d.get("type") in ("global", "nonlocal"))

    self_exc = set()
    loops = defaultdict(set)
    for u in seen:
        if silent(u) and u != entry:
            continue
        a = label(u)
        if a in ("E", "X"):
            continue
        visited = set()
        work = list(succ.get(u, ()))
        while work:
            v, exc, branch = work.pop()
            if (v, exc, branch) in visited:
                continue
            visited.add((v, exc, branch))
            if silent(v):
                work.extend((w, exc or e, b) for w, e, b in succ.get(v, ()))
                continue
            if label(v) == a:
                if exc:
                    self_exc.add(a)
                if branch in (M.LOOP_BACK, M.CONTINUE):
                    loops[a].add(nodes[v].get("copy_of", v))
    return self_exc, loops


def build_infos(g):
    # the function a Use belongs to: up the ast edges to the nearest def / lambda / class / module (a default,
    # decorator or annotation belongs to the scope around its def; a comprehension to the function that runs it)
    parent = {}
    for u, v, e in g.edges(data=True):
        if e["layer"] == M.AST and v not in parent:
            parent[v] = (u, e.get("role"))
    outer_roles = ("default", "decorator", "annotation", "returns", "base", "keyword")
    owners = defaultdict(list)
    for n, d in g.nodes(data=True):
        if d["kind"] != "Use":
            continue
        cur = n
        while cur in parent:
            p, role = parent[cur]
            if g.nodes[p]["kind"] in ("Func", "Type", "File") and role not in outer_roles:
                owners[p].append(n)
                break
            cur = p
    infos = {}
    for n, d in g.nodes(data=True):
        if d["kind"] == "Func":
            infos[(d["qualname"], d["line"], d["col"])] = FuncInfo(g, n, owners)
    return infos


# =============================================================================================
# the run-time side
# =============================================================================================
class Frame:
    __slots__ = ("info", "lines", "states", "prev", "last", "end", "exc_pending", "started", "exc_flags", "snaps",
                 "partial", "after", "ran", "ran_now", "raised", "raised_now", "causes", "handled")

    def __init__(self, info):
        self.info = info
        self.lines = []
        self.exc_flags = []      # per line event: an exception event came before it (since the previous label)
        self.states = []
        self.prev = {}
        self.last = {}
        self.end = None
        self.exc_pending = False
        self.started = False
        self.snaps = {}
        self.after = []          # per line event: the last assignment of the names it reads, seen at the next event
        self.ran = []            # per line event: the instructions (code, offset) run until the next event
        self.ran_now = set()
        self.raised = []         # per line event: the instructions that raised NameError / UnboundLocalError
        self.raised_now = set()
        self.causes = []         # per line event: ("jump", code, offset) / ("handler",) / None
        self.handled = None      # (code, offset) of a handler of the label of the last line event
        self.partial = {}        # variable -> line of the last in-place change (a.x = ..., a[i] = ...) since its binding


class Recorder:
    def __init__(self, filename, infos, static, module_code, codes):
        self.filename = norm(filename)
        self.infos = infos
        self.static = static
        self.module_code = module_code
        self.codes = codes
        self.code_set = set(codes)
        self.code_info = {}
        self.frames = {}
        self.done = []
        self.errors = []
        self.handler_line = {}
        self.executed = set()     # (code, offset) of the instructions run
        self.acts = {}
        self.positions = {}
        # instruction-level binding records
        self.gsite = {}           # (id(globals), name) -> ("site", code, offset) / ("deleted", code, offset)
        self.nsite = {}           # (id(class namespace), name) -> idem
        self.csite = {}           # (class body code, name) -> idem (a class attribute, found from the class)
        self.cells = defaultdict(list)    # name -> [(value, site)] of STORE_DEREF / DELETE_DEREF
        self.pending = []         # STORE_DEREF whose stored value is read at the next instruction
        self.fsite = {}           # (frame, name) -> site of the last STORE_FAST (comprehension variables)
        self.asite = {}           # id(object) -> {attribute: site}
        self.cls_code = {}        # class -> the code of its body
        self.keep = []            # objects whose id is a key above
        self.hook_depth = 0
        self.iobs = []            # (kind, node, name, source, code, offset)
        self.compiler_loads = Counter()
        self.positions_index()
        self.untraced = {c for c in codes if c is not module_code and self.info_of(c) is None}

    # -- positions -------------------------------------------------------------------------------
    def pos(self, code, offset):
        p = self.positions.get(code)
        if p is None:
            p = self.positions[code] = list(code.co_positions())
        q = p[offset // 2]
        return q[0], q[2], q[1], q[3]          # (line, col0, end_line, end_col0)

    def positions_index(self):
        """(line, col0, name) -> [(code, offset)] of the LOAD instructions; (line, name) -> the superinstructions
        whose second operand loads ``name`` (no position of its own)."""
        self.load_at = defaultdict(list)
        self.super_at = defaultdict(list)
        for code in self.codes:
            for ins in dis.get_instructions(code):
                p = ins.positions
                if p.lineno is None or "LOAD" not in ins.opname:
                    continue
                names = ins.argval if isinstance(ins.argval, tuple) else (ins.argval,)
                if not names or not isinstance(names[0], str):
                    continue
                self.load_at[(p.lineno, p.col_offset, names[-1] if ins.opname == "STORE_FAST_LOAD_FAST"
                              else names[0])].append((code, ins.offset))
                if len(names) > 1:
                    self.super_at[(p.lineno, names[1])].append((code, ins.offset))

    def read_instructions(self, use):
        d = self.static.g.nodes[use]
        found = self.load_at.get((d["line"], d["col"] - 1, d["name"]))
        if found:
            return found
        var = self.static.ref.get(use)
        if var is not None and self.static.g.nodes[var]["name"] != d["name"]:
            found = self.load_at.get((d["line"], d["col"] - 1, self.static.g.nodes[var]["name"]))
            if found:
                return found
        return self.super_at.get((d["line"], d["name"]), ())

    # -- settrace ------------------------------------------------------------------------------
    def info_of(self, code):
        if code not in self.code_info:
            info = None
            if norm(code.co_filename) == self.filename:
                candidates = [(line, col, i) for (qualname, line, col), i in self.infos.items()
                              if qualname == code.co_qualname and line >= code.co_firstlineno]
                if candidates:
                    # a decorated def starts at its first decorator: the nearest def line from there; lambdas on one
                    # line: the last one that starts before the code's first instruction
                    first = min(line for line, _, _ in candidates)
                    same = [(col, i) for line, col, i in candidates if line == first]
                    body = [p[2] for p in code.co_positions() if p[0] == first and p[2] is not None and p[2] > 0]
                    start = min(body) + 1 if body else 0
                    before = [(col, i) for col, i in same if col <= start] or same
                    info = max(before, key=lambda t: t[0])[1]
            self.code_info[code] = info
        return self.code_info[code]

    def global_trace(self, frame, event, arg):
        info = self.info_of(frame.f_code)
        if info is None:
            return None
        try:
            rec = self.frames.get(frame)
            if rec is None:
                rec = self.frames[frame] = Frame(info)
                self.done.append(rec)
            if not rec.started:
                rec.started = True
                rec.prev = dict(frame.f_locals)
                for name in info.globals - info.free:
                    if name in frame.f_globals:
                        rec.prev[name] = frame.f_globals[name]
                rec.last = {k: "param" for k in rec.prev}
                rec.snaps = {k: snapshot(v) for k, v in rec.prev.items()}
        except BaseException as e:      # a failure of the checker must not vanish inside the trace hook
            self.errors.append(repr(e))
            return None
        return self.local_trace

    def local_trace(self, frame, event, arg):
        try:
            rec = self.frames.get(frame)
            if rec is None:
                return None
            if event == "line":
                self.on_line(rec, frame)
            elif event == "exception":
                pass        # sys.monitoring RAISE / RERAISE / PY_THROW decide (this event also reports the
                #             StopIteration a ``yield from`` handles itself in SEND)
            elif event == "return":
                code = frame.f_code
                op = code.co_code[frame.f_lasti]
                if op in (YIELD_VALUE, RESUME) and not rec.exc_pending:
                    pass                      # suspended at a yield / await: the frame goes on later
                elif op in RETURNS:
                    rec.end = ("X", rec.exc_pending)
                    self.frames.pop(frame, None)
                else:
                    rec.end = ("R", True)     # the frame unwinds: an exception leaves it
                    self.frames.pop(frame, None)
                if rec.end is not None and rec.lines and len(rec.ran) < len(rec.lines):
                    rec.ran.append(frozenset(rec.ran_now))
                    rec.raised.append(frozenset(rec.raised_now))
                if rec.end is not None and rec.lines and len(rec.after) < len(rec.lines):
                    current = dict(frame.f_locals)
                    rec.after.append({n: (rec.lines[-1] if n in current and current[n] is not rec.prev.get(n)
                                          else rec.last.get(n)) for n in rec.info.names_at.get(rec.lines[-1], ())})
        except BaseException as e:
            self.errors.append(repr(e))
        return self.local_trace

    # -- sys.monitoring ----------------------------------------------------------------------------
    def on_instruction(self, code, offset):
        self.executed.add((code, offset))
        frame = sys._getframe(1)
        try:
            if self.pending:
                self.resolve_pending()
            rec = self.frames.get(frame)
            if rec is None and code in self.untraced:
                # a generator expression / class body run from a traced frame: its reads belong to the line event
                # of the nearest traced frame below it
                f = frame.f_back
                while f is not None and rec is None:
                    rec = self.frames.get(f)
                    f = f.f_back
            if rec is not None:
                rec.ran_now.add((code, offset))
            acts = self.acts.get(code)
            if acts is None:
                acts = self.acts[code] = self.actions_of(code)
            act = acts.get(offset)
            if act is not None:
                self.run_act(frame, code, offset, act)
        except BaseException as e:      # noqa: BLE001
            self.errors.append(repr(e))

    def on_exception(self, code, offset, exc):
        """sys.monitoring RAISE / RERAISE: an exception in a traced frame (a re-raise has no trace event).  The
        StopIteration that ends an awaitable inside SEND is the protocol's own signal (SEND jumps on it, no
        exception edge): not an exception of the frame."""
        try:
            if isinstance(exc, StopIteration) and 0 <= offset < len(code.co_code) and code.co_code[offset] == SEND:
                return
            frame = sys._getframe(1)
            rec = self.frames.get(frame)
            if rec is not None:
                rec.exc_pending = True
                if isinstance(exc, NameError):
                    rec.raised_now.add((code, offset))
        except BaseException as e:      # noqa: BLE001
            self.errors.append(repr(e))

    def on_handled(self, code, offset, exc):
        """sys.monitoring EXCEPTION_HANDLED: a handler at the line of the last line event (a with's __exit__, an
        async for's END_ASYNC_FOR, a comprehension's cleanup) keeps the exception inside that label: what follows is
        an ordinary transition (check_py_cfg_bytecode drops the step between two instructions of one label)."""
        try:
            frame = sys._getframe(1)
            rec = self.frames.get(frame)
            if rec is None or not rec.lines:
                return
            key = (code, offset)
            line = self.handler_line.get(key)
            if key not in self.handler_line:
                positions = list(code.co_positions())
                k = offset // 2
                line = None
                while k < len(positions):
                    if positions[k][0] is not None:
                        line = positions[k][0]
                        break
                    k += 1
                self.handler_line[key] = line
            if line == rec.lines[-1]:
                rec.exc_pending = False
                rec.handled = key
        except BaseException as e:      # noqa: BLE001
            self.errors.append(repr(e))

    @staticmethod
    def on_line(rec, frame):
        exc = rec.exc_pending
        rec.exc_pending = False
        cur = dict(frame.f_locals)          # (cell variables included)
        for name in rec.info.globals - rec.info.free:
            if name in frame.f_globals:
                cur[name] = frame.f_globals[name]
        prev_line = rec.lines[-1] if rec.lines else None
        prev = rec.prev
        who = prev_line if prev_line is not None else "param"
        snaps = {}
        for k, v in cur.items():
            snaps[k] = snapshot(v)
            if k not in prev or prev[k] is not v:
                rec.last[k] = who
                rec.partial.pop(k, None)
            elif snaps[k] != rec.snaps.get(k):
                # the same object, changed in place: a partial write (they add up until the next binding)
                rec.partial[k] = rec.partial.get(k, frozenset()) | {who}
        for k in prev:
            if k not in cur:
                rec.last[k] = "unbound"
                rec.partial.pop(k, None)
        rec.prev = cur
        rec.snaps = snaps
        line = frame.f_lineno
        # the cause of a line event: a backward jump (the event comes with the jump: f_lasti is the jump), a
        # handler of the label just left (EXCEPTION_HANDLED), else the next line starting
        code = frame.f_code
        op = code.co_code[frame.f_lasti]
        if rec.handled:
            cause = ("handler",) + rec.handled
        elif op in (JUMP_BACKWARD, JUMP_BACKWARD_NI):
            cause = ("jump", code, frame.f_lasti)
        else:
            cause = None
        rec.handled = None
        rec.causes.append(cause)
        rec.lines.append(line)
        rec.exc_flags.append(exc)
        if rec.lines[:-1]:
            rec.after.append({n: rec.last.get(n) for n in rec.info.names_at.get(rec.lines[-2], ())})
            rec.ran.append(frozenset(rec.ran_now))
            rec.raised.append(frozenset(rec.raised_now))
            rec.ran_now = set()
            rec.raised_now = set()
        rec.states.append({n: (rec.last.get(n), n in cur, rec.partial.get(n))
                           for n in rec.info.names_at.get(line, ())})

    # -- instruction-level binding records ----------------------------------------------------------
    def actions_of(self, code):
        """offset -> what the instruction binds or reads (names of globals / class bodies / cells / comprehension
        variables, ``self.x`` attributes with a Var)."""
        st = self.static
        acts = {}
        if code not in self.code_set:
            return acts
        if code is self.module_code:
            kind = "module"
        elif not code.co_flags & inspect.CO_OPTIMIZED:
            kind = "class"
        else:
            kind = "func"
        instructions = list(dis.get_instructions(code))
        for index, ins in enumerate(instructions):
            op = ins.opname
            p = ins.positions
            pos = (p.lineno, p.col_offset, p.end_lineno, p.end_col_offset)
            name = ins.argval
            if op in ("STORE_GLOBAL", "DELETE_GLOBAL") or (op in ("STORE_NAME", "DELETE_NAME") and kind == "module"):
                acts[ins.offset] = ("gstore", name, op.startswith("DELETE"))
            elif op in ("STORE_NAME", "DELETE_NAME"):
                acts[ins.offset] = ("nstore", name, op.startswith("DELETE"))
            elif op in ("STORE_DEREF", "DELETE_DEREF"):
                acts[ins.offset] = ("cstore", name, op.startswith("DELETE"))
            elif op in ("STORE_FAST", "DELETE_FAST", "STORE_FAST_STORE_FAST", "STORE_FAST_MAYBE_NULL",
                        "LOAD_FAST_AND_CLEAR"):
                names = name if isinstance(name, tuple) else (name,)
                acts[ins.offset] = ("fstore", names, op in ("DELETE_FAST", "LOAD_FAST_AND_CLEAR"))
            elif op == "STORE_FAST_LOAD_FAST":
                store, load = name
                acts[ins.offset] = ("fstore_load", store, self.second_read(instructions, index, load), load)
            elif op in ("LOAD_FAST", "LOAD_FAST_CHECK"):
                node = self.comp_read(pos, name)
                if node is not None:
                    acts[ins.offset] = ("fload", ((name, node),))
            elif op == "LOAD_FAST_LOAD_FAST":
                a, b = name
                pairs = tuple((n, node) for n, node in ((a, self.comp_read(pos, a)),
                                                        (b, self.second_read(instructions, index, b)))
                              if node is not None)
                if pairs:
                    acts[ins.offset] = ("fload", pairs)
            elif op == "LOAD_GLOBAL" or (op == "LOAD_NAME" and kind == "module"):
                acts[ins.offset] = ("gload", name, st.node_at(pos, name))
            elif op in ("LOAD_NAME", "LOAD_FROM_DICT_OR_GLOBALS"):
                acts[ins.offset] = ("nload", name, st.node_at(pos, name))
            elif op in ("LOAD_DEREF", "LOAD_FROM_DICT_OR_DEREF"):
                acts[ins.offset] = ("dload", name, st.node_at(pos, name), op == "LOAD_FROM_DICT_OR_DEREF")
            elif op == "LOAD_ATTR":
                node = st.node_at(pos, name, attr=True)
                var = st.ref.get(node) if node is not None else None
                if var is not None and st.g.nodes[var].get("role") == "attr":
                    receiver = st.g.nodes[node].get("text", "").split(".")[0].strip()
                    acts[ins.offset] = ("aload", name, node, receiver)
        return acts

    def fast_kind(self, node):
        return "local" if node in self.static.line_reads else "comp"

    def second_read(self, instructions, index, name):
        """The Use the second operand of a superinstruction loads (it has no position of its own): the leftmost
        read of ``name`` inside the span of the first following instruction that holds one (the expression that
        consumes the value)."""
        st = self.static
        taken = set()       # reads the loads in between load themselves
        for ins in instructions[index + 1:index + 8]:
            p = ins.positions
            if p.lineno is None:
                continue
            if "LOAD" in ins.opname:
                taken.add((p.lineno, p.col_offset + 1))
                continue
            span = (p.lineno, p.col_offset, p.end_lineno, p.end_col_offset)
            inside = sorted((st.g.nodes[n]["col"], n) for n in st.by_line.get(p.lineno, ())
                            if contains(span, span_of(st.g.nodes[n])) and name in st.name_of(n)
                            and (st.g.nodes[n]["line"], st.g.nodes[n]["col"]) not in taken
                            and st.g.nodes[n]["kind"] == "Use" and st.g.nodes[n].get("access") in
                            ("read", "call", "readwrite"))
            if inside:
                node = inside[0][1]
                return self.comp_read(span_of(st.g.nodes[node]), name)
        return self.comp_read(tuple(instructions[index].positions)[0:1] + (instructions[index].positions.col_offset,),
                              name, after=True)

    def comp_read(self, pos, name, after=False):
        st = self.static
        node = st.node_at(pos, name, access=("read", "call", "readwrite"), after=after)
        if node is None:
            return None
        var = st.ref.get(node)
        vd = st.g.nodes[var] if var is not None else {}
        if "comp_iter" in (vd.get("flags") or "") or vd.get("comprehension") or node in st.line_reads:
            return node
        return None

    def run_act(self, frame, code, offset, act):
        kind = act[0]
        site = ("site", code, offset)
        if kind == "gstore":
            self.gsite[(id(frame.f_globals), act[1])] = ("deleted", code, offset) if act[2] else site
        elif kind == "nstore":
            ns = frame.f_locals
            self.keep.append(ns)
            value = ("deleted", code, offset) if act[2] else site
            self.nsite[(id(ns), act[1])] = value
            self.csite[(code, act[1])] = value
        elif kind == "cstore":
            if act[2]:
                self.cells[act[1]].append((MISSING, ("deleted", code, offset)))
            else:
                self.pending.append((frame, act[1], site))
        elif kind == "fstore":
            for name in act[1]:
                self.fsite[(frame, name)] = ("deleted",) if act[2] else site
        elif kind == "fstore_load":
            self.fsite[(frame, act[1])] = site
            if act[2] is not None:
                self.iobs.append((self.fast_kind(act[2]), act[2], act[3], site, code, offset))
        elif kind == "fload":
            for name, node in act[1]:
                source = self.fsite.get((frame, name))
                if node in self.static.line_reads and name not in frame.f_locals:
                    source = ("unbound",)
                self.iobs.append((self.fast_kind(node), node, name, source, code, offset))
        elif kind in ("gload", "nload", "dload"):
            name, node = act[1], act[2]
            if node is None:
                self.compiler_loads[name] += 1
                return
            if kind == "dload":
                source = self.cell_source(frame, name)
                if act[3] and name in frame.f_locals and frame.f_locals is not None and \
                        isinstance(frame.f_locals, dict):
                    source = self.nsite.get((id(frame.f_locals), name), ("unrecorded",))
            elif kind == "nload" and isinstance(frame.f_locals, dict) and name in frame.f_locals:
                source = self.nsite.get((id(frame.f_locals), name), ("unrecorded",))
            else:
                g = frame.f_globals
                if name in g:
                    source = self.gsite.get((id(g), name))
                    if source is None:
                        source = ("import-system",) if name in IMPORT_SYSTEM else ("unrecorded",)
                elif name in frame.f_builtins:
                    source = ("builtin",)
                else:
                    source = ("unbound",)
            self.iobs.append(("ref", node, name, source, code, offset))
        elif kind == "aload":
            name, node, receiver = act[1], act[2], act[3]
            obj = frame.f_locals.get(receiver, MISSING)
            if obj is MISSING:
                source = ("no receiver",)
            else:
                try:
                    inst = object.__getattribute__(obj, "__dict__")
                except Exception:      # noqa: BLE001
                    inst = {}
                if name in inst:
                    source = self.asite.get(id(obj), {}).get(name, ("unrecorded",))
                else:
                    source = ("unbound",)
                    for klass in type(obj).__mro__:
                        if name in vars(klass):
                            source = ("class", self.csite.get((self.cls_code.get(klass), name)))
                            break
            self.iobs.append(("ref", node, name, source, code, offset))

    def cell_source(self, frame, name):
        try:
            value = frame.f_locals.get(name, MISSING)
        except Exception:      # noqa: BLE001
            value = MISSING
        if value is MISSING:
            return ("unbound",)
        for stored, site in reversed(self.cells[name]):
            if stored is value:
                return site
        return ("param",)

    def resolve_pending(self):
        pending, self.pending = self.pending, []
        for frame, name, site in pending:
            try:
                value = frame.f_locals.get(name, MISSING)
            except Exception:      # noqa: BLE001
                value = MISSING
            self.cells[name].append((value, site))

    # -- attributes ----------------------------------------------------------------------------------
    def on_setattr(self, obj, name, deleted):
        if self.hook_depth:
            return          # a __setattr__ the outer one calls: the statement is the outer one's
        f = sys._getframe(2)
        if f.f_code in self.code_set:
            site = ("deleted" if deleted else "site", f.f_code, f.f_lasti)
        else:
            site = ("outside", f.f_code.co_filename, f.f_lineno)
        self.keep.append(obj)
        self.asite.setdefault(id(obj), {})[name] = site

    def install(self, cls):
        rec = self
        set_attr, del_attr = cls.__setattr__, cls.__delattr__

        def __setattr__(obj, name, value):
            rec.on_setattr(obj, name, False)
            rec.hook_depth += 1
            try:
                set_attr(obj, name, value)
            finally:
                rec.hook_depth -= 1

        def __delattr__(obj, name):
            rec.on_setattr(obj, name, True)
            rec.hook_depth += 1
            try:
                del_attr(obj, name)
            finally:
                rec.hook_depth -= 1
        try:
            cls.__setattr__ = __setattr__
            cls.__delattr__ = __delattr__
        except (TypeError, AttributeError):
            pass

    def copied(self, memo):
        """deepcopy of the inputs: an attribute of a copy was bound where the original's was."""
        for key, value in memo.items():
            if key in self.asite and value is not None and not isinstance(value, list):
                self.asite[id(value)] = dict(self.asite[key])
                self.keep.append(value)


def snapshot(value):
    """What tells an in-place change of a local's object (lists, dicts, sets, objects' attributes).  Only the
    type and the instance dict are looked at (no isinstance(): an object of the cases may count its uses)."""
    try:
        t = type(value)
        if issubclass(t, (list, dict, set, bytearray)):
            return repr(value)
        if issubclass(t, type) or callable(value):
            return None
        d = object.__getattribute__(value, "__dict__")
        return repr(sorted((k, repr(v)) for k, v in d.items()))
    except Exception:      # noqa: BLE001
        return None


def walk_codes(code, out):
    out.append(code)
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            walk_codes(const, out)
    return out


def run_module(path, infos, static):
    """Compile and execute the module with every code object of it under INSTRUCTION, then run its CALLS."""
    name = "pyflow_" + path.stem
    source = path.read_text(encoding="utf-8")
    module_code = compile(source, str(path), "exec")
    codes = walk_codes(module_code, [])
    rec = Recorder(path, infos, static, module_code, codes)
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    sys.modules[name] = mod
    old = sys.gettrace()
    calls = 0
    mon = sys.monitoring
    mon.use_tool_id(MONITOR_TOOL, "check_py_flow_runtime")
    events = mon.events.RAISE | mon.events.RERAISE | mon.events.PY_THROW | mon.events.EXCEPTION_HANDLED
    for event in (mon.events.RAISE, mon.events.RERAISE, mon.events.PY_THROW):
        mon.register_callback(MONITOR_TOOL, event, rec.on_exception)
    mon.register_callback(MONITOR_TOOL, mon.events.EXCEPTION_HANDLED, rec.on_handled)
    mon.register_callback(MONITOR_TOOL, mon.events.INSTRUCTION, rec.on_instruction)
    for code in codes:
        mon.set_local_events(MONITOR_TOOL, code, mon.events.INSTRUCTION)
    build_class = builtins.__build_class__

    def recording_build_class(func, cname, *bases, **kw):
        cls = build_class(func, cname, *bases, **kw)
        if isinstance(cls, type) and getattr(func, "__code__", None) in rec.code_set:
            rec.cls_code[cls] = func.__code__
            rec.install(cls)
        return cls
    builtins.__build_class__ = recording_build_class
    try:
        sys.settrace(rec.global_trace)
        mon.set_events(MONITOR_TOOL, events)
        try:
            exec(module_code, mod.__dict__)
        finally:
            mon.set_events(MONITOR_TOOL, 0)
            sys.settrace(old)
        for entry in mod.CALLS:
            fn = getattr(mod, entry[0])
            memo = {}
            args = copy.deepcopy(entry[1], memo)
            kwargs = copy.deepcopy(entry[2], memo) if len(entry) > 2 else {}
            rec.copied(memo)
            calls += 1
            sys.settrace(rec.global_trace)
            mon.set_events(MONITOR_TOOL, events)
            try:
                if inspect.iscoroutinefunction(fn):
                    asyncio.run(fn(*args, **kwargs))
                else:
                    result = fn(*args, **kwargs)
                    if inspect.isgenerator(result):
                        for _ in zip(result, range(1000)):
                            pass
            except BaseException:
                pass
            finally:
                mon.set_events(MONITOR_TOOL, 0)
                sys.settrace(old)
    finally:
        builtins.__build_class__ = build_class
        for code in codes:
            mon.set_local_events(MONITOR_TOOL, code, 0)
        mon.free_tool_id(MONITOR_TOOL)
    if rec.pending:
        rec.resolve_pending()
    return rec, calls


# =============================================================================================
# judging
# =============================================================================================
class Result:
    def __init__(self, name):
        self.name = name
        self.defs = 0
        self.executed = set()
        self.not_run = []
        self.calls = 0
        self.transitions = 0
        self.same_line = Counter()       # cause -> judged A -> A
        self.unexplained = Counter()
        self.triples = 0
        self.covered = 0
        self.uncovered = []
        self.uses = 0
        self.ok = 0
        self.notok = []
        self.methods = Counter()         # (method, "OK" / "NOT OK") -> reads
        self.not_read = 0                # (use, line event) pairs whose LOAD did not run: no read happened
        self.compiler_loads = Counter()
        self.loads_run = 0
        self.loads_judged = 0
        self.loads_compiler = 0
        self.loads_unjudged = []
        self.dfg_edges = 0
        self.dfg_seen = 0
        self.dfg_uncovered = []
        self.ends = Counter()
        self.exceptional = 0


def judge(res, g, infos, rec, stem):
    seen = defaultdict(set)
    seen_dfg = defaultdict(set)
    executed = {}
    st = rec.static
    nodes = g.nodes

    def verdict(method, ok, item):
        res.uses += 1
        res.methods[(method, "OK" if ok else "NOT OK")] += 1
        if ok:
            res.ok += 1
        else:
            res.notok.append(item)

    judged_ins = set()
    for fr in rec.done:
        info = fr.info
        fname = f"{stem}:{info.qualname}"
        executed[info.id] = info
        labels = ["E"] + fr.lines
        flags = [False] + fr.exc_flags
        steps = list(zip(labels, labels[1:], flags[1:], [None] + fr.causes[1:]))
        if fr.end is not None:
            steps.append((labels[-1], fr.end[0], fr.end[1], None))
            res.ends[fr.end[0]] += 1
        for a, b, exc, cause in steps:
            if a == b:
                why = same_line(st, info, a, exc, cause, rec)
                if why is None:
                    res.unexplained[(fname, a, b, exc, f"same line, cause {cause[0] if cause else 'none'}")] += 1
                else:
                    res.same_line[why] += 1
                continue
            res.transitions += 1
            res.exceptional += exc
            seen[info.id].add((a, b, exc))
            if (a, b, exc) not in info.triples:
                res.unexplained[(fname, a, b, exc, "")] += 1
        # dfg, line level
        for index, (line, state) in enumerate(zip(fr.lines, fr.states)):
            ran = fr.ran[index] if index < len(fr.ran) else frozenset()
            raised = fr.raised[index] if index < len(fr.raised) else frozenset()
            for use, name, sources, param in info.uses_at.get(line, ()):
                reads = rec.read_instructions(use)
                if not any(r in ran for r in reads):
                    res.not_read += 1       # the read is in a part of the line that did not run: no read
                    continue
                judged_ins.update(r for r in reads if r in ran)
                last, bound, partial = state[name]
                for line_changed in partial or ():
                    if line_changed in sources:
                        seen_dfg[info.id].add((line_changed, use))     # an in-place change reaching the read
                after = fr.after[index] if index < len(fr.after) else {}
                shown = sorted(sources) + (["param"] if param else [])
                if any(r in raised for r in reads):
                    # the read raised NameError / UnboundLocalError: the graph must say it may be unbound
                    ok = bool(nodes[use].get("maybe_unbound")) or name in info.globals
                    if name in info.globals:
                        continue        # a global / free variable: the ref layer judges its LOAD_GLOBAL / DEREF
                    verdict("unbound claim", ok, (fname, line, name, "unbound (raised)", ["maybe_unbound=False"]))
                    continue
                same_line_name = line in info.case_lines or (line, name) in info.walrus
                bound_here = not bound or last == "unbound" or (
                    same_line_name and line in sources and ((line, name) in info.walrus or not (
                        (last == "param" and param) or (last != "param" and last in sources))))
                if bound_here:
                    # bound during this very line event (a := of the line, a capture, a one-line loop, a call that
                    # binds a global): the binding of the line reached the read when the line bound it
                    if after.get(name) == line:
                        verdict("in-function dfg (line)", line in sources, (fname, line, name, line, shown))
                        seen_dfg[info.id].add((line, use))
                        continue
                    if name in info.globals:
                        continue        # bound outside the function: the ref layer judges its LOAD_GLOBAL / DEREF
                    if bound and last != "unbound":
                        ok = (last == "param" and param) or (last != "param" and last in sources)
                        verdict("in-function dfg (line)", ok, (fname, line, name, last, shown))
                        if ok:
                            seen_dfg[info.id].add((last, use))
                        continue
                    verdict("in-function dfg (line)", False, (fname, line, name, "unbound, not raised", shown))
                    continue
                if partial is not None and partial in sources:
                    seen_dfg[info.id].add((partial, use))     # an in-place change reaching the read
                if name in info.globals and last == "param" and not param:
                    continue        # bound outside the function: the ref layer judges its LOAD_GLOBAL / LOAD_DEREF
                ok = (last == "param" and param) or (last != "param" and last in sources)
                verdict("in-function dfg (line)", ok, (fname, line, name, last, shown))
                if ok:
                    seen_dfg[info.id].add((last, use))
    # dfg, instruction level: comprehension variables, the ref layer, unbound globals / cells / attributes
    func_of = {}
    for info in infos.values():
        func_of[info.id] = info
    for kind, node, name, source, code, offset in rec.iobs:
        judged_ins.add((code, offset))
        where = f"{stem}:{code.co_qualname} line {nodes[node]['line']}"
        if kind == "local":
            # a local read on a line that also binds it (a one-line loop): the STORE_FAST that bound it last
            if source is not None and source[0] in ("unbound", "deleted"):
                continue        # the read raised: the line-level judging has it (unbound claim)
            if source is None:
                ok = any(nodes[s]["kind"] == "Var" for s in st.dfg_in.get(node, ()))
                verdict("in-function dfg (one-line binding, instruction)", ok,
                        (where, nodes[node]["line"], name, "param", ["dfg in-edges"]))
                if ok:
                    owner = owner_func(st, node, func_of)
                    if owner is not None:
                        seen_dfg[owner].add(("param", node))
                continue
            pos = rec.pos(source[1], source[2])
            write = st.node_at(pos, name, access=("write", "readwrite")) or                 st.node_at(pos, name, access=("write", "readwrite"), after=True)
            ok = write is not None and write in st.dfg_in.get(node, ())
            verdict("in-function dfg (one-line binding, instruction)", ok,
                    (where, nodes[node]["line"], name, f"store at {pos[0]}:{pos[1]}", ["dfg in-edges"]))
            if ok:
                owner = owner_func(st, node, func_of)
                if owner is not None:
                    seen_dfg[owner].add((nodes[write]["line"], node))
            continue
        if kind == "comp":
            if source is None or source[0] == "deleted":
                verdict("unbound claim", bool(nodes[node].get("maybe_unbound")),
                        (where, nodes[node]["line"], name, "unbound", ["maybe_unbound=False"]))
                continue
            pos = rec.pos(source[1], source[2])
            write = st.node_at(pos, name, access=("write",)) or st.node_at(pos, name, access=("write",), after=True)
            ok = write is not None and write in st.dfg_in.get(node, ())
            verdict("in-function dfg (comprehension, instruction)", ok,
                    (where, nodes[node]["line"], name, f"store at {pos[0]}:{pos[1]}", ["dfg in-edges"]))
            if ok:
                owner = owner_func(st, node, func_of)
                if owner is not None:
                    seen_dfg[owner].add((("comp", write), node))
            continue
        var = st.ref.get(node)
        writes = st.writes.get(var, ()) if var is not None else ()
        tag = source[0]
        if tag in ("unbound", "deleted"):
            stmt = st.stmt_of(node)
            ok = stmt is not None and any(e.get("exc") and e.get("implicit") for e in st.cfg_out.get(stmt, ()))
            verdict("unbound claim", ok, (where, nodes[node]["line"], name, tag, ["implicit exception edge"]))
            continue
        if tag == "site":
            pos = rec.pos(source[1], source[2])
            ok = any(contains(span, pos) for _, span in writes)
            detail = f"bound at {pos[0]}:{pos[1]}"
        elif tag in ("builtin", "import-system"):
            ok = not writes
            detail = tag
        elif tag == "param":
            ok = var is not None and nodes[var].get("role") == "param"
            detail = "cell parameter"
        elif tag == "class" and source[1] is not None and source[1][0] == "site":
            # the instance has no such attribute: the value is the class variable, bound in a class body
            pos = rec.pos(source[1][1], source[1][2])
            ok = any(contains(span, pos) for cv in st.classvars.get(name, ()) for _, span in st.writes.get(cv, ()))
            detail = f"class variable bound at {pos[0]}:{pos[1]}"
        else:
            ok = False
            detail = str(source[:2])
        verdict("ref layer (write sites)", ok,
                (where, nodes[node]["line"], name, detail,
                 sorted(f"{nodes[w]['line']}:{nodes[w]['col']}" for w, _ in writes)))
        if ok and tag in ("param", "site"):
            # a cell read in a nested code object (a generator expression): its function's dfg edge was taken
            owner = owner_func(st, node, func_of)
            if owner is not None:
                seen_dfg[owner].add(("param", node) if tag == "param" else (pos[0], node))
    res.compiler_loads.update(rec.compiler_loads)
    # closure: every name-reading instruction that ran was judged (by the line level or the instruction level),
    # except the loads of names no source Name reads (compiler-made: a class body's __name__, super()'s
    # __class__, a generator expression's .0)
    for code, offset in rec.executed:
        act = rec.acts.get(code, {}).get(offset)
        op = code.co_code[offset]
        opname = dis.opname[op]
        if opname not in NAME_LOADS and not (act and act[0] == "aload"):
            continue
        res.loads_run += 1
        if (code, offset) in judged_ins:
            res.loads_judged += 1
            continue
        argval = next((ins.argval for ins in dis.get_instructions(code) if ins.offset == offset), None)
        argnames = argval if isinstance(argval, tuple) else (argval,)
        following = code.co_code[offset + 2] if offset + 2 < len(code.co_code) else None
        if (act and act[0] in ("gload", "nload", "dload") and act[2] is None and act[1] in COMPILER_NAMES) or                 all(isinstance(n, str) and n.startswith(".") for n in argnames) or                 (opname == "LOAD_FAST" and argval in code.co_cellvars + code.co_freevars) or                 (opname == "LOAD_FAST" and following == dis.opmap["LOAD_SUPER_ATTR"]):
            # (LOAD_FAST of a cell = 3.13's LOAD_CLOSURE: the cell object for a closure, no read of the value; a
            # load with no Use at its position: super()'s implicit first argument)
            res.loads_compiler += 1
            continue
        line = rec.pos(code, offset)[0]
        res.loads_unjudged.append(f"{stem}:{code.co_qualname} line {line} {opname} {argval}")
    for key, info in infos.items():
        if info.id not in executed:
            res.not_run.append(f"{stem}:{info.qualname} (line {info.line})")
    for fid, info in executed.items():
        res.executed.add(info.id)
        res.triples += len(info.triples)
        hit = info.triples & seen[fid]
        res.covered += len(hit)
        for a, b, exc in sorted(info.triples - hit, key=str):
            res.uncovered.append(f"{stem}:{info.qualname}: {a}->{b}{' (exception)' if exc else ''}")
        # comprehension variables: a read whose instruction ran was reached by the comprehension's binding
        for src, use in info.comp_edges:
            info.dfg_edges.add((("comp", src), use))
        res.dfg_edges += len(info.dfg_edges)
        dhit = info.dfg_edges & seen_dfg[fid]
        res.dfg_seen += len(dhit)
        for src, use in sorted(info.dfg_edges - dhit, key=str):
            d = g.nodes[use]
            where = f"comprehension {g.nodes[src[1]]['line']}" if isinstance(src, tuple) else src
            res.dfg_uncovered.append(f"{stem}:{info.qualname}: {d['name']} defined at {where} -> read at line "
                                     f"{d['line']}")


def owner_func(st, node, func_of):
    cur = node
    while cur is not None:
        cur = st.parent.get(cur)
        if cur in func_of and cur is not None:
            return cur
    return None


LOOPISH = ("Loop",)


def same_line(st, info, label, exc, cause, rec):
    """Why the graph re-enters ``label`` from ``label`` (None: it does not)."""
    if cause is None:
        return None
    g = st.g
    _, code, offset = cause
    jump = rec.pos(code, offset)
    k = offset
    while jump[0] is None and k + 2 < len(code.co_code):
        k += 2                  # a handler starts with location-less instructions: the first one with a position
        jump = rec.pos(code, k)
    target = None
    if cause[0] == "jump":
        for ins in dis.get_instructions(code):
            if ins.offset == offset:
                target = rec.pos(code, ins.argval) if isinstance(ins.argval, int) else None
                break
    points = [p for p in (jump, target) if p is not None and p[0] == label]
    found = []
    for n, d in info_nodes(g, info, label):
        kind, typ = d["kind"], d.get("type")
        if kind == "Loop" or (kind == "Jump" and typ in ("await", "yield from")) or \
                (kind == "With" and d.get("is_async") and d.get("part") != "exit") or \
                (kind == "Ope" and typ == "Comprehension"):
            span = span_of(d)
            if any(contains(span, p) for p in points):
                found.append(((span[2] - span[0], span[3] - span[1] if span[2] == span[0] else 10 ** 6), n, d))
    found.sort(key=lambda t: t[0])
    if cause[0] == "handler" or exc:
        # an exception handled inside the label: a with's __exit__ (a cfg exception path inside the label), or the
        # cleanup a comprehension / await / yield from runs before the exception goes on (the construct is in the
        # graph and the statement has an exception edge out of it)
        if label in info.self_exc:
            return "exception handled inside the label (cfg)"
        if found:
            _, n, d = found[0]
            kind, typ = d["kind"], d.get("type")
            stmt = st.stmt_of(n)
            goes_on = stmt is not None and any(e.get("exc") for e in st.cfg_out.get(stmt, ()))
            if goes_on and ((kind == "Loop" and typ == "comprehension") or (kind == "Ope" and typ == "Comprehension")):
                return "comprehension cleanup, the exception goes on"
            if goes_on and kind == "Jump" and typ in ("await", "yield from"):
                return "await / yield from cleanup, the exception goes on"
        return None
    if not found:
        return None
    _, n, d = found[0]
    kind, typ = d["kind"], d.get("type")
    if code.co_code[offset] == JUMP_BACKWARD:
        if kind == "Loop" and typ in ("for", "while", "async for"):
            return "loop on one line (cfg loop_back)" if n in info.self_loops.get(label, ()) else None
        if (kind == "Loop" and typ == "comprehension") or (kind == "Ope" and typ == "Comprehension"):
            return "comprehension loop"
        return None
    # JUMP_BACKWARD_NO_INTERRUPT: the SEND loop of an await / yield from (explicit or the implicit await of
    # async with / async for)
    if (kind == "Jump" and typ in ("await", "yield from")) or (kind == "With" and d.get("is_async")) or \
            (kind == "Loop" and typ == "async for"):
        return "await / yield from (SEND loop)"
    return None


_NODES_CACHE = {}


def info_nodes(g, info, label):
    key = (id(g), info.id)
    table = _NODES_CACHE.get(key)
    if table is None:
        table = defaultdict(list)
        fspan = span_of(g.nodes[info.id])
        for n, d in g.nodes(data=True):
            if n != info.id and d.get("line") and d.get("col") and d.get("end_line") and                     contains(fspan, span_of(d)):
                table[d["line"]].append((n, d))
        _NODES_CACHE[key] = table
    return table.get(label, ())


def check_module(path):
    res = Result(path.stem)
    g = build_py_graph(path, root=path.parent)
    infos = build_infos(g)
    res.defs = len(infos)
    static = Static(g)
    static.line_reads = set().union(*(i.line_reads for i in infos.values()))
    rec, res.calls = run_module(path, infos, static)
    if rec.errors:
        print(f"[checker error] {path.name}: {rec.errors[:3]}")
        res.notok.append((path.name, 0, "<tracer>", "error", rec.errors[:1]))
    judge(res, g, infos, rec, path.stem)
    return res


def percent(a, b):
    return f"{100.0 * a / b:5.1f}%" if b else "  n/a"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", default=str(CASES), help="directory of case modules (default: py_flow_cases)")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--show", type=int, default=60)
    args = ap.parse_args(argv)
    cases = Path(args.cases)
    sys.path.insert(0, str(cases))
    files = sorted(p for p in cases.glob("*.py") if not p.name.startswith("_"))
    results = [check_module(path) for path in files]
    head = (f"{'module':<18}{'funcs':>6}{'run':>5}{'calls':>6}{'trans':>7}{'NOT':>5}{'triples':>8}{'cov%':>8}"
            f"{'uses':>6}{'NOT':>5}{'dfg':>6}{'cov%':>8}")
    print(head)
    print("-" * len(head))
    tot = Result("TOTAL")
    for r in results:
        print(f"{r.name:<18}{r.defs:>6}{len(r.executed):>5}{r.calls:>6}{r.transitions:>7}"
              f"{sum(r.unexplained.values()):>5}{r.triples:>8}{percent(r.covered, r.triples):>8}"
              f"{r.uses:>6}{len(r.notok):>5}{r.dfg_edges:>6}{percent(r.dfg_seen, r.dfg_edges):>8}")
        tot.defs += r.defs
        tot.calls += r.calls
        tot.transitions += r.transitions
        tot.same_line.update(r.same_line)
        tot.exceptional += r.exceptional
        tot.unexplained.update(r.unexplained)
        tot.triples += r.triples
        tot.covered += r.covered
        tot.uncovered.extend(r.uncovered)
        tot.uses += r.uses
        tot.ok += r.ok
        tot.notok.extend(r.notok)
        tot.methods.update(r.methods)
        tot.not_read += r.not_read
        tot.compiler_loads.update(r.compiler_loads)
        tot.loads_run += r.loads_run
        tot.loads_judged += r.loads_judged
        tot.loads_compiler += r.loads_compiler
        tot.loads_unjudged.extend(r.loads_unjudged)
        tot.dfg_edges += r.dfg_edges
        tot.dfg_seen += r.dfg_seen
        tot.dfg_uncovered.extend(r.dfg_uncovered)
        tot.not_run.extend(r.not_run)
        tot.ends.update(r.ends)
        tot.executed |= {f"{r.name}:{q}" for q in r.executed}
    print("-" * len(head))
    print(f"{'TOTAL':<18}{tot.defs:>6}{len(tot.executed):>5}{tot.calls:>6}{tot.transitions:>7}"
          f"{sum(tot.unexplained.values()):>5}{tot.triples:>8}{percent(tot.covered, tot.triples):>8}"
          f"{tot.uses:>6}{len(tot.notok):>5}{tot.dfg_edges:>6}{percent(tot.dfg_seen, tot.dfg_edges):>8}")
    print()
    print(f"functions (defs and lambdas, incl. nested / methods / generators / coroutines): {tot.defs}; executed and "
          f"checked: {len(tot.executed)}; never run: {len(tot.not_run)}")
    same = sum(tot.same_line.values())
    unexplained_same = sum(n for k, n in tot.unexplained.items() if k[4])
    print(f"calls: {tot.calls}; transitions A->B: {tot.transitions} (of which exceptional {tot.exceptional}); "
          f"explained {tot.transitions - (sum(tot.unexplained.values()) - unexplained_same)}/{tot.transitions}")
    print(f"same-line A->A judged: {same + unexplained_same}, explained {same}"
          + "".join(f"; {k}: {v}" for k, v in sorted(tot.same_line.items())))
    print(f"frame ends: return (X) {tot.ends['X']}, exception (R) {tot.ends['R']}")
    print(f"cfg transitions (label triples) covered: {tot.covered}/{tot.triples} = "
          f"{percent(tot.covered, tot.triples).strip()}")
    print(f"dfg reads judged: {tot.uses}, OK {tot.ok}, NOT OK {len(tot.notok)}; dfg edges covered: "
          f"{tot.dfg_seen}/{tot.dfg_edges} = {percent(tot.dfg_seen, tot.dfg_edges).strip()}")
    for method in ("in-function dfg (line)", "in-function dfg (comprehension, instruction)",
                   "in-function dfg (one-line binding, instruction)",
                   "ref layer (write sites)", "unbound claim"):
        print(f"  {method}: {tot.methods[(method, 'OK')] + tot.methods[(method, 'NOT OK')]} "
              f"(OK {tot.methods[(method, 'OK')]}, NOT OK {tot.methods[(method, 'NOT OK')]})")
    print(f"reading instructions that ran (LOAD_FAST* / LOAD_DEREF / LOAD_GLOBAL / LOAD_NAME / LOAD_FROM_DICT_* and "
          f"LOAD_ATTR of a self.x with a Var): {tot.loads_run}; judged {tot.loads_judged}; compiler-made (no "
          f"source Name: a class body's __name__, super()'s __class__, a generator expression's .0, a closure's "
          f"cell, super()'s implicit self) "
          f"{tot.loads_compiler}; not judged {len(tot.loads_unjudged)}")
    print(f"(line-level candidates that are no read -- a use of the line whose LOAD did not run in that line "
          f"event: {tot.not_read})")
    failed = False

    def show(title, items):
        nonlocal failed
        if not items:
            return
        failed = True
        print(f"\n{title} ({len(items)}):")
        for item in list(items)[:args.show]:
            print("  " + item)
        if len(items) > args.show:
            print(f"  ... {len(items) - args.show} more")
    show("functions never run", tot.not_run)
    show("(i) transitions NOT explained by the cfg",
         [f"{f}: {a}->{b}{' (exception)' if e else ''}{' ' + why if why else ''}  x{n}"
          for (f, a, b, e, why), n in sorted(tot.unexplained.items(), key=str)])
    show("(i) cfg transitions no run took", tot.uncovered)
    shown = Counter()
    for fname, line, name, last, sources in tot.notok:
        shown[(fname, line, name, str(last), tuple(map(str, sources)))] += 1
    show("(ii) dfg reads NOT OK", [f"{f}: line {line} reads {name}; last binding {last}; graph says "
                                   f"{list(src)}  x{n}" for (f, line, name, last, src), n in sorted(shown.items(),
                                                                                                 key=str)])
    show("(iii) dfg edges never observed", tot.dfg_uncovered)
    show("(ii) reading instructions that ran and were not judged", tot.loads_unjudged)
    print("\nFAILED" if failed else "\nOK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
