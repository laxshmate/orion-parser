"""Check the C property graph against the Clang oracle (docs/specs/c-property-graph-spec.md §11).

    python tools/conformance/check_c_graph.py [--corpus NAME] [--file PATH] [--jobs N] [--limit N]

For every preprocessed translation unit of the corpus (``<root>/pp/<corpus>/….i``,
the same text Clang saw) the graph is built and three things are read *from the
graph* (its ast / call edges and node attributes) and compared, exactly, with
``<root>/oracle/<corpus>/….json``:

  (a) the names of the functions defined in the origin file, in order
      (File -ast[definition]-> Func, origin = manifest ``origin_markers``);
  (b) per function, the direct calls in preorder with duplicates
      (Call nodes with resolved direct/external/builtin, callee = target of the call edge);
  (c) per function, the number of if / switch / case / default / for / while / do
      (Sel / Loop nodes under the function's body).

Files Clang rejected and files the preprocessor could not produce are reported
as out of scope with their reason; a file Orion fails to parse is a mismatch.
Exit code 1 if anything differs.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
KINDS = ("if", "switch", "case", "default", "for", "while", "do")


def rel_of(corpus, file):
    return os.path.relpath(file, corpus["root"]).replace("\\", "/")


def i_path(name, corpus, file):
    rel = rel_of(corpus, file)
    return ROOT / "pp" / name / (rel[:-2] + ".i" if rel.endswith(".c") else rel + ".i")


def oracle_path(name, corpus, file):
    rel = rel_of(corpus, file)
    return ROOT / "oracle" / name / (rel[:-2] + ".json")


# -- reading the graph ----------------------------------------------------------
def ast_children(g, node):
    children = [(data["index"], order, child) for order, (_, child, data) in
                enumerate(g.out_edges(node, data=True)) if data["layer"] == "ast"]
    children.sort()
    return [(child, index) for index, _, child in children]


def facts_from_graph(g, origin):
    """(a), (b), (c) of the module docstring, read from the graph only."""
    from orionparser.graph import model as M

    files = [n for n, d in g.nodes(data=True) if d["kind"] == M.FILE and d["file"] == origin]
    if not files:
        return None
    definitions = []
    for _, func, data in g.out_edges(files[0], data=True):
        if data["layer"] == M.AST and data.get("definition") and g.nodes[func]["kind"] == M.FUNC \
                and g.nodes[func]["file"] == origin:
            definitions.append((data["index"], func))
    definitions.sort()
    functions = []
    for _, func in definitions:
        body = [child for child, _ in ast_children(g, func)
                if any(d["layer"] == M.AST and d["role"] == "body" for d in g.get_edge_data(func, child).values())]
        calls = []
        counts = dict.fromkeys(KINDS, 0)
        stack = list(reversed(body))
        while stack:
            node = stack.pop()
            data = g.nodes[node]
            kind = data["kind"]
            if kind in (M.SEL, M.LOOP):
                counts[data["type"]] += 1
            elif kind == M.CALL and data["resolved"] in M.DIRECT_RESOLUTIONS:
                targets = [g.nodes[v]["name"] for _, v, d in g.out_edges(node, data=True)
                           if d["layer"] == M.CALL_LAYER and d["certainty"] == M.CERTAIN]
                calls.extend(targets[:1] or ["<no call edge>"])
            stack.extend(child for child, _ in reversed(ast_children(g, node)))
        functions.append({"name": g.nodes[func]["name"], "calls": calls, "counts": counts})
    return functions


def compare(expected, actual):
    """Mismatch records: (function, item, expected, actual)."""
    out = []
    names_e = [f["name"] for f in expected]
    names_a = [f["name"] for f in actual]
    if names_e != names_a:
        out.append(("*", "functions", names_e, names_a))
    by_name = defaultdict(list)
    for function in actual:
        by_name[function["name"]].append(function)
    seen = Counter()
    for function in expected:
        name = function["name"]
        candidates = by_name.get(name, [])
        if seen[name] >= len(candidates):
            continue
        mine = candidates[seen[name]]
        seen[name] += 1
        if function["calls"] != mine["calls"]:
            out.append((name, "calls", function["calls"], mine["calls"]))
        for kind in KINDS:
            if function["counts"].get(kind, 0) != mine["counts"][kind]:
                out.append((name, kind, function["counts"].get(kind, 0), mine["counts"][kind]))
    return out


# -- one file -------------------------------------------------------------------
def check_one(job):
    name, file, ipath, opath, origin, root = job
    from orionparser.languages.c.source_map import analyze_c_unit
    from orionparser.graph.c_builder import build_c_graph, validate_graph

    oracle = json.loads(Path(opath).read_text(encoding="utf-8"))
    result = {"corpus": name, "file": file, "functions": len(oracle["functions"]),
              "clang_version": oracle.get("clang_version"), "mismatches": [], "problems": 0,
              "nodes": 0, "edges": 0}
    started = time.time()
    try:
        unit = analyze_c_unit(ipath, root=root)
        graph = build_c_graph(unit, root=root)
        del unit
        problems = validate_graph(graph)
        result["problems"] = len(problems)
        result["problem_sample"] = problems[:3]
        result["nodes"], result["edges"] = graph.number_of_nodes(), graph.number_of_edges()
        result["fallbacks"] = graph.graph.get("location_fallbacks", 0)
        actual = facts_from_graph(graph, origin)
        if actual is None:
            result["mismatches"].append(("*", "origin", origin, "no File node"))
        else:
            result["mismatches"] = compare(oracle["functions"], actual)
    except Exception as error:  # parse failure etc. counts as a mismatch
        message = f"{type(error).__name__}: {error}"
        if not isinstance(error, ValueError):
            message += " | " + traceback.format_exc(limit=3).replace("\n", " ")[-400:]
        result["mismatches"].append(("*", "parse", "accepted by clang", message[:600]))
    result["seconds"] = round(time.time() - started, 2)
    return result


def short(value, limit=160):
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 1] + "…"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="corpus name (repeatable; default: all)")
    parser.add_argument("--file", action="append", help="only this .c (path as in the manifest) or .i")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--show", type=int, default=20, help="mismatch lines shown per corpus")
    parser.add_argument("--json", help="write the per-file results here")
    args = parser.parse_args(argv)

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    pp_fail = {x["file"]: x["reason"] for x in pp["failures"]}
    wanted = {str(Path(f)).lower() for f in args.file or ()}

    jobs, excluded = [], defaultdict(list)
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            ipath = i_path(name, corpus, file)
            if wanted and str(Path(file)).lower() not in wanted and str(ipath).lower() not in wanted:
                continue
            if file not in pp["files"]:
                excluded[name].append((rel_of(corpus, file), "preprocess: " + pp_fail.get(file, "no .i")))
                continue
            opath = oracle_path(name, corpus, file)
            oracle = json.loads(opath.read_text(encoding="utf-8"))
            if not oracle["accepted"]:
                diag = oracle["diagnostics"][0]["message"] if oracle["diagnostics"] else "rejected"
                excluded[name].append((rel_of(corpus, file), "clang: " + diag))
                continue
            jobs.append((name, file, str(ipath), str(opath), corpus["origin_markers"][file], corpus["root"]))

    started = time.time()
    big = [j for j in jobs if os.path.getsize(j[2]) > 2_000_000]
    small = [j for j in jobs if j not in big]
    results = []
    if args.jobs > 1 and len(small) > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=50) as pool:
            results += pool.map(check_one, small, chunksize=4)
    else:
        results += [check_one(j) for j in small]
    results += [check_one(j) for j in big]   # the SQLite amalgamation alone, for memory

    versions = sorted({r["clang_version"] for r in results if r["clang_version"]})
    print(f"oracle: clang {', '.join(versions) or '?'}  corpus root: {ROOT}")
    header = f"{'corpus':<30} {'files':>5} {'match':>5} {'funcs':>6} {'mism.':>6} {'excl.':>5} {'nopos':>5} {'nodes':>9} {'edges':>9}"
    print(header)
    print("-" * len(header))
    total_mismatch = 0
    order = [n for n in manifest["corpora"] if (not args.corpus or n in args.corpus)]
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows and not excluded[name]:
            continue
        mism = sum(len(r["mismatches"]) for r in rows)
        total_mismatch += mism
        print(f"{name:<30} {len(rows):>5} {sum(1 for r in rows if not r['mismatches']):>5} "
              f"{sum(r['functions'] for r in rows):>6} {mism:>6} {len(excluded[name]):>5} "
              f"{sum(r['problems'] for r in rows):>5} {sum(r['nodes'] for r in rows):>9} "
              f"{sum(r['edges'] for r in rows):>9}")
    for name in order:
        rows = [r for r in results if r["corpus"] == name and r["mismatches"]]
        if rows:
            kinds = Counter(m[1] for r in rows for m in r["mismatches"])
            print(f"\n[{name}] mismatches by item: {dict(kinds.most_common())}")
            shown = 0
            for r in rows:
                for function, item, expected, actual in r["mismatches"]:
                    if shown >= args.show:
                        break
                    print(f"  {rel_of(manifest['corpora'][name], r['file'])} :: {function} :: {item}\n"
                          f"      clang: {short(expected)}\n      orion: {short(actual)}")
                    shown += 1
        if excluded[name]:
            reasons = Counter(reason for _, reason in excluded[name])
            print(f"\n[{name}] out of scope: {len(excluded[name])} files")
            for reason, count in reasons.most_common():
                print(f"  {count:>4}  {short(reason, 110)}")
    nopos = [r for r in results if r["problems"]]
    if nopos:
        print("\nnodes/edges failing validate_graph:")
        for r in nopos[:10]:
            print(f"  {r['file']}: {r['problems']} e.g. {r.get('problem_sample')}")
    fallbacks = sum(r.get("fallbacks", 0) for r in results)
    print(f"\nnodes placed at the previous location (AST dict without a position): {fallbacks}")
    slow = sorted(results, key=lambda r: -r["seconds"])[:3]
    print(f"\nfiles checked: {len(results)}  out of scope: {sum(len(v) for v in excluded.values())}  "
          f"mismatches: {total_mismatch}  seconds: {time.time() - started:.1f}")
    print("slowest: " + ", ".join(f"{Path(r['file']).name} {r['seconds']}s" for r in slow))
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if total_mismatch or nopos else 0


if __name__ == "__main__":
    sys.exit(main())
