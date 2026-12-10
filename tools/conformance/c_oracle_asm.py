"""Add the GNU asm facts to the stored corpus oracle (``<root>/oracle/<corpus>/….json``).

    PYTHONUTF8=1 python tools/conformance/c_oracle_asm.py [--jobs 2] [--corpus NAME …] [--check]

check_c_graph compares, per function, the asm statements (``asm``) and the file-scope asm of the origin file
(``file_asm``) with what c_clang_oracle records (spec §12.1.2); an oracle JSON written before those keys existed
counts as a mismatch there.  This runs clang again on every accepted ``.i`` with the flags of the tier stored in
the JSON (c_clang_oracle.CLANG_FLAGS, now with -fgnu-keywords, plus LENIENT_FLAGS for the lenient tier) and,
only if clang still accepts it and the function names, calls and counts are the stored ones, writes ``asm``,
``file_asm`` and ``flags`` into the JSON (every other key, e.g. ``macro_calls``, is kept).  A file where they are
not the same is reported and left alone.  ``--check``: report only.  Exit code 1 if any file was not updated.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))


def one(job):
    import c_clang_oracle as oracle
    ipath, opath, origin, check_only = job
    stored = json.loads(Path(opath).read_text(encoding="utf-8"))
    if not stored.get("accepted"):
        return opath, "skipped (clang rejected it)", 0
    extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else []
    fresh = oracle.run(str(ipath), origin, extra_flags=extra)
    if not fresh["accepted"]:
        return opath, "NOT UPDATED: clang now rejects it: " + str(fresh["diagnostics"][:1]), 0
    old = [(f["name"], f["calls"], f["counts"]) for f in stored["functions"]]
    new = [(f["name"], f["calls"], f["counts"]) for f in fresh["functions"]]
    if old != new:
        return opath, "NOT UPDATED: functions / calls / counts differ from the stored oracle", 0
    asm = sum(len(f["asm"]) for f in fresh["functions"]) + len(fresh["file_asm"])
    if not check_only:
        for function, again in zip(stored["functions"], fresh["functions"]):
            function["asm"] = again["asm"]
        stored["file_asm"] = fresh["file_asm"]
        stored["flags"] = list(oracle.CLANG_FLAGS) + list(extra)
        temporary = Path(str(opath) + ".tmp")
        temporary.write_text(json.dumps(stored, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(opath)
    return opath, "updated" if not check_only else "checked", asm


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    import check_c_graph as check
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("clang_target"):
        os.environ["ORION_CLANG_TARGET"] = manifest["clang_target"]
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    jobs = []
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            if file not in pp["files"]:
                continue
            jobs.append((str(check.i_path(name, corpus, file)), str(check.oracle_path(name, corpus, file)),
                         corpus["origin_markers"][file], args.check))
    big = [j for j in jobs if os.path.getsize(j[0]) > 2_000_000]
    small = [j for j in jobs if j not in big]
    with multiprocessing.Pool(args.jobs, maxtasksperchild=20) as pool:
        results = pool.map(one, small, chunksize=4)
    results += [one(j) for j in big]
    bad = [r for r in results if r[1].startswith("NOT")]
    for path, status, _ in bad:
        print(f"  {path}: {status}")
    print(f"oracle files: {len(results)}  {'checked' if args.check else 'updated'}: "
          f"{sum(1 for r in results if r[1] in ('updated', 'checked'))}  skipped (rejected): "
          f"{sum(1 for r in results if r[1].startswith('skipped'))}  not updated: {len(bad)}  "
          f"asm statements found: {sum(r[2] for r in results)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
