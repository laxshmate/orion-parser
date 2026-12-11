"""The node-kind correspondence of c_node_kinds.tsv, applied to the three trees of one function.

    json_nodes(function)       clang -ast-dump=json FunctionDecl (locations resolved by c_clang_oracle)
    libclang_nodes(tree, root) the libclang cursors the JSON does not show (TypeLocs, syntactic forms)
    orion_nodes(g, function)   the Orion graph's ast subtree

Each gives a list of (Orion kind, label, place) with place = (expansion line, col, spelling file, line, col,
macro argument?, from a macro?) — the terms of c_clang_oracle._place — and the set of kinds that have no row in
the table (``unknown``): the check fails on any of them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import fnmatch
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLE = HERE / "c_node_kinds.tsv"


@dataclass
class Row:
    side: str
    kind: str
    when: str
    orion: str
    place: str
    rule: str


@dataclass
class Table:
    rows: list = field(default_factory=list)

    def lookup(self, side, kind, test):
        """The rows of (side, kind) whose condition holds (``test(when)``); None if the kind has no row."""
        found = [r for r in self.rows if r.side == side and (r.kind == kind or ("*" in r.kind and fnmatch.fnmatchcase(
            kind, r.kind)))]
        if not found:
            return None
        conditional = [r for r in found if r.when != "-" and test(r.when)]
        return conditional or [r for r in found if r.when == "-"]


def load_table(path=TABLE):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        parts += [""] * (6 - len(parts))
        rows.append(Row(*[p.strip() for p in parts[:6]]))
    return Table(rows)


# -- clang JSON ----------------------------------------------------------------------------------------------------
def _json_kind(node):
    return node.get("kind") or ("(association)" if "associationKind" in node else "(unknown)")


def json_nodes(function, table, place_of):
    """(nodes, libclang_regions, validation, unknown) of one JSON FunctionDecl (its parameters and body).

    ``libclang_regions``: [(clang kind, place)] of the subtrees whose nodes come from libclang (InitListExpr,
    OffsetOfExpr); ``validation``: the JSON nodes inside those subtrees (each Expr once: a GNU range
    designator repeats one Expr in the semantic form), for the cross-check with libclang."""
    from c_clang_oracle import children, _begin
    nodes, regions, validation, unknown = [], [], [], set()
    stack = [(child, function) for child in reversed(children(function))]
    while stack:
        node, parent = stack.pop()
        if not isinstance(node, dict) or not node:
            continue        # {}: an absent part (the condition variable of a for / if / while / switch)
        kind = _json_kind(node)

        def test(when, node=node, parent=parent):
            if when == "named":
                return node.get("name", "") != ""
            if when == "anonymous":
                return node.get("name", "") == ""
            if when == "explicit":
                return not node.get("isImplicit")
            if when == "implicit":
                return bool(node.get("isImplicit"))
            if when == "in_stmtexpr":
                return parent.get("kind") == "StmtExpr"
            if when == "nested":
                return True
            if when == "alignas":
                place = place_of(_begin(node))
                return place is not None and _source_text(place[2], place[3], place[4], 8) == "_Alignas"
            raise ValueError(f"unknown condition {when!r} for {kind}")

        rows = table.lookup("json", kind, test)
        if rows is None or not rows:
            unknown.add(f"json:{kind}")
            continue
        walk = True
        for row in rows:
            if row.place == "skip":
                walk = False
            elif row.place == "transparent":
                pass
            elif row.place == "libclang":
                walk = False
                regions.append((kind, place_of(_begin(node))))
                _collect_validation(node, table, place_of, validation)
                if row.orion != "-" and row.kind == "OffsetOfExpr":
                    pass        # the Ope itself comes with the libclang subtree
            else:
                loc = _begin(node) if row.place == "begin" else node.get("loc") if row.place == "loc" else \
                    (node.get("range") or {}).get("end")
                place = place_of(loc)
                if place is None:
                    unknown.add(f"json:{kind}: no {row.place} location")
                    continue
                label = kind + (":" + node["opcode"] if node.get("opcode") == "__extension__" else "") + \
                    (":" + row.place if row.place == "end" else "")
                nodes.append((row.orion, label, place))
        if kind == "PredefinedExpr":
            walk = False
        if kind == "(association)" and _has_array_type(node):
            regions.append(("GenericArrayType", place_of(_begin(parent))))
        if walk:
            stack.extend((child, node) for child in reversed(children(node)))
    return nodes, regions, validation, unknown


def _has_array_type(association):
    from c_clang_oracle import children
    stack = list(children(association))
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            kind = node.get("kind", "")
            if kind in ("ConstantArrayType", "VariableArrayType", "DependentSizedArrayType"):
                return True
            if kind.endswith("Type") or kind == "QualType":
                stack.extend(children(node))
    return False


def _source_text(path, line, col, length, cache={}):
    """``length`` characters of a file from (line, col), or None."""
    if not path or path.startswith("<") or line is None or col is None:
        return None
    lines = cache.get(path)
    if lines is None:
        try:
            lines = cache[path] = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None
    if not 1 <= line <= len(lines):
        return None
    return lines[line - 1][col - 1:col - 1 + length]


def _collect_validation(region, table, place_of, out):
    """The JSON expression nodes below an InitListExpr / OffsetOfExpr, each Expr once (by its id)."""
    from c_clang_oracle import children, _begin
    seen = set()
    stack = [(region, None)]
    while stack:
        node, parent = stack.pop()
        if not isinstance(node, dict) or not node:
            continue
        if node.get("id") in seen:
            continue
        seen.add(node.get("id"))
        kind = _json_kind(node)
        if kind in ("InitListExpr", "ImplicitValueInitExpr", "OffsetOfExpr") or kind.endswith("Type") \
                or kind == "QualType" or kind.endswith("Attr"):
            if kind == "InitListExpr" or kind == "OffsetOfExpr":
                stack.extend((child, node) for child in children(node))
            continue

        def test(when, node=node, parent=parent):
            if when in ("named", "anonymous"):
                return (node.get("name", "") != "") == (when == "named")
            if when in ("explicit", "implicit"):
                return bool(node.get("isImplicit")) == (when == "implicit")
            if when == "in_stmtexpr":
                return parent is not None and parent.get("kind") == "StmtExpr"
            return when == "nested"

        for row in table.lookup("json", kind, test) or ():
            if row.place in ("begin", "loc", "end"):
                loc = _begin(node) if row.place == "begin" else node.get("loc") if row.place == "loc" else \
                    (node.get("range") or {}).get("end")
                place = place_of(loc)
                if place is not None:
                    out.append((row.orion, kind, place))
        if kind != "PredefinedExpr":
            stack.extend((child, node) for child in children(node))


# -- libclang ------------------------------------------------------------------------------------------------------
_EXPRESSION_KINDS = None


def _is_expression(node):
    import c_libclang_oracle as lc
    cindex = lc.load()
    kind = node.cursor.kind
    return kind.is_expression() or node.kind == "StmtExpr"


_BUILTIN_WORDS = ("__builtin_va_arg", "__builtin_offsetof", "__builtin_choose_expr", "__builtin_types_compatible_p",
                  "__builtin_shufflevector", "__builtin_convertvector")


def _wrapper(node):
    """An UNEXPOSED_EXPR that only wraps its one child (implicit cast, ConstantExpr, …): same extent."""
    return node.kind == "UNEXPOSED_EXPR" and len(node.children) == 1 and \
        node.children[0].begin.int_data == node.begin.int_data and node.children[0].end.int_data == node.end.int_data


def _builtin_word(tree, node):
    import c_libclang_oracle as lc
    if node.kind != "UNEXPOSED_EXPR" or _wrapper(node):
        return None
    word = lc.token_text(tree, node.begin)
    return word if word in _BUILTIN_WORDS else None


def _typeloc_children(tree, node):
    """The children of a cursor that are expressions written inside a type (see the table header)."""
    import c_libclang_oracle as lc
    kind = node.kind
    exprs = [c for c in node.children if _is_expression(c)]
    if kind in ("VAR_DECL", "PARM_DECL"):
        init = lc.var_initializer_hash(node) if kind == "VAR_DECL" else None
        return [c for c in exprs if c.hash != init]
    if kind == "FIELD_DECL":
        if lc.field_bit_width(node) >= 0 and exprs and exprs[-1] is node.children[-1]:
            return exprs[:-1]
        return exprs
    if kind in ("TYPEDEF_DECL", "FUNCTION_DECL"):
        return exprs
    if kind in ("CSTYLE_CAST_EXPR", "COMPOUND_LITERAL_EXPR"):
        return [c for c in exprs if c is not node.children[-1]]
    if kind == "CXX_UNARY_EXPR":
        # sizeof expr: one child, the operand, which ends where the sizeof ends
        if len(exprs) == 1 and exprs[0].end.int_data == node.end.int_data:
            return []
        return exprs
    if kind == "GENERIC_SELECTION_EXPR":
        return [c for c in exprs[1:] if lc.next_token(tree, c.end) == "]"]
    word = _builtin_word(tree, node)
    if word == "__builtin_types_compatible_p":           # two type names: everything below is in them
        return exprs
    if word == "__builtin_va_arg":
        # va_arg(ap, T): libclang visits the type name's expressions (its TypeLoc) first, the operand `ap` last
        return exprs[:-1]
    return []


def libclang_nodes(tree, root, table):
    """(nodes, regions, unknown): the libclang-only nodes of one function: the expressions written in types and
    the subtrees of InitListExpr / __builtin_offsetof (syntactic form); ``regions`` = [(kind, place)] of the
    InitListExpr / offsetof subtrees (to pair with the JSON's)."""
    import c_libclang_oracle as lc
    nodes, regions, unknown = [], [], set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node.kind == "INIT_LIST_EXPR" or _builtin_word(tree, node) == "__builtin_offsetof":
            regions.append(("InitListExpr" if node.kind == "INIT_LIST_EXPR" else "OffsetOfExpr", lc.place(tree, node)))
            _emit(tree, node, table, nodes, unknown)
            continue
        typeloc = _typeloc_children(tree, node)
        for child in typeloc:
            group = []
            _emit(tree, child, table, group, unknown)
            if node.kind == "CXX_UNARY_EXPR" and group:
                # sizeof(T[n]) / _Alignof: the VLA bounds of T are also the expression's children in the JSON
                # (UnaryExprOrTypeTraitExpr::children); all_nodes_one keeps the group only if the JSON lacks it
                group = [(k, label + ":sizeof-type", place) for k, label, place in group]
            nodes.extend(group)
        # a struct / union / enum defined in the type name of an expression (`sizeof(struct { int:(…); })`, a cast,
        # a compound literal): Clang's JSON has no declaration of it in the function and Orion does not put its
        # Type in the function's tree — neither side compares what is written inside it (audit6 R34)
        records = ("STRUCT_DECL", "UNION_DECL", "ENUM_DECL") if _is_expression(node) else ()
        stack.extend(c for c in reversed(node.children) if c not in typeloc and c.kind not in records)
    return nodes, regions, unknown


def _scan_back(path, offset, wanted, cache={}):
    """The offset of the token ``wanted`` ("." / "[") right before ``offset`` in a file (whitespace and line
    splices skipped), or None."""
    if path is None or offset is None:
        return None
    data = cache.get(path)
    if data is None:
        try:
            data = cache[path] = Path(path).read_bytes()
        except OSError:
            return None
    i = offset - 1
    while i >= 0:
        c = data[i:i + 1]
        if c in (b" ", b"\t", b"\r", b"\n", b"\f", b"\v"):
            i -= 1
            continue
        if c == b"\\":
            i -= 1
            continue
        break
    if i < 0:
        return None
    if wanted == "..." and data[i - 2:i + 1] == b"...":
        return i - 2
    return i if data[i:i + 1] == wanted.encode() else None


def _line_col(path, offset, cache={}):
    data = cache.get(path)
    if data is None:
        data = cache[path] = Path(path).read_bytes()
    line = data.count(b"\n", 0, offset) + 1
    start = data.rfind(b"\n", 0, offset) + 1
    return line, len(data[start:offset].decode("utf-8", "replace")) + 1     # characters, as Orion (spec §12.3)


def _old_style(tree, node):
    """A GNU old-style field designator `name: value`: the expression's first token is a name followed by ':'."""
    name, _, _, offset, _ = tree.spelling(node.begin)
    if name is None or offset is None or str(name).startswith("<"):
        return False
    try:
        data = Path(name).read_bytes()
    except OSError:
        return False
    i = offset
    while i < len(data) and (data[i:i + 1].isalnum() or data[i:i + 1] in (b"_", b"$")):
        i += 1
    while i < len(data) and data[i:i + 1] in (b" ", b"\t", b"\r", b"\n", b"\f", b"\v", b"\\"):
        i += 1
    return i > offset and data[i:i + 1] == b":"


def _dot_place(tree, node, wanted):
    """The place of the "." / "[" right before a designator's name / index expression (same expansion)."""
    import c_libclang_oracle as lc
    base = lc.place(tree, node)
    location = node.cursor.location if node.kind == "MEMBER_REF" else node.begin
    sname, sline, scol, soffset, _ = tree.spelling(location)
    at = _scan_back(sname, soffset, wanted)
    if at is None:
        return None
    line, col = _line_col(sname, at)
    if not base[6]:
        return (line, col, sname, line, col, False, False)
    return (base[0], base[1], sname, line, col, base[5], True)


def _emit(tree, top, table, out, unknown):
    """The nodes of a libclang subtree, mapped by the table (side libclang)."""
    import c_libclang_oracle as lc
    stack = [(top, None)]
    while stack:
        node, context = stack.pop()
        kind = node.kind
        children = list(node.children)
        if kind == "UNEXPOSED_EXPR":
            word = _builtin_word(tree, node)
            first = lc.token_text(tree, node.begin)
            if word is not None:
                when = "builtin"
            elif first in (".", "[") and context == "init":
                when = "designated"
            elif context == "init" and node.begin.line == 0 and children and children[0].kind == "MEMBER_REF":
                # a designator of a member of an anonymous struct / union (`.i = 2`, C11): Clang's semantic form
                # puts the implicit designators of the anonymous members first, and the DesignatedInitExpr has no
                # location of its own (libclang 0:0)
                when = "designated"
            elif context == "init" and children and children[0].kind == "MEMBER_REF" and _old_style(tree, node):
                when = "designated"     # GNU `name: value` (old-style field designator, at the name)
            elif _wrapper(node) or not children:
                # an implicit wrapper; with no child: its child was met before (the implicit cast of a VLA bound in
                # sizeof(int[n]...), visited through the TypeLoc and again through the type) and is not repeated
                when = "wrapper"
            elif len(children) >= 2 and children[0].begin.int_data == node.begin.int_data:
                when = "binary-conditional"
            else:
                unknown.add(f"libclang:UNEXPOSED_EXPR at {lc.place(tree, node)[:2]} (token {first!r})")
                continue
            rows = table.lookup("libclang", kind, lambda w: w == when)
            for row in rows or ():
                if row.place == "begin":
                    out.append((row.orion, f"UNEXPOSED_EXPR:{word}", lc.place(tree, node)))
            if when == "designated":
                *designators, value = children
                for d in designators:
                    if d.kind == "MEMBER_REF" and not d.cursor.spelling and d.begin.line == 0:
                        continue            # the implicit designator of an anonymous member (written nowhere)
                    if d.kind == "MEMBER_REF":
                        place = _dot_place(tree, d, ".")
                        if place is None and d is children[0] and _old_style(tree, node):
                            place = lc.place(tree, d)       # (`y: 1`: Clang's field designator is the name)
                        out.append(("Init", "designator .", place or _missing(unknown, d, tree)))
                    elif _is_expression(d):
                        place = _dot_place(tree, d, "[")
                        if place is not None:
                            out.append(("Init", "designator [", place))
                        elif _scan_back(tree.spelling(d.begin)[0], tree.spelling(d.begin)[3], "...") is None:
                            _missing(unknown, d, tree)
                        stack.append((d, "expr"))
                stack.append((value, "init"))
                continue
            if word == "__builtin_offsetof":
                seen_member = False
                for c in reversed(children):
                    pass
                for c in children:
                    if c.kind == "MEMBER_REF":
                        if not seen_member:
                            out.append(("Init", "offsetof component", lc.place(tree, c)))
                            seen_member = True
                        else:
                            out.append(("Init", "offsetof .", _dot_place(tree, c, ".") or _missing(unknown, c, tree)))
                    elif _is_expression(c) and seen_member:
                        out.append(("Init", "offsetof [", _dot_place(tree, c, "[") or _missing(unknown, c, tree)))
                        stack.append((c, "expr"))
                    elif _is_expression(c):
                        stack.append((c, "expr"))     # inside the type name
                continue
            stack.extend((c, context) for c in reversed(children))
            continue
        when = "-"
        if kind == "MEMBER_REF_EXPR":
            when = "named" if node.cursor.spelling else "anonymous"
        elif kind == "STRING_LITERAL":
            text = lc.token_text(tree, node.begin)
            when = "literal" if text and (text[:1] in "\"LuU8" and '"' in text) else "predefined"
        elif kind == "COMPOUND_STMT":
            when = "in_stmtexpr" if node.parent is not None and node.parent.kind == "StmtExpr" else "-"
        elif kind == "LABEL_REF":
            when = "in_addr_label" if node.parent is not None and node.parent.kind == "ADDR_LABEL_EXPR" else "-"
        rows = table.lookup("libclang", kind, lambda w: w == when)
        if not rows:
            unknown.add(f"libclang:{kind}" + ("" if when == "-" else f" ({when})"))
            continue
        walk = True
        for row in rows:
            if row.place == "skip":
                walk = False
            elif row.place in ("begin", "loc"):
                if row.place == "loc" and kind == "MEMBER_REF_EXPR":
                    place = _member_name_place(tree, node)
                else:
                    place = lc.place(tree, node)
                out.append((row.orion, kind, place))
        if walk:
            sub = "init" if kind == "INIT_LIST_EXPR" else "expr"
            stack.extend((c, sub) for c in reversed(children))


def _member_name_place(tree, node):
    """The place of the member-name token of a MEMBER_REF_EXPR (its location)."""
    import c_libclang_oracle as lc
    location = node.cursor.location
    raw = location.int_data
    _, eline, ecol = tree.expansion(location)
    if not raw & lc.MACRO_BIT:
        name, line, col, _, _ = tree.spelling(location)
        return (eline, ecol, name, line, col, False, False)
    sname, sline, scol, _, _ = tree.spelling(location)
    return (eline, ecol, sname, sline, scol, tree.is_macro_arg(raw), True)


def _missing(unknown, node, tree):
    import c_libclang_oracle as lc
    unknown.add(f"libclang: no '.'/'[' before the designator at {lc.place(tree, node)[:5]}")
    return None


# -- clang-query: the array lengths in the type names of _Generic associations ------------------------------------
# libclang does not visit the TypeLocs of a GenericSelectionExpr's associations and the JSON shows only the type;
# clang-query (RecursiveASTVisitor) does.  Its text dump has spelling locations only, so it is used where no macro
# can be involved: the _Generic is written in the file (libclang: its extent is not a macro range) and the
# association types contain no identifier (an identifier could be a macro); anything else is "undetermined".
GENERIC_MATCHER = ("expr(hasParent(typeLoc()), hasAncestor(genericSelectionExpr()), "
                   "unless(hasAncestor(stmt(hasParent(genericSelectionExpr())))))")


def generic_selections(tree, root):
    """[(file, begin offset, end offset)] of the _Generic cursors of a function written outside macros, and the
    number of those that are inside a macro expansion."""
    import c_libclang_oracle as lc
    out, in_macro = [], 0
    stack = [root]
    while stack:
        node = stack.pop()
        if node.kind == "GENERIC_SELECTION_EXPR":
            if node.begin.int_data & lc.MACRO_BIT or node.end.int_data & lc.MACRO_BIT:
                in_macro += 1
            else:
                name, _, _, begin = tree._file_location(node.begin)
                _, _, _, end = tree._file_location(node.end)
                out.append((name, begin, end))
        stack.extend(node.children)
    return out, in_macro


def generic_type_nodes(c_path, args, table, clang_query="clang-query"):
    """(nodes, unknown): the expressions inside the association types of every _Generic of a file."""
    import re
    import subprocess
    run = subprocess.run([clang_query, c_path, "-c", "set output dump", "-c", "match " + GENERIC_MATCHER, "--",
                          *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    nodes, unknown = [], set()
    if run.returncode != 0:
        unknown.add(f"clang-query failed: {run.stderr.strip()[:200]}")
        return nodes, unknown
    line_re = re.compile(r"^(?P<prefix>[|`\- ]*)(?P<kind>[A-Za-z]+) 0x[0-9a-f]+ <(?P<range>[^>]*)>")
    full = re.compile(r"^(?P<file>.+):(?P<line>\d+):(?P<col>\d+)$")
    last_file = last_line = None
    for text in run.stdout.splitlines():
        if text.startswith("Binding for"):
            last_file = last_line = None
            continue
        m = line_re.match(text)
        if m is None:
            continue
        first = m.group("range").split(",")[0].strip()
        if first.startswith("line:"):
            _, line, col = first.split(":")
            last_line = int(line)
        elif first.startswith("col:"):
            col = first.split(":")[1]
        else:
            f = full.match(first)
            if f is None:
                unknown.add(f"clang-query: location {first!r}")
                continue
            last_file, last_line, col = f.group("file"), int(f.group("line")), f.group("col")
        from c_clang_oracle import char_column           # clang-query counts bytes, Orion characters
        col = char_column(last_file, last_line, int(col))
        place = (last_line, col, last_file, last_line, col, False, False)
        kind = m.group("kind")
        rows = table.lookup("json", kind, lambda when: when in ("named", "explicit"))
        if rows is None:
            unknown.add(f"clang-query:{kind}")
            continue
        for row in rows:
            if row.place in ("begin", "loc"):
                nodes.append((row.orion, kind + ":generic-type", place))
    return nodes, unknown


def generic_nodes_in(nodes, selections):
    """The clang-query nodes inside the given _Generic's (file ranges), with the macro guard applied."""
    import re
    out = []
    for orion, label, place in nodes:
        for name, begin, end in selections:
            if name is None or os.path.normcase(os.path.abspath(name)) != os.path.normcase(os.path.abspath(place[2])):
                continue
            data = Path(name).read_bytes()
            offset = _offset_of(data, place[0], place[1])
            if begin <= offset <= end:
                bracket = data.rfind(b"[", begin, offset + 1)
                close = data.find(b"]", offset, end + 1)
                inside = data[bracket + 1:close] if bracket >= 0 and close >= 0 else b"x"
                ok = re.search(rb"[A-Za-z_]", inside) is None
                out.append((orion, label, place if ok else place[:5] + (None, False)))
                break
    return out


def _offset_of(data, line, col):
    start = 0
    for _ in range(line - 1):
        start = data.index(b"\n", start) + 1
    return start + col - 1


# -- Orion ---------------------------------------------------------------------------------------------------------
def orion_nodes(g, function_node, place_of, table):
    """(nodes, unknown) of the ast subtree of one function definition (the function node itself excluded)."""
    nodes, unknown = [], set()
    seen = set()
    stack = [(function_node, None)]
    while stack:
        node, edge = stack.pop()
        if g.nodes[node]["kind"] == "Type" and (edge or {}).get("decl_place") is not None:
            # a block-scope forward declaration `struct S;`: its place is on the decl edge (the Type itself
            # stands where the definition is, if any)
            nodes.append(("Type", "Type", place_of(edge["decl_place"])))
            continue
        if node in seen and g.nodes[node]["kind"] != "Func" and (edge or {}).get("decl_place") is None:
            continue
        seen.add(node)
        d = g.nodes[node]
        kind = d["kind"]
        if node != function_node:
            rows = table.lookup("orion", kind, lambda w: (w == "implicit") == bool(d.get("implicit")))
            if rows is None or not rows:
                unknown.add(f"orion:{kind}")
                continue
            row = rows[0]
            if row.place == "skip":
                continue
            if kind == "Var" and (edge or {}).get("decl_place") is not None:
                # a block-scope `extern` declaration of a file-scope variable: its place is on the decl edge (the
                # Var's own children — the file-scope initializer — are not part of this function)
                nodes.append(("Var", "Var", place_of(edge["decl_place"])))
                # (the expressions written in this declaration — its array bounds — are on the edge)
                stack.extend((child, None) for child in reversed(edge.get("decl_children") or ()))
                continue
            if kind == "Func":
                # a block-scope function declaration: the place of this declaration is on the decl edge
                where = (edge or {}).get("decl_place")
                if where is None:
                    unknown.add("orion:Func without decl_place")
                    continue
                nodes.append(("Func", "Func", place_of(where)))
                for param in (edge or {}).get("param_places") or ():
                    nodes.append(("Var", "Var param", place_of(param)))
                # (the expressions written in this declaration — the array bounds of its parameters and of the type
                # it returns, Clang's TypeLoc — are on the edge)
                stack.extend((child, None) for child in reversed((edge or {}).get("decl_children") or ()))
                continue
            nodes.append((row.orion, kind + (":" + d["type"] if kind in ("Ope", "Init") and d.get("type") else ""),
                          place_of(d)))
        stack.extend((v, e) for _, v, e in g.out_edges(node, data=True) if e["layer"] == "ast")
    return nodes, unknown
