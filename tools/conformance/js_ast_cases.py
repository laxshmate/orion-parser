"""Build the case lists check_js_ast.py compares.

    python tools/conformance/js_ast_cases.py test262 TEST262.tgz OUT.json
    python tools/conformance/js_ast_cases.py acorn ACORN-8.14.1.tgz OUT.json

test262: every test/**/*.js of the tarball (fixtures excluded), with the goal its metadata asks for (`module` flag);
the reference decides which of them are valid, so negative tests simply fall out as "reference-rejects".
acorn: the files of the distribution package that are JavaScript.
The node_modules sample is the list written by the survey (a JSON list of {name, path, source}); pass it to
check_js_ast.py directly.
"""
import json
import re
import sys
import tarfile
from pathlib import Path

FLAGS = re.compile(r"flags:\s*\[([^\]]*)\]")


def read(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def test262(archive):
    cases = []
    with tarfile.open(archive) as package:
        for member in package:
            if not member.isfile() or not member.name.endswith(".js"):
                continue
            parts = member.name.split("/")
            if "test" not in parts or "_FIXTURE" in member.name or member.name.endswith("_FIXTURE.js"):
                continue
            source = read(package.extractfile(member).read())
            flags = FLAGS.search(source)
            module = bool(flags and "module" in flags.group(1))
            cases.append({"name": parts[-1], "path": member.name, "source": source, "goal": "module" if module else "auto"})
    return sorted(cases, key=lambda c: c["path"])


def acorn(archive):
    cases = []
    with tarfile.open(archive) as package:
        for member in package:
            if member.isfile() and member.name.endswith((".js", ".mjs", ".cjs")):
                cases.append({"name": member.name.rsplit("/", 1)[-1], "path": member.name,
                              "source": read(package.extractfile(member).read()),
                              "goal": "module" if member.name.endswith(".mjs") else "auto"})
    return sorted(cases, key=lambda c: c["path"])


if __name__ == "__main__":
    kind, archive, out = sys.argv[1:4]
    cases = {"test262": test262, "acorn": acorn}[kind](archive)
    Path(out).write_text(json.dumps(cases), encoding="utf-8")
    print(kind, len(cases), "cases")
