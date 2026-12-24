"""JavaScript AST (ESTree) → property graph, stages J2 and J3: the ``ast`` and ``ref`` layers.

``build_js_graph(source, path=…, goal=…)`` parses one file with the project's own parser and returns a
``networkx.MultiDiGraph`` (docs/specs/javascript-property-graph-spec.md §5, §6); ``build_js_file(path)`` reads a file
of the disk as Node does (§2.3).

1. ``_Builder.walk`` goes over the tree once, in source order, without recursion (an explicit stack: long operator
   chains nest deeper than Python's recursion limit).  It makes the nodes, the scopes and their declarations, and
   records every use of a name with the scope it stands in.
2. ``annex_b`` decides which functions declared in blocks also get a ``var`` binding (ES §B.3.2); that needs every
   declaration of the enclosing scopes.
3. ``resolve_uses`` looks every recorded use up in the scope chain and lays the ``ref`` edges.
4. ``modules`` makes the ``Import`` / ``Export`` nodes of CommonJS (§10.2), which need to know whether ``require``,
   ``module`` and ``exports`` are the ones Node passes in.

A node type this module does not know is walked generically (children in source order), so TypeScript can be added
by adding handlers; it is not silently treated as a binding construct.
"""
from __future__ import annotations

from bisect import bisect_right
from decimal import Decimal
import re

import networkx as nx

from . import js_model as J
from . import model as M
from .js_globals import builtin_of

TEXT_LIMIT = 120
_SPACE = re.compile(r"\s+")
_BREAK = re.compile("\r\n|[\n\r\u2028\u2029]")
_SKIP = frozenset(("type", "range", "loc", "tokens", "comments", "raw", "value", "regex", "bigint"))
_ANONYMOUS = frozenset(("FunctionExpression", "ArrowFunctionExpression", "ClassExpression"))
_LEXICAL = frozenset((J.D_LET, J.D_CONST, J.D_CLASS))
_PATTERNS = frozenset(("ArrayPattern", "ObjectPattern"))


class _Map:
    """UTF-16 offsets → (line, column in characters), both 1-based."""

    def __init__(self, source):
        self.source = source
        # UTF-16 offsets of the characters above U+FFFF (they take two units)
        self.astral = []
        if not source.isascii():
            seen = 0
            for index, char in enumerate(source):
                if char > "\uffff":
                    self.astral.append(index + seen)
                    seen += 1
        self.length16 = len(source) + len(self.astral)
        self.starts = [0] + [m.end() for m in _BREAK.finditer(source)]

    def index(self, offset16):
        """The index in the Python string of a UTF-16 offset."""
        return offset16 - bisect_right(self.astral, offset16 - 1) if self.astral else offset16

    def position(self, index):
        line = bisect_right(self.starts, index)
        return line, index - self.starts[line - 1] + 1


class Scope:
    __slots__ = ("kind", "node", "parent", "vars", "func", "eval_vars", "var_scope", "own_arguments", "label",
                 "params", "strict", "eval_writes")

    def __init__(self, kind, node, parent, func, label, strict):
        self.kind = kind            # global / module / commonjs / function / class or a Block.scope_kind
        self.node = node            # index of the graph node
        self.parent = parent
        self.vars = {}
        self.func = func            # the _Func whose code the scope is in
        self.eval_vars = False      # a sloppy direct eval can add ``var`` bindings here
        self.var_scope = self       # where ``var`` declared here goes
        self.own_arguments = False
        self.eval_writes = False    # a sloppy direct eval in it can write to its ``arguments``
        self.label = label          # spelling of the scope in the IDs of its Vars
        self.params = None          # the scope of the parameters, when this is a separate function body
        self.strict = strict


class _Func:
    """A function (or the file): what ``this``, ``arguments`` and the uses in it belong to."""
    __slots__ = ("node", "qual", "arrow", "outer", "scope")

    def __init__(self, node, qual, arrow, outer):
        self.node = node
        self.qual = qual            # "" for the file
        self.arrow = arrow
        self.outer = outer
        self.scope = None


class _Var:
    __slots__ = ("name", "kind", "scope", "node", "sites", "init_end", "attrs", "tdz", "captured",
                 "simple_catch", "written_by_eval")

    def __init__(self, name, kind, scope):
        self.name = name
        self.kind = kind
        self.scope = scope
        self.node = None
        self.sites = []             # (range, node the bind edge starts at, init, hoisted, attrs)
        self.init_end = 0           # UTF-16 offset from which straight-line code finds it initialized
        self.attrs = {}
        self.tdz = kind in J.TDZ_KINDS
        self.captured = False
        self.simple_catch = False
        self.written_by_eval = False


class _Ids(M.IdAllocator):
    """The same IDs; many of one name (``<arrow>#5000``) do not search from #2 every time."""

    def __init__(self):
        super().__init__()
        self.last = {}

    def scoped(self, path, name):
        base = f"{path}::{name}"
        if base not in self.used:
            self.used.add(base)
            return base
        number = self.last.get(base, 1) + 1         # (the numbers below are taken, and stay so)
        while f"{base}#{number}" in self.used:
            number += 1
        self.last[base] = number
        self.used.add(f"{base}#{number}")
        return f"{base}#{number}"


class _Target:
    """What the identifiers of a pattern are: declarations (``kind``) or names an expression writes, deletes or
    calls (``access``)."""
    __slots__ = ("access", "partial", "kind", "scope", "site", "init", "init_end", "attrs", "tdz", "simple")

    def __init__(self, access=None, partial=False, kind=None, scope=None, site=None, init=False, init_end=0,
                 attrs=None, tdz=None, simple=False):
        self.access = access
        self.partial = partial      # a part of a pattern
        self.kind = kind
        self.scope = scope
        self.site = site            # the node the bind edge starts at
        self.init = init
        self.init_end = init_end
        self.attrs = attrs or {}
        self.tdz = tdz              # None: as the kind says
        self.simple = simple        # the parameter of ``catch (e)``


_WRITTEN, _UPDATED, _DELETED, _CALLED = (_Target(a) for a in (J.A_WRITE, J.A_READWRITE, J.A_DEL, J.A_CALL))
_PART_WRITTEN = _Target(J.A_WRITE, partial=True)


class _Ctx:
    """Where the walk is: immutable once handed on, shared by the siblings of a node."""
    __slots__ = ("scope", "parent", "func", "privates", "qual", "strict", "this", "role", "conditional", "stmt",
                 "target", "doc", "depth")

    def __init__(self, scope, parent, func, privates, qual, strict, this, role="body", conditional=False, stmt=None,
                 target=None, doc=(), depth=0):
        self.scope = scope
        self.parent = parent        # index of the enclosing graph node (ast layer)
        self.func = func
        self.privates = privates    # innermost class scope whose private names are visible
        self.qual = qual            # qualname prefix of what is defined here ("" or "f.<locals>." …)
        self.strict = strict
        self.this = this            # the _Func that ``this`` belongs to
        self.role = role            # what the node is to ``parent``
        self.conditional = conditional      # may be skipped when its statement runs (§7.1)
        self.stmt = stmt            # range of the statement the node stands for
        self.target = target        # a _Target: the node is assigned to, declared, deleted or called
        self.doc = doc              # where else a JSDoc comment of the node can stand (offsets, nearest first)
        self.depth = depth          # of Blocks

    def but(self, **changes):
        out = _Ctx(self.scope, self.parent, self.func, self.privates, self.qual, self.strict, self.this, self.role,
                   self.conditional, self.stmt, self.target, self.doc, self.depth)
        for key, value in changes.items():
            setattr(out, key, value)
        return out

    def inside(self, parent, role, conditional=False, target=None, doc=()):
        """The context of a child of the node ``parent`` made here."""
        return _Ctx(self.scope, parent, self.func, self.privates, self.qual, self.strict, self.this, role,
                    self.conditional or conditional, None, target, doc, self.depth)


def _pattern_has_expression(pattern):
    """ContainsExpression (ES §15.1.2): a default value or a computed key anywhere in a parameter."""
    pending = [pattern]
    while pending:
        node = pending.pop()
        if node is None:
            continue
        kind = node["type"]
        if kind == "AssignmentPattern":
            return True
        if kind == "RestElement":
            pending.append(node["argument"])
        elif kind == "ArrayPattern":
            pending.extend(node["elements"])
        elif kind == "ObjectPattern":
            for prop in node["properties"]:
                if prop["type"] == "RestElement":
                    pending.append(prop["argument"])
                else:
                    if prop["computed"]:
                        return True
                    pending.append(prop["value"])
    return False


def _spelling(node):
    """A callee as written when it is a name or a path of properties from one (``a.b``, ``this.#p``, ``a?.b``)."""
    parts = []
    while True:
        kind = node["type"]
        if kind == "ChainExpression":
            node = node["expression"]
        elif kind == "MemberExpression" and not node["computed"]:
            prop = node["property"]
            parts.append(("?." if node["optional"] else ".") + ("#" if prop["type"] == "PrivateIdentifier" else "")
                         + prop["name"])
            node = node["object"]
        else:
            break
    base = {"ThisExpression": "this", "Super": "super"}.get(kind)
    if kind == "Identifier":
        base = node["name"]
    elif kind == "MetaProperty":
        base = f"{node['meta']['name']}.{node['property']['name']}"
    return J.EXPRESSION if base is None else base + "".join(reversed(parts))


def _doc_line(text):
    """The first line of a JSDoc comment's description ("" when it starts with a tag)."""
    for line in _BREAK.split(text[1:]):         # (text: without the comment marks; it starts with "*")
        line = line.strip()
        if line.startswith("*"):
            line = line[1:].strip()
        if line:
            return "" if line.startswith("@") else line
    return ""


def _use_strict(statements):
    for stmt in statements:
        directive = stmt.get("directive") if stmt["type"] == "ExpressionStatement" else None
        if directive is None:
            return False
        if directive == "use strict":
            return True
    return False


def _number_text(value):
    """Number::toString (ES §6.1.6.1.20) of a literal: 1e-7, 1e+21, 0.5, 100."""
    if value != value or value in (float("inf"), float("-inf")):
        return "NaN" if value != value else "Infinity"
    digits, exponent = f"{Decimal(repr(value)):e}".lower().split("e") if value else ("0", "0")
    digits = digits.replace(".", "").rstrip("0") or "0"
    k, n = len(digits), int(exponent) + 1
    if k <= n <= 21:
        return digits + "0" * (n - k)
    if 0 < n <= 21:
        return f"{digits[:n]}.{digits[n:]}"
    if -6 < n <= 0:
        return "0." + "0" * -n + digits
    text = digits[0] + ("." + digits[1:] if k > 1 else "")
    return f"{text}e{'+' if n > 0 else '-'}{abs(n - 1)}"


class _Builder:
    def __init__(self, source, path, goal, goal_reason, tree):
        self.source = source
        self.file = path
        self.goal = goal
        self.tree = tree
        self.map = _Map(source)
        self.nodes = []
        self.ids = []
        self.edges = []
        self.alloc = _Ids()
        self.path = M.id_path(path)
        self.stack = []
        self.child_count = {}
        self.uses = []              # (node, name, scope, access, position)
        self.private_uses = []      # (node, name, class scope, access, func)
        self.sites_dynamic = []     # initializing writes of ``var`` declarations: (parent, name, scope, range)
        self.scopes = []
        self.annexb = []            # (name, block scope, function's binding)
        self.evals = []             # (scope, strict)
        self.unresolved = {}
        self.goal_reason = goal_reason
        self.indirect_eval = False
        self.direct_evals = set()   # the Uses that are the callee of a direct eval
        self.global_evals = []      # (name, scope) of ``globalThis.eval`` …
        self._token_index = None
        self.short = set()          # id() of the members and calls a ``?.`` before them (or their own) can skip
        self.init_of = {}           # id() of a ``require(…)`` / ``import(…)`` → what the declaration makes of it
        self.requires = []          # (Call, tree node, scope) of ``require("…")``
        self.cjs_writes = []        # (Ope(Assign), tree node, scope) with a property on the left (CommonJS)
        self.cjs_defines = []       # (Call, tree node, scope) of ``Object.defineProperty(…)``
        self.aliased = set()        # starts of the identifiers ``exports`` that get ``module.exports``
        comments = [c for c in tree.get("comments") or () if c["type"] == "Block"]
        self.has_docs = any(c["value"].startswith("*") for c in comments)
        self.comment_ends = [c["range"][1] for c in tree.get("comments") or ()] if self.has_docs else []

    # -- nodes and edges -------------------------------------------------------------------------
    def add(self, kind, node_id, span, **attrs):
        start, end = span
        first = self.map.index(start)
        last = self.map.index(end)
        line, col = self.map.position(first)
        end_line, end_col = self.map.position(last - 1) if last > first else (line, col)
        piece = self.source[first:min(last, first + 4 * TEXT_LIMIT)]
        data = {"kind": kind, "file": self.file, "line": line, "col": col, "end_line": end_line, "end_col": end_col,
                "text": _SPACE.sub(" ", piece).strip()[:TEXT_LIMIT], "range": [start, end]}
        data.update(attrs)
        self.nodes.append(data)
        self.ids.append(node_id)
        return len(self.nodes) - 1

    def child(self, parent, node, role):
        index = self.child_count.get(parent, 0)
        self.child_count[parent] = index + 1
        self.edges.append((parent, node, {"layer": M.AST, "role": role, "index": index}))

    def attach(self, ctx, node, role=None):
        """The ast edge to a node made for the tree node ``ctx`` was handed on with."""
        self.child(ctx.parent, node, role or ctx.role)
        if ctx.stmt is not None:
            self.nodes[node]["stmt_range"] = list(ctx.stmt)

    def put(self, kind, item, ctx, **attrs):
        """A node for a tree node, below the one around it."""
        index = self.add(kind, self.numbered(ctx.func), item["range"], **attrs)
        self.attach(ctx, index)
        return index

    def ends(self, node, qual):
        """The entry and the exits of a function or the file (the cfg starts and ends there, §7)."""
        start, end = self.nodes[node]["range"]
        for kind, suffix, at, attrs in ((M.ENTRY, "entry", start, {}), (M.EXIT, "exit", end, {}),
                                        (M.EXIT, "raise", end, {"how": "raise"})):
            index = self.add(kind, self.alloc.scoped(self.path, f"{qual}#{suffix}"), (at, at), **attrs)
            self.child(node, index, J.R_ENTRY if kind == M.ENTRY else J.R_EXIT)

    def doc(self, start, others=()):
        """The first line of the JSDoc comment right before one of the offsets (§5: ``doc``)."""
        if not self.has_docs:
            return ""
        comments = self.tree["comments"]
        for offset in (start, *others):
            number = bisect_right(self.comment_ends, offset) - 1
            while number >= 0:
                comment = comments[number]
                gap = self.source[self.map.index(comment["range"][1]):self.map.index(offset)]
                if gap.strip("\ufeff \t\n\r\v\f\u2028\u2029"):
                    break
                text = comment["value"]
                if comment["type"] == "Block" and text.startswith("*") and not text.startswith("**"):
                    return _doc_line(text)
                offset = comment["range"][0]
                number -= 1
        return ""

    def ref(self, u, v, access, certainty=M.CERTAIN, **attrs):
        self.edges.append((u, v, {"layer": M.REF, "access": access, "certainty": certainty, **attrs}))

    def numbered(self, func):
        return self.alloc.numbered(self.path, func.qual or "<module>")

    def block(self, span, ctx, role=None, scope_kind=None, **attrs):
        """A Block node; with ``scope_kind`` also its Scope.  Returns the context of what is inside."""
        if scope_kind is not None:
            attrs["scope_kind"] = scope_kind
        node = self.add(M.BLOCK, self.numbered(ctx.func), span, depth=ctx.depth + 1, **attrs)
        self.attach(ctx, node, role)
        inner = ctx.inside(node, "body")
        inner.depth = ctx.depth + 1
        if scope_kind is not None:
            scope = Scope(scope_kind, node, ctx.scope, ctx.func, self.ids[node].split("::", 1)[1], ctx.strict)
            scope.var_scope = ctx.scope.var_scope
            self.scopes.append(scope)
            inner.scope = scope
        return inner

    # -- declarations ----------------------------------------------------------------------------
    def declare(self, scope, name, kind, span=None, site=None, init=False, hoisted=False, init_end=0, **attrs):
        """A binding of ``name`` in ``scope`` (merged with one that is there: ``var`` twice, a parameter and a
        ``var``) and, when ``span`` is given, the place that declares it."""
        var = scope.vars.get(name)
        if var is None:
            var = scope.vars[name] = _Var(name, kind, scope)
            var.init_end = init_end
            var.attrs.update(attrs)
        elif kind == J.D_PARAM:
            var.attrs.update(attrs)     # (function (a, a) {}): the last one has the value (ES §10.2.11 step 25)
        elif kind in (J.D_VAR, J.D_FUNCTION) and var.kind == J.D_PARAM:
            var.tdz = False         # the body's own: it starts with the parameter's value (V8 checks nothing either)
        elif kind == J.D_FUNCTION:
            if var.kind == J.D_VAR:
                var.kind = kind
        if span is not None:
            var.sites.append((span, site, init, hoisted))
        return var

    def bind(self, node, ctx):
        """An identifier that is declared (``ctx.target`` says how)."""
        target = ctx.target
        var = self.declare(target.scope, node["name"], target.kind, node["range"], target.site, init=target.init,
                           init_end=target.init_end, **target.attrs)
        if target.tdz is not None:
            var.tdz = target.tdz
        var.simple_catch = var.simple_catch or target.simple
        if target.init and target.kind == J.D_VAR:
            self.sites_dynamic.append((target.site, node["name"], ctx.scope, node["range"], ctx.func))

    def on_object_pattern(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_PATTERN, name=J.P_OBJECT)
        self.items(node["properties"], ctx.inside(index, "item", target=ctx.target))

    def on_array_pattern(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_PATTERN, name=J.P_ARRAY, **self.holes(node))
        self.items(node["elements"], ctx.inside(index, "item", target=ctx.target))

    def on_rest(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_PATTERN, name=J.P_REST)
        self.push(node["argument"], ctx.inside(index, "operand", target=ctx.target))

    def on_default(self, node, ctx, _):             # ``a = 1`` in a pattern: evaluated when the value is undefined
        index = self.put(M.OPE, node, ctx, type=J.OPE_PATTERN, name=J.P_DEFAULT)
        self.push(node["right"], ctx.inside(index, "rhs", True), self.target_name(node["left"], ctx))
        self.push(node["left"], ctx.inside(index, "lhs", target=ctx.target))

    @staticmethod
    def holes(node):
        holes = [i for i, element in enumerate(node["elements"]) if element is None]
        return {"holes": holes} if holes else {}

    def target_name(self, target, ctx):
        """The name NamedEvaluation gives an anonymous function assigned to ``target`` (ES §8.4.5), or None:
        only an identifier that is not in parentheses."""
        if target["type"] != "Identifier" or self.parenthesized(target):
            return None
        return target["name"]

    def parenthesized(self, node):
        tokens = self.tree.get("tokens") or ()
        if self._token_index is None:
            self._token_index = {t["range"][0]: i for i, t in enumerate(tokens)}
        i = self._token_index.get(node["range"][0])
        if i is None or i == 0 or i + 1 >= len(tokens):
            return False
        return tokens[i - 1]["value"] == "(" and tokens[i + 1]["value"] == ")"

    # -- uses ------------------------------------------------------------------------------------
    def use(self, node, ctx, access, **attrs):
        name = node["name"]
        attrs = {k: v for k, v in attrs.items() if v}
        if ctx.conditional:
            attrs["conditional"] = True
        index = self.add(M.USE, self.numbered(ctx.func), node["range"], name=name, access=access, **attrs)
        self.attach(ctx, index)
        self.uses.append((index, name, ctx.scope, access, node["range"][0], ctx.func))
        return index

    def private_use(self, node, ctx, access):
        name = "#" + node["name"]
        attrs = {"conditional": True} if ctx.conditional else {}
        index = self.add(M.USE, self.numbered(ctx.func), node["range"], name=name, access=access, private=True, **attrs)
        self.attach(ctx, index)
        self.private_uses.append((index, name, ctx.privates, access, ctx.func))

    # -- the walk --------------------------------------------------------------------------------
    def build(self):
        tree = self.tree
        strict = self.goal == J.MODULE or _use_strict(tree["body"])
        node = self.add(M.FILE, f"{self.path}::@file", (0, self.map.length16), path=self.file, module=self.path,
                        goal=self.goal, goal_reason=self.goal_reason, strict=strict)
        self.nodes[node]["text"] = self.path
        self.ends(node, "<module>")
        func = _Func(node, "", False, None)
        scope = Scope({J.SCRIPT: "global"}.get(self.goal, self.goal), node, None, func, "<module>", strict)
        func.scope = scope
        self.scopes.append(scope)
        if self.goal == J.COMMONJS:
            scope.own_arguments = True
            for index, name in enumerate(J.WRAPPER_NAMES):
                self.declare(scope, name, J.D_WRAPPER, param_index=index)
        ctx = _Ctx(scope, node, func, None, "", strict, func)
        self.statements(tree["body"], ctx)
        stack = self.stack
        handlers = self.handlers
        while stack:
            item, ctx, name = stack.pop()
            handler = handlers.get(item["type"])
            if handler is None:
                self.generic(item, ctx)
            else:
                handler(self, item, ctx, name)
        self.annex_b()
        self.mark_evals()
        self.resolve_uses()
        self.modules()
        self.make_vars()
        return self.graph()

    def push(self, node, ctx, name=None):
        if node is not None:
            self.stack.append((node, ctx, name))

    def statements(self, body, ctx):
        self.stack.extend((stmt, ctx, None) for stmt in reversed(body))

    def items(self, elements, ctx):
        self.stack.extend((item, ctx, None) for item in reversed(elements) if item is not None)

    def generic(self, node, ctx):
        """The children of a node of an unknown type, in source order (they hang on the node around it)."""
        children = []
        for key, value in node.items():
            if key in _SKIP:
                continue
            if value.__class__ is dict:
                if "type" in value:
                    children.append(value)
            elif value.__class__ is list:
                children.extend(v for v in value if v.__class__ is dict and "type" in v)
        if len(children) > 1:
            children.sort(key=lambda c: c["range"][0], reverse=True)
        ctx = ctx.but(target=None, stmt=None)
        self.stack.extend((child, ctx, None) for child in children)

    def on_identifier(self, node, ctx, _):
        target = ctx.target
        if target is None:
            self.use(node, ctx, J.A_READ)
        elif target.kind is None:
            self.use(node, ctx, target.access, partial=target.partial)
        else:
            self.bind(node, ctx)

    def on_private(self, node, ctx, _):             # ``#x in obj``
        self.private_use(node, ctx, J.A_READ)

    def on_literal(self, node, ctx, _):
        value, raw = node.get("value"), node.get("raw")
        if node.get("regex") is not None:
            self.put(M.STR, node, ctx, raw=raw, value=raw, regex=dict(node["regex"]))
        elif isinstance(value, str) and node.get("bigint") is None:
            self.put(M.STR, node, ctx, raw=raw, value=value)
        elif node.get("bigint") is not None:        # (a string: JSON has no integers of this size)
            self.put(M.NUM, node, ctx, raw=raw, value=str(node["bigint"]), literal="bigint")
        else:
            what = "null" if value is None else "boolean" if isinstance(value, bool) else "number"
            self.put(M.NUM, node, ctx, raw=raw, value=value, literal=what)

    def on_member(self, node, ctx, _):
        prop, computed = node["property"], node["computed"]
        private = prop["type"] == "PrivateIdentifier" and not computed
        access = ctx.target.access if ctx.target is not None else J.A_READ
        short = id(node) in self.short
        index = self.put(M.OPE, node, ctx, type=J.OPE_MEMBER, access=access, computed=computed,
                         name="[]" if computed else ("#" if private else "") + prop["name"],
                         optional=bool(node["optional"]), private=private)
        if computed:
            self.push(prop, ctx.inside(index, "index", short))
        elif private:
            # recorded when the object is done, to keep the numbering in source order
            self.stack.append(({"type": "$private", "node": prop, "access": access, "range": prop["range"]},
                               ctx.inside(index, "member", short), None))
        base = node["object"]
        inner = ctx.inside(index, "base", doc=ctx.doc)
        if base["type"] == "Identifier":
            if base["name"] in J.GLOBAL_OBJECTS and access in (J.A_READ, J.A_CALL) and self.property_of(node) == "eval":
                self.global_evals.append((base["name"], ctx.scope))
            self.use(base, inner, J.A_READ, partial=access in (J.A_WRITE, J.A_READWRITE, J.A_DEL))
        else:
            self.push(base, inner)

    def on_private_member(self, node, ctx, _):
        self.private_use(node["node"], ctx, node["access"])

    def on_chain(self, node, ctx, _):
        """``a?.b.c(d)``: from the first ``?.`` to the end of the chain, everything can be skipped (ES §13.3.9)."""
        index = self.put(M.OPE, node, ctx, type=J.OPE_CHAIN, name="?.")
        spine, last, at = [], 0, node["expression"]
        while at["type"] in ("MemberExpression", "CallExpression"):
            spine.append(at)
            if at["optional"]:
                last = len(spine)
            at = at["object"] if at["type"] == "MemberExpression" else at["callee"]
        self.short.update(id(part) for part in spine[:last])
        self.push(node["expression"], ctx.inside(index, "operand", target=ctx.target))

    def on_this(self, node, ctx, _):
        self.receiver(node, ctx, J.OPE_THIS)

    def on_super(self, node, ctx, _):
        self.receiver(node, ctx, J.OPE_SUPER)

    def receiver(self, node, ctx, kind, name=None):
        attrs = {"name": name} if name else {}
        self.put(M.OPE, node, ctx, type=kind, binds_to=self.ids[ctx.this.node], **attrs)
        if kind == J.OPE_THIS:
            func = ctx.func             # the arrows on the way see their function's ``this``
            while func is not ctx.this:
                self.nodes[func.node]["uses_this"] = True
                func = func.outer
            self.nodes[func.node]["uses_this"] = True

    def on_meta(self, node, ctx, _):
        if node["meta"]["name"] == "import":
            self.put(M.OPE, node, ctx, type=J.OPE_META, name="import.meta", binds_to=self.ids[0])
        else:
            self.receiver(node, ctx, J.OPE_META, "new.target")

    # -- operators -------------------------------------------------------------------------------
    def on_unary(self, node, ctx, _):
        argument, operator = node["argument"], node["operator"]
        index = self.put(M.OPE, node, ctx, type=J.OPE_DELETE if operator == "delete" else J.OPE_UNARY, name=operator)
        inner = ctx.inside(index, "operand", target=_DELETED if operator == "delete" else None)
        if operator == "typeof" and argument["type"] == "Identifier":
            self.use(argument, inner, J.A_READ, typeof=True)
        else:
            self.push(argument, inner)

    def on_update(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_UPDATE, name=node["operator"], prefix=node["prefix"])
        self.push(node["argument"], ctx.inside(index, "operand", target=_UPDATED))

    def on_binary(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_BINARY, name=node["operator"])
        self.push(node["right"], ctx.inside(index, "rhs"))
        self.push(node["left"], ctx.inside(index, "lhs"))

    def on_logical(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_LOGICAL, name=node["operator"])
        # the comment of ``f = g || function () {}`` is the function's, as typescript has it
        given = ctx.role == "rhs" and node["operator"] != "&&" and "declared" not in self.nodes[ctx.parent]
        self.push(node["right"], ctx.inside(index, "rhs", True, doc=ctx.doc if given else ()))
        self.push(node["left"], ctx.inside(index, "lhs"))

    def on_ternary(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_TERNARY, name="?:")
        self.push(node["alternate"], ctx.inside(index, "else", True))
        self.push(node["consequent"], ctx.inside(index, "then", True))
        self.push(node["test"], ctx.inside(index, "cond"))

    def on_sequence(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_SEQUENCE, name=",")
        self.items(node["expressions"], ctx.inside(index, "item"))

    def on_spread(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_SPREAD, name="...")
        self.push(node["argument"], ctx.inside(index, "operand"))

    def on_array(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_ARRAY, name="[]", **self.holes(node))
        self.items(node["elements"], ctx.inside(index, "item"))

    def on_template(self, node, ctx, _):
        index = self.put(M.OPE, node, ctx, type=J.OPE_TEMPLATE, name="`")
        inner = ctx.inside(index, "item")
        self.pieces(node, inner, inner)

    def pieces(self, node, texts, values):
        """The parts of a template in source order; an empty text between two ``${…}`` makes no node."""
        parts = []
        for number, quasi in enumerate(node["quasis"]):
            if quasi["value"]["raw"]:
                parts.append((quasi, texts, None))
            if number < len(node["expressions"]):
                parts.append((node["expressions"][number], values, None))
        self.stack.extend(reversed(parts))

    def on_template_text(self, node, ctx, _):
        self.put(M.STR, node, ctx, raw=node["value"]["raw"], value=node["value"].get("cooked"), template=True)

    def on_suspend(self, node, ctx, _):             # yield, yield*, await
        kind = "await" if node["type"] == "AwaitExpression" else "yield*" if node["delegate"] else "yield"
        index = self.put(M.JUMP, node, ctx, type=kind, **({"conditional": True} if ctx.conditional else {}))
        self.push(node["argument"], ctx.inside(index, "value"))

    def on_assignment(self, node, ctx, _):
        left, right, operator = node["left"], node["right"], node["operator"]
        logical = operator in ("&&=", "||=", "??=")
        index = self.put(M.OPE, node, ctx, name=operator, type=J.OPE_LOGICALASSIGN if logical else
                         J.OPE_ASSIGN if operator == "=" else J.OPE_AUGASSIGN)
        name = None
        if operator == "=" or logical:
            if right["type"] in _ANONYMOUS or right["type"] == "ObjectExpression":
                name = self.target_name(left, ctx)
        if operator == "=" and self.goal == J.COMMONJS:
            self.note_exports(index, node, ctx)
        self.push(right, ctx.inside(index, "rhs", logical, doc=ctx.doc), name)
        self.push(left, ctx.inside(index, "lhs", doc=ctx.doc, target=_PART_WRITTEN if left["type"] in _PATTERNS else
                                   _WRITTEN if operator == "=" else _UPDATED))

    # -- calls -----------------------------------------------------------------------------------
    def call(self, node, ctx, kind, spelling, optional=False):
        return self.put(M.CALL, node, ctx, callee=spelling, callee_name="" if spelling == J.EXPRESSION else spelling,
                        call_kind=kind, optional=optional, conditional=ctx.conditional or id(node) in self.short,
                        resolved=None, reason="")

    def on_call(self, node, ctx, _):
        callee, new = node["callee"], node["type"] == "NewExpression"
        kind = J.C_NEW if new else J.C_SUPER if callee["type"] == "Super" else J.C_CALL
        index = self.call(node, ctx, kind, _spelling(callee), not new and bool(node["optional"]))
        self.items(node["arguments"], ctx.inside(index, "arg", id(node) in self.short))
        inner = ctx.inside(index, "callee", target=_CALLED)
        if callee["type"] == "Identifier":
            use = self.use(callee, inner, J.A_CALL)
            if callee["name"] == "eval":
                if not new and not node["optional"]:
                    self.direct_evals.add(use)
                    self.direct_eval(ctx)
            elif callee["name"] == "require" and not new and self.goal == J.COMMONJS:
                self.requires.append((index, node, ctx.scope))
        else:
            self.push(callee, inner)
            if self.goal == J.COMMONJS and not new and self.nodes[index]["callee"] == "Object.defineProperty":
                self.cjs_defines.append((index, node, ctx.scope))

    def direct_eval(self, ctx):
        self.evals.append((ctx.scope, ctx.strict))
        self.nodes[ctx.func.node]["has_direct_eval"] = True

    def on_tagged(self, node, ctx, _):
        """The arguments of a tag are the texts and the values (ES §13.3.11): there is no Ope(Template)."""
        index = self.call(node, ctx, J.C_TAGGED, _spelling(node["tag"]))
        self.pieces(node["quasi"], ctx.inside(index, "item"), ctx.inside(index, "arg"))
        self.push(node["tag"], ctx.inside(index, "callee", target=_CALLED))

    def on_import_call(self, node, ctx, _):
        index = self.call(node, ctx, J.C_IMPORT, "import")
        source = node["source"]
        self.push(source, ctx.inside(index, "arg"))
        self.put(J.IMPORT, node, ctx.inside(index, J.R_MODULE), form=J.I_DYNAMIC, module=self.string_of(source),
                 names=self.received(node), type_only=False)

    @staticmethod
    def string_of(node):
        """The value of a string literal, or None."""
        value = node.get("value") if node["type"] == "Literal" else None
        return value if isinstance(value, str) and node.get("regex") is None and node.get("bigint") is None else None

    # -- objects ---------------------------------------------------------------------------------
    def on_object(self, node, ctx, name):
        index = self.put(M.OPE, node, ctx, type=J.OPE_OBJECT, name="{}")
        inner = ctx.inside(index, "item")
        inner.qual = f"{ctx.qual}{name or '<object>'}."
        self.items(node["properties"], inner)

    def on_property(self, node, ctx, _):
        value = node["value"]
        name = self.key_name(node["key"], node["computed"])
        if node["kind"] in ("get", "set") or node["method"]:
            self.function(value, ctx, {"get": J.F_GETTER, "set": J.F_SETTER}.get(node["kind"], J.F_METHOD), name,
                          node["range"], computed=node["computed"], role="member")
            if node["computed"]:
                self.push(node["key"], ctx.but(role=J.R_KEY))
            return
        index = self.put(M.OPE, node, ctx, type=J.OPE_PROPERTY, name=name, computed=node["computed"],
                         shorthand=node["shorthand"])
        inner = ctx.inside(index, "value", target=ctx.target, doc=(node["range"][0],))
        if ctx.target is not None or node["shorthand"]:
            self.push(value, inner)
        else:
            # ``__proto__: f`` sets the prototype: no property, no name (ES §B.3.1)
            self.push(value, inner, None if name == "__proto__" and not node["computed"] else name)
        if node["computed"]:
            self.push(node["key"], ctx.inside(index, J.R_KEY))

    @staticmethod
    def key_name(key, computed):
        if computed:
            return "[computed]"
        if key["type"] == "Identifier":
            return key["name"]
        if key["type"] == "PrivateIdentifier":
            return "#" + key["name"]
        value = key.get("value")
        if key.get("bigint") is not None:
            return str(key["bigint"])
        if isinstance(value, str):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return _number_text(value)
        return str(value) if value is not None else key.get("raw", "")

    # -- functions -------------------------------------------------------------------------------
    def on_function_expression(self, node, ctx, name):
        if node["type"] == "ArrowFunctionExpression":
            self.function(node, ctx, J.F_ARROW, name, node["range"])
        elif node["id"] is not None:
            outer = self.block(node["range"], ctx, scope_kind=J.S_FN_NAME)
            outer.role, outer.doc = "value", ctx.doc
            own = node["id"]
            func = self.function(node, outer, J.F_EXPRESSION, own["name"], node["range"], declared=True)
            outer.scope.func = func     # its own function is not "another function" using the name
            self.declare(outer.scope, own["name"], J.D_FN_NAME, own["range"], func.node, init=True, hoisted=True)
        else:
            self.function(node, ctx, J.F_EXPRESSION, name, node["range"])

    def on_function_declaration(self, node, ctx, name):
        """``name``: "if" for the body of an ``if`` without a block, "default" for ``export default``."""
        own = node["id"]
        if own is None:
            func = self.function(node, ctx, J.F_DECLARATION, "default", node["range"])
            self.declare(ctx.scope, J.DEFAULT_EXPORT, J.D_DEFAULT, node["range"], func.node, init=True, hoisted=True)
            return
        if name == "if":                # ES §B.3.3: as if it were in a block of its own
            ctx = self.block(node["range"], ctx, scope_kind=J.S_BLOCK, implicit=True)
        func = self.function(node, ctx, J.F_DECLARATION, own["name"], node["range"], declared=True)
        scope = ctx.scope
        var = self.declare(scope, own["name"], J.D_FUNCTION, own["range"], func.node, init=True, hoisted=True)
        if scope.var_scope is not scope and not ctx.strict and not node["async"] and not node["generator"]:
            self.annexb.append((own["name"], scope, var, own["range"], func.node))

    def qualname(self, ctx, name, fallback):
        return ctx.qual + (name if name is not None else fallback)

    def function(self, node, ctx, kind, name, span, declared=False, role=None, computed=False, static=False):
        """A Func node, its scopes, its parameters; the body goes on the stack."""
        body = node["body"]
        block_body = body["type"] == "BlockStatement"
        strict = ctx.strict or (block_body and _use_strict(body["body"]))
        params = node["params"]
        qual = self.qualname(ctx, name, "<arrow>" if kind == J.F_ARROW else "<anonymous>")
        if kind in (J.F_GETTER, J.F_SETTER):
            qual = f"{ctx.qual}{'static ' if static else ''}{'get' if kind == J.F_GETTER else 'set'} {name}"
        elif static:
            qual = f"{ctx.qual}static {name}"
        source = J.NAME_DECLARED if declared else J.NAME_INFERRED if name is not None else J.NAME_NONE
        private = bool(name) and name.startswith("#") and not computed and kind in (
            J.F_METHOD, J.F_GETTER, J.F_SETTER)
        node_id = self.alloc.scoped(self.path, qual)
        qual = node_id.split("::", 1)[1]
        index = self.add(
            M.FUNC, node_id, span, name=name or "", qualname=qual, func_kind=kind, name_source=source,
            is_async=node["async"], is_generator=node["generator"], is_static=static, is_private=private,
            computed=computed, strict=strict, uses_this=False, uses_arguments=False, has_direct_eval=False,
            simple_params=all(p["type"] == "Identifier" for p in params), doc=self.doc(span[0], ctx.doc),
            params=[p["name"] if p["type"] == "Identifier" else self.excerpt(p) for p in params])
        self.attach(ctx, index, role)
        self.ends(index, qual)
        func = _Func(index, qual, kind == J.F_ARROW, ctx.func)
        scope = Scope("function", index, ctx.scope, func, qual, strict)
        scope.own_arguments = not func.arrow
        func.scope = scope
        self.scopes.append(scope)
        inner = _Ctx(scope, index, func, ctx.privates, qual + ".<locals>.", strict, ctx.this if func.arrow else func)
        separate = any(_pattern_has_expression(p) for p in params)
        if block_body:
            body_ctx = self.function_body(body, inner, separate)
            self.statements(body["body"], body_ctx)
        else:
            # an arrow's expression declares nothing, but an eval in it does (behind parameters with expressions: in
            # the body's own scope, which the parameters do not see)
            self.push(body, (self.function_body(body, inner, separate) if separate else inner).but(role="value"))
        # parameters: walked before the body, so pushed after it
        for number in range(len(params) - 1, -1, -1):
            self.stack.append(({"type": "$param", "node": params[number], "number": number,
                                "simple": self.nodes[index]["simple_params"], "range": params[number]["range"]},
                               inner, None))
        return func

    def function_body(self, body, inner, separate):
        if separate:                    # ES §10.2.11 step 28: the body's vars are not the parameters
            out = self.block(body["range"], inner, scope_kind=J.S_BODY)
            out.scope.var_scope = out.scope
            out.scope.params = inner.scope
            return out
        return self.block(body["range"], inner)

    def on_param(self, item, ctx, _):
        node = item["node"]
        attrs = {"param_index": item["number"]}
        # a parameter list that is not simple is initialized from left to right (a default can read a later one)
        end = 0 if item["simple"] else node["range"][1]
        if node["type"] == "AssignmentPattern" and node["left"]["type"] == "Identifier":
            attrs["default"] = self.excerpt(node["right"])
        if node["type"] == "RestElement":
            attrs["rest"] = True
        target = _Target(kind=J.D_PARAM, scope=ctx.scope, site=ctx.parent, init=True, init_end=end, attrs=attrs,
                         tdz=None if item["simple"] else True)
        self.push(node, ctx.but(role="param", target=target))

    def line(self, offset):
        return self.map.position(self.map.index(offset))[0]

    def excerpt(self, node):
        first, last = (self.map.index(o) for o in node["range"])
        return _SPACE.sub(" ", self.source[first:min(last, first + 4 * TEXT_LIMIT)]).strip()[:TEXT_LIMIT]

    # -- classes ---------------------------------------------------------------------------------
    def on_class(self, node, ctx, name):
        own = node["id"]
        declared = own is not None
        is_statement = node["type"] == "ClassDeclaration"
        if declared:
            name = own["name"]
        elif is_statement:
            name = "default"
        node_id = self.alloc.scoped(self.path, self.qualname(ctx, name, "<class>"))
        qual = node_id.split("::", 1)[1]
        members = node["body"]["body"]
        index = self.add(
            M.TYPE, node_id, node["range"], name=name or "", qualname=qual, category="class",
            name_source=J.NAME_DECLARED if declared else J.NAME_INFERRED if name is not None else J.NAME_NONE,
            extends=self.excerpt(node["superClass"]) if node["superClass"] is not None else None,
            implicit_constructor=not any(m["type"] == "MethodDefinition" and m["kind"] == "constructor"
                                         for m in members), doc=self.doc(node["range"][0], ctx.doc))
        self.attach(ctx, index)
        if is_statement:
            if declared:
                self.declare(ctx.scope, name, J.D_CLASS, own["range"], index, init=True, init_end=node["range"][1])
            else:
                self.declare(ctx.scope, J.DEFAULT_EXPORT, J.D_DEFAULT, node["range"], index, init=True,
                             init_end=node["range"][1])
        scope = Scope("class", index, ctx.scope, ctx.func, qual, True)
        scope.var_scope = ctx.scope.var_scope
        self.scopes.append(scope)
        if declared:
            self.declare(scope, name, J.D_CLASS_NAME, own["range"], index, init=True, init_end=node["range"][1])
        inner = ctx.inside(index, "member")
        inner.scope, inner.privates, inner.qual, inner.strict = scope, scope, qual + ".", True
        for member in reversed(members):
            self.stack.append((member, inner, None))
        if node["superClass"] is not None:      # evaluated inside the class's scope, but its #names are outside
            self.push(node["superClass"], inner.but(privates=ctx.privates, role=J.R_HERITAGE))

    def declare_private(self, key, ctx, member, static, site):
        name = "#" + key["name"]
        var = ctx.privates.vars.get(name)
        if var is None:
            var = self.declare(ctx.privates, name, J.D_PRIVATE, member=member, is_static=static)
        var.sites.append((key["range"], site, member == "field", False))

    def on_method(self, node, ctx, _):
        key, static = node["key"], node["static"]
        kind = {"get": J.F_GETTER, "set": J.F_SETTER, "constructor": J.F_CONSTRUCTOR}.get(node["kind"], J.F_METHOD)
        func = self.function(node["value"], ctx, kind, self.key_name(key, node["computed"]), node["range"],
                             computed=node["computed"], static=static, role="member")
        if key["type"] == "PrivateIdentifier" and not node["computed"]:
            self.declare_private(key, ctx, "method" if kind == J.F_METHOD else "accessor", static, func.node)
        elif node["computed"]:
            self.push(key, ctx.but(role=J.R_KEY))

    def on_field(self, node, ctx, _):
        key, value, static = node["key"], node["value"], node["static"]
        name = self.key_name(key, node["computed"])
        ctx = ctx.inside(self.put(M.OPE, node, ctx, type=J.OPE_PROPERTY, name=name, declared=J.FIELD,
                                  computed=node["computed"], shorthand=False, is_static=static), "value",
                         doc=(node["range"][0],))
        if value is not None:
            label = f"{'static ' if static else ''}<field {name}>"
            inner = self.initializer(value["range"], ctx, J.F_FIELD, label, name, static)
            self.push(value, inner, name if value["type"] in _ANONYMOUS else None)
        if key["type"] == "PrivateIdentifier" and not node["computed"]:
            self.declare_private(key, ctx, "field", static, ctx.parent)
        elif node["computed"]:
            self.push(key, ctx.but(role=J.R_KEY))

    def on_static_block(self, node, ctx, _):
        inner = self.initializer(node["range"], ctx, J.F_STATIC, "<static>", "", True)
        self.statements(node["body"], inner)

    def initializer(self, span, ctx, kind, label, name, static):
        """The function a field's initializer / a static block is (ES §15.7.10, §15.7.11)."""
        node_id = self.alloc.scoped(self.path, ctx.qual + label)
        qual = node_id.split("::", 1)[1]
        index = self.add(M.FUNC, node_id, span, name=name, qualname=qual, func_kind=kind, name_source=J.NAME_NONE,
                         is_async=False, is_generator=False, is_static=static, is_private=False, computed=False,
                         strict=True, uses_this=False, uses_arguments=False, has_direct_eval=False,
                         simple_params=True, doc="", params=[])
        self.attach(ctx, index)
        self.ends(index, qual)
        func = _Func(index, qual, False, ctx.func)
        scope = Scope("function", index, ctx.scope, func, qual, True)
        func.scope = scope
        self.scopes.append(scope)
        return _Ctx(scope, index, func, ctx.privates, qual + ".<locals>.", True, func,
                    "body" if kind == J.F_STATIC else "value", doc=ctx.doc)

    # -- statements ------------------------------------------------------------------------------
    def on_block(self, node, ctx, _):
        self.statements(node["body"], self.block(node["range"], ctx, scope_kind=J.S_BLOCK))

    def on_expression_statement(self, node, ctx, _):
        """The expression stands for its statement (``stmt_range``), except for a directive."""
        if node.get("directive") is not None:
            index = self.put(J.STMT, node, ctx, type="directive", name=node["directive"])
            self.push(node["expression"], ctx.inside(index, "value"))
        else:
            self.push(node["expression"], ctx.but(stmt=node["range"], doc=(node["range"][0],)))

    def on_simple(self, node, ctx, _):              # ``;`` and ``debugger``
        self.put(J.STMT, node, ctx, type="empty" if node["type"] == "EmptyStatement" else "debugger")

    def on_jump(self, node, ctx, _):                # break, continue
        label = node["label"]
        self.put(M.JUMP, node, ctx, type="break" if node["type"] == "BreakStatement" else "continue",
                 label=label["name"] if label is not None else None)

    def on_leave(self, node, ctx, _):               # return, throw
        index = self.put(M.JUMP, node, ctx, type="return" if node["type"] == "ReturnStatement" else "throw")
        self.push(node["argument"], ctx.inside(index, "value", doc=(node["range"][0],)))

    def on_label(self, node, ctx, _):               # the label is not a name
        index = self.put(M.LABEL, node, ctx, name=node["label"]["name"])
        self.push(node["body"], ctx.inside(index, "body"))

    def on_if(self, node, ctx, name):
        index = self.put(M.SEL, node, ctx, type="if", is_elif=name == "elif")
        for part, role in ((node["alternate"], "else"), (node["consequent"], "then")):
            if part is not None:
                what = "if" if part["type"] == "FunctionDeclaration" else \
                    "elif" if part["type"] == "IfStatement" and role == "else" else None
                self.push(part, ctx.inside(index, role), what)
        self.push(node["test"], ctx.inside(index, "cond"))

    def on_variables(self, node, ctx, _, loop=None):
        kind = node["kind"]
        scope = ctx.scope.var_scope if kind == "var" else ctx.scope
        attrs = {}
        if ctx.scope.kind == J.S_FOR and kind != "var" and loop is not None and (loop != "for" or kind == "let"):
            attrs["per_iteration"] = True
        if loop is None:
            ctx = ctx.but(stmt=node["range"])
        first = node["declarations"][0]
        for item in reversed(node["declarations"]):
            # a separate item for each declarator, to keep source order
            doc = (node["range"][0], *ctx.doc) if item is first else ()
            self.stack.append(({"type": "$declarator", "node": item, "kind": kind, "scope": scope, "attrs": attrs,
                                "loop": loop, "doc": doc, "range": item["range"]}, ctx, None))

    def on_declarator(self, item, ctx, _):
        node, kind, loop = item["node"], item["kind"], item["loop"]
        init, name = node["init"], node["id"]
        head = isinstance(loop, tuple)              # for-in / for-of: initialized by the loop
        end = loop[0] if head else node["range"][1]
        if init is None:
            index = self.put(M.OPE, node, ctx, type=J.OPE_DECLARE, name=kind, declared=kind)
        else:
            index = self.put(M.OPE, node, ctx, type=J.OPE_ASSIGN, name="=", declared=kind)
            self.note_module(name, init)
            self.push(init, ctx.inside(index, "rhs", doc=(node["range"][0], *item["doc"])), self.target_name(name, ctx))
        self.push(name, ctx.inside(index, "lhs", target=_Target(
            kind=kind, scope=item["scope"], site=index, init=init is not None or head, init_end=end,
            attrs=item["attrs"])))

    def on_while(self, node, ctx, _):
        do = node["type"] == "DoWhileStatement"
        index = self.put(M.LOOP, node, ctx, type="do" if do else "while")
        parts = [(node["test"], ctx.inside(index, "cond"), None), (node["body"], ctx.inside(index, "body"), None)]
        self.stack.extend(parts if do else reversed(parts))

    def on_for(self, node, ctx, _):
        init = node["init"]
        declares = init is not None and init["type"] == "VariableDeclaration"
        if declares and init["kind"] != "var":
            ctx = self.block(node["range"], ctx, scope_kind=J.S_FOR)
        index = self.put(M.LOOP, node, ctx, type="for")
        self.push(node["body"], ctx.inside(index, "body"))
        self.push(node["update"], ctx.inside(index, "update"))
        self.push(node["test"], ctx.inside(index, "cond"))
        if declares:
            self.on_variables(init, ctx.inside(index, "init"), None, "for")
        else:
            self.push(init, ctx.inside(index, "init"))

    def on_for_each(self, node, ctx, _):
        left = node["left"]
        declares = left["type"] == "VariableDeclaration"
        if declares and left["kind"] != "var":
            ctx = self.block(node["range"], ctx, scope_kind=J.S_FOR)
        index = self.put(M.LOOP, node, ctx, type="for-in" if node["type"] == "ForInStatement" else
                         "for-await-of" if node["await"] else "for-of")
        self.push(node["body"], ctx.inside(index, "body"))
        self.push(node["right"], ctx.inside(index, J.R_ITER))
        if declares:
            self.on_variables(left, ctx.inside(index, J.R_TARGET), None, (node["right"]["range"][1],))
        else:
            self.push(left, ctx.inside(index, J.R_TARGET, target=_PART_WRITTEN if left["type"] in _PATTERNS
                                       else _WRITTEN))

    def on_switch(self, node, ctx, _):
        index = self.put(M.SEL, node, ctx, type="switch")
        inner = self.block((node["discriminant"]["range"][1], node["range"][1]), ctx.inside(index, "body"),
                           scope_kind=J.S_SWITCH)
        self.items(node["cases"], inner.but(role=J.R_CASE))
        self.push(node["discriminant"], ctx.inside(index, "cond"))

    def on_case(self, node, ctx, _):
        index = self.put(M.SEL, node, ctx, type="default" if node["test"] is None else "case")
        self.statements(node["consequent"], ctx.inside(index, "body"))
        self.push(node["test"], ctx.inside(index, "cond"))

    def on_try(self, node, ctx, _):
        index = self.put(M.SEL, node, ctx, type="try")
        last = node["finalizer"]
        if last is not None:
            self.stack.append(({"type": "$finally", "node": last, "range": last["range"]},
                               ctx.inside(index, J.R_FINALLY), None))
        self.push(node["handler"], ctx.inside(index, J.R_HANDLER))
        self.push(node["block"], ctx.inside(index, "body"))

    def on_finally(self, item, ctx, _):
        index = self.put(M.SEL, item, ctx, type="finally")
        self.push(item["node"], ctx.inside(index, "body"))

    def on_catch(self, node, ctx, _):
        param = node["param"]
        ctx = ctx.inside(self.put(M.SEL, node, ctx, type="catch"), "body")
        if param is not None:
            simple = param["type"] == "Identifier"
            ctx = self.block(node["range"], ctx, scope_kind=J.S_CATCH, simple_param=simple)
        self.push(node["body"], ctx)
        if param is not None:
            self.push(param, ctx.but(role="param", target=_Target(
                kind=J.D_CATCH, scope=ctx.scope, site=ctx.parent, init=True, init_end=param["range"][1],
                tdz=not simple, simple=simple)))

    def on_with(self, node, ctx, _):
        index = self.put(J.STMT, node, ctx, type="with")
        inner = self.block(node["body"]["range"], ctx.inside(index, "body"), scope_kind=J.S_WITH)
        self.push(node["body"], inner)
        self.push(node["object"], ctx.inside(index, J.R_OBJECT))

    # -- modules ---------------------------------------------------------------------------------
    def on_import(self, node, ctx, _):
        module = node["source"]["value"]
        names = []
        index = self.put(J.IMPORT, node, ctx, form=J.I_STATIC, module=module, names=names, type_only=False)
        for spec in node["specifiers"]:
            local = spec["local"]
            if spec["type"] == "ImportSpecifier":
                imported = self.key_name(spec["imported"], False)
            else:
                imported = "default" if spec["type"] == "ImportDefaultSpecifier" else "*"
            names.append([imported, local["name"]])
            var = self.declare(ctx.scope, local["name"], J.D_IMPORT, local["range"], index, init=True, hoisted=True,
                               init_end=self.map.length16 + 1, imported=imported, module=module)
            var.tdz = imported != "*"       # a namespace object exists before the module runs

    def on_export_named(self, node, ctx, _):
        declaration, source = node["declaration"], node["source"]
        names = [[self.key_name(spec["local"], False), self.key_name(spec["exported"], False)]
                 for spec in node["specifiers"]]
        if declaration is not None:
            names = [[name, name] for name in self.declared_names(declaration)]
        index = self.put(J.EXPORT, node, ctx, form=J.E_NAMED, names=names,
                         module=source["value"] if source is not None else None)
        if declaration is not None:
            self.push(declaration, ctx.inside(index, "decl", doc=(node["range"][0],)))
        elif source is None:
            inner = ctx.inside(index, "item")
            for spec in node["specifiers"]:
                if spec["local"]["type"] == "Identifier":
                    self.use(spec["local"], inner, J.A_READ, export=True)

    @staticmethod
    def declared_names(declaration):
        if declaration["type"] != "VariableDeclaration":
            return [declaration["id"]["name"]]
        names, pending = [], [d["id"] for d in reversed(declaration["declarations"])]
        while pending:
            node = pending.pop()
            if node is None:
                continue
            kind = node["type"]
            if kind == "Identifier":
                names.append(node["name"])
            elif kind == "AssignmentPattern":
                pending.append(node["left"])
            elif kind == "RestElement":
                pending.append(node["argument"])
            elif kind == "ArrayPattern":
                pending.extend(reversed(node["elements"]))
            else:
                pending.extend(p if p["type"] == "RestElement" else p["value"] for p in reversed(node["properties"]))
        return names

    def on_export_default(self, node, ctx, _):
        declaration = node["declaration"]
        plain = declaration["type"] in ("FunctionDeclaration", "ClassDeclaration")
        own = declaration["id"]["name"] if plain and declaration["id"] is not None else J.DEFAULT_EXPORT
        index = self.put(J.EXPORT, node, ctx, form=J.E_DEFAULT, module=None, names=[[own, "default"]])
        inner = ctx.inside(index, "decl" if plain else "value", doc=(node["range"][0],))
        if plain:
            self.push(declaration, inner, "default")
            return
        self.declare(ctx.scope, J.DEFAULT_EXPORT, J.D_DEFAULT, node["range"], index, init=True,
                     init_end=node["range"][1])
        self.push(declaration, inner, "default" if declaration["type"] in _ANONYMOUS else None)

    def on_export_all(self, node, ctx, _):
        exported = node["exported"]
        self.put(J.EXPORT, node, ctx, form=J.E_ALL, module=node["source"]["value"],
                 names=[["*", self.key_name(exported, False) if exported is not None else "*"]])

    # -- what CommonJS and import() take and give (§10.2) -------------------------------------------
    def note_module(self, target, init):
        """``const {a} = require("m")``, ``const a = require("m").a``, ``const ns = await import("m")``: remember
        what the declaration takes, for the Import made at the call."""
        if target["type"] == "Identifier" and target["name"] == "exports" and self.is_exports_value(init):
            self.aliased.add(target["range"][0])
        member = None
        if init["type"] == "MemberExpression" and not init["optional"]:
            member = self.property_of(init)
            if member is None:
                return
            init = init["object"]
        if init["type"] == "AwaitExpression":
            init = init["argument"]
            if init["type"] != "ImportExpression":
                return
        elif init["type"] != "CallExpression":
            return
        self.init_of[id(init)] = (member, target)

    @staticmethod
    def property_of(node):
        """The property a member expression names (``a.b``, ``a["b"]``), or None."""
        prop = node["property"]
        if node["computed"]:
            return _Builder.string_of(prop)
        return prop["name"] if prop["type"] == "Identifier" else None

    def received(self, node):
        """[[name in the other module, local name or None]] of a ``require(…)`` / ``import(…)``; ``*``: all of it."""
        member, target = self.init_of.get(id(node), (None, None))
        if target is None:
            return []
        local = target["name"] if target["type"] == "Identifier" else None
        if member is not None:
            return [[member, local]]
        if target["type"] != "ObjectPattern":
            return [["*", local]]
        names = []
        for prop in target["properties"]:
            rest = prop["type"] == "RestElement"
            value = prop["argument"] if rest else prop["value"]
            if value["type"] == "AssignmentPattern":
                value = value["left"]
            names.append(["*" if rest else self.key_name(prop["key"], prop["computed"]),
                          value["name"] if value["type"] == "Identifier" else None])
        return names

    def is_module_exports(self, node):
        return node["type"] == "MemberExpression" and node["object"]["type"] == "Identifier" and \
            node["object"]["name"] == "module" and self.property_of(node) == "exports"

    def is_exports_value(self, node):
        """``module.exports``, or an assignment that stores into it on the way (``module.exports = {}``)."""
        while node["type"] == "AssignmentExpression" and node["operator"] == "=":
            if self.is_module_exports(node["left"]):
                return True
            node = node["right"]
        return self.is_module_exports(node)

    def note_exports(self, index, node, ctx):
        left = node["left"]
        if left["type"] == "MemberExpression":
            self.cjs_writes.append((index, node, ctx.scope))
        if self.is_module_exports(left) or left["type"] == "Identifier" and left["name"] == "exports" and (
                left["range"][0] in self.aliased or self.is_exports_value(node["right"])):
            # exports = module.exports = …, module.exports = exports = …: both stay the same object
            if left["type"] == "Identifier":
                self.aliased.add(left["range"][0])
            right = node["right"]
            while right["type"] == "AssignmentExpression" and right["operator"] == "=":
                if right["left"]["type"] == "Identifier" and right["left"]["name"] == "exports":
                    self.aliased.add(right["left"]["range"][0])
                right = right["right"]

    def modules(self):
        """The Import nodes of ``require("…")`` and the Export nodes of ``module.exports = …``, ``exports.a = …`` and
        ``Object.defineProperty(exports, "a", …)``: only where ``require`` / ``module`` / ``exports`` are Node's own
        and nothing in the file assigns to them."""
        if self.goal != J.COMMONJS:
            return
        root = self.scopes[0]
        changed = set()
        for name in ("require", "module", "exports"):
            if any((init or hoisted) and span[0] not in self.aliased for span, _, init, hoisted in root.vars[name].sites):
                changed.add(name)
        for u, var, data in self.edges:
            if var.__class__ is _Var and var.scope is root and var.kind == J.D_WRAPPER and data["access"] in (
                    J.A_WRITE, J.A_READWRITE):
                start = (data.get("range") or self.nodes[u]["range"])[0]        # (range: ``var x = 1`` in a ``with``)
                if start not in self.aliased:
                    changed.add(var.name)

        def own(name, scope):
            if name in changed:
                return False
            var, dynamic = self.lookup(name, scope)
            return var is not None and var.kind == J.D_WRAPPER and not dynamic

        def is_exports(node, scope):
            """Is it the object other files get?"""
            if node["type"] == "Identifier":
                return node["name"] == "exports" and own("exports", scope)
            return self.is_module_exports(node) and own("module", scope)

        for index, node, scope in self.requires:
            module = self.string_of(node["arguments"][0]) if node["arguments"] else None
            if module is not None and own("require", scope):
                self.module_node(J.IMPORT, index, form=J.I_REQUIRE, module=module, names=self.received(node),
                                 type_only=False)
        for index, node, scope in self.cjs_writes:
            left, value = node["left"], node["right"]
            while value["type"] == "AssignmentExpression" and value["operator"] == "=":
                value = value["right"]
            if is_exports(left, scope):
                self.module_node(J.EXPORT, index, form=J.E_CJS, module=None, names=self.given(value))
            elif is_exports(left["object"], scope):
                name = self.property_of(left)
                self.module_node(J.EXPORT, index, form=J.E_CJS, module=None, names=[
                    [value["name"] if value["type"] == "Identifier" else None, "*" if name is None else name]])
        for index, node, scope in self.cjs_defines:
            args = node["arguments"]
            if len(args) > 1 and is_exports(args[0], scope) and self.lookup("Object", scope)[0] is None:
                name = self.string_of(args[1])
                self.module_node(J.EXPORT, index, form=J.E_CJS, module=None, names=[[None, "*" if name is None else name]])

    def given(self, value):
        """[[local name or None, exported name]] of ``module.exports = value``."""
        if value["type"] != "ObjectExpression":
            return [[value["name"] if value["type"] == "Identifier" else None, J.WHOLE]]
        names = []
        for prop in value["properties"]:
            if prop["type"] == "SpreadElement" or prop["computed"]:
                names.append([None, "*"])
                continue
            name, what = self.key_name(prop["key"], False), prop["value"]
            if name != "__proto__" or prop["shorthand"] or prop["method"] or prop["kind"] != "init":
                names.append([what["name"] if what["type"] == "Identifier" else None, name])
        return names

    def module_node(self, kind, owner, **attrs):
        data = self.nodes[owner]
        name = self.ids[owner].split("::", 1)[1].rpartition("#")[0]
        index = self.add(kind, self.alloc.numbered(self.path, name), data["range"], **attrs)
        self.child(owner, index, J.R_MODULE)

    handlers = {
        "Identifier": on_identifier, "PrivateIdentifier": on_private, "Literal": on_literal,
        "TemplateElement": on_template_text, "BreakStatement": on_jump, "ContinueStatement": on_jump,
        "ReturnStatement": on_leave, "ThrowStatement": on_leave, "DebuggerStatement": on_simple,
        "EmptyStatement": on_simple, "ExpressionStatement": on_expression_statement,
        "ExportAllDeclaration": on_export_all, "LabeledStatement": on_label, "MemberExpression": on_member,
        "$private": on_private_member, "ChainExpression": on_chain, "ThisExpression": on_this, "Super": on_super,
        "MetaProperty": on_meta, "UnaryExpression": on_unary, "UpdateExpression": on_update,
        "BinaryExpression": on_binary, "LogicalExpression": on_logical, "ConditionalExpression": on_ternary,
        "SequenceExpression": on_sequence, "SpreadElement": on_spread, "ArrayExpression": on_array,
        "TemplateLiteral": on_template, "YieldExpression": on_suspend, "AwaitExpression": on_suspend,
        "AssignmentExpression": on_assignment, "CallExpression": on_call, "NewExpression": on_call,
        "TaggedTemplateExpression": on_tagged, "ImportExpression": on_import_call, "ObjectExpression": on_object,
        "Property": on_property, "ObjectPattern": on_object_pattern, "ArrayPattern": on_array_pattern,
        "RestElement": on_rest, "AssignmentPattern": on_default,
        "FunctionExpression": on_function_expression, "ArrowFunctionExpression": on_function_expression,
        "FunctionDeclaration": on_function_declaration, "$param": on_param, "ClassDeclaration": on_class,
        "ClassExpression": on_class, "MethodDefinition": on_method, "PropertyDefinition": on_field,
        "StaticBlock": on_static_block, "BlockStatement": on_block, "IfStatement": on_if,
        "VariableDeclaration": on_variables, "$declarator": on_declarator, "ForStatement": on_for,
        "ForInStatement": on_for_each, "ForOfStatement": on_for_each, "WhileStatement": on_while,
        "DoWhileStatement": on_while, "SwitchStatement": on_switch, "SwitchCase": on_case, "TryStatement": on_try,
        "$finally": on_finally, "CatchClause": on_catch, "WithStatement": on_with, "ImportDeclaration": on_import,
        "ExportNamedDeclaration": on_export_named, "ExportDefaultDeclaration": on_export_default,
    }

    # -- after the walk --------------------------------------------------------------------------
    def annex_b(self):
        """ES §B.3.2.1, §B.3.2.2: a plain function in a block of sloppy code is also a ``var`` of the function,
        unless a ``var`` of that name there would be an early error or a parameter has the name."""
        for name, block, var, span, func in self.annexb:
            target = block.var_scope
            if self.annexb_conflict(name, block, target):
                continue
            hoisted = target.vars.get(name)
            if hoisted is None and name == "arguments" and target.func.scope.own_arguments:
                hoisted = self.arguments_of(target.func.scope)
            if hoisted is None:
                hoisted = self.declare(target, name, J.D_VAR)
                hoisted.attrs["annexb"] = True
                hoisted.sites.append((span, func, False, True))
            var.attrs.setdefault("annexb_of", [])
            if hoisted not in var.attrs["annexb_of"]:
                var.attrs["annexb_of"].append(hoisted)

    @staticmethod
    def annexb_conflict(name, block, target):
        scope = block.parent
        while scope is not target:
            other = scope.vars.get(name)
            if other is not None and not other.simple_catch:
                return True
            scope = scope.parent
        own = target.vars.get(name)
        if own is not None and own.kind in _LEXICAL | {J.D_PARAM, J.D_IMPORT, J.D_WRAPPER}:
            return True
        params = target.params.vars.get(name) if target.params is not None else None
        return params is not None and params.kind == J.D_PARAM

    def arguments_of(self, scope):
        """The ``arguments`` object of a function (made for the functions that use it)."""
        var = scope.vars.get("arguments")
        if var is None:
            var = self.declare(scope, "arguments", J.D_ARGUMENTS)
        var.written_by_eval = var.written_by_eval or scope.eval_writes
        return var

    def mark_evals(self):
        """ES §19.2.1.3: a sloppy direct eval can add ``var`` bindings to the function around it."""
        for scope, strict in self.evals:
            if not strict:
                target = scope.var_scope
                if target.kind != "global":     # the global scope has no scope around it to hide
                    target.eval_vars = True
            node = self.nodes[scope.var_scope.node]
            reasons = node.setdefault("dynamic_scope", [])
            what = "strict-eval" if strict else "eval"
            if what not in reasons:
                reasons.append(what)
            seen = set()                    # a name of an inner scope hides the outer ones of it
            while scope is not None:
                # (strict code cannot assign to ``arguments``, ES §13.15.1)
                if scope.own_arguments and "arguments" not in seen and not strict:
                    scope.eval_writes = True        # its object is made later, if something uses it
                for name, var in scope.vars.items():
                    if name not in seen and var.kind != J.D_PRIVATE and not (strict and name == "arguments"):
                        var.written_by_eval = True
                seen.update(scope.vars)
                if scope.own_arguments:
                    seen.add("arguments")
                scope = scope.parent
        for scope in self.scopes:
            if scope.kind == J.S_WITH:
                self.nodes[scope.node]["dynamic_scope"] = ["with"]

    def lookup(self, name, scope):
        """(binding or None, what can hide it: "with" / "eval")."""
        dynamic = []
        while scope is not None:
            if scope.kind == J.S_WITH:
                dynamic.append("with")
            else:
                var = scope.vars.get(name)
                if var is None and name == "arguments" and scope.own_arguments:
                    var = self.arguments_of(scope)
                if var is not None:
                    return var, dynamic
                if scope.eval_vars and "eval" not in dynamic:
                    dynamic.append("eval")
            scope = scope.parent
        return None, dynamic

    def resolve_uses(self):
        implicit = self.scopes[0]
        # a sloppy assignment to an undeclared name makes a global (ES §6.2.5.6): one per file.  ``q += 1`` and ``q++``
        # do not: they read it first, which fails
        for node, name, scope, access, position, func in self.uses:
            if access == J.A_WRITE and not scope.strict:
                if self.lookup(name, scope)[0] is None and builtin_of(name) is None and name not in self.unresolved:
                    var = _Var(name, J.D_IMPLICIT, implicit)
                    var.sites.append((self.nodes[node]["range"], None, False, False))
                    self.unresolved[name] = var
        for node, name, scope, access, position, func in self.uses:
            var, dynamic = self.lookup(name, scope)
            data = self.nodes[node]
            if var is None:
                self.global_use(node, name, access, dynamic)
                # the real eval goes somewhere, or Function makes code: both run in the global scope (§6.7)
                if name == "eval" and node not in self.direct_evals and access in (J.A_READ, J.A_CALL) and \
                        not data.get("typeof") or name == "Function" and access == J.A_CALL:
                    self.indirect_eval = True
                continue
            self.lay(node, var, access, func, dynamic)
            if name == "arguments" and self.holds_arguments(var):
                self.nodes[(var.scope.params or var.scope).node]["uses_arguments"] = True
            elif name == "eval" and dynamic and access in (J.A_READ, J.A_CALL) and node not in self.direct_evals:
                self.indirect_eval = True
            if access == J.A_DEL or data.get("export") or access == J.A_WRITE and var.kind == J.D_IMPORT:
                continue        # these do not read the binding (writing to an import fails whatever its state is)
            if self.maybe_tdz(var, func, position):
                data["maybe_tdz"] = True
        for parent, name, scope, span, func in self.sites_dynamic:
            # ``var x = 1``: the write goes where the *name* leads from here, which is not always the ``var``:
            # catch (x) { var x = 1 } (ES §B.3.4) and with (o) { var x = 1 }
            var, dynamic = self.lookup(name, scope)
            own = scope.var_scope.vars[name]
            if dynamic or var is not own:
                self.lay(parent, var, J.A_WRITE, func, dynamic, range=list(span), line=self.line(span[0]))
                own.sites = [(s, u, i and s is not span, h) for s, u, i, h in own.sites]
        for node, name, scope, access, func in self.private_uses:
            while scope is not None:
                if scope.kind == "class" and name in scope.vars:
                    break
                scope = scope.parent
            if scope is None:           # an early error: the parser has refused the file
                self.unresolved_edge(node, name, access, M.REASON_UNDECLARED)
            else:
                self.lay(node, scope.vars[name], access, func, ())

    def holds_arguments(self, var):
        """Does the binding ``arguments`` start with the function's arguments object (ES §10.2.11 steps 15 to 22, 27 to
        28)?  A plain ``var arguments`` does; a parameter, a function or a let / const / class of the name does not."""
        scope = var.scope.params or var.scope
        return var.kind == J.D_ARGUMENTS or var.kind == J.D_VAR and scope.own_arguments and (
            var.scope is scope or "arguments" not in scope.vars or scope.vars["arguments"].kind != J.D_PARAM)

    @staticmethod
    def maybe_tdz(var, func, position):
        """Can the use run before the declaration has?  Not when it stands behind the initializer in the same
        function, outside a ``switch`` (whose cases can be entered past the declaration)."""
        if not var.tdz:
            return False
        return var.scope.func is not func or var.scope.kind == J.S_SWITCH or var.init_end >= position

    def lay(self, node, var, access, func, dynamic, **attrs):
        if var.scope.func is not func and var.kind != J.D_PRIVATE:
            attrs["closure"] = True
            var.captured = True
        elif var.kind == J.D_PRIVATE and var.scope.func is not func:
            attrs["closure"] = True
        if dynamic:
            attrs.update(basis=J.BASIS_DYNAMIC, dynamic=list(dynamic))
            self.edges.append((node, var, {"layer": M.REF, "access": access, "certainty": M.CANDIDATE, **attrs}))
            if "with" in dynamic:
                self.unresolved_edge(node, var.name, access, J.REASON_WITH, **attrs)
        else:
            self.edges.append((node, var, {"layer": M.REF, "access": access, "certainty": M.CERTAIN, **attrs}))

    def global_use(self, node, name, access, dynamic):
        attrs = {"basis": J.BASIS_DYNAMIC, "dynamic": list(dynamic)} if dynamic else {}
        var = self.unresolved.get(name)
        builtin = builtin_of(name)
        if var is None and builtin is not None:
            var = self.unresolved[name] = _Var(name, J.D_UNDECLARED, self.scopes[0])
            var.attrs["builtin"] = builtin
            var.sites.append((self.nodes[node]["range"], None, False, False))
        if var is not None:
            certainty = M.CANDIDATE if dynamic else M.CERTAIN
            self.edges.append((node, var, {"layer": M.REF, "access": access, "certainty": certainty, **attrs}))
        else:
            self.unresolved_edge(node, name, access, M.REASON_UNDECLARED, **attrs)
        if "with" in dynamic:
            self.unresolved_edge(node, name, access, J.REASON_WITH, **attrs)

    def unresolved_edge(self, node, name, access, reason, **attrs):
        key = (name, reason)
        target = self.unresolved.get(key)
        if target is None:
            data = self.nodes[node]
            target = self.unresolved[key] = self.add(
                M.UNRESOLVED, self.alloc.scoped(self.path, f"?{name}"), attrs.get("range") or data["range"], name=name,
                what=M.WHAT_SYMBOL, reason=reason)
            self.child(0, target, J.R_SYMBOL)
        self.ref(node, target, access, M.UNRESOLVED_CALL, **attrs)

    # -- Var nodes -------------------------------------------------------------------------------
    def make_vars(self):
        for scope in self.scopes:
            for var in scope.vars.values():
                self.make_var(var, scope)
        for var in self.unresolved.values():
            if isinstance(var, _Var):
                self.make_var(var, var.scope)

    def make_var(self, var, scope):
        kind = var.kind
        if kind == J.D_PARAM or kind == J.D_WRAPPER:
            role = J.R_PARAM
        elif kind == J.D_IMPORT:
            role = J.R_IMPORT
        elif kind == J.D_PRIVATE:
            role = J.R_ATTR
        else:
            role = J.R_GLOBAL if scope.kind == "global" or kind in (J.D_IMPLICIT, J.D_UNDECLARED) else J.R_LOCAL
        span = var.sites[0][0] if var.sites else self.nodes[scope.node]["range"]
        attrs = {k: v for k, v in var.attrs.items() if k != "annexb_of"}
        if role == J.R_GLOBAL and scope.kind == "global":
            attrs["global_object"] = kind not in _LEXICAL
        if var.written_by_eval:
            attrs["written_by_eval"] = True
        if (kind == J.D_PARAM or kind == J.D_WRAPPER) and self.nodes[scope.node].get("uses_arguments") \
                and not scope.strict and self.nodes[scope.node].get("simple_params", True):
            attrs["aliased_by_arguments"] = True        # ES §10.4.4; Node's wrapper is such a function too
        var.node = self.add(M.VAR, self.alloc.scoped(self.path, f"{scope.label}:{var.name}"), span, name=var.name,
                            role=role, decl_kind=kind, scope=self.ids[scope.node],
                            mutable=kind not in J.IMMUTABLE_KINDS, captured=var.captured, **attrs)
        self.child(scope.node, var.node, "decl" if var.sites and var.sites[0][1] is not None else J.R_SYMBOL)
        for site_span, site, init, hoisted in var.sites:
            if site is None:
                continue
            extra = {"hoisted": True} if hoisted else {}
            self.ref(site, var.node, J.A_BIND, range=list(site_span), line=self.line(site_span[0]), init=init, **extra)

    def graph(self):
        g = nx.MultiDiGraph()
        g.graph.update(language="javascript", schema=J.JS_GRAPH_SCHEMA_VERSION, file=self.file, goal=self.goal)
        if self.indirect_eval or any(self.lookup(name, scope)[0] is None for name, scope in self.global_evals):
            self.nodes[0].setdefault("dynamic_scope", []).append("indirect-eval")
        for scope in self.scopes:
            for var in scope.vars.values():
                for hoisted in var.attrs.get("annexb_of", ()):
                    self.ref(var.node, hoisted.node, J.A_ANNEXB)
        for index, data in enumerate(self.nodes):
            g.add_node(self.ids[index], **data)
        for u, v, attrs in self.edges:
            g.add_edge(self.ids[u], self.ids[v.node if v.__class__ is _Var else v], **attrs)
        return g


def parse_js(source, goal):
    """The ESTree form (positions, tokens) of a source text read as ``goal`` (script / module / commonjs)."""
    from ..languages.javascript.pipeline import JavaScriptPipeline

    pipeline = JavaScriptPipeline(goal)
    pipeline.ast_shape = "estree"
    return pipeline.parse(source)


def build_js_graph(source, *, path="<input>", goal=J.SCRIPT, goal_reason="option", tree=None):
    """The property graph of one JavaScript file (§5, §6): ``ast`` and ``ref`` layers.

    ``goal``: ``script`` / ``module`` / ``commonjs``.  ``tree``: its ESTree form when the caller has parsed it
    already (with ``range``, ``tokens`` and ``comments``).  A syntax error raises the parser's ValueError.
    """
    if goal not in J.GOALS:
        raise ValueError(f"unknown goal {goal!r}")
    if tree is None:
        tree = parse_js(source, goal)
    return _Builder(source, path, goal, goal_reason, tree).build()


def build_js_file(path, *, name=None, source_type="auto"):
    """The graph of a file of the disk.  ``source_type``: ``auto`` (as Node decides, §2.3) or one of the goals;
    ``name``: the path the nodes carry (default: ``path``).  Raises the parser's ValueError, or OSError."""
    from ..core.encoding import read_file
    from ..registry import get_pipeline

    pipeline = get_pipeline(path, source_type=source_type)
    result = pipeline.analyze_file(path)
    if not result.success:
        raise ValueError("; ".join(result.errors) or "parse failed")
    return graph_of_result(result, read_file(path), name if name is not None else str(path))


def graph_of_result(result, source, name):
    """The graph of a parse result (``ast_shape="estree"``) whose ``stats`` say how the file was read."""
    return build_js_graph(source, path=name, goal=result.stats["goal"], goal_reason=result.stats["goal_reason"],
                          tree=result.ast)
