"""Vocabulary of the Java property graph (docs/specs/java-property-graph-spec.md §5, §6).

The shared vocabulary (``model``) is reused as is; this module only adds what Java needs.
"""
from __future__ import annotations

from . import model as M

JAVA_GRAPH_SCHEMA_VERSION = 1

# Attributes every node carries.  ``line`` / ``end_line`` are 1-based, ``col`` is the 1-based column in characters
# (code points), ``end_col`` the column of the last character; ``range`` is in UTF-16 units, end excluded.
JAVA_COMMON_ATTRS = ("kind", "file", "line", "col", "end_line", "end_col", "text", "range")

# The kinds of stage JA1 (the other kinds of §5 come with JA2 - JA4).  Jump: only labelled break / continue.
JAVA_NODE_KINDS = (M.FILE, M.FUNC, M.TYPE, M.VAR, M.USE, M.BLOCK, M.OPE, M.LABEL, M.JUMP, M.UNRESOLVED)

UNIT_KINDS = U_ORDINARY, U_PACKAGE, U_MODULE = "ordinary", "package-info", "module-info"

# Func.func_kind (§5.1)
F_METHOD, F_CONSTRUCTOR, F_COMPACT, F_LAMBDA, F_STATIC, F_INSTANCE, F_ELEMENT = (
    "method", "constructor", "compact-constructor", "lambda", "static-init", "instance-init", "annotation-element")
FUNC_KINDS = (F_METHOD, F_CONSTRUCTOR, F_COMPACT, F_LAMBDA, F_STATIC, F_INSTANCE, F_ELEMENT)

# Type.category / Type.nesting
C_CLASS, C_INTERFACE, C_ENUM, C_RECORD, C_ANNOTATION, C_TYPE_PARAM, C_MODULE = (
    "class", "interface", "enum", "record", "annotation", "type-param", "module")
CATEGORIES = (C_CLASS, C_INTERFACE, C_ENUM, C_RECORD, C_ANNOTATION, C_TYPE_PARAM, C_MODULE)
N_TOP, N_MEMBER, N_LOCAL, N_ANONYMOUS = "top", "member", "local", "anonymous"
NESTINGS = (N_TOP, N_MEMBER, N_LOCAL, N_ANONYMOUS)

# Block.scope_kind (§6.2)
S_BLOCK, S_FOR, S_RESOURCES, S_CATCH, S_SWITCH = "block", "for", "resources", "catch", "switch"
SCOPE_KINDS = (S_BLOCK, S_FOR, S_RESOURCES, S_CATCH, S_SWITCH)

# Var.role / Var.decl_kind (§5.4)
R_LOCAL, R_PARAM, R_FIELD, R_ENUMERATOR, R_COMPONENT = "local", "param", "field", "enumerator", "component"
ROLES = (R_LOCAL, R_PARAM, R_FIELD, R_ENUMERATOR, R_COMPONENT)
(D_LOCAL, D_PARAM, D_LAMBDA, D_CATCH, D_RESOURCE, D_FOR, D_FOR_EACH, D_PATTERN, D_FIELD, D_STATIC, D_ENUM, D_RECORD,
 D_COMPONENT) = ("local", "param", "lambda-param", "catch", "resource", "for", "for-each", "pattern", "field",
                 "static-field", "enum-constant", "record-field", "record-component")
DECL_KINDS = (D_LOCAL, D_PARAM, D_LAMBDA, D_CATCH, D_RESOURCE, D_FOR, D_FOR_EACH, D_PATTERN, D_FIELD, D_STATIC, D_ENUM,
              D_RECORD, D_COMPONENT)
ROLE_OF = {D_PARAM: R_PARAM, D_LAMBDA: R_PARAM, D_FIELD: R_FIELD, D_STATIC: R_FIELD, D_RECORD: R_FIELD,
           D_ENUM: R_ENUMERATOR, D_COMPONENT: R_COMPONENT}
MEMBER_KINDS = frozenset((D_FIELD, D_STATIC, D_ENUM, D_RECORD, D_COMPONENT))

# Use.space: the namespace a name is looked up in (§6.5).  ``method`` is a stage JA1 stand-in for the Call and MethodRef
# nodes of JA3; ``ambiguous``: whether it names a variable, a type or a package is not decided inside the file.
SP_VALUE, SP_TYPE, SP_PACKAGE, SP_MODULE, SP_METHOD, SP_AMBIGUOUS = (
    "value", "type", "package", "module", "method", "ambiguous")
SPACES = (SP_VALUE, SP_TYPE, SP_PACKAGE, SP_MODULE, SP_METHOD, SP_AMBIGUOUS)

# ref-edge access (§6.1)
A_READ, A_WRITE, A_READWRITE, A_TYPE, A_CALL, A_METHOD_REF, A_ELEMENT, A_IMPORT, A_BIND = (
    "read", "write", "readwrite", "type", "call", "method-ref", "element", "import", "bind")
ACCESSES = (A_READ, A_WRITE, A_READWRITE, A_TYPE, A_CALL, A_METHOD_REF, A_ELEMENT, A_IMPORT, A_BIND)

# Ope.type of this stage; ``binds_to``: the class whose instance it is (§6.6), or ``binds_to_undecided``
OPE_THIS, OPE_SUPER = "This", "Super"

# ast roles in addition to model.AST_ROLES
R_TYPE, R_SYMBOL, R_LABEL = "type", "symbol", "label"
JAVA_AST_ROLES = M.AST_ROLES + (R_TYPE, R_SYMBOL, R_LABEL)

# Unresolved.reason (§6.8): why a name is not decided inside its file
REASON_OUTSIDE = "このファイルに宣言が無い"
REASON_IMPORT = "import した名前"
REASON_STATIC_IMPORT = "static import した変数かもしれない"
REASON_INHERITED = "親をまだ解けない型から継承したメンバかもしれない"
REASON_MEMBER = "受け手の型を求めていない"
REASON_HEAD = "点つきの名前の先頭が決まらない"
REASON_METHOD = "メソッドの選択をしていない"
REASON_CASE = "switch の対象の型を求めていない"
REASON_FLOW = "文が正常に終わるかがファイルの外の定数で決まる"
REASON_LABEL = "その名前のラベルが囲んでいない"         # on a Jump: an error for javac
REASONS = (REASON_OUTSIDE, REASON_IMPORT, REASON_STATIC_IMPORT, REASON_INHERITED, REASON_MEMBER, REASON_HEAD,
           REASON_METHOD, REASON_CASE, REASON_FLOW)

_REQUIRED = {M.AST: ("role", "index"), M.REF: ("access", "certainty")}
_VOCABULARY = {
    M.FUNC: (("func_kind", FUNC_KINDS),), M.BLOCK: (("scope_kind", SCOPE_KINDS),),
    M.VAR: (("decl_kind", DECL_KINDS), ("role", ROLES)), M.USE: (("space", SPACES), ("access", ACCESSES)),
    M.OPE: (("type", (OPE_THIS, OPE_SUPER)),), M.UNRESOLVED: (("reason", REASONS),),
    M.TYPE: (("category", CATEGORIES),), M.FILE: (("unit_kind", UNIT_KINDS),), M.JUMP: (("type", ("break", "continue")),),
}
_TARGETS = {SP_VALUE: (M.VAR,), SP_TYPE: (M.TYPE,)}


def validate_java_graph(g):
    """Problems of a graph's shape (the counterpart of ``js_model.validate_js_graph``); [] when it is sound.

    Checked: the common attributes and positions, the vocabulary, the ``ast`` layer is a tree under the file and every
    node lies inside its parent, one ``ref`` edge for every ``Use`` (none for a package or a module), to a node of the
    kind its ``space`` calls for, a name used as a type is in the ``space`` of types and leads to an ``Unresolved`` that says
    so too, ``scope`` / ``binds_to`` name the nodes they should, at most one ``Var`` per scope,
    name and name space (pattern variables are scoped by flow and may repeat).
    """
    problems = []
    nodes = g.nodes
    files = [n for n, d in nodes(data=True) if d.get("kind") == M.FILE]
    if len(files) != 1:
        return [f"{len(files)} File nodes"]
    parents, targets, indices = {}, {}, set()
    for u, v, data in g.edges(data=True):
        layer = data.get("layer")
        if layer not in _REQUIRED:
            problems.append(f"{u} -> {v}: unknown layer {layer!r}")
            continue
        missing = [name for name in _REQUIRED[layer] if name not in data]
        if missing:
            problems.append(f"{u} -> {v} ({layer}): missing {', '.join(missing)}")
            continue
        if layer == M.AST:
            if data["role"] not in JAVA_AST_ROLES:
                problems.append(f"{u} -> {v}: unknown role {data['role']!r}")
            if v in parents:
                problems.append(f"{v}: two ast parents")
            if (u, data["index"]) in indices:
                problems.append(f"{u}: two children with index {data['index']}")
            indices.add((u, data["index"]))
            parents[v] = u
            continue
        kind, access, certainty = nodes[v]["kind"], data["access"], data["certainty"]
        if access not in ACCESSES:
            problems.append(f"{u} -> {v}: unknown access {access!r}")
        if certainty != (M.UNRESOLVED_CALL if kind == M.UNRESOLVED else M.CERTAIN):
            problems.append(f"{u} -> {v}: certainty {certainty!r} to a {kind}")
        if access == A_BIND:
            if kind != M.VAR or nodes[u]["kind"] not in (M.FUNC, M.TYPE, M.BLOCK):
                problems.append(f"{u} -> {v}: bind from a {nodes[u]['kind']} to a {kind}")
        elif nodes[u]["kind"] != M.USE:
            problems.append(f"{u} -> {v}: ref from a {nodes[u]['kind']}")
        else:
            targets.setdefault(u, []).append(v)
            if kind != M.UNRESOLVED and kind not in _TARGETS.get(nodes[u].get("space"), ()):
                problems.append(f"{u} -> {v}: a {nodes[u].get('space')} name bound to a {kind}")
            expected = {SP_TYPE: M.WHAT_TYPE, SP_METHOD: M.WHAT_CALLEE}.get(nodes[u].get("space"), M.WHAT_SYMBOL)
            if kind == M.UNRESOLVED and nodes[v].get("what") != expected:
                problems.append(f"{u} -> {v}: a {nodes[u].get('space')} name leads to an unresolved {nodes[v].get('what')}")
            if access != nodes[u].get("access"):
                problems.append(f"{u} -> {v}: access {access!r}, the use says {nodes[u].get('access')!r}")
    seen = set()
    for node, data in nodes(data=True):
        missing = [name for name in JAVA_COMMON_ATTRS if name not in data]
        if missing:
            problems.append(f"{node}: missing {', '.join(missing)}")
            continue
        kind = data["kind"]
        if kind not in JAVA_NODE_KINDS:
            problems.append(f"{node}: unknown kind {kind!r}")
        for name, words in _VOCABULARY.get(kind, ()):
            if data.get(name) not in words:
                problems.append(f"{node}: {name} {data.get(name)!r}")
        start, end = data["range"]
        if not 0 <= start <= end:
            problems.append(f"{node}: range {data['range']}")
        if "name_range" in data and not start <= data["name_range"][0] < data["name_range"][1] <= end:
            problems.append(f"{node}: name_range {data['name_range']} outside {data['range']}")
        if (data["line"], data["col"]) < (1, 1) or (data["end_line"], data["end_col"]) < (data["line"], data["col"]):
            problems.append(f"{node}: position {data['line']}:{data['col']}-{data['end_line']}:{data['end_col']}")
        if kind == M.USE:
            if data["access"] == A_TYPE and data["space"] != SP_TYPE or data["space"] == SP_TYPE and data["access"] not in (A_TYPE, A_IMPORT):
                problems.append(f"{node}: access {data['access']!r} of a {data['space']} name")
            expected = 0 if data["space"] in (SP_PACKAGE, SP_MODULE) else 1
            if len(targets.get(node, ())) != expected:
                problems.append(f"{node}: {len(targets.get(node, ()))} ref edges of a {data['space']} name")
        elif kind == M.VAR:
            scope = data.get("scope")
            if scope not in g or nodes[scope]["kind"] not in (M.FUNC, M.TYPE, M.BLOCK):
                problems.append(f"{node}: scope {scope!r}")
            if ROLE_OF.get(data["decl_kind"], R_LOCAL) != data["role"]:
                problems.append(f"{node}: role {data['role']!r} of a {data['decl_kind']}")
            key = (scope, data.get("name"), data["role"] == R_COMPONENT)
            if data["decl_kind"] != D_PATTERN:
                if key in seen:
                    problems.append(f"{node}: two variables {data.get('name')!r} in one scope")
                seen.add(key)
        elif kind == M.TYPE:
            if data["category"] not in (C_TYPE_PARAM, C_MODULE) and data.get("nesting") not in NESTINGS:
                problems.append(f"{node}: nesting {data.get('nesting')!r}")
        elif kind == M.OPE:
            if data.get("binds_to_undecided"):
                if "binds_to" in data or data["type"] != OPE_SUPER:
                    problems.append(f"{node}: binds_to {data.get('binds_to')!r} is there but not decided")
            elif data.get("binds_to") not in g or nodes[data["binds_to"]].get("category") in (None, C_TYPE_PARAM, C_MODULE):
                problems.append(f"{node}: binds_to {data.get('binds_to')!r}")
        elif kind == M.JUMP:
            if data.get("reason") == REASON_LABEL and "binds_to" not in data:
                pass
            elif data.get("binds_to") not in g or nodes[data["binds_to"]]["kind"] != M.LABEL:
                problems.append(f"{node}: binds_to {data.get('binds_to')!r}")
        if kind == M.FILE:
            continue
        parent = parents.get(node)
        if parent is None:
            problems.append(f"{node}: no ast parent")
            continue
        outer = nodes[parent].get("range") or (0, 0)
        # the parameters of a compact constructor are written in the header of the record
        if not (outer[0] <= start and end <= outer[1]) and not data.get("implicit"):
            problems.append(f"{node}: range {data['range']} outside its parent {parent} {outer}")
    good = set(files)           # every chain of parents ends at the file (iterative: chains can be long)
    for node in nodes:
        chain, seen_here = [], set()
        while node not in good:
            chain.append(node)
            seen_here.add(node)
            node = parents.get(node)
            if node is None or node in seen_here:
                problems.append(f"{chain[0]}: not under the file")
                break
        good.update(chain)
    return problems
