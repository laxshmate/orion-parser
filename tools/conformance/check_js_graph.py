"""The nodes of the JavaScript graph (stage J3) against acorn's tree.

    python tools/conformance/check_js_graph.py CASES.json --state OUT.jsonl [--jobs 2] [--start N] [--end N] [--step N]
    python tools/conformance/check_js_graph.py --report OUT.jsonl [OUT2.jsonl …]
    python tools/conformance/check_js_graph.py --corpus OUT.json      # the case list of the public projects
    python tools/conformance/check_js_graph.py CASES.json --answers tests/graph_js/graph_answers.json

CASES.json: a list of {name, path, source, goal} (js_ast_cases.py, js_scope_cases.py, --corpus).  Files acorn 8.14.1
rejects are counted and left out.  The run is resumable: a case is one line of --state.

js_graph_oracle.cjs lists, from acorn's tree alone, every construct that has a node of its own
(docs/specs/javascript-property-graph-spec.md §5): kind, range, attributes, the construct around it and its role there.
For every file:

* every one of them is exactly one node of the graph, with these attributes, below the node of the construct around
  it, and the graph has no other nodes (``Var`` / ``Unresolved`` are check_js_names.py's; ``Entry`` / ``Exit`` are
  ``validate_js_graph``'s);
* the children of a node with one role stand in source order;
* ``doc`` is what typescript 5.9.3 finds as the JSDoc comment (three differences are meant and counted: ``doc_reason``);
* ``validate_js_graph``, and ``line`` / ``col`` / ``text`` follow from ``range``;
* a second graph of the same input is equal;
* parsing and building take less than LIMIT_SECONDS.

Exit code 1 when anything differs.  --answers keeps what the references say of the cases (nothing of Orion is in it)
for tests/graph_js, which compare without them.
"""
from __future__ import annotations

import argparse
import collections
import json
import multiprocessing
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

from check_js_names import load, positions_wrong  # noqa: E402
from orionparser.graph import js_model as J  # noqa: E402
from orionparser.graph import model as M  # noqa: E402
from orionparser.graph.js_builder import build_js_graph, parse_js  # noqa: E402

LIMIT_SECONDS = 120
OTHERS = (M.VAR, M.UNRESOLVED, M.ENTRY, M.EXIT)       # nodes that stand for no construct
# the attributes that are compared, by kind (a missing one is None)
ATTRS = {
    M.FILE: ("goal",),
    M.FUNC: ("func_kind", "name", "is_async", "is_generator", "is_static", "computed"),
    M.TYPE: ("name", "category"),
    M.BLOCK: ("scope_kind", "implicit"),
    M.SEL: ("type", "is_elif"),
    M.LOOP: ("type",),
    M.JUMP: ("type", "label", "conditional"),
    M.LABEL: ("name",),
    J.STMT: ("type", "name"),
    M.OPE: ("type", "name", "declared", "access", "computed", "optional", "private", "shorthand", "prefix",
            "is_static", "holes"),
    M.CALL: ("callee", "callee_name", "call_kind", "optional", "conditional"),
    M.NUM: ("raw", "value", "literal"),
    M.STR: ("raw", "value", "regex", "template"),
    J.IMPORT: ("form", "module", "names"),
    J.EXPORT: ("form", "module", "names"),
    M.USE: ("name", "access", "typeof", "export", "conditional", "private", "partial"),
}


def ask(cases, work):
    source, target = work + ".in.json", work + ".out.json"
    Path(source).write_text(json.dumps([{"source": c["source"], "goal": c["goal"]} for c in cases]), encoding="utf-8")
    run = subprocess.run(["node", str(HERE / "js_graph_oracle.cjs"), source, target], cwd=HERE, capture_output=True,
                         text=True, encoding="utf-8", errors="replace")
    if run.returncode or not Path(target).exists():
        raise RuntimeError(run.stderr[-1500:])
    out = json.loads(Path(target).read_text(encoding="utf-8"))
    os.unlink(source)
    os.unlink(target)
    return out


def plain(value):
    if isinstance(value, dict) and "$number" in value:
        return float(value["$number"].replace("Infinity", "inf"))
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    return value


def signature(kind, start, end, attrs):
    """(kind, start, end, "attribute=value …"), with only what is set."""
    return (kind, start, end, json.dumps({k: plain(v) for k, v in attrs.items() if v is not None and k != "type_only"},
                                         sort_keys=True))


def expected(rows):
    """Counter of (signature, signature of the parent, role)."""
    marks = [signature(kind, start, end, attrs) for kind, start, end, attrs, _, _ in rows]
    return collections.Counter((mark, marks[row[4]] if row[4] is not None else None, row[5])
                               for mark, row in zip(marks, rows))


def found(g):
    """The same, read from the graph."""
    marks, parents = {}, {}
    for node, data in g.nodes(data=True):
        if data["kind"] not in OTHERS:
            attrs = {name: data.get(name) for name in ATTRS[data["kind"]]}
            attrs["stmt"] = data.get("stmt_range")
            marks[node] = signature(data["kind"], *data["range"], attrs)
    for u, v, data in g.edges(data=True):
        if data["layer"] == M.AST:
            parents[v] = (u, data["role"])
    out = collections.Counter()
    for node, mark in marks.items():
        parent, role = parents.get(node, (None, None))
        out[mark, marks.get(parent), role] += 1
    return out


def subtype(mark):
    """What the table counts a node as."""
    kind, attrs = mark[0], json.loads(mark[3])
    detail = attrs.get({M.FUNC: "func_kind", M.CALL: "call_kind", J.IMPORT: "form", J.EXPORT: "form",
                        M.NUM: "literal", M.BLOCK: "scope_kind"}.get(kind, "type"))
    if kind == M.STR:
        detail = "regex" if "regex" in attrs else "template" if "template" in attrs else "string"
    if kind == M.BLOCK and detail is None:
        detail = "body"
    return f"{kind}({detail})" if detail else kind


def order_wrong(g):
    """Children of one role that are not in source order."""
    children = collections.defaultdict(list)
    for u, v, data in g.edges(data=True):
        if data["layer"] == M.AST and data["role"] not in (J.R_SYMBOL, "decl", J.R_MODULE):
            children[u, data["role"]].append((data["index"], g.nodes[v]["range"][0], v))
    return [f"{u}: {role} children out of order" for (u, role), items in children.items()
            if [s for _, s, _ in sorted(items)] != sorted(s for _, s, _ in items)]


def text_wrong(g, source):
    """``text`` against the range, in UTF-16 directly."""
    raw = source.encode("utf-16-le", "surrogatepass")
    bad = []
    for node, data in g.nodes(data=True):
        if data["kind"] == M.FILE:
            continue
        start, end = data["range"]
        whole = raw[2 * start:2 * min(end, start + 1200)].decode("utf-16-le", "replace")
        if not re.sub(r"\s+", " ", whole).strip().startswith(data["text"][:100]) or bool(data["text"]) != bool(
                whole.strip()) or len(data["text"]) > 120:
            bad.append(f"{node}: text {data['text'][:40]!r} for {whole[:40]!r}")
    return bad


def doc_reason(g, node, mine, theirs, source):
    """The places where the graph wants another answer than typescript's."""
    if mine and not theirs:
        # ``{ /** text */ m() {}``: behind another token of its line, a comment is none of the next token for typescript
        before = source.encode("utf-16-le", "surrogatepass")[:2 * g.nodes[node]["range"][0]].decode(
            "utf-16-le", "surrogatepass").rpartition(mine)[0].rpartition("/**")[0]
        return "behind a token of the line" if re.split("[\n\r\u2028\u2029]", before)[-1].strip() else None
    if theirs and not mine and re.search(r"/\*\*\*[^/][^\n]*" + re.escape(theirs), source):
        return "more than two stars"       # a banner, which JSDoc's documentation leaves out
    while node is not None and theirs and not mine:
        # ``/** text */ var a = …, b = …``: typescript gives the text to every variable, the graph to the first
        data = g.nodes[node]
        if data["kind"] == M.OPE and data.get("declared") and "stmt_range" in data:
            between = source[data["stmt_range"][0]:data["range"][0]] if source.isascii() else ","
            return "a later variable" if "," in between else None
        node = next((u for u, _, d in g.in_edges(node, data=True) if d["layer"] == M.AST), None)
    return None


def same(a, b):
    return a.graph == b.graph and list(a.nodes(data=True)) == list(b.nodes(data=True)) and \
        list(a.edges(data=True)) == list(b.edges(data=True))


def compare(case, answer):
    """The row of one file."""
    problems, note = [], collections.Counter()

    def problem(what, detail):
        note["bad:" + what] += 1
        if len(problems) < 8:
            problems.append([what, str(detail)[:500]])
    source, goal = case["source"], answer["goal"]
    started = time.perf_counter()
    tree = parse_js(source, goal)
    parsed = time.perf_counter()
    g = build_js_graph(source, path="case.js", goal=goal, tree=tree)
    built = time.perf_counter()
    row = {"goal": goal, "parse_seconds": round(parsed - started, 3), "build_seconds": round(built - parsed, 3),
           "nodes": g.number_of_nodes(), "edges": g.number_of_edges(), "bytes": len(source)}
    if built - started > LIMIT_SECONDS:
        problem("time", f"{built - started:.0f} s")
    if not same(g, build_js_graph(source, path="case.js", goal=goal, tree=parse_js(source, goal) if
                                  len(source) < 20000 else tree)):
        problem("not-repeatable", "a second graph differs")
    for what, texts in (("graph", J.validate_js_graph(g)), ("position", positions_wrong(g, source)),
                        ("text", text_wrong(g, source)), ("order", order_wrong(g))):
        for text in texts[:5]:
            problem(what, text)
    mine, theirs = found(g), expected(answer["rows"])
    for (mark, _, _), count in theirs.items():
        note["n:" + subtype(mark)] += count
        if '"stmt"' in mark[3]:
            note["statements: expression, declarator"] += count
    if mine != theirs:
        missing, extra = theirs - mine, mine - theirs
        for (mark, parent, role), count in list(missing.items()):
            kind = "missing"
            near = [m for m in extra if m[0][:3] == mark[:3]]
            if near:
                kind = "parent" if any(m[0] == mark for m in near) else "attributes"
            problem(kind, f"{subtype(mark)} {mark[1:]} in {parent and parent[:3]} as {role}; graph "
                          f"{[(m[0][3], m[1] and m[1][:3], m[2]) for m in near][:2]}")
        starts = {m[0][:3] for m in missing}
        for (mark, parent, role), count in extra.items():
            if mark[:3] not in starts:
                problem("extra", f"{subtype(mark)} {mark[1:]} in {parent and parent[:3]} as {role}")
    if answer["docs"] is not None:
        docs = answer["docs"]
        for node, data in g.nodes(data=True):
            if data["kind"] == M.TYPE or data["kind"] == M.FUNC and data["func_kind"] not in (J.F_FIELD, J.F_STATIC):
                note["docs"] += bool(data["doc"])
                theirs = docs.get(str(data["range"][0]), "")
                if theirs != data["doc"]:
                    why = doc_reason(g, node, data["doc"], theirs, source)
                    if why:
                        note["docs: " + why] += 1
                        continue
                    problem("doc", f"{node}: {data['doc']!r}, typescript {docs.get(str(data['range'][0]))!r}")
    row.update(note=dict(note), problems=problems)
    return row


def check_chunk(job):
    numbers, cases, work = job
    rows = []
    for number, case, answer in zip(numbers, cases, ask(cases, work)):
        base = {"i": number, "name": case["name"]}
        if not answer["ok"]:
            rows.append({**base, "status": "rejected"})
            continue
        try:
            rows.append({**base, "status": "compared", **compare(case, answer)})
        except Exception as error:  # noqa: BLE001 - a result of the check
            import traceback
            rows.append({**base, "status": "exception", "error": f"{type(error).__name__}: {error}"[:300],
                         "trace": traceback.format_exc()[-600:]})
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
    status = collections.Counter(r["status"] for r in rows)
    note = collections.Counter()
    for row in rows:
        note.update(row.get("note", {}))
    compared = [r for r in rows if r["status"] == "compared"]
    longest = max(compared, key=lambda r: r["parse_seconds"] + r["build_seconds"], default=None)
    print(f"== {label}: {len(rows)} files, {dict(status)}, goals {dict(collections.Counter(r['goal'] for r in compared))}")
    print(f"   nodes {sum(r['nodes'] for r in compared)}  edges {sum(r['edges'] for r in compared)}  parse "
          f"{sum(r['parse_seconds'] for r in compared):.0f} s  build {sum(r['build_seconds'] for r in compared):.0f} s")
    if longest:
        print(f"   longest file: {longest['name']} {longest['parse_seconds']} + {longest['build_seconds']} s, "
              f"{longest['bytes']} characters, {longest['nodes']} nodes, {longest['edges']} edges")
    totals = collections.Counter()
    for key, count in note.items():
        if key.startswith("n:"):
            totals[key[2:].split("(")[0]] += count
    for kind in sorted(totals):
        parts = [f"{key[len(kind) + 3:-1]} {note[key]}" for key in sorted(note, key=lambda k: -note[k])
                 if key.startswith(f"n:{kind}(")]
        print(f"   {kind:8s}{totals[kind]:9d}  {', '.join(parts)}")
    for key in ["statements: expression, declarator"] + sorted(k for k in note if k.startswith("docs")):
        print(f"   {key}: {note[key]}")
    bad = {k[4:]: v for k, v in note.items() if k.startswith("bad:")}
    examples = collections.defaultdict(list)
    for row in rows:
        for what, detail in row.get("problems", ()):
            examples[what].append(f"{row['name']}#{row['i']}: {detail}")
        if row["status"] == "exception":
            examples["exception"].append(f"{row['name']}#{row['i']}: {row['error']}")
    for what in sorted(examples):
        print(f" ! {what}: {bad.get(what, len(examples[what]))}")
        for text in examples[what][:show]:
            print("     " + text)
    failed = sum(1 for r in rows if r["status"] == "exception" or r.get("problems"))
    print(f"RESULT {label}: files={len(rows)} compared={len(compared)} rejected={status['rejected']} "
          f"exceptions={status['exception']} constructs={sum(totals.values())} differing_files={failed} "
          f"differences={sum(bad.values())}")
    return failed == 0


def corpus_cases(out):
    """The JavaScript of the public projects (js_corpus.py cases), read as Node reads it."""
    root = Path(os.environ["ORION_JS_CORPUS"]) / "cases"
    cases = []
    for path in sorted(root.glob("*-js.json")):
        for case in json.loads(path.read_text(encoding="utf-8")):
            goal = "module" if case["kind"] == "module" else "commonjs"
            cases.append({"name": case["path"], "path": case["path"], "source": case["source"], "goal": goal})
    Path(out).write_text(json.dumps(cases), encoding="utf-8")
    print(len(cases), "cases")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="?")
    parser.add_argument("--state")
    parser.add_argument("--report", nargs="+")
    parser.add_argument("--corpus", metavar="OUT.json")
    parser.add_argument("--answers", metavar="OUT.json")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--chunk", type=int, default=100)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=10**9)
    parser.add_argument("--step", type=int, default=1, help="every STEP-th case only")
    parser.add_argument("--only", type=int, nargs="+", help="these case numbers")
    parser.add_argument("--show", type=int, default=12)
    args = parser.parse_args()
    if args.corpus:
        corpus_cases(args.corpus)
        return 0
    if args.report:
        return 0 if all([report(path, list(load(path).values()), args.show) for path in args.report]) else 1
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    if args.answers:
        with tempfile.TemporaryDirectory() as folder:
            answers = {case["name"]: answer for case, answer in zip(cases, ask(cases, f"{folder}/cases"))}
        lines = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=True)}" for k, v in answers.items())
        Path(args.answers).write_text("{\n" + lines + "\n}\n", encoding="utf-8")
        return 0
    selected = args.only or [i for i in range(args.start, min(args.end, len(cases)), args.step)]
    state = Path(args.state)
    state.parent.mkdir(parents=True, exist_ok=True)
    done = load(state)
    todo = [i for i in selected if i not in done]
    print(f"{len(selected)} cases selected, {len(todo)} to do", flush=True)
    jobs = []
    for start in range(0, len(todo), args.chunk):
        part = todo[start:start + args.chunk]
        jobs.append((part, [{k: cases[i][k] for k in ("name", "source", "goal")} for i in part],
                     str(state.with_suffix("")) + f".{os.getpid()}.{start}"))
    del cases
    started = time.time()

    def save(rows):
        with state.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")
                done[row["i"]] = row
    if args.jobs == 1:
        _init()
        for job in jobs:
            save(_worker(job))
    elif jobs:
        with multiprocessing.Pool(args.jobs, _init, maxtasksperchild=20) as pool:
            for number, rows in enumerate(pool.imap_unordered(_worker, jobs)):
                save(rows)
                if number % 10 == 9:
                    print(f"  {number + 1}/{len(jobs)} chunks, {time.time() - started:.0f} s", flush=True)
    return 0 if report(Path(args.cases).stem, [done[i] for i in selected if i in done], args.show) else 1


if __name__ == "__main__":
    raise SystemExit(main())
