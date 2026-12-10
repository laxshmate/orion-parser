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

(b) and (c) are read twice and compared with two oracles (spec §12.8): the semantic reading (initializers in
their semantic order, nothing written inside a type) with the JSON oracle, the syntactic reading (everything as
written, the parameters' array bounds too) with libclang's cursors of the same .i (c_libclang_oracle; required —
without it every file fails with "libclang の正解役が無い").  (d) The integer constants of the origin file's
declarations (array lengths, enumerators, case values, bit widths, _Static_assert) are compared with libclang's.
(e) Per function, the GNU asm statements (Asm nodes; clang's GCCAsmStmt) in preorder: line, column and the
operand expressions (Orion kind, line, column of each output then input) — c_clang_oracle.asm_facts; and the
file-scope asm of the origin file (clang's FileScopeAsmDecl): line, column.  An oracle JSON without these keys
is out of date and counts as a mismatch (tools/conformance/c_oracle_asm.py writes them).
No function is set aside as "not comparable".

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
sys.path.insert(0, str(HERE))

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


# Two readings of a function body, for the two Clang oracles (spec §12.8, §12.14):
#   semantic  — what clang -ast-dump=json shows: no expression written inside a type (array lengths of
#               declarators, casts, …: the TypeLocs), and every brace-enclosed initializer in its semantic form
#               (Orion's Init semantic_index: subobject order, overridden / excess items dropped, a GNU range
#               value once per index);
#   syntactic — what libclang shows (c_libclang_oracle): every node as written, in source order.
# Every function is compared with both; nothing is set aside as "not comparable".
REORDERED = "比較不能"    # no function may be set aside: compare() reports any "incomparable" mark as a mismatch


def _origin_matches(data, origin):
    """The File node of the origin: same ``file``, or (a .i from WSL read back as a Windows path)
    the same ``path`` once /mnt/<drive>/ is spelled <drive>:/."""
    if data["file"] == origin:
        return True
    wanted = re.sub(r"^/mnt/([a-zA-Z])/", lambda m: m[1].upper() + ":/", origin).replace("\\", "/").lower()
    return str(data.get("path", "")).replace("\\", "/").lower() == wanted


def _in_type(g, parent, data, M):
    """True if the subtree under this ast edge is an expression written inside a type the JSON does not show."""
    if data["role"] == "typeof":            # the operand of __typeof__(expr): only in the TypeLoc
        return True
    if data["role"] != "size":
        return False
    kind = g.nodes[parent]["kind"]
    if kind == M.TYPE:                      # typedef: the type tree is dumped
        return False
    if kind == M.OPE and g.nodes[parent]["type"] in ("Sizeof", "Alignof") \
            and set(data.get("derivation", "").replace("[]", "")) == set():
        return False                        # sizeof(T[n]...): the VLA bounds are its children
    return True


def _ordered_children(g, node, M):
    children = [(d["index"], order, child, d) for order, (_, child, d) in
                enumerate(g.out_edges(node, data=True)) if d["layer"] == M.AST]
    children.sort(key=lambda c: (c[0], c[1]))
    return [(child, d) for _, _, child, d in children]


def _semantic_values(g, init, M):
    """The values of a top-level Init list in its semantic order (a value placed at several indices repeated)."""
    count = g.nodes[init].get("semantic_count")
    if count is None:
        return None
    slots = [None] * count
    stack = [init]
    while stack:
        node = stack.pop()
        for child, data in _ordered_children(g, node, M):
            d = g.nodes[child]
            if "semantic_index" in d:
                for index in d["semantic_index"]:
                    slots[index] = child
            elif d["kind"] == M.INIT and data["role"] in ("item", "value"):
                stack.append(child)
    return slots if all(slot is not None for slot in slots) else None


def _walk(g, body, semantic, M, asm_out=None):
    """(calls, call nodes, callee definition lines, counts, problems) of a function body read one way."""
    calls, call_nodes, call_defs = [], [], []
    counts = dict.fromkeys(KINDS, 0)
    problems = []
    asm = []
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        data = g.nodes[node]
        kind = data["kind"]
        if kind in (M.SEL, M.LOOP):
            counts[data["type"]] += 1
        elif kind == M.ASM:
            # [line, col, [[kind, line, col] of each operand]] — c_clang_oracle.asm_facts gives clang's
            operands = [[g.nodes[child]["kind"], g.nodes[child]["line"], g.nodes[child]["col"]]
                        for child, d in _ordered_children(g, node, M) if d["role"] in ("output", "input")]
            asm.append([data["line"], data["col"], operands])
        elif kind == M.CALL and data["resolved"] in M.DIRECT_RESOLUTIONS:
            # direct/external/builtin: the Func at the end of the certain call edge; implicit (no declaration
            # anywhere in the unit): the Unresolved callee, named as called
            edges = [(d["certainty"], v) for _, v, d in g.out_edges(node, data=True) if d["layer"] == M.CALL_LAYER]
            targets = [v for c, v in edges if c == M.CERTAIN] or \
                ([v for c, v in edges if c == M.UNRESOLVED_CALL] if data["resolved"] == M.IMPLICIT else [])
            target = g.nodes[targets[0]] if targets else None
            calls.append(target["name"] if target is not None else "<no call edge>")
            call_nodes.append(node)
            defined = target is not None and target["kind"] == M.FUNC and target.get("is_definition") \
                and not target.get("builtin")
            call_defs.append(target["line"] if defined else None)
        if semantic and kind == M.INIT and "semantic_count" in data:
            values = _semantic_values(g, node, M)
            if values is None:
                problems.append(f"初期化子の意味上の形を求められない ({data['line']}:{data['col']})")
                values = []
            stack.extend(reversed(values))
            continue
        if semantic and kind == M.INIT and data.get("length_unknown"):
            problems.append(f"初期化子の型が分からず意味上の形を求められない ({data['line']}:{data['col']})")
        # semantic: no expression written in a type; syntactic: no _Alignas(expr) — libclang does not visit the
        # arguments of attributes (AlignedAttr); the JSON shows them and the semantic reading compares them
        children = [(child, d) for child, d in _ordered_children(g, node, M)
                    if not (_in_type(g, node, d, M) if semantic else d["role"] == "align")]
        stack.extend(child for child, _ in reversed(children))
    if asm_out is not None:
        asm_out.extend(asm)
    return calls, call_nodes, call_defs, counts, problems


def facts_from_graph(g, origin):
    """(a), (b), (c) of the module docstring, read from the graph only, both ways.

    ``calls`` / ``counts`` / ``call_defs`` / ``call_nodes``: the semantic reading (the JSON oracle);
    ``syntactic_calls`` / ``syntactic_counts``: the syntactic reading (the libclang oracle);
    ``problems``: what kept the semantic reading from being computed (a mismatch when compared)."""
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
        roles = {child: {d["role"] for d in g.get_edge_data(func, child).values() if d["layer"] == M.AST}
                 for child, _ in ast_children(g, func)}
        body = [child for child, _ in ast_children(g, func) if "body" in roles[child]]
        # the JSON oracle reads the body; libclang the whole definition (a VLA bound of a parameter)
        whole = [child for child, _ in ast_children(g, func) if roles[child] & {"param", "body"}]
        asm = []
        calls, call_nodes, call_defs, counts, problems = _walk(g, body, True, M, asm)
        s_calls, s_nodes, _, s_counts, _ = _walk(g, whole, False, M)
        functions.append({"name": g.nodes[func]["name"], "calls": calls, "counts": counts, "call_defs": call_defs,
                          "asm": asm,
                          "call_nodes": call_nodes, "problems": problems,
                          "syntactic_calls": s_calls, "syntactic_counts": s_counts, "syntactic_call_nodes": s_nodes})
    return functions


# GCC's overloaded __sync builtins: Clang resolves `__sync_fetch_and_add(p, 1)` on an int to the sized builtin
# `__sync_fetch_and_add_4` (the callee its AST names); Orion keeps the name as written (it does not type the
# operand: spec 12.4).  Both sides are compared with the size suffix taken off.
_SYNC_SIZED = re.compile(r"(__sync_(?:fetch_and_(?:add|sub|or|and|xor|nand)|(?:add|sub|or|and|xor|nand)_and_fetch"
                         r"|bool_compare_and_swap|val_compare_and_swap|lock_test_and_set|lock_release|swap))"
                         r"_(?:1|2|4|8|16)$")


def _written_calls(names):
    return [_SYNC_SIZED.sub(r"\1", name) if isinstance(name, str) else name for name in names]


def constants_from_graph(g, origin):
    """(category, line, name, value) of the integer constants Orion computed for the declarations of the origin file
    (c_libclang_oracle.constant_facts gives clang's): array lengths of variable definitions / fields / typedefs
    (``array_lengths``), enumerator values, case values, bit widths, _Static_assert conditions."""
    from orionparser.graph import model as M
    files = [d["file"] for _, d in g.nodes(data=True) if d["kind"] == M.FILE and _origin_matches(d, origin)]
    if not files:
        return []
    main = files[0]
    out = []
    for node, d in g.nodes(data=True):
        if d.get("file") != main:
            continue
        kind = d["kind"]
        if kind == M.VAR:
            role = d.get("role")
            if d.get("array_lengths") and role in ("local", "field"):
                out.append(("array", d["line"], d["name"], list(d["array_lengths"])))
            elif role == "global" and d.get("array_lengths"):
                # every file-scope declaration that is not `extern` (clang's per-declaration facts), with the
                # composite type at that declaration (C17 6.2.7; the record's ``array_lengths``)
                for record in d.get("decls") or ():
                    if record.get("storage") != "extern" and record.get("array_lengths") \
                            and record.get("file") == main:
                        out.append(("array", record["line"], d["name"], list(record["array_lengths"])))
            if role == "enumerator":
                out.append(("enumerator", d["line"], d["name"], d.get("value")))
            if role == "field" and any(e.get("role") == "width" for _, _, e in g.out_edges(node, data=True)):
                out.append(("bit-width", d["line"], d["name"], d.get("bit_width")))
        elif kind == M.TYPE and d.get("category") == "typedef" and d.get("array_lengths"):
            out.append(("array", d["line"], d["name"], list(d["array_lengths"])))
        elif kind == M.SEL and d.get("type") == "case":
            out.append(("case", d["line"], "", [d.get("value")] + ([d.get("last_value")] if d.get("range") else [])))
        elif kind == M.OPE and d.get("type") == "StaticAssert":
            out.append(("static-assert", d["line"], "", d.get("value")))
    return out


def compare_constants(theirs, ours):
    """Mismatch records for the constants (both sides as multisets of (category, line, name, value))."""
    a = Counter((c, line, name, repr(value)) for c, line, name, value in theirs)
    b = Counter((c, line, name, repr(value)) for c, line, name, value in ours)
    out = []
    for item in sorted((a - b).elements()):
        out.append((item[2] or item[0], f"constant {item[0]} (line {item[1]})", item[3],
                    next((v for c, l, n, v in b if (c, l, n) == item[:3]), "-")))
    for item in sorted((b - a).elements()):
        if not any((c, l, n) == item[:3] for c, l, n, _ in a):
            out.append((item[2] or item[0], f"constant {item[0]} (line {item[1]})", "-", item[3]))
    return out


def _asm_equal(theirs, ours):
    """The asm facts are equal.  Columns are compared where both sides know the source column: clang's is None
    where the .i column is not the source's (c_clang_oracle._SourceColumns: a macro expanded or a comment removed
    before it on that line), Orion's is 0 for a node made inside a macro expansion of a .i from an external
    preprocessor (spec §12.3).  The exact places of those are compared on the .c (check_c_macro_origin
    --all-nodes)."""
    def same(a, b):
        return a[0] == b[0] and (a[1] is None or b[1] == 0 or a[1] == b[1])
    return len(theirs) == len(ours) and all(
        same(a, b) and len(a[2]) == len(b[2]) and all(x[0] == y[0] and same(x[1:], y[1:]) for x, y in zip(a[2], b[2]))
        for a, b in zip(theirs, ours))


def file_asm_from_graph(g, origin):
    """[[line, col]] of the file-scope asm (Asm type=file) of the origin file, in order."""
    from orionparser.graph import model as M
    files = [d["file"] for _, d in g.nodes(data=True) if d["kind"] == M.FILE and _origin_matches(d, origin)]
    if not files:
        return []
    return sorted([d["line"], d["col"]] for _, d in g.nodes(data=True)
                  if d["kind"] == M.ASM and d.get("type") == "file" and d["file"] == files[0])


def compare_file_asm(theirs, ours):
    """Mismatch records for the file-scope asm (clang's FileScopeAsmDecl, c_clang_oracle ``file_asm``)."""
    if theirs is None:
        return [("*", "file-scope asm", "oracle JSON without 'file_asm' (write it again)", ours)]
    if len(theirs) != len(ours) or not all(_asm_equal([a + [[]]], [b + [[]]]) for a, b in zip(sorted(theirs), ours)):
        return [("*", "file-scope asm", theirs, ours)]
    return []


def compare(expected, actual, syntactic=None):
    """Mismatch records: (function, item, expected, actual).

    ``expected``: the JSON oracle's functions (semantic reading); ``syntactic``: libclang's (name, calls, counts)
    per function (c_libclang_oracle.syntactic_facts), compared with the syntactic reading — every function both
    ways."""
    out = []
    names_e = [f["name"] for f in expected]
    names_a = [f["name"] for f in actual]
    if names_e != names_a:
        out.append(("*", "functions", names_e, names_a))
    if syntactic is not None and [f["name"] for f in syntactic] != names_a:
        out.append(("*", "functions (libclang)", [f["name"] for f in syntactic], names_a))
    by_name = defaultdict(list)
    for function in actual:
        by_name[function["name"]].append(function)
    lc_by_name = defaultdict(list)
    for function in syntactic or ():
        lc_by_name[function["name"]].append(function)
    seen = Counter()
    for function in expected:
        name = function["name"]
        candidates = by_name.get(name, [])
        if seen[name] >= len(candidates):
            continue
        mine = candidates[seen[name]]
        theirs = lc_by_name.get(name, [])
        lc = theirs[seen[name]] if seen[name] < len(theirs) else None
        seen[name] += 1
        for problem in mine.get("problems") or ():
            out.append((name, "semantic form", "computed", problem))
        if mine.get("incomparable"):
            out.append((name, "not comparable", [], mine["incomparable"]))
        if _written_calls(function["calls"]) != _written_calls(mine["calls"]):
            out.append((name, "calls", function["calls"], mine["calls"]))
        elif "call_defs" in function and function["call_defs"] != mine.get("call_defs"):
            # which definition each call reaches (an implicit call to a later definition, …)
            out.append((name, "callee definition lines", function["call_defs"], mine.get("call_defs")))
        for kind in KINDS:
            if function["counts"].get(kind, 0) != mine["counts"][kind]:
                out.append((name, kind, function["counts"].get(kind, 0), mine["counts"][kind]))
        # GNU asm statements: place and operands (an oracle JSON without the key is out of date: a difference)
        if "asm" not in function:
            out.append((name, "asm statements", "oracle JSON without 'asm' (write it again)", mine.get("asm", [])))
        elif not _asm_equal(function["asm"], mine.get("asm", [])):
            out.append((name, "asm statements", function["asm"], mine.get("asm", [])))
        if syntactic is None:
            continue
        if lc is None:
            out.append((name, "libclang", "function", "missing"))
            continue
        if _written_calls(lc["calls"]) != _written_calls(mine["syntactic_calls"]):
            out.append((name, "calls (syntactic, libclang)", lc["calls"], mine["syntactic_calls"]))
        for kind in KINDS:
            if lc["counts"].get(kind, 0) != mine["syntactic_counts"][kind]:
                out.append((name, kind + " (syntactic, libclang)", lc["counts"].get(kind, 0),
                            mine["syntactic_counts"][kind]))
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
              "nodes": 0, "edges": 0, "tier": oracle.get("tier", "strict"),
              "flags": oracle.get("flags", []), "libclang_seconds": 0.0}
    started = time.time()
    try:
        if source is not None:
            # --from-source: the .c through the built-in preprocessor, with the flags the .i was made with
            unit = analyze_c_unit(file, include_dirs=source["include_dirs"], defines=GCC_OVERRIDE + source["defines"],
                                  undefines=[d.split("=")[0] for d in GCC_OVERRIDE], root=root,
                                  lenient=result["tier"] == "lenient")
            result["provenance"] = unit.provenance
        else:
            # a file clang takes only in its lenient tier: Orion's lenient option (spec §12.8)
            unit = analyze_c_unit(ipath, root=root, lenient=result["tier"] == "lenient")
        graph = build_c_graph(unit, root=root)
        del unit
        problems = validate_graph(graph)
        result["problems"] = len(problems)
        result["problem_sample"] = problems[:3]
        result["nodes"], result["edges"] = graph.number_of_nodes(), graph.number_of_edges()
        result["fallbacks"] = graph.graph.get("location_fallbacks", 0)
        actual = facts_from_graph(graph, origin)
        orion_constants = constants_from_graph(graph, origin)
        orion_file_asm = file_asm_from_graph(graph, origin)
        del graph
        result["seconds"] = round(time.time() - started, 2)       # Orion's own time (the graph)
        if actual is None:
            result["mismatches"].append(("*", "origin", origin, "no File node"))
        else:
            # the second oracle: libclang's syntactic form of the same .i (c_libclang_oracle)
            import c_libclang_oracle as lco
            from c_clang_oracle import LENIENT_FLAGS
            lc_started = time.time()
            constants = []
            try:
                syntactic = lco.syntactic_facts(ipath, origin, LENIENT_FLAGS if result["tier"] == "lenient" else (),
                                                constants=constants)
            except lco.OracleMissing as error:
                syntactic = None
                result["mismatches"].append(("*", "oracle", "libclang", str(error)))
            result["libclang_seconds"] = round(time.time() - lc_started, 2)
            result["mismatches"] += compare(oracle["functions"], actual, syntactic)
            result["mismatches"] += compare_file_asm(oracle.get("file_asm"), orion_file_asm)
            if syntactic is not None:
                result["constants"] = Counter(c for c, _, _, _ in constants)
                result["mismatches"] += compare_constants(constants, orion_constants)
    except Exception as error:  # parse failure etc. counts as a mismatch
        message = f"{type(error).__name__}: {error}"
        if not isinstance(error, ValueError):
            message += " | " + traceback.format_exc(limit=3).replace("\n", " ")[-400:]
        result["mismatches"].append(("*", "parse", "accepted by clang", message[:600]))
    result.setdefault("seconds", round(time.time() - started, 2))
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
    parser.add_argument("--target", metavar="SPEC",
                        help="the target the corpus root was made for (a folder or builtin:<name>; "
                             "fetch_c_corpus.py derive): sets ORION_C_TARGET for the analysis; the oracle's "
                             "triple comes from the manifest's clang_target (default: unchanged)")
    parser.add_argument("--from-source", action="store_true",
                        help="analyze each .c with the default (built-in) preprocessor instead of reading the .i")
    args = parser.parse_args(argv)

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("clang_target"):
        os.environ["ORION_CLANG_TARGET"] = manifest["clang_target"]     # c_clang_oracle / c_libclang_oracle flags
    if args.target:
        os.environ["ORION_C_TARGET"] = args.target                       # inherited by the worker processes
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
    else:
        from orionparser.languages.c.preprocess import select_preprocessor
        print(f"target of the analysis: {select_preprocessor().info().get('target')}")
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
    header = (f"{'corpus':<30} {'files':>5} {'strict':>6} {'lenient':>7} {'mism.':>5} "
              f"{'excl.':>5} {'funcs':>6} {'nopos':>5} {'nodes':>9} {'edges':>9}")
    print("files = compared files; strict / lenient = files whose every function matches both oracles (the JSON "
          "for the semantic reading, libclang for the syntactic one), by the clang tier that accepted them; "
          "mism. = files with a mismatch; excl. = files out of scope")
    print(header)
    print("-" * len(header))
    total_mismatch = 0
    order = [n for n in manifest["corpora"] if (not args.corpus or n in args.corpus)]
    for name in order:
        rows = [r for r in results if r["corpus"] == name]
        if not rows and not excluded[name]:
            continue
        total_mismatch += sum(len(r["mismatches"]) for r in rows)
        full = [r for r in rows if not r["mismatches"]]
        strict = sum(1 for r in full if r["tier"] == "strict")
        lenient = sum(1 for r in full if r["tier"] == "lenient")
        print(f"{name:<30} {len(rows):>5} {strict:>6} {lenient:>7} {sum(1 for r in rows if r['mismatches']):>5} "
              f"{len(excluded[name]):>5} "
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
    constants = Counter()
    for r in results:
        constants.update(r.get("constants") or {})
    print(f"\nconstant expressions compared with clang (libclang: array lengths, enumerators, case values, bit widths, "
          f"_Static_assert): {sum(constants.values())} {dict(sorted(constants.items()))}; not solved by Orion: "
          f"{sum(1 for r in results for m in r['mismatches'] if m[1].startswith('constant') and m[3] in (None, '?'))}")
    print(f"\nfiles checked: {len(results)}  out of scope: {sum(len(v) for v in excluded.values())}  "
          f"functions compared with both oracles: {sum(r['functions'] for r in results)}  "
          f"mismatches: {total_mismatch}  seconds: {time.time() - started:.1f}")
    print("slowest (Orion: preprocessing, parse, graph; libclang separately): " +
          ", ".join(f"{Path(r['file']).name} {r['seconds']}s (libclang {r['libclang_seconds']}s)" for r in slow))
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if total_mismatch or nopos else 0


if __name__ == "__main__":
    sys.exit(main())
