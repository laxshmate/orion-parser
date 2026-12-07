"""Run-time rewrites of a module's namespace (python-property-graph-spec.md §14.7).

A call ``f()`` to a module-level ``def f`` is only ``direct`` when nothing can rebind ``f`` behind the
static bindings.  ``scan(tree, module)`` finds what can:

* a star import (``from m import *``), wherever it is: it may bind any public name;
* ``globals()`` / ``vars()`` (no argument) / ``locals()`` at module level: a subscript store or ``del``
  (``globals()["f"] = g``: that name, else every name), a mutating method (``update``, ``setdefault``,
  ``pop``, ``popitem``, ``clear``, ``__setitem__``, ``__delitem__``), or the dict passed to any call;
* the module object (``sys.modules[__name__]``, a name assigned from it, an ``import`` of the module
  itself): ``setattr`` / ``delattr`` (the name when it is a string literal), an attribute store or
  ``del``, its ``__dict__``;
* ``exec`` / ``eval`` (unless given a namespace that is not the module's), ``__import__``,
  ``importlib.import_module`` in a package's ``__init__`` (binds the submodule's name),
  ``importlib.reload`` / ``reload``.

The result: ``{"reasons": [text, …], "names": {name: reason}, "all": reason or None}``.
"""
from __future__ import annotations

NAMESPACE_CALLS = ("globals", "vars", "locals")
MUTATORS = frozenset({"update", "setdefault", "pop", "popitem", "clear", "__setitem__", "__delitem__"})
SCOPES = ("FunctionDef", "AsyncFunctionDef", "Lambda")


def _spelling(node):
    parts = []
    while isinstance(node, dict) and node.get("type") == "Attribute":
        parts.append(node.get("attr", ""))
        node = node.get("value")
    if isinstance(node, dict) and node.get("type") == "Name":
        parts.append(node.get("id", ""))
        return ".".join(reversed(parts))
    return None


def _literal(node):
    if isinstance(node, dict) and node.get("type") == "Str" and "parts" not in node and not node.get("bytes"):
        return node.get("s")
    return None


class _Scan:
    def __init__(self, module, is_package):
        self.module = module or ""
        self.is_package = is_package
        self.names = {}
        self.all = None
        self.reasons = []
        self.aliases = set()          # names bound to this module's object

    def note(self, name, reason, line):
        text = f"{reason} ({line} 行)" if line else reason
        if text not in self.reasons:
            self.reasons.append(text)
        if name is None:
            if self.all is None:
                self.all = text
        else:
            self.names.setdefault(name, text)

    # -- what an expression is ---------------------------------------------------------------
    def is_namespace(self, node, in_function):
        """``globals()`` / ``vars()`` / module-level ``locals()`` / ``<module>.__dict__`` / ``vars(<module>)``."""
        if not isinstance(node, dict):
            return False
        if node.get("type") == "Call" and isinstance(node.get("func"), dict) and node["func"].get("type") == "Name":
            name = node["func"].get("id")
            args = node.get("args") or []
            if name == "globals" and not args:
                return True
            if name == "vars" and not args:
                return not in_function
            if name == "locals" and not args:
                return not in_function
            if name == "vars" and len(args) == 1 and self.is_module(args[0]):
                return True
        if node.get("type") == "Attribute" and node.get("attr") == "__dict__" and self.is_module(node.get("value")):
            return True
        return False

    def is_module(self, node):
        """This module's object: ``sys.modules[__name__]`` (or the module's own name), an alias of it."""
        if not isinstance(node, dict):
            return False
        if node.get("type") == "Name" and node.get("id") in self.aliases:
            return True
        if node.get("type") == "Subscript" and _spelling(node.get("value")) == "sys.modules":
            key = node.get("slice")
            if _spelling(key) in ("__name__", "__spec__.name"):
                return True
            literal = _literal(key)
            return literal is not None and literal == self.module
        return False

    # -- the walk ----------------------------------------------------------------------------
    def run(self, tree):
        # first pass: names bound to the module object (x = sys.modules[__name__]; import <self> as x)
        for node, _ in _walk(tree):
            kind = node.get("type")
            if kind == "Assign":
                for target in _targets(node):
                    if isinstance(target, dict) and target.get("type") == "Name" and self.is_module(node.get("value")):
                        self.aliases.add(target.get("id"))
            elif kind == "Import" and self.module:
                for alias in node.get("names") or ():
                    if alias.get("name") == self.module and alias.get("alias"):
                        self.aliases.add(alias["alias"])
                    elif alias.get("name") == self.module and "." not in self.module:
                        self.aliases.add(self.module)
        for node, in_function in _walk(tree):
            kind = node.get("type")
            line = node.get("_line", 0)
            if kind == "ImportFrom":
                if any(alias.get("name") == "*" for alias in node.get("names") or ()):
                    self.note(None, f"スター import (from {node.get('module') or '.'} import *)", line)
            elif kind in ("Assign", "AugAssign", "AnnAssign", "Delete"):
                verb = "del" if kind == "Delete" else "代入"
                for target in _targets(node):
                    self.store(target, in_function, verb, line)
            elif kind in ("For", "AsyncFor", "With", "AsyncWith"):
                for target in _targets(node):
                    self.store(target, in_function, "代入", line)
            elif kind == "Call":
                self.call(node, in_function, line)
        return {"reasons": self.reasons, "names": self.names, "all": self.all}

    def store(self, target, in_function, verb, line):
        stack = [target]
        while stack:
            item = stack.pop()
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind in ("Tuple", "List"):
                stack.extend(item.get("elts") or ())
            elif kind == "Starred":
                stack.append(item.get("value"))
            elif kind == "Subscript" and self.is_namespace(item.get("value"), in_function):
                name = _literal(item.get("slice"))
                self.note(name, f"globals() への添字の{verb}", line)
            elif kind == "Attribute" and self.is_module(item.get("value")):
                self.note(item.get("attr"), f"モジュールオブジェクトの属性への{verb}", line)

    def call(self, node, in_function, line):
        func = node.get("func")
        args = node.get("args") or []
        spelling = _spelling(func)
        # a namespace dict handed to any call (exec(code, globals()), f(globals()) ...)
        for arg in args + [k.get("value") for k in node.get("keywords") or () if isinstance(k, dict)]:
            if self.is_namespace(arg, in_function) and spelling not in ("len", "dict", "list", "sorted", "iter",
                                                                         "print", "repr", "id", "type"):
                self.note(None, f"globals() を {spelling or '関数'} に渡す", line)
        if isinstance(func, dict) and func.get("type") == "Attribute" and self.is_namespace(func.get("value"), in_function) \
                and func.get("attr") in MUTATORS:
            key = _literal(args[0]) if args and func.get("attr") in ("setdefault", "pop", "__setitem__", "__delitem__") else None
            self.note(key, f"globals().{func.get('attr')}()", line)
        if spelling in ("setattr", "delattr") and args and self.is_module(args[0]):
            self.note(_literal(args[1]) if len(args) > 1 else None, f"{spelling} をモジュールオブジェクトに", line)
        elif spelling in ("exec", "eval"):
            if len(args) >= 2 and not self.is_namespace(args[1], in_function) and not (
                    len(args) >= 3 and self.is_namespace(args[2], in_function)):
                return          # an explicit namespace that is not the module's
            self.note(None, f"{spelling}()", line)
        elif spelling == "__import__":
            self.note(None, "__import__()", line)
        elif spelling in ("importlib.reload", "reload"):
            self.note(None, f"{spelling}()", line)
        elif spelling in ("importlib.import_module", "import_module") and self.is_package:
            self.note(None, "パッケージの __init__ での import_module() (部分モジュールの名前を束縛する)", line)


def _targets(node):
    out = []
    for key in ("target", "targets"):
        value = node.get(key)
        if isinstance(value, list):
            out.extend(value)
        elif value is not None:
            out.append(value)
    for item in node.get("items") or ():               # with ... as x
        if isinstance(item, dict) and item.get("alias") is not None:
            out.append(item["alias"])
    return out


def _walk(tree):
    """(node, inside a function) for every dict node, without recursion."""
    stack = [(tree, False)]
    while stack:
        item, in_function = stack.pop()
        if isinstance(item, dict):
            if "type" in item:
                yield item, in_function
            inner = in_function or item.get("type") in SCOPES
            for key, value in item.items():
                if key.startswith("_"):
                    continue
                if isinstance(value, (dict, list)):
                    stack.append((value, inner))
        elif isinstance(item, list):
            stack.extend((value, in_function) for value in reversed(item))


def scan(tree, module=None, is_package=False):
    if tree is None:
        return {"reasons": [], "names": {}, "all": None}
    return _Scan(module, is_package).run(tree)
