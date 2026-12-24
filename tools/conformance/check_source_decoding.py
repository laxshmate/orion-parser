#!/usr/bin/env python3
"""Compare ``core.encoding.read_file`` before and after a change, and with a plain UTF-8 reading, on real files.

Nothing is parsed.  For every source file of each set the script records what UTF-8 (BOM removed) reads, what
``read_file`` of the revision ``--before`` returns and what the working tree's ``read_file`` returns.  It fails when

* a file that is valid UTF-8 is not read as UTF-8 by the current ``read_file``, or
* a file that is not valid UTF-8 is read differently than before.

The second is a report to look at, not necessarily a defect: a change of the fallback may intend it.

    python tools/conformance/check_source_decoding.py --state DIR [--before REV] [--jdk "$ORION_JDK"]

A set whose ``DIR/<set>.json`` exists is not read again (delete DIR, or the file, to run it again after a change).
The sets come from the environment of ``tools/cloud/env.sh``; a set whose input is missing is reported as skipped.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import tarfile
import types
import zipfile
from collections.abc import Iterator
from pathlib import Path

from orionparser.core.encoding import read_file

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
C_FAMILY = (".c", ".h", ".i", ".cpp", ".hpp", ".cc", ".hh", ".cxx", ".hxx", ".ii")
SOURCE = SCRIPT + C_FAMILY + (".java", ".py")


class _Bytes:
    """What ``read_file`` needs of a path, for a member of an archive."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    def read_bytes(self) -> bytes:
        return self.raw


def _before(rev: str):
    source = subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:src/orionparser/core/encoding.py"],
                            check=True, capture_output=True, text=True).stdout
    module = types.ModuleType("encoding_before")
    exec(compile(source, f"{rev}:encoding.py", "exec"), module.__dict__)
    return module.read_file


def _tree(root: Path, suffixes: tuple[str, ...], skip: tuple[str, ...] = ()) -> Iterator[tuple[str, bytes]]:
    for folder, folders, files in os.walk(root):
        folders[:] = sorted(f for f in folders if f not in skip)
        for name in sorted(files):
            path = Path(folder, name)
            if name.lower().endswith(suffixes) and path.is_file():
                yield str(path.relative_to(root)), path.read_bytes()


def _tar(path: Path, suffixes: tuple[str, ...], under: tuple[str, ...] = ()) -> Iterator[tuple[str, bytes]]:
    with tarfile.open(path, "r|*") as archive:
        for member in archive:
            name = member.name.split("/", 1)[-1]
            if member.isfile() and name.lower().endswith(suffixes) and (not under or name.startswith(under)):
                yield name, archive.extractfile(member).read()


def _zip(path: Path, suffixes: tuple[str, ...]) -> Iterator[tuple[str, bytes]]:
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if name.endswith(suffixes):
                yield name, archive.read(name)


def _compare(files: Iterator[tuple[str, bytes]], before) -> dict:
    import chardet

    total = 0
    rows = []
    for name, raw in files:
        total += 1
        try:
            utf8 = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            utf8 = None
        old = before(_Bytes(raw))
        new = read_file(_Bytes(raw))
        if utf8 is None or old != utf8 or new != old:
            rows.append({"file": name, "utf8": utf8 is not None, "detected": str(chardet.detect(raw)["encoding"]),
                         "bom": raw[:4].hex() if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw[:3] == b"\xef\xbb\xbf"
                         else "", "nul": b"\0" in raw, "before_is_utf8": utf8 is not None and old == utf8,
                         "after_is_utf8": utf8 is not None and new == utf8, "changed": new != old})
    return {"total": total, "rows": rows}


def main() -> int:
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--before", default="ad45e643")
    parser.add_argument("--c-corpus", default=env("ORION_C_CORPUS"))
    parser.add_argument("--test262", default=env("ORION_TEST262_TGZ"))
    parser.add_argument("--ts-src", default=env("ORION_TS_SRC_TGZ"))
    parser.add_argument("--projects", default=env("ORION_JS_CORPUS") and env("ORION_JS_CORPUS") + "/projects")
    parser.add_argument("--jdk", default=env("ORION_JDK"))
    args = parser.parse_args()

    sets = {
        "repo-tests": (ROOT / "tests", lambda p: _tree(p, SOURCE, ("__pycache__",))),
        "c-corpus": (args.c_corpus and Path(args.c_corpus), lambda p: _tree(p, C_FAMILY, ("downloads",))),
        "test262": (args.test262 and Path(args.test262), lambda p: _tar(p, (".js",))),
        "typescript": (args.ts_src and Path(args.ts_src),
                       lambda p: _tar(p, SCRIPT + (".json",), ("tests/cases/", "src/"))),
        "js-projects": (args.projects and Path(args.projects),
                        lambda p: _tree(p, SCRIPT, ("node_modules", ".git"))),
        "jdk-src": (args.jdk and Path(args.jdk, "lib", "src.zip"), lambda p: _zip(p, (".java",))),
    }
    args.state.mkdir(parents=True, exist_ok=True)
    before = _before(args.before)
    failed = False
    for label, (path, files) in sets.items():
        if not path or not path.exists():
            print(f"{label}: skipped (no input)")
            continue
        out = args.state / f"{label}.json"
        if out.exists():
            result = json.loads(out.read_text(encoding="utf-8"))
        else:
            result = _compare(files(path), before)
            part = out.with_suffix(".part")
            part.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            part.replace(out)
        rows = result["rows"]
        legacy = [r for r in rows if not r["utf8"]]
        misread = [r for r in rows if r["utf8"] and not r["before_is_utf8"]]
        wrong = [r for r in rows if r["utf8"] and not r["after_is_utf8"]]
        moved = [r for r in legacy if r["changed"]]
        print(f"{label}: {result['total']} files; UTF-8 misread before {len(misread)}, after {len(wrong)}; "
              f"not UTF-8 {len(legacy)} (read differently now: {len(moved)}); "
              f"changed {sum(r['changed'] for r in rows)}")
        for title, group in (("misread before", misread), ("not UTF-8", legacy)):
            for key, count in sorted(collections.Counter(
                    (r["detected"], r["bom"][:4], r["nul"]) for r in group).items()):
                print(f"    {title}: detected={key[0]} bom={key[1] or '-'} nul={key[2]}: {count}")
        for r in (wrong + moved)[:20]:
            print(f"    FAIL {r['file']} ({r['detected']})")
        failed = failed or bool(wrong or moved)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
