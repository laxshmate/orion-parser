"""Check the recorded macro origin of calls against Clang (docs/specs/c-property-graph-spec.md §4, §12.8).

    PYTHONUTF8=1 python tools/conformance/check_c_macro_origin.py [--jobs 3] [--corpus NAME …] [--show 20]
                                                                  [--no-write]

Definition (fixed before the implementation):
  * a direct call "comes from a macro expansion" when the first location of the CallExpr (Clang's
    ``range.begin``, else ``loc``) is a macro location (it has ``expansionLoc``);
  * its expansion line is the line of that ``expansionLoc`` (the outermost invocation, in the file of the
    function: there are no ``#line`` directives in the corpus, so presumed = actual);
  * its spelling place is the file and line of ``spellingLoc`` (inside a ``#define`` or in an argument);
  * "argument" is ``isMacroArgExpansion`` of the ``expansionLoc`` (the innermost expansion is an argument).
Orion: the Call nodes counted by check_c_graph.facts_from_graph (same order) with a non-empty
``macro_stack``; expansion line = ``line``, spelling = ``spelling_file``/``spelling_line``, argument =
``from_arg``.  Per function, the list of (callee, expansion line, spelling file, spelling line, argument)
must be identical.

The .i given to Clang in the other checks carries no macro information, so here Clang preprocesses the
.c itself, with GNU cpp's predefined macros and the target profile's sysroot (c_clang_oracle.run_source:
-undef -nostdinc, a forced include with the profile's macros, the -U/-D of the corpus .i and
stdc-predef.h).  Guard: Clang's function names, calls and counts from the .c must equal the stored .i
oracle; a file where they do not is "not comparable" with the reason (never counted as a match).
Orion analyzes the .c with the built-in preprocessor (provenance "recorded").  The result is written into
the oracle JSON as ``macro_calls`` per function (other keys unchanged) unless --no-write.
Exit code 1 on any mismatch or any file not comparable.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]


def _norm(path, sysroot):
    """A comparable spelling of a file: /usr/... for the sysroot, a normalized Windows path otherwise."""
    if path is None or str(path).startswith("<"):
        return path
    text = str(path).replace("\\", "/")
    root = str(sysroot).replace("\\", "/").rstrip("/")
    if text.lower().startswith(root.lower() + "/"):
        return text[len(root):]
    if text.startswith("/"):
        return text
    return os.path.normcase(os.path.abspath(text)).replace("\\", "/")


def clang_side(job, work):
    import c_clang_oracle as oracle
    name, file, opath, corpus = job
    stored = json.loads(Path(opath).read_text(encoding="utf-8"))
    extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else ()
    options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in OVERRIDE] + \
        [("D", d) for d in corpus["defines"]]
    result = oracle.run_source(file, str(TARGET), include_dirs=corpus["include_dirs"], options=options,
                               extra_flags=extra, work=work)
    if not result["accepted"]:
        diag = (result["diagnostics"] or [{"message": "rejected"}])[0]
        return stored, None, f"clang が .c を受理しない: {diag.get('file', '')}:{diag.get('line', '')}: {diag['message']}"
    mine = [(f["name"], f["calls"], f["counts"]) for f in result["functions"]]
    theirs = [(f["name"], f["calls"], f["counts"]) for f in stored["functions"]]
    if mine != theirs:
        first = next((i for i, (a, b) in enumerate(zip(mine, theirs)) if a != b), min(len(mine), len(theirs)))
        where = theirs[first][0] if first < len(theirs) else "(end)"
        return stored, None, f"clang の .c の解析が .i の正解と違う (関数 {where} から)"
    sysroot = result["sysroot"]
    per_function = []
    for function in result["functions"]:
        found = []
        for callee, origin in zip(function["calls"], function["origins"]):
            if origin is None:
                continue
            (efile, eline), (sfile, sline), is_arg = origin
            if sfile == "<scratch space>":
                sline = None        # a token made by ##: only the "file" is comparable
            found.append([callee, eline, _norm(sfile, sysroot), sline, is_arg])
        per_function.append(found)
    return stored, per_function, None


def orion_side(job):
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, opath, corpus = job
    unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=OVERRIDE + corpus["defines"],
                          undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"])
    if unit.provenance != "recorded":
        raise ValueError(f"provenance is {unit.provenance}, not recorded")
    g = build_c_graph(unit, root=corpus["root"])
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    sysroot = unit.recorded.tool.profile.sysroot
    facts = check.facts_from_graph(g, corpus["origin_markers"][file])
    out = []
    for function in facts or ():
        found = []
        for node in function["call_nodes"]:
            d = g.nodes[node]
            if not d.get("macro_stack"):
                continue
            spelled = paths.get(d["spelling_file"], d["spelling_file"])
            pasted = d["spelling_file"] == "<scratch space>"
            found.append([d.get("callee_name") or "", d["line"], _norm(spelled, sysroot),
                          None if pasted else d["spelling_line"], bool(d["from_arg"])])
        out.append((function["name"], function["calls"], found))
    return out


def check_one(job):
    started = time.time()
    name, file, opath, corpus = job
    row = {"corpus": name, "file": file, "mismatches": [], "macro_calls": 0, "not_comparable": None}
    with tempfile.TemporaryDirectory() as work:
        try:
            stored, expected, reason = clang_side(job, work)
        except Exception as error:      # clang failed to run, JSON broken …
            row["not_comparable"] = f"clang: {type(error).__name__}: {error}"[:300]
            return row
    if reason is not None:
        row["not_comparable"] = reason
        return row
    try:
        actual = orion_side(job)
    except Exception as error:
        row["mismatches"].append(("*", "orion", "", f"{type(error).__name__}: {error}"[:300]))
        return row
    if [a[0] for a in actual] != [f["name"] for f in stored["functions"]]:
        row["mismatches"].append(("*", "functions", [f["name"] for f in stored["functions"]], [a[0] for a in actual]))
        return row
    for function, (fname, calls, found), want in zip(stored["functions"], actual, expected):
        # the callee names are clang's (Orion's names were checked by check_c_graph); Orion's Call has
        # callee_name: compare the full records
        want_named = [[c, line, sf, sl, arg] for c, line, sf, sl, arg in want]
        found_named = [[c if c else "?", line, sf, sl, arg] for c, line, sf, sl, arg in found]
        row["macro_calls"] += len(want)
        if want_named != found_named:
            row["mismatches"].append((fname, "macro calls", want_named, found_named))
        function["macro_calls"] = want_named
    row["write"] = (opath, stored)
    row["seconds"] = round(time.time() - started, 2)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append")
    parser.add_argument("--file", action="append", help="only this .c (substring)")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--show", type=int, default=20)
    parser.add_argument("--no-write", action="store_true", help="do not add macro_calls to the oracle JSON")
    args = parser.parse_args(argv)
    import check_c_graph as check
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    jobs, excluded = [], defaultdict(int)
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            if args.file and not any(f in file for f in args.file):
                continue
            if file not in pp["files"]:
                excluded[name] += 1
                continue
            opath = check.oracle_path(name, corpus, file)
            if not json.loads(opath.read_text(encoding="utf-8"))["accepted"]:
                excluded[name] += 1
                continue
            jobs.append((name, file, str(opath), corpus))
    started = time.time()
    big = [j for j in jobs if os.path.getsize(j[1]) > 2_000_000]
    small = [j for j in jobs if j not in big]
    results = []
    if args.jobs > 1 and len(small) > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=20) as pool:
            results += pool.map(check_one, small, chunksize=2)
    else:
        results += [check_one(j) for j in small]
    results += [check_one(j) for j in big]
    if not args.no_write:
        for row in results:
            if "write" in row and not row["mismatches"]:
                path, data = row["write"]
                Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"target profile: {TARGET}")
    print(f"{'corpus':<30} {'files':>5} {'match':>5} {'mism.':>5} {'n/c':>4} {'excl.':>5} {'macro calls':>11}")
    order = [n for n in manifest["corpora"] if not args.corpus or n in args.corpus]
    total_bad = 0
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows:
            continue
        match = sum(1 for r in rows if not r["mismatches"] and not r["not_comparable"])
        bad = sum(1 for r in rows if r["mismatches"])
        nc = sum(1 for r in rows if r["not_comparable"])
        total_bad += bad + nc
        print(f"{name:<30} {len(rows):>5} {match:>5} {bad:>5} {nc:>4} {excluded[name]:>5} "
              f"{sum(r['macro_calls'] for r in rows):>11}")
    shown = 0
    for row in results:
        for m in row["mismatches"]:
            if shown < args.show:
                print(f"  MISMATCH {row['file']}: {m[0]} {m[1]}\n      clang: {json.dumps(m[2], ensure_ascii=False)[:400]}"
                      f"\n      orion: {json.dumps(m[3], ensure_ascii=False)[:400]}")
            shown += 1
    for row in results:
        if row["not_comparable"]:
            print(f"  NOT COMPARABLE {row['file']}: {row['not_comparable']}")
    print(f"files: {len(results)}  mismatching files: {sum(1 for r in results if r['mismatches'])}  "
          f"not comparable: {sum(1 for r in results if r['not_comparable'])}  "
          f"macro calls: {sum(r['macro_calls'] for r in results)}  seconds: {time.time() - started:.1f}")
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
