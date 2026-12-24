"""Driver shared by check_ts_ast.py and check_js_ast.py: whole-tree comparison with the reference parser.

Reference parsers (pinned in tools/conformance/package.json; run `npm ci` in tools/conformance first):
  * TypeScript / TSX / .d.ts: @typescript-eslint/typescript-estree 8.75.0 on TypeScript 5.9.3
    (loc, range, tokens, comment).  Files with a tsc syntax diagnostic are skipped, as in the earlier checks.
    Files for which typescript-estree throws although tsc has no syntax diagnostic are re-parsed with
    allowInvalidAST (typescript-estree adds checks of its own) and counted as "estree-strict".
  * JavaScript: acorn 8.14.1 (ecmaVersion 2024, locations, ranges).

Cases come from a JSON list of {name, source, path}, built by js_ast_cases.py (Test262, acorn) and
ts_ast_cases.py (the TypeScript test suites, compiler sources and libraries).
The run is resumable: every case's outcome is appended to the --state file, and a rerun skips what is there.

Usage:
  python tools/conformance/check_ts_ast.py CASES.json --state OUT.jsonl [--start N] [--end N] [--chunk 200]
  python tools/conformance/check_js_ast.py CASES.json --state OUT.jsonl [--goal script|module|commonjs|auto]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from estree_compare import Diffs, LineTable, compare_flat, compare_tree, revive  # noqa: E402

REQUIRED_MEMORY_GB = float(os.environ.get("ESTREE_MIN_FREE_GB", "6"))
SHOW = int(os.environ.get("ESTREE_SHOW", "40"))


def free_memory_gb():
    """Available physical memory, or None where it cannot be read."""
    try:
        with open("/proc/meminfo", encoding="ascii") as handle:      # Linux
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 2**20             # kB -> GB
    except OSError:
        pass
    try:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                        ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ave", ctypes.c_ulonglong)]
        status = Status()
        status.length = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.avail / 2**30
    except Exception:
        return None


def wait_for_memory(minimum):
    while True:
        free = free_memory_gb()
        if free is None or free >= minimum:
            return
        print(f"free memory {free:.1f} GB < {minimum} GB; waiting", flush=True)
        time.sleep(60)


def orion_tree(mode, case, goal):
    sys.path.insert(0, str(HERE.parents[1] / "src"))
    if mode == "ts":
        from orionparser.languages.typescript.pipeline import TypeScriptPipeline
        pipeline = TypeScriptPipeline(case["name"])
        pipeline.ast_shape = "estree"
        return pipeline.parse(case["source"])
    from orionparser.languages.javascript.pipeline import (
        JavaScriptCommonJSPipeline, JavaScriptModulePipeline, JavaScriptPipeline)
    pipeline = {"module": JavaScriptModulePipeline, "commonjs": JavaScriptCommonJSPipeline}.get(goal, JavaScriptPipeline)()
    pipeline.ast_shape = "estree"
    return pipeline.parse(case["source"])


def run_oracle(mode, cases_path, start, end, goal):
    command = ["node", str(HERE / "estree_oracle.cjs"), mode, str(cases_path), str(start), str(end)]
    if mode == "js":
        command.append(goal)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=HERE, bufsize=1 << 20)
    for line in process.stdout:
        try:
            yield json.loads(line)
        except RecursionError:
            # trees nested deeper than the C scanner allows (very long operator chains)
            sys.path.insert(0, str(HERE.parents[1] / "src"))
            from orionparser.graph.py_deep import loads_deep
            yield loads_deep(line.decode("utf-8"))
    process.wait()
    if process.returncode:
        raise SystemExit("oracle failed: " + process.stderr.read().decode("utf-8", "replace")[:2000])


def check_case(mode, case, reference, goal, limit):
    outcome = {"status": "compared"}
    if not reference["ok"]:
        outcome["status"] = "reference-rejects" if reference.get("diagnostics") or mode == "js" else "oracle-error"
        outcome["error"] = reference.get("error")
        return outcome
    if reference.get("diagnostics"):
        outcome["status"] = "reference-rejects"
        return outcome
    if reference.get("strictError"):
        outcome["estree_strict"] = reference["strictError"]
    outcome["locBad"] = reference["locBad"]
    oracle = revive(reference["ast"])
    source = case["source"]
    started = time.perf_counter()
    try:
        tree = orion_tree(mode, case, goal)
    except BaseException as error:  # noqa: BLE001 - reported as a result
        outcome["status"] = "orion-exception"
        outcome["error"] = f"{type(error).__name__}: {str(error)[:200]}"
        return outcome
    outcome["orion_seconds"] = round(time.perf_counter() - started, 4)
    table = LineTable(source)
    tree_diffs, token_diffs, comment_diffs = Diffs(limit), Diffs(limit), Diffs(limit)
    oracle_tokens = oracle.pop("tokens", [])
    oracle_comments = oracle.pop("comments", [])
    orion_tokens = tree.pop("tokens", None)
    orion_comments = tree.pop("comments", None)
    compare_tree(tree, oracle, tree_diffs, table)
    compare_flat("token", orion_tokens if orion_tokens is not None else [], oracle_tokens, token_diffs, table)
    compare_flat("comment", orion_comments if orion_comments is not None else [], oracle_comments, comment_diffs, table)
    outcome.update(nodes=tree_diffs.nodes, tokens=len(oracle_tokens), comments=len(oracle_comments))
    tree_kinds = collections.Counter(d["kind"] for d in tree_diffs.items)
    outcome["tree"] = tree_diffs.count
    outcome["token"] = token_diffs.count
    outcome["comment"] = comment_diffs.count
    # `range` and `loc` mismatches are reported separately from structure
    outcome["range"] = sum(1 for d in tree_diffs.items if d["kind"] in ("range", "loc"))
    outcome["items"] = tree_diffs.items + token_diffs.items + comment_diffs.items
    del tree_kinds
    return outcome


def load_state(path):
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            done[row["i"]] = row
    return done


def summarize(label, rows, total):
    status = collections.Counter(r["status"] for r in rows)
    compared = [r for r in rows if r["status"] == "compared"]
    nodes = sum(r.get("nodes", 0) for r in compared)
    tokens = sum(r.get("tokens", 0) for r in compared)
    comments = sum(r.get("comments", 0) for r in compared)
    tree = sum(r["tree"] for r in compared)
    token = sum(r["token"] for r in compared)
    comment = sum(r["comment"] for r in compared)
    files_bad = sum(1 for r in compared if r["tree"] or r["token"] or r["comment"])
    strict = sum(1 for r in compared if r.get("estree_strict"))
    loc_bad = sum(r.get("locBad", 0) for r in compared)
    seconds = sum(r.get("orion_seconds", 0) for r in compared)
    categories = collections.Counter()
    examples = {}
    for r in compared:
        for item in r.get("items", ()):
            key = (item["kind"], item["type"], item["key"])
            categories[key] += 1
            examples.setdefault(key, (f'{r["name"]}#{r["i"]}', item))
    print(f"\n== {label} ==")
    for key, count in categories.most_common(SHOW):
        name, item = examples[key]
        print(f"{count:6d} {key} e.g. {name}:{item['path']} orion={item['orion']} oracle={item['oracle']}")
    errors = collections.Counter()
    error_examples = {}
    for r in rows:
        if r["status"] in ("orion-exception", "oracle-error"):
            key = (r["status"], (r.get("error") or "")[:90])
            errors[key] += 1
            error_examples.setdefault(key, f'{r["name"]}#{r["i"]}')
    for key, count in errors.most_common(15):
        print(f"{count:6d} {key} e.g. {error_examples[key]}")
    print(f"status: {dict(status)}")
    print(f"RESULT {label}: files={len(rows)}/{total} compared={len(compared)} nodes={nodes} tokens={tokens} comments={comments} "
          f"files_with_mismatch={files_bad} tree_mismatch={tree} token_mismatch={token} comment_mismatch={comment} "
          f"orion_exceptions={status.get('orion-exception', 0)} reference_rejects={status.get('reference-rejects', 0)} "
          f"estree_strict_files={strict} oracle_loc_bad={loc_bad} orion_seconds={seconds:.1f}")
    return files_bad == 0 and not status.get("orion-exception") and not status.get("oracle-error")


def main(mode):
    """Run in a thread with a large stack: deep trees (long operator chains) recurse in json and in Orion."""
    import threading
    result = []
    for megabytes in (512, 256, 128, 64):
        try:
            threading.stack_size(megabytes * 1024 * 1024)
            break
        except ValueError:
            continue
    sys.setrecursionlimit(1_000_000)
    worker = threading.Thread(target=lambda: result.append(_main(mode)))
    worker.start()
    worker.join()
    raise SystemExit(result[0] if result else 1)


def _main(mode):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases")
    parser.add_argument("--state", required=True)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=10**9)
    parser.add_argument("--chunk", type=int, default=200)
    parser.add_argument("--limit", type=int, default=8, help="differences kept per kind and case")
    parser.add_argument("--goal", choices=("script", "module", "commonjs", "auto"), default="auto",
                        help="JavaScript source type: auto = script when acorn accepts it as a script, else module (a case may carry its own goal)")
    parser.add_argument("--keep-worktrees", action="store_true", help="do not drop cases under .claude/worktrees")
    parser.add_argument("--label")
    args = parser.parse_args()
    cases_path = Path(args.cases).resolve()
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    selected = [i for i, c in enumerate(cases) if args.keep_worktrees or ".claude" + os.sep + "worktrees" not in c.get("path", "")
                and ".claude/worktrees" not in c.get("path", "")]
    selected = [i for i in selected if args.start <= i < args.end]
    state_path = Path(args.state)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    done = load_state(state_path)
    todo = [i for i in selected if i not in done]
    print(f"{len(selected)} cases selected, {len(todo)} to do", flush=True)
    wait_for_memory(REQUIRED_MEMORY_GB)
    for start in range(0, len(todo), args.chunk):
        batch = todo[start:start + args.chunk]
        sub_path = state_path.with_suffix(".cases.json")
        sub_path.write_text(json.dumps([cases[i] for i in batch]), encoding="utf-8")
        results = {}
        for position, reference in enumerate(run_oracle(mode, sub_path, 0, len(batch), args.goal)):
            i = batch[position]
            case = cases[i]
            outcome = check_case(mode, case, reference, reference.get("goal") or args.goal, args.limit)
            outcome.update(i=i, name=case["name"])
            if reference.get("goal"):
                outcome["goal"] = reference["goal"]
            results[i] = outcome
        with state_path.open("a", encoding="utf-8") as handle:
            for i in batch:
                row = results.get(i) or {"i": i, "name": cases[i]["name"], "status": "oracle-error", "error": "no result"}
                handle.write(json.dumps(row) + "\n")
                done[i] = row
        print(f"  {min(start + args.chunk, len(todo))}/{len(todo)}", flush=True)
    rows = [done[i] for i in selected]
    ok = summarize(args.label or cases_path.stem, rows, len(selected))
    return 0 if ok else 1
