"""Check that a graph read from the cache equals a freshly built one (spec §12.10).

    python tools/conformance/check_c_cache.py [--corpus zlib]

For every file of the corpus (from its .c, with the manifest's -I/-D and the GCC version override): build
into an empty cache folder, read it back (must be a hit), build again without the cache, and compare the
two graphs: the same nodes with the same attributes, the same edges (as a multiset) with the same
attributes, the same graph metadata (the ``cache`` entry aside).  Then one header of each unit is touched
with the same content and a new mtime (must still hit), and edited (must miss).  Exit code 1 on any
difference.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]


def signature(g):
    nodes = {n: json.dumps(d, sort_keys=True, default=str) for n, d in g.nodes(data=True)}
    edges = Counter((u, v, json.dumps(d, sort_keys=True, default=str)) for u, v, d in g.edges(data=True))
    meta = json.dumps({k: v for k, v in g.graph.items() if k != "cache"}, sort_keys=True, default=str)
    return nodes, edges, meta


def compare(a, b):
    na, ea, ma = signature(a)
    nb, eb, mb = signature(b)
    problems = []
    if set(na) != set(nb):
        problems.append(f"nodes: {len(set(na) - set(nb))} only cached, {len(set(nb) - set(na))} only fresh")
    changed = [n for n in set(na) & set(nb) if na[n] != nb[n]]
    if changed:
        problems.append(f"{len(changed)} nodes with other attributes, e.g. {changed[0]}")
    if ea != eb:
        problems.append(f"edges differ: {sum((ea - eb).values())} only cached, {sum((eb - ea).values())} only fresh")
    if ma != mb:
        problems.append("graph metadata differs")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default="zlib")
    args = parser.parse_args(argv)
    from orionparser.graph.cache import load_or_build

    corpus = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["corpora"][args.corpus]
    options = dict(include_dirs=corpus["include_dirs"], defines=OVERRIDE + corpus["defines"],
                   undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"])
    failures = 0
    failed_files = 0
    rows = []
    with tempfile.TemporaryDirectory() as work:
        cache = Path(work) / "cache"
        for file in corpus["files"]:
            started = time.perf_counter()
            try:
                built = load_or_build(file, cache_dir=cache, **options)
                read = load_or_build(file, cache_dir=cache, **options)
                fresh = load_or_build(file, use_cache=False, **options)
                problems = compare(read, fresh) + compare(built, fresh)
            except Exception as error:      # Orion's side broke on this file: report it, go on with the others
                print(f"FAILED {file}: {type(error).__name__}: {error}"[:400].replace("\n", " "), flush=True)
                failed_files += 1
                continue
            if not read.graph["cache"]["hit"]:
                problems.append("second load was not a hit")
            rows.append((Path(file).name, read.number_of_nodes(), read.number_of_edges(),
                         read.graph["cache"]["seconds"], problems))
            failures += bool(problems)
        # header edits on a copy of the corpus headers would change the corpus: done on a scratch copy
        scratch = Path(work) / "scratch"
        scratch.mkdir()
        (scratch / "h.h").write_text("int helper(int);\nint aa;\n", encoding="utf-8")
        try:
            (scratch / "m.c").write_text('#include "h.h"\nint m(void) { return helper(1); }\n', encoding="utf-8")
            first = load_or_build(scratch / "m.c", root=scratch, cache_dir=cache)
            stat = (scratch / "h.h").stat()
            os.utime(scratch / "h.h", ns=(stat.st_atime_ns, stat.st_mtime_ns + 7_000_000_000))
            touched = load_or_build(scratch / "m.c", root=scratch, cache_dir=cache)
            # same size, `helper` still declared (an undeclared call is an error in C99 and later, as in clang)
            (scratch / "h.h").write_text("int helper(int);\nint ab;\n", encoding="utf-8")
            os.utime(scratch / "h.h", ns=(stat.st_atime_ns, stat.st_mtime_ns))
            edited = load_or_build(scratch / "m.c", root=scratch, cache_dir=cache)
        except Exception as error:      # Orion's side broke on the scratch unit
            print(f"FAILED header scratch unit: {type(error).__name__}: {error}"[:400].replace("\n", " "), flush=True)
            failed_files += 1
            first = touched = edited = None

    print(f"{'file':<16} {'nodes':>7} {'edges':>7} {'load s':>7}  result")
    for name, nodes, edges, seconds, problems in rows:
        print(f"{name:<16} {nodes:>7} {edges:>7} {seconds:>7}  {'same' if not problems else '; '.join(problems)}")
    header_checks = [] if first is None else [
        ("first build is a miss", first.graph["cache"]["hit"] is False),
        ("touched header (same content, new mtime) still hits", touched.graph["cache"]["hit"] is True),
        ("edited header (same size, old mtime) misses", edited.graph["cache"]["hit"] is False)]
    for label, ok in header_checks:
        print(f"{label:<55} {'ok' if ok else 'FAILED'}")
        failures += not ok
    print(f"files: {len(rows)}  differences: {failures}" + (f"  failed files: {failed_files}" if failed_files else ""))
    return 1 if failures or failed_files else 0


if __name__ == "__main__":
    sys.exit(main())
