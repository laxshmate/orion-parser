"""Derive, from reference trees, the attributes every node of a type always has and their usual value.

    python tools/conformance/gen_estree_defaults.py ts CASES.json [CASES2.json ...] > defaults.json

For each node type: keys present on every instance seen, with the most frequent value when it is a
constant (false / [] / null / a string).  The result is the starting table of
src/orionparser/languages/typescript/estree_defaults.py (reviewed by hand; the whole-tree check is the judge).
"""
import collections
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    mode = sys.argv[1]
    seen = collections.Counter()
    keys = collections.defaultdict(collections.Counter)
    values = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for cases_path in sys.argv[2:]:
        count = len(json.loads(Path(cases_path).read_text(encoding="utf-8")))
        for start in range(0, count, 300):
            process = subprocess.run(["node", str(HERE / "estree_oracle.cjs"), mode, cases_path, str(start), str(start + 300)],
                                     capture_output=True, cwd=HERE)
            for line in process.stdout.decode("utf-8").split(chr(10)):
                if not line:
                    continue
                row = json.loads(line)
                if not row.get("ok") or row.get("diagnostics"):
                    continue
                stack = [row["ast"]]
                while stack:
                    node = stack.pop()
                    if isinstance(node, list):
                        stack.extend(n for n in node if isinstance(n, (dict, list)))
                    elif isinstance(node, dict):
                        kind = node.get("type")
                        if kind is not None:
                            seen[kind] += 1
                            for k, v in node.items():
                                if k in ("range", "type"):
                                    continue
                                keys[kind][k] += 1
                                if v is None or isinstance(v, (bool, str, int)) or v == []:
                                    values[kind][k][json.dumps(v)] += 1
                        stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    table = {}
    for kind, total in seen.items():
        entry = {}
        for k, n in keys[kind].items():
            if n != total:
                continue
            counter = values[kind][k]
            if not counter:
                continue
            top, top_count = counter.most_common(1)[0]
            if top_count / total >= 0.5 and top in ("false", "[]", "null") or (top_count == total and top.startswith('"')):
                entry[k] = json.loads(top)
        table[kind] = {"count": total, "always": sorted(k for k, n in keys[kind].items() if n == total), "defaults": entry,
                       "keys": sorted(keys[kind])}
    json.dump(table, sys.stdout, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
