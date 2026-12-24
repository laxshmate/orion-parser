"""JavaScript AST (ESTree) → property graph, stage J2: scopes, bindings and names (the ``ast`` and ``ref`` layers).

``build_js_graph(source, path=…, goal=…)`` parses one file with the project's own parser and returns a
``networkx.MultiDiGraph`` (docs/specs/javascript-property-graph-spec.md §5, §6).

1. ``_Builder.walk`` goes over the tree once, in source order, without recursion (an explicit stack: long operator
   chains nest deeper than Python's recursion limit).  It makes the nodes, the scopes and their declarations, and
   records every use of a name with the scope it stands in.
2. ``annex_b`` decides which functions declared in blocks also get a ``var`` binding (ES §B.3.2); that needs every
   declaration of the enclosing scopes.
3. ``resolve_uses`` looks every recorded use up in the scope chain and lays the ``ref`` edges.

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
                 "params", "strict")

    def __init__(self, kind, node, parent, func, label, strict):
        self.kind = kind            # global / module / commonjs / function / class or a Block.scope_kind
        self.node = node            # index of the graph node
        self.parent = parent
        self.vars = {}
        self.func = func            # the _Func whose code the scope is in
        self.eval_vars = False      # a sloppy direct eval can add ``var`` bindings here
        self.var_scope = self       # where ``var`` declared here goes
        self.own_arguments = False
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


class _Ctx:
    """Where the walk is: immutable, shared by the siblings of a node."""
    __slots__ = ("scope", "parent", "func", "privates", "qual", "strict", "this")

    def __init__(self, scope, parent, func, privates, qual, strict, this):
        self.scope = scope
        self.parent = parent        # index of the enclosing graph node (ast layer)
        self.func = func
        self.privates = privates    # innermost class scope whose private names are visible
        self.qual = qual            # qualname prefix of what is defined here ("" or "f.<locals>." …)
        self.strict = strict
        self.this = this            # the _Func that ``this`` belongs to

    def but(self, **changes):
        out = _Ctx(self.scope, self.parent, self.func, self.privates, self.qual, self.strict, self.this)
        for key, value in changes.items():
            setattr(out, key, value)
        return out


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
        self.alloc = M.IdAllocator()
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
        self._token_index = None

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

    def ref(self, u, v, access, certainty=M.CERTAIN, **attrs):
        self.edges.append((u, v, {"layer": M.REF, "access": access, "certainty": certainty, **attrs}))

    def numbered(self, func):
        return self.alloc.numbered(self.path, func.qual or "<module>")

    def block(self, span, ctx, role="body", scope_kind=None, **attrs):
        """A Block node; with ``scope_kind`` also its Scope.  Returns the context of what is inside."""
        if scope_kind is not None:
            attrs["scope_kind"] = scope_kind
        parent = self.nodes[ctx.parent]
        depth = parent.get("depth", 0) + 1 if parent["kind"] == M.BLOCK else 1
        node = self.add(M.BLOCK, self.numbered(ctx.func), span, depth=depth, **attrs)
        self.child(ctx.parent, node, role)
        if scope_kind is None:
            return ctx.but(parent=node)
        scope = Scope(scope_kind, node, ctx.scope, ctx.func, self.ids[node].split("::", 1)[1], ctx.strict)
        scope.var_scope = ctx.scope.var_scope
        self.scopes.append(scope)
        return ctx.but(parent=node, scope=scope)

    # -- declarations ----------------------------------------------------------------------------
    def declare(self, scope, name, kind, span=None, site=None, init=False, hoisted=False, init_end=0, **attrs):
        """A binding of ``name`` in ``scope`` (merged with one that is there: ``var`` twice, a parameter and a
        ``var``) and, when ``span`` is given, the place that declares it."""
        var = scope.vars.get(name)
        if var is None:
            var = scope.vars[name] = _Var(name, kind, scope)
            var.init_end = init_end
            var.attrs.update(attrs)
        elif kind in (J.D_VAR, J.D_FUNCTION) and var.kind == J.D_PARAM:
            var.tdz = False         # the body's own: it starts with the parameter's value (V8 checks nothing either)
        elif kind == J.D_FUNCTION:
            if var.kind == J.D_VAR:
                var.kind = kind
        if span is not None:
            var.sites.append((span, site, init, hoisted))
        return var

    def bind_pattern(self, pattern, ctx, kind, scope, init, init_end, access=J.A_WRITE, **attrs):
        """The names of a binding pattern: declared in ``scope`` (``kind``) or, with kind None, written to.
        Default values and computed keys are pushed on the stack (in source order)."""
        out = []                    # work for the stack
        pending = [pattern]
        while pending:
            node = pending.pop()
            if node is None:
                continue
            what = node["type"]
            if what == "Identifier":
                if kind is None:
                    self.use(node, ctx, access, partial=node is not pattern)
                else:
                    self.declare(scope, node["name"], kind, node["range"], ctx.parent, init=init, init_end=init_end,
                                 **attrs)
                    if init and kind == J.D_VAR:
                        self.sites_dynamic.append((ctx.parent, node["name"], ctx.scope, node["range"], ctx.func))
            elif what == "AssignmentPattern":
                name = self.target_name(node["left"], ctx)
                out.append((node["right"], ctx, name))
                pending.append(node["left"])
            elif what == "RestElement":
                pending.append(node["argument"])
            elif what == "ArrayPattern":
                pending.extend(reversed(node["elements"]))
            elif what == "ObjectPattern":
                for prop in reversed(node["properties"]):
                    if prop["type"] == "RestElement":
                        pending.append(prop["argument"])
                        continue
                    if prop["computed"]:
                        out.append((prop["key"], ctx, None))
                    pending.append(prop["value"])
            else:                   # a member expression (assignment patterns only)
                out.append((node, ctx, None))
        out.sort(key=lambda item: item[0]["range"][0], reverse=True)
        self.stack.extend(out)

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
        index = self.add(M.USE, self.numbered(ctx.func), node["range"], name=name, access=access, **attrs)
        self.child(ctx.parent, index, "operand")
        self.uses.append((index, name, ctx.scope, access, node["range"][0], ctx.func))
        return index

    def private_use(self, node, ctx, access):
        name = "#" + node["name"]
        index = self.add(M.USE, self.numbered(ctx.func), node["range"], name=name, access=access, private=True)
        self.child(ctx.parent, index, "member")
        self.private_uses.append((index, name, ctx.privates, access, ctx.func))

    # -- the walk --------------------------------------------------------------------------------
    def build(self):
        tree = self.tree
        strict = self.goal == J.MODULE or _use_strict(tree["body"])
        node = self.add(M.FILE, f"{self.path}::@file", (0, self.map.length16), path=self.file, module=self.path,
                        goal=self.goal, goal_reason=self.goal_reason, strict=strict)
        self.nodes[node]["text"] = self.path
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
        self.make_vars()
        return self.graph()

    def push(self, node, ctx, name=None):
        if node is not None:
            self.stack.append((node, ctx, name))

    def statements(self, body, ctx):
        self.stack.extend((stmt, ctx, None) for stmt in reversed(body))

    def generic(self, node, ctx):
        """The children of a node that neither binds nor names anything, in source order."""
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
        self.stack.extend((child, ctx, None) for child in children)

    def on_identifier(self, node, ctx, _):
        self.use(node, ctx, J.A_READ)

    def on_private(self, node, ctx, _):             # ``#x in obj``
        self.private_use(node, ctx, J.A_READ)

    def on_leaf(self, node, ctx, _):
        pass

    def on_label(self, node, ctx, _):               # LabeledStatement: the label is not a name
        self.push(node["body"], ctx)

    def on_member(self, node, ctx, _, access=J.A_READ):
        prop = node["property"]
        if node["computed"]:
            self.push(prop, ctx)
        elif prop["type"] == "PrivateIdentifier":
            # recorded when the object is done, to keep the numbering in source order
            self.stack.append(({"type": "$private", "node": prop, "access": access, "range": prop["range"]}, ctx, None))
        self.push(node["object"], ctx)

    def on_private_member(self, node, ctx, _):
        self.private_use(node["node"], ctx, node["access"])

    def on_this(self, node, ctx, _):
        self.receiver(node, ctx, J.OPE_THIS)

    def on_super(self, node, ctx, _):
        self.receiver(node, ctx, J.OPE_SUPER)

    def receiver(self, node, ctx, kind, name=None):
        attrs = {"name": name} if name else {}
        index = self.add(M.OPE, self.numbered(ctx.func), node["range"], type=kind, binds_to=self.ids[ctx.this.node],
                         **attrs)
        self.child(ctx.parent, index, "operand")
        if kind == J.OPE_THIS:
            func = ctx.func             # the arrows on the way see their function's ``this``
            while func is not ctx.this:
                self.nodes[func.node]["uses_this"] = True
                func = func.outer
            self.nodes[func.node]["uses_this"] = True

    def on_meta(self, node, ctx, _):
        if node["meta"]["name"] == "import":
            index = self.add(M.OPE, self.numbered(ctx.func), node["range"], type=J.OPE_META, name="import.meta",
                             binds_to=self.ids[0])
            self.child(ctx.parent, index, "operand")
        else:
            self.receiver(node, ctx, J.OPE_META, "new.target")

    def on_unary(self, node, ctx, _):
        argument = node["argument"]
        if argument["type"] == "Identifier" and node["operator"] in ("typeof", "delete"):
            if node["operator"] == "typeof":
                self.use(argument, ctx, J.A_READ, typeof=True)
            else:
                self.use(argument, ctx, J.A_DEL)
            return
        if argument["type"] == "MemberExpression" and node["operator"] == "delete":
            self.on_member(argument, ctx, None, J.A_DEL)
            return
        self.push(argument, ctx)

    def on_update(self, node, ctx, _):
        self.write_target(node["argument"], ctx, J.A_READWRITE)

    def write_target(self, target, ctx, access):
        if target["type"] == "Identifier":
            self.use(target, ctx, access)
        elif target["type"] == "MemberExpression":
            self.on_member(target, ctx, None, access)
        elif target["type"] in ("ArrayPattern", "ObjectPattern"):
            self.bind_pattern(target, ctx, None, None, False, 0)
        else:                       # ``f() = 1`` (Annex B hosts): not a name
            self.push(target, ctx)

    def on_assignment(self, node, ctx, _):
        left, right, operator = node["left"], node["right"], node["operator"]
        name = None
        if operator in ("=", "&&=", "||=", "??="):
            if right["type"] in _ANONYMOUS or right["type"] == "ObjectExpression":
                name = self.target_name(left, ctx)
        self.push(right, ctx, name)
        self.write_target(left, ctx, J.A_WRITE if operator == "=" else J.A_READWRITE)

    def on_call(self, node, ctx, _):
        callee = node["callee"]
        self.stack.extend((arg, ctx, None) for arg in reversed(node["arguments"]))
        if callee["type"] == "Identifier":
            self.use(callee, ctx, J.A_CALL)
            if callee["name"] == "eval":
                if node["type"] == "CallExpression" and not node["optional"]:
                    self.direct_eval(ctx)
                else:
                    self.indirect_eval = True
            elif callee["name"] == "Function":
                self.indirect_eval = True
        elif callee["type"] == "MemberExpression" and not callee["computed"]:
            self.on_member(callee, ctx, None, J.A_CALL)
        else:
            self.push(callee, ctx)

    def direct_eval(self, ctx):
        self.evals.append((ctx.scope, ctx.strict))
        self.nodes[ctx.func.node]["has_direct_eval"] = True

    def on_tagged(self, node, ctx, _):
        self.push(node["quasi"], ctx)
        if node["tag"]["type"] == "Identifier":
            self.use(node["tag"], ctx, J.A_CALL)
        else:
            self.push(node["tag"], ctx)

    # -- objects ---------------------------------------------------------------------------------
    def on_object(self, node, ctx, name):
        inner = ctx.but(qual=f"{ctx.qual}{name or '<object>'}.")
        for prop in reversed(node["properties"]):
            self.stack.append((prop, inner, None))

    def on_property(self, node, ctx, _):
        if node["type"] == "Property" and node["shorthand"]:
            self.push(node["value"], ctx)
            return
        value = node["value"]
        name = self.key_name(node["key"], node["computed"])
        if node["kind"] in ("get", "set") or node["method"]:
            self.function(value, ctx, {"get": J.F_GETTER, "set": J.F_SETTER}.get(node["kind"], J.F_METHOD), name,
                          node["range"], computed=node["computed"], role="member")
        else:
            if name == "__proto__" and not node["computed"]:
                name = None             # sets the prototype: no property, no name (ES §B.3.1)
            self.push(value, ctx, name)
        if node["computed"]:
            self.push(node["key"], ctx)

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
            outer = self.block(node["range"], ctx, role="value", scope_kind=J.S_FN_NAME)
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

    def function(self, node, ctx, kind, name, span, declared=False, role="value", computed=False, static=False):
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
            simple_params=all(p["type"] == "Identifier" for p in params))
        self.child(ctx.parent, index, role)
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
            self.push(body, self.function_body(body, inner, separate) if separate else inner)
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
        before = set(ctx.scope.vars)
        self.bind_pattern(node, ctx, J.D_PARAM, ctx.scope, True, end, **attrs)
        if not item["simple"]:
            for name in ctx.scope.vars.keys() - before:
                ctx.scope.vars[name].tdz = True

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
                                         for m in members))
        self.child(ctx.parent, index, "value")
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
        inner = ctx.but(scope=scope, parent=index, privates=scope, qual=qual + ".", strict=True)
        for member in reversed(members):
            self.stack.append((member, inner, None))
        if node["superClass"] is not None:      # evaluated inside the class's scope, but its #names are outside
            self.push(node["superClass"], inner.but(privates=ctx.privates))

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
            self.push(key, ctx)

    def on_field(self, node, ctx, _):
        key, value, static = node["key"], node["value"], node["static"]
        name = self.key_name(key, node["computed"])
        if value is not None:
            label = f"{'static ' if static else ''}<field {name}>"
            inner = self.initializer(value["range"], ctx, J.F_FIELD, label, name, static)
            self.push(value, inner, name if value["type"] in _ANONYMOUS else None)
        if key["type"] == "PrivateIdentifier" and not node["computed"]:
            self.declare_private(key, ctx, "field", static, ctx.parent)
        elif node["computed"]:
            self.push(key, ctx)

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
                         simple_params=True)
        self.child(ctx.parent, index, "member")
        func = _Func(index, qual, False, ctx.func)
        scope = Scope("function", index, ctx.scope, func, qual, True)
        func.scope = scope
        self.scopes.append(scope)
        return _Ctx(scope, index, func, ctx.privates, qual + ".<locals>.", True, func)

    # -- statements ------------------------------------------------------------------------------
    def on_block(self, node, ctx, _):
        self.statements(node["body"], self.block(node["range"], ctx, scope_kind=J.S_BLOCK))

    def on_if(self, node, ctx, _):
        for part in (node["alternate"], node["consequent"]):
            if part is not None:
                self.push(part, ctx, "if" if part["type"] == "FunctionDeclaration" else None)
        self.push(node["test"], ctx)

    def on_variables(self, node, ctx, _, loop=None):
        kind = node["kind"]
        scope = ctx.scope.var_scope if kind == "var" else ctx.scope
        attrs = {}
        if ctx.scope.kind == J.S_FOR and kind != "var" and loop is not None and (loop != "for" or kind == "let"):
            attrs["per_iteration"] = True
        for item in reversed(node["declarations"]):
            # a separate item for each declarator, to keep source order
            self.stack.append(({"type": "$declarator", "node": item, "kind": kind, "scope": scope, "attrs": attrs,
                                "loop": loop, "range": item["range"]}, ctx, None))

    def on_declarator(self, item, ctx, _):
        node, kind, loop = item["node"], item["kind"], item["loop"]
        init = node["init"]
        head = isinstance(loop, tuple)              # for-in / for-of: initialized by the loop
        end = loop[0] if head else node["range"][1]
        if init is not None:
            self.push(init, ctx, self.target_name(node["id"], ctx))
        self.bind_pattern(node["id"], ctx, kind, item["scope"], init is not None or head, end, **item["attrs"])

    def on_for(self, node, ctx, _):
        init = node["init"]
        if init is not None and init["type"] == "VariableDeclaration" and init["kind"] != "var":
            ctx = self.block(node["range"], ctx, scope_kind=J.S_FOR)
        self.push(node["body"], ctx)
        self.push(node["update"], ctx)
        self.push(node["test"], ctx)
        if init is not None:
            if init["type"] == "VariableDeclaration":
                self.on_variables(init, ctx, None, "for")
            else:
                self.push(init, ctx)

    def on_for_each(self, node, ctx, _):
        left = node["left"]
        declares = left["type"] == "VariableDeclaration"
        if declares and left["kind"] != "var":
            ctx = self.block(node["range"], ctx, scope_kind=J.S_FOR)
        self.push(node["body"], ctx)
        self.push(node["right"], ctx)
        if declares:
            self.on_variables(left, ctx, None, (node["right"]["range"][1],))
        else:
            self.write_target(left, ctx, J.A_WRITE)

    def on_switch(self, node, ctx, _):
        inner = self.block((node["discriminant"]["range"][1], node["range"][1]), ctx, scope_kind=J.S_SWITCH)
        self.stack.extend((case, inner, None) for case in reversed(node["cases"]))
        self.push(node["discriminant"], ctx)

    def on_case(self, node, ctx, _):
        self.statements(node["consequent"], ctx)
        self.push(node["test"], ctx)

    def on_catch(self, node, ctx, _):
        param = node["param"]
        if param is None:
            self.push(node["body"], ctx)
            return
        simple = param["type"] == "Identifier"
        ctx = self.block(node["range"], ctx, role="body", scope_kind=J.S_CATCH, simple_param=simple)
        self.push(node["body"], ctx)
        self.bind_pattern(param, ctx, J.D_CATCH, ctx.scope, True, param["range"][1])
        for var in ctx.scope.vars.values():
            var.simple_catch = simple
            var.tdz = not simple

    def on_with(self, node, ctx, _):
        inner = self.block(node["body"]["range"], ctx, scope_kind=J.S_WITH)
        self.push(node["body"], inner)
        self.push(node["object"], ctx)

    # -- modules ---------------------------------------------------------------------------------
    def on_import(self, node, ctx, _):
        module = node["source"]["value"]
        for spec in node["specifiers"]:
            local = spec["local"]
            if spec["type"] == "ImportSpecifier":
                imported = self.key_name(spec["imported"], False)
            else:
                imported = "default" if spec["type"] == "ImportDefaultSpecifier" else "*"
            var = self.declare(ctx.scope, local["name"], J.D_IMPORT, local["range"], ctx.parent, init=True, hoisted=True,
                               init_end=self.map.length16 + 1, imported=imported, module=module)
            var.tdz = imported != "*"       # a namespace object exists before the module runs

    def on_export_named(self, node, ctx, _):
        if node["declaration"] is not None:
            self.push(node["declaration"], ctx)
        elif node["source"] is None:
            for spec in node["specifiers"]:
                if spec["local"]["type"] == "Identifier":
                    self.use(spec["local"], ctx, J.A_READ, export=True)

    def on_export_default(self, node, ctx, _):
        declaration = node["declaration"]
        if declaration["type"] in ("FunctionDeclaration", "ClassDeclaration"):
            self.push(declaration, ctx, "default")
            return
        self.declare(ctx.scope, J.DEFAULT_EXPORT, J.D_DEFAULT, node["range"], ctx.parent, init=True,
                     init_end=node["range"][1])
        self.push(declaration, ctx, "default" if declaration["type"] in _ANONYMOUS else None)

    handlers = {
        "Identifier": on_identifier, "PrivateIdentifier": on_private, "Literal": on_leaf, "TemplateElement": on_leaf,
        "BreakStatement": on_leaf, "ContinueStatement": on_leaf, "DebuggerStatement": on_leaf,
        "EmptyStatement": on_leaf, "ExportAllDeclaration": on_leaf, "LabeledStatement": on_label,
        "MemberExpression": on_member, "$private": on_private_member, "ThisExpression": on_this, "Super": on_super,
        "MetaProperty": on_meta, "UnaryExpression": on_unary, "UpdateExpression": on_update,
        "AssignmentExpression": on_assignment, "CallExpression": on_call, "NewExpression": on_call,
        "TaggedTemplateExpression": on_tagged, "ObjectExpression": on_object, "Property": on_property,
        "FunctionExpression": on_function_expression, "ArrowFunctionExpression": on_function_expression,
        "FunctionDeclaration": on_function_declaration, "$param": on_param, "ClassDeclaration": on_class,
        "ClassExpression": on_class, "MethodDefinition": on_method, "PropertyDefinition": on_field,
        "StaticBlock": on_static_block, "BlockStatement": on_block, "IfStatement": on_if,
        "VariableDeclaration": on_variables, "$declarator": on_declarator, "ForStatement": on_for,
        "ForInStatement": on_for_each, "ForOfStatement": on_for_each, "SwitchStatement": on_switch,
        "SwitchCase": on_case, "CatchClause": on_catch, "WithStatement": on_with, "ImportDeclaration": on_import,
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
        if own is not None and own.kind in _LEXICAL | {J.D_PARAM, J.D_IMPORT}:
            return True
        params = target.params.vars.get(name) if target.params is not None else None
        return params is not None and params.kind == J.D_PARAM

    def arguments_of(self, scope):
        """The ``arguments`` object of a function (made for the functions that use it)."""
        var = scope.vars.get("arguments")
        if var is None:
            var = self.declare(scope, "arguments", J.D_ARGUMENTS)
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
            while scope is not None:
                for var in scope.vars.values():
                    var.written_by_eval = var.kind != J.D_PRIVATE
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
                continue
            self.lay(node, var, access, func, dynamic)
            if var.kind == J.D_ARGUMENTS:
                self.nodes[var.scope.node]["uses_arguments"] = True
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
                self.lay(parent, var, J.A_WRITE, func, dynamic, range=list(span))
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
        if kind == J.D_PARAM and scope.vars.get("arguments") is not None and not scope.strict \
                and scope.vars["arguments"].kind == J.D_ARGUMENTS and self.nodes[scope.node]["simple_params"]:
            attrs["aliased_by_arguments"] = True
        var.node = self.add(M.VAR, self.alloc.scoped(self.path, f"{scope.label}:{var.name}"), span, name=var.name,
                            role=role, decl_kind=kind, scope=self.ids[scope.node],
                            mutable=kind not in J.IMMUTABLE_KINDS, captured=var.captured, **attrs)
        self.child(scope.node, var.node, "decl" if var.sites and var.sites[0][1] is not None else J.R_SYMBOL)
        for site_span, site, init, hoisted in var.sites:
            if site is None:
                continue
            extra = {"hoisted": True} if hoisted else {}
            self.ref(site, var.node, J.A_BIND, range=list(site_span), init=init, **extra)

    def graph(self):
        g = nx.MultiDiGraph()
        g.graph.update(language="javascript", schema=J.JS_GRAPH_SCHEMA_VERSION, file=self.file, goal=self.goal)
        if self.indirect_eval:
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
    """The ESTree form (positions, tokens) of a file.  ``commonjs`` is read as a script for now: a ``return`` or
    ``new.target`` at the top level is refused until the parser knows the goal (stage J1)."""
    from ..languages.javascript.pipeline import JavaScriptModulePipeline, JavaScriptPipeline

    pipeline = JavaScriptModulePipeline() if goal == J.MODULE else JavaScriptPipeline()
    pipeline.ast_shape = "estree"
    return pipeline.parse(source)


def build_js_graph(source, *, path="<input>", goal=J.SCRIPT, goal_reason="option", tree=None):
    """The property graph of one JavaScript file (§5, §6): ``ast`` and ``ref`` layers.

    ``goal``: ``script`` / ``module`` / ``commonjs``.  ``tree``: its ESTree form when the caller has parsed it
    already (with ``range`` and ``tokens``).  A syntax error raises the parser's ValueError.
    """
    if goal not in J.GOALS:
        raise ValueError(f"unknown goal {goal!r}")
    if tree is None:
        tree = parse_js(source, goal)
    return _Builder(source, path, goal, goal_reason, tree).build()
