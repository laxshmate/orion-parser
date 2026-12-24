"""Vocabulary of the JavaScript property graph (docs/specs/javascript-property-graph-spec.md §5, §6).

The shared vocabulary (``model``) is reused as is; this module only adds what JavaScript needs.
"""
from __future__ import annotations

from . import model as M

JS_GRAPH_SCHEMA_VERSION = 2

GOALS = SCRIPT, MODULE, COMMONJS = "script", "module", "commonjs"

# Attributes every node carries.  ``line`` / ``end_line`` are 1-based, ``col`` is the 1-based column in characters
# (code points), ``end_col`` the column of the last character; ``range`` is ESTree's (UTF-16 units, end excluded).
JS_COMMON_ATTRS = ("kind", "file", "line", "col", "end_line", "end_col", "text", "range")

IMPORT, EXPORT, STMT = "Import", "Export", "Stmt"
JS_NODE_KINDS = (M.FILE, M.FUNC, M.TYPE, M.VAR, M.USE, M.BLOCK, M.SEL, M.LOOP, M.JUMP, M.LABEL, STMT, M.OPE, M.CALL,
                 M.NUM, M.STR, IMPORT, EXPORT, M.UNRESOLVED, M.ENTRY, M.EXIT)

# Func.func_kind (§5.1)
F_DECLARATION, F_EXPRESSION, F_ARROW, F_METHOD, F_GETTER, F_SETTER, F_CONSTRUCTOR, F_FIELD, F_STATIC = (
    "declaration", "expression", "arrow", "method", "getter", "setter", "constructor", "field-init", "static-block")
FUNC_KINDS = (F_DECLARATION, F_EXPRESSION, F_ARROW, F_METHOD, F_GETTER, F_SETTER, F_CONSTRUCTOR, F_FIELD, F_STATIC)

# Func / Type.name_source
NAME_DECLARED, NAME_INFERRED, NAME_NONE = "declared", "inferred", "none"

# Block.scope_kind (§6.2).  A Block without scope_kind is a body that makes no scope of its own.
S_BLOCK, S_BODY, S_FN_NAME, S_SWITCH, S_FOR, S_CATCH, S_WITH = (
    "block", "function-body", "fn-name", "switch", "for", "catch", "with")
SCOPE_KINDS = (S_BLOCK, S_BODY, S_FN_NAME, S_SWITCH, S_FOR, S_CATCH, S_WITH)

# Var.role
R_GLOBAL, R_LOCAL, R_PARAM, R_IMPORT, R_ATTR = "global", "local", "param", "import", "attr"
ROLES = (R_GLOBAL, R_LOCAL, R_PARAM, R_IMPORT, R_ATTR)
# Var.decl_kind (§5.4)
(D_VAR, D_LET, D_CONST, D_CLASS, D_FUNCTION, D_PARAM, D_CATCH, D_IMPORT, D_FN_NAME, D_CLASS_NAME, D_ARGUMENTS,
 D_WRAPPER, D_IMPLICIT, D_UNDECLARED, D_DEFAULT, D_PRIVATE) = (
    "var", "let", "const", "class", "function", "param", "catch", "import", "fn-name", "class-name", "arguments",
    "cjs-wrapper", "implicit-global", "undeclared", "default-export", "private")
DECL_KINDS = (D_VAR, D_LET, D_CONST, D_CLASS, D_FUNCTION, D_PARAM, D_CATCH, D_IMPORT, D_FN_NAME, D_CLASS_NAME,
              D_ARGUMENTS, D_WRAPPER, D_IMPLICIT, D_UNDECLARED, D_DEFAULT, D_PRIVATE)
IMMUTABLE_KINDS = frozenset((D_CONST, D_IMPORT, D_FN_NAME, D_CLASS_NAME, D_DEFAULT))
# Bindings that cannot be read before they are initialized (§6.4)
TDZ_KINDS = frozenset((D_LET, D_CONST, D_CLASS, D_CLASS_NAME, D_IMPORT))

# The parameters of the function Node wraps a CommonJS file in, in order
WRAPPER_NAMES = ("exports", "require", "module", "__filename", "__dirname")
DEFAULT_EXPORT = "*default*"
# names of the global object itself: ``globalThis.eval`` is the real eval (§6.7)
GLOBAL_OBJECTS = frozenset(("globalThis", "global", "window", "self"))

# Ope.type (§5.5).  The first three are resolved like names (§6.5): ``binds_to`` = the node of the scope
OPE_THIS, OPE_SUPER, OPE_META = "This", "Super", "Meta"
RECEIVERS = (OPE_THIS, OPE_SUPER, OPE_META)
(OPE_ASSIGN, OPE_AUGASSIGN, OPE_LOGICALASSIGN, OPE_UPDATE, OPE_DECLARE, OPE_BINARY, OPE_UNARY, OPE_LOGICAL,
 OPE_TERNARY, OPE_MEMBER, OPE_CHAIN, OPE_SEQUENCE, OPE_SPREAD, OPE_ARRAY, OPE_OBJECT, OPE_PROPERTY, OPE_PATTERN,
 OPE_TEMPLATE, OPE_DELETE) = (
    "Assign", "AugAssign", "LogicalAssign", "Update", "Declare", "Binary", "Unary", "Logical", "Ternary", "Member",
    "Chain", "Sequence", "Spread", "Array", "Object", "Property", "Pattern", "Template", "Delete")
JS_OPE_TYPES = RECEIVERS + (
    OPE_ASSIGN, OPE_AUGASSIGN, OPE_LOGICALASSIGN, OPE_UPDATE, OPE_DECLARE, OPE_BINARY, OPE_UNARY, OPE_LOGICAL,
    OPE_TERNARY, OPE_MEMBER, OPE_CHAIN, OPE_SEQUENCE, OPE_SPREAD, OPE_ARRAY, OPE_OBJECT, OPE_PROPERTY, OPE_PATTERN,
    OPE_TEMPLATE, OPE_DELETE)
PATTERNS = P_OBJECT, P_ARRAY, P_REST, P_DEFAULT = "object", "array", "rest", "default"     # Ope(Pattern).name
FIELD = "field"             # Ope(Property).declared of a class field

SEL_TYPES = ("if", "switch", "case", "default", "try", "catch", "finally")
LOOP_TYPES = ("for", "for-in", "for-of", "for-await-of", "while", "do")
JUMP_TYPES = ("return", "break", "continue", "throw", "yield", "yield*", "await")
STMT_TYPES = ("with", "debugger", "empty", "directive")
CALL_KINDS = C_CALL, C_NEW, C_SUPER, C_TAGGED, C_IMPORT = "call", "new", "super", "tagged", "import"
IMPORT_FORMS = I_STATIC, I_REQUIRE, I_DYNAMIC = "static", "require", "dynamic"
EXPORT_FORMS = E_NAMED, E_DEFAULT, E_ALL, E_CJS = "named", "default", "all", "cjs"
WHOLE = "module.exports"    # the exported name of ``module.exports = value`` (Node's name for it)
EXPRESSION = "<expr>"       # Call.callee when it is neither a name nor a property path

# ref-edge access (§6.1)
A_READ, A_WRITE, A_READWRITE, A_CALL, A_DEL, A_BIND, A_ANNEXB = (
    "read", "write", "readwrite", "call", "del", "bind", "annexb")
ACCESSES = (A_READ, A_WRITE, A_READWRITE, A_CALL, A_DEL, A_BIND, A_ANNEXB)
BASIS_DYNAMIC = "dynamic-scope"

# ast roles in addition to model.AST_ROLES
R_NAME, R_SYMBOL, R_KEY, R_HERITAGE = "name", "symbol", "key", "heritage"
R_TARGET, R_ITER, R_HANDLER, R_FINALLY, R_CASE, R_OBJECT = "target", "iter", "handler", "finally", "case", "object"
R_MODULE = "module"         # Call → Import, Ope(Assign) / Call → Export: what the expression does to the modules
R_ENTRY, R_EXIT = "entry", "exit"
JS_AST_ROLES = M.AST_ROLES + (R_NAME, R_SYMBOL, R_KEY, R_HERITAGE, R_TARGET, R_ITER, R_HANDLER, R_FINALLY, R_CASE,
                              R_OBJECT, R_MODULE, R_ENTRY, R_EXIT)

REASON_WITH = "with の対象のプロパティかもしれない"

_REQUIRED = {M.AST: ("role", "index"), M.REF: ("access", "certainty")}
# attribute → its values, by kind; and the attributes a kind always has
_TYPES = {M.SEL: SEL_TYPES, M.LOOP: LOOP_TYPES, M.JUMP: JUMP_TYPES, STMT: STMT_TYPES, M.OPE: JS_OPE_TYPES}
_FORMS = {IMPORT: IMPORT_FORMS, EXPORT: EXPORT_FORMS}
_ATTRS = {M.CALL: ("callee", "callee_name", "call_kind", "optional", "conditional", "resolved", "reason"),
          M.NUM: ("raw", "value", "literal"), M.STR: ("raw", "value"), IMPORT: ("form", "module", "names"),
          EXPORT: ("form", "module", "names"), M.LABEL: ("name",), M.USE: ("name", "access"),
          M.FUNC: ("name", "qualname", "func_kind", "doc", "params"), M.TYPE: ("name", "qualname", "category", "doc")}


def validate_js_graph(g):
    """Problems of a graph's shape (the counterpart of ``c_builder.validate_graph``); [] when it is sound.

    Checked: the common attributes and their ranges, the vocabulary, one ``ast`` parent for every node but the file
    and no cycle, no two children of a node with one index, every node's range inside its parent's, every ``Use``
    with a binding (or an ``Unresolved``), every ``Var`` in the scope its ``scope`` names, at most one ``Var`` per
    scope and name, one ``Entry``, one ``Exit`` and one ``Exit(how=raise)`` for the file and every ``Func``.
    """
    problems = []
    nodes = g.nodes
    files = [n for n, d in nodes(data=True) if d.get("kind") == M.FILE]
    if len(files) != 1:
        return [f"{len(files)} File nodes"]
    parents = {}
    targets = {}
    places = set()
    ends = {}
    for u, v, data in g.edges(data=True):
        layer = data.get("layer")
        if layer not in _REQUIRED:
            problems.append(f"{u} -> {v}: unknown layer {layer!r}")
            continue
        for name in _REQUIRED[layer]:
            if name not in data:
                problems.append(f"{u} -> {v} ({layer}): missing {name}")
        if layer == M.AST:
            if data.get("role") not in JS_AST_ROLES:
                problems.append(f"{u} -> {v}: unknown role {data.get('role')!r}")
            if v in parents:
                problems.append(f"{v}: two ast parents")
            parents[v] = u
            if (u, data.get("index")) in places:
                problems.append(f"{u}: two children with index {data.get('index')}")
            places.add((u, data.get("index")))
            if nodes[v]["kind"] in (M.ENTRY, M.EXIT):
                ends.setdefault(u, []).append((nodes[v]["kind"], nodes[v].get("how")))
        else:
            if data.get("access") not in ACCESSES:
                problems.append(f"{u} -> {v}: unknown access {data.get('access')!r}")
            if data.get("certainty") not in (M.CERTAIN, M.CANDIDATE, M.UNRESOLVED_CALL):
                problems.append(f"{u} -> {v}: unknown certainty {data.get('certainty')!r}")
            if nodes[u]["kind"] == M.USE and nodes[u].get("access") != data.get("access"):
                problems.append(f"{u} -> {v}: access {data.get('access')!r} of a {nodes[u].get('access')!r} use")
            if nodes[u]["kind"] in (M.CALL, M.NUM, M.STR, M.ENTRY, M.EXIT):
                problems.append(f"{u} -> {v}: ref from a {nodes[u]['kind']}")
            if nodes[v]["kind"] not in (M.VAR, M.UNRESOLVED):
                problems.append(f"{u} -> {v}: ref to a {nodes[v]['kind']}")
            targets.setdefault(u, []).append(v)
    seen = set()
    for node, data in nodes(data=True):
        missing = [name for name in JS_COMMON_ATTRS if name not in data]
        if missing:
            problems.append(f"{node}: missing {', '.join(missing)}")
            continue
        kind = data["kind"]
        if kind not in JS_NODE_KINDS:
            problems.append(f"{node}: unknown kind {kind!r}")
        start, end = data["range"]
        if not 0 <= start <= end:
            problems.append(f"{node}: range {data['range']}")
        if (data["line"], data["col"]) < (1, 1) or (data["end_line"], data["end_col"]) < (data["line"], data["col"]):
            problems.append(f"{node}: position {data['line']}:{data['col']}-{data['end_line']}:{data['end_col']}")
        if kind == M.USE and not targets.get(node):
            problems.append(f"{node}: a use without a ref edge")
        if kind == M.VAR:
            if data.get("scope") not in g:
                problems.append(f"{node}: no scope {data.get('scope')!r}")
            if data.get("role") not in ROLES or data.get("decl_kind") not in DECL_KINDS:
                problems.append(f"{node}: role {data.get('role')!r} decl_kind {data.get('decl_kind')!r}")
            key = (data.get("scope"), data.get("name"), data.get("role") == R_ATTR)
            if key in seen:
                problems.append(f"{node}: two bindings of {data.get('name')!r} in one scope")
            seen.add(key)
        if kind == M.FUNC and data.get("func_kind") not in FUNC_KINDS:
            problems.append(f"{node}: func_kind {data.get('func_kind')!r}")
        if kind == M.BLOCK and data.get("scope_kind") is not None and data["scope_kind"] not in SCOPE_KINDS:
            problems.append(f"{node}: scope_kind {data.get('scope_kind')!r}")
        missing = [name for name in _ATTRS.get(kind, ()) if name not in data]
        if missing:
            problems.append(f"{node} ({kind}): missing {', '.join(missing)}")
        if kind in _TYPES and data.get("type") not in _TYPES[kind]:
            problems.append(f"{node}: {kind} type {data.get('type')!r}")
        if kind in _FORMS and data.get("form") not in _FORMS[kind]:
            problems.append(f"{node}: {kind} form {data.get('form')!r}")
        if kind == M.CALL and data.get("call_kind") not in CALL_KINDS:
            problems.append(f"{node}: call_kind {data.get('call_kind')!r}")
        if kind == M.OPE and (data.get("type") in RECEIVERS) != (data.get("binds_to") in g):
            problems.append(f"{node}: binds_to {data.get('binds_to')!r}")
        if kind in (M.FILE, M.FUNC) and sorted(ends.get(node, ()), key=str) != [
                (M.ENTRY, None), (M.EXIT, "raise"), (M.EXIT, None)]:
            problems.append(f"{node}: Entry / Exit {ends.get(node)}")
        if kind == M.FILE:
            continue
        parent = parents.get(node)
        if parent is None:
            problems.append(f"{node}: no ast parent")
            continue
        outer = nodes[parent].get("range") or (0, 0)
        if not (outer[0] <= start and end <= outer[1]):
            problems.append(f"{node}: range {data['range']} outside its parent {parent} {outer}")
    # every chain of parents ends at the file (iterative: chains can be long)
    good = set(files)
    for node in nodes:
        chain = []
        while node not in good:
            chain.append(node)
            node = parents.get(node)
            if node is None or len(chain) > len(nodes):
                problems.append(f"{chain[0]}: not under the file")
                break
        good.update(chain)
    return problems
