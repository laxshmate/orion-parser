"""Compare the project's Python AST with CPython's ``ast.parse`` (python-property-graph-spec.md §13).

    python tools/conformance/check_py_ast.py [--corpus NAME ...] [--file PATH ...] [--jobs N] [--show N] [--out DIR]

Both trees are turned into the same canonical form — nested tuples shaped like
``ast.dump(tree, include_attributes=False)`` (node type, then its fields in CPython's
order; ``ctx`` included, ``type_comment`` left out) — by two separate functions:
``cpython_canonical`` reads ``ast`` nodes, ``own_canonical`` reads the project's dicts.
Where the project's dict lacks the information CPython's tree has, ``own_canonical``
writes a ``<missing: …>`` marker (counted, never hidden).

Per file: parse failure (no tree, an ``ErrorNode``, a tokenizer / parser error) or the
first structural difference (its path, both subtrees) — classified by syntax — and the
positions of all nodes compared in a separate column (line / col / end; CPython's
``col_offset`` is a UTF-8 byte offset and is converted to characters).
Out of scope: files CPython rejects.  Exit code 1 if any file differs or fails.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
import tokenize
import warnings

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

POSITIONED = (ast.stmt, ast.expr, ast.excepthandler, ast.arg, ast.keyword, ast.alias, ast.pattern, ast.type_param)
SKIP_FIELDS = ("type_comment", "type_ignores")

# =============================================================================================
# CPython side
# =============================================================================================


def _const(value):
    if value is Ellipsis:
        return ("Ellipsis",)
    return (type(value).__name__, repr(value))


def cpython_canonical(node, positions, lines_bytes):
    """(canonical tuple); appends (node type, (line, col, end_line, end_col)) for positioned nodes."""
    if isinstance(node, list):
        return tuple([cpython_canonical(item, positions, lines_bytes) for item in node])
    if not isinstance(node, ast.AST):
        return node
    name = type(node).__name__
    if isinstance(node, POSITIONED) and getattr(node, "lineno", None) is not None:
        positions.append((name, _char_pos(node, lines_bytes)))
    if isinstance(node, (ast.expr_context, ast.operator, ast.unaryop, ast.cmpop, ast.boolop)):
        return name
    if isinstance(node, ast.Constant):
        return ("Constant", _const(node.value), node.kind)
    fields = []
    for field in node._fields:
        if field in SKIP_FIELDS:
            continue
        fields.append(cpython_canonical(getattr(node, field), positions, lines_bytes))
    return (name,) + tuple(fields)


def _char_pos(node, lines_bytes):
    def col(line, offset):
        if line is None or offset is None:
            return None
        raw = lines_bytes[line - 1] if 0 < line <= len(lines_bytes) else b""
        return len(raw[:offset].decode("utf-8", errors="replace"))
    return (node.lineno, col(node.lineno, node.col_offset), node.end_lineno, col(node.end_lineno, node.end_col_offset))


# =============================================================================================
# project side
# =============================================================================================
BINOPS = {"+": "Add", "-": "Sub", "*": "Mult", "@": "MatMult", "/": "Div", "%": "Mod", "**": "Pow",
          "<<": "LShift", ">>": "RShift", "|": "BitOr", "^": "BitXor", "&": "BitAnd", "//": "FloorDiv"}
UNARY = {"-": "USub", "+": "UAdd", "~": "Invert", "not": "Not"}
COMPARE = {"==": "Eq", "!=": "NotEq", "<": "Lt", "<=": "LtE", ">": "Gt", ">=": "GtE", "is": "Is",
           "is not": "IsNot", "in": "In", "not in": "NotIn"}


class Own:
    """Project AST dict → canonical tuple (plus positions in the same pre-order as CPython's)."""

    def __init__(self, positions, line_starts):
        self.positions = positions
        self.line_starts = line_starts
        self.out_positions = []
        self.out_lines = []          # the AST's own "_line" of each positioned node (same order)
        self.missing = Counter()

    def pos(self, kind, src):
        span = self.positions.get(id(src)) if isinstance(src, (dict, list)) else None
        self.out_lines.append(src.get("_line") if isinstance(src, dict) else None)
        if span is None:
            self.out_positions.append((kind, None))
            return
        start, end = span
        line, col = self.lc(start)
        end_line, end_col = self.lc(end)
        self.out_positions.append((kind, (line, col, end_line, end_col)))

    def lc(self, offset):
        starts = self.line_starts
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1, offset - starts[lo]

    def miss(self, what):
        self.missing[what] += 1
        return f"<missing: {what}>"

    # -- module / statements ------------------------------------------------------------------
    def module(self, tree):
        return ("Module", self.body(tree.get("body") or []))

    def body(self, stmts):
        return tuple([self.stmt(s) for s in stmts])

    def stmt(self, s):
        kind = s.get("type")
        if kind == "ErrorNode":
            return "<ErrorNode>"
        if kind in ("Yield", "YieldFrom"):          # a statement-level yield is Expr(Yield)
            self.pos("Expr", s)
            return ("Expr", self.expr(s))
        handler = getattr(self, "s_" + kind, None)
        if handler is None:
            return f"<unknown statement {kind}>"
        return handler(s)

    def s_Expr(self, s):
        self.pos("Expr", s)
        return ("Expr", self.expr(s["value"]))

    def s_Assign(self, s):
        self.pos("Assign", s)
        targets = []
        node = s
        while isinstance(node, dict) and node.get("type") == "Assign":
            targets.append(node["target"])
            node = node["value"]
        canon_targets = tuple([self.expr(t, "Store") for t in targets])
        return ("Assign", canon_targets, self.expr(node))

    def s_AugAssign(self, s):
        self.pos("AugAssign", s)
        op = s["op"][:-1]
        return ("AugAssign", self.expr(s["target"], "Store"), BINOPS.get(op, "?" + op), self.expr(s["value"]))

    def s_AnnAssign(self, s):
        self.pos("AnnAssign", s)
        simple = s.get("simple")
        if simple is None:
            simple = self.miss("AnnAssign.simple")
        return ("AnnAssign", self.expr(s["target"], "Store"), self.expr(s["annotation"]),
                self.opt(s.get("value")), simple)

    def s_Return(self, s):
        self.pos("Return", s)
        return ("Return", self.opt(s.get("value")))

    def s_Raise(self, s):
        self.pos("Raise", s)
        return ("Raise", self.opt(s.get("exc")), self.opt(s.get("cause")))

    def s_Pass(self, s):
        self.pos("Pass", s)
        return ("Pass",)

    def s_Break(self, s):
        self.pos("Break", s)
        return ("Break",)

    def s_Continue(self, s):
        self.pos("Continue", s)
        return ("Continue",)

    def s_Delete(self, s):
        self.pos("Delete", s)
        target = s["target"]
        if isinstance(target, dict) and target.get("type") == "Tuple" and not target.get("_paren"):
            targets = target["elts"]
        else:
            targets = [target]
        return ("Delete", tuple([self.expr(t, "Del") for t in targets]))

    def s_Assert(self, s):
        self.pos("Assert", s)
        return ("Assert", self.expr(s["test"]), self.opt(s.get("msg")))

    def s_Global(self, s):
        self.pos("Global", s)
        return ("Global", tuple(s["names"]))

    def s_Nonlocal(self, s):
        self.pos("Nonlocal", s)
        return ("Nonlocal", tuple(s["names"]))

    def s_Import(self, s):
        self.pos("Import", s)
        return ("Import", tuple([self.alias(a) for a in s["names"]]))

    def s_ImportFrom(self, s):
        self.pos("ImportFrom", s)
        raw = s.get("module") or ""
        level = len(raw) - len(raw.lstrip("."))
        module = raw[level:] or None
        return ("ImportFrom", module, tuple([self.alias(a) for a in s["names"]]), level)

    def alias(self, a):
        self.pos("alias", a)
        return ("alias", a["name"], a.get("alias"))

    def s_TypeAlias(self, s):
        self.pos("TypeAlias", s)
        name = self.expr(s["name_node"]) if "name_node" in s else self.miss("TypeAlias.name_node")
        return ("TypeAlias", name, self.type_params(s.get("type_params")), self.expr(s["value"]))

    def type_params(self, params):
        out = []
        for param in params or []:
            self.pos(param["type"], param)
            if param["type"] == "TypeVar":
                out.append(("TypeVar", param["name"], self.opt(param.get("bound")), self.opt(param.get("default"))))
            else:
                out.append((param["type"], param["name"], self.opt(param.get("default"))))
        return tuple(out)

    def s_If(self, s):
        self.pos("If", s)
        return ("If", self.expr(s["test"]), self.body(s["body"]), self.body(s.get("orelse") or []))

    def s_While(self, s):
        self.pos("While", s)
        return ("While", self.expr(s["test"]), self.body(s["body"]), self.body(s.get("orelse") or []))

    def s_For(self, s, name="For"):
        self.pos(name, s)
        return (name, self.expr(s["target"], "Store"), self.expr(s["iter"]), self.body(s["body"]),
                self.body(s.get("orelse") or []))

    def s_AsyncFor(self, s):
        return self.s_For(s, "AsyncFor")

    def s_Try(self, s):
        star = any(h.get("star") for h in s.get("handlers") or [])
        name = "TryStar" if star else "Try"
        self.pos(name, s)
        body = self.body(s["body"])
        handlers = tuple([self.handler(h) for h in s.get("handlers") or []])
        return (name, body, handlers, self.body(s.get("orelse") or []), self.body(s.get("finalbody") or []))

    def handler(self, h):
        self.pos("ExceptHandler", h)
        return ("ExceptHandler", self.opt(h.get("exc_type")), h.get("name"), self.body(h["body"]))

    def s_With(self, s, name="With"):
        self.pos(name, s)
        items = tuple([("withitem", self.expr(i["context"]),
                       self.expr(i["alias"], "Store") if i.get("alias") is not None else None)
                      for i in s["items"]])
        return (name, items, self.body(s["body"]))

    def s_AsyncWith(self, s):
        return self.s_With(s, "AsyncWith")

    def s_FunctionDef(self, s, name="FunctionDef"):
        self.pos(name, s)
        # CPython field order (the pre-order of the positions): name, args, body, decorator_list, returns,
        # type_params
        args = self.arguments(s.get("params") or [], annotations=True)
        body = self.body(s["body"])
        decorators = tuple([self.expr(d) for d in s.get("decorators") or []])
        returns = self.opt(s.get("returns"))
        return (name, s["name"], args, body, decorators, returns, self.type_params(s.get("type_params")))

    def s_AsyncFunctionDef(self, s):
        return self.s_FunctionDef(s, "AsyncFunctionDef")

    def s_ClassDef(self, s):
        self.pos("ClassDef", s)
        bases, keywords = self.call_args(s.get("bases") or [])
        body = self.body(s["body"])
        decorators = tuple([self.expr(d) for d in s.get("decorators") or []])
        return ("ClassDef", s["name"], bases, keywords, body, decorators, self.type_params(s.get("type_params")))

    def s_Match(self, s):
        self.pos("Match", s)
        subject = self.expr(s["subject"])
        cases = []
        for case in s["cases"]:
            pattern = self.pattern(case["pattern"])
            guard = self.opt(case.get("guard"))
            cases.append(("match_case", pattern, guard, self.body(case["body"])))
        return ("Match", subject, tuple(cases))

    # -- arguments ---------------------------------------------------------------------------------
    def arguments(self, params, annotations):
        posonly, args, kwonly = [], [], []
        vararg = kwarg = None
        seen_star = False
        for param in params:
            raw = param["name"]
            if raw == "*":
                seen_star = True
            elif raw.startswith("**"):
                kwarg = (raw[2:], param)
            elif raw.startswith("*"):
                vararg = (raw[1:], param)
                seen_star = True
            elif seen_star:
                kwonly.append((raw, param))
            else:
                (posonly if param.get("posonly") else args).append((raw, param))
        # CPython's field order: posonlyargs, args, vararg, kwonlyargs, kw_defaults, kwarg, defaults
        c_posonly = tuple([self.arg(n, p, annotations) for n, p in posonly])
        c_args = tuple([self.arg(n, p, annotations) for n, p in args])
        c_vararg = self.arg(vararg[0], vararg[1], annotations) if vararg else None
        c_kwonly = tuple([self.arg(n, p, annotations) for n, p in kwonly])
        c_kw_defaults = tuple([self.opt(p.get("default")) for _, p in kwonly])
        c_kwarg = self.arg(kwarg[0], kwarg[1], annotations) if kwarg else None
        c_defaults = tuple([self.expr(p["default"]) for _, p in posonly + args if p.get("default") is not None])
        return ("arguments", c_posonly, c_args, c_vararg, c_kwonly, c_kw_defaults, c_kwarg, c_defaults)

    def arg(self, name, param, annotations):
        self.pos("arg", param)
        annotation = param.get("annotation")
        return ("arg", name, self.expr(annotation) if annotation is not None else None)

    def call_args(self, items):
        positional = [i for i in items if not (isinstance(i, dict) and i.get("type") in ("keyword", "DictUnpack"))]
        named = [i for i in items if isinstance(i, dict) and i.get("type") in ("keyword", "DictUnpack")]
        # CPython lists the positional arguments first, keywords after (pre-order follows the fields)
        args = tuple([self.expr(a) for a in positional])
        keywords = []
        for item in named:
            self.pos("keyword", item)
            keywords.append(("keyword", item["arg"] if item["type"] == "keyword" else None, self.expr(item["value"])))
        return args, tuple(keywords)

    # -- expressions -----------------------------------------------------------------------------
    def opt(self, e, ctx="Load"):
        return None if e is None else self.expr(e, ctx)

    def expr(self, e, ctx="Load"):
        if not isinstance(e, dict):
            return f"<not a node: {e!r}>"
        kind = e.get("type")
        handler = getattr(self, "e_" + str(kind), None)
        if handler is None:
            return f"<unknown expression {kind}>"
        if kind in CTX_TYPES:
            # the AST says it (audit L6): the checker does not work the context out itself
            ctx = e.get("ctx") or self.miss(f"{kind}.ctx")
        return handler(e, ctx)

    def e_Name(self, e, ctx):
        self.pos("Name", e)
        return ("Name", e["id"], ctx)

    def e_Num(self, e, ctx):
        self.pos("Constant", e)
        if "n" not in e:
            return ("Constant", self.miss("Num.n (the value)"), None)
        return ("Constant", _const(_number_from_ast(e["n"])), None)

    def e_Constant(self, e, ctx):
        self.pos("Constant", e)
        value = e["value"]
        return ("Constant", _const(Ellipsis if value == "..." else value), None)

    def e_Str(self, e, ctx):
        if "parts" in e:
            self.pos("JoinedStr", e)
            return ("JoinedStr", tuple([self.fpart(part, e, "parts", k) for k, part in enumerate(e["parts"])]))
        self.pos("Constant", e)
        if "s" not in e:
            return ("Constant", self.miss("Str.s (string value)"), None)
        value = e["s"]
        if not isinstance(value, str):
            return ("Constant", self.miss("Str.s must be a str (bytes are latin-1 text with bytes: true)"), None)
        return ("Constant", _const(value.encode("latin-1") if e.get("bytes") else value), e.get("kind"))

    def extra_pos(self, kind, key):
        span = self.extra.get(key)
        if span is None:
            self.out_positions.append((kind, "inside f-string"))
            self.out_lines.append("n/a")
        else:
            self.out_positions.append((kind, self.lc(span[0]) + self.lc(span[1])))
            self.out_lines.append("n/a")

    def fpart(self, part, owner, field, index):
        if isinstance(part, str):
            self.extra_pos("Constant", (id(owner), field, index))
            return ("Constant", _const(part), None)
        self.pos("FormattedValue", part)
        conversion = {None: -1, "s": 115, "r": 114, "a": 97}.get(part.get("conversion"), -2)
        spec = part.get("format_spec")
        value = self.expr(part["value"])
        if spec is not None:
            self.extra_pos("JoinedStr", (id(part), "format_spec"))
            spec_canon = ("JoinedStr", tuple([self.fpart(p, part, "format_spec", k) for k, p in enumerate(spec)]))
        else:
            spec_canon = None
        return ("FormattedValue", value, conversion, spec_canon)

    def e_BinOp(self, e, ctx):
        self.pos("BinOp", e)
        return ("BinOp", self.expr(e["left"]), BINOPS.get(e["op"], "?" + str(e["op"])), self.expr(e["right"]))

    def e_UnaryOp(self, e, ctx):
        self.pos("UnaryOp", e)
        return ("UnaryOp", UNARY.get(e["op"], "?" + str(e["op"])), self.expr(e["operand"]))

    def e_BoolOp(self, e, ctx):
        self.pos("BoolOp", e)
        values = []

        def flatten(node):
            if node.get("type") == "BoolOp" and node["op"] == e["op"] and not node.get("_paren") and node is not e:
                flatten(node["left"])
                values.append(node["right"])
            else:
                values.append(node)
        left = e["left"]
        if left.get("type") == "BoolOp" and left["op"] == e["op"] and not left.get("_paren"):
            flatten(left)
        else:
            values.append(left)
        values.append(e["right"])
        # positions of the flattened inner BoolOps are not CPython nodes
        return ("BoolOp", "And" if e["op"] == "and" else "Or", tuple([self.expr(v) for v in values]))

    def e_Compare(self, e, ctx):
        self.pos("Compare", e)
        chain = []
        node = e
        while node.get("type") == "Compare" and (node is e or not node.get("_paren")):
            chain.append((node["op"], node["right"]))
            node = node["left"]
        chain.reverse()
        left = self.expr(node)
        ops = tuple([COMPARE.get(op, "?" + op) for op, _ in chain])
        comparators = tuple([self.expr(right) for _, right in chain])
        return ("Compare", left, ops, comparators)

    def e_Attribute(self, e, ctx):
        self.pos("Attribute", e)
        return ("Attribute", self.expr(e["value"]), e["attr"], ctx)

    def e_Subscript(self, e, ctx):
        self.pos("Subscript", e)
        return ("Subscript", self.expr(e["value"]), self.expr(e["slice"]), ctx)

    def e_Slice(self, e, ctx):
        self.pos("Slice", e)
        return ("Slice", self.opt(e.get("lower")), self.opt(e.get("upper")), self.opt(e.get("step")))

    def e_Starred(self, e, ctx):
        self.pos("Starred", e)
        return ("Starred", self.expr(e["value"], ctx), ctx)

    def e_Tuple(self, e, ctx):
        self.pos("Tuple", e)
        return ("Tuple", tuple([self.expr(x, ctx) for x in e["elts"]]), ctx)

    def e_List(self, e, ctx):
        self.pos("List", e)
        return ("List", tuple([self.expr(x, ctx) for x in e["elts"]]), ctx)

    def e_Set(self, e, ctx):
        self.pos("Set", e)
        return ("Set", tuple([self.expr(x) for x in e["elts"]]))

    def e_Dict(self, e, ctx):
        self.pos("Dict", e)
        keys = []
        values = []
        for key, value in zip(e["keys"], e["values"]):
            keys.append(key)
            values.append(value)
        # CPython's pre-order: all keys, then all values
        return ("Dict", tuple([self.opt(k) for k in keys]), tuple([self.expr(v) for v in values]))

    def comprehension_parts(self, e):
        gens = []
        for gen in e["generators"]:
            gens.append(gen)
        return gens

    def generators(self, gens):
        out = []
        for gen in gens:
            if "is_async" not in gen:
                is_async = self.miss("comprehension.is_async")
            else:
                is_async = 1 if gen["is_async"] else 0
            out.append(("comprehension", self.expr(gen["target"], "Store"), self.expr(gen["iter"]),
                        tuple([self.expr(c) for c in gen["ifs"]]), is_async))
        return tuple(out)

    def e_ListComp(self, e, ctx):
        self.pos("ListComp", e)
        return ("ListComp", self.expr(e["elt"]), self.generators(e["generators"]))

    def e_SetComp(self, e, ctx):
        self.pos("SetComp", e)
        return ("SetComp", self.expr(e["elt"]), self.generators(e["generators"]))

    def e_GeneratorExp(self, e, ctx):
        self.pos("GeneratorExp", e)
        return ("GeneratorExp", self.expr(e["elt"]), self.generators(e["generators"]))

    def e_DictComp(self, e, ctx):
        self.pos("DictComp", e)
        return ("DictComp", self.expr(e["key"]), self.expr(e["value"]), self.generators(e["generators"]))

    def e_Call(self, e, ctx):
        self.pos("Call", e)
        func = self.expr(e["func"])
        args, keywords = self.call_args(e["args"])
        return ("Call", func, args, keywords)

    def e_keyword(self, e, ctx):
        return f"<keyword outside a call>"

    def e_Lambda(self, e, ctx):
        self.pos("Lambda", e)
        return ("Lambda", self.arguments(e.get("params") or [], annotations=False), self.expr(e["body"]))

    def e_IfExp(self, e, ctx):
        self.pos("IfExp", e)
        return ("IfExp", self.expr(e["test"]), self.expr(e["body"]), self.expr(e["orelse"]))

    def e_NamedExpr(self, e, ctx):
        self.pos("NamedExpr", e)
        return ("NamedExpr", self.expr(e["target"], "Store"), self.expr(e["value"]))

    def e_Await(self, e, ctx):
        self.pos("Await", e)
        return ("Await", self.expr(e["value"]))

    def e_Yield(self, e, ctx):
        self.pos("Yield", e)
        return ("Yield", self.opt(e.get("value")))

    def e_YieldFrom(self, e, ctx):
        self.pos("YieldFrom", e)
        return ("YieldFrom", self.expr(e["value"]))

    # -- patterns ------------------------------------------------------------------------------------
    def pattern(self, p):
        kind = p.get("type")
        if kind == "Name":
            self.pos("MatchAs", p)
            return ("MatchAs", None, None if p["id"] == "_" else p["id"])
        if kind == "MatchAs":
            self.pos("MatchAs", p)
            return ("MatchAs", self.pattern(p["pattern"]), p["name"])
        if kind == "BinOp" and p["op"] == "|":
            self.pos("MatchOr", p)
            alternatives = []

            def flatten(node):
                if node.get("type") == "BinOp" and node["op"] == "|" and (node is p or not node.get("_paren")):
                    flatten(node["left"])
                    flatten(node["right"]) if node["right"].get("type") == "BinOp" and \
                        node["right"]["op"] == "|" and not node["right"].get("_paren") else \
                        alternatives.append(node["right"])
                else:
                    alternatives.append(node)
            flatten(p)
            return ("MatchOr", tuple([self.pattern(a) for a in alternatives]))
        if kind in ("List", "Tuple"):
            self.pos("MatchSequence", p)
            items = []
            for elt in p["elts"]:
                if elt.get("type") == "Starred":
                    self.pos("MatchStar", elt)
                    name = elt["value"]["id"]
                    items.append(("MatchStar", None if name == "_" else name))
                else:
                    items.append(self.pattern(elt))
            return ("MatchSequence", tuple(items))
        if kind == "Dict":
            self.pos("MatchMapping", p)
            keys, patterns, rest = [], [], None
            for key, value in zip(p["keys"], p["values"]):
                if key is None:
                    rest = value["id"]
                    continue
                keys.append(key)
                patterns.append(value)
            return ("MatchMapping", tuple([self.expr(k) for k in keys]), tuple([self.pattern(v) for v in patterns]), rest)
        if kind == "Call":
            self.pos("MatchClass", p)
            cls = self.expr(p["func"])
            positional = [a for a in p["args"] if a.get("type") != "keyword"]
            keywords = [a for a in p["args"] if a.get("type") == "keyword"]
            return ("MatchClass", cls, tuple([self.pattern(a) for a in positional]), tuple([k["arg"] for k in keywords]),
                    tuple([self.pattern(k["value"]) for k in keywords]))
        if kind == "Constant" and p["value"] in (None, True, False):
            self.pos("MatchSingleton", p)
            return ("MatchSingleton", p["value"])
        self.pos("MatchValue", p)
        return ("MatchValue", self.expr(p))


CTX_TYPES = frozenset(("Name", "Attribute", "Subscript", "Starred", "List", "Tuple"))


def _number_from_ast(n):
    """The value the AST's ``n`` stands for (JSON-safe: big ints and non-finite floats are strings)."""
    if isinstance(n, dict):
        imag = n["imag"]
        return complex(float(n.get("real", 0.0)), float(imag))
    if isinstance(n, str):
        return float(n) if any(c in n.lower() for c in ".ein") else int(n)
    return n


def _number(raw):
    text = raw.replace("_", "")
    low = text.lower()
    if low.endswith("j"):
        return complex(0, float(text[:-1]))
    if low.startswith(("0x", "0o", "0b")):
        return int(text, 0)
    if any(c in low for c in ".e"):
        return float(text)
    return int(text)


# =============================================================================================
# comparing
# =============================================================================================
def first_difference(a, b, path=()):
    """(path, a-subtree, b-subtree) of the first difference, or None."""
    if a == b:
        return None
    if isinstance(a, tuple) and isinstance(b, tuple):
        if a and b and isinstance(a[0], str) and a[0] != b[0] and not a[0].startswith("<"):
            return path, a, b
        for index, (x, y) in enumerate(zip(a, b)):
            found = first_difference(x, y, path + (index,))
            if found is not None:
                return found
        return path, a, b
    return path, a, b


def _node_at(tree, path):
    node = tree
    owner = None
    for index in path:
        if isinstance(node, tuple) and node and isinstance(node[0], str):
            owner = node
        node = node[index]
    return owner


def same_tree(a, b):
    """``a == b`` for nested tuples without recursion (the C comparison has a fixed depth limit)."""
    stack = [(a, b)]
    while stack:
        x, y = stack.pop()
        if isinstance(x, tuple) and isinstance(y, tuple):
            if len(x) != len(y):
                return False
            stack.extend(zip(x, y))
        elif isinstance(x, tuple) or isinstance(y, tuple):
            return False
        elif x != y:
            return False
    return True


def classify(cp, own):
    """A label for the first difference: the CPython node type holding it and the field."""
    path, a, b = first_difference(cp, own)
    owner = _node_at(cp, path)
    name = owner[0] if isinstance(owner, tuple) and owner else "?"
    detail = ""
    if isinstance(b, str) and b.startswith("<missing"):
        detail = " (情報の欠落)"
    elif isinstance(b, str) and b.startswith("<ErrorNode"):
        detail = " (ErrorNode)"
    return f"{name}{detail}", path, a, b


def short(value, limit=300):
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def check_one(job):
    from orionparser.graph.py_deep import call_deep     # trees as deep as CPython accepts
    return call_deep(_check_one, job)


def _check_one(job):
    warnings.simplefilter("ignore")
    path, root = job
    from orionparser.languages.python.parser import parse_detailed

    from orionparser.languages.python.source import decode_source

    result = {"file": path, "root": root}
    # both sides read the bytes (audit L6): CPython decodes them itself, the project with its own
    # PEP 263 reader (BOM, coding declaration) — not tokenize.open
    data = Path(path).read_bytes()
    try:
        tree = ast.parse(data, filename=path)
    except (SyntaxError, ValueError) as error:
        result["excluded"] = f"CPython が拒否: {getattr(error, 'msg', error)} ({getattr(error, 'lineno', '?')})"
        return result
    text, _, decode_error = decode_source(data)
    if decode_error:
        result["failure"] = (1, 0, f"decode: {decode_error}", 1)
        return result
    started = time.time()
    outcome = parse_detailed(text)
    result["seconds"] = round(time.time() - started, 3)
    own_text = outcome.text
    if outcome.tree is None or outcome.errors:
        line, col, message = (outcome.errors or [(0, 0, "no tree")])[0]
        result["failure"] = (line, col, message, len(outcome.errors))
        return result
    # the AST must survive `parse --json`: json.dumps without default=, and json.loads back to the same text
    try:
        from orionparser.graph.py_deep import dumps_deep, loads_deep
        dumped = dumps_deep(outcome.tree, indent=2)            # as `parse --json` writes it
        result["json"] = dumps_deep(loads_deep(dumped), indent=2) == dumped
    except (TypeError, ValueError) as error:
        result["json"] = False
        result["json_error"] = f"{type(error).__name__}: {error}"[:160]
    lines_bytes = [line.encode("utf-8") for line in own_text.split("\n")]
    cp_positions = []
    cp = cpython_canonical(tree, cp_positions, lines_bytes)
    starts = [0]
    for index, char in enumerate(own_text):
        if char == "\n":
            starts.append(index + 1)
    own = Own(outcome.positions, starts)
    own.text = own_text
    own.extra = outcome.extra
    mine = own.module(outcome.tree)
    result["missing"] = dict(own.missing)
    equal = same_tree(cp, mine)
    if not equal:
        label, where, a, b = classify(cp, mine)
        result["diff"] = (label, short(a), short(b), _line_hint(cp, where))
    # positions: compared when the structures are equal (the pre-orders then line up)
    counts = Counter()
    if equal and len(cp_positions) == len(own.out_positions):
        for (kind, expected), (_, actual), own_line in zip(cp_positions, own.out_positions, own.out_lines):
            counts["nodes"] += 1
            # "_line" (the line the legacy analyses read) must be CPython's lineno too
            if own_line == "n/a":          # a literal part / a name the checker reads from the text: no dict
                counts["_line n/a"] += 1
            elif own_line == expected[0]:
                counts["_line"] += 1
            else:
                counts["miss_line:" + kind] += 1
                line_examples = result.setdefault("line_examples", {})
                line_examples.setdefault(kind, (expected[0], own_line))
            if actual is None or isinstance(actual, str):
                counts["no_position"] += 1
                counts["miss:(no position) " + kind] += 1
                if isinstance(actual, str):
                    counts["fstring_inner"] += 1
                continue
            if expected[0] == actual[0]:
                counts["line"] += 1
            if expected[:2] == actual[:2]:
                counts["start"] += 1
            if expected[2:] == actual[2:]:
                counts["end"] += 1
            if expected == actual:
                counts["exact"] += 1
            else:
                counts["miss:" + kind] += 1
                examples = result.setdefault("examples", {})
                if kind not in examples:
                    examples[kind] = (expected, actual)
    elif equal:
        counts["preorder_mismatch"] += 1
    result["positions"] = dict(counts)
    return result


def _line_hint(cp, path):
    return "/".join(str(p) for p in path[:6])


def main(argv=None):
    from check_py_graph import corpora, corpus_files

    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--corpus", action="append", choices=sorted(corpora()))
    cli.add_argument("--file", action="append")
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--show", type=int, default=3)
    cli.add_argument("--out", default=None, help="also write the full report to this directory")
    args = cli.parse_args(argv)
    started = time.time()
    if args.file:
        plan = {"files": [(str(Path(f).resolve()), str(Path(f).resolve().parent)) for f in args.file]}
    else:
        plan = {name: corpus_files(name) for name in (args.corpus or ["repo", "fixtures", "parser_sample", "stdlib"])}
    jobs = [(name, job) for name, files in plan.items() for job in files]
    index = {job[0]: name for name, job in jobs}
    results = defaultdict(list)
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=100) as pool:
            for result in pool.imap_unordered(check_one, [job for _, job in jobs], chunksize=4):
                results[index[result["file"]]].append(result)
    else:
        for name, job in jobs:
            results[name].append(check_one(job))
    lines = []
    out = lines.append
    out(f"Python {sys.version.split()[0]}  oracle: ast.parse (canonical form like ast.dump, ctx included)")
    header = (f"{'corpus':<14} {'files':>6} {'same':>6} {'differ':>6} {'fail':>6} {'excluded':>8} "
              f"{'json ok':>8} {'json NG':>8}")
    out(header)
    out("-" * len(header))
    failed = False
    totals = Counter()
    for name in plan:
        rows = results[name]
        differ = [r for r in rows if "diff" in r]
        fail = [r for r in rows if "failure" in r]
        excluded = [r for r in rows if "excluded" in r]
        same = len(rows) - len(differ) - len(fail) - len(excluded)
        json_ok = sum(1 for r in rows if r.get("json") is True)
        json_ng = [r for r in rows if r.get("json") is False]
        out(f"{name:<14} {len(rows):>6} {same:>6} {len(differ):>6} {len(fail):>6} {len(excluded):>8} {json_ok:>8} "
            f"{len(json_ng):>8}")
        for r in json_ng[:args.show]:
            out(f"         JSON NG {r['file']}: {r.get('json_error', 'round trip changed the text')}")
        position_misses = sum(v for r in rows for k, v in r.get("positions", {}).items()
                              if k.startswith(("miss:", "miss_line:")) or k in ("no_position", "preorder_mismatch"))
        failed = failed or bool(differ) or bool(fail) or bool(json_ng) or bool(position_misses)
        for r in rows:
            totals.update({k: v for k, v in r.get("positions", {}).items() if not k.startswith(("miss:", "miss_line:"))})
    for name in plan:
        rows = results[name]
        root_of = {r["file"]: r["root"] for r in rows}

        def rel(path):
            try:
                return os.path.relpath(path, root_of[path]).replace("\\", "/")
            except ValueError:
                return path
        differ = [r for r in rows if "diff" in r]
        if differ:
            out(f"\n[{name}] structural differences (first per file), by CPython node: {len(differ)} files")
            for label, count in Counter(r["diff"][0] for r in differ).most_common():
                out(f"  {count:>5}  {label}")
                for r in sorted((r for r in differ if r["diff"][0] == label), key=lambda r: r["file"])[:args.show]:
                    out(f"         {rel(r['file'])} (path {r['diff'][3]})\n           CPython: {r['diff'][1]}\n"
                        f"           自作:    {r['diff'][2]}")
        fail = [r for r in rows if "failure" in r]
        if fail:
            out(f"\n[{name}] parse failures: {len(fail)} files")
            for r in sorted(fail, key=lambda r: r["file"]):
                line, col, message, count = r["failure"]
                out(f"         {rel(r['file'])}:{line}:{col}: {message} ({count} errors)")
        missing = Counter()
        for r in rows:
            missing.update(r.get("missing", {}))
        if missing:
            out(f"\n[{name}] information the project's AST lacks: {dict(missing)}")
        excluded = [r for r in rows if "excluded" in r]
        if excluded:
            out(f"\n[{name}] out of scope: {len(excluded)} files")
            for r in excluded:
                out(f"         {rel(r['file'])}: {r['excluded']}")
        line_misses = Counter()
        for r in rows:
            line_misses.update({k[10:]: v for k, v in r.get("positions", {}).items() if k.startswith("miss_line:")})
        if line_misses:
            out(f"\n[{name}] _line differences (CPython lineno vs the AST's _line) by node type: "
                f"{dict(line_misses.most_common(25))}")
            shown = Counter()
            for r in sorted(rows, key=lambda r: r["file"]):
                for kind, (expected, actual) in r.get("line_examples", {}).items():
                    if shown[kind] < args.show:
                        shown[kind] += 1
                        out(f"         {kind}: {rel(r['file'])} CPython {expected} _line {actual}")
        misses = Counter()
        for r in rows:
            misses.update({k[5:]: v for k, v in r.get("positions", {}).items() if k.startswith("miss:")})
        if misses:
            out(f"\n[{name}] position differences by node type: {dict(misses.most_common(25))}")
            shown = Counter()
            for r in sorted(rows, key=lambda r: r["file"]):
                for kind, (expected, actual) in r.get("examples", {}).items():
                    if shown[kind] < args.show:
                        shown[kind] += 1
                        out(f"         {kind}: {rel(r['file'])} CPython {expected} 自作 {actual}")
        seconds = sum(r.get("seconds", 0) for r in rows)
        out(f"[{name}] parse time (sum over files, this process): {seconds:.1f}s")
    nodes = totals.get("nodes", 0) or 1
    out(f"\npositions (files whose structure matches): nodes {totals.get('nodes', 0)}, "
        f"line {totals.get('line', 0)} ({100 * totals.get('line', 0) / nodes:.3f}%), "
        f"start line+col {totals.get('start', 0)} ({100 * totals.get('start', 0) / nodes:.3f}%), "
        f"end {totals.get('end', 0)} ({100 * totals.get('end', 0) / nodes:.3f}%), "
        f"all four {totals.get('exact', 0)} ({100 * totals.get('exact', 0) / nodes:.3f}%), "
        f"_line {totals.get('_line', 0)} of {nodes - totals.get('_line n/a', 0)} nodes with a _line "
        f"({100 * totals.get('_line', 0) / max(1, nodes - totals.get('_line n/a', 0)):.3f}%), "
        f"without a position {totals.get('no_position', 0)} (inside f-strings {totals.get('fstring_inner', 0)})")
    out(f"\nelapsed {time.time() - started:.1f}s  jobs {args.jobs}  exit {1 if failed else 0}")
    text = "\n".join(lines)
    print(text)
    if args.out:
        Path(args.out).mkdir(parents=True, exist_ok=True)
        (Path(args.out) / "check_py_ast.txt").write_text(text, encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
