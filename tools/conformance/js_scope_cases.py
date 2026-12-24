"""The case files of tests/conformance/js_scope_cases (JavaScript names, spec §6).

    python tools/conformance/js_scope_cases.py OUT.json                  # the case list check_js_names.py reads
    python tools/conformance/js_scope_cases.py OUT.json js_graph_cases   # the one check_js_graph.py reads (spec §5)

A case is ``//# name goal`` and the lines up to the next one.  There are no expected answers in the files: the
references give them (check_js_names.py: V8's bytecode and eslint-scope; check_js_scopes.py: V8 running the case).
"""
import json
from pathlib import Path
import sys

FOLDER = Path(__file__).resolve().parents[2] / "tests" / "conformance" / "js_scope_cases"


def read_cases(folder=FOLDER):
    cases = []
    for path in sorted(folder.glob("*.txt")):
        current = None
        for line in path.read_text(encoding="utf-8").removesuffix("\n").split("\n"):
            if line.startswith("//# "):
                name, goal = line[4:].split()
                current = {"name": f"{path.stem}/{name}", "path": path.name, "goal": goal, "source": ""}
                cases.append(current)
            else:
                current["source"] += line + "\n"
    names = [c["name"] for c in cases]
    assert len(set(names)) == len(names), "two cases of one name"
    return cases


if __name__ == "__main__":
    cases = read_cases(FOLDER.with_name(sys.argv[2]) if len(sys.argv) > 2 else FOLDER)
    Path(sys.argv[1]).write_text(json.dumps(cases), encoding="utf-8")
    print(len(cases), "cases")
