"""Orion's builtin checks on the ARM targets against Clang (spec §12.17.1): acceptance and the first error's place.

    PYTHONUTF8=1 python tools/conformance/check_c_target_builtins.py [FILE …]   # default: tests/conformance/c_target_builtins/

Every file runs with Clang ``--target=aarch64-linux-gnu`` and ``--target=armv8a-linux-gnueabihf`` (-std=c17
-fgnu-keywords) and with Orion's GNU mode under ``ORION_CLANG_TARGET`` set to the same target (the builtin names,
the AArch64 SVE types and the argument checks of c_builtin_args.py are the target's).  The x86-64 side is in
check_c_pedantic.py.  Exit code 1 on a difference.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CASES = HERE.parents[1] / "tests" / "conformance" / "c_target_builtins"
TARGETS = {"aarch64-linux-gnu": "aarch64-linux-gnu", "armv8a-linux-gnueabihf": "arm-linux-gnueabihf"}
ORION = r'''
import re, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
p = Path(sys.argv[1])
try:
    build_c_graph(analyze_c_unit(p, include_dirs=[p.parent], root=p.parent), root=p.parent)
    print("accepts")
except Exception as error:
    m = re.search(r":(\d+):(\d+): (.*)", str(error).splitlines()[0])
    print(f"{m[1]}:{m[2]} {m[3]}" if m else "crash " + str(error)[:200])
'''


def clang(path, target):
    run = subprocess.run(["clang", f"--target={target}", "-std=c17", "-fgnu-keywords", "-fsyntax-only",
                          "-fno-caret-diagnostics", "-fno-color-diagnostics", str(path)], capture_output=True, text=True)
    for line in run.stderr.splitlines():
        m = re.match(r".*?:(\d+):(\d+): (?:fatal )?error: (.*)", line)
        if m:
            return f"{m[1]}:{m[2]} {m[3]}"
    return "accepts"


def orion(path, target):
    run = subprocess.run([sys.executable, "-c", ORION, str(path), str(HERE.parents[1] / "src")], capture_output=True,
                         text=True, env=dict(os.environ, ORION_CLANG_TARGET=target, PYTHONUTF8="1"))
    return run.stdout.strip() or "crash " + run.stderr[-200:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path)
    files = parser.parse_args(argv).files or sorted(CASES.glob("*.c"))
    differences = 0
    for path in files:
        for clang_target, orion_target in TARGETS.items():
            theirs, ours = clang(path, clang_target), orion(path, orion_target)
            if theirs.split(" ")[0] != ours.split(" ")[0]:
                differences += 1
                print(f"  DIFF   {path.name} {clang_target}: clang {theirs[:90]} | orion {ours[:90]}")
    print(f"files: {len(files)}  runs: {2 * len(files)}  differences: {differences}")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
