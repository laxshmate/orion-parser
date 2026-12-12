"""Orion's dfg against reaching definitions on Clang's CFG, over generated functions (audit9 D9; spec §6.3, §12.6).

    python tools/conformance/check_c_dataflow.py [--seeds 1 2 3] [--count 300] [--strict] [--show 5]

Each generated function (c_dfg_oracle.Shapes: definitions and reads inside `&&`, `||`, `?:`, GNU `?:`, `!`, `,`,
loop conditions, statement expressions (as statements and as operands, in arms of `?:` and on the right of `&&` / `||`), call arguments; operands Clang folds; noreturn calls; early returns) is
compiled by clang -analyze -analyzer-checker=debug.DumpCFG and analyzed by Orion; the pairs (definition, read)
of the marked locals must be equal (c_dfg_oracle).  GNU mode by default, ``--strict`` the strict mode (no GNU
extensions in the shapes).  Exit code 1 on a difference.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))

import c_dfg_oracle as oracle  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--show", type=int, default=5)
    args = parser.parse_args(argv)
    if not shutil.which("clang"):
        print("clang is missing")
        return 2
    programs = pairs = 0
    bad = []
    with tempfile.TemporaryDirectory() as work:
        for seed in args.seeds:
            for index in range(args.count):
                text = oracle.generated(seed, index, gnu=not args.strict)
                clang, orion = oracle.compare_text(text, work, gnu=not args.strict)
                programs += 1
                pairs += len(clang)
                if clang != orion:
                    bad.append((seed, index, sorted(clang - orion), sorted(orion - clang), text))
    for seed, index, clang_only, orion_only, text in bad[:args.show]:
        print(f"=== seed {seed} #{index}: clang only {clang_only} Orion only {orion_only}\n{text}")
    print(f"{'strict' if args.strict else 'GNU'}: functions {programs}, definition-read pairs {pairs}, "
          f"differing functions {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
