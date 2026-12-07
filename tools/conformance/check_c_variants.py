"""Check the all-branch graph against re-preprocessing, node by node and edge by edge (spec §12.12).

    PYTHONUTF8=1 python tools/conformance/check_c_variants.py [--corpus NAME …] [--max-flips 12]
    PYTHONUTF8=1 python tools/conformance/check_c_variants.py --cases     # tests/conformance/c_variants/

The contract of ``select_config``: the graph it returns equals the graph built from the file preprocessed
with those definitions — the same node IDs with the same attributes, the same edges (as a multiset) with the
same attributes.  For every file:

  1. ``build_all_variants`` makes the all-branch graph;
  2. configurations: corpus files — the default one, each macro of the conditions of the file and its user
     headers flipped alone, then pairs while fewer than 5 configurations besides the default were
     extractable; ``--cases`` files — every combination of the macros named on their ``// MACROS:`` line
     (with each value of ``// VALUES:`` if any);
  3. each configuration is taken with ``select_config`` (all layers) and compared with the graph built
     afresh.  A configuration ``select_config`` refuses is "refused" with its reason; one the fresh build
     cannot analyze either is "n/a" (and must have been refused).

Printed: counts per corpus, every difference (file, configuration, node or edge, attribute, both values),
the refusals by reason, ``config_only_regions`` (distinct regions and the total over translation units).
Exit code 1 on any difference.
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
CASES = HERE.parents[1] / "tests" / "conformance" / "c_variants"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
WORD = re.compile(r"[A-Za-z_]\w*")
NOT_MACROS = {"defined", "__GNUC__", "__GNUC_MINOR__", "__GNUC_PATCHLEVEL__", "__STDC__", "__STDC_VERSION__",
              "__cplusplus", "__has_include", "__has_attribute", "__has_builtin"}


def differences(selected, fresh, limit=20):
    """[(what, where, attribute, selected value, fresh value)] — empty when the graphs are equal."""
    out = []
    for node in sorted(set(selected.nodes) | set(fresh.nodes)):
        if node not in selected:
            out.append(("node", node, "*", "(none)", fresh.nodes[node].get("kind")))
        elif node not in fresh:
            out.append(("node", node, "*", selected.nodes[node].get("kind"), "(none)"))
        else:
            a, b = selected.nodes[node], fresh.nodes[node]
            for key in sorted(set(a) | set(b)):
                if a.get(key) != b.get(key):
                    out.append(("node", node, key, a.get(key), b.get(key)))
        if len(out) >= limit:
            return out

    def edges(g):
        return Counter(json.dumps([u, v, d], sort_keys=True, default=str) for u, v, d in g.edges(data=True))
    ea, eb = edges(selected), edges(fresh)
    for item in sorted((ea - eb).elements())[:limit]:
        out.append(("edge", item[:200], "*", "selected only", ""))
    for item in sorted((eb - ea).elements())[:limit]:
        out.append(("edge", item[:200], "*", "", "fresh only"))
    keys = ("language", "schema", "main_file", "tu", "root", "source", "files", "provenance")
    for key in keys:
        if selected.graph.get(key) != fresh.graph.get(key):
            out.append(("graph", key, key, selected.graph.get(key), fresh.graph.get(key)))
    return out[:limit]


def corpus_configs(full, defines, max_flips):
    names = []
    for meta in full.graph["variants"]["groups"].values():
        if meta.get("status") == "include guard":
            continue
        for branch in meta["branches"]:
            for name in WORD.findall(branch["condition"]):
                if name not in NOT_MACROS and name not in names:
                    names.append(name)

    def flip(defs, name):
        if any(d.split("=")[0] == name for d in defs):
            return [d for d in defs if d.split("=")[0] != name]
        return list(defs) + [name]
    singles = [(f"flip {n}", flip(defines, n)) for n in names[:max_flips]]
    pairs = [(f"flip {a} {b}", flip(flip(defines, a), b)) for a, b in itertools.combinations(names[:max_flips], 2)]
    return [("default", list(defines))] + singles, pairs


def case_configs(path):
    head = path.read_text(encoding="utf-8").split("\n")[:3]
    macros, values = [], []
    for line in head:
        m = re.match(r"// MACROS: (.*)", line)
        if m:
            macros = m.group(1).split()
        m = re.match(r"// VALUES: (.*)", line)
        if m:
            values = m.group(1).split()
    out = []
    for r in range(len(macros) + 1):
        for comb in itertools.combinations(macros, r):
            for value in [None] + values:
                defs = list(comb) + ([value] if value else [])
                out.append((" ".join(defs) or "default", defs))
    return out


def check_file(job):
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.variants import NotExtractable, build_all_variants, select_config
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, settings, mode, max_flips = job
    defines = settings["defines"]
    common = {k: v for k, v in settings.items() if k != "defines"}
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

    def try_config(label, defs):
        record = {"label": label, "defines": defs}
        try:
            fresh = build_c_graph(analyze_c_unit(file, defines=defs, **common), root=common["root"])
        except ValueError as error:
            fresh = None
            record["fresh_error"] = str(error).splitlines()[0][:160]
        try:
            selected = select_config(full, defs)
        except NotExtractable as error:
            record["result"] = "n/a" if fresh is None else "refused"
            record["reason"] = error.reasons[0][:240]
            return record
        if fresh is None:
            record["result"] = "different"
            record["diffs"] = [("graph", "*", "*", "select_config returned a graph", "the fresh build fails")]
            return record
        diffs = differences(selected, fresh)
        record["result"] = "equal" if not diffs else "different"
        record["diffs"] = diffs
        return record

    if mode == "cases":
        for label, defs in case_configs(Path(file)):
            row["configs"].append(try_config(label, defs))
    else:
        firsts, pairs = corpus_configs(full, defines, max_flips)
        for label, defs in firsts:
            row["configs"].append(try_config(label, defs))
        extracted = sum(1 for c in row["configs"][1:] if c["result"] == "equal")
        for label, defs in pairs:
            if extracted >= 5:
                break
            record = try_config(label, defs)
            row["configs"].append(record)
            extracted += record["result"] == "equal"
    row["seconds"] = round(time.time() - started, 2)
    return row


def reason_kind(text):
    for pattern, kind in (("枝の中の #define", "枝の #define/#include が後続に影響"), ("この枝では解析できない", "枝が解析できない"),
                          ("#error", "#error"), ("枝の外に新しいノード", "枝の外の構造が変わる"),
                          ("枝の外のノードが消える", "枝の外の構造が変わる"), ("枝の外のノードの親が変わる", "枝の外の構造が変わる"),
                          ("include guard", "include guard の外し"), ("システムヘッダ", "システムヘッダの条件が変わる"),
                          ("到達しない", "既定では到達しない条件"), ("コマンドラインのマクロ", "コードに展開される -D の値"),
                          ("同じ流れ", "cfg/dfg: 2 グループが同じ流れを変える"), ("同じ変数", "dfg: 2 グループが同じ変数"),
                          ("書き換える", "2 グループが同じ属性を変える"),
                          ("宣言する名前", "2 グループが名前でつながる (宣言と使用)"),
                          ("定義を変えるマクロ", "2 グループがマクロでつながる (定義と使用)"), ("前処理できない", "構成が前処理できない"),
                          ("複数回取り込まれる", "2 回取り込まれるヘッダ"), ("解析の上限", "解析の上限")):
        if pattern in text:
            return kind
    return "その他"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: vscode-triview-samples and zlib")
    parser.add_argument("--cases", action="store_true", help="the cases of tests/conformance/c_variants/")
    parser.add_argument("--max-flips", type=int, default=12)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--show", type=int, default=40)
    args = parser.parse_args(argv)
    jobs = []
    if args.cases:
        for path in sorted(CASES.glob("*.c")):
            jobs.append(("c_variants", str(path), {"defines": [], "root": str(CASES)}, "cases", 0))
    else:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        for name in args.corpus or ["vscode-triview-samples", "zlib"]:
            corpus = manifest["corpora"][name]
            settings = {"defines": OVERRIDE + list(corpus["defines"]), "include_dirs": corpus["include_dirs"],
                        "undefines": [d.split("=")[0] for d in OVERRIDE], "root": corpus["root"]}
            jobs += [(name, f, settings, "corpus", args.max_flips) for f in corpus["files"]]
    started = time.time()
    with multiprocessing.Pool(args.jobs) as pool:
        rows = pool.map(check_file, jobs, chunksize=1)
    bad = 0
    print(f"{'corpus':<26} {'files':>5} {'runs':>5} {'configs':>7} {'equal':>5} {'differ':>6} {'refused':>7} {'n/a':>4}")
    for name in dict.fromkeys(r["corpus"] for r in rows):
        mine = [r for r in rows if r["corpus"] == name]
        counts = Counter(c["result"] for r in mine for c in r["configs"])
        bad += counts["different"] + sum(1 for r in mine if r["error"])
        print(f"{name:<26} {len(mine):>5} {sum(r.get('runs', 0) for r in mine):>5} "
              f"{sum(len(r['configs']) for r in mine):>7} {counts['equal']:>5} {counts['different']:>6} "
              f"{counts['refused']:>7} {counts['n/a']:>4}")
    print("(equal = select_config gives the graph built afresh, every node, edge and attribute; refused = "
          "NotExtractable with a reason; n/a = the configuration cannot be built at all, and was refused)")
    shown = 0
    for r in rows:
        if r["error"]:
            print(f"  ERROR {r['file']}: {r['error']}")
        for c in r["configs"]:
            if c["result"] == "different":
                for d in c["diffs"]:
                    if shown < args.show:
                        print(f"  DIFF {Path(r['file']).name} [{c['label']}] {d[0]} {str(d[1])[:120]} {d[2]}: "
                              f"selected={str(d[3])[:80]} fresh={str(d[4])[:80]}")
                    shown += 1
    print("\nrefused, by reason:")
    reasons = Counter(reason_kind(c["reason"]) for r in rows for c in r["configs"] if c["result"] in ("refused", "n/a"))
    for kind, count in reasons.most_common():
        print(f"  {count:5}  {kind}")
    if args.cases:
        print("\nper case (configurations: equal / refused / n/a):")
        for r in rows:
            counts = Counter(c["result"] for c in r["configs"])
            refused = "; ".join(f"[{c['label']}] {c['reason'][:90]}" for c in r["configs"] if c["result"] == "refused")
            print(f"  {Path(r['file']).name:<26} {counts['equal']:>2} / {counts['refused']:>2} / {counts['n/a']:>2}"
                  + (f"   {refused[:300]}" if refused else ""))
    else:
        few = [r for r in rows if sum(1 for c in r["configs"][1:] if c["result"] == "equal") < 5]
        print("\nfiles with fewer than 5 configurations besides the default taken from the all-branch graph:")
        for r in few:
            tried = ", ".join(f"{c['label']}={c['result']}" for c in r["configs"][1:]) or "(no macro in conditions)"
            print(f"  {Path(r['file']).name}: {tried[:300]}")
    regions = [(r["file"], region) for r in rows for region in r["config_only"]]
    distinct = {(g["file"], g["start_line"], g["end_line"], g["condition"]) for _, g in regions}
    print(f"\nconfig_only_regions: {len(distinct)} distinct regions, {len(regions)} over all translation units")
    by_reason = Counter()
    seen = set()
    for _, g in regions:
        key = (g["file"], g["start_line"], g["end_line"], g["condition"])
        if key in seen:
            continue
        seen.add(key)
        by_reason[reason_kind(g["reason"])] += 1
    for kind, count in by_reason.most_common():
        print(f"  {count:5}  {kind}")
    print(f"\nfiles: {len(rows)}  differences: {bad}  seconds: {time.time() - started:.1f}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
