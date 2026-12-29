"""Vocabulary of the C property graph (docs/specs/c-property-graph-spec.md §5, §6).

Node kinds, edge layers, attribute names and the ID scheme.  The builder
(``c_builder``), the project merge (``project``) and the checks import the
names from here so that a typo is an ``AttributeError``, not a silent miss.
"""
from __future__ import annotations

import re

# Version of the graph's shape (node kinds, attributes, edges).  Raise it whenever the builder
# changes what it produces: cached graphs of another version are rebuilt (graph/cache.py).
GRAPH_SCHEMA_VERSION = 23

# -- node kinds (§5) ------------------------------------------------------------
FILE = "File"
FUNC = "Func"
VAR = "Var"
TYPE = "Type"
MACRO = "Macro"
BLOCK = "Block"
SEL = "Sel"
LOOP = "Loop"
JUMP = "Jump"
LABEL = "Label"
OPE = "Ope"
CALL = "Call"
USE = "Use"
NUM = "Num"
STR = "Str"
INIT = "Init"
UNRESOLVED = "Unresolved"
ENTRY = "Entry"
EXIT = "Exit"
ASM = "Asm"         # a GNU asm statement / file-scope asm (spec §12.1)
ERROR = "Error"       # a range the tolerant mode could not analyze (spec §13); a pass-through node in the cfg
NODE_KINDS = (FILE, FUNC, VAR, TYPE, MACRO, BLOCK, SEL, LOOP, JUMP, LABEL, OPE, CALL, USE, NUM, STR, INIT,
              UNRESOLVED, ENTRY, EXIT, ERROR, ASM)

# Error.stage / Error.granularity (spec §13)
ERROR_STAGES = ("preprocess", "lex", "parse")
ERROR_GRANULARITIES = ("statement", "block", "body", "declaration", "token")

# Attributes every node carries (§5).
COMMON_ATTRS = ("kind", "file", "line", "col", "end_line", "text", "variants", "from_macro", "in_system_header",
                "src_text", "src_text_exact")

# -- edge layers (§6) -----------------------------------------------------------
AST = "ast"
CFG = "cfg"
REF = "ref"
DFG = "dfg"
CALL_LAYER = "call"
TYPE_LAYER = "type"
INCLUDE = "include"
LAYERS = (AST, CFG, REF, DFG, CALL_LAYER, TYPE_LAYER, INCLUDE)

# ast roles
AST_ROLES = ("lhs", "rhs", "operand", "cond", "then", "else", "init", "update", "body", "arg", "callee", "base",
             "index", "member", "value", "param", "item", "decl", "size", "width", "message")

# cfg branches
FLOW, TRUE, FALSE = "flow", "true", "false"
CASE, DEFAULT, FALLTHROUGH = "case", "default", "fallthrough"
LOOP_BACK, BREAK, CONTINUE, GOTO, RETURN = "loop-back", "break", "continue", "goto", "return"
NORETURN = "noreturn"           # a call of a noreturn function: the flow ends at Exit (Clang's CFG)
BRANCHES = (FLOW, TRUE, FALSE, CASE, DEFAULT, FALLTHROUGH, LOOP_BACK, BREAK, CONTINUE, GOTO, RETURN, NORETURN)

# Call.resolved.  A "direct call" (§6.1 / §11) is a call whose callee is an identifier not bound to an
# object: direct / external / builtin / implicit (C89 implicit declaration: no declaration at all).
# funcptr: the callee is an object or an expression.  unknown: an identifier bound to something that
# is neither a function nor an object (not produced for C17 input that Clang accepts).
DIRECT, EXTERNAL, BUILTIN, IMPLICIT = "direct", "external", "builtin", "implicit"
FUNCPTR, UNKNOWN = "funcptr", "unknown"
DIRECT_RESOLUTIONS = (DIRECT, EXTERNAL, BUILTIN, IMPLICIT)
RESOLVED_TO_FUNC = (DIRECT, EXTERNAL, BUILTIN)   # those with a call edge (certainty=direct) to a Func

# call-edge certainty: resolved (direct), a function-pointer candidate, or not resolved (→ Unresolved)
CERTAIN, CANDIDATE, UNRESOLVED_CALL = "direct", "candidate", "unresolved"

# call-edge resolution: an edge from a function-pointer Call to a candidate callee (docs/specs §6.4).  The
# edge keeps certainty=candidate and adds resolution=indirect, complete (is the candidate set closed?),
# evidence (where the function's address was taken, "file:line,...").  Call.indirect holds the verdict.
INDIRECT = "indirect"
FP_IR_KEY = "fp_ir"          # graph.graph[...]: the value-flow facts the resolver (graph.c_indirect) solves

# type-edge relations
OF, POINTER_TO, ARRAY_OF, MEMBER, ALIAS, RETURNS = "of", "pointer-to", "array-of", "member", "alias", "returns"
INCOMPLETE = "unresolved"   # Type(is_complete=False) -> Unresolved(what=type)

# Unresolved.what
WHAT_CALLEE, WHAT_TYPE, WHAT_SYMBOL = "callee", "type", "symbol"

# Unresolved.reason (fixed wording so that views and tests can rely on it)
REASON_UNDECLARED = "宣言が見つからない"
REASON_IMPLICIT = "宣言が無い (暗黙の関数宣言)"
REASON_NO_ASSIGNMENT = "関数ポインタの代入元が見つからない"
REASON_UNTYPED_CALLEE = "呼び先の式の型・代入先を解決できない"
REASON_UNKNOWN_MEMBER = "メンバの属する構造体を解決できない"
REASON_TYPE_NAME = "型名を解決できない"
REASON_TYPEOF = "typeof の型を求めていない"
REASON_INCOMPLETE = "翻訳単位内に定義が無い(不完全型)"
REASON_INCOMPLETE_USED = "定義が無いのに完全型として使われている(不完全型)"

# Call.indirect["reasons"]: why a function-pointer call's candidate set is not closed (complete=False)
WHY_INT_CAST = "整数からポインタへのキャスト"
WHY_EXTERNAL_RETURN = "解析していない外部関数の戻り値"
WHY_EXTERNAL_VAR = "解析範囲に定義が無い外部変数"
WHY_EXTERNAL_CALLER = "外部から呼ばれる関数の引数"
WHY_EXPOSED = "解析していない外部関数へ渡した(または外部から受け取った)領域"
WHY_VA_ARG = "可変長引数から取り出した値"
WHY_ASM_OUTPUT = "asm 文の出力"
WHY_UNKNOWN_CALLEE = "呼び先が閉じていない間接呼び出しの戻り値"

# Ope.type
OPE_TYPES = ("Assign", "Binary", "Unary", "Ternary", "Cast", "Sizeof", "Alignof", "Index", "Member", "Comma",
             "Generic", "CompoundLiteral", "Builtin", "StaticAssert")


# -- IDs (§5) -------------------------------------------------------------------
_DRIVE = re.compile(r"^/mnt/([a-zA-Z])/")


def id_path(file, root=None):
    """The path part of an ID: relative to ``root`` when possible, never absolute.

    ``/mnt/c/x`` (WSL spelling in line markers) is read as ``C:/x``.  A path that
    stays outside ``root`` loses its drive / leading ``/`` (``/usr/include/stdio.h``
    becomes ``usr/include/stdio.h``) so that IDs do not depend on the machine.
    """
    path = file.replace("\\", "/")
    match = _DRIVE.match(path)
    if match:
        path = f"{match[1].upper()}:/" + path[match.end():]
    if root is not None:
        base = str(root).replace("\\", "/").rstrip("/") + "/"
        if path.lower().startswith(base.lower()):
            return path[len(base):]
    path = re.sub(r"^[A-Za-z]:/", "", path)
    return path.lstrip("/")


class IdAllocator:
    """Unique node IDs: ``path::name`` for file-scope symbols, ``path::symbol#n`` inside one."""

    def __init__(self):
        self.used = set()
        self.counters = {}

    def scoped(self, path, name):
        """``path::name``; a clash (e.g. two anonymous tags) gets ``#2``, ``#3`` …"""
        base = f"{path}::{name}"
        number = self.counters.get(base, 1)     # those before it are taken
        candidate = base if number == 1 else f"{base}#{number}"
        while candidate in self.used:
            number += 1
            candidate = f"{base}#{number}"
        self.counters[base] = number
        self.used.add(candidate)
        return candidate

    def numbered(self, path, symbol):
        """``path::symbol#n`` with ``n`` counting up per (path, symbol)."""
        key = (path, symbol)
        number = self.counters.get(key, 0)
        while True:
            number += 1
            candidate = f"{path}::{symbol}#{number}"
            if candidate not in self.used:
                break
        self.counters[key] = number
        self.used.add(candidate)
        return candidate
