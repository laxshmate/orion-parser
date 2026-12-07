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


if __name__ == "__main__":
    sys.exit(main())
