"""Small per-construct regression corpus checked against Clang (tests/conformance/c_cases/).

    python tools/conformance/check_c_cases.py            # compare with expected.json, print a table
    python tools/conformance/check_c_cases.py --write    # (re)write expected.json from the current result

Each ``*.c`` is preprocessed (GNU cpp, same GCC-version override as fetch_c_corpus.CPP_FLAGS),
checked by the Clang oracle (strict, then lenient), turned into a graph, and compared exactly as
check_c_graph.py does.  The outcome of a file is one of:

  match           every function compared and equal (``not_comparable`` lists skipped functions)
  mismatch        a difference (never expected: the test fails)
  orion-rejects   Clang accepts it, Orion does not parse it (the reason is recorded)
  clang-rejects   Clang rejects it in both tiers (not compared)

Exit code 1 on a mismatch, or when a file's row differs from expected.json (result, tier, reasons for
"not comparable"): a function that silently became "not comparable" is a regression too.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]   # fetch_c_corpus.CPP_FLAGS


def available():
    import shutil
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    if not shutil.which("clang"):
        return False
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


def run_case(path, work):
    import c_clang_oracle as oracle
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph, validate_graph
    from orionparser.languages.c.preprocess import select_preprocessor
    from orionparser.languages.c.source_map import analyze_c_unit

    path = Path(path)
    tool = select_preprocessor()
    try:
        text = tool.run(path, standard="c17", dialect="c", include_dirs=[path.parent], defines=OVERRIDE,
                        undefines=[d.split("=")[0] for d in OVERRIDE])
    except ValueError as error:
        return {"result": "preprocess-fails", "reason": str(error).splitlines()[0][:200]}
    ipath = Path(work) / (path.stem + ".i")
    ipath.write_text(text, encoding="utf-8", newline="\n")
    res = oracle.run_tiered(str(ipath), str(path))
    if not res["accepted"]:
        diag = (res["diagnostics"] or [{"message": "rejected"}])[0]["message"]
        return {"result": "clang-rejects", "tier": res["tier"], "reason": diag[:160]}
    row = {"tier": res["tier"], "functions": len(res["functions"])}
    try:
        graph = build_c_graph(analyze_c_unit(ipath, root=path.parent), root=path.parent)
    except ValueError as error:
        row.update(result="orion-rejects", reason=str(error).splitlines()[0][:200])
        return row
    actual = check.facts_from_graph(graph, str(path))
    if actual is None:
        row.update(result="mismatch", mismatches=[["*", "origin", str(path), "no File node"]])
        return row
    skipped = []
    mismatches = check.compare(res["functions"], actual, skipped)
    problems = validate_graph(graph)
    if mismatches or problems:
        row.update(result="mismatch", mismatches=[list(map(str, m)) for m in mismatches][:10], problems=problems[:3])
    else:
        row["result"] = "match"
    if skipped:
        row["not_comparable"] = {name: reasons for name, reasons in skipped}
    return row


def run_all(cases=CASES):
    with tempfile.TemporaryDirectory() as work:
        return {path.name: run_case(path, work) for path in sorted(Path(cases).glob("*.c"))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected.json from this run")
    args = parser.parse_args(argv)
    if not available():
        print("clang or a C preprocessor is missing")
        return 2
    results = run_all()
    expected_file = CASES / "expected.json"
    expected = json.loads(expected_file.read_text(encoding="utf-8")) if expected_file.exists() else {}
    from collections import Counter
    print(f"{'file':28} {'tier':8} {'funcs':>5}  result")
    for name, row in results.items():
        extra = row.get("reason") or (", ".join(f"{f}: {'; '.join(r)}" for f, r in row.get("not_comparable", {}).items()))
        print(f"{name:28} {row.get('tier', '-'):8} {row.get('functions', '-'):>5}  {row['result']}"
              + (f"  [{extra}]" if extra else "") + ("" if expected.get(name) in (None, row) else "  (CHANGED)"))
        for m in row.get("mismatches", []):
            print(f"      {m}")
    counts = Counter(row["result"] for row in results.values())
    reasons = Counter(r for row in results.values() for rs in row.get("not_comparable", {}).values() for r in rs)
    print(f"\ntotal {len(results)}: {dict(counts)}")
    for reason, count in reasons.items():
        print(f"  not comparable: {count} functions — {reason}")
    if args.write:
        expected_file.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {expected_file}")
    changed = [name for name, row in results.items() if not args.write and name in expected and expected[name] != row]
    if changed:
        print(f"  changed from expected.json: {len(changed)} — {', '.join(changed[:10])}")
    return 1 if counts.get("mismatch") or changed else 0


if __name__ == "__main__":
    sys.exit(main())
