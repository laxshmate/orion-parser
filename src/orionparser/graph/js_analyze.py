"""``orion-parser analyze`` of JavaScript, read from the property graph: the keys and shapes of the Python output
(``py_legacy``), with what the graph does not have yet named in ``unavailable`` (javascript-property-graph-spec.md
§14.2)."""
from __future__ import annotations

from pathlib import Path

from . import js_model as J
from . import model as M
from .js_lists import MODULE, Facts, build_js_rows

# folders that hold dependencies or build output (§13.1)
SKIPPED_FOLDERS = frozenset(("node_modules", "dist", "build", "out", "coverage"))
SUFFIXES = (".js", ".mjs", ".cjs")

NO_TARGETS = "呼び出しの行き先はまだ解決していない(仕様の段階 J6)。calls の 2 番目は書かれたままの呼び先"
NO_FLOWS = "変数の定義から使用への流れはまだ無い(仕様の段階 J5)"
NOT_JOINED = "ファイルをまたぐ結合(import / require の行き先)はまだ無い(仕様の段階 J7)。ファイルごとの結果を並べただけ"


def select_js_files(files, root):
    """(files to read, files left out) of a folder's JavaScript (§13.1): dependencies, build output, minified files
    and the output of a TypeScript file beside it are left out."""
    kept, left = [], []
    for path in files:
        folders = path.relative_to(root).parts[:-1]
        skip = any(part in SKIPPED_FOLDERS or part.startswith(".") for part in folders) or path.name.endswith(
            ".min.js") or path.suffix == ".js" and any(path.with_suffix(s).is_file() for s in (".ts", ".tsx"))
        (left if skip else kept).append(path)
    return kept, left


def js_files_below(folder):
    """The same for a folder of the disk."""
    return select_js_files(sorted(p for p in folder.rglob("*") if p.suffix in SUFFIXES and p.is_file()), folder)


def _function_details(facts):
    rows = []
    for node in facts.of(M.FUNC):
        data = facts.nodes[node]
        if facts.is_written(node):
            rows.append({"name": data["name"] or None, "qualname": data["qualname"], "kind": data["func_kind"],
                         "line": data["line"], "col": data["col"], "end_line": data["end_line"],
                         "is_async": data["is_async"], "is_generator": data["is_generator"], "doc": data["doc"],
                         "complexity": None})
    return rows


def call_tree(facts):
    calls, details = [], []
    for node in facts.of(M.CALL):
        data = facts.nodes[node]
        caller = facts.scope_name(node, (M.FUNC,))
        callee = data["callee_name"] or None
        if callee is not None:
            calls.append([caller, callee])
        details.append({"caller": caller, "callee": callee, "text": data["text"], "line": data["line"],
                        "col": data["col"], "call_kind": data["call_kind"], "optional": data["optional"],
                        "conditional": data["conditional"], "resolved": data["resolved"], "certainty": None,
                        "targets": []})
    functions = _function_details(facts)
    return {"functions": [f["qualname"] for f in functions], "calls": calls, "function_details": functions,
            "call_details": details}


def data_flow(facts):
    """Where every variable gets a value and where it is read.  A name that several blocks of a function declare is
    several variables: ``f.x``, ``f.x#2`` …"""
    g = facts.g
    places = {}
    for u, v, data in g.edges(data=True):
        if data["layer"] != M.REF or data["certainty"] == M.UNRESOLVED_CALL:
            continue
        defined, used = places.setdefault(v, ([], []))
        access, line = data["access"], data.get("line") or facts.nodes[u]["line"]
        if access in (J.A_WRITE, J.A_READWRITE) or access == J.A_BIND and data["init"]:
            defined.append(line)
        if access in (J.A_READ, J.A_READWRITE, J.A_CALL):
            used.append(line)
    variables = {}
    for node in facts.of(M.VAR):
        data = facts.nodes[node]
        if data["decl_kind"] in (J.D_UNDECLARED, J.D_PRIVATE) or data["decl_kind"] == J.D_WRAPPER and node not in places:
            continue
        scope = data["scope"]
        if facts.nodes[scope]["kind"] not in (M.FUNC, M.FILE):
            scope = facts.scope(scope, (M.FUNC,))
        name = MODULE if scope is None or facts.nodes[scope]["kind"] == M.FILE else facts.nodes[scope]["qualname"]
        key, number = f"{name}.{data['name']}", 1
        while key in variables:
            number += 1
            key = f"{name}.{data['name']}#{number}"
        defined, used = places.get(node, ((), ()))
        variables[key] = {"name": data["name"], "scope": name, "decl_kind": data["decl_kind"],
                          "definitions": sorted(defined), "usages": sorted(used)}
    return {"variables": variables, "flows": []}


def symbols(g, facts):
    out = {"functions": [], "classes": [], "variables": [], "imports": [], "exports": []}
    for kind in ("functions", "classes"):
        for row in build_js_rows([g], kind):
            item = {"name": row["name"], "kind": "function" if kind == "functions" else "class", "scope": row["scope"],
                    "line": row["line"], "qualname": row["qualname"], "col": row["col"]}
            if row["doc"]:
                item["docstring"] = row["doc"]
            if kind == "classes":
                item["bases"] = row["bases"]
            out[kind].append(item)
    for node in facts.of(M.VAR):
        data = facts.nodes[node]
        declared = data["decl_kind"] in (J.D_VAR, J.D_LET, J.D_CONST, J.D_IMPLICIT) or \
            data["decl_kind"] == J.D_WRAPPER and any(facts.nodes[n].get("declared") for n in facts.binders[node])
        if declared and not data.get("annexb"):
            out["variables"].append({"name": data["name"], "kind": "variable", "scope": _owner(facts, node),
                                     "line": data["line"], "decl_kind": data["decl_kind"]})
    for row in build_js_rows([g], "imports"):
        out["imports"].append({"name": row["name"], "kind": "import", "scope": row["scope"], "line": row["line"],
                               "module": row["module"], "imported": row["imported"]})
    for row in build_js_rows([g], "exports"):
        out["exports"].append({"name": row["name"], "kind": "export", "scope": MODULE, "line": row["line"],
                               "module": row["module"], "local": row["local"]})
    return out


def _owner(facts, var):
    scope = facts.nodes[var]["scope"]
    if facts.nodes[scope]["kind"] in (M.FUNC, M.TYPE):
        return facts.nodes[scope]["qualname"]
    return facts.scope_name(scope)


def analyze_js_graph(g, path, want_ct=True, want_df=True, want_sym=True):
    """The ``analyze`` output of one file."""
    facts = Facts(g)
    file = next(d for _, d in g.nodes(data=True) if d["kind"] == M.FILE)
    output = {"file": str(path), "goal": file["goal"], "goal_reason": file["goal_reason"]}
    missing = {}
    if want_ct:
        output["call_tree"] = call_tree(facts)
        missing["call_targets"] = NO_TARGETS
    if want_df:
        output["data_flow"] = data_flow(facts)
        missing["flows"] = NO_FLOWS
    if want_sym:
        output["symbols"] = symbols(g, facts)
    if missing:
        output["unavailable"] = missing
    return output


def document_symbols(g, file):
    """``document/symbols`` of the engine: the functions, classes and variables of the top level."""
    out = []
    ids = {"functions": M.FUNC, "classes": M.TYPE, "globals": M.VAR}
    ends = {(d["kind"], d["line"], d["col"], d.get("qualname") or d["name"]): (d["end_line"], n)
            for n, d in g.nodes(data=True) if d["kind"] in ids.values()}
    for kind, node_kind in ids.items():
        for row in build_js_rows([g], kind):
            end, node = ends[node_kind, row["line"], row["col"], row.get("qualname") or row["name"]]
            item = {"name": row["name"], "kind": {"functions": "function", "classes": "class"}.get(kind, "variable"),
                    "scope": file, "detail": f"({', '.join(row['params'])})" if kind == "functions" else
                    f"class {row['name']}" if kind == "classes" else row["decl_kind"]}
            if row.get("doc"):
                item["wamei"] = row["doc"]
            item.update(line=row["line"], endLine=end, file=file, range={"startLine": row["line"], "endLine": end},
                        id=node)
            out.append(item)
    return sorted(out, key=lambda s: (s["line"], s["name"]))


def relative_name(path, folder):
    return Path(path).resolve().relative_to(Path(folder).resolve()).as_posix()
