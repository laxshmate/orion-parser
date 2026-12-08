"""Break the Python parser / graph on purpose and check that some check notices (python spec §15.4).

    python tools/conformance/check_py_mutations.py [--mutation NAME …] [--check NAME …] [--all] [--list]

Same mechanism as check_c_mutations.py: each mutation is an in-memory patch (``apply``), activated in every
process of a check through py_mutation_hook/sitecustomize.py and the ORION_PY_MUTATION variable; no source
file is touched.  The patched functions are wrapped with a counter, so a check "detects" a mutation only
when it exits non-zero AND the patched code ran in it (a hook that cannot apply a mutation is an ERROR,
never a detection).  Every check is first run without a mutation (all must pass).

By default the checks of a mutation run in the order of CHECKS (fastest first) and stop at the first one
that detects it; ``--all`` runs every check for every mutation (the full table).  Exit code 1 if the
unmutated run fails a check or a mutation goes undetected by every check.

The mutations: the independent audit's table (parser: 12 tree breaks + 3 tokenizer breaks; graph: 16) and
the fixes after it (semantic checks off, dynamic namespace ignored, exception edges after the binding,
super() from the static bases only, error recovery off, ctx always Load, the with exit shared again).
"""
from __future__ import annotations

import argparse
import bisect
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PY = sys.executable

# every check runs in one process (the PC is short of memory; and multiprocessing workers would hide the
# counter of the patched code) on a small fixed corpus: tests/conformance/py_mutation_corpus.txt + the
# conformance cases (check_py_graph.corpus_files("mutation"))
CHECKS = {
    "runtime": [PY, str(HERE / "check_py_calls_runtime.py")],
    "graph": [PY, str(HERE / "check_py_graph.py"), "--corpus", "mutation", "--jobs", "1", "--show", "2"],
    "ast": [PY, str(HERE / "check_py_ast.py"), "--corpus", "mutation", "--jobs", "1", "--show", "2"],
    "tokens": [PY, str(HERE / "check_py_tokens.py"), "--corpus", "mutation", "--jobs", "1"],
    "rejections": [PY, str(HERE / "check_py_rejections.py"), "--jobs", "1", "--mutants", "200", "--show", "1"],
    "flow": [PY, str(HERE / "check_py_flow_runtime.py")],
    "project": [PY, str(HERE / "check_py_project.py")],
    "pytest_lang": [PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/languages/python"],
    "pytest_graph": [PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/graph_py"],
}
TREE = ["ast", "graph", "pytest_lang"]
GRAPH = ["runtime", "graph", "flow", "project", "pytest_graph"]
# the checks that can see each mutation, in the order they run (the first that detects it ends the row;
# --full runs all of CHECKS for every mutation)
RELEVANT = {
    **{name: TREE for name in ("sub_rassoc", "not_prec", "cmp_nest", "drop_elif", "comp_drop2", "deco_rev",
                               "slice_step", "star_param", "fstr_expr", "line_plus1", "pos_line_plus1",
                               "pos_bytes", "ctx_all_load")},
    **{name: ["tokens", "ast", "pytest_lang"] for name in ("tok_bytes", "tok_drop_comment", "tok_dedent_pos")},
    **{name: GRAPH for name in ("free_local", "class_visible", "comp_iter_inner", "ignore_global", "drop_call",
                                "dup_call", "elif_uncounted", "self_direct", "rebound_direct", "drop_import",
                                "store_load", "all_unknown", "no_cfg", "no_dfg", "direct_wrong_target",
                                "complexity_one", "dynamic_ignored", "super_static", "exc_after_binding",
                                "with_exit_shared")},
    "semantic_off": ["rejections", "pytest_lang"],
    "recovery_off": ["pytest_lang", "pytest_graph"],
}

MUTATIONS = {
    # the audit's parser breaks (tree)
    "sub_rassoc": "a - b - c parsed right-associative",
    "not_prec": "not binds tighter than a comparison",
    "cmp_nest": "a chained comparison is nested",
    "drop_elif": "an elif branch is dropped",
    "comp_drop2": "the second for of a comprehension is dropped",
    "deco_rev": "decorators in reverse order",
    "slice_step": "the step of a slice is dropped",
    "star_param": "*args loses its star",
    "fstr_expr": "f-string expressions become literal text",
    "line_plus1": "every _line is one too far",
    "pos_line_plus1": "every position is one line too far",
    "pos_bytes": "columns counted in UTF-8 bytes",
    # the audit's tokenizer breaks
    "tok_bytes": "token columns in UTF-8 bytes",
    "tok_drop_comment": "comments are not tokens",
    "tok_dedent_pos": "DEDENT one column to the right",
    # the audit's graph breaks
    "free_local": "free variables become locals",
    "class_visible": "class-body names visible in methods",
    "comp_iter_inner": "the first iterable evaluated inside the comprehension",
    "ignore_global": "global declarations ignored",
    "drop_call": "a Call node is dropped",
    "dup_call": "a Call node is reachable twice",
    "elif_uncounted": "elif is not a Sel",
    "self_direct": "self.m() calls are direct",
    "rebound_direct": "a call to a rebound name is direct",
    "drop_import": "an Import node is dropped",
    "store_load": "writes recorded as reads",
    "all_unknown": "every call unknown, no call edges",
    "no_cfg": "no cfg edges",
    "no_dfg": "no dfg edges",
    "direct_wrong_target": "a direct edge points at another def",
    "complexity_one": "every complexity is 1",
    # the fixes after the audit
    "semantic_off": "the later-stage (symtable / compiler) checks do nothing (L3)",
    "dynamic_ignored": "run-time namespace rewrites are not seen (H2)",
    "exc_after_binding": "exception edges carry the state after the statement's binding (M8)",
    "super_static": "super() candidates from the static bases only (M9)",
    "recovery_off": "no error recovery: a broken text gives no tree (M5)",
    "ctx_all_load": "ctx is always Load (L6)",
    "with_exit_shared": "one __exit__ node for every way out of a with (L15)",
}


# =============================================================================================
# the patches
# =============================================================================================
def _walk(node, fn):
    stack = [node]
    out = []
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            out.append(item)
            stack.extend(item.values())
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    for item in reversed(out):        # children before parents
        fn(item)


def _tree(make):
    from orionparser.languages.python import parser

    original = parser.PythonParser.parse_detailed

    def parse_detailed(self, source):
        out = original(self, source)
        if out.tree is not None:
            _walk(out.tree, make(out))
        return out
    parser.PythonParser.parse_detailed = parse_detailed


def _starts(text):
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def _tree_mutation(name):
    def sub_rassoc(out):
        def fn(d):
            left = d.get("left")
            if d.get("type") == "BinOp" and d.get("op") == "-" and isinstance(left, dict) and \
                    left.get("type") == "BinOp" and left.get("op") == "-" and not left.get("_paren"):
                a, b, c = left["left"], left["right"], d["right"]
                inner = {"type": "BinOp", "left": b, "op": "-", "right": c, "_line": b.get("_line")}
                out.positions[id(inner)] = (out.positions.get(id(b), (0, 0))[0], out.positions.get(id(c), (0, 0))[1])
                out.alive.append(inner)
                d["left"], d["right"] = a, inner
        return fn

    def not_prec(out):
        def fn(d):
            operand = d.get("operand")
            if d.get("type") == "UnaryOp" and d.get("op") == "not" and isinstance(operand, dict) and \
                    operand.get("type") == "Compare" and not operand.get("_paren"):
                new_left = {"type": "UnaryOp", "op": "not", "operand": operand["left"], "_line": d.get("_line")}
                out.alive.append(new_left)
                out.positions[id(new_left)] = out.positions.get(id(d), (0, 0))
                d.clear()
                d.update({"type": "Compare", "left": new_left, "op": operand["op"], "right": operand["right"],
                          "_line": new_left["_line"]})
        return fn

    def cmp_nest(out):
        def fn(d):
            if d.get("type") == "Compare" and isinstance(d.get("left"), dict) and d["left"].get("type") == "Compare":
                d["left"]["_paren"] = True
        return fn

    def drop_elif(out):
        def fn(d):
            orelse = d.get("orelse") or []
            if d.get("type") == "If" and len(orelse) == 1 and isinstance(orelse[0], dict) and \
                    orelse[0].get("type") == "If":
                span = out.positions.get(id(orelse[0]))
                if span and out.text.startswith("elif", span[0]):
                    d["orelse"] = []
        return fn

    def comp_drop2(out):
        def fn(d):
            gens = d.get("generators")
            if isinstance(gens, list) and len(gens) > 1:
                d["generators"] = gens[:1]
        return fn

    def deco_rev(out):
        def fn(d):
            decorators = d.get("decorators")
            if isinstance(decorators, list) and len(decorators) > 1:
                decorators.reverse()
        return fn

    def slice_step(out):
        def fn(d):
            if d.get("type") == "Slice" and d.get("step") is not None:
                d["step"] = None
        return fn

    def star_param(out):
        def fn(d):
            for param in d.get("params") or ():
                if isinstance(param, dict) and isinstance(param.get("name"), str) and param["name"].startswith("*") \
                        and not param["name"].startswith("**") and param["name"] != "*":
                    param["name"] = param["name"][1:]
        return fn

    def fstr_expr(out):
        def fn(d):
            if d.get("type") == "Str" and isinstance(d.get("parts"), list):
                d["parts"] = [p if isinstance(p, str) else "{expr}" for p in d["parts"]]
        return fn

    def line_plus1(out):
        def fn(d):
            if isinstance(d.get("_line"), int):
                d["_line"] += 1
        return fn

    def pos_line_plus1(out):
        starts = _starts(out.text)

        def shift(offset):
            line = bisect.bisect_right(starts, offset) - 1
            if line + 1 < len(starts):
                return min(starts[line + 1] + offset - starts[line], len(out.text))
            return offset
        for key, (s, e) in list(out.positions.items()):
            out.positions[key] = (shift(s), max(shift(s), shift(e)))
        return lambda d: None

    def pos_bytes(out):
        starts = _starts(out.text)

        def conv(offset):
            line = bisect.bisect_right(starts, offset) - 1
            return starts[line] + len(out.text[starts[line]:offset].encode("utf-8"))
        for key, (s, e) in list(out.positions.items()):
            out.positions[key] = (conv(s), conv(e))
        for key, (s, e) in list(out.extra.items()):
            out.extra[key] = (conv(s), conv(e))
        return lambda d: None

    def ctx_all_load(out):
        def fn(d):
            if "ctx" in d:
                d["ctx"] = "Load"
        return fn

    return locals()[name]


def _tokens(change):
    from orionparser.languages.python import lexer, parser, tokenizer

    original = tokenizer.generate

    def generate(text, errors=None):
        tokens = list(original(text, errors) if errors is not None else original(text))
        return change(text, tokens)
    tokenizer.generate = generate
    parser.generate = generate
    if hasattr(lexer, "generate"):
        lexer.generate = generate


def _tok_bytes(text, tokens):
    lines = text.split("\n")
    for tok in tokens:
        (l1, c1), (l2, c2) = tok.start, tok.end
        b1 = len(lines[l1 - 1][:c1].encode()) if 0 < l1 <= len(lines) else c1
        b2 = len(lines[l2 - 1][:c2].encode()) if 0 < l2 <= len(lines) else c2
        tok.start, tok.end = (l1, b1), (l2, b2)
    return tokens


def _patch(cls, name, wrap):
    setattr(cls, name, wrap(getattr(cls, name)))


def _after_graph(change):
    from orionparser.graph import py_builder as pb

    def wrap(original):
        def graph(self):
            g = original(self)
            change(g)
            return g
        return graph
    _patch(pb._Builder, "graph", wrap)


def _first(g, predicate):
    return next((n for n, d in g.nodes(data=True) if predicate(d)), None)


def apply(name):
    from orionparser.graph import model as M
    from orionparser.graph import py_builder as pb

    if name in ("sub_rassoc", "not_prec", "cmp_nest", "drop_elif", "comp_drop2", "deco_rev", "slice_step",
                "star_param", "fstr_expr", "line_plus1", "pos_line_plus1", "pos_bytes", "ctx_all_load"):
        _tree(_tree_mutation(name))
    elif name == "tok_bytes":
        _tokens(_tok_bytes)
    elif name == "tok_drop_comment":
        _tokens(lambda text, tokens: [t for t in tokens if t.type != "COMMENT"])
    elif name == "tok_dedent_pos":
        def dedent(text, tokens):
            for tok in tokens:
                if tok.type == "DEDENT":
                    tok.start = (tok.start[0], tok.start[1] + 1)
            return tokens
        _tokens(dedent)
    elif name == "free_local":
        def wrap(original):
            def analyze_name(self, ste, scopes, name_, flags, bound, local, free, glob, class_entry=None):
                original(self, ste, scopes, name_, flags, bound, local, free, glob, class_entry)
                if scopes.get(name_) == pb.FREE and not flags & pb.DEF_NONLOCAL:
                    scopes[name_] = pb.LOCAL
                    free.discard(name_)
            return analyze_name
        _patch(pb._Symtable, "analyze_name", wrap)
    elif name == "class_visible":
        def wrap(original):
            def analyze_block(self, ste, bound, free, glob, class_entry):
                if ste.kind == "class":
                    for child in ste.children:
                        child._mut_class_names = {n for n, f in ste.symbols.items() if f & pb.DEF_BOUND}
                extra = getattr(ste, "_mut_class_names", None)
                if extra and bound is not None:
                    bound = set(bound) | extra
                return original(self, ste, bound, free, glob, class_entry)
            return analyze_block
        _patch(pb._Symtable, "analyze_block", wrap)
    elif name == "comp_iter_inner":
        # the audit's version: the outermost iterable evaluated inside the comprehension's table
        def comprehension(self, e):
            kind = e["type"]
            generators = e["generators"]
            outermost = generators[0]
            table = self.enter("function", pb.COMP_TYPES[kind], e, comp=pb.COMP_TYPES[kind])
            self.add_def(".0", pb.DEF_PARAM, e)
            self.expr(outermost["iter"])
            table.comp_iter_target = True
            self.expr(outermost["target"], "store")
            table.comp_iter_target = False
            for cond in outermost.get("ifs") or ():
                self.expr(cond)
            for gen in generators[1:]:
                table.comp_iter_target = True
                self.expr(gen["target"], "store")
                table.comp_iter_target = False
                table.comp_iter_expr += 1
                self.expr(gen["iter"])
                table.comp_iter_expr -= 1
                for cond in gen.get("ifs") or ():
                    self.expr(cond)
            if kind == "DictComp":
                self.expr(e["value"])
                self.expr(e["key"])
            else:
                self.expr(e["elt"])
            table.generator = kind == "GeneratorExp"
            self.exit()
        pb._Symtable.comprehension = comprehension
    elif name == "ignore_global":
        def wrap(original):
            def add_def(self, name_, flag, src, table=None):
                if flag & pb.DEF_GLOBAL and isinstance(src, dict) and src.get("type") == "Global":
                    return None
                return original(self, name_, flag, src, table)
            return add_def
        _patch(pb._Symtable, "add_def", wrap)
    elif name == "drop_call":
        _after_graph(lambda g: g.remove_node(n) if (n := _first(g, lambda d: d["kind"] == "Call"
                                                                     and not d.get("copy_of"))) is not None else None)
    elif name == "dup_call":
        def dup(g):
            n = _first(g, lambda d: d["kind"] == "Call" and not d.get("copy_of"))
            if n is None:
                return
            g.add_node(str(n) + "#dup", **dict(g.nodes[n]))
            for u, _, data in list(g.in_edges(n, data=True)):
                if data["layer"] == M.AST:
                    g.add_edge(u, str(n) + "#dup", **data)
                    break
        _after_graph(dup)
    elif name == "elif_uncounted":
        def elif_(g):
            for _, d in g.nodes(data=True):
                if d["kind"] == "Sel" and d.get("is_elif"):
                    d["kind"] = "Block"
        _after_graph(elif_)
    elif name == "self_direct":
        def self_direct(g):
            for _, _, _, d in g.edges(keys=True, data=True):
                if d["layer"] == M.CALL_LAYER and d.get("via") in ("self", "cls"):
                    d["certainty"] = M.CERTAIN
        _after_graph(self_direct)
    elif name == "rebound_direct":
        def rebound(g):
            for n, d in g.nodes(data=True):
                if d["kind"] == "Call" and d.get("reason") == pb.P.REASON_REBOUND:
                    d["resolved"] = "direct"
                    edges = [(u, v, k) for u, v, k, e in g.out_edges(n, keys=True, data=True)
                             if e["layer"] == M.CALL_LAYER]
                    for index, (u, v, k) in enumerate(edges):
                        if index == len(edges) - 1:
                            g.edges[u, v, k]["certainty"] = M.CERTAIN
                        else:
                            g.remove_edge(u, v, k)
        _after_graph(rebound)
    elif name == "drop_import":
        _after_graph(lambda g: g.remove_node(n) if (n := _first(g, lambda d: d["kind"] == "Import")) is not None
                     else None)
    elif name == "store_load":
        def store_load(g):
            for _, d in g.nodes(data=True):
                if d["kind"] == "Use" and d.get("access") == "write":
                    d["access"] = "read"
            for _, _, _, e in g.edges(keys=True, data=True):
                if e["layer"] == M.REF and e.get("access") == "write":
                    e["access"] = "read"
        _after_graph(store_load)
    elif name == "all_unknown":
        def unknown(g):
            for _, d in g.nodes(data=True):
                if d["kind"] == "Call":
                    d["resolved"] = "unknown"
            for u, v, k in [(u, v, k) for u, v, k, e in g.edges(keys=True, data=True) if e["layer"] == M.CALL_LAYER]:
                g.remove_edge(u, v, k)
        _after_graph(unknown)
    elif name in ("no_cfg", "no_dfg"):
        layer = M.CFG if name == "no_cfg" else M.DFG
        _after_graph(lambda g: g.remove_edges_from([(u, v, k) for u, v, k, e in g.edges(keys=True, data=True)
                                                    if e["layer"] == layer]))
    elif name == "direct_wrong_target":
        def wrong(g):
            funcs = [n for n, d in g.nodes(data=True) if d["kind"] == "Func" and not d.get("is_lambda")]
            for u, v, k, e in list(g.edges(keys=True, data=True)):
                if e["layer"] == M.CALL_LAYER and e["certainty"] == M.CERTAIN and g.nodes[v]["kind"] == "Func":
                    others = [f for f in funcs if f != v]
                    if others:
                        g.remove_edge(u, v, k)
                        g.add_edge(u, others[0], **e)
        _after_graph(wrong)
    elif name == "complexity_one":
        def one(g):
            for _, d in g.nodes(data=True):
                if d["kind"] == "Func":
                    d["complexity"] = 1
        _after_graph(one)
    elif name == "semantic_off":
        from orionparser.languages.python import semantic
        semantic.check = lambda tree, positions, text: []
    elif name == "dynamic_ignored":
        from orionparser.graph import py_dynamic
        py_dynamic.scan = lambda tree, module=None, is_package=False: {"reasons": [], "names": {}, "all": None}
    elif name == "exc_after_binding":
        def wrap(original):
            def dataflow(self):
                self.exc_preds.clear()            # every edge carries the state after its source
                return original(self)
            return dataflow
        flow = next(cls for cls in vars(pb).values() if isinstance(cls, type) and hasattr(cls, "dataflow")
                    and hasattr(cls, "raise_to"))
        _patch(flow, "dataflow", wrap)
    elif name == "super_static":
        def super_targets(self, type_node, attr):
            targets, complete = [], True
            for base in self.class_bases.get(type_node, ()):
                if base is None:
                    complete = False
                    continue
                funcs, sub_complete, _ = self.mro_lookup(base, attr)
                targets.extend(funcs)
                complete = complete and sub_complete
            return list(dict.fromkeys(targets)), complete
        pb._Builder.super_targets = super_targets
    elif name == "recovery_off":
        from orionparser.languages.python import parser
        parser._recover = lambda parser_, first: first
    elif name == "with_exit_shared":
        def copy_node(self, node, label):
            if self.nodes[node].get("kind") == "With" and self.nodes[node].get("part") == "exit":
                return node                       # no copy: the one exit node again
            return original_copy(self, node, label)
        original_copy = pb._Builder.copy_node
        pb._Builder.copy_node = copy_node
    else:
        raise SystemExit(f"unknown mutation {name}")


# =============================================================================================
# the harness
# =============================================================================================
def run(check, mutation):
    """(exit code, seconds, last line, times the patched code ran or None, the hook failed)."""
    import tempfile
    env = dict(os.environ, PYTHONUTF8="1", ORION_NO_TABLE_CACHE="1")
    env.pop("ORION_PY_MUTATION", None)
    log = None
    if mutation:
        handle, log = tempfile.mkstemp(suffix=".pymutation.log")
        os.close(handle)
        env["ORION_PY_MUTATION"] = mutation
        env["ORION_PY_MUTATION_LOG"] = log
        env["PYTHONPATH"] = os.pathsep.join([str(HERE / "py_mutation_hook")]
                                            + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        env["ORION_CHECK_CACHE"] = tempfile.mkdtemp(prefix="pymut-cache-")      # no graph cache across runs
    started = time.time()
    done = subprocess.run(CHECKS[check], cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace")
    tail = [line for line in done.stdout.splitlines() if line.strip()][-1:] or [""]
    applied, failed = None, False
    if log is not None:
        lines = Path(log).read_text(encoding="utf-8").split()
        os.unlink(log)
        failed = "UNKNOWN" in lines or "HOOK-ERROR" in lines
        applied = sum(int(x) for x in lines if x.isdigit())
    return done.returncode, round(time.time() - started), tail[0][:90], applied, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutation", action="append", choices=sorted(MUTATIONS))
    parser.add_argument("--check", action="append", choices=list(CHECKS))
    parser.add_argument("--full", "--all", dest="all", action="store_true",
                        help="run every check of CHECKS for every mutation (the full table)")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        for name, text in MUTATIONS.items():
            print(f"{name:22} {text}")
        return 0
    checks = list(args.check or CHECKS)
    mutations = args.mutation or list(MUTATIONS)
    failures = 0
    print("unmutated run:")
    for check in checks:
        code, seconds, tail, _, _ = run(check, None)
        print(f"  {check:10} rc={code} {seconds:>4}s  {tail}", flush=True)
        failures += code != 0
    rows = []
    for mutation in mutations:
        results = {}
        order = checks if (args.all or args.check) else [c for c in RELEVANT.get(mutation, checks)]
        for check in order:
            results[check] = run(check, mutation)
            code, _, _, applied, failed = results[check]
            if not args.all and code != 0 and not failed and (applied or 0) > 0:
                break
        errors = [c for c, r in results.items() if r[4]]
        detected = [c for c, r in results.items() if r[0] != 0 and not r[4] and (r[3] or 0) > 0]
        rows.append((mutation, results, detected, errors))
        state = "ERROR (" + ", ".join(errors) + ")" if errors else (", ".join(detected) or "NOTHING")
        print(f"{mutation}: detected by {state}", flush=True)
        failures += not detected or bool(errors)
    print()
    width = max(len(m) for m in mutations)
    print(f"{'mutation':{width}} " + " ".join(f"{c:>10}" for c in checks) + "  detected")
    for mutation, results, detected, errors in rows:
        cells = []
        for c in checks:
            if c not in results:
                cells.append("·")
                continue
            code, _, _, applied, failed = results[c]
            cells.append("ERROR" if failed else "n/a" if not applied else f"DET:{min(applied, 99999)}" if code
                         else f"-:{min(applied, 99999)}")
        print(f"{mutation:{width}} " + " ".join(f"{x:>10}" for x in cells) + f"  {'yes' if detected and not errors else 'NO'}")
    print("\n(DET:n = the check exited non-zero and the patched code ran n times in it; -:n = it ran n times and the "
          "check passed; n/a = the patch never ran in that check; · = not run, an earlier check detected it; "
          "ERROR = the mutation could not be applied)")
    print(f"undetected mutations, hook errors or failing unmutated checks: {failures}")
    return 1 if failures else 0


# =============================================================================================
# CPython's syntax errors (python-property-graph-spec.md §16): breaks of the PEG port (syntax_errors/) and of
# the later stages (compile_stage.py); check_py_rejections must notice every one
# =============================================================================================
SYNTAX_ERROR_MUTATIONS = {
    "se_col_plus1": "the column of a parser error one too far",
    "se_end_dropped": "the end of a parser error dropped (end_lineno / end_offset None)",
    "se_msg_char": "one character of every parser error message changed",
    "se_invalid_rule_off": "the invalid_named_expression rule never matches",
    "se_rule_order": "invalid_named_expression tries its third alternative first",
    "se_tokenizer_priority_off": "no tokenizing of the rest after a parser error (no tokenizer error preferred)",
    "se_warning_dropped": "the compiler's '\"is\" with a literal' warning is not emitted",
    "se_later_order": "the later stages check the future imports last",
    "se_indent_as_syntax": "IndentationError reported as SyntaxError",
    "se_no_second_pass": "no second pass: the invalid_ rules never run",
    "se_columns_bytes": "parser error columns in UTF-8 bytes (no conversion to characters)",
    "se_debug_unchecked": "assignments to __debug__ not refused by the compiler stage",
    "se_escape_warning_off": "the string parser's invalid escape sequence warnings are not emitted",
}
MUTATIONS.update(SYNTAX_ERROR_MUTATIONS)
RELEVANT.update({name: ["rejections", "pytest_lang"] for name in SYNTAX_ERROR_MUTATIONS})
_apply_before_syntax_errors = apply


def apply(name):  # noqa: F811 - extends apply() above with the syntax-error breaks
    if name not in SYNTAX_ERROR_MUTATIONS:
        return _apply_before_syntax_errors(name)
    import inspect
    import re as _re
    from orionparser.languages.python import compile_stage as cs
    from orionparser.languages.python.syntax_errors import runtime as R
    from orionparser.languages.python.syntax_errors.generated_parser import GeneratedParser as GP

    if name == "se_col_plus1":
        original = R.byte_offset_to_character_offset
        R.byte_offset_to_character_offset = lambda line, col: original(line, col) + 1
    elif name == "se_end_dropped":
        original_as_dict = R.Err.as_dict

        def as_dict(self):
            out = original_as_dict(self)
            out["end_lineno"] = out["end_offset"] = None
            return out
        R.Err.as_dict = as_dict
    elif name == "se_msg_char":
        original_cformat = R.cformat
        R.cformat = lambda fmt, args: "?" + original_cformat(fmt, args)[1:]
    elif name == "se_invalid_rule_off":
        GP.r_invalid_named_expression = lambda p: None
    elif name == "se_rule_order":
        original_rule = GP.r_invalid_named_expression
        tmps = _re.findall(r"p\.r__tmp_(\d+)", inspect.getsource(original_rule))
        first_tmp, last_tmp = getattr(GP, f"r__tmp_{tmps[-2]}"), getattr(GP, f"r__tmp_{tmps[-1]}")

        def r_invalid_named_expression(p):
            hit, res = p.is_memoized("invalid_named_expression!")      # own memo: without it, exponential
            if hit:
                return res
            mark = p.mark
            if p.lookahead(0, first_tmp, p) and (a := p.r_bitwise_or()) is not None and \
                    p.expect_token(22) is not None and p.r_bitwise_or() is not None and p.lookahead(0, last_tmp, p):
                res = R.RAISE_SYNTAX_ERROR_KNOWN_LOCATION(
                    p, a, "cannot assign to %s here. Maybe you meant '==' instead of '='?", R._PyPegen_get_expr_name(a))
            else:
                p.mark = mark
                res = original_rule(p)
            p.insert_memo(mark, "invalid_named_expression!", res)
            return res
        GP.r_invalid_named_expression = r_invalid_named_expression
    elif name == "se_tokenizer_priority_off":
        R.ParserBase.tokenize_full_source_to_check_for_errors = lambda self: 0
    elif name == "se_warning_dropped":
        cs.Codegen.check_compare = lambda self, e: None
    elif name == "se_later_order":
        def run(mod):
            warnings = []
            try:
                try:
                    features, location = cs.future_from_ast(mod)
                    future_error = None
                except cs._Stop as stop:          # kept for the end: the later stages' order reversed
                    features, location, future_error = 0, (-1, -1, -1, -1), stop
                cs._Optimizer(features, warnings).module(mod)
                st = cs.Symtable(features)
                st.build(mod)
                cs.Codegen(st, features, location, warnings).module(mod)
                if future_error is not None:
                    raise future_error
            except cs._Stop as stop:
                return dict(stop.error), warnings
            return None, warnings
        cs.run = run
    elif name == "se_indent_as_syntax":
        R.RAISE_INDENTATION_ERROR = lambda p, msg, *args: p.raise_error("SyntaxError", 0, msg, *args)
    elif name == "se_no_second_pass":
        original_set = R.ParserBase.set_syntax_error

        def set_syntax_error(self, last_token):
            self.call_invalid_rules = 0
            return original_set(self, last_token)
        R.ParserBase.set_syntax_error = set_syntax_error
        original_r_file = GP.r_file
        GP.r_file = lambda p: original_r_file(p) if not p.call_invalid_rules else None
    elif name == "se_columns_bytes":
        R.byte_offset_to_character_offset = lambda line, col: col
    elif name == "se_debug_unchecked":
        cs.Codegen.forbidden_name = lambda self, loc, name_, ctx: None
    elif name == "se_escape_warning_off":
        R.warn_invalid_escape_sequence = lambda p, first, t: 0


# =============================================================================================
# the cfg / dfg against CPython's bytecode and runs (python-property-graph-spec.md §17): breaks of py_flow.py;
# check_py_cfg_bytecode (the mutation corpus) and check_py_flow_runtime must notice every one
# =============================================================================================
CHECKS["cfg_bytecode"] = [PY, str(HERE / "check_py_cfg_bytecode.py"), "--corpus", "mutation", "--jobs", "1",
                          "--show", "2"]
FLOW_MUTATIONS = {
    "fl_no_suppress": "a with's __exit__ never swallows: no suppress edge",
    "fl_implicit_all": "every statement can raise (an implicit exception edge everywhere)",
    "fl_implicit_none": "no statement raises but a raise statement (no implicit exception edge)",
    "fl_raise_inverted": "the statements that can raise and those that cannot swap",
    "fl_no_const_fold": "constant conditions are not folded (if 0 / while True keep both ways)",
    "fl_finally_one_copy": "one copy of a finally body for every way out (no copy per exit)",
    "fl_unreachable_edges": "unreachable statements get their edges",
    "fl_unbound_all": "every read of a fast local is maybe_unbound",
    "fl_unbound_none": "no read is maybe_unbound",
    "fl_loop_else_dropped": "a loop's exhaustion does not go to its else",
    "fl_yield_resume_dropped": "a yield statement does not go on to the next statement (no resumption)",
    "fl_match_nomatch_dropped": "the last case's failure does not leave the match",
    "fl_dfg_exc_after": "exception edges carry the state after the statement's binding",
    "fl_star_none_kept": "an exception raised in the last except* clause may end the statement (not re-raised)",
    "fl_handler_unreachable": "an except clause nothing raises into is dropped (CPython keeps it)",
}
MUTATIONS.update(FLOW_MUTATIONS)
RELEVANT.update({name: ["cfg_bytecode", "flow", "pytest_graph"] for name in FLOW_MUTATIONS})
# exc_after_binding (above) patched the former _Flow class; py_flow.ScopeFlow carries the dfg now
RELEVANT["exc_after_binding"] = ["flow", "pytest_graph"]
_apply_before_flow = apply


def apply(name):  # noqa: F811 - extends apply() above with the cfg / dfg breaks
    if name not in FLOW_MUTATIONS and name != "exc_after_binding":
        return _apply_before_flow(name)
    from orionparser.graph import py_flow as F

    if name in ("exc_after_binding", "fl_dfg_exc_after"):
        original = F.ScopeFlow.dataflow

        def dataflow(self):
            # every edge carries the state after its source
            self.graph_edges = [(u, v, False) for u, v, _ in self.graph_edges]
            return original(self)
        F.ScopeFlow.dataflow = dataflow
    elif name == "fl_no_suppress":
        original = F.ScopeFlow.link

        def link(self, preds, unit):
            original(self, [p for p in preds if p[2] != F.SUPPRESS], unit)
        F.ScopeFlow.link = link
    elif name in ("fl_implicit_all", "fl_implicit_none", "fl_raise_inverted"):
        original = F.ScopeFlow.analyze

        def analyze(self):
            original(self)
            for u in self.units:
                if u.always_raise or u.virtual or u.node in (self.entry, self.exit, self.raise_exit):
                    continue
                u.raising = {"fl_implicit_all": True, "fl_implicit_none": False}.get(name, not u.raising)
        F.ScopeFlow.analyze = analyze
    elif name == "fl_no_const_fold":
        original = F.const_value
        F.const_value = lambda e: F.NOT_CONST if isinstance(e, dict) and e.get("type") in (
            "Num", "Constant", "Name") else original(e)
    elif name == "fl_finally_one_copy":
        original = F.ScopeFlow.node_of

        def node_of(self, key):
            if self.copies is not None and self.copy_label and self.copy_label.rsplit(".", 1)[-1] in (
                    "return", "break", "continue"):
                saved, self.copies = self.copies, None
                try:
                    return original(self, key)      # the normal path's own nodes again
                finally:
                    self.copies = saved
            return original(self, key)
        F.ScopeFlow.node_of = node_of
    elif name == "fl_unreachable_edges":
        original = F.ScopeFlow.analyze

        def analyze(self):
            original(self)
            for u in self.units:
                u.reach = True
        F.ScopeFlow.analyze = analyze
    elif name in ("fl_unbound_all", "fl_unbound_none"):
        original = F.ScopeFlow.emit

        def emit(self):
            if name == "fl_unbound_none":
                self.checks = set()
            else:
                b = self.b
                self.checks = {b.use_at[key] for key, (table, mangled) in b.name_info.items()
                               if key in b.use_at and b.nodes[b.use_at[key]].get("access") in ("read", "call")
                               and self.kind_of(table, mangled) == "fast"}
            return original(self)
        F.ScopeFlow.emit = emit
    elif name == "fl_loop_else_dropped":
        original = F.ScopeFlow.for_stmt

        def for_stmt(self, s, node, preds, is_async):
            out = original(self, s, node, preds, is_async)
            for u in self.units:
                if u.kind == "for-head":
                    u.succ = [t for t in u.succ if t[1] != "false"]
            return out
        F.ScopeFlow.for_stmt = for_stmt
    elif name == "fl_yield_resume_dropped":
        original = F.ScopeFlow.stmt

        def stmt(self, s, preds):
            out = original(self, s, preds)
            if isinstance(s, dict) and (s.get("type") in ("Yield", "YieldFrom") or (
                    s.get("type") == "Expr" and isinstance(s.get("value"), dict) and
                    s["value"].get("type") in ("Yield", "YieldFrom"))):
                return []
            return out
        F.ScopeFlow.stmt = stmt
    elif name == "fl_match_nomatch_dropped":
        original = F.ScopeFlow.match_stmt

        def match_stmt(self, s, node, preds):
            out = original(self, s, node, preds)
            return [p for p in out if p[1] != "false"]
        F.ScopeFlow.match_stmt = match_stmt
    elif name == "fl_star_none_kept":
        original = F.ScopeFlow.emit

        def emit(self):
            for u in self.units:
                if u.kind == "star-final-raised":
                    u.kind = "star-final"
            return original(self)
        F.ScopeFlow.emit = emit
    elif name == "fl_handler_unreachable":
        original = F.ScopeFlow.analyze

        def analyze(self):
            for u in self.units:
                u.owned = [v for v in u.owned if v.kind != "except"]
            return original(self)
        F.ScopeFlow.analyze = analyze
    else:
        raise SystemExit(f"unknown mutation {name}")


# =============================================================================================
# the ref layer's write sites and one-line loops (python-property-graph-spec.md §17.7): check_py_flow_runtime
# judges every global / cell / attribute read by the instruction that bound it and every A -> A re-entry
# =============================================================================================
REF_MUTATIONS = {
    "rf_attr_write_dropped": "an attribute with several write sites loses its last one (ref to Var(role=attr))",
    "rf_global_write_as_read": "the writes of module-level variables are recorded as reads (ref access)",
    "rf_bind_dropped": "def / class / import bind no Var (no ref access=bind)",
    "rf_oneline_loop_back_dropped": "a loop whose body is on its own line loses the loop_back / continue edge",
}
MUTATIONS.update(REF_MUTATIONS)
RELEVANT.update({name: ["flow", "pytest_graph"] for name in REF_MUTATIONS})
_apply_before_ref = apply


def apply(name):  # noqa: F811 - extends apply() above with the ref-layer / one-line-loop breaks
    if name not in REF_MUTATIONS:
        return _apply_before_ref(name)
    from collections import defaultdict
    from orionparser.graph import model as M

    def ref_edges(g, accesses):
        return [(u, v, k, e) for u, v, k, e in g.edges(keys=True, data=True)
                if e["layer"] == M.REF and e.get("access") in accesses and g.nodes[v]["kind"] == "Var"]
    if name == "rf_attr_write_dropped":
        def drop(g):
            sites = defaultdict(list)
            for u, v, k, e in ref_edges(g, ("write", "maybe-write")):
                if g.nodes[v].get("role") == "attr":
                    sites[v].append((g.nodes[u]["line"], u, k))
            for v, found in sites.items():
                if len(found) > 1:
                    _, u, k = max(found)
                    g.remove_edge(u, v, k)
        _after_graph(drop)
    elif name == "rf_global_write_as_read":
        def as_read(g):
            for u, v, k, e in ref_edges(g, ("write", "readwrite")):
                if g.nodes[v].get("role") == "global" and g.nodes[u]["kind"] == "Use":
                    e["access"] = "read"
        _after_graph(as_read)
    elif name == "rf_bind_dropped":
        _after_graph(lambda g: [g.remove_edge(u, v, k) for u, v, k, _ in ref_edges(g, ("bind",))])
    elif name == "rf_oneline_loop_back_dropped":
        def drop_back(g):
            for u, v, k in [(u, v, k) for u, v, k, e in g.edges(keys=True, data=True)
                            if e["layer"] == M.CFG and e.get("branch") in (M.LOOP_BACK, M.CONTINUE)
                            and g.nodes[u]["line"] == g.nodes[v]["line"]]:
                g.remove_edge(u, v, k)
        _after_graph(drop_back)


# =============================================================================================
# the lists (python-property-graph-spec.md §18): check_py_lists compares every row with ast / symtable
# =============================================================================================
LIST_MUTATIONS = {
    "ls_default_dropped": "the default values of parameters are lost (Var.default)",
    "ls_first_assign_dropped": "the first module / class level write of every name is not recorded (Var.assigned_at)",
    "ls_assign_anywhere": "a function's `global x = ...` and a comprehension variable count as module-level writes",
    "ls_param_kind_swapped": "keyword-only parameters listed as positional-or-keyword",
    "ls_methods_off_by_one": "every class lists one method too many",
    "ls_direct_flag_inverted": "the direct flag of the call rows is inverted",
    "ls_import_alias_dropped": "import rows lose their alias",
    "ls_class_scope_wrong": "a def's scope is its own qualname instead of the enclosing scope",
}
MUTATIONS.update(LIST_MUTATIONS)
RELEVANT.update({name: ["lists", "pytest_graph"] for name in LIST_MUTATIONS})
CHECKS["lists"] = [PY, str(HERE / "check_py_lists.py"), "--corpus", "mutation", "--jobs", "1", "--show", "2"]
_apply_before_lists = apply


def apply(name):  # noqa: F811 - extends apply() above with the list breaks
    if name not in LIST_MUTATIONS:
        return _apply_before_lists(name)
    from orionparser.graph import py_builder as pb
    from orionparser.graph import py_lists as pl

    def rows_after(function_name, change):
        original = getattr(pl, function_name)

        def patched(*args, **kwargs):
            rows = original(*args, **kwargs)
            change(rows)
            return rows
        setattr(pl, function_name, patched)

    if name == "ls_default_dropped":
        _after_graph(lambda g: [d.pop("default", None) for _, d in g.nodes(data=True)])
    elif name == "ls_first_assign_dropped":
        def drop_first(g):
            for _, d in g.nodes(data=True):
                if d.get("assigned_at"):
                    d["assigned_at"] = d["assigned_at"][1:]
        _after_graph(drop_first)
    elif name == "ls_assign_anywhere":
        def assign_site(self, var, table, node, access, annotation):
            data = self.nodes[node]
            if self.nodes[var].get("role") == "global":
                self.assign_sites[var].append([data["line"], data["col"], access, annotation, data["name"]])
        pb._Builder._assign_site = assign_site
    elif name == "ls_param_kind_swapped":
        def swap(rows):
            for row in rows:
                for param in row["params"]:
                    if param["kind"] == "keyword-only":
                        param["kind"] = "positional-or-keyword"
        rows_after("_function_rows", swap)
    elif name == "ls_methods_off_by_one":
        def plus(rows):
            for row in rows:
                row["methods"] += 1
        rows_after("_class_rows", plus)
    elif name == "ls_direct_flag_inverted":
        def invert(rows):
            for row in rows:
                row["direct"] = not row["direct"]
        rows_after("_call_rows", invert)
    elif name == "ls_import_alias_dropped":
        def drop_alias(rows):
            for row in rows:
                row["alias"] = None
        rows_after("_import_rows", drop_alias)
    elif name == "ls_class_scope_wrong":
        def own(rows):
            for row in rows:
                row["scope"] = row["qualname"]
        rows_after("_function_rows", own)


if __name__ == "__main__":
    sys.exit(main())
