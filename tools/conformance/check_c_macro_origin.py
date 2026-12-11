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
oracle; a file where they do not fails with the reason (there is no "not comparable" outcome).
Orion analyzes the .c with the built-in preprocessor (provenance "recorded").  The result is written into
the oracle JSON as ``macro_calls`` per function (other keys unchanged) unless --no-write.
Exit code 1 on any mismatch or any failed file (an oracle that cannot run, a guard that does not hold).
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
    """A comparable spelling of a file: /usr/... for the sysroot, a normalized Windows path otherwise (the GNU view
    of a .c, ``_gnu_view``, is spelled as the .c)."""
    if path is None or str(path).startswith("<"):
        return path
    text = str(path).replace("\\", "/")
    root = str(sysroot).replace("\\", "/").rstrip("/")
    if text.lower().startswith(root.lower() + "/"):
        return text[len(root):]
    if text.startswith("/"):
        return text
    out = os.path.normcase(os.path.abspath(text)).replace("\\", "/")
    return _VIEWS.get(out, out)


# GNU-mode views of .c files in this process: the view's normalized path -> the .c's (audit8 A5)
_VIEWS = {}
VIEW_STATS = {"same": 0, "copy": 0}


def _gnu_view(file, include_dirs, options, extra, work):
    """The source clang and libclang read for ``file``: the .c itself when GNU cpp 11 and clang preprocess it to the
    same tokens, else GCC's resolved copy beside it (c_gnu_pp_oracle.gnu_view; ValueError when there is no GNU
    view).  -> (kind, path to give clang)."""
    import c_clang_oracle as oracle
    import c_gnu_pp_oracle as gp
    flags, _, _ = oracle.source_flags(str(TARGET), include_dirs, options, extra, work)
    kind, view = gp.gnu_view(file, flags, include_dirs, options)
    if kind == "copy":
        key = os.path.normcase(os.path.abspath(str(view))).replace("\\", "/")
        _VIEWS[key] = os.path.normcase(os.path.abspath(file)).replace("\\", "/")
    return kind, str(view)


def _drop_views():
    for key in list(_VIEWS):
        try:
            os.unlink(key)
        except OSError:
            pass
        del _VIEWS[key]


def clang_side(job, work):
    import c_clang_oracle as oracle
    name, file, opath, corpus = job
    stored = json.loads(Path(opath).read_text(encoding="utf-8"))
    extra = oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else ()
    options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in OVERRIDE] + \
        [("D", d) for d in corpus["defines"]]
    # GNU mode: clang reads the .c as GNU cpp does (audit8 A5)
    try:
        kind, view = _gnu_view(file, corpus["include_dirs"], options, extra, work)
    except ValueError as error:
        return stored, None, f"GNU の見方が無い: {error}"
    VIEW_STATS[kind] += 1
    result = oracle.run_source(view, str(TARGET), include_dirs=corpus["include_dirs"], options=options,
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
    # (a file clang takes only in its lenient tier: Orion's lenient option, spec §12.8)
    lenient = json.loads(Path(opath).read_text(encoding="utf-8")).get("tier") == "lenient" if opath else False
    unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=OVERRIDE + corpus["defines"],
                          undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"], lenient=lenient)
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
    row = {"corpus": name, "file": file, "mismatches": [], "macro_calls": 0, "failed": None}
    with tempfile.TemporaryDirectory() as work:
        try:
            stored, expected, reason = clang_side(job, work)
        except Exception as error:      # clang failed to run, JSON broken …
            row["failed"] = f"clang: {type(error).__name__}: {error}"[:300]
            return row
        finally:
            row["view"] = "copy" if _VIEWS else "same"
            _drop_views()
    if reason is not None:
        row["failed"] = reason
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
CASES = HERE.parents[1] / "tests" / "conformance" / "c_origin_cases"
C_CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"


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
    return (eline, ecol, sfile, sline, scol, None if arg is None else bool(arg))


def _orion_place(paths):
    def place_of(d):
        spelled = d.get("spelling_file")
        return (d["line"], d["col"], paths.get(spelled, spelled), d.get("spelling_line"), d.get("spelling_col"),
                bool(d.get("from_arg")))
    return place_of


def _libclang_args(flags):
    out, skip = [], False
    for flag in flags:
        if skip:
            skip = False
            continue
        if flag == "-Xclang":
            skip = True
            continue
        if flag == "-fsyntax-only":
            continue
        out.append(flag)
    return out


def all_nodes_one(job):
    try:
        row = _all_nodes_one(job)
    finally:
        copied = bool(_VIEWS)
        _drop_views()
    row["view"] = "copy" if copied else row.get("view", "same")
    return row


def _all_nodes_one(job):
    import c_clang_oracle as oracle
    import c_libclang_oracle as lc
    import c_node_map as nm
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, opath, corpus = job
    table = nm.load_table()
    row = {"corpus": name, "file": file, "kinds": {}, "mismatches": [], "unknown": set(), "failed": None,
           "validation": Counter(), "functions": 0, "undetermined": 0}
    defines = OVERRIDE + list(corpus["defines"])
    stored = json.loads(Path(opath).read_text(encoding="utf-8")) if opath else {"tier": "strict"}
    extra = (oracle.LENIENT_FLAGS if stored.get("tier") == "lenient" else []) + list(corpus.get("clang_flags", ()))
    options = [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in defines]
    started = time.time()
    with tempfile.TemporaryDirectory() as work:
        holder = {}

        def walker(function):
            sysroot = holder.get("sysroot")
            return nm.json_nodes(function, table, oracle._place)

        try:
            # GNU mode: clang and libclang read the .c as GNU cpp does (audit8 A5)
            kind, view = _gnu_view(file, corpus["include_dirs"], options, extra, work)
        except ValueError as error:
            row["failed"] = f"GNU の見方が無い: {error}"[:300]
            return row
        row["view"] = kind
        try:
            result = oracle.run_source(view, str(TARGET), include_dirs=corpus["include_dirs"], options=options,
                                       extra_flags=extra, work=work, all_nodes=walker)
        except Exception as error:
            row["failed"] = f"clang: {type(error).__name__}: {error}"[:300]
            return row
        if not result["accepted"]:
            row["failed"] = "clang が .c を受理しない: " + (result["diagnostics"] or [{"message": "?"}])[0]["message"]
            return row
        flags, predef, _ = oracle.source_flags(str(TARGET), corpus["include_dirs"], options, extra, work)
        try:
            tu, errors = lc.parse(view, _libclang_args(flags))
        except lc.OracleMissing as error:
            row["failed"] = str(error)
            return row
        if errors:
            row["failed"] = "libclang が .c を受理しない: " + errors[0]
            return row
        tree = lc.Tree(tu)
        generic_query = None
        if any(k == "GenericArrayType" for f in result["functions"] for k, _ in f["nodes"][1]):
            generic_query = nm.generic_type_nodes(view, _libclang_args(flags), table)
        trees = lc.function_trees(tu, os.path.normcase(os.path.abspath(view)))
    if opath and [(f["name"], f["calls"], f["counts"]) for f in result["functions"]] != \
            [(f["name"], f["calls"], f["counts"]) for f in stored["functions"]]:
        row["failed"] = "clang の .c の解析が .i の正解と違う"
        return row
    if [n for n, _ in trees] != [f["name"] for f in result["functions"]]:
        row["failed"] = "libclang と JSON の関数の並びが違う"
        return row
    sysroot = result["sysroot"]
    try:
        unit = analyze_c_unit(file, include_dirs=corpus["include_dirs"], defines=defines,
                              undefines=[d.split("=")[0] for d in OVERRIDE], root=corpus["root"],
                              lenient=stored.get("tier") == "lenient")
        g = build_c_graph(unit, root=corpus["root"])
    except Exception as error:      # Orion's side broke: the file is reported as failed, not a traceback
        row["failed"] = f"{type(error).__name__}: {error}"[:300].replace("\n", " ")
        return row
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    origin = corpus["origin_markers"].get(file, file) if "origin_markers" in corpus else file
    files = [n for n, d in g.nodes(data=True) if d["kind"] == "File" and check._origin_matches(d, origin)]
    main = g.nodes[files[0]]["file"] if files else None
    definitions = []
    for _, func, data in g.out_edges(files[0], data=True) if files else ():
        if data["layer"] == "ast" and data.get("definition") and g.nodes[func]["kind"] == "Func" \
                and g.nodes[func]["file"] == main:
            definitions.append((data["index"], func))
    definitions.sort()
    if [g.nodes[f]["name"] for _, f in definitions] != [f["name"] for f in result["functions"]]:
        row["mismatches"].append(("*", "functions", [f["name"] for f in result["functions"]],
                                  [g.nodes[f]["name"] for _, f in definitions]))
        return row
    orion_place = _orion_place(paths)
    for function, (_, root), (_, func) in zip(result["functions"], trees, definitions):
        row["functions"] += 1
        json_list, json_regions, validation, unknown = function["nodes"]
        generic_types = [p for k, p in json_regions if k == "GenericArrayType"]
        json_regions = [(k, p) for k, p in json_regions if k != "GenericArrayType"]
        lc_list, lc_regions, lc_unknown = nm.libclang_nodes(tree, root, table)
        if generic_types:
            # array lengths in the types of _Generic associations: from clang-query (c_node_map)
            selections, _ = nm.generic_selections(tree, root)
            in_macro = sum(1 for p in generic_types if p[6])
            if in_macro:
                lc_unknown.add(f"a _Generic with array types inside a macro expansion: {in_macro}")
            found, query_unknown = generic_query
            lc_unknown |= query_unknown
            lc_list = lc_list + nm.generic_nodes_in(found, selections)
        try:
            mine, orion_unknown = nm.orion_nodes(g, func, orion_place, table)
        except Exception as error:
            row["failed"] = f"{type(error).__name__}: {error}"[:300].replace("\n", " ")
            return row
        row["unknown"] |= unknown | lc_unknown | orion_unknown
        theirs = [(k, label, _key(p, sysroot)) for k, label, p in json_list]
        shown = Counter((k, key) for k, _, key in theirs)
        for k, label, p in lc_list:
            key = _key(p, sysroot)
            if label.endswith(":sizeof-type") and shown[(k, key)] > 0:
                shown[(k, key)] -= 1        # a VLA bound of sizeof / _Alignof: the JSON has it already
                continue
            theirs.append((k, label, key))
        row["undetermined"] += sum(1 for _, _, key in theirs if key[5] is None)
        ours = [(k, label, _key(p, sysroot)) for k, label, p in mine]
        # the JSON's InitListExpr / OffsetOfExpr subtrees are taken from libclang: same subtrees, and every JSON
        # node inside them is found in libclang's syntactic form at the same place
        if Counter(k for k, _ in json_regions) != Counter(k for k, _ in lc_regions) or \
                Counter(_key(p, sysroot) for _, p in json_regions) != Counter(_key(p, sysroot) for _, p in lc_regions):
            row["validation"]["regions differ"] += 1
            row["mismatches"].append((function["name"], "regions", sorted(map(str, json_regions)),
                                      sorted(map(str, lc_regions))))
        lc_in_regions = Counter((k, _key(p, sysroot)) for k, _, p in lc_list)
        json_valid = Counter((k, _key(p, sysroot)) for k, _, p in validation)
        missing = json_valid - lc_in_regions
        row["validation"]["json nodes in regions"] += sum(json_valid.values())
        if missing:
            row["validation"]["json node not in libclang"] += sum(missing.values())
            row["mismatches"].append((function["name"], "validation", sorted(map(str, missing.elements()))[:5], []))
        a = Counter((k, key) for k, _, key in theirs)
        b = Counter((k, key) for k, _, key in ours)
        for kind in sorted({k for k, _ in a} | {k for k, _ in b}):
            stats = row["kinds"].setdefault(kind, Counter())
            ak = Counter({key: n for key, n in a.items() if key[0] == kind})
            bk = Counter({key: n for key, n in b.items() if key[0] == kind})
            stats["clang"] += sum(ak.values())
            stats["orion"] += sum(bk.values())
            stats["common"] += sum((ak & bk).values())
        labels_a = {(k, key): label for k, label, key in theirs}
        labels_b = {(k, key): label for k, label, key in ours}
        for item in (a - b).elements():
            row["mismatches"].append((function["name"], "clang only", labels_a.get(item), item))
        for item in (b - a).elements():
            row["mismatches"].append((function["name"], "orion only", labels_b.get(item), item))
    row["seconds"] = round(time.time() - started, 2)
    return row


def main_all_nodes(args):
    import c_node_map as nm
    import check_c_graph as check
    jobs = []
    if args.cases:
        for path in sorted(CASES.glob("*.c")):
            first = path.read_text(encoding="utf-8").split("\n", 1)[0]
            m = re.match(r"// ORIGIN-D: (.*)", first)
            corpus = {"include_dirs": [str(CASES)], "defines": m.group(1).split() if m else [], "root": str(CASES)}
            jobs.append(("c_origin_cases", str(path), None, corpus))
        # and the per-construct cases of check_c_cases that clang accepts with the strict flags
        expected = json.loads((C_CASES / "expected.json").read_text(encoding="utf-8"))
        for path in sorted(C_CASES.glob("*.c")):
            row = expected.get(path.name, {})
            if row.get("result") == "match" and row.get("tier") == "strict":
                corpus = {"include_dirs": [str(C_CASES)], "defines": [], "root": str(C_CASES),
                          "clang_flags": row.get("clang_flags", [])}
                jobs.append(("c_cases", str(path), None, corpus))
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
    table = nm.load_table()
    total = defaultdict(Counter)
    for r in rows:
        for kind, stats in r["kinds"].items():
            total[kind].update(stats)
    print(f"node-kind table: {nm.TABLE.name}, {len(table.rows)} rows "
          f"(json {sum(1 for t in table.rows if t.side == 'json')}, libclang "
          f"{sum(1 for t in table.rows if t.side == 'libclang')}, orion {sum(1 for t in table.rows if t.side == 'orion')})")
    print("all node kinds (place of the expansion: line, col; spelling: file, line, col; macro argument):")
    print(f"{'kind':<6} {'clang':>8} {'orion':>8} {'common':>8} {'rate':>8}")
    for kind in sorted(total):
        t = total[kind]
        rate = t["common"] / max(t["clang"], t["orion"], 1)
        print(f"{kind:<6} {t['clang']:>8} {t['orion']:>8} {t['common']:>8} {rate:>8.3%}")
    allc = sum(t["clang"] for t in total.values())
    allo = sum(t["orion"] for t in total.values())
    common = sum(t["common"] for t in total.values())
    print(f"{'all':<6} {allc:>8} {allo:>8} {common:>8} {common / max(allc, allo, 1):>8.3%}")
    validation = Counter()
    for r in rows:
        validation.update(r["validation"])
    print(f"libclang cross-check: {validation['json nodes in regions']} JSON nodes inside InitListExpr / OffsetOfExpr, "
          f"not found at the same place in libclang's syntactic form: {validation['json node not in libclang']}, "
          f"subtrees not paired: {validation['regions differ']}")
    undetermined = sum(r["undetermined"] for r in rows)
    print(f"places libclang could not decide (macro argument?): {undetermined}")
    unknown = sorted(set().union(*(r["unknown"] for r in rows))) if rows else []
    print(f"kinds without a row in the table: {len(unknown)}")
    for item in unknown[:args.show]:
        print(f"  {item}")
    mismatches = [(r["file"],) + m for r in rows for m in r["mismatches"]]
    print(f"mismatches: {len(mismatches)}")
    for item in mismatches[:args.show]:
        print(f"  {Path(item[0]).name} {item[1]} {item[2]}: {item[3]} {item[4]}")
    for r in rows:
        if r["failed"]:
            print(f"  FAILED {r['file']}: {r["failed"]}")
    print("macro_stack: neither clang's JSON nor libclang gives the chain of macros between the outermost expansion "
          "and the spelling (only its two ends and the argument flag, compared above): macro_stack is not compared")
    failed = sum(1 for r in rows if r["failed"])
    copies = [r["file"] for r in rows if r.get("view") == "copy"]
    print(f"GNU view (GNU cpp 11 and clang preprocess the .c alike, else clang reads GCC's resolved copy): "
          f"the .c itself {len(rows) - len(copies)}, the GCC-resolved copy {len(copies)}"
          + (f" ({', '.join(os.path.basename(c) for c in copies[:10])})" if copies else ""))
    print(f"files: {len(rows)}  functions: {sum(r['functions'] for r in rows)}  mismatches: {len(mismatches)}  "
          f"unknown kinds: {len(unknown)}  undetermined: {undetermined}  failed files: {failed}  "
          f"seconds: {time.time() - started:.1f}")
    return 1 if mismatches or unknown or undetermined or failed or validation["json node not in libclang"] \
        or validation["regions differ"] else 0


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
    print(f"{'corpus':<30} {'files':>5} {'match':>5} {'mism.':>5} {'fail':>4} {'excl.':>5} {'macro calls':>11}")
    order = [n for n in manifest["corpora"] if not args.corpus or n in args.corpus]
    total_bad = 0
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows:
            continue
        match = sum(1 for r in rows if not r["mismatches"] and not r["failed"])
        bad = sum(1 for r in rows if r["mismatches"])
        nc = sum(1 for r in rows if r["failed"])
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
        if row["failed"]:
            print(f"  NOT COMPARABLE {row['file']}: {row["failed"]}")
    copies = [r["file"] for r in results if r.get("view") == "copy"]
    print(f"GNU view: the .c itself {len(results) - len(copies)}, the GCC-resolved copy {len(copies)}"
          + (f" ({', '.join(os.path.basename(c) for c in copies[:10])})" if copies else ""))
    print(f"files: {len(results)}  mismatching files: {sum(1 for r in results if r['mismatches'])}  "
          f"failed: {sum(1 for r in results if r['failed'])}  "
          f"macro calls: {sum(r['macro_calls'] for r in results)}  seconds: {time.time() - started:.1f}")
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
