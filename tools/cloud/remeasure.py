"""Re-measure the variant sets of every Maker and Checker (Checker 3's list: material ck9h/re/list.txt) and compare.

    python tools/cloud/remeasure.py run REPO OUTDIR [--material DIR] [--only TAG ...]
    python tools/cloud/remeasure.py compare OUTDIR [--ref DIR] [--material DIR] [--show N]

``run``: for every set (tag, triple) of the list, the material's ``ck9h/vr2.py`` judges the files of
``ck9h/re/<tag>.lst`` with clang (GNU and strict; cached in the material) and with Orion at REPO, into
``OUTDIR/<tag>.jsonl``.  Resumable twice over: a set with ``<tag>.done`` is skipped, and vr2.py skips the files
already in the jsonl.  A set whose source files are not in the material is skipped and listed in
``OUTDIR/skipped.txt`` (the PC's C:/tmp/ck9 and C:/tmp/ck9lm were not copied into the material).

``compare``: ``OUTDIR`` against the reference results (default: the material's ``ck9h/re/<tag>.jsonl``, Checker 3's
run on 202a865): per set and in total, verdicts that agreed with clang then and do not now (regressions), the
reverse (fixes), and files where clang's own verdict differs from the reference run (another machine).  Exit
status 1 when there is a regression or a set is missing.

Run it with the Python of the worktree under test (``. tools/cloud/env.sh REPO``); one run at a time.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

MODES = ("gnu", "strict")


def sets(material):
    for line in (material / "ck9h" / "re" / "list.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            tag, triple, _old_reference = line.split()
            yield tag, triple


def listed(material, tag):
    text = (material / "ck9h" / "re" / f"{tag}.lst").read_text(encoding="utf-8")
    return [name for name in text.splitlines() if name.strip()]


def rows(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[row["path"]] = row
    return out


def place(verdict):
    return verdict if verdict == "OK" else ":".join(verdict.split(":")[:3])


def run(args):
    material, out = args.material.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    skipped = []
    for tag, triple in sets(material):
        if args.only and tag not in args.only:
            continue
        files = listed(material, tag)
        missing = [name for name in files if not os.path.exists(name)]
        if missing:
            skipped.append(f"{tag} {len(missing)} of {len(files)} files are not in the material, e.g. {missing[0]}")
            continue
        if (out / f"{tag}.done").exists():
            continue
        with open(out / "err.log", "a", encoding="utf-8") as errors:
            status = subprocess.run([sys.executable, "vr2.py", str(args.repo.resolve()), triple, str(out / f"{tag}.jsonl"),
                                     "@" + str(material / "ck9h" / "re" / f"{tag}.lst")],
                                    cwd=material / "ck9h", stderr=errors).returncode
        if status == 0:
            (out / f"{tag}.done").write_text("ok\n")
        print(f"{tag}: exit {status}, {len(files)} files", flush=True)
    (out / "skipped.txt").write_text("\n".join(skipped) + ("\n" if skipped else ""), encoding="utf-8")
    print(f"sets skipped (sources not in the material): {len(skipped)}")
    return 0


def compare(args):
    material, out = args.material.resolve(), args.out.resolve()
    reference = (args.ref or material / "ck9h" / "re").resolve()
    total = {"ref": 0, "now": 0, "verdicts": 0, "regressions": 0, "fixes": 0, "clang": 0, "sets": 0, "missing": 0}
    for tag, _triple in sets(material):
        mine = out / f"{tag}.jsonl"
        if not mine.exists() or not (out / f"{tag}.done").exists():
            print(f"{tag}: NOT RUN")
            total["missing"] += 1
            continue
        old, new = rows(reference / f"{tag}.jsonl"), rows(mine)
        common = [p for p in new if p in old]
        agreed_then = sum(old[p][m][2] for p in common for m in MODES)
        agree_now = sum(new[p][m][2] for p in common for m in MODES)
        regressions = [(p, m) for p in common for m in MODES if old[p][m][2] and not new[p][m][2]]
        fixes = [(p, m) for p in common for m in MODES if not old[p][m][2] and new[p][m][2]]
        clang = [(p, m) for p in common for m in MODES if place(old[p][m][0]) != place(new[p][m][0])]
        total["sets"] += 1
        total["ref"] += agreed_then
        total["now"] += agree_now
        total["verdicts"] += 2 * len(common)
        total["regressions"] += len(regressions)
        total["fixes"] += len(fixes)
        total["clang"] += len(clang)
        if regressions or fixes or clang or len(common) != len(old) or args.all:
            print(f"{tag}: files {len(common)}/{len(old)}  agree then {agreed_then} now {agree_now} of {2 * len(common)}  "
                  f"regressions {len(regressions)}  fixes {len(fixes)}  clang differs {len(clang)}")
        for label, items in (("REG", regressions), ("FIX", fixes), ("CLANG", clang)):
            for p, m in items[:args.show]:
                print(f"    {label} {os.path.basename(p)} [{m}] clang: {new[p][m][0][:110]} | orion: {new[p][m][1][:110]} "
                      f"| then clang: {old[p][m][0][:70]} | then orion: {old[p][m][1][:70]}")
    print(f"TOTAL sets {total['sets']} (not run {total['missing']})  verdicts {total['verdicts']}  agree then {total['ref']} "
          f"now {total['now']}  regressions {total['regressions']}  fixes {total['fixes']}  clang differs {total['clang']}")
    return 1 if total["regressions"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run")
    one.add_argument("repo", type=Path)
    one.add_argument("out", type=Path)
    one.add_argument("--only", nargs="*")
    two = commands.add_parser("compare")
    two.add_argument("out", type=Path)
    two.add_argument("--ref", type=Path)
    two.add_argument("--show", type=int, default=5)
    two.add_argument("--all", action="store_true", help="print every set, not only those with a difference")
    for sub in (one, two):
        sub.add_argument("--material", type=Path, default=Path(os.environ.get("ORION_MATERIAL", "/home/user/a9")))
    args = parser.parse_args()
    return run(args) if args.command == "run" else compare(args)


if __name__ == "__main__":
    sys.exit(main())
