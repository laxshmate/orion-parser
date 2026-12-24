"""Add up what tools/cloud/attacks.sh wrote.

    python tools/cloud/attacks_summary.py OUTDIR [--ref OTHER_OUTDIR] [--show]

Per set and target: files, how many have Clang's verdict and place (GNU / strict), for Checker 4's sets also how many of
those have another message, false rejections and acceptances, and the files over the time limit.  ``--ref``: the files
that agreed in OTHER_OUTDIR and do not here (regressions) and the other way round; ``--show`` lists them.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def rows(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        out[Path(row["path"]).name] = row
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--ref", type=Path)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    worse = better = 0
    for part in ("ck3", "ck4"):
        for path in sorted((args.out / part).glob("*.jsonl")):
            data = rows(path)
            line = f"{part} {path.stem:28} files {len(data):5}"
            for mode in ("gnu", "strict"):
                verdicts = [row[mode] for row in data.values()]
                agree = sum(1 for v in verdicts if v[2])
                line += f"  {mode} {agree}"
                if part == "ck4":
                    other = sum(1 for v in verdicts if v[2] and not v[3])
                    false_reject = sum(1 for v in verdicts if v[0] == "OK" and v[1] != "OK")
                    false_accept = sum(1 for v in verdicts if v[0] != "OK" and v[1] == "OK")
                    slow = sum(1 for v in verdicts if v[1] == "TIMEOUT")
                    line += f" (message differs {other}, false rejections {false_reject}, false acceptances {false_accept}, timeouts {slow})"
                else:
                    line += " [" + " ".join(sorted(n for n, row in data.items() if not row[mode][2])) + "]"
            print(line)
            if args.ref and (args.ref / part / path.name).exists():
                before = rows(args.ref / part / path.name)
                for mode in ("gnu", "strict"):
                    lost = sorted(n for n in data if n in before and before[n][mode][2] and not data[n][mode][2])
                    won = sorted(n for n in data if n in before and not before[n][mode][2] and data[n][mode][2])
                    worse += len(lost)
                    better += len(won)
                    if lost or won:
                        print(f"    {mode}: agreed before and not now {len(lost)}, the other way {len(won)}")
                    if args.show:
                        for n in lost:
                            print(f"      LOST {n}: clang {data[n][mode][0]!r} orion {data[n][mode][1]!r}")
    if args.ref:
        print(f"TOTAL against {args.ref}: agreed before and not now {worse}, the other way {better}")


if __name__ == "__main__":
    main()
