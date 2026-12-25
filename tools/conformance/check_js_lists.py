"""``orion-parser list`` and ``analyze`` of JavaScript files against acorn's tree (spec §14.1, §14.2).

    python tools/conformance/check_js_lists.py CASES.json --state OUT.jsonl [--jobs 2] [--step N] [--formats N]
    python tools/conformance/check_js_lists.py --report OUT.jsonl [OUT2.jsonl …]

CASES.json as for check_js_graph.py.  Every file acorn accepts is written to a folder (``.mjs`` for a module, ``.cjs``
for CommonJS, ``.js`` with ``--source-type script`` for a script) and given to the command line, in this process:

* ``list --kind all --format json``: the rows are the ones js_graph_oracle.cjs counts in acorn's tree (functions,
  classes, globals, imports, exports, calls: position, names, scope and the columns of COLUMNS; the counts of ``refs``
  are not compared);
* every N-th file (--formats, default 10): every kind in every format has the same rows;
* ``analyze``: exit code 0, and its functions, calls, classes, imports and exports are the same as the lists';
* a file acorn rejects as well as Orion: ``list`` and ``analyze`` end with exit code 1 and a message.

Resumable; exit code 1 when anything differs.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import io
import json
import multiprocessing
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

from check_js_graph import ask  # noqa: E402
from check_js_names import load  # noqa: E402

KINDS = ("functions", "classes", "globals", "imports", "exports", "calls")
COLUMNS = {
    "functions": ("name", "qualname", "func_kind", "scope", "params", "async", "generator", "static"),
    "classes": ("name", "qualname", "scope", "bases", "methods", "fields"),
    "globals": ("name", "decl_kind"),
    "imports": ("name", "imported", "module", "statement", "scope", "origin"),
    "exports": ("name", "local", "module", "statement"),
    "calls": ("callee", "call_kind", "optional", "conditional", "caller"),
}
BREAK = re.compile("\r\n|[\n\r\u2028\u2029]")


def run(argv):
    """(exit code, stdout, stderr) of the command line."""
    from orionparser.cli import main

    out, err = io.BytesIO(), io.BytesIO()
    streams = [io.TextIOWrapper(b, encoding="utf-8", errors="surrogatepass", newline="\n") for b in (out, err)]
    saved, sys.argv = sys.argv, ["orion-parser", *map(str, argv)]
    code = 0
    try:
        with contextlib.redirect_stdout(streams[0]), contextlib.redirect_stderr(streams[1]):
            try:
                main()
            except SystemExit as error:
                code = error.code if isinstance(error.code, int) else 0 if error.code is None else 1
    finally:
        sys.argv = saved
    for stream in streams:
        stream.flush()
    return code, out.getvalue().decode("utf-8", "surrogatepass"), err.getvalue().decode("utf-8", "surrogatepass")


def place(source, offset):
    before = source.encode("utf-16-le", "surrogatepass")[:2 * offset].decode("utf-16-le", "surrogatepass")
    parts = BREAK.split(before)
    return len(parts), len(parts[-1]) + 1


def excerpt(text):
    return re.sub(r"\s+", " ", text[:480]).strip()[:120]


def unnumbered(name):
    """A qualname without the ``#2`` that tells apart functions of one name."""
    return re.sub(r"#\d+(?=\.|$)", "", name)


def expected(lists, source):
    """{kind: sorted rows of (line, col, *COLUMNS)}"""
    out = {}
    for kind, rows in lists.items():
        found = []
        for row in rows:
            row = dict(row)
            if kind in ("functions", "classes"):
                row["name"] = row["name"] or "(anonymous)"
            for key in ("params", "bases"):
                if key in row:
                    row[key] = [excerpt(text) for text in row[key]]
            if kind == "imports":
                module = row["module"]
                row["origin"] = None if module is None else "builtin" if row["builtin"] else "relative" if re.match(
                    r"(\.\.?)?/|\.\.?$", module) else "package-imports" if module[:1] == "#" else "external"
            found.append((*place(source, row["start"]), *(cell(row[c], c) for c in COLUMNS[kind])))
        out[kind] = sorted(found)
    return out


def cell(value, column):
    if column in ("qualname", "scope", "caller"):
        value = unnumbered(value)
    return json.dumps(value)


ROW_KIND = {"function": "functions", "method": "functions", "class": "classes", "global": "globals",
            "import": "imports", "export": "exports", "call": "calls"}


def printed(rows):
    out = {kind: [] for kind in KINDS}
    for row in rows:
        kind = ROW_KIND[row["kind"]]
        out[kind].append((row["line"], row["col"], *(cell(row[c], c) for c in COLUMNS[kind])))
    return {kind: sorted(found) for kind, found in out.items()}


def table(text, fmt):
    """The rows of a printed table as lists of cells, header first."""
    if fmt == "markdown":
        lines = [line for line in text.split("\n") if line]
        rows = [[c.replace("\\|", "|") for c in re.split(r"(?<!\\) \| ", line[2:-2])] for line in lines]
        return rows[:1] + rows[2:]
    if fmt == "tsv":
        return [line.split("\t") for line in text.split("\n")[:-1]]
    csv.field_size_limit(10**9)
    return list(csv.reader(io.StringIO(text, newline="")))


def compare(case, answer, folder, formats):
    problems, note = [], collections.Counter()

    def problem(what, detail):
        note["bad:" + what] += 1
        if len(problems) < 8:
            problems.append([what, str(detail)[:500]])
    source = case["source"]
    goal = answer["goal"] if answer["ok"] else "script"
    path = Path(folder) / ("case" + {"module": ".mjs", "commonjs": ".cjs"}.get(goal, ".js"))
    path.write_bytes(source.encode("utf-8", "surrogatepass"))
    how = ["--source-type", goal]
    code, out, err = run(["list", path, "--kind", "all", *how])
    if not answer["ok"]:
        # (a file Orion's parser accepts is check_js_ast.py's business)
        status = "rejected" if code == 1 and not out and err.startswith("[FAIL]") and run(
            ["analyze", path, *how])[0] == 1 else "accepted"
        note["rejected files: " + status] += 1
        return {"note": dict(note), "problems": problems, "status": "rejected"}
    if code or err:
        problem("exit", f"list: {code} {err[:300]}")
        return {"note": dict(note), "problems": problems, "status": "compared"}
    rows = json.loads(out)
    mine, theirs = printed(rows), expected(answer["lists"], source)
    for kind in KINDS:
        note["rows: " + kind] += len(theirs[kind])
        if mine[kind] != theirs[kind]:
            a, b = collections.Counter(theirs[kind]), collections.Counter(mine[kind])
            problem(kind, f"acorn only {list((a - b))[:2]}, list only {list((b - a))[:2]}")
    if any(row["file"] != path.name for row in rows):
        problem("file", "the file of a row")
    if formats:
        for kind in (*KINDS, "all"):
            part = [r for r in rows if kind == "all" or ROW_KIND[r["kind"]] == kind]
            for fmt in ("json", "csv", "tsv", "markdown"):
                code, out, err = run(["list", path, "--kind", kind, "--format", fmt, *how])
                note["formats"] += 1
                if code or err:
                    problem("format", f"{kind} {fmt}: exit code {code} {err[:200]}")
                elif fmt == "json":
                    if json.loads(out) != part:
                        problem("format", f"{kind}: not the rows of --kind all")
                else:
                    shown = table(out, fmt)
                    names = [str(r["name"] or "").replace("\n", " ") for r in part]
                    if len(shown) != len(part) + 1 or [
                            r[0].replace("\n", " ") for r in shown[1:]] != [n.replace("\t", " ") if fmt == "tsv" else n
                                                                             for n in names]:
                        problem("format", f"{kind} {fmt}: {len(shown) - 1} rows for {len(part)}")
    code, out, err = run(["analyze", path, *how])
    if code or err:
        problem("exit", f"analyze: {code} {err[:300]}")
    else:
        found = json.loads(out)
        tree, symbols = found["call_tree"], found["symbols"]
        by_kind = collections.defaultdict(list)
        for row in rows:
            by_kind[ROW_KIND[row["kind"]]].append(row)
        same = {
            "functions": (tree["functions"], [r["qualname"] for r in by_kind["functions"]]),
            "calls": (tree["calls"], [[r["caller"], r["callee"]] for r in by_kind["calls"] if r["callee"] != "<expr>"]),
            "call_details": ([(d["line"], d["col"], d["call_kind"]) for d in tree["call_details"]],
                             [(r["line"], r["col"], r["call_kind"]) for r in by_kind["calls"]]),
            **{kind: ([(s["name"], s["line"]) for s in symbols[kind]], [(r["name"], r["line"]) for r in by_kind[kind]])
               for kind in ("classes", "imports", "exports")}}
        for what, (a, b) in same.items():
            if a != b:
                problem("analyze", f"{what}: {str(a)[:200]} for {str(b)[:200]}")
        variables = {(s["name"], s["line"]) for s in symbols["variables"] if s["scope"] == "<module>"}
        if not {(r["name"], r["line"]) for r in by_kind["globals"]} <= variables:
            problem("analyze", "a global that is no variable")
        if found["goal"] != goal or found["data_flow"]["flows"] or set(found["unavailable"]) != {"call_targets", "flows"}:
            problem("analyze", "goal / unavailable")
    return {"note": dict(note), "problems": problems, "status": "compared"}


def check_chunk(job):
    numbers, cases, work, formats = job
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for number, case, answer in zip(numbers, cases, ask(cases, work)):
            base = {"i": number, "name": case["name"]}
            try:
                rows.append({**base, **compare(case, answer, folder, formats and number % formats == 0)})
            except Exception as error:  # noqa: BLE001 - a result of the check
                import traceback
                rows.append({**base, "status": "exception", "problems": [["exception", f"{type(error).__name__}: {error}"[:300]]],
                             "note": {"bad:exception": 1}, "trace": traceback.format_exc()[-600:]})
    return rows


def _worker(job):
    out = []
    thread = threading.Thread(target=lambda: out.append(check_chunk(job)))
    thread.start()
    thread.join()
    if not out:
        raise RuntimeError("the worker failed (see its output)")
    return out[0]


def _init():
    threading.stack_size(512 * 1024 * 1024)
    sys.setrecursionlimit(1_000_000)


def report(label, rows, show=12):
    note = collections.Counter()
    for row in rows:
        note.update(row["note"])
    print(f"== {label}: {len(rows)} files, {dict(collections.Counter(r['status'] for r in rows))}")
    for key in sorted(k for k in note if not k.startswith("bad:")):
        print(f"   {key:36s}{note[key]:10d}")
    bad = {k[4:]: v for k, v in note.items() if k.startswith("bad:")}
    for what in sorted(bad):
        print(f" ! {what}: {bad[what]}")
        for text in [f"{r['name']}#{r['i']}: {d}" for r in rows for w, d in r["problems"] if w == what][:show]:
            print("     " + text)
    print(f"RESULT {label}: files={len(rows)} compared={sum(1 for r in rows if r['status'] == 'compared')} "
          f"rows={sum(v for k, v in note.items() if k.startswith('rows: '))} differences={sum(bad.values())}")
    return not bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="?")
    parser.add_argument("--state")
    parser.add_argument("--report", nargs="+")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--chunk", type=int, default=50)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=10**9)
    parser.add_argument("--step", type=int, default=1, help="every STEP-th case only")
    parser.add_argument("--formats", type=int, default=10, help="every kind in every format for every N-th file (0: none)")
    parser.add_argument("--show", type=int, default=12)
    args = parser.parse_args()
    if args.report:
        return 0 if all([report(path, list(load(path).values()), args.show) for path in args.report]) else 1
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    selected = list(range(args.start, min(args.end, len(cases)), args.step))
    state = Path(args.state).resolve()
    state.parent.mkdir(parents=True, exist_ok=True)
    done = load(state)
    todo = [i for i in selected if i not in done]
    print(f"{len(selected)} cases selected, {len(todo)} to do", flush=True)
    jobs = []
    for start in range(0, len(todo), args.chunk):
        part = todo[start:start + args.chunk]
        jobs.append((part, [{k: cases[i][k] for k in ("name", "source", "goal")} for i in part],
                     str(state.with_suffix("")) + f".{os.getpid()}.{start}", args.formats))
    started = time.time()
    if jobs:
        with multiprocessing.Pool(args.jobs, _init, maxtasksperchild=20) as pool, state.open(
                "a", encoding="utf-8") as handle:
            for number, rows in enumerate(pool.imap_unordered(_worker, jobs)):
                for row in rows:
                    handle.write(json.dumps(row) + "\n")
                    done[row["i"]] = row
                handle.flush()
                if number % 10 == 9:
                    print(f"  {number + 1}/{len(jobs)} chunks, {time.time() - started:.0f} s", flush=True)
    return 0 if report(Path(args.cases).stem, [done[i] for i in selected if i in done], args.show) else 1


if __name__ == "__main__":
    raise SystemExit(main())
