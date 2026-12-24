"""Build the case lists check_ts_ast.py compares.

    python tools/conformance/ts_ast_cases.py GROUP TYPESCRIPT-5.9.3.tgz TypeScript-5.9.3-source.tar.gz OUT.json

GROUP:
    conformance     tests/cases/conformance of the source archive
    compiler-tests  tests/cases/compiler of the source archive
    compiler        src/compiler of the source archive
    lib             lib.*.d.ts and the public API declaration (typescript.d.ts) of the npm package

The files and their units are the ones check_typescript.py reads (a fixture is split at its `@filename`
directives; only .ts / .tsx / .cts / .mts units are kept).  The reference decides which of them are valid: a unit
with a syntax diagnostic falls out as "reference-rejects".  Both archives are checked against check_typescript.py's
digests.  The order of the list is that of the archive, so a --state file stays valid when the list is rebuilt.
"""
import json
import sys
from pathlib import Path

from check_typescript import COMPILER_SHA, SOURCE_SHA, check_pin, source_cases

GROUPS = {"conformance": ".", "compiler-tests": "compiler-tests", "compiler": "compiler", "lib": "lib"}


def build(group, compiler_archive, source_archive):
    selections = [GROUPS[group]] + (["compiler-api"] if group == "lib" else [])
    cases = []
    for selection in selections:
        archive = compiler_archive if group == "lib" else source_archive
        for case in source_cases(archive, selection):
            cases.append({"name": case["name"], "path": f"{group}/{case['file']}", "source": case["source"]})
    return cases


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] not in GROUPS:
        raise SystemExit(__doc__)
    group, compiler_archive, source_archive, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    check_pin(compiler_archive, COMPILER_SHA)
    check_pin(source_archive, SOURCE_SHA)
    cases = build(group, compiler_archive, source_archive)
    out.write_text(json.dumps(cases), encoding="utf-8")
    print(group, len(cases), "cases")
