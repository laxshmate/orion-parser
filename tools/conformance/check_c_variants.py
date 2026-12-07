"""Check the all-branch graph against re-preprocessing (docs/specs/c-property-graph-spec.md §12.12).

    PYTHONUTF8=1 python tools/conformance/check_c_variants.py [--corpus NAME …] [--max-flips 12]

For every .c of the Tri-View samples and zlib (with the corpus -I/-D and the GCC version override):

  1. ``build_all_variants`` makes the all-branch graph;
  2. the configurations tried: the default one, then each macro of the file's and its user headers'
     conditions flipped alone (added with -D if the default does not define it, removed otherwise), then
     pairs of them while fewer than 5 configurations besides the default were extractable;
  3. for each configuration, ``select_config`` (layers ast + call: what is compared) is compared with the
     graph built from the file preprocessed again with those definitions: the defined functions, each
     function's direct calls in order and its counts of if / switch / case / default / for / while / do
     (check_c_graph.facts_from_graph) must be identical.  A configuration ``select_config`` refuses is
     "not extractable" with its reason; one the fresh build cannot analyze either (#error, a parse error)
     is "not analyzable" and must have been refused.

Printed: per corpus the counts, every mismatch, the files with fewer than 5 extractable configurations
besides the default, and every ``config_only_regions`` entry (file, lines, condition, reason).  Also the
default configuration taken from the all-branch graph must equal the ordinary graph.  Exit code 1 on any
mismatch.
"""
from __future__ import annotations

import argparse
from collections import Counter
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
WORD = re.compile(r"[A-Za-z_]\w*")
NOT_MACROS = {"defined", "__GNUC__", "__GNUC_MINOR__", "__GNUC_PATCHLEVEL__", "__STDC__", "__STDC_VERSION__",
              "__cplusplus", "__has_include", "__has_attribute", "__has_builtin"}


def facts(g, file):
    import check_c_graph as check
    found = check.facts_from_graph(g, file)
    return [(f["name"], f["calls"], f["counts"]) for f in found or ()]


def candidates(g):
    groups = g.graph["variants"]["groups"]
    names = []
    for meta in groups.values():
        if meta.get("status") == "include guard":
            continue
        for branch in meta["branches"]:
            for name in WORD.findall(branch["condition"]):
                if name not in NOT_MACROS and name not in names and not name.isdigit():
                    names.append(name)
    return names


def flip(defines, name):
    present = [d for d in defines if d.split("=")[0] == name]
    if present:
        return [d for d in defines if d.split("=")[0] != name]
    return list(defines) + [name]


def check_file(job):
    from orionparser.graph import model as M
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.variants import NotExtractable, build_all_variants, select_config
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, corpus, max_flips = job
    defines = OVERRIDE + list(corpus["defines"])
    common = {"include_dirs": corpus["include_dirs"], "undefines": [d.split("=")[0] for d in OVERRIDE],
              "root": corpus["root"]}
    row = {"corpus": name, "file": file, "configs": [], "config_only": [], "error": None}
    started = time.time()
    try:
        full = build_all_variants(file, defines=defines, **common)
    except ValueError as error:
        row["error"] = str(error)[:300]
        return row
    row["build_seconds"] = round(time.time() - started, 2)
    row["runs"] = full.graph["variants"]["runs"]
    row["config_only"] = full.graph["config_only_regions"]
    row["nodes"] = full.number_of_nodes()
    plain = build_c_graph(analyze_c_unit(file, defines=defines, **common), root=corpus["root"])

    def try_config(label, defs):
        record = {"label": label, "defines": defs}
        try:
            fresh = facts(build_c_graph(analyze_c_unit(file, defines=defs, **common), root=corpus["root"]), file)
        except ValueError as error:
            fresh = None
            record["fresh_error"] = str(error).splitlines()[0][:160]
        try:
            taken = select_config(full, defs, layers=[M.AST, M.CALL_LAYER])
        except NotExtractable as error:
            record["result"] = "not extractable"
            record["reason"] = error.reasons[0][:200]
            if fresh is None:
                record["result"] = "not analyzable"
            return record
        try:
            select_config(full, defs)
            record["all_layers"] = True
        except NotExtractable:
            record["all_layers"] = False
        if fresh is None:
            record["result"] = "mismatch"
            record["detail"] = "the fresh build fails but select_config returned a graph"
            return record
        mine = facts(taken, file)
        record["result"] = "match" if mine == fresh else "mismatch"
        if mine != fresh:
            first = next((i for i, (a, b) in enumerate(zip(fresh, mine)) if a != b), min(len(fresh), len(mine)))
            record["detail"] = {"function": fresh[first][0] if first < len(fresh) else "(end)",
                                "fresh": fresh[first] if first < len(fresh) else None,
                                "selected": mine[first] if first < len(mine) else None}
        return record

    base = try_config("default", defines)
    base["equals_plain"] = facts(plain, file) == facts(full, file) if False else None
    row["configs"].append(base)
    names = candidates(full)[:max_flips]
    for macro in names:
        row["configs"].append(try_config(f"flip {macro}", flip(defines, macro)))
    extractable = sum(1 for r in row["configs"][1:] if r["result"] == "match")
    if extractable < 5:
        for a, b in itertools.combinations(names, 2):
            if extractable >= 5:
                break
            record = try_config(f"flip {a} {b}", flip(flip(defines, a), b))
            row["configs"].append(record)
            extractable += record["result"] == "match"
    row["default_equals_ordinary"] = facts(plain, file) == facts(select_config(full, defines, layers=[M.AST,
                                                                               M.CALL_LAYER]), file) \
        if base["result"] == "match" else False
    row["seconds"] = round(time.time() - started, 2)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: vscode-triview-samples and zlib")
    parser.add_argument("--max-flips", type=int, default=12)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args(argv)
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    names = args.corpus or ["vscode-triview-samples", "zlib"]
    jobs = [(n, f, manifest["corpora"][n], args.max_flips) for n in names for f in manifest["corpora"][n]["files"]]
    started = time.time()
    with multiprocessing.Pool(args.jobs) as pool:
        rows = pool.map(check_file, jobs, chunksize=1)
    total_bad = 0
    print(f"{'corpus':<26} {'files':>5} {'runs':>5} {'configs':>7} {'match':>5} {'mism.':>5} {'not ext.':>8} "
          f"{'n/a':>4} {'all lyr':>7} {'cfg-only':>8}")
    for name in names:
        mine = [r for r in rows if r["corpus"] == name]
        configs = [c for r in mine for c in r["configs"]]
        counts = Counter(c["result"] for c in configs)
        total_bad += counts["mismatch"] + sum(1 for r in mine if r["error"] or not r.get("default_equals_ordinary"))
        print(f"{name:<26} {len(mine):>5} {sum(r.get('runs', 0) for r in mine):>5} {len(configs):>7} "
              f"{counts['match']:>5} {counts['mismatch']:>5} {counts['not extractable']:>8} {counts['not analyzable']:>4} "
              f"{sum(1 for c in configs if c.get('all_layers')):>7} {sum(len(r['config_only']) for r in mine):>8}")
    print("(configs = tried configurations incl. the default; match / mism. = select_config vs re-preprocessing; "
          "not ext. = refused by select_config; n/a = the fresh build fails too (refused, as required); "
          "all lyr = also extractable with every layer incl. cfg/dfg)")
    for r in rows:
        if r["error"]:
            print(f"  ERROR {r['file']}: {r['error']}")
        if not r["error"] and not r.get("default_equals_ordinary"):
            print(f"  DEFAULT DIFFERS {r['file']}")
        for c in r["configs"]:
            if c["result"] == "mismatch":
                print(f"  MISMATCH {r['file']} [{c['label']}]: {json.dumps(c.get('detail'), ensure_ascii=False)[:500]}")
    print("\nfiles with fewer than 5 extractable configurations besides the default:")
    for r in rows:
        ok = sum(1 for c in r["configs"][1:] if c["result"] == "match")
        if ok < 5:
            tried = ", ".join(f"{c['label']}={c['result']}" for c in r["configs"][1:]) or "(no macro in conditions)"
            print(f"  {Path(r['file']).name}: {ok} — {tried[:400]}")
    print("\nnot extractable (reason):")
    for r in rows:
        for c in r["configs"]:
            if c["result"] in ("not extractable", "not analyzable"):
                print(f"  {Path(r['file']).name} [{c['label']}] {c['result']}: {c.get('reason', '')[:200]}"
                      + (f" / fresh: {c['fresh_error']}" if c.get("fresh_error") else ""))
    print("\nconfig_only_regions:")
    for r in rows:
        for region in r["config_only"]:
            print(f"  {Path(r['file']).name}: {region['file']}:{region['start_line']}-{region['end_line']} "
                  f"({region['condition']}): {region['reason'][:200]}")
    print(f"\nfiles: {len(rows)}  bad: {total_bad}  seconds: {time.time() - started:.1f}")
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
