"""Check the C property graph against the Clang oracle (docs/specs/c-property-graph-spec.md §11).

    python tools/conformance/check_c_graph.py [--corpus NAME] [--file PATH] [--jobs N] [--limit N]

For every preprocessed translation unit of the corpus (``<root>/pp/<corpus>/….i``,
the same text Clang saw) the graph is built and three things are read *from the
graph* (its ast / call edges and node attributes) and compared, exactly, with
``<root>/oracle/<corpus>/….json``:

  (a) the names of the functions defined in the origin file, in order
      (File -ast[definition]-> Func, origin = manifest ``origin_markers``);
  (b) per function, the direct calls in preorder with duplicates
      (Call nodes with resolved direct/external/builtin, callee = target of the call edge);
  (c) per function, the number of if / switch / case / default / for / while / do
      (Sel / Loop nodes under the function's body).

Files Clang rejected and files the preprocessor could not produce are reported
as out of scope with their reason; a file Orion fails to parse is a mismatch.
Exit code 1 if anything differs.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import multiprocessing
import re
import os
from pathlib import Path
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
KINDS = ("if", "switch", "case", "default", "for", "while", "do")


def rel_of(corpus, file):
    return os.path.relpath(file, corpus["root"]).replace("\\", "/")


def i_path(name, corpus, file):
    rel = rel_of(corpus, file)
    return ROOT / "pp" / name / (rel[:-2] + ".i" if rel.endswith(".c") else rel + ".i")


def oracle_path(name, corpus, file):
    rel = rel_of(corpus, file)
    return ROOT / "oracle" / name / (rel[:-2] + ".json")


# -- reading the graph ----------------------------------------------------------
def ast_children(g, node):
    children = [(data["index"], order, child) for order, (_, child, data) in
                enumerate(g.out_edges(node, data=True)) if data["layer"] == "ast"]
    children.sort()
    return [(child, index) for index, _, child in children]


# Constructs whose calls / branches Clang's JSON does not show in the form the oracle reads,
# found from the graph (spec §12.8).  A function containing one with a counted node below it is
# "not comparable" and is reported in its own bucket instead of being compared.
HIDDEN_BOUND = "配列の要素数の式が clang の JSON に出ない位置にある (宣言子・キャスト等の型の中の VLA)"
REORDERED = "指示付き初期化子が意味上の並べ替え・上書きを受ける (clang は意味上の形を出す)"
EXCESS = "過剰な初期化子 (clang は意味上の形で捨てる)"
LENGTH_UNKNOWN = "初期化子の要素数を定数で解けず、過剰な初期化子かどうか判定できない"


def _origin_matches(data, origin):
    """The File node of the origin: same ``file``, or (a .i from WSL read back as a Windows path)
    the same ``path`` once /mnt/<drive>/ is spelled <drive>:/."""
    if data["file"] == origin:
        return True
    wanted = re.sub(r"^/mnt/([a-zA-Z])/", lambda m: m[1].upper() + ":/", origin).replace("\\", "/").lower()
    return str(data.get("path", "")).replace("\\", "/").lower() == wanted


def _hidden(g, parent, data, M):
    """Why the subtree under this ast edge is not in Clang's JSON, or None."""
    if data["role"] == "size":
        kind = g.nodes[parent]["kind"]
        if kind == M.TYPE:                      # typedef: the type tree is dumped
            return None
        if kind == M.OPE and g.nodes[parent]["type"] in ("Sizeof", "Alignof") \
                and set(data.get("derivation", "").replace("[]", "")) == set():
            return None                         # sizeof(T[n]...): the VLA bounds are its children
        return HIDDEN_BOUND
    return None


def facts_from_graph(g, origin):
    """(a), (b), (c) of the module docstring, read from the graph only.

    Each function also gets ``incomparable``: the reasons (above) found in its body, if any.
    """
    from orionparser.graph import model as M

    files = [n for n, d in g.nodes(data=True) if d["kind"] == M.FILE and _origin_matches(d, origin)]
    if not files:
        return None
    main = g.nodes[files[0]]["file"]
    definitions = []
    for _, func, data in g.out_edges(files[0], data=True):
        if data["layer"] == M.AST and data.get("definition") and g.nodes[func]["kind"] == M.FUNC \
                and g.nodes[func]["file"] == main:
            definitions.append((data["index"], func))
    definitions.sort()
    functions = []
    for _, func in definitions:
        body = [child for child, _ in ast_children(g, func)
                if any(d["layer"] == M.AST and d["role"] == "body" for d in g.get_edge_data(func, child).values())]
        calls = []
        call_nodes = []                    # the Call node of each entry of ``calls``
        call_defs = []                     # line of the callee's definition in this unit, or None
        counts = dict.fromkeys(KINDS, 0)
        kept_calls, kept_counts = [], dict.fromkeys(KINDS, 0)   # without the excess initializers
        incomparable = set()
        stack = [(child, None, False) for child in reversed(body)]
        while stack:
            node, hidden, dropped = stack.pop()
            data = g.nodes[node]
            kind = data["kind"]
            dropped = dropped or bool(data.get("excess"))
            if kind == M.INIT and data.get("reordered"):
                hidden = hidden or REORDERED
            if kind == M.INIT and data.get("length_unknown"):
                hidden = hidden or LENGTH_UNKNOWN
            if data.get("excess"):
                hidden = hidden or EXCESS
            counted = False
            if kind in (M.SEL, M.LOOP):
                counts[data["type"]] += 1
                if not dropped:
                    kept_counts[data["type"]] += 1
                counted = True
            elif kind == M.CALL and data["resolved"] in M.DIRECT_RESOLUTIONS:
                # direct/external/builtin: the Func at the end of the certain call edge;
                # implicit (no declaration): the Unresolved callee, named as called
                # the Func at the end of the certain call edge; an implicit call with no declaration
                # anywhere in the unit has only the unresolved edge to its Unresolved callee
                edges = [(d["certainty"], v) for _, v, d in g.out_edges(node, data=True)
                         if d["layer"] == M.CALL_LAYER]
                targets = [v for c, v in edges if c == M.CERTAIN] or \
                    ([v for c, v in edges if c == M.UNRESOLVED_CALL] if data["resolved"] == M.IMPLICIT else [])
                target = g.nodes[targets[0]] if targets else None
                calls.append(target["name"] if target is not None else "<no call edge>")
                call_nodes.append(node)
                defined = target is not None and target["kind"] == M.FUNC and target.get("is_definition") \
                    and not target.get("builtin")
                call_defs.append(target["line"] if defined else None)
                if not dropped:
                    kept_calls.append(calls[-1])
                counted = True
            if counted and hidden:
                incomparable.add(hidden)
            children = [(d["index"], order, child, d) for order, (_, child, d) in
                        enumerate(g.out_edges(node, data=True)) if d["layer"] == M.AST]
            children.sort(key=lambda c: (c[0], c[1]))
            stack.extend((child, hidden or _hidden(g, node, d, M), dropped) for _, _, child, d in reversed(children))
        functions.append({"name": g.nodes[func]["name"], "calls": calls, "counts": counts,
                          "call_defs": call_defs, "incomparable": sorted(incomparable), "call_nodes": call_nodes,
                          "kept_calls": kept_calls, "kept_counts": kept_counts})
    return functions


def compare(expected, actual, skipped=None):
    """Mismatch records: (function, item, expected, actual).

    Functions with ``incomparable`` reasons are not compared item by item; they are appended to
    ``skipped`` as (function, reasons) when a list is given.
    """
    out = []
    names_e = [f["name"] for f in expected]
    names_a = [f["name"] for f in actual]
    if names_e != names_a:
        out.append(("*", "functions", names_e, names_a))
    by_name = defaultdict(list)
    for function in actual:
        by_name[function["name"]].append(function)
    seen = Counter()
    for function in expected:
        name = function["name"]
        candidates = by_name.get(name, [])
        if seen[name] >= len(candidates):
            continue
        mine = candidates[seen[name]]
        seen[name] += 1
        if mine.get("incomparable"):
            if mine["incomparable"] == [EXCESS]:
                # not hidden behind "not comparable": without the dropped initializers it must equal clang
                if function["calls"] != mine["kept_calls"]:
                    out.append((name, "calls (excess initializers removed)", function["calls"], mine["kept_calls"]))
                    continue
                for kind in KINDS:
                    if function["counts"].get(kind, 0) != mine["kept_counts"][kind]:
                        out.append((name, kind + " (excess initializers removed)", function["counts"].get(kind, 0),
                                    mine["kept_counts"][kind]))
            if skipped is not None:
                skipped.append((name, mine["incomparable"]))
            continue
        if function["calls"] != mine["calls"]:
            out.append((name, "calls", function["calls"], mine["calls"]))
        elif "call_defs" in function and function["call_defs"] != mine.get("call_defs"):
            # which definition each call reaches (an implicit call to a later definition, …)
            out.append((name, "callee definition lines", function["call_defs"], mine.get("call_defs")))
        for kind in KINDS:
            if function["counts"].get(kind, 0) != mine["counts"][kind]:
                out.append((name, kind, function["counts"].get(kind, 0), mine["counts"][kind]))
    return out


# -- one file -------------------------------------------------------------------
GCC_OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]   # fetch_c_corpus.CPP_FLAGS


def check_one(job):
    name, file, ipath, opath, origin, root, source = job
    from orionparser.languages.c.source_map import analyze_c_unit
    from orionparser.graph.c_builder import build_c_graph, validate_graph

    oracle = json.loads(Path(opath).read_text(encoding="utf-8"))
    result = {"corpus": name, "file": file, "functions": len(oracle["functions"]),
              "clang_version": oracle.get("clang_version"), "mismatches": [], "problems": 0,
              "nodes": 0, "edges": 0, "incomparable": [], "tier": oracle.get("tier", "strict"),
              "flags": oracle.get("flags", [])}
    started = time.time()
    try:
        if source is not None:
            # --from-source: the .c through the built-in preprocessor, with the flags the .i was made with
            unit = analyze_c_unit(file, include_dirs=source["include_dirs"], defines=GCC_OVERRIDE + source["defines"],
                                  undefines=[d.split("=")[0] for d in GCC_OVERRIDE], root=root)
            result["provenance"] = unit.provenance
        else:
            unit = analyze_c_unit(ipath, root=root)
        graph = build_c_graph(unit, root=root)
        del unit
        problems = validate_graph(graph)
        result["problems"] = len(problems)
        result["problem_sample"] = problems[:3]
        result["nodes"], result["edges"] = graph.number_of_nodes(), graph.number_of_edges()
        result["fallbacks"] = graph.graph.get("location_fallbacks", 0)
        actual = facts_from_graph(graph, origin)
        if actual is None:
            result["mismatches"].append(("*", "origin", origin, "no File node"))
        else:
            result["mismatches"] = compare(oracle["functions"], actual, result["incomparable"])
    except Exception as error:  # parse failure etc. counts as a mismatch
        message = f"{type(error).__name__}: {error}"
        if not isinstance(error, ValueError):
            message += " | " + traceback.format_exc(limit=3).replace("\n", " ")[-400:]
        result["mismatches"].append(("*", "parse", "accepted by clang", message[:600]))
    result["seconds"] = round(time.time() - started, 2)
    return result


def short(value, limit=160):
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 1] + "…"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="corpus name (repeatable; default: all)")
    parser.add_argument("--file", action="append", help="only this .c (path as in the manifest) or .i")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--show", type=int, default=20, help="mismatch lines shown per corpus")
    parser.add_argument("--json", help="write the per-file results here")
    parser.add_argument("--from-source", action="store_true",
                        help="analyze each .c with the default (built-in) preprocessor instead of reading the .i")
    parser.add_argument("--max-not-comparable", type=int, default=0,
                        help="exit code 1 if more functions than this are not comparable (default 0)")
    args = parser.parse_args(argv)

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    pp_fail = {x["file"]: x for x in pp["failures"]}
    stub_used = pp.get("stub_used", {})
    wanted = {str(Path(f)).lower() for f in args.file or ()}

    jobs, excluded = [], defaultdict(list)
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            ipath = i_path(name, corpus, file)
            if wanted and str(Path(file)).lower() not in wanted and str(ipath).lower() not in wanted:
                continue
            if file not in pp["files"]:
                failure = pp_fail.get(file, {})
                where = re.search(r":(\d+):\d+: (?:fatal )?error: (.*)", failure.get("stderr") or "")
                excluded[name].append((rel_of(corpus, file), where[1] if where else "?",
                                       "前処理: " + (where[2] if where else failure.get("reason", "no .i"))))
                continue
            opath = oracle_path(name, corpus, file)
            oracle = json.loads(opath.read_text(encoding="utf-8"))
            if not oracle["accepted"]:
                diag = (oracle["diagnostics"] or [{"line": "?", "message": "rejected"}])[0]
                tiers = "厳密・寛容の両方で" if oracle.get("tier") == "lenient" else "厳密で"
                excluded[name].append((rel_of(corpus, file), diag["line"], f"clang ({tiers}拒否): {diag['message']}"))
                continue
            source = {"include_dirs": corpus["include_dirs"], "defines": corpus["defines"]} if args.from_source else None
            jobs.append((name, file, str(ipath), str(opath), corpus["origin_markers"][file], corpus["root"], source))

    started = time.time()
    big = [j for j in jobs if os.path.getsize(j[2]) > 2_000_000]
    if args.from_source:
        from orionparser.languages.c.preprocess import select_preprocessor
        print(f"input: .c through {select_preprocessor().info()}")
    small = [j for j in jobs if j not in big]
    results = []
    if args.jobs > 1 and len(small) > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=50) as pool:
            results += pool.map(check_one, small, chunksize=4)
    else:
        results += [check_one(j) for j in small]
    results += [check_one(j) for j in big]   # the SQLite amalgamation alone, for memory

    versions = sorted({r["clang_version"] for r in results if r["clang_version"]})
    print(f"oracle: clang {', '.join(versions) or '?'}  corpus root: {ROOT}")
    lenient_flags = sorted({" ".join(r["flags"]) for r in results if r["tier"] == "lenient"})
    for flags in lenient_flags:
        print(f"lenient tier (only for files the strict flags reject): clang {flags}")
    header = (f"{'corpus':<30} {'files':>5} {'strict':>6} {'lenient':>7} {'part.':>5} {'mism.':>5} {'incmp':>5} "
              f"{'excl.':>5} {'funcs':>6} {'nopos':>5} {'nodes':>9} {'edges':>9}")
    print("files = compared files; strict / lenient = files whose every function matches, by the clang tier that "
          "accepted them; part. = files without a mismatch but with functions not comparable; mism. = files with "
          "a mismatch; incmp = functions not comparable; excl. = files out of scope")
    print(header)
    print("-" * len(header))
    total_mismatch = 0
    order = [n for n in manifest["corpora"] if (not args.corpus or n in args.corpus)]
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows and not excluded[name]:
            continue
        total_mismatch += sum(len(r["mismatches"]) for r in rows)
        full = [r for r in rows if not r["mismatches"] and not r["incomparable"]]
        strict = sum(1 for r in full if r["tier"] == "strict")
        lenient = sum(1 for r in full if r["tier"] == "lenient")
        partial = sum(1 for r in rows if not r["mismatches"] and r["incomparable"])
        print(f"{name:<30} {len(rows):>5} {strict:>6} {lenient:>7} {partial:>5} {sum(1 for r in rows if r['mismatches']):>5} "
              f"{sum(len(r['incomparable']) for r in rows):>5} {len(excluded[name]):>5} "
              f"{sum(r['functions'] for r in rows):>6} {sum(r['problems'] for r in rows):>5} "
              f"{sum(r['nodes'] for r in rows):>9} {sum(r['edges'] for r in rows):>9}")
    for name in order:
        rows = [r for r in results if r["corpus"] == name and r["mismatches"]]
        if rows:
            kinds = Counter(m[1] for r in rows for m in r["mismatches"])
            print(f"\n[{name}] mismatches by item: {dict(kinds.most_common())}")
            shown = 0
            for r in rows:
                for function, item, expected, actual in r["mismatches"]:
                    if shown >= args.show:
                        break
                    print(f"  {rel_of(manifest['corpora'][name], r['file'])} ({r['tier']}) :: {function} :: {item}\n"
                          f"      clang: {short(expected)}\n      orion: {short(actual)}")
                    shown += 1
        skipped = [(r, function, reasons) for r in results if r["corpus"] == name
                   for function, reasons in r["incomparable"]]
        if skipped:
            print(f"\n[{name}] not comparable (not counted as a match): {len(skipped)} functions")
            for reason, count in Counter(x for _, _, reasons in skipped for x in reasons).most_common():
                print(f"  {count:>4}  {reason}")
            for r, function, reasons in skipped:      # every one of them, with its reasons
                print(f"    {rel_of(manifest['corpora'][name], r['file'])} :: {function} :: {'; '.join(reasons)}")
        stubbed = sorted(rel_of(manifest["corpora"][name], r["file"]) for r in results
                         if r["corpus"] == name and r["file"] in stub_used)
        if stubbed:
            stub = manifest["corpora"][name].get("stub_headers", {})
            print(f"\n[{name}] スタブヘッダ使用: {len(stubbed)} ファイル (中身が空の "
                  f"{', '.join(stub.get('headers', []))} を {stub.get('dir', '?')} から -I で追加)")
            for rel in stubbed:
                print(f"    {rel}: {', '.join(stub_used[next(r['file'] for r in results if rel_of(manifest['corpora'][name], r['file']) == rel)])}")
        if excluded[name]:
            print(f"\n[{name}] out of scope: {len(excluded[name])} files")
            for rel, line, reason in sorted(excluded[name]):
                print(f"    {rel}:{line}: {reason}")
    nopos = [r for r in results if r["problems"]]
    if nopos:
        print("\nnodes/edges failing validate_graph:")
        for r in nopos[:10]:
            print(f"  {r['file']}: {r['problems']} e.g. {r.get('problem_sample')}")
    fallbacks = sum(r.get("fallbacks", 0) for r in results)
    print(f"\nnodes placed at the previous location (AST dict without a position): {fallbacks}")
    slow = sorted(results, key=lambda r: -r["seconds"])[:3]
    print(f"\nfiles checked: {len(results)}  out of scope: {sum(len(v) for v in excluded.values())}  "
          f"mismatches: {total_mismatch}  not comparable: {sum(len(r['incomparable']) for r in results)} functions  "
          f"seconds: {time.time() - started:.1f}")
    print("slowest: " + ", ".join(f"{Path(r['file']).name} {r['seconds']}s" for r in slow))
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    not_comparable = sum(len(r["incomparable"]) for r in results)
    if not_comparable > args.max_not_comparable:
        print(f"not comparable: {not_comparable} functions > --max-not-comparable {args.max_not_comparable}")
    return 1 if total_mismatch or nopos or not_comparable > args.max_not_comparable else 0


if __name__ == "__main__":
    sys.exit(main())
