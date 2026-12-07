"""Break the analyzer on purpose and check that some check notices (spec §12.8).

    python tools/conformance/check_c_mutations.py [--mutation NAME …] [--check NAME …] [--list]

Each mutation is an in-memory patch (``apply``), activated in every process of a check through
mutation_hook/sitecustomize.py and the ORION_MUTATION variable; the source files are not touched.  Every
check is run once without a mutation (all must pass), then once per mutation; a check "detects" a
mutation when it exits with a non-zero code.  The table shows which checks detected which mutation.
Exit code 1 if the unmutated run fails a check or any mutation goes undetected by every check.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PY = sys.executable

CHECKS = {
    "cases": [PY, str(HERE / "check_c_cases.py")],
    "graph": [PY, str(HERE / "check_c_graph.py"), "--jobs", "3", "--show", "3"],
    "project": [PY, str(HERE / "check_c_project.py"), "--cases", "--show", "3"],
    "cache": [PY, str(HERE / "check_c_cache.py")],
    "pytest": [PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/graph"],
    "macro": [PY, str(HERE / "check_c_macro_origin.py"), "--jobs", "3", "--no-write", "--show", "3",
              "--corpus", "zlib", "--corpus", "lua", "--corpus", "vscode-triview-samples"],
    "variants": [PY, str(HERE / "check_c_variants.py"), "--corpus", "vscode-triview-samples"],
    "var_cases": [PY, str(HERE / "check_c_variants.py"), "--cases"],
    "pp_cases": [PY, str(HERE / "check_c_preprocessor.py"), "--cases", "--no-gnu"],
}

MUTATIONS = {
    # the auditor's audit_breaks.py
    "i-static-external": "static functions merged across files like external ones",
    "ii-implicit-unlinked": "an implicitly declared call is not linked to the later definition",
    "iii-excess-unmarked": "excess initializers are not marked",
    "iv-alignas-expr-dropped": "_Alignas(expression) is not walked (only _Alignas(type))",
    "v-cache-stale": "the cache key ignores the content and every entry counts as fresh",
    # earlier audits
    "direct-as-funcptr": "a direct call is recorded as a function-pointer call",
    "call-edge-elsewhere": "a call edge points at another function",
    "call-twice": "a Call is reachable twice in the tree (counted twice)",
    "case-dropped": "one case label is not a Sel",
    "for-as-while": "a for loop is recorded as a while loop",
    "implicit-uncounted": "an implicit call is not a direct call",
    "caserange-twice": "a GNU case range is counted twice",
    "ternary-cond-twice": "the condition of ?: is reachable twice",
    "always-not-comparable": "the checker skips every function as not comparable",
    # this round
    "inline-as-external": "an inline definition counts as the external definition",
    "weak-as-strong": "weak definitions are treated as strong",
    # built-in preprocessor round
    "macro-stack-empty": "the recorded macro_stack of every node is empty",
    "expansion-line-is-spelling": "a node from a macro is placed at its spelling line, not the expansion",
    "drop-inactive-branches": "the all-branch graph loses the nodes of the inactive branches",
    "select-ignores-conditions": "select_config keeps every element whatever the configuration",
    # re-audit (the verifier's breaks)
    "pp-recursion-relaxed": "a macro may expand once more inside its own expansion",
    "pp-no-arg-preexpansion": "macro arguments are substituted without being expanded first",
    "pp-if-no-unsigned-promotion": "#if arithmetic never promotes to unsigned",
    "pp-elif-always-evaluated": "an #elif after a taken branch is evaluated (and may be taken too)",
    "pp-guard-skip-always": "every header is skipped the second time it is included",
    "pp-line-marker-plus-one": "line markers announce the next line",
    "recorded-call-line-def": "a node from a macro is seen at the #define line, not the invocation",
    "from-arg-flipped": "from_arg is negated",
    "select-ignores-nesting": "select_config enables a nested branch whose outer branch is not taken",
}


def _after_build(change):
    """Wrap build_c_graph so that ``change(g)`` edits every graph it makes."""
    from orionparser.graph import c_builder

    original = c_builder.build_c_graph

    def build_c_graph(*args, **kwargs):
        g = original(*args, **kwargs)
        change(g)
        return g
    c_builder.build_c_graph = build_c_graph


def _ast_parent(g, node, M):
    for parent, _, data in g.in_edges(node, data=True):
        if data["layer"] == M.AST:
            return parent, data
    return None, None


def apply(name):
    from orionparser.graph import model as M

    if name == "i-static-external":
        from orionparser.graph import project
        original = project.merge_key
        project.merge_key = lambda node, data: (M.FUNC, data["name"]) if data["kind"] == M.FUNC \
            else original(node, data)
    elif name == "ii-implicit-unlinked":
        from orionparser.graph import c_builder, project
        finish = c_builder.CGraphBuilder.finish

        def patched(self):
            for _, _, callee, _ in self.implicit_calls:
                self.linkage.pop(callee, None)
            return finish(self)
        c_builder.CGraphBuilder.finish = patched
        project._link_implicit_calls = lambda merged: None
    elif name == "iii-excess-unmarked":
        from orionparser.graph import c_builder
        c_builder.CGraphBuilder.check_initializer = lambda self, *a, **k: None
    elif name == "iv-alignas-expr-dropped":
        from orionparser.graph import c_builder
        original = c_builder.CGraphBuilder.alignments
        c_builder.CGraphBuilder.alignments = lambda self, node, aligns: original(
            self, node, [a for a in aligns if a.get("type") == "TypeName"])
    elif name == "v-cache-stale":
        from orionparser.graph import cache
        key = cache.cache_key

        def cache_key(path, include_dirs=(), defines=(), root=None, **options):
            real, cache._sha256 = cache._sha256, (lambda p: "constant")
            try:
                return key(path, include_dirs, defines, root, **options)
            finally:
                cache._sha256 = real
        cache.cache_key = cache_key
        cache._deps_fresh = lambda *a, **k: (True, False)
    elif name == "direct-as-funcptr":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] == M.DIRECT:
                    data["resolved"] = M.FUNCPTR
                    return
        _after_build(change)
    elif name == "call-edge-elsewhere":
        def change(g):
            funcs = [n for n, d in g.nodes(data=True) if d["kind"] == M.FUNC]
            for node, data in g.nodes(data=True):
                if data["kind"] != M.CALL or data["resolved"] != M.DIRECT:
                    continue
                for _, target, key, edge in list(g.out_edges(node, keys=True, data=True)):
                    if edge["layer"] == M.CALL_LAYER and edge["certainty"] == M.CERTAIN:
                        other = next((f for f in funcs if f != target and g.nodes[f]["name"] != g.nodes[target]["name"]), None)
                        if other is not None:
                            g.remove_edge(node, target, key)
                            g.add_edge(node, other, **edge)
                            return
        _after_build(change)
    elif name == "call-twice":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] in M.DIRECT_RESOLUTIONS:
                    parent, edge = _ast_parent(g, node, M)
                    if parent is not None:
                        g.add_edge(parent, node, **edge)
                        return
        _after_build(change)
    elif name == "case-dropped":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.SEL and data.get("type") == "case":
                    data["kind"] = M.LABEL
                    return
        _after_build(change)
    elif name == "for-as-while":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.LOOP and data.get("type") == "for":
                    data["type"] = "while"
                    return
        _after_build(change)
    elif name == "implicit-uncounted":
        def change(g):
            for node, data in g.nodes(data=True):
                if data["kind"] == M.CALL and data["resolved"] == M.IMPLICIT:
                    data["resolved"] = M.UNKNOWN
        _after_build(change)
    elif name == "caserange-twice":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.SEL and data.get("range"):
                    parent, edge = _ast_parent(g, node, M)
                    if parent is not None:
                        g.add_edge(parent, node, **edge)
        _after_build(change)
    elif name == "ternary-cond-twice":
        def change(g):
            for node, data in list(g.nodes(data=True)):
                if data["kind"] == M.OPE and data.get("type") == "Ternary":
                    for _, child, edge in list(g.out_edges(node, data=True)):
                        if edge["layer"] == M.AST and edge.get("role") == "cond":
                            g.add_edge(node, child, **edge)
                            break
        _after_build(change)
    elif name == "always-not-comparable":
        import check_c_graph
        facts = check_c_graph.facts_from_graph

        def patched(g, origin):
            functions = facts(g, origin)
            for function in functions or ():
                function["incomparable"] = [check_c_graph.REORDERED]
            return functions
        check_c_graph.facts_from_graph = patched
    elif name == "inline-as-external":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("inline_definition"):
                    data["inline_definition"] = False
        _after_build(change)
    elif name == "weak-as-strong":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("weak"):
                    data["weak"] = False
        _after_build(change)
    elif name == "macro-stack-empty":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack"):
                    data["macro_stack"] = []
                    data["from_macro"] = []
        _after_build(change)
    elif name == "expansion-line-is-spelling":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack") and data.get("spelling_file") == data["file"]:
                    data["line"] = data["spelling_line"]
        _after_build(change)
    elif name == "drop-inactive-branches":
        from orionparser.graph import variants
        original = variants.build_all_variants

        def build_all_variants(*args, **kwargs):
            g = original(*args, **kwargs)
            g.remove_nodes_from([n for n, d in list(g.nodes(data=True)) if not d.get("active", True)])
            return g
        variants.build_all_variants = build_all_variants
    elif name == "select-ignores-conditions":
        from orionparser.graph import variants
        original = variants.select_config

        def select_config(graph, *args, **kwargs):
            graph = graph.copy()
            for _, data in graph.nodes(data=True):
                data.pop("variant_constraints", None)
            for _, _, data in graph.edges(data=True):
                data.pop("variant_constraints", None)
            return original(graph, *args, **kwargs)
        variants.select_config = select_config
    elif name == "pp-recursion-relaxed":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.enter_macro

        def enter_macro(self, m, t):
            r = original(self, m, t)
            relaxed = self.__dict__.setdefault("_relaxed", set())
            if r and m.name not in relaxed:
                relaxed.add(m.name)
                m.disabled = False
            return r
        pp._Run.enter_macro = enter_macro
    elif name == "pp-no-arg-preexpansion":
        from orionparser.languages.c.cpp import preprocessor as pp

        def expand_arg(self, a):
            a.expanded = list(a.first)
            return a.expanded
        pp._Run.expand_arg = expand_arg
    elif name == "pp-if-no-unsigned-promotion":
        from orionparser.languages.c.cpp import expr
        original = expr.Evaluator.apply
        expr.Evaluator.apply = lambda self, o, left, right, tok: original(self, o, (left[0], False),
                                                                          (right[0], False), tok)
    elif name == "pp-elif-always-evaluated":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.do_elif

        def do_elif(self, b, toks):
            if b.ifs and b.ifs[-1].skip_elses and not b.ifs[-1].was_skipping:
                b.ifs[-1].skip_elses = False
            return original(self, b, toks)
        pp._Run.do_elif = do_elif
    elif name == "pp-guard-skip-always":
        from orionparser.languages.c.cpp import preprocessor as pp
        original = pp._Run.push_file

        def push_file(self, host, spelled, sysp, parent_ref, include_line, dir_, is_include):
            seen = self.__dict__.setdefault("_pushed", set())
            if is_include and host in seen:
                return None
            seen.add(host)
            return original(self, host, spelled, sysp, parent_ref, include_line, dir_, is_include)
        pp._Run.push_file = push_file
    elif name == "pp-line-marker-plus-one":
        from orionparser.languages.c.cpp import output
        original = output.Printer.print_line
        output.Printer.print_line = lambda self, name, line, *a, **k: original(self, name, line + 1 if line > 0 else line,
                                                                               *a, **k)
    elif name == "recorded-call-line-def":
        from orionparser.languages.c import recorded
        original = recorded.Recorded.visible_start

        def visible_start(token):
            if token.expansion and token.expansion[0].def_line:
                e = token.expansion[0]
                return e.call_ref, e.def_line, e.call_col
            return original(token)
        recorded.Recorded.visible_start = staticmethod(visible_start)
    elif name == "from-arg-flipped":
        def change(g):
            for _, data in g.nodes(data=True):
                if data.get("macro_stack"):
                    data["from_arg"] = not data.get("from_arg")
        _after_build(change)
    elif name == "select-ignores-nesting":
        from orionparser.graph import variants
        original = variants.select_config

        def select_config(graph, *args, **kwargs):
            graph = graph.copy()
            groups = graph.graph["variants"]["groups"]
            nested = {gk for gk, m in groups.items() if m.get("context")}
            for _, _, data in list(graph.nodes(data=True)) + list(graph.edges(data=True)):
                constraints = data.get("variant_constraints") or {}
                if nested & set(constraints):
                    data.pop("variant_constraints")        # the nested branch's elements: always there
            return original(graph, *args, **kwargs)
        variants.select_config = select_config
    else:
        raise SystemExit(f"unknown mutation {name}")


def run(check, mutation):
    """(exit code, seconds, last line, times the patched code ran or None, the hook failed)."""
    import tempfile
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("ORION_MUTATION", None)
    log = None
    if mutation:
        handle, log = tempfile.mkstemp(suffix=".mutation.log")
        os.close(handle)
        env["ORION_MUTATION"] = mutation
        env["ORION_MUTATION_LOG"] = log
        env["PYTHONPATH"] = os.pathsep.join([str(HERE / "mutation_hook")] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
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
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        for name, text in MUTATIONS.items():
            print(f"{name:28} {text}")
        return 0
    checks = args.check or list(CHECKS)
    mutations = args.mutation or list(MUTATIONS)
    failures = 0
    print("unmutated run:")
    for check in checks:
        code, seconds, tail, _, _ = run(check, None)
        print(f"  {check:9} rc={code} {seconds:>4}s  {tail}", flush=True)
        failures += code != 0
    rows = []
    for mutation in mutations:
        results = {check: run(check, mutation) for check in checks}
        # DETECT only when the patch ran in that check (applied > 0) and the check failed; a hook that could
        # not apply the mutation (unknown name, an error while patching) is an execution error, never DETECT
        errors = [c for c, r in results.items() if r[4]]
        detected = [c for c, r in results.items() if r[0] != 0 and not r[4] and (r[3] or 0) > 0]
        rows.append((mutation, results, detected, errors))
        state = "ERROR (" + ", ".join(errors) + ")" if errors else (", ".join(detected) or "NOTHING")
        print(f"{mutation}: detected by {state}", flush=True)
        failures += not detected or bool(errors)
    print()
    width = max(len(m) for m in mutations)
    print(f"{'mutation':{width}} " + " ".join(f"{c:>9}" for c in checks) + "  detected")
    for mutation, results, detected, errors in rows:
        cells = []
        for c in checks:
            code, _, _, applied, failed = results[c]
            if failed:
                cells.append("ERROR")
            elif not applied:
                cells.append("n/a")        # the patched code never ran in this check
            elif code:
                cells.append(f"DET:{min(applied, 99999)}")
            else:
                cells.append(f"-:{min(applied, 99999)}")
        print(f"{mutation:{width}} " + " ".join(f"{x:>9}" for x in cells) + f"  {'yes' if detected and not errors else 'NO'}")
    print("\n(DET:n = the check exited non-zero and the patched code ran n times in it; -:n = it ran n times and "
          "the check passed; n/a = the patch never ran in that check; ERROR = the mutation could not be applied)")
    for mutation, results, _, _ in rows:
        print(f"  {mutation}: " + "; ".join(f"{c}: {results[c][2]}" for c in checks if results[c][0]))
    print(f"undetected mutations, hook errors or failing unmutated checks: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
