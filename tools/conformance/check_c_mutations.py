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
    else:
        raise SystemExit(f"unknown mutation {name}")


def run(check, mutation):
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("ORION_MUTATION", None)
    if mutation:
        env["ORION_MUTATION"] = mutation
        env["PYTHONPATH"] = os.pathsep.join([str(HERE / "mutation_hook")] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    started = time.time()
    done = subprocess.run(CHECKS[check], cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace")
    tail = [line for line in done.stdout.splitlines() if line.strip()][-1:] or [""]
    return done.returncode, round(time.time() - started), tail[0][:90]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutation", action="append", choices=sorted(MUTATIONS))
    parser.add_argument("--check", action="append", choices=list(CHECKS))
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        for name, text in MUTATIONS.items():
            print(f"{name:26} {text}")
        return 0
    checks = args.check or list(CHECKS)
    mutations = args.mutation or list(MUTATIONS)
    failures = 0
    print("unmutated run:")
    for check in checks:
        code, seconds, tail = run(check, None)
        print(f"  {check:8} rc={code} {seconds:>4}s  {tail}", flush=True)
        failures += code != 0
    rows = []
    for mutation in mutations:
        results = {check: run(check, mutation) for check in checks}
        detected = [check for check, (code, _, _) in results.items() if code != 0]
        rows.append((mutation, results, detected))
        print(f"{mutation}: detected by {', '.join(detected) or 'NOTHING'}", flush=True)
        failures += not detected
    print()
    print(f"{'mutation':26} " + " ".join(f"{c:>8}" for c in checks) + "  detected")
    for mutation, results, detected in rows:
        print(f"{mutation:26} " + " ".join(f"{'DETECT' if results[c][0] else '-':>8}" for c in checks)
              + f"  {'yes' if detected else 'NO'}")
    print("\n(DETECT: the check exited non-zero with the mutation; -: it passed)")
    for mutation, results, _ in rows:
        print(f"  {mutation}: " + "; ".join(f"{c}: {results[c][2]}" for c in checks if results[c][0]))
    print(f"undetected mutations or failing unmutated checks: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
