"""Small per-construct regression corpus checked against Clang (tests/conformance/c_cases/).

    python tools/conformance/check_c_cases.py            # compare with expected.json, print a table
    python tools/conformance/check_c_cases.py --write    # (re)write expected.json from the current result

Each ``*.c`` is preprocessed (GNU cpp, same GCC-version override as fetch_c_corpus.CPP_FLAGS),
checked by the Clang oracle (strict, then lenient), turned into a graph, and every function is compared
with two oracles (docs/specs/c-property-graph-spec.md §12.8, §12.14):

  * clang -ast-dump=json (the semantic form): the calls / branch counts of the function body read the
    semantic way (initializers in their semantic order, excess / overridden items dropped, no expression
    written inside a type) — check_c_graph.compare;
  * libclang (the syntactic form, c_libclang_oracle): the same read as written, with the expressions in types;
  * the items clang drops from the semantic form (libclang's syntactic items whose value the JSON's semantic
    form does not have) are exactly those Orion marks ``excess`` / ``overridden``;
  * the integer constants (array lengths, enumerators, case values, bit widths, _Static_assert) equal
    clang's (libclang), check_c_graph.compare_constants;
  * the GNU asm statements of each function (place, operand expressions) equal clang's GCCAsmStmt
    (check_c_graph.compare, c_clang_oracle.asm_facts).

A case whose first line is ``// CLANG-FLAGS: …`` gives Clang (both tiers, JSON and libclang) those flags too.

The outcome of a file is one of:

  match           every function compared both ways and equal
  mismatch        a difference (never expected: the test fails)
  orion-rejects   Clang accepts it, Orion does not parse it (the reason is recorded)
  clang-rejects   Clang rejects it in both tiers (not compared; whether Orion accepts or rejects it is recorded in
                  expected.json, so a change shows)

There is no "not comparable" outcome.  libclang is required (pip libclang==18.1.1 and the LLVM dll): without it the
run fails with "libclang の正解役が無い".  Exit code 1 on a mismatch, or when a file's row differs from expected.json.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]   # fetch_c_corpus.CPP_FLAGS


def available():
    import shutil
    from orionparser.languages.c.preprocess import PreprocessorNotFound, select_preprocessor
    if not shutil.which("clang"):
        return False
    try:
        select_preprocessor()
    except PreprocessorNotFound:
        return False
    return True


def _json_init_places(ipath, flags):
    """{(.i line, col)} of the expression nodes inside the semantic form of every InitListExpr of the unit (clang's
    JSON), and the multiset of the InitListExpr places — what clang kept."""
    import subprocess
    import c_clang_oracle as oracle
    run = subprocess.run(["clang", *oracle.CLANG_FLAGS, *flags, str(ipath)], capture_output=True)
    data = oracle._loads(run.stdout)
    state = oracle._LocState()
    state.walk(data)
    kept, lists = Counter(), Counter()
    stack = [(data, False)]
    while stack:
        node, inside = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind", "")
        if kind == "InitListExpr":
            inside = True
        if inside and kind and not kind.endswith("Type") and kind != "ImplicitValueInitExpr":
            begin = oracle._begin(node)
            at = begin.get("_at") if begin else None
            if at is not None and at[1] is not None:
                # (the JSON's columns count UTF-8 bytes, libclang's places here characters: spec §12.3)
                (lists if kind == "InitListExpr" else kept)[oracle.char_place(at, begin.get("col"))] += 1
        stack.extend((child, inside) for child in oracle.children(node))
    return kept, lists


def _libclang_dropped(ipath, flags, kept, lists, main):
    """Per InitListExpr of the syntactic form (libclang, preorder), the item flags: True = clang dropped it (no
    node of the item's value is in the semantic form: excess or overridden)."""
    import c_libclang_oracle as lc
    base = [f for f in __import__("c_clang_oracle").CLANG_FLAGS if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")]
    tu, errors = lc.parse(str(ipath), [*base, *flags])
    if errors:
        raise ValueError(errors[0])
    tree = lc.Tree(tu)
    out = []

    def places(node):
        found = []
        stack = [node]
        while stack:
            n = stack.pop()
            _, line, col = tree.expansion(n.begin)
            if n.kind == "INIT_LIST_EXPR":
                found.append(("list", line, col))
            elif n.cursor.kind.is_expression() and n.kind not in ("UNEXPOSED_EXPR", "PAREN_EXPR"):
                found.append(("expr", line, col))
            stack.extend(n.children)
        return found

    # (the operand of `typeof(expr)`: clang's JSON writes the type, not the expression — its lists are in neither
    # form and are left out, as _orion_dropped leaves out the lists under a "typeof" AST edge)
    import re
    raw = Path(ipath).read_bytes()
    typeof_parens = {m.end() - 1 for m in re.finditer(rb"\b(?:__typeof__|__typeof|typeof)\s*\(", raw)}

    from c_clang_oracle import norm_path
    for cursor in tu.cursor.get_children():
        name, _, _ = lc.presumed(cursor.location)
        if not name or norm_path(name) != norm_path(main):
            continue
        root = lc._tree(cursor)
        stack = [root]
        while stack:
            node = stack.pop()
            if typeof_parens and tree._file_location(node.begin)[3] in typeof_parens:
                continue
            if node.kind == "INIT_LIST_EXPR":
                flags_ = []
                for item in node.children:
                    value = item
                    if item.kind == "UNEXPOSED_EXPR" and lc.token_text(tree, item.begin) in (".", "["):
                        value = item.children[-1]
                    found = places(value)
                    present = any((kept if k == "expr" else lists)[(line, col)] for k, line, col in found)
                    flags_.append(not present)
                out.append(flags_)
            stack.extend(reversed(node.children))
    return out


def _under_typeof(graph, node):
    """``node`` is in the operand of a `typeof(expr)` (under an AST edge of role "typeof")."""
    from orionparser.graph import model as M
    seen = set()
    while node not in seen:
        seen.add(node)
        parents = [(u, e) for u, _, e in graph.in_edges(node, data=True) if e.get("layer") == M.AST]
        if not parents:
            return False
        if any(e.get("role") == "typeof" for _, e in parents):
            return True
        node = parents[0][0]
    return False


def _orion_dropped(graph, main):
    """Per Init(list) of the origin file in preorder (by position), the item flags excess / overridden."""
    import check_c_graph as check
    from orionparser.graph import model as M
    files = [d["file"] for _, d in graph.nodes(data=True) if d["kind"] == M.FILE and check._origin_matches(d, main)]
    lists = sorted((d["line"], d["col"], n) for n, d in graph.nodes(data=True)
                   if d["kind"] == M.INIT and d.get("type") == "list" and files and d["file"] == files[0]
                   and not _under_typeof(graph, n))
    out = []
    for _, _, node in lists:
        items = sorted((e["index"], v) for _, v, e in graph.out_edges(node, data=True)
                       if e["layer"] == M.AST and e["role"] == "item")
        out.append([bool(graph.nodes[v].get("excess") or graph.nodes[v].get("overridden")) for _, v in items])
    return out


def case_clang_flags(path):
    """The flags a case adds to Clang's on its first line, ``// CLANG-FLAGS: -fgnu-keywords`` (the oracle is
    -std=c17, where ``asm`` is an identifier; Orion's graph analysis reads it as GCC's keyword)."""
    import re
    # (a case is any bytes: a Latin-1 file is read with its undecodable bytes as surrogate escapes, audit8 A7)
    first = (Path(path).read_text(encoding="utf-8", errors="surrogateescape").splitlines() or [""])[0]
    m = re.match(r"// CLANG-FLAGS: (.*)", first)
    return m.group(1).split() if m else []


def run_case(path, work):
    import c_clang_oracle as oracle
    import c_libclang_oracle as lc
    import check_c_graph as check
    from orionparser.graph.c_builder import build_c_graph, validate_graph
    from orionparser.languages.c.preprocess import select_preprocessor
    from orionparser.languages.c.source_map import analyze_c_unit

    path = Path(path)
    tool = select_preprocessor()
    try:
        text = tool.run(path, standard="c17", dialect="c", include_dirs=[path.parent], defines=OVERRIDE,
                        undefines=[d.split("=")[0] for d in OVERRIDE])
    except ValueError as error:
        return {"result": "preprocess-fails", "reason": str(error).splitlines()[0][:200]}
    # clang reads the built-in preprocessor's text, not the .c: it must be GNU cpp 11's view (audit8 A5)
    import c_gnu_pp_oracle as gnu_pp
    same, why = gnu_pp.text_is_gnu(text, path, [path.parent],
                                   [("U", d.split("=")[0]) for d in OVERRIDE] + [("D", d) for d in OVERRIDE])
    if not same:
        return {"result": "not-gnu-view", "reason": why[:200]}
    ipath = Path(work) / (path.stem + ".i")
    ipath.write_text(text, encoding="utf-8", errors="surrogateescape", newline="\n")
    extra = case_clang_flags(path)
    res = oracle.run_tiered(str(ipath), str(path), extra_flags=extra)
    if not res["accepted"]:
        diag = (res["diagnostics"] or [{"message": "rejected"}])[0]["message"]
        row = {"result": "clang-rejects", "tier": res["tier"], "reason": diag[:160]}
        # what Orion does with it is recorded (and so checked against expected.json): a case written to be
        # rejected (an asm in a place no grammar allows, …) must stay rejected; Orion accepts some that clang
        # rejects for a semantic reason (conflicting types …: spec §12.8.1)
        try:
            build_c_graph(analyze_c_unit(ipath, root=path.parent, lenient=res["tier"] == "lenient"),
                          root=path.parent)
            row["orion"] = "accepts"
        except ValueError:
            row["orion"] = "rejects"
        return row
    row = {"tier": res["tier"], "functions": len(res["functions"])}
    if extra:
        row["clang_flags"] = extra
    try:
        # (clang's lenient tier: Orion's lenient option, spec §12.8)
        graph = build_c_graph(analyze_c_unit(ipath, root=path.parent, lenient=res["tier"] == "lenient"),
                              root=path.parent)
    except ValueError as error:
        row.update(result="orion-rejects", reason=str(error).splitlines()[0][:200])
        return row
    actual = check.facts_from_graph(graph, str(path))
    if actual is None:
        row.update(result="mismatch", mismatches=[["*", "origin", str(path), "no File node"]])
        return row
    flags = (oracle.LENIENT_FLAGS if res["tier"] == "lenient" else []) + extra
    constants = []
    # the second oracle (libclang: the syntactic form) is required: without it the check fails, it is not skipped
    syntactic = lc.syntactic_facts(ipath, str(path), flags, constants=constants)
    mismatches = check.compare(res["functions"], actual, syntactic)
    mismatches += check.compare_file_asm(res.get("file_asm"), check.file_asm_from_graph(graph, str(path)))
    mismatches += check.compare_constants(constants, check.constants_from_graph(graph, str(path)))
    # the items clang drops from the semantic form (excess, overridden) = the ones Orion marks
    kept, lists = _json_init_places(ipath, flags)
    theirs = _libclang_dropped(ipath, flags, kept, lists, str(path))
    ours = _orion_dropped(graph, str(path))
    if theirs != ours:
        mismatches.append(("*", "dropped initializers (excess / overridden)", theirs, ours))
    row["constants"] = len(constants)
    row["dropped"] = sum(sum(flags_) for flags_ in theirs)
    row["syntactic_differs"] = [f["name"] for f in actual
                                if f["calls"] != f["syntactic_calls"] or f["counts"] != f["syntactic_counts"]]
    problems = validate_graph(graph)
    if mismatches or problems:
        row.update(result="mismatch", mismatches=[list(map(str, m)) for m in mismatches][:10], problems=problems[:3])
    else:
        row["result"] = "match"
    return row


def run_all(cases=CASES):
    with tempfile.TemporaryDirectory() as work:
        return {path.name: run_case(path, work) for path in sorted(Path(cases).glob("*.c"))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write expected.json from this run")
    args = parser.parse_args(argv)
    if not available():
        print("clang or a C preprocessor is missing")
        return 2
    import c_libclang_oracle as lc
    try:
        lc.load()
    except lc.OracleMissing as error:
        print(f"FAILED: {error}")            # the second oracle is required: not a skip
        return 1
    results = run_all()
    expected_file = CASES / "expected.json"
    expected = json.loads(expected_file.read_text(encoding="utf-8")) if expected_file.exists() else {}
    print(f"{'file':28} {'tier':8} {'funcs':>5}  result")
    for name, row in results.items():
        extra = row.get("reason") or ""
        print(f"{name:28} {row.get('tier', '-'):8} {row.get('functions', '-'):>5}  {row['result']}"
              + (f"  [{extra}]" if extra else "") + ("" if expected.get(name) in (None, row) else "  (CHANGED)"))
        for m in row.get("mismatches", []):
            print(f"      {m}")
    counts = Counter(row["result"] for row in results.values())
    compared = [row for row in results.values() if row["result"] in ("match", "mismatch")]
    print(f"\ntotal {len(results)}: {dict(counts)}")
    print(f"functions compared with both oracles (JSON: semantic form; libclang: syntactic form): "
          f"{sum(row['functions'] for row in compared)}, of which the two forms differ: "
          f"{sum(len(row.get('syntactic_differs', [])) for row in compared)}; "
          f"items clang drops (excess / overridden) checked: {sum(row.get('dropped', 0) for row in compared)}; "
          f"constant expressions compared: {sum(row.get('constants', 0) for row in compared)}")
    if args.write:
        expected_file.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {expected_file}")
    changed = [name for name, row in results.items() if not args.write and name in expected and expected[name] != row]
    if changed:
        print(f"  changed from expected.json: {len(changed)} — {', '.join(changed[:10])}")
    return 1 if counts.get("mismatch") or counts.get("not-gnu-view") or changed else 0


if __name__ == "__main__":
    sys.exit(main())
