"""Run the whole test suite one test file at a time, resumably, and add the results up.

    python tools/cloud/pytest_chunks.py STATE_DIR [--tree DIR] [--summary] [-- PYTEST ARGS]

The suite takes hours (tests/conformance runs the conformance checks) and a background command of a cloud
session is cut after at most two hours.  Each ``tests/**/test_*.py`` runs as its own ``python -m pytest`` with a
JUnit file ``STATE_DIR/<name>.xml`` and its output in ``<name>.log``; a file whose ``<name>.done`` exists is
skipped, so the same command continues where it stopped.  ``--summary`` only adds up what is there.

The total (passed / skipped / failed / errors) is the sum over the files: the same tests as one ``pytest`` run.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


def summarize(state, files):
    total = {"passed": 0, "skipped": 0, "failed": 0, "errors": 0}
    missing, bad, skip_reasons = [], [], {}
    for name in files:
        report = state / (name + ".xml")
        if not (state / (name + ".done")).exists() or not report.exists():
            missing.append(name)
            continue
        for case in ET.parse(report).getroot().iter("testcase"):
            label = f"{case.get('classname')}::{case.get('name')}"
            if case.find("failure") is not None:
                total["failed"] += 1
                bad.append("FAILED " + label)
            elif case.find("error") is not None:
                total["errors"] += 1
                bad.append("ERROR " + label)
            elif case.find("skipped") is not None:
                total["skipped"] += 1
                reason = (case.find("skipped").get("message") or "").strip()
                skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
            else:
                total["passed"] += 1
    return total, missing, bad, skip_reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("state", type=Path)
    parser.add_argument("--tree", type=Path, default=Path.cwd(), help="the repository to test (default: here)")
    parser.add_argument("--summary", action="store_true")
    args, rest = parser.parse_known_args()
    tree = args.tree.resolve()
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    tests = sorted(p.relative_to(tree).as_posix() for p in (tree / "tests").rglob("test_*.py"))
    names = {t: t[len("tests/"):-3].replace("/", "__") for t in tests}
    extra = [a for a in rest if a != "--"]
    if not args.summary:
        for test in tests:
            name = names[test]
            if (state / (name + ".done")).exists():
                continue
            started = time.time()
            with open(state / (name + ".log"), "w", encoding="utf-8") as log:
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                                      "--junitxml", str(state / (name + ".xml")), test, *extra],
                                     cwd=tree, stdout=log, stderr=subprocess.STDOUT)
            (state / (name + ".done")).write_text(f"{run.returncode} {time.time() - started:.0f}s\n")
            print(f"{test}: exit {run.returncode}, {time.time() - started:.0f}s", flush=True)
    total, missing, bad, skip_reasons = summarize(state, [names[t] for t in tests])
    for line in bad:
        print(line)
    print("skip reasons:")
    for reason, count in sorted(skip_reasons.items(), key=lambda item: -item[1]):
        print(f"  {count:4d}  {reason[:200]}")
    if missing:
        print(f"not run yet: {len(missing)} files: {' '.join(missing[:8])}{' …' if len(missing) > 8 else ''}")
    print(f"TOTAL ({len(tests) - len(missing)}/{len(tests)} files): {total['passed']} passed, {total['skipped']} skipped, "
          f"{total['failed']} failed, {total['errors']} errors")
    return 1 if missing or total["failed"] or total["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
