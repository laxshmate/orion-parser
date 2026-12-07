"""Check the cfg and dfg layers of the Python graph by running code (docs/specs/python-property-graph-spec.md §4.3, §12.7).

    python tools/conformance/check_py_flow_runtime.py [--cases DIR] [--verbose]

Every module of ``tests/conformance/py_flow_cases`` defines small, side-effect free functions and a module-level
``CALLS = [(function_name, args_tuple[, kwargs_dict]), ...]`` (several inputs per function so that different paths
run).  A call that raises is fine (the checker catches it); a generator function is consumed with ``list()``.
For each module the graph (``build_py_graph(path, root=path.parent)``) is built, the module imported, and every
call run under ``sys.settrace`` (only frames of that file).  Per frame (a generator frame is one frame across
its resumptions, keyed by the code object's ``co_qualname`` + ``co_firstlineno`` -> the graph's ``Func`` node;
lambdas, comprehension/genexpr code objects and class bodies are not checked) the checker records the sequence
of ``line`` events and, at each ``line`` event, the variables the statement just executed (re)bound.

(i) cfg -- a runtime transition "line A executed, next ``line`` event on line B" of one frame must be explained:
    some node that emits line A has a cfg path to a node that emits line B whose intermediate nodes emit no line
    event of their own.  A node emits the event of its own ``line``, except:
      * ``Entry`` / ``Exit`` (label ``E`` / ``X``; both are silent);
      * a ``With(part=exit)`` node (``__exit__``, also its cfg-only copies): CPython 3.13 attributes the
        ``__exit__`` call to the line of the ``with`` statement and emits a line event there, so it carries the
        label of its ``With(part=entry)`` node (the ast edge ``role=exit``) and is silent as an intermediate;
      * ``Stmt`` of type ``global`` / ``nonlocal`` (no bytecode, no event): silent.
    Intermediate nodes may be silent ones or nodes on line A (several nodes of a statement; ``else`` /
    ``finally`` marker nodes lie on the line of the first statement of their body, i.e. on line B, and need no
    rule).  The first event must be reachable from ``Entry`` this way.  At the end of a frame the last line A
    must reach ``Exit`` (``E``/``X`` labels above): after a return strictly (silent path only); after an
    exception leaving the frame strictly when the cfg models it, otherwise ("weak", counted apart, not a
    failure) when ``Exit`` is reachable by any path -- the builder adds exception edges only inside ``try`` /
    ``with`` / ``finally`` (``_Flow.place``), an implicit exception elsewhere has no edge by design.  A
    generator that is suspended at a ``yield`` or closed (``GeneratorExit``) is not checked at its end.
    Transitions from line A to line A (one-line loops, comprehensions, multi-line expressions) are counted
    apart and not judged (a line event carries no more than the line).
    Coverage = cfg edges between distinct labels (unique (label, label) pairs, over the functions that were
    executed; edges of ``global`` / ``nonlocal`` nodes left out, they never show at run time) whose pair was
    seen consecutively at run time / all of them.

(ii) dfg -- at the line event of line B, every checkable ``Use`` (access read / call / readwrite) of the
    function on line B reads variable v; the run-time "last assignment" of v (the line whose execution made
    ``f_locals[v]`` a different object, or newly bound; ``param`` when it was never rebound since the call;
    ``unbound`` after a ``del`` / the implicit ``del e`` of ``except ... as e``) must be the line of a dfg
    in-edge source of the use (``param`` = a ``Var`` source).  Skipped and counted: globals, closures (cell /
    free variables and parameters captured by an inner function), comprehension-internal names (``comp_iter``)
    and attributes; uses of a variable that is unbound at the event (a conditional read that need not happen);
    uses whose variable is also bound by a ``:=`` on the same line (the read sees the walrus binding made
    in the same line event).  Observation limit (documented, not a failure): a re-assignment that stores the
    *same object* (``x = x``, ``x += 0`` on an int that interns, ``lst += []``) is invisible in ``f_locals``.
    So if the last *visible* line is not a dfg source but a dfg source line was executed after it (and before B)
    the use is counted as "unobservable" (OK); the reasoning is exact because any executed write after the last
    visible change must have stored the same object.  The same holds for a ``case`` line whose own pattern is a
    dfg source of a read in its guard: the pattern binds in that line event, before the guard reads.

Exit code 1 if any (i) or (ii) check fails.  ``--verbose`` lists the uncovered cfg edges, the weak exits, the
unobservable uses and the node kinds seen in the cfgs.
"""
from __future__ import annotations

import argparse
import copy
import dis
import importlib.util
import inspect
import os
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

from orionparser.graph import model as M          # noqa: E402
from orionparser.graph.py_builder import build_py_graph   # noqa: E402

CASES = REPO / "tests" / "conformance" / "py_flow_cases"
RESUME = dis.opmap["RESUME"]       # at a yield, ``f_lasti`` of the ``return`` event is the RESUME after YIELD_VALUE
SKIP_ROLES = ("global", "cell", "free", "attr", "classvar")
SKIP_BINDINGS = ("cell", "free", "global-implicit", "global-explicit")


def norm(path):
    return os.path.normcase(os.path.abspath(path))


# =============================================================================================
# the static side: one function of the graph
# =============================================================================================
class FuncInfo:
    def __init__(self, g, func_id, owners):
        self.g = g
        self.id = func_id
        data = g.nodes[func_id]
        self.qualname = data["qualname"]
        self.line = data["line"]
        self.entry = self.exit = None
        for _, v, d in g.out_edges(func_id, data=True):
            if d["layer"] == M.AST and d["role"] == "entry":
                self.entry = v
            elif d["layer"] == M.AST and d["role"] == "exit":
                self.exit = v
        self.succ = defaultdict(list)
        self.edges = []
        self.nodes = set()
        self._cfg()
        self.label_cache = {}
        self.by_label = defaultdict(set)
        for n in self.nodes:
            self.by_label[self.label(n)].add(n)
        self.kinds = Counter(g.nodes[n]["kind"] for n in self.nodes)
        # with blocks (entry line .. end line) and except-clause lines: to tell an exception a with's
        # __exit__ swallowed (the cfg has no edge for it, spec §15.5) from one an except caught
        self.with_spans = [(g.nodes[n]["line"], g.nodes[n].get("end_line", g.nodes[n]["line"])) for n in self.nodes
                           if g.nodes[n]["kind"] == "With" and g.nodes[n].get("part") == "entry"
                           and not g.nodes[n].get("copy_of")]
        self.except_lines = {g.nodes[n]["line"] for n in self.nodes
                             if g.nodes[n]["kind"] == "Sel" and g.nodes[n].get("type") in ("except", "finally")}
        # lines of `case` clauses: their pattern binds the captures before the guard reads them
        self.case_lines = {g.nodes[n]["line"] for n in self.nodes
                           if g.nodes[n]["kind"] == "Sel" and g.nodes[n].get("type") == "case"}
        self.explain_cache = {}
        self.uses_at = defaultdict(list)       # line -> [(use id, name, source lines, has param source)]
        self.names_at = defaultdict(set)
        self.skipped = Counter()
        self._uses(owners.get(func_id, ()))

    # -- cfg ---------------------------------------------------------------------------------
    def _cfg(self):
        g = self.g
        seen = {self.entry}
        stack = [self.entry]
        while stack:
            u = stack.pop()
            for _, v, d in g.out_edges(u, data=True):
                if d["layer"] != M.CFG:
                    continue
                self.succ[u].append(v)
                self.edges.append((u, v, d.get("branch")))
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        self.nodes = seen

    def label(self, n):
        """What the node shows at run time: ``E`` / ``X`` / a line number."""
        if n in self.label_cache:
            return self.label_cache[n]
        g = self.g
        d = g.nodes[n]
        if n == self.entry:
            lab = "E"
        elif n == self.exit:
            lab = "X"
        elif d["kind"] == "With" and d.get("part") == "exit":
            original = d.get("copy_of", n)
            lab = d["line"]
            for u, _, e in g.in_edges(original, data=True):
                if e["layer"] == M.AST and e.get("role") == "exit":
                    lab = g.nodes[u]["line"]
        else:
            lab = d["line"]
        self.label_cache[n] = lab
        return lab

    def silent(self, n):
        d = self.g.nodes[n]
        if n in (self.entry, self.exit):
            return True
        if d["kind"] == "With" and d.get("part") == "exit":
            return True
        return d["kind"] == "Stmt" and d.get("type") in ("global", "nonlocal")

    def no_event(self, n):
        """``global`` / ``nonlocal``: a cfg node that never shows at run time (its edges cannot be covered)."""
        d = self.g.nodes[n]
        return d["kind"] == "Stmt" and d.get("type") in ("global", "nonlocal")

    def explained(self, a, b, strict=True):
        """A cfg path from a node labelled ``a`` to a node labelled ``b`` through silent nodes / nodes of ``a``.

        ``strict=False``: any path (used for the "weak" exception exit)."""
        key = (a, b, strict)
        if key in self.explain_cache:
            return self.explain_cache[key]
        starts = self.by_label.get(a, ())
        goal = self.by_label.get(b, set())
        seen = set(starts)
        queue = deque(starts)
        found = False
        while queue and not found:
            u = queue.popleft()
            for v in self.succ.get(u, ()):
                if v in goal:
                    found = True
                    break
                if v in seen:
                    continue
                if not strict or self.silent(v) or self.label(v) == a:
                    seen.add(v)
                    queue.append(v)
        self.explain_cache[key] = found
        return found

    def cfg_pairs(self):
        """Unique (label, label) pairs of the cfg edges between distinct labels."""
        return {(self.label(u), self.label(v)) for u, v, _ in self.edges
                if self.label(u) != self.label(v) and not self.no_event(u) and not self.no_event(v)}

    # -- dfg -----------------------------------------------------------------------------------
    def _uses(self, use_ids):
        g = self.g
        walrus_lines = set()      # (line, var) bound by := in this function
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
        for u, d, var in infos:
            if d["access"] not in ("read", "call", "readwrite"):
                continue
            vd = g.nodes[var]
            flags = vd.get("flags") or ""
            if vd.get("role") in SKIP_ROLES or vd.get("binding") in SKIP_BINDINGS or "comp_iter" in flags:
                self.skipped["global / closure / comprehension / attribute"] += 1
                continue
            if (d["line"], var) in walrus_lines:
                self.skipped["variable bound by := on the same line"] += 1
                continue
            lines = set()
            param = False
            for s, _, e in g.in_edges(u, data=True):
                if e["layer"] == M.DFG and e.get("var") == var:
                    if g.nodes[s]["kind"] == "Var":
                        param = True
                    else:
                        lines.add(g.nodes[s]["line"])
            self.uses_at[d["line"]].append((u, d["name"], lines, param))
            self.names_at[d["line"]].add(d["name"])


def build_infos(g):
    owners = defaultdict(list)
    for n, d in g.nodes(data=True):
        if d["kind"] == "Use":
            owners[n.rsplit("#", 1)[0]].append(n)
    infos = {}
    for n, d in g.nodes(data=True):
        if d["kind"] == "Func" and not d.get("is_lambda"):
            infos.setdefault((d["qualname"], d["line"]), []).append(FuncInfo(g, n, owners))
    return {k: v[0] for k, v in infos.items() if len(v) == 1}


# =============================================================================================
# the run-time side
# =============================================================================================
class Frame:
    __slots__ = ("info", "lines", "states", "prev", "last", "since", "end", "exc_type", "exc_pending", "started",
                 "exc_points")

    def __init__(self, info):
        self.info = info
        self.lines = []
        self.states = []
        self.prev = {}
        self.last = {}
        self.since = {}
        self.end = None
        self.exc_type = None
        self.exc_pending = False
        self.started = False
        self.exc_points = []          # (number of line events before it, line) of each exception raised here


class Recorder:
    def __init__(self, filename, infos):
        self.filename = norm(filename)
        self.infos = infos
        self.code_info = {}
        self.frames = {}
        self.done = []
        self.errors = []

    def info_of(self, code):
        if code not in self.code_info:
            info = None
            if norm(code.co_filename) == self.filename:
                info = self.infos.get((code.co_qualname, code.co_firstlineno))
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
                rec.last = {k: "param" for k in rec.prev}
                rec.since = {k: set() for k in rec.prev}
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
                rec.exc_pending = True
                rec.exc_type = arg[0]
                rec.exc_points.append((len(rec.lines), frame.f_lineno))
            elif event == "return":
                code = frame.f_code
                if code.co_flags & inspect.CO_GENERATOR and code.co_code[frame.f_lasti] == RESUME:
                    rec.end = "yield"
                elif rec.exc_pending:
                    rec.end = "closed" if rec.exc_type is GeneratorExit else "exception"
                else:
                    rec.end = "return"
                if rec.end != "yield":
                    self.frames.pop(frame, None)
        except BaseException as e:
            self.errors.append(repr(e))
        return self.local_trace

    @staticmethod
    def on_line(rec, frame):
        rec.exc_pending = False
        cur = dict(frame.f_locals)
        prev_line = rec.lines[-1] if rec.lines else None
        prev = rec.prev
        who = prev_line if prev_line is not None else "param"
        for k, v in cur.items():
            if k not in prev or prev[k] is not v:
                rec.last[k] = who
                rec.since[k] = set()
            elif prev_line is not None:
                rec.since[k].add(prev_line)
        for k in prev:
            if k not in cur:
                rec.last[k] = "unbound"
                rec.since[k] = set()
        rec.prev = cur
        line = frame.f_lineno
        rec.lines.append(line)
        rec.states.append({n: (rec.last.get(n), frozenset(rec.since.get(n, ())), n in cur)
                           for n in rec.info.names_at.get(line, ())})


def load_module(path):
    name = "pyflow_" + path.stem
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_calls(mod, path, infos):
    rec = Recorder(path, infos)
    old = sys.gettrace()
    calls = 0
    for entry in mod.CALLS:
        fn = getattr(mod, entry[0])
        args = copy.deepcopy(entry[1])
        kwargs = copy.deepcopy(entry[2]) if len(entry) > 2 else {}
        calls += 1
        sys.settrace(rec.global_trace)
        try:
            result = fn(*args, **kwargs)
            if inspect.isgenerator(result):
                for _ in zip(result, range(1000)):
                    pass
        except BaseException:
            pass
        finally:
            sys.settrace(old)
    # frames that never returned (a generator dropped in the middle is closed at once, but be safe)
    return rec, calls


# =============================================================================================
# judging
# =============================================================================================
class Result:
    def __init__(self, name):
        self.name = name
        self.defs = 0
        self.executed = set()
        self.calls = 0
        self.transitions = 0
        self.same_line = 0
        self.explained = 0
        self.unexplained = Counter()
        self.suppressed = Counter()       # (function, raising line, next line): an exception a with swallowed
        self.ends = Counter()
        self.weak = Counter()
        self.end_fail = Counter()
        self.uses = 0
        self.ok = 0
        self.unobservable = Counter()
        self.notok = []
        self.skipped = Counter()
        self.skipped_unbound = 0
        self.pairs_cfg = 0
        self.pairs_seen = 0
        self.uncovered = []
        self.kinds = Counter()


def judge(res, g, infos, rec, stem):
    seen_pairs = defaultdict(set)
    executed = {}
    for fr in rec.done:
        info = fr.info
        fname = f"{stem}:{info.qualname}"
        executed[info.id] = info
        lines = fr.lines
        if lines:
            labels = ["E"] + lines
        else:
            labels = ["E"]
        # transitions
        for a, b in zip(labels, labels[1:]):
            if a == b:
                res.same_line += 1
                continue
            res.transitions += 1
            seen_pairs[info.id].add((a, b))
            if info.explained(a, b):
                res.explained += 1
            else:
                res.unexplained[(fname, a, b)] += 1
        # an exception the frame survived without an except clause: swallowed by a with's __exit__
        with_lines = {start for start, _ in info.with_spans}
        for before, line in fr.exc_points:
            # the first event after the exception that is not a with's own line (its __exit__ runs there)
            after = next((x for x in lines[before:] if x not in with_lines), None)
            if after is None or after in info.except_lines:
                continue                      # the frame ended with it, or an except / finally took it
            if any(start <= line <= end and not (start < after <= end) for start, end in info.with_spans):
                res.suppressed[(fname, line, after)] += 1
        # the end of the frame
        end = fr.end
        if end in ("return", "exception"):
            last = labels[-1]
            seen_pairs[info.id].add((last, "X"))
            res.ends[end] += 1
            if info.explained(last, "X"):
                pass
            elif end == "exception" and info.explained(last, "X", strict=False):
                res.weak[(fname, last)] += 1
            else:
                res.end_fail[(fname, end, last)] += 1
        # dfg
        for line, state in zip(lines, fr.states):
            for use, name, sources, param in info.uses_at.get(line, ()):
                last, since, bound = state[name]
                if not bound or last == "unbound":
                    res.skipped_unbound += 1
                    continue
                res.uses += 1
                if (last == "param" and param) or (last != "param" and last in sources):
                    res.ok += 1
                elif since & sources:
                    res.ok += 1
                    res.unobservable[(fname, line, name)] += 1
                elif line in sources and line in info.case_lines:
                    # a case pattern re-binds the capture in this very line event, before its guard reads it;
                    # the same object stored again (`case int(n)` twice) is invisible in f_locals
                    res.ok += 1
                    res.unobservable[(fname, line, name)] += 1
                else:
                    shown = sorted(sources) + (["param"] if param else [])
                    res.notok.append((fname, line, name, last, shown))
    # coverage
    for fid, info in executed.items():
        res.executed.add(info.qualname)
        pairs = info.cfg_pairs()
        res.pairs_cfg += len(pairs)
        hit = pairs & seen_pairs[fid]
        res.pairs_seen += len(hit)
        for pr in sorted(pairs - hit, key=str):
            res.uncovered.append(f"{stem}:{info.qualname}: {pr[0]}->{pr[1]}")
        res.kinds.update(info.kinds)
        for k, v in info.skipped.items():
            res.skipped[k] += v


def check_module(path, verbose):
    res = Result(path.stem)
    g = build_py_graph(path, root=path.parent)
    infos = build_infos(g)
    res.defs = sum(1 for _, d in g.nodes(data=True) if d["kind"] == "Func" and not d.get("is_lambda"))
    mod = load_module(path)
    rec, res.calls = run_calls(mod, path, infos)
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
    args = ap.parse_args(argv)
    files = sorted(p for p in Path(args.cases).glob("*.py") if not p.name.startswith("_"))
    results = []
    for path in files:
        results.append(check_module(path, args.verbose))

    head = (f"{'module':<16}{'defs':>5}{'run':>5}{'calls':>6}{'trans':>7}{'expl':>6}{'NOT':>5}{'cov%':>8}"
            f"{'uses':>6}{'ok':>6}{'unobs':>6}{'NOT':>5}")
    print(head)
    print("-" * len(head))
    tot = Result("TOTAL")
    for r in results:
        print(f"{r.name:<16}{r.defs:>5}{len(r.executed):>5}{r.calls:>6}{r.transitions:>7}{r.explained:>6}"
              f"{sum(r.unexplained.values()):>5}{percent(r.pairs_seen, r.pairs_cfg):>8}"
              f"{r.uses:>6}{r.ok:>6}{sum(r.unobservable.values()):>6}{len(r.notok):>5}")
        tot.defs += r.defs
        tot.calls += r.calls
        tot.transitions += r.transitions
        tot.same_line += r.same_line
        tot.explained += r.explained
        tot.unexplained.update(r.unexplained)
        tot.suppressed.update(r.suppressed)
        tot.ends.update(r.ends)
        tot.weak.update(r.weak)
        tot.end_fail.update(r.end_fail)
        tot.uses += r.uses
        tot.ok += r.ok
        tot.unobservable.update(r.unobservable)
        tot.notok.extend(r.notok)
        tot.skipped.update(r.skipped)
        tot.skipped_unbound += r.skipped_unbound
        tot.pairs_cfg += r.pairs_cfg
        tot.pairs_seen += r.pairs_seen
        tot.uncovered.extend(r.uncovered)
        tot.kinds.update(r.kinds)
        tot.executed |= {f"{r.name}:{q}" for q in r.executed}
    print("-" * len(head))
    print(f"{'TOTAL':<16}{tot.defs:>5}{len(tot.executed):>5}{tot.calls:>6}{tot.transitions:>7}{tot.explained:>6}"
          f"{sum(tot.unexplained.values()):>5}{percent(tot.pairs_seen, tot.pairs_cfg):>8}"
          f"{tot.uses:>6}{tot.ok:>6}{sum(tot.unobservable.values()):>6}{len(tot.notok):>5}")
    print()
    print(f"functions defined (non-lambda, incl. nested/methods): {tot.defs}; executed and checked: {len(tot.executed)}")
    print(f"calls: {tot.calls}; transitions judged: {tot.transitions} (same-line A->A not judged: {tot.same_line})")
    print(f"frame ends: return {tot.ends['return']}, exception {tot.ends['exception']} "
          f"(of which only weakly reachable to Exit: {sum(tot.weak.values())})")
    print(f"cfg coverage (unique label pairs): {tot.pairs_seen}/{tot.pairs_cfg} = {percent(tot.pairs_seen, tot.pairs_cfg).strip()}")
    print(f"exceptions swallowed by a with's __exit__ (classified: no cfg edge for them, spec §15.5): "
          f"{sum(tot.suppressed.values())}"
          + "".join(f"\n  {f}: line {a} raised, went on at line {b}  x{n}" for (f, a, b), n in sorted(tot.suppressed.items())))
    print(f"dfg uses checked: {tot.uses}, OK {tot.ok} (of which unobservable re-binding {sum(tot.unobservable.values())}), "
          f"NOT OK {len(tot.notok)}")
    print("dfg uses skipped: " + "; ".join(f"{k}: {v}" for k, v in sorted(tot.skipped.items()))
          + f"; unbound at the event (conditional read): {tot.skipped_unbound}")

    failed = False
    if tot.unexplained:
        failed = True
        print(f"\n(i) cfg transitions NOT explained ({len(tot.unexplained)} distinct, {sum(tot.unexplained.values())} runs):")
        for (fname, a, b), n in sorted(tot.unexplained.items(), key=str):
            print(f"  {fname}: {a}->{b}  x{n}")
    if tot.end_fail:
        failed = True
        print(f"\n(i) frame ends with no path to Exit ({len(tot.end_fail)}):")
        for (fname, end, last), n in sorted(tot.end_fail.items(), key=str):
            print(f"  {fname}: {end} after line {last}  x{n}")
    if tot.notok:
        failed = True
        print(f"\n(ii) dfg uses NOT OK ({len(tot.notok)}):")
        shown = Counter()
        for fname, line, name, last, sources in tot.notok:
            shown[(fname, line, name, last, tuple(map(str, sources)))] += 1
        for (fname, line, name, last, sources), n in sorted(shown.items(), key=str):
            print(f"  {fname}: line {line} reads {name}; run time last assignment = {last}; dfg sources = {list(sources)}  x{n}")
    if args.verbose:
        print("\nweak exception exits (no modelled edge to Exit):")
        for (fname, last), n in sorted(tot.weak.items(), key=str):
            print(f"  {fname}: after line {last}  x{n}")
        print("\nunobservable re-bindings (same object stored again):")
        for (fname, line, name), n in sorted(tot.unobservable.items(), key=str):
            print(f"  {fname}: line {line} reads {name}  x{n}")
        print(f"\nuncovered cfg edges ({len(tot.uncovered)}):")
        for s in tot.uncovered:
            print("  " + s)
        print("\ncfg node kinds seen: " + ", ".join(f"{k} {v}" for k, v in sorted(tot.kinds.items())))
    print("\nFAILED" if failed else "\nOK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
