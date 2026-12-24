"""Lists of what a C project declares, read from the property graph (docs/specs/c-property-graph-spec.md §12.16).

    rows = build_rows(g, "functions")                       # [{name, kind, file, line, col, type, ...}, ...]
    text = render_rows(rows, "csv")                          # json / csv / tsv / markdown

``kind`` is one of ``functions`` (every file-scope declaration of every function: prototypes and definitions),
``globals`` (file-scope variables, every declaration), ``macros`` (``#define``), ``typedefs``, ``structs``
(struct and union, with their members), ``enums`` (with the values), ``includes`` (who includes what, at which
line), ``calls`` (call sites) and ``all``.  Rows from system headers are left out unless ``include_system``.

The columns every row has: name, kind, file, line, col, type, storage, definition, refs, callers, callees.
``refs`` is how often the entity is used (ref edges of Func / Var, type edges of a Type, macro names in
``from_macro`` of a Macro); ``callers`` / ``callees`` (functions) the number of distinct functions calling it /
called by it (direct calls).  They are given on one row per entity: the definition, else the first declaration.
Rows of one kind carry their own columns besides (``members``, ``params``, ``body``, ``entered`` …).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import io
import json
import re

from . import model as M
from .walk import contains

KINDS = ("functions", "globals", "macros", "typedefs", "structs", "enums", "includes", "calls")
ERRORS = "errors"       # the ranges the tolerant mode could not analyze (spec §13); not part of ``all``
CHOICES = KINDS + (ERRORS,)
FORMATS = ("json", "csv", "tsv", "markdown")
COMMON = ("name", "kind", "file", "line", "col", "type", "storage", "definition", "refs", "callers", "callees")
# columns of single kinds, in the order they are shown after the common ones
EXTRA = ("members", "params", "body", "function_like", "undefined", "undef_at", "included", "header", "angled",
         "entered", "directive", "caller", "callee", "callee_file", "resolved", "certainty", "candidates",
         "complete", "fallback", "inline", "partial", "end_line", "end_col", "stage", "granularity", "function",
         "spelling", "system")
ANONYMOUS = "(anonymous)"


class ListError(ValueError):
    """An unknown kind or format."""


def _system(data):
    return bool(data.get("in_system_header"))


_ANON_TAG = re.compile(r"\b(struct|union|enum)(?: <anonymous>|@\d+)")


def _shown(text):
    """A type as the list shows it: an anonymous tag is ``struct (anonymous)``."""
    return None if text is None else _ANON_TAG.sub(r"\1 (anonymous)", text.replace("<anonymous>", "(anonymous)"))


def _params(data):
    """The parameter names of a function-like macro as written (``...`` or ``args...`` for the variadic one)."""
    params = data.get("params")
    if params is None:
        return None
    params = list(params)
    if data.get("variadic") and params:
        params[-1] = "..." if params[-1] == "__VA_ARGS__" else params[-1] + "..."
    return params


def _out(g, node, layer):
    """(target, edge data) of the out-edges of one layer."""
    for target, edges in g.adj[node].items():
        for data in edges.values():
            if data["layer"] == layer:
                yield target, data


def _in_counts(g, layer, relation_not=()):
    counts = Counter()
    for _, target, data in g.edges(data=True):
        if data["layer"] == layer and data.get("relation") not in relation_not:
            counts[target] += 1
    return counts


def _ref_counts(g):
    counts = Counter()
    for _, target, data in g.edges(data=True):
        if data["layer"] == M.REF:
            counts[target] += 1
    return counts


def _call_sites(g):
    """[(Func, Call)] of every Call below a defined Func (an ast walk from the function)."""
    nodes = g.nodes
    found = []
    for func, data in nodes(data=True):
        if data["kind"] != M.FUNC or not data.get("is_definition"):
            continue
        stack = [func]
        seen = {func}
        while stack:
            node = stack.pop()
            if nodes[node]["kind"] == M.CALL:
                found.append((func, node))
            for child, edge in _out(g, node, M.AST):
                if child not in seen and contains(edge):
                    seen.add(child)
                    stack.append(child)
    return found


def _call_table(g, sites):
    """{Func: set of Funcs it calls directly}, {Func: set of Funcs calling it}."""
    callees, callers = defaultdict(set), defaultdict(set)
    for func, call in sites:
        for target, edge in _out(g, call, M.CALL_LAYER):
            if edge["certainty"] == M.CERTAIN and g.nodes[target]["kind"] == M.FUNC:
                callees[func].add(target)
                callers[target].add(func)
    return callees, callers


def _row(data, **fields):
    row = {"name": data.get("name"), "kind": None, "file": data["file"], "line": data["line"], "col": data["col"],
           "type": None, "storage": None, "definition": None, "refs": None, "callers": None, "callees": None}
    row.update(fields)
    return row


def _primary(decls):
    """Index of the declaration that carries the counts: the definition, else the first."""
    order = sorted(range(len(decls)), key=lambda i: (decls[i]["file"], decls[i]["line"], decls[i]["col"]))
    for i in order:
        if decls[i].get("is_definition"):
            return i
    return order[0]


def _declaration_rows(g, kind, role, want_system, counts, table=None):
    rows = []
    for node, data in g.nodes(data=True):
        if data["kind"] != (M.FUNC if kind == "function" else M.VAR):
            continue
        if kind == "global" and not (data.get("role") == "global" and data.get("scope") == "file"):
            continue
        decls = data.get("decls")
        if not decls:
            continue
        main = _primary(decls)
        for index, decl in enumerate(decls):
            if _system(decl) and not want_system:
                continue
            row = _row({"name": data["name"], "file": decl["file"], "line": decl["line"], "col": decl["col"]},
                       kind=kind, type=_shown(decl["type"]), storage=decl["storage"],
                       definition="definition" if decl["is_definition"] else "declaration")
            if index == main:
                row["refs"] = counts[node]
                if table is not None:
                    row["callers"], row["callees"] = len(table[1].get(node, ())), len(table[0].get(node, ()))
            if kind == "function":
                row["inline"] = bool(decl.get("inline"))
                row["partial"] = bool(data.get("partial")) and bool(decl.get("is_definition"))
            if want_system:
                row["system"] = _system(decl)
            rows.append(row)
    return rows


def _macro_uses(g):
    uses = Counter()
    for _, data in g.nodes(data=True):
        for name in set(data.get("from_macro") or ()):
            uses[name] += 1
    return uses


def _macro_rows(g, want_system):
    uses = _macro_uses(g)
    rows = []
    entries = []
    for _, data in g.nodes(data=True):
        if data["kind"] == M.MACRO:
            entries.append(data)
    if want_system:
        entries += [dict(m, kind=M.MACRO, in_system_header=True) for m in g.graph.get("header_macros", ())]
    for data in entries:
        undef = data.get("undef_at")
        row = _row(data, kind="macro", definition="definition", refs=uses[data["name"]], body=data.get("body", ""),
                   params=_params(data), function_like=bool(data.get("function_like")),
                   undefined=undef is not None, undef_at=f"{undef[0]}:{undef[1]}" if undef else None)
        if want_system:
            row["system"] = _system(data)
        rows.append(row)
    return rows


def _members(g, node, enum):
    out = []
    for target, edge in _out(g, node, M.TYPE_LAYER):
        if edge["relation"] != M.MEMBER:
            continue
        m = g.nodes[target]
        if enum:
            out.append({"name": m["name"], "value": m.get("value"), "line": m["line"], "col": m["col"]})
        else:
            out.append({"name": m["name"], "type": _shown(m.get("type_value") or m["type"]), "line": m["line"], "col": m["col"],
                        "bit_width": m.get("bit_width")})
    return out


def _typedef_names(g):
    """{typedef Type: "struct NAME"} for ``typedef struct { … } NAME;``: the first typedef that names an anonymous
    tag gives it its name (Clang prints the tag as ``struct NAME``; C17 6.7.8 has no such rule, the list follows
    the compiler)."""
    taken, named = set(), {}
    for node, data in g.nodes(data=True):
        if data["kind"] != M.TYPE or data["category"] != "typedef" or not data.get("file_scope"):
            continue
        for target, edge in _out(g, node, M.TYPE_LAYER):
            tag = g.nodes[target]
            if edge["relation"] == M.ALIAS and not edge.get("pointer_depth") and tag["kind"] == M.TYPE \
                    and tag["anonymous"] and tag["category"] in ("struct", "union", "enum") \
                    and target not in taken \
                    and re.fullmatch(r"(struct|union|enum) <anonymous>", data.get("type") or ""):
                taken.add(target)
                named[node] = f"{tag['category']} {data['name']}"
    return named


def _type_rows(g, kinds, want_system):
    counts = _in_counts(g, M.TYPE_LAYER, relation_not=(M.MEMBER, M.INCOMPLETE))
    named = _typedef_names(g)
    rows = []
    for node, data in g.nodes(data=True):
        if data["kind"] != M.TYPE or data["category"] not in kinds or not data.get("file_scope", False):
            continue
        if _system(data) and not want_system:
            continue
        category = data["category"]
        if category == "typedef":
            row = _row(data, kind="typedef", type=named.get(node) or _shown(data.get("type_value") or data["type"]), definition="definition")
        else:
            name = data["name"] or ANONYMOUS
            row = _row(data, kind=category, name=name, type=f"{category} {name}",
                       definition="definition" if data["is_complete"] else "declaration",
                       members=_members(g, node, category == "enum"))
        row["refs"] = counts[node]
        if want_system:
            row["system"] = _system(data)
        rows.append(row)
    return rows


def _include_rows(g, want_system):
    rows = []
    for source, target, edge in g.edges(data=True):
        if edge["layer"] != M.INCLUDE:
            continue
        origin, included = g.nodes[source], g.nodes[target]
        if _system(origin) and not want_system:
            continue
        angled = edge.get("angled")
        header = edge.get("header") or included["file"]
        spelled = header if angled is None else f"<{header}>" if angled else f'"{header}"'
        row = {"name": spelled, "kind": "include", "file": origin["file"], "line": edge["line"],
               "col": edge.get("col"), "type": None, "storage": None, "definition": None, "refs": None,
               "callers": None, "callees": None, "included": included["file"], "header": header, "angled": angled,
               "entered": None if "skipped" not in edge else not edge["skipped"], "directive": edge.get("directive")}
        if want_system:
            row["system"] = _system(origin)
        rows.append(row)
    return rows


def _call_rows(g, want_system, sites):
    rows = []
    nodes = g.nodes
    for func, call in sites:
        data = nodes[call]
        if _system(data) and not want_system:
            continue
        targets = [(t, e) for t, e in _out(g, call, M.CALL_LAYER)]
        direct = [t for t, e in targets if e["certainty"] == M.CERTAIN and nodes[t]["kind"] == M.FUNC]
        certainty = targets[0][1]["certainty"] if targets else None
        row = _row(data, kind="call", name=data.get("callee_name"), caller=nodes[func]["name"],
                   callee=data.get("callee_name"), resolved=data.get("resolved"), certainty=certainty,
                   callee_file=nodes[direct[0]]["file"] if direct else None)
        indirect = data.get("indirect")
        if indirect is not None:             # a call through a function pointer: the candidate callees
            names = lambda ids: "; ".join(sorted({nodes[n]["name"] if n in nodes else str(n) for n in ids}))
            row["candidates"] = names(t for t, e in targets if e.get("resolution") == "indirect")
            row["complete"] = bool(indirect.get("complete"))
            row["fallback"] = names(indirect.get("fallback") or ())
        if want_system:
            row["system"] = _system(data)
        rows.append(row)
    return rows


def _error_rows(g):
    rows = []
    for _, data in g.nodes(data=True):
        if data["kind"] != M.ERROR:
            continue
        rows.append(_row(data, kind="error", name=data.get("message"), end_line=data.get("end_line"),
                         end_col=data.get("end_col"), stage=data.get("stage"), granularity=data.get("granularity"),
                         function=data.get("function"), spelling=data.get("spelling")))
    return rows


def build_rows(g, kind, include_system=False):
    """The rows of ``kind`` ('all' = every kind in turn), user files first, in source order."""
    if kind == "all":
        rows = []
        for one in KINDS:
            rows += build_rows(g, one, include_system)
        return rows
    if kind not in CHOICES:
        raise ListError(f"unknown kind {kind!r}: choose one of {', '.join(CHOICES + ('all',))}")
    if kind == ERRORS:
        rows = _error_rows(g)
    elif kind in ("functions", "globals"):
        counts = _ref_counts(g)
        table = _call_table(g, _call_sites(g)) if kind == "functions" else None
        rows = _declaration_rows(g, "function" if kind == "functions" else "global", None, include_system, counts, table)
    elif kind == "macros":
        rows = _macro_rows(g, include_system)
    elif kind == "typedefs":
        rows = _type_rows(g, ("typedef",), include_system)
    elif kind == "structs":
        rows = _type_rows(g, ("struct", "union"), include_system)
    elif kind == "enums":
        rows = _type_rows(g, ("enum",), include_system)
    elif kind == "includes":
        rows = _include_rows(g, include_system)
    else:
        rows = _call_rows(g, include_system, _call_sites(g))
    rows.sort(key=lambda r: (r.get("system", False), r["file"], r["line"], r["col"] or 0, r["name"] or ""))
    return rows


# -- output ---------------------------------------------------------------------------------------------------
def columns_of(rows, extra=None):
    """The common columns, then the extra ones some row has a value for (``extra``: the language's own, in order)."""
    used = {key for row in rows for key, value in row.items() if value is not None}
    return list(COMMON) + [c for c in (EXTRA if extra is None else extra) if c in used]


def _cell(value, key=None):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        if key == "members":
            return "; ".join(_member_text(m) for m in value)
        if key == "params" and value and isinstance(value[0], dict):          # Python: a, b=2, *args, **kw
            return ", ".join(_param_text(p) for p in value)
        return ", ".join(str(v) for v in value)
    return str(value)


_PARAM_PREFIX = {"var-positional": "*", "var-keyword": "**"}


def _param_text(param):
    text = _PARAM_PREFIX.get(param.get("kind"), "") + param["name"]
    if param.get("annotation") is not None:
        text += f": {param['annotation']}"
    if param.get("default") is not None:
        text += (" = " if param.get("annotation") is not None else "=") + param["default"]
    return text


def _member_text(member):
    if "value" in member:
        return f"{member['name']}={member['value']}"
    text = f"{member['name'] or ANONYMOUS}: {member['type']}"
    return text + (f" : {member['bit_width']}" if member.get("bit_width") is not None else "")


def render_rows(rows, fmt="json", extra=None):
    """``rows`` as json (all keys of each row), csv, tsv or a markdown table (the shared columns)."""
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    if fmt not in FORMATS:
        raise ListError(f"unknown format {fmt!r}: choose one of {', '.join(FORMATS)}")
    columns = columns_of(rows, extra)
    table =[[_cell(row.get(c), c) for c in columns] for row in rows]
    if fmt == "markdown":
        def clean(text):
            return text.replace("|", "\\|").replace("\n", " ")
        lines = ["| " + " | ".join(columns) + " |", "|" + "|".join("---" for _ in columns) + "|"]
        lines += ["| " + " | ".join(clean(cell) for cell in line) + " |" for line in table]
        return "\n".join(lines) + "\n"
    buffer = io.StringIO()
    if fmt == "csv":
        writer = csv.writer(buffer, delimiter=",", lineterminator="\n")
    else:                                    # tsv: cells as they are (tabs and newlines become spaces)
        writer = csv.writer(buffer, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE,
                            quotechar=None, escapechar=None)
    writer.writerow(columns)
    for line in table:
        writer.writerow([cell.replace("\t", " ").replace("\n", " ") if fmt == "tsv" else cell for cell in line])
    return buffer.getvalue()
