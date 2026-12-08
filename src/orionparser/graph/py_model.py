"""Vocabulary of the Python property graph (docs/specs/python-property-graph-spec.md §3, §4).

The C vocabulary (``model``) is reused as is; this module only adds what Python needs.
It is kept apart from ``model.py`` until the two are merged (``model.py`` is being
edited for the C side at the same time).
"""
from __future__ import annotations

from . import model as M

PY_GRAPH_SCHEMA_VERSION = 17

# -- node kinds (§3) ------------------------------------------------------------------------
WITH = "With"
IMPORT = "Import"
STMT = "Stmt"        # pass / global / nonlocal / assert (statements that are no other kind)
ERROR = "Error"      # a statement the parser could not read: reason = the syntax error, source = the text
PY_NODE_KINDS = (M.FILE, M.FUNC, M.VAR, M.TYPE, M.BLOCK, M.SEL, M.LOOP, M.JUMP, WITH, M.OPE, M.CALL, M.USE,
                 M.NUM, M.STR, IMPORT, STMT, M.UNRESOLVED, M.ENTRY, M.EXIT, ERROR)

# Attributes every node carries.  ``end_col`` is the 1-based column of the last character.
PY_COMMON_ATTRS = ("kind", "file", "line", "col", "end_line", "end_col", "text")

# Sel.type
SEL_IF, SEL_COMP_IF, SEL_MATCH, SEL_CASE, SEL_TRY, SEL_EXCEPT, SEL_ELSE, SEL_FINALLY = (
    "if", "comp-if", "match", "case", "try", "except", "else", "finally")
# Loop.type
LOOP_FOR, LOOP_ASYNC_FOR, LOOP_WHILE, LOOP_COMPREHENSION = "for", "async for", "while", "comprehension"
# Jump.type
JUMP_TYPES = ("return", "break", "continue", "raise", "yield", "yield from", "await")
# Stmt.type
STMT_TYPES = ("pass", "global", "nonlocal", "assert")
# Ope.type
PY_OPE_TYPES = ("Assign", "AugAssign", "AnnAssign", "Binary", "Unary", "Bool", "Compare", "Ternary", "Subscript",
                "Attribute", "Slice", "Starred", "NamedExpr", "Display", "Comprehension", "FString", "Delete",
                "Pattern")

# -- ast roles (in addition to model.AST_ROLES) ------------------------------------------------
PY_AST_ROLES = M.AST_ROLES + ("target", "iter", "decorator", "default", "annotation", "returns", "keyword",
                              "handler", "finally", "pattern", "guard", "symbol", "format", "lower", "upper",
                              "step", "cause", "subject", "case")

# -- cfg branches ----------------------------------------------------------------------------------
RAISE, EXCEPT, FINALLY, ELSE = "raise", "except", "finally", "else"
SUPPRESS = "suppress"    # a with's __exit__ swallowed the exception: on after the with statement (§17)
PY_BRANCHES = (M.FLOW, M.TRUE, M.FALSE, M.CASE, M.LOOP_BACK, M.BREAK, M.CONTINUE, M.RETURN, RAISE, EXCEPT,
               FINALLY, ELSE, SUPPRESS)
# cfg edge attributes besides ``branch`` (§17): ``exc`` (an exception travels the edge), ``implicit`` (an
# exception no ``raise`` statement raises).  Node attributes: ``reachable=False`` (code CPython removes),
# ``no_code=True`` (a statement CPython emits no instruction for: global / nonlocal, a function's docstring,
# a bare annotation in a function), ``Exit.how="raise"`` (the scope's exit by an exception),
# ``With.how`` (exit nodes: return / break / continue / exception), ``Use.maybe_unbound=True``.
# ref-edge access (§17.7, schema 16): besides read / write / readwrite / del / call / global / closure, ``bind``
# (a def / class / import / type alias statement's node -> the Var it binds) and ``maybe-write`` / ``maybe-del``
# (``obj.x = ...`` on a receiver other than a method's self -> every Var(role=attr) named x of the module).
REF_BIND, REF_MAYBE_WRITE, REF_MAYBE_DEL = "bind", "maybe-write", "maybe-del"

# -- Call.resolved (§4.2) ----------------------------------------------------------------------------
R_DIRECT, R_CLASS, R_METHOD, R_IMPORTED, R_BUILTIN, R_DYNAMIC, R_UNKNOWN = (
    "direct", "class", "method", "imported", "builtin", "dynamic", "unknown")
R_CANDIDATE = "candidate"   # a name bound to several defs / a decorated def (spec §12 of the Python spec)
PY_RESOLUTIONS = (R_DIRECT, R_CLASS, R_METHOD, R_IMPORTED, R_BUILTIN, R_DYNAMIC, R_UNKNOWN, R_CANDIDATE)

# call-edge certainty: model.CERTAIN / CANDIDATE / UNRESOLVED_CALL

# -- type-edge relations ---------------------------------------------------------------------------
INHERITS, ANNOTATION, DECORATED_BY = "inherits", "annotation", "decorated-by"
PY_RELATIONS = (INHERITS, ANNOTATION, M.RETURNS, DECORATED_BY, M.INCOMPLETE)

# -- Unresolved.what ------------------------------------------------------------------------------
WHAT_CALLEE, WHAT_TYPE, WHAT_SYMBOL, WHAT_MODULE = "callee", "type", "symbol", "module"

# -- Unresolved.reason / Call.reason (fixed wording) ------------------------------------------------
REASON_UNBOUND = "名前がどのスコープにも束縛されず builtins にも無い"
REASON_STAR_IMPORT = "スター import から来た可能性がある (中身は解析していない)"
REASON_EXTERNAL_MODULE = "プロジェクト外のモジュール"
REASON_NOT_IN_MODULE = "モジュールの中身を解析していない (プロジェクト結合は次の段階)"
REASON_PARAMETER = "引数に束縛された値の呼び出し"
REASON_VARIABLE = "変数に代入された値の呼び出し (代入元を追っていない)"
REASON_REBOUND = "同じ名前が複数の def / class に束縛される"
REASON_DECORATED = "デコレータで別の値に置き換えられうる"
REASON_RECEIVER = "受け手の型が決まらない"
REASON_EXPRESSION = "呼び先が名前でも属性でもない式"
REASON_NO_METHOD = "メソッドの定義がこのモジュールのクラス階層に見つからない"
REASON_BASE_UNKNOWN = "基底クラスをこのモジュール内で解決できない"
REASON_GLOBAL_UNBOUND = "global 宣言されたがモジュールに束縛が無い"
REASON_CLASS_ATTR = "クラス属性の呼び出し (def 以外に束縛)"
REASON_DYNAMIC_NAMESPACE = "名前空間が実行時に書き換えられうる"
REASON_SUPER_MRO = "super() の行き先はインスタンスのクラスの MRO による (サブクラスで変わる)"
REASON_ARGUMENT = "関数が引数として渡される (渡した先で呼ばれうる)"

# symtable scope names (the oracle uses the same words)
SCOPE_LOCAL, SCOPE_GLOBAL_EXPLICIT, SCOPE_GLOBAL_IMPLICIT, SCOPE_FREE, SCOPE_CELL = (
    "local", "global-explicit", "global-implicit", "free", "cell")
