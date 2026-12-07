"""The project's tree as CPython's AST (python-property-graph-spec.md §16.4).

``convert(outcome)`` turns the dicts of ``parser.parse_detailed`` into the node classes of
``syntax_errors.runtime`` — the shapes of CPython 3.13's ``Parser/Python.asdl``, with CPython's
positions (``lineno`` / ``col_offset`` as UTF-8 byte offsets / ``end_lineno`` / ``end_col_offset``).
``compile_stage`` runs CPython's later stages (future, ast_opt, symtable, compiler checks) on it.  The
mapping is the one ``tools/conformance/check_py_ast.py`` verifies against ``ast.parse`` for every file
of the corpora (structure and positions equal).
"""
from __future__ import annotations

import bisect

from orionparser.languages.python.syntax_errors import runtime as R

BINOPS = {"+": "Add", "-": "Sub", "*": "Mult", "@": "MatMult", "/": "Div", "%": "Mod", "**": "Pow",
          "<<": "LShift", ">>": "RShift", "|": "BitOr", "^": "BitXor", "&": "BitAnd", "//": "FloorDiv"}
UNARY = {"-": "USub", "+": "UAdd", "~": "Invert", "not": "Not"}
COMPARE = {"==": "Eq", "!=": "NotEq", "<": "Lt", "<=": "LtE", ">": "Gt", ">=": "GtE", "is": "Is",
           "is not": "IsNot", "in": "In", "not in": "NotIn"}


def _number(n):
    if isinstance(n, dict):
        return complex(float(n.get("real", 0.0)), float(n["imag"]))
    if isinstance(n, str):
        return float(n) if any(c in n.lower() for c in ".ein") else int(n)
    return n


class _Converter:
    def __init__(self, outcome):
        self.positions = outcome.positions
        self.extra = outcome.extra
        self.depth = 0
        self.max_depth = 0            # nesting of statements and expressions (see verdict.DEEP)
        text = outcome.text
        self.text = text
        self.starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self.starts.append(index + 1)

    # -- positions ------------------------------------------------------------------------
    def lc(self, offset):
        line = bisect.bisect_right(self.starts, offset)
        start = self.starts[line - 1]
        chunk = self.text[start:offset]
        return line, len(chunk.encode("utf-8", "surrogatepass")) if not chunk.isascii() else len(chunk)

    def span(self, src):
        span = self.positions.get(id(src)) if isinstance(src, (dict, list)) else None
        if span is None:
            return (None, None, None, None)
        line, col = self.lc(span[0])
        end_line, end_col = self.lc(span[1])
        return (line, col, end_line, end_col)

    def extra_span(self, key):
        span = self.extra.get(key)
        if span is None:
            return (None, None, None, None)
        line, col = self.lc(span[0])
        end_line, end_col = self.lc(span[1])
        return (line, col, end_line, end_col)

    # -- statements --------------------------------------------------------------------------
    def module(self, tree):
        return R._PyAST_Module(self.body(tree.get("body") or []), None)

    def body(self, stmts):
        return [self.stmt(s) for s in stmts]

    def stmt(self, s):
        self.depth += 1
        if self.depth > self.max_depth:
            self.max_depth = self.depth
        try:
            return self._stmt(s)
        finally:
            self.depth -= 1

    def _stmt(self, s):
        kind = s.get("type")
        if kind in ("Yield", "YieldFrom"):
            return R._PyAST_Expr(self.expr(s), *self.span(s))
        return getattr(self, "s_" + kind)(s)

    def s_ErrorNode(self, s):
        return R._PyAST_Pass(*self.span(s))

    def s_Expr(self, s):
        return R._PyAST_Expr(self.expr(s["value"]), *self.span(s))

    def s_Assign(self, s):
        targets = []
        node = s
        while isinstance(node, dict) and node.get("type") == "Assign":
            targets.append(node["target"])
            node = node["value"]
        return R._PyAST_Assign([self.expr(t, "Store") for t in targets], self.expr(node), None, *self.span(s))

    def s_AugAssign(self, s):
        op = s["op"][:-1]
        return R._PyAST_AugAssign(self.expr(s["target"], "Store"), BINOPS.get(op), self.expr(s["value"]),
                                  *self.span(s))

    def s_AnnAssign(self, s):
        return R._PyAST_AnnAssign(self.expr(s["target"], "Store"), self.expr(s["annotation"]),
                                  self.opt(s.get("value")), s.get("simple", 0), *self.span(s))

    def s_Return(self, s):
        return R._PyAST_Return(self.opt(s.get("value")), *self.span(s))

    def s_Raise(self, s):
        return R._PyAST_Raise(self.opt(s.get("exc")), self.opt(s.get("cause")), *self.span(s))

    def s_Pass(self, s):
        return R._PyAST_Pass(*self.span(s))

    def s_Break(self, s):
        return R._PyAST_Break(*self.span(s))

    def s_Continue(self, s):
        return R._PyAST_Continue(*self.span(s))

    def s_Delete(self, s):
        target = s["target"]
        if isinstance(target, dict) and target.get("type") == "Tuple" and not target.get("_paren"):
            targets = target["elts"]
        else:
            targets = [target]
        return R._PyAST_Delete([self.expr(t, "Del") for t in targets], *self.span(s))

    def s_Assert(self, s):
        return R._PyAST_Assert(self.expr(s["test"]), self.opt(s.get("msg")), *self.span(s))

    def s_Global(self, s):
        return R._PyAST_Global(list(s["names"]), *self.span(s))

    def s_Nonlocal(self, s):
        return R._PyAST_Nonlocal(list(s["names"]), *self.span(s))

    def s_Import(self, s):
        return R._PyAST_Import([self.alias(a) for a in s["names"]], *self.span(s))

    def s_ImportFrom(self, s):
        raw = s.get("module") or ""
        level = len(raw) - len(raw.lstrip("."))
        module = raw[level:] or None
        return R._PyAST_ImportFrom(module, [self.alias(a) for a in s["names"]], level, *self.span(s))

    def alias(self, a):
        return R._PyAST_alias(a["name"], a.get("alias"), *self.span(a))

    def s_TypeAlias(self, s):
        name = self.expr(s["name_node"], "Store")
        return R._PyAST_TypeAlias(name, self.type_params(s.get("type_params")), self.expr(s["value"]),
                                  *self.span(s))

    def type_params(self, params):
        out = []
        for p in params or []:
            if p["type"] == "TypeVar":
                out.append(R._PyAST_TypeVar(p["name"], self.opt(p.get("bound")), self.opt(p.get("default")),
                                            *self.span(p)))
            elif p["type"] == "TypeVarTuple":
                out.append(R._PyAST_TypeVarTuple(p["name"], self.opt(p.get("default")), *self.span(p)))
            else:
                out.append(R._PyAST_ParamSpec(p["name"], self.opt(p.get("default")), *self.span(p)))
        return out

    def s_If(self, s):
        return R._PyAST_If(self.expr(s["test"]), self.body(s["body"]), self.body(s.get("orelse") or []),
                           *self.span(s))

    def s_While(self, s):
        return R._PyAST_While(self.expr(s["test"]), self.body(s["body"]), self.body(s.get("orelse") or []),
                              *self.span(s))

    def s_For(self, s, ctor=None):
        ctor = ctor or R._PyAST_For
        return ctor(self.expr(s["target"], "Store"), self.expr(s["iter"]), self.body(s["body"]),
                    self.body(s.get("orelse") or []), None, *self.span(s))

    def s_AsyncFor(self, s):
        return self.s_For(s, R._PyAST_AsyncFor)

    def s_Try(self, s):
        star = any(h.get("star") for h in s.get("handlers") or [])
        ctor = R._PyAST_TryStar if star else R._PyAST_Try
        return ctor(self.body(s["body"]), [self.handler(h) for h in s.get("handlers") or []],
                    self.body(s.get("orelse") or []), self.body(s.get("finalbody") or []), *self.span(s))

    def handler(self, h):
        return R._PyAST_ExceptHandler(self.opt(h.get("exc_type")), h.get("name"), self.body(h["body"]), *self.span(h))

    def s_With(self, s, ctor=None):
        ctor = ctor or R._PyAST_With
        items = [R._PyAST_withitem(self.expr(i["context"]),
                                   self.expr(i["alias"], "Store") if i.get("alias") is not None else None)
                 for i in s["items"]]
        return ctor(items, self.body(s["body"]), None, *self.span(s))

    def s_AsyncWith(self, s):
        return self.s_With(s, R._PyAST_AsyncWith)

    def s_FunctionDef(self, s, ctor=None):
        ctor = ctor or R._PyAST_FunctionDef
        args = self.arguments(s.get("params") or [])
        return ctor(s["name"], args, self.body(s["body"]), [self.expr(d) for d in s.get("decorators") or []],
                    self.opt(s.get("returns")), None, self.type_params(s.get("type_params")), *self.span(s))

    def s_AsyncFunctionDef(self, s):
        return self.s_FunctionDef(s, R._PyAST_AsyncFunctionDef)

    def s_ClassDef(self, s):
        bases, keywords = self.call_args(s.get("bases") or [])
        return R._PyAST_ClassDef(s["name"], bases, keywords, self.body(s["body"]),
                                 [self.expr(d) for d in s.get("decorators") or []],
                                 self.type_params(s.get("type_params")), *self.span(s))

    def s_Match(self, s):
        cases = [R._PyAST_match_case(self.pattern(c["pattern"]), self.opt(c.get("guard")), self.body(c["body"]))
                 for c in s["cases"]]
        return R._PyAST_Match(self.expr(s["subject"]), cases, *self.span(s))

    # -- arguments -----------------------------------------------------------------------------
    def arguments(self, params):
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
        return R._PyAST_arguments(
            [self.arg(n, p) for n, p in posonly], [self.arg(n, p) for n, p in args],
            self.arg(*vararg) if vararg else None, [self.arg(n, p) for n, p in kwonly],
            [self.opt(p.get("default")) for _, p in kwonly], self.arg(*kwarg) if kwarg else None,
            [self.expr(p["default"]) for _, p in posonly + args if p.get("default") is not None])

    def arg(self, name, param):
        annotation = param.get("annotation")
        return R._PyAST_arg(name, self.expr(annotation) if annotation is not None else None, None, *self.span(param))

    def call_args(self, items):
        positional = [i for i in items if not (isinstance(i, dict) and i.get("type") in ("keyword", "DictUnpack"))]
        named = [i for i in items if isinstance(i, dict) and i.get("type") in ("keyword", "DictUnpack")]
        args = [self.expr(a) for a in positional]
        keywords = [R._PyAST_keyword(item["arg"] if item["type"] == "keyword" else None, self.expr(item["value"]),
                                     *self.span(item)) for item in named]
        return args, keywords

    # -- expressions -----------------------------------------------------------------------------
    def opt(self, e, ctx="Load"):
        return None if e is None else self.expr(e, ctx)

    def expr(self, e, ctx="Load"):
        kind = e.get("type")
        if kind in ("Name", "Attribute", "Subscript", "Starred", "List", "Tuple"):
            ctx = e.get("ctx") or ctx
        self.depth += 1
        if self.depth > self.max_depth:
            self.max_depth = self.depth
        try:
            return getattr(self, "e_" + kind)(e, ctx)
        finally:
            self.depth -= 1

    def e_Name(self, e, ctx):
        return R._PyAST_Name(e["id"], ctx, *self.span(e))

    def e_Num(self, e, ctx):
        if "n" in e:
            value = _number(e["n"])
        else:
            value = R.parsenumber(e["value"])        # a literal the tree keeps as text only (a huge one)
        return R._PyAST_Constant(value, None, *self.span(e))

    def e_Constant(self, e, ctx):
        value = e["value"]
        return R._PyAST_Constant(Ellipsis if value == "..." else value, None, *self.span(e))

    def e_Str(self, e, ctx):
        if "parts" in e:
            return R._PyAST_JoinedStr([self.fpart(part, e, "parts", k) for k, part in enumerate(e["parts"])],
                                      *self.span(e))
        value = e["s"]
        if e.get("bytes"):
            value = value.encode("latin-1")
        return R._PyAST_Constant(value, e.get("kind"), *self.span(e))

    def fpart(self, part, owner, field, index):
        if isinstance(part, str):
            return R._PyAST_Constant(part, None, *self.extra_span((id(owner), field, index)))
        conversion = {None: -1, "s": 115, "r": 114, "a": 97}.get(part.get("conversion"), -1)
        spec = part.get("format_spec")
        value = self.expr(part["value"])
        spec_node = None
        if spec is not None:
            spec_node = R._PyAST_JoinedStr([self.fpart(p, part, "format_spec", k) for k, p in enumerate(spec)],
                                           *self.extra_span((id(part), "format_spec")))
        return R._PyAST_FormattedValue(value, conversion, spec_node, *self.span(part))

    def e_BinOp(self, e, ctx):
        return R._PyAST_BinOp(self.expr(e["left"]), BINOPS.get(e["op"]), self.expr(e["right"]), *self.span(e))

    def e_UnaryOp(self, e, ctx):
        return R._PyAST_UnaryOp(UNARY.get(e["op"]), self.expr(e["operand"]), *self.span(e))

    def e_BoolOp(self, e, ctx):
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
        return R._PyAST_BoolOp("And" if e["op"] == "and" else "Or", [self.expr(v) for v in values], *self.span(e))

    def e_Compare(self, e, ctx):
        chain = []
        node = e
        while node.get("type") == "Compare" and (node is e or not node.get("_paren")):
            chain.append((node["op"], node["right"]))
            node = node["left"]
        chain.reverse()
        return R._PyAST_Compare(self.expr(node), [COMPARE.get(op) for op, _ in chain],
                                [self.expr(right) for _, right in chain], *self.span(e))

    def e_Attribute(self, e, ctx):
        return R._PyAST_Attribute(self.expr(e["value"]), e["attr"], ctx, *self.span(e))

    def e_Subscript(self, e, ctx):
        return R._PyAST_Subscript(self.expr(e["value"]), self.expr(e["slice"]), ctx, *self.span(e))

    def e_Slice(self, e, ctx):
        return R._PyAST_Slice(self.opt(e.get("lower")), self.opt(e.get("upper")), self.opt(e.get("step")),
                              *self.span(e))

    def e_Starred(self, e, ctx):
        return R._PyAST_Starred(self.expr(e["value"], ctx), ctx, *self.span(e))

    def e_Tuple(self, e, ctx):
        return R._PyAST_Tuple([self.expr(x, ctx) for x in e["elts"]], ctx, *self.span(e))

    def e_List(self, e, ctx):
        return R._PyAST_List([self.expr(x, ctx) for x in e["elts"]], ctx, *self.span(e))

    def e_Set(self, e, ctx):
        return R._PyAST_Set([self.expr(x) for x in e["elts"]], *self.span(e))

    def e_Dict(self, e, ctx):
        return R._PyAST_Dict([self.opt(k) for k in e["keys"]], [self.expr(v) for v in e["values"]], *self.span(e))

    def generators(self, gens):
        return [R._PyAST_comprehension(self.expr(g["target"], "Store"), self.expr(g["iter"]),
                                       [self.expr(c) for c in g["ifs"]], 1 if g.get("is_async") else 0)
                for g in gens]

    def e_ListComp(self, e, ctx):
        return R._PyAST_ListComp(self.expr(e["elt"]), self.generators(e["generators"]), *self.span(e))

    def e_SetComp(self, e, ctx):
        return R._PyAST_SetComp(self.expr(e["elt"]), self.generators(e["generators"]), *self.span(e))

    def e_GeneratorExp(self, e, ctx):
        return R._PyAST_GeneratorExp(self.expr(e["elt"]), self.generators(e["generators"]), *self.span(e))

    def e_DictComp(self, e, ctx):
        return R._PyAST_DictComp(self.expr(e["key"]), self.expr(e["value"]), self.generators(e["generators"]),
                                 *self.span(e))

    def e_Call(self, e, ctx):
        args, keywords = self.call_args(e["args"])
        return R._PyAST_Call(self.expr(e["func"]), args, keywords, *self.span(e))

    def e_Lambda(self, e, ctx):
        return R._PyAST_Lambda(self.arguments(e.get("params") or []), self.expr(e["body"]), *self.span(e))

    def e_IfExp(self, e, ctx):
        return R._PyAST_IfExp(self.expr(e["test"]), self.expr(e["body"]), self.expr(e["orelse"]), *self.span(e))

    def e_NamedExpr(self, e, ctx):
        return R._PyAST_NamedExpr(self.expr(e["target"], "Store"), self.expr(e["value"]), *self.span(e))

    def e_Await(self, e, ctx):
        return R._PyAST_Await(self.expr(e["value"]), *self.span(e))

    def e_Yield(self, e, ctx):
        return R._PyAST_Yield(self.opt(e.get("value")), *self.span(e))

    def e_YieldFrom(self, e, ctx):
        return R._PyAST_YieldFrom(self.expr(e["value"]), *self.span(e))

    # -- patterns ------------------------------------------------------------------------------------
    def pattern(self, p):
        kind = p.get("type")
        sp = self.span(p)
        if kind == "Name":
            return R._PyAST_MatchAs(None, None if p["id"] == "_" else p["id"], *sp)
        if kind == "MatchAs":
            return R._PyAST_MatchAs(self.pattern(p["pattern"]), p["name"], *sp)
        if kind == "BinOp" and p["op"] == "|":
            alternatives = []

            def flatten(node):
                if node.get("type") == "BinOp" and node["op"] == "|" and (node is p or not node.get("_paren")):
                    flatten(node["left"])
                    if node["right"].get("type") == "BinOp" and node["right"]["op"] == "|" and \
                            not node["right"].get("_paren"):
                        flatten(node["right"])
                    else:
                        alternatives.append(node["right"])
                else:
                    alternatives.append(node)
            flatten(p)
            return R._PyAST_MatchOr([self.pattern(a) for a in alternatives], *sp)
        if kind in ("List", "Tuple"):
            items = []
            for elt in p["elts"]:
                if elt.get("type") == "Starred":
                    name = elt["value"]["id"]
                    items.append(R._PyAST_MatchStar(None if name == "_" else name, *self.span(elt)))
                else:
                    items.append(self.pattern(elt))
            return R._PyAST_MatchSequence(items, *sp)
        if kind == "Dict":
            keys, patterns, rest = [], [], None
            for key, value in zip(p["keys"], p["values"]):
                if key is None:
                    rest = value["id"]
                    continue
                keys.append(self.expr(key))
                patterns.append(self.pattern(value))
            return R._PyAST_MatchMapping(keys, patterns, rest, *sp)
        if kind == "Call":
            positional = [a for a in p["args"] if a.get("type") != "keyword"]
            keywords = [a for a in p["args"] if a.get("type") == "keyword"]
            return R._PyAST_MatchClass(self.expr(p["func"]), [self.pattern(a) for a in positional],
                                       [k["arg"] for k in keywords], [self.pattern(k["value"]) for k in keywords], *sp)
        if kind == "Constant" and p["value"] in (None, True, False) and type(p["value"]) is not int:
            return R._PyAST_MatchSingleton(p["value"], *sp)
        return R._PyAST_MatchValue(self.expr(p), *sp)


def convert(outcome, with_depth=False):
    """CPython-shaped Module of a parse outcome (None without a tree); with ``with_depth``, (module, the
    deepest nesting of statements and expressions)."""
    if outcome.tree is None:
        return (None, 0) if with_depth else None
    from orionparser.graph.py_deep import call_deep

    converter = _Converter(outcome)
    module = call_deep(converter.module, outcome.tree)
    return (module, converter.max_depth) if with_depth else module
