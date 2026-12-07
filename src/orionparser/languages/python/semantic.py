"""The errors CPython raises after parsing: its symtable and compiler stages (audit L3).

``check(tree, positions, text)`` → ``[(line, col, message)]`` (``col`` 0-based, like the parser's
errors), in source order.  The tree is not changed; ``ParseResult.errors`` gets these with the kind
``semantic`` and ``success`` is False.  The rules (messages as CPython 3.13 words them):

* ``return`` / ``yield`` / ``await`` outside a function, ``yield`` inside a comprehension,
  ``yield from`` inside an async function, ``await`` / ``async for`` / ``async with`` / an async
  comprehension outside an async function;
* ``break`` outside a loop, ``continue`` not properly in a loop (a def / class body ends the loop);
* assigning to or deleting ``__debug__`` (names, attributes, parameters, imports, targets);
* ``global`` / ``nonlocal``: a parameter, used / assigned / annotated before the declaration,
  ``nonlocal`` at module level, without a binding in an enclosing function, both ``nonlocal`` and
  ``global``;
* a keyword argument repeated in one call;
* ``yield`` / ``await`` / ``:=`` inside a TypeVar bound / constraint / default, a TypeVarTuple /
  ParamSpec default, a type alias, or the definition of a generic (the bases of a generic class, the
  annotations and defaults of a generic function).
"""
from __future__ import annotations

import bisect

FUNCTIONS = ("FunctionDef", "AsyncFunctionDef")
COMPREHENSIONS = {"ListComp": "list comprehension", "SetComp": "set comprehension",
                  "DictComp": "dict comprehension", "GeneratorExp": "generator expression"}
LOOPS = ("For", "AsyncFor", "While")


class _Scope:
    def __init__(self, kind, node, parent, is_async=False):
        self.kind = kind              # module / class / function / lambda / comprehension / typeparams
        self.node = node
        self.parent = parent
        self.is_async = is_async
        self.events = []              # (offset, what, name, node): use / assign / annot / param / global / nonlocal
        self.bound = set()


class _Checker:
    def __init__(self, positions, text):
        self.positions = positions
        self.starts = [0]
        for index, char in enumerate(text):
            if char == "\n":
                self.starts.append(index + 1)
        self.errors = []
        self.scopes = []

    # -- helpers --------------------------------------------------------------------------------
    def offset(self, node):
        span = self.positions.get(id(node)) if isinstance(node, (dict, list)) else None
        return span[0] if span else None

    def error(self, node, message, fallback=None):
        offset = self.offset(node)
        if offset is None and fallback is not None:
            offset = self.offset(fallback)
        if offset is None:
            line = node.get("_line", 1) if isinstance(node, dict) else 1
            self.errors.append((line, 0, message, -1))
            return
        line = bisect.bisect_right(self.starts, offset)
        self.errors.append((line, offset - self.starts[line - 1], message, offset))

    def function_scope(self, scope):
        """The scope ``return`` / ``yield`` belong to (comprehensions are transparent for yield checks)."""
        while scope is not None and scope.kind == "comprehension":
            scope = scope.parent
        return scope

    # -- the walk --------------------------------------------------------------------------------
    def run(self, tree):
        module = _Scope("module", tree, None)
        self.scopes.append(module)
        self.future_imports(tree.get("body"))
        self.body(tree.get("body") or [], module, loop=False)
        for scope in self.scopes:
            self.declarations(scope)
        self.errors.sort(key=lambda e: (e[3] if e[3] >= 0 else 1 << 60))
        return [(line, col, message) for line, col, message, _ in self.errors]

    def body(self, stmts, scope, loop):
        for stmt in stmts or ():
            self.stmt(stmt, scope, loop)

    def future_imports(self, body):
        """``from __future__ import`` only at the top of the module (after the docstring and other future
        imports), and only features Python knows."""
        import __future__
        top = True
        for index, stmt in enumerate(body or ()):
            if not isinstance(stmt, dict):
                continue
            kind = stmt.get("type")
            is_doc = index == 0 and kind == "Expr" and isinstance(stmt.get("value"), dict) and \
                stmt["value"].get("type") == "Str" and "parts" not in stmt["value"]
            if kind == "ImportFrom" and stmt.get("module") == "__future__" and not stmt.get("level"):
                if not top:
                    self.error(stmt, "from __future__ imports must occur at the beginning of the file")
                for alias in stmt.get("names") or ():
                    name = alias.get("name")
                    if name == "braces":
                        self.error(stmt, "not a chance")
                    elif name not in __future__.all_feature_names:
                        self.error(stmt, f"future feature {name} is not defined")
            elif not is_doc:
                top = False

    def stmt(self, s, scope, loop):
        if not isinstance(s, dict):
            return
        kind = s.get("type")
        if kind in ("Yield", "YieldFrom", "Await"):          # a bare `yield` statement
            self.expr(s, scope)
            return
        if kind in FUNCTIONS:
            self.function(s, scope, is_async=kind == "AsyncFunctionDef")
            return
        if kind == "ClassDef":
            self.classdef(s, scope)
            return
        if kind == "Return":
            if self.function_scope(scope).kind not in ("function", "lambda"):
                self.error(s, "'return' outside function")
            self.expr(s.get("value"), scope)
            return
        if kind == "Break":
            if not loop:
                self.error(s, "'break' outside loop")
            return
        if kind == "Continue":
            if not loop:
                self.error(s, "'continue' not properly in loop")
            return
        if kind in ("Global", "Nonlocal"):
            if kind == "Nonlocal" and scope.kind == "module":
                self.error(s, "nonlocal declaration not allowed at module level")
            for name in s.get("names") or ():
                scope.events.append((self.offset(s) or 0, kind.lower(), name, s))
            return
        if kind in ("AsyncFor", "AsyncWith") and not self.in_async(scope):
            self.error(s, f"'{'async for' if kind == 'AsyncFor' else 'async with'}' outside async function")
        if kind in ("Import", "ImportFrom"):
            for alias in s.get("names") or ():
                name = alias.get("alias") or (alias.get("name") or "").split(".")[0]
                if name == "__debug__":
                    self.error(s, "cannot assign to __debug__")
                if name != "*":
                    scope.events.append((self.offset(s) or 0, "assign", name, s))
            return
        # targets
        for key, verb in (("target", "assign"),):
            if kind in ("Assign", "AugAssign", "AnnAssign", "For", "AsyncFor", "Delete") and s.get(key) is not None:
                self.target(s[key], scope, delete=kind == "Delete", annotated=kind == "AnnAssign" and s.get("simple"))
        if kind in ("With", "AsyncWith"):
            for item in s.get("items") or ():
                self.expr(item.get("context"), scope)
                if item.get("alias") is not None:
                    self.target(item["alias"], scope)
        if kind == "Try" or kind == "TryStar":
            for handler in s.get("handlers") or ():
                self.expr(handler.get("exc_type"), scope)
                if handler.get("name"):
                    if handler["name"] == "__debug__":
                        self.error(handler, "cannot assign to __debug__")
                    scope.events.append((self.offset(handler) or 0, "assign", handler["name"], handler))
                self.body(handler.get("body"), scope, loop)
        if kind == "TypeAlias":
            name = s.get("name_node") or {}
            if s.get("name") == "__debug__":
                self.error(name, "cannot assign to __debug__", s)
            scope.events.append((self.offset(s) or 0, "assign", s.get("name"), s))
            self.type_params(s.get("type_params"), scope)
            self.forbidden(s.get("value"), "a type alias")
            self.expr(s.get("value"), scope)
            return
        if kind == "Match":
            self.expr(s.get("subject"), scope)
            for case in s.get("cases") or ():
                self.pattern(case.get("pattern"), scope)
                self.expr(case.get("guard"), scope)
                self.body(case.get("body"), scope, loop)
            return
        # everything else: expressions, then nested statement lists
        inner_loop = loop or kind in LOOPS
        for key, value in s.items():
            if key.startswith("_") or key in ("target", "type", "handlers", "items"):
                continue
            if key in ("body", "orelse", "finalbody"):
                self.body(value, scope, inner_loop if key == "body" else (loop if kind in LOOPS else inner_loop))
            elif isinstance(value, (dict, list)):
                self.expr(value, scope)

    @staticmethod
    def in_generator_expression(scope):
        while scope is not None and scope.kind == "comprehension":
            if scope.node.get("type") == "GeneratorExp":
                return True
            scope = scope.parent
        return False

    def in_async(self, scope):
        scope = self.function_scope(scope)
        return scope is not None and scope.kind == "function" and scope.is_async

    def target(self, node, scope, delete=False, annotated=False):
        stack = [node]
        while stack:
            item = stack.pop()
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "Name":
                if item.get("id") == "__debug__":
                    self.error(item, "cannot delete __debug__" if delete else "cannot assign to __debug__")
                scope.events.append((self.offset(item) or 0, "annot" if annotated else "assign", item.get("id"), item))
            elif kind == "Attribute":
                if item.get("attr") == "__debug__":
                    self.error(item, "cannot delete __debug__" if delete else "cannot assign to __debug__")
                self.expr(item.get("value"), scope)
            elif kind in ("Tuple", "List"):
                stack.extend(reversed(item.get("elts") or []))
            elif kind == "Starred":
                stack.append(item.get("value"))
            else:
                self.expr(item, scope)

    def params(self, params, scope, outer, generic):
        for param in params or ():
            if not isinstance(param, dict):
                continue
            name = (param.get("name") or "").lstrip("*")
            if name == "__debug__":
                self.error(param, "cannot assign to __debug__")
            if name and name != "/":
                scope.events.append((-1, "param", name, param))
            for key in ("annotation", "default"):
                value = param.get(key)
                if value is not None:
                    if generic:
                        self.forbidden(value, "the definition of a generic")
                    self.expr(value, outer)

    def function(self, s, scope, is_async):
        for deco in s.get("decorators") or ():
            self.expr(deco, scope)
        if s.get("name") == "__debug__":
            self.error(s, "cannot assign to __debug__")
        scope.events.append((self.offset(s) or 0, "assign", s.get("name"), s))
        generic = bool(s.get("type_params"))
        if generic:
            self.type_params(s.get("type_params"), scope)
        inner = _Scope("function", s, scope, is_async)
        self.scopes.append(inner)
        self.params(s.get("params"), inner, scope, generic)
        if s.get("returns") is not None:
            if generic:
                self.forbidden(s["returns"], "the definition of a generic")
            self.expr(s["returns"], scope)
        self.body(s.get("body"), inner, loop=False)

    def classdef(self, s, scope):
        for deco in s.get("decorators") or ():
            self.expr(deco, scope)
        if s.get("name") == "__debug__":
            self.error(s, "cannot assign to __debug__")
        scope.events.append((self.offset(s) or 0, "assign", s.get("name"), s))
        generic = bool(s.get("type_params"))
        if generic:
            self.type_params(s.get("type_params"), scope)
        for base in s.get("bases") or ():
            value = base.get("value") if isinstance(base, dict) and base.get("type") == "keyword" else base
            if generic:
                self.forbidden(value, "the definition of a generic")
            self.expr(value, scope)
        inner = _Scope("class", s, scope)
        self.scopes.append(inner)
        self.body(s.get("body"), inner, loop=False)

    def type_params(self, params, scope):
        for param in params or ():
            if not isinstance(param, dict):
                continue
            kind = param.get("type")
            bound = param.get("bound")
            if bound is not None:
                what = "TypeVar constraint" if isinstance(bound, dict) and bound.get("type") == "Tuple" and \
                    bound.get("_paren") else "TypeVar bound"
                self.forbidden(bound, what)
            if param.get("default") is not None:
                self.forbidden(param["default"], f"{kind} default")

    def forbidden(self, node, where):
        """yield / await / := inside a type-parameter scope."""
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
                continue
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind in ("Yield", "YieldFrom"):
                self.error(item, f"yield expression cannot be used within {self._article(where)}")
            elif kind == "Await":
                self.error(item, f"await expression cannot be used within {self._article(where)}")
            elif kind == "NamedExpr":
                self.error(item, f"named expression cannot be used within {self._article(where)}")
            if kind in ("Lambda",) + tuple(COMPREHENSIONS):
                continue
            stack.extend(v for k, v in item.items() if not k.startswith("_") and isinstance(v, (dict, list)))

    @staticmethod
    def _article(where):
        return where if where.startswith(("a ", "the ")) else f"a {where}"

    def pattern(self, node, scope):
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                for key in ("name", "rest"):
                    value = item.get(key)
                    if isinstance(value, str) and item.get("type", "").startswith("Match"):
                        scope.events.append((self.offset(item) or 0, "assign", value, item))
                stack.extend(v for k, v in item.items() if not k.startswith("_") and isinstance(v, (dict, list)))

    def expr(self, node, scope):
        stack = [(node, scope)]
        while stack:
            item, current = stack.pop()
            if isinstance(item, list):
                stack.extend((v, current) for v in reversed(item))
                continue
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "Name":
                if item.get("ctx") in ("Store", "Del"):
                    self.target(item, current, delete=item.get("ctx") == "Del")
                else:
                    current.events.append((self.offset(item) or 0, "use", item.get("id"), item))
                continue
            if kind == "NamedExpr":
                target = item.get("target")
                owner = current
                while owner.kind == "comprehension":
                    owner = owner.parent          # := binds in the enclosing function
                self.target(target, owner)
                stack.append((item.get("value"), current))
                continue
            if kind in ("Yield", "YieldFrom", "Await"):
                owner = self.function_scope(current)
                word = {"Yield": "yield", "YieldFrom": "yield from", "Await": "await"}[kind]
                if current.kind == "comprehension" and kind != "Await":
                    comp = current.node.get("type")
                    self.error(item, f"'yield' inside {COMPREHENSIONS.get(comp, 'comprehension')}")
                elif owner.kind not in ("function", "lambda"):
                    self.error(item, f"'{word}' outside function")
                elif kind == "Await" and not (owner.kind == "function" and owner.is_async):
                    if owner.kind != "lambda" and not self.in_generator_expression(current):
                        # (an await inside a generator expression makes it an async generator: allowed)
                        self.error(item, "'await' outside async function")
                elif kind == "YieldFrom" and owner.kind == "function" and owner.is_async:
                    self.error(item, "'yield from' inside async function")
                stack.append((item.get("value"), current))
                continue
            if kind == "Lambda":
                inner = _Scope("lambda", item, current)
                self.scopes.append(inner)
                for param in item.get("params") or ():
                    if isinstance(param, dict):
                        name = (param.get("name") or "").lstrip("*")
                        if name == "__debug__":
                            self.error(param, "cannot assign to __debug__")
                        if name:
                            inner.events.append((-1, "param", name, param))
                        if param.get("default") is not None:
                            stack.append((param["default"], current))
                stack.append((item.get("body"), inner))
                continue
            if kind in COMPREHENSIONS:
                generators = item.get("generators") or []
                inner = _Scope("comprehension", item, current)
                self.scopes.append(inner)
                if any(g.get("is_async") for g in generators if isinstance(g, dict)) and not self.in_async(current) \
                        and kind != "GeneratorExp":
                    self.error(item, "asynchronous comprehension outside of an asynchronous function")
                for index, gen in enumerate(generators):
                    if not isinstance(gen, dict):
                        continue
                    stack.append((gen.get("iter"), current if index == 0 else inner))
                    self.target(gen.get("target"), inner)
                    stack.extend((cond, inner) for cond in gen.get("ifs") or ())
                for key in ("elt", "key", "value"):
                    if item.get(key) is not None:
                        stack.append((item[key], inner))
                continue
            if kind == "Call":
                seen = set()
                for arg in item.get("args") or ():
                    if isinstance(arg, dict) and arg.get("type") == "keyword" and arg.get("arg"):
                        if arg["arg"] == "__debug__":
                            self.error(arg, "cannot assign to __debug__")
                        if arg["arg"] in seen:
                            self.error(arg, f"keyword argument repeated: {arg['arg']}")
                        seen.add(arg["arg"])
            if kind == "Attribute" and item.get("ctx") in ("Store", "Del") and item.get("attr") == "__debug__":
                self.error(item, "cannot delete __debug__" if item.get("ctx") == "Del" else "cannot assign to __debug__")
            stack.extend((v, current) for k, v in reversed(list(item.items()))
                         if not k.startswith("_") and isinstance(v, (dict, list)))

    # -- global / nonlocal ------------------------------------------------------------------------
    def declarations(self, scope):
        if scope.kind not in ("module", "class", "function", "lambda"):
            return
        events = sorted(scope.events, key=lambda e: e[0])
        params = {name for _, what, name, _ in events if what == "param"}
        declared = {}
        for offset, what, name, node in events:
            if what in ("global", "nonlocal"):
                other = declared.get(name)
                if other is not None and other[0] != what:
                    self.error(other[1], f"name '{name}' is nonlocal and global")   # at the first one
                    continue
                declared[name] = (what, node)
                before = [w for o, w, n, _ in events if n == name and 0 <= o < offset and w in ("use", "assign", "annot")]
                if name in params:
                    self.error(node, f"name '{name}' is parameter and {what}")
                elif "use" in before:
                    self.error(node, f"name '{name}' is used prior to {what} declaration")
                elif "annot" in before:
                    self.error(node, f"annotated name '{name}' can't be {what}")
                elif "assign" in before:
                    self.error(node, f"name '{name}' is assigned to before {what} declaration")
                elif what == "nonlocal" and scope.kind != "module" and not self.enclosing_binds(scope, name):
                    self.error(node, f"no binding for nonlocal '{name}' found")
            elif what == "annot" and name in declared:
                self.error(node, f"annotated name '{name}' can't be {declared[name][0]}")

    def enclosing_binds(self, scope, name):
        """A function scope around ``scope`` binds ``name`` (class scopes are skipped)."""
        current = scope.parent
        crossed_class = False
        while current is not None:
            if current.kind == "class":
                crossed_class = True
                if name == "__class__" and scope.kind == "function":
                    return True              # the implicit cell of a method's class
            if current.kind in ("function", "lambda"):
                if name == "__class__" and current.kind == "function" and current.parent is not None                         and current.parent.kind == "class":
                    return True              # a method: the implicit __class__ cell
                kinds = {w for _, w, n, _ in current.events if n == name}
                if "global" in kinds:
                    return False
                if kinds & {"assign", "param", "nonlocal", "annot"}:
                    return True
            current = current.parent
        return False


def check(tree, positions, text):
    if tree is None:
        return []
    return _Checker(positions or {}, text or "").run(tree)
