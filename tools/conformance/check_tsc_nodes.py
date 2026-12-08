"""Compare Orion's tree with tsc's own tree (not typescript-estree) for a file the estree reference cannot convert.

    python tools/conformance/check_tsc_nodes.py FILE.ts

tsc's identifiers, literals and interface/type/enum/class/function declarations (kind, start, end) are looked up
in Orion's ESTree: every tsc node needs an Orion node of the same estree type at the same start and (for literals
and declarations) the same end, and every Orion Identifier/Literal must exist in tsc's tree.  Used for
jsdocDisallowedInTypescript.ts, where typescript-estree itself throws.
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from orionparser.languages.typescript.pipeline import TypeScriptPipeline  # noqa: E402


def main(path):
    source = Path(path).read_text(encoding="utf-8")
    reference = json.loads(subprocess.check_output(["node", str(HERE / "tsc_nodes.cjs"), str(Path(path).resolve())], cwd=HERE))
    pipeline = TypeScriptPipeline(Path(path).name)
    pipeline.ast_shape = "estree"
    tree = pipeline.parse(source)
    found = set()
    # the token and comment lists are not tree nodes (a contextual keyword such as `number` is an Identifier *token*)
    stack = [{key: value for key, value in tree.items() if key not in ("tokens", "comments")}]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "type" in node and "range" in node:
                kind = node["type"]
                found.add((kind, node["range"][0], node["range"][1]))
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, (dict, list)))
    starts = {(k, s) for k, s, _ in found}
    missing = []
    for kind, start, end in reference["nodes"]:
        ok = ((kind, start) in starts) if kind in ("Identifier", "PrivateIdentifier") else ((kind, start, end) in found)
        if not ok:
            missing.append((kind, start, end, source[start:end][:40]))
    extra = [(k, s, e) for k, s, e in found if k in ("Identifier", "Literal") and (k, s) not in {(a, b) for a, b, _ in reference["nodes"]}]
    print(f"{path}: tsc diagnostics={reference['diagnostics']}, tsc nodes={len(reference['nodes'])}, "
          f"missing in Orion={len(missing)}, Orion Identifier/Literal not in tsc={len(extra)}")
    for item in missing[:10]:
        print("  missing", item)
    for item in extra[:10]:
        print("  extra", item)
    return 0 if not missing and not extra else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
