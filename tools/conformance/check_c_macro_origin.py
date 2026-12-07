"""Check the recorded macro origin of calls against Clang (docs/specs/c-property-graph-spec.md §4, §12.8).

    PYTHONUTF8=1 python tools/conformance/check_c_macro_origin.py [--jobs 3] [--corpus NAME …] [--show 20]
                                                                  [--no-write]

Definition (fixed before the implementation):
  * a direct call "comes from a macro expansion" when the first location of the CallExpr (Clang's
    ``range.begin``, else ``loc``) is a macro location (it has ``expansionLoc``);
  * its expansion line is the line of that ``expansionLoc`` (the outermost invocation, in the file of the
    function: there are no ``#line`` directives in the corpus, so presumed = actual);
  * its spelling place is the file and line of ``spellingLoc`` (inside a ``#define`` or in an argument);
  * "argument" is ``isMacroArgExpansion`` of the ``expansionLoc`` (the innermost expansion is an argument).
Orion: the Call nodes counted by check_c_graph.facts_from_graph (same order) with a non-empty
``macro_stack``; expansion line = ``line``, spelling = ``spelling_file``/``spelling_line``, argument =
``from_arg``.  Per function, the list of (callee, expansion line, spelling file, spelling line, argument)
must be identical.

The .i given to Clang in the other checks carries no macro information, so here Clang preprocesses the
.c itself, with GNU cpp's predefined macros and the target profile's sysroot (c_clang_oracle.run_source:
-undef -nostdinc, a forced include with the profile's macros, the -U/-D of the corpus .i and
stdc-predef.h).  Guard: Clang's function names, calls and counts from the .c must equal the stored .i
oracle; a file where they do not is "not comparable" with the reason (never counted as a match).
Orion analyzes the .c with the built-in preprocessor (provenance "recorded").  The result is written into
the oracle JSON as ``macro_calls`` per function (other keys unchanged) unless --no-write.
Exit code 1 on any mismatch or any file not comparable.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import multiprocessing
import os
from pathlib import Path
import re
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]


def _norm(path, sysroot):
    """A comparable spelling of a file: /usr/... for the sysroot, a normalized Windows path otherwise."""
    if path is None or str(path).startswith("<"):
        return path
    text = str(path).replace("\\", "/")
    root = str(sysroot).replace("\\", "/").rstrip("/")
    if text.lower().startswith(root.lower() + "/"):
        return text[len(root):]
    if text.startswith("/"):
        return text
    return os.path.normcase(os.path.abspath(text)).replace("\\", "/")


def clang_side(job, work):
    import c_clang_oracle as oracle
    name, file, opath, corpus = job
    stored = json.loads(Path(opath).read_text(encoding="utf-8"))
    extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else ()
    options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in OVERRIDE] + \
        [("D", d) for d in corpus["defines"]]
    result = oracle.run_source(file, str(TARGET), include_dirs=corpus["include_dirs"], options=options,
                               extra_flags=extra, work=work)
    if not result["accepted"]:
        diag = (result["diagnostics"] or [{"message": "rejected"}])[0]
        return stored, None, f"clang が .c を受理しない: {diag.get('file', '')}:{diag.get('line', '')}: {diag['message']}"
    mine = [(f["name"], f["calls"], f["counts"]) for f in result["functions"]]
    theirs = [(f["name"], f["calls"], f["counts"]) for f in stored["functions"]]
    if mine != theirs:
        first = next((i for i, (a, b) in enumerate(zip(mine, theirs)) if a != b), min(len(mine), len(theirs)))
        where = theirs[first][0] if first < len(theirs) else "(end)"
        return stored, None, f"clang の .c の解析が .i の正解と違う (関数 {where} から)"
    sysroot = result["sysroot"]
    per_function = []
    for function in result["functions"]:
        found = []
        for callee, origin in zip(function["calls"], function["origins"]):
            if origin is None:
                continue
            (efile, eline), (sfile, sline), is_arg = origin
            if sfile == "<scratch space>":
                sline = None        # a token made by ##: only the "file" is comparable
            found.append([callee, eline, _norm(sfile, sysroot), sline, is_arg])
        per_function.append(found)
    return stored, per_function, None


def orion_side(job):
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, opath, corpus = job
    unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=OVERRIDE + corpus["defines"],
                          undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"])
    if unit.provenance != "recorded":
        raise ValueError(f"provenance is {unit.provenance}, not recorded")
    g = build_c_graph(unit, root=corpus["root"])
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    sysroot = unit.recorded.tool.profile.sysroot
    facts = check.facts_from_graph(g, corpus["origin_markers"][file])
    out = []
    for function in facts or ():
        found = []
        for node in function["call_nodes"]:
            d = g.nodes[node]
            if not d.get("macro_stack"):
                continue
            spelled = paths.get(d["spelling_file"], d["spelling_file"])
            pasted = d["spelling_file"] == "<scratch space>"
            found.append([d.get("callee_name") or "", d["line"], _norm(spelled, sysroot),
                          None if pasted else d["spelling_line"], bool(d["from_arg"])])
        out.append((function["name"], function["calls"], found))
    return out


def check_one(job):
    started = time.time()
    name, file, opath, corpus = job
    row = {"corpus": name, "file": file, "mismatches": [], "macro_calls": 0, "not_comparable": None}
    with tempfile.TemporaryDirectory() as work:
        try:
            stored, expected, reason = clang_side(job, work)
        except Exception as error:      # clang failed to run, JSON broken …
            row["not_comparable"] = f"clang: {type(error).__name__}: {error}"[:300]
            return row
    if reason is not None:
        row["not_comparable"] = reason
        return row
    try:
        actual = orion_side(job)
    except Exception as error:
        row["mismatches"].append(("*", "orion", "", f"{type(error).__name__}: {error}"[:300]))
        return row
    if [a[0] for a in actual] != [f["name"] for f in stored["functions"]]:
        row["mismatches"].append(("*", "functions", [f["name"] for f in stored["functions"]], [a[0] for a in actual]))
        return row
    for function, (fname, calls, found), want in zip(stored["functions"], actual, expected):
        # the callee names are clang's (Orion's names were checked by check_c_graph); Orion's Call has
        # callee_name: compare the full records
        want_named = [[c, line, sf, sl, arg] for c, line, sf, sl, arg in want]
        found_named = [[c if c else "?", line, sf, sl, arg] for c, line, sf, sl, arg in found]
        row["macro_calls"] += len(want)
        if want_named != found_named:
            row["mismatches"].append((fname, "macro calls", want_named, found_named))
        function["macro_calls"] = want_named
    row["write"] = (opath, stored)
    row["seconds"] = round(time.time() - started, 2)
    return row


# -- --all-nodes: every node kind ------------------------------------------------------------------------
ALL_KINDS = ("Call", "Use", "Ope", "Num", "Str", "Sel", "Loop", "Jump", "Var")
CASES = HERE.parents[1] / "tests" / "conformance" / "c_origin_cases"


def _key(place, sysroot):
    """(expansion line, col, spelling file, line, col, argument?) — places with no file of their own made
    comparable: a token made by # / ## / a built-in macro is spelled in "<scratch space>" (line/col not
    compared); a predefined or -D macro's body is "<predefined>" (clang gets them from a forced include)."""
    eline, ecol, sfile, sline, scol, arg = place[:6]
    sfile = _norm(sfile, sysroot)
    if sfile == "<scratch space>":
        sline = scol = None
    elif sfile in ("<built-in>", "<command-line>") or (sfile and re.search(r"/tmp[^/]*\.h$", sfile)):
        sfile, sline, scol = "<predefined>", None, None
    return (eline, ecol, sfile, sline, scol, bool(arg))


def orion_nodes(g, function_node, paths, sysroot, excluded=None):
    """[(kind, key)] of the AST subtree of one function definition.  Left out (counted in ``excluded``): the
    member name of ``a.b`` (part of clang's MemberExpr) and the array lengths of declarators (in clang's
    JSON they are inside the VarDecl's type, with no node of their own)."""
    out = []
    stack = [(function_node, False, None)]
    seen = set()
    while stack:
        node, in_size, context = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        d = g.nodes[node]
        member = any(e["layer"] == "ast" and e.get("role") == "member" for _, _, e in g.in_edges(node, data=True))             or (d["kind"] == "Use" and any(e["layer"] == "ref" and g.nodes[v]["kind"] == "Label"
                                           for _, v, e in g.out_edges(node, data=True)))
        if node != function_node and d["kind"] in ALL_KINDS and (member or in_size) and excluded is not None:
            excluded["a.b のメンバ名・&&label のラベル名 (clang は MemberExpr / AddrLabelExpr の中)" if member else
                     "型の中の配列要素数の式 (clang の JSON では型の中で、ノードが無い)"] += 1
        if node != function_node and d["kind"] == "Func":
            continue            # a block-scope declaration of another function: not this function's tree
        if d["kind"] == "Init" and (d.get("reordered") or d.get("excess") or d.get("range")):
            context = context or "意味上の形の初期化子 (指示子の並べ替え・範囲・過剰。clang は意味上の形を出す)"
        if d["kind"] == "Ope" and d.get("type") == "Generic":
            context = context or "_Generic の選ばれない関連 (clang は選ばれた式の木の形が違う)"
        if node != function_node and d["kind"] in ALL_KINDS and not d.get("implicit") and not member \
                and not in_size:
            spelled = d.get("spelling_file")
            spelled = paths.get(spelled, spelled)
            out.append((d["kind"], _key((d["line"], d["col"], spelled, d.get("spelling_line"), d.get("spelling_col"),
                                         d.get("from_arg")), sysroot), node, context))
        stack.extend((v, in_size or e.get("role") == "size", context)
                     for _, v, e in g.out_edges(node, data=True) if e["layer"] == "ast")
    return out


def classify(item, other_side_places):
    """Why an unmatched node has no counterpart, when that is a known difference of the two trees."""
    side, kind, clang_kind, key = item
    if clang_kind == "UnaryOperator:__extension__":
        return "clang の __extension__ 演算子 (Orion は読み飛ばす)"
    if clang_kind in ("StmtExpr", "GenericSelectionExpr", "ImplicitValueInitExpr", "CompoundLiteralExpr"):
        return f"clang の {clang_kind} (Orion は別の形)"
    if key[:5] in other_side_places:
        return "同じ位置に別の種類のノード (木の形の違い)"
    if side == "orion" and kind == "Var" and key[2] == "<predefined>":
        return "__func__ / __PRETTY_FUNCTION__ (clang は PredefinedExpr)"
    return None


def all_nodes_one(job):
    import c_clang_oracle as oracle
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, opath, corpus = job
    row = {"corpus": name, "file": file, "kinds": {}, "unmatched": [], "not_comparable": None}
    defines = OVERRIDE + list(corpus["defines"])
    with tempfile.TemporaryDirectory() as work:
        stored = json.loads(Path(opath).read_text(encoding="utf-8")) if opath else {"tier": "strict"}
        extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else ()
        options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in defines]
        try:
            result = oracle.run_source(file, str(TARGET), include_dirs=corpus["include_dirs"], options=options,
                                       extra_flags=extra, work=work, all_nodes=True)
        except Exception as error:
            row["not_comparable"] = f"clang: {type(error).__name__}: {error}"[:200]
            return row
    if not result["accepted"]:
        row["not_comparable"] = "clang が .c を受理しない: " + (result["diagnostics"] or [{"message": "?"}])[0]["message"]
        return row
    if opath and [(f["name"], f["calls"], f["counts"]) for f in result["functions"]] !=             [(f["name"], f["calls"], f["counts"]) for f in stored["functions"]]:
        row["not_comparable"] = "clang の .c の解析が .i の正解と違う"
        return row
    sysroot = result["sysroot"]
    unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=defines,
                          undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"])
    g = build_c_graph(unit, root=corpus["root"])
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    facts = check.facts_from_graph(g, corpus["origin_markers"].get(file, file) if "origin_markers" in corpus else file)
    funcs = {}
    files = [n for n, d in g.nodes(data=True) if d["kind"] == "File" and check._origin_matches(
        d, corpus["origin_markers"].get(file, file) if "origin_markers" in corpus else file)]
    main = g.nodes[files[0]]["file"] if files else None
    for n, d in g.nodes(data=True):
        if d["kind"] == "Func" and d.get("is_definition") and d["file"] == main:
            funcs.setdefault(d["name"], []).append(n)
    for function in result["functions"]:
        theirs = [(k, ck, _key(p, sysroot)) for k, ck, p in function["nodes"]]
        nodes = funcs.get(function["name"]) or []
        mine = orion_nodes(g, nodes[0], paths, sysroot, row.setdefault("excluded", Counter())) if nodes else []
        for kind in ALL_KINDS:
            a = Counter(key for k, _, key in theirs if k == kind)
            b = Counter(key for k, key, _, _ in mine if k == kind)
            contexts = {key: ctx for k, key, _, ctx in mine if k == kind and ctx}
            in_semantic = any(ctx for _, _, _, ctx in mine)
            stats = row["kinds"].setdefault(kind, Counter())
            stats["clang"] += sum(a.values())
            stats["orion"] += sum(b.values())
            stats["common"] += sum((a & b).values())
            stats["clang_macro"] += sum(v for key, v in a.items() if key[0] is not None and
                                        any(p[6] for kk, ck, p in function["nodes"] if kk == kind))
            places_a = {key[:5] for key in a}
            places_b = {key[:5] for key in b}
            for key in (a - b).elements():
                clang_kind = next((ck for k, ck, kk in theirs if k == kind and kk == key), "")
                item = ("clang", kind, clang_kind, key)
                why = classify(item, places_b | {kk[:5] for k2, kk, _, _ in mine})
                if why is None and clang_kind == "ParmVarDecl":
                    why = "ブロック内の関数宣言の引数 (Orion は Var を作らない)"
                if why is None and in_semantic:
                    why = next(ctx for _, _, _, ctx in mine if ctx)
                row["unmatched"].append((function["name"],) + item + (why,))
            for key in (b - a).elements():
                item = ("orion", kind, "", key)
                why = classify(item, places_a | {kk[:5] for k2, _, kk in theirs}) or contexts.get(key)
                row["unmatched"].append((function["name"],) + item + (why,))
    return row


def main_all_nodes(args):
    import check_c_graph as check
    jobs = []
    if args.cases:
        for path in sorted(CASES.glob("*.c")):
            first = path.read_text(encoding="utf-8").split("\n", 1)[0]
            m = re.match(r"// ORIGIN-D: (.*)", first)
            corpus = {"include_dirs": [str(CASES)], "defines": m.group(1).split() if m else [], "root": str(CASES)}
            jobs.append(("c_origin_cases", str(path), None, corpus))
    else:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
        for name, corpus in manifest["corpora"].items():
            if args.corpus and name not in args.corpus:
                continue
            for file in corpus["files"]:
                if args.file and not any(f in file for f in args.file):
                    continue
                if file not in pp["files"]:
                    continue
                opath = check.oracle_path(name, corpus, file)
                if json.loads(opath.read_text(encoding="utf-8"))["accepted"]:
                    jobs.append((name, file, str(opath), corpus))
    started = time.time()
    big = [j for j in jobs if os.path.getsize(j[1]) > 2_000_000]
    small = [j for j in jobs if j not in big]
    rows = []
    if args.jobs > 1 and len(small) > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=20) as pool:
            rows += pool.map(all_nodes_one, small, chunksize=2)
    else:
        rows += [all_nodes_one(j) for j in small]
    rows += [all_nodes_one(j) for j in big]
    total = defaultdict(Counter)
    for r in rows:
        for kind, stats in r["kinds"].items():
            total[kind].update(stats)
    print("all node kinds (place of the expansion: line, col; spelling: file, line, col; macro argument):")
    print(f"{'kind':<6} {'clang':>8} {'orion':>8} {'common':>8} {'rate':>7}")
    for kind in ALL_KINDS:
        t = total[kind]
        rate = t["common"] / max(t["clang"], t["orion"], 1)
        print(f"{kind:<6} {t['clang']:>8} {t['orion']:>8} {t['common']:>8} {rate:>7.2%}")
    allc = sum(t["clang"] for t in total.values())
    common = sum(t["common"] for t in total.values())
    print(f"{'all':<6} {allc:>8} {sum(t['orion'] for t in total.values()):>8} {common:>8} {common / max(allc, 1):>7.2%}")
    classified = Counter(u[-1] for r in rows for u in r["unmatched"] if u[-1])
    excluded = Counter()
    for r in rows:
        excluded.update(r.get("excluded") or {})
    print(chr(10) + "left out of the comparison (Orion nodes clang has no node for):")
    for reason, count in excluded.most_common():
        print(f"  {count:6}  {reason}")
    unclassified = [(r["file"],) + u for r in rows for u in r["unmatched"] if not u[-1]]
    print("\nunmatched, classified:")
    for reason, count in classified.most_common():
        print(f"  {count:6}  {reason}")
    print(f"unmatched, not classified: {len(unclassified)}")
    for item in unclassified[:args.show]:
        print(f"  {Path(item[0]).name} {item[1]} {item[2]} side={item[2] and item[2]} {item[3:-1]}")
    for r in rows:
        if r["not_comparable"]:
            print(f"  NOT COMPARABLE {r['file']}: {r['not_comparable']}")
    print("macro_stack: clang's JSON gives the outermost expansion and the spelling of a location, not the chain of "
          "macros in between — macro_stack itself is not comparable with clang (only its two ends are, above)")
    bad = len(unclassified) + sum(1 for r in rows if r["not_comparable"])
    print(f"files: {len(rows)}  unclassified: {len(unclassified)}  not comparable: "
          f"{sum(1 for r in rows if r['not_comparable'])}  seconds: {time.time() - started:.1f}")
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all-nodes", action="store_true",
                        help="compare every node kind (expansion line/col, spelling file/line/col, argument)")
    parser.add_argument("--cases", action="store_true", help="with --all-nodes: tests/conformance/c_origin_cases/")
    parser.add_argument("--corpus", action="append")
    parser.add_argument("--file", action="append", help="only this .c (substring)")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--show", type=int, default=20)
    parser.add_argument("--no-write", action="store_true", help="do not add macro_calls to the oracle JSON")
    args = parser.parse_args(argv)
    if args.all_nodes:
        return main_all_nodes(args)
    import check_c_graph as check
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    jobs, excluded = [], defaultdict(int)
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for file in corpus["files"]:
            if args.file and not any(f in file for f in args.file):
                continue
            if file not in pp["files"]:
                excluded[name] += 1
                continue
            opath = check.oracle_path(name, corpus, file)
            if not json.loads(opath.read_text(encoding="utf-8"))["accepted"]:
                excluded[name] += 1
                continue
            jobs.append((name, file, str(opath), corpus))
    started = time.time()
    big = [j for j in jobs if os.path.getsize(j[1]) > 2_000_000]
    small = [j for j in jobs if j not in big]
    results = []
    if args.jobs > 1 and len(small) > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=20) as pool:
            results += pool.map(check_one, small, chunksize=2)
    else:
        results += [check_one(j) for j in small]
    results += [check_one(j) for j in big]
    if not args.no_write:
        for row in results:
            if "write" in row and not row["mismatches"]:
                path, data = row["write"]
                Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"target profile: {TARGET}")
    print(f"{'corpus':<30} {'files':>5} {'match':>5} {'mism.':>5} {'n/c':>4} {'excl.':>5} {'macro calls':>11}")
    order = [n for n in manifest["corpora"] if not args.corpus or n in args.corpus]
    total_bad = 0
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows:
            continue
        match = sum(1 for r in rows if not r["mismatches"] and not r["not_comparable"])
        bad = sum(1 for r in rows if r["mismatches"])
        nc = sum(1 for r in rows if r["not_comparable"])
        total_bad += bad + nc
        print(f"{name:<30} {len(rows):>5} {match:>5} {bad:>5} {nc:>4} {excluded[name]:>5} "
              f"{sum(r['macro_calls'] for r in rows):>11}")
    shown = 0
    for row in results:
        for m in row["mismatches"]:
            if shown < args.show:
                print(f"  MISMATCH {row['file']}: {m[0]} {m[1]}\n      clang: {json.dumps(m[2], ensure_ascii=False)[:400]}"
                      f"\n      orion: {json.dumps(m[3], ensure_ascii=False)[:400]}")
            shown += 1
    for row in results:
        if row["not_comparable"]:
            print(f"  NOT COMPARABLE {row['file']}: {row['not_comparable']}")
    print(f"files: {len(results)}  mismatching files: {sum(1 for r in results if r['mismatches'])}  "
          f"not comparable: {sum(1 for r in results if r['not_comparable'])}  "
          f"macro calls: {sum(r['macro_calls'] for r in results)}  seconds: {time.time() - started:.1f}")
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
