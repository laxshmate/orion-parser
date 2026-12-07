"""CPython 3.13's stages after parsing: the errors and warnings of ``compile()`` (spec §16.4).

``check(outcome, source)`` → ``(error, warnings)``: the SyntaxError ``compile(source, "<file>",
"exec")`` raises after a successful parse (or None) and the warnings it emits on the way, for the
CPython-shaped tree (``to_cpython_ast.convert`` of the project's tree, or the PEG parser's tree).
The stages run in CPython's order, each a port of its C source:

1. ``Python/future.c`` — ``from __future__`` features (``future feature … is not defined``,
   ``not a chance``);
2. ``Python/ast_opt.c`` — constant folding (it changes what the compiler's warnings see:
   ``x is -1`` warns because ``-1`` is folded into a constant);
3. ``Python/symtable.c`` — the symbol table: the first pass over the tree (global / nonlocal
   declarations, duplicate parameters / type parameters, assignment expressions in comprehensions,
   ``yield`` / ``await`` / ``:=`` in annotation-like scopes, ``import *``) then the analysis of
   every block (``no binding for nonlocal``, ``nonlocal declaration not allowed at module level``, …);
4. ``Python/compile.c`` — the code generator's traversal, without the bytecode: every error it
   raises (``'return' outside function``, ``'break' outside loop``, ``__debug__``, starred targets,
   keyword arguments repeated, the pattern-matching checks, ``too many statically nested blocks``,
   …) and every SyntaxWarning (``"is" with a literal``, ``assertion is always true``, ``… object is
   not callable / subscriptable``, ``… indices must be integers``), in the order the traversal meets
   them — a ``while`` test and a ``finally`` body are compiled more than once, and so warn more than
   once, as in CPython.

Locations are CPython's: line, ``col_offset + 1`` (UTF-8 bytes; the stages after parsing do not
convert), end line, ``end_col_offset + 1``.

Derived from CPython (Copyright (c) 2001 Python Software Foundation; All Rights Reserved),
licensed under the PSF License Agreement — see syntax_errors/LICENSE-PSF.txt.
"""
from __future__ import annotations

from orionparser.languages.python.syntax_errors import runtime as R


class _Stop(Exception):
    def __init__(self, error):
        super().__init__(error.get("msg"))
        self.error = error


def _ranged(msg, lineno, col, end_lineno, end_col):
    """PyErr_Format(SyntaxError) + PyErr_RangedSyntaxLocationObject(lineno, col + 1, end_lineno, end_col + 1)."""
    c1, e1 = col + 1, end_col + 1
    return {"type": "SyntaxError", "msg": msg, "lineno": lineno, "offset": c1 if c1 >= 0 else None,
            "end_lineno": end_lineno if end_lineno >= 0 else None, "end_offset": e1 if e1 >= 0 else None}


def _at(node):
    return (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)


def _docstring(body):
    if body and body[0].kind == "Expr":
        e = body[0].value
        if e.kind == "Constant" and type(e.value) is str:
            return e.value
    return None


# =============================================================================================
# future.c
# =============================================================================================
FUTURE_FEATURES = ("nested_scopes", "generators", "division", "absolute_import", "with_statement",
                   "print_function", "unicode_literals", "barry_as_FLUFL", "generator_stop", "annotations")
CO_FUTURE_ANNOTATIONS = 0x1000000


def _trunc(text, nbytes):
    raw = text.encode("utf-8", "surrogatepass")
    return raw[:nbytes].decode("utf-8", "replace") if len(raw) > nbytes else text


def future_from_ast(mod):
    """(features, location of the last future import)."""
    features = 0
    location = (-1, -1, -1, -1)
    body = mod.body or []
    i = 1 if _docstring(body) is not None else 0
    for s in body[i:]:
        if s.kind == "ImportFrom" and s.level == 0:
            if s.module == "__future__":
                for name in s.names or ():
                    feature = name.name
                    if feature in FUTURE_FEATURES:
                        if feature == "annotations":
                            features |= CO_FUTURE_ANNOTATIONS
                        continue
                    if feature == "braces":
                        raise _Stop(_ranged("not a chance", *_at(name)))
                    raise _Stop(_ranged("future feature %s is not defined" % _trunc(feature, 100), *_at(name)))
                location = _at(s)
            else:
                break
        else:
            break
    return features, location


# =============================================================================================
# ast_opt.c
# =============================================================================================
MAX_INT_SIZE = 128
MAX_COLLECTION_SIZE = 256
MAX_STR_SIZE = 4096
MAX_TOTAL_ITEMS = 1024


class _NoFold(Exception):
    pass


def _check_complexity(obj, limit):
    if type(obj) is tuple:
        limit -= len(obj)
        for item in obj:
            if limit < 0:
                break
            limit = _check_complexity(item, limit)
    return limit


def _isint(v):
    return isinstance(v, int)


def _safe_multiply(v, w):
    if _isint(v) and _isint(w) and v and w:
        if v.bit_length() + w.bit_length() > MAX_INT_SIZE:
            raise _NoFold
    elif _isint(v) and isinstance(w, tuple):
        size = len(w)
        if size:
            n = v
            if n < 0 or n > MAX_COLLECTION_SIZE // size:
                raise _NoFold
            if n and _check_complexity(w, MAX_TOTAL_ITEMS // n) < 0:
                raise _NoFold
    elif _isint(v) and isinstance(w, (str, bytes)):
        size = len(w)
        if size:
            n = v
            if n < 0 or n > MAX_STR_SIZE // size:
                raise _NoFold
    elif _isint(w) and isinstance(v, (tuple, str, bytes)):
        return _safe_multiply(w, v)
    return v * w


def _safe_power(v, w):
    if _isint(v) and _isint(w) and v and w > 0:
        vbits = v.bit_length()
        if vbits > MAX_INT_SIZE // w:
            raise _NoFold
    return pow(v, w)


def _safe_lshift(v, w):
    if _isint(v) and _isint(w) and v and w:
        if w < 0:
            raise _NoFold          # PyLong_AsSize_t fails: no folding
        vbits = v.bit_length()
        if w > MAX_INT_SIZE or vbits > MAX_INT_SIZE - w:
            raise _NoFold
    return v << w


def _safe_mod(v, w):
    if isinstance(v, (str, bytes)):
        raise _NoFold
    return v % w


_BINOPS = {
    "Add": lambda a, b: a + b, "Sub": lambda a, b: a - b, "Mult": _safe_multiply, "Div": lambda a, b: a / b,
    "FloorDiv": lambda a, b: a // b, "Mod": _safe_mod, "Pow": _safe_power, "LShift": _safe_lshift,
    "RShift": lambda a, b: a >> b, "BitOr": lambda a, b: a | b, "BitXor": lambda a, b: a ^ b,
    "BitAnd": lambda a, b: a & b,
}
F_LJUST = 1


# Py_C_RECURSION_LIMIT of a Windows build of CPython 3.13 (Include/cpython/pystate.h; 10000 elsewhere) and the
# C recursion already used when ``compile()`` is called the way check_py_rejections calls it (measured there: a chain of 2,996 unary
# minus signs is the shortest that raises RecursionError)
C_RECURSION_LIMIT = 3000
C_RECURSION_START = 3


class _Optimizer:
    def __init__(self, features, warnings):
        self.features = features
        self.warnings = warnings
        self.optimize = 0
        self.depth = C_RECURSION_START

    def enter(self):
        self.depth += 1
        if self.depth > C_RECURSION_LIMIT:
            raise _Stop({"type": "RecursionError", "msg": "maximum recursion depth exceeded during compilation",
                         "lineno": None, "offset": None, "end_lineno": None, "end_offset": None})

    def const(self, node, compute):
        try:
            import warnings as _w
            with _w.catch_warnings(record=True) as caught:
                _w.simplefilter("always")
                value = compute()
            for w in caught:
                # a warning of the operation (e.g. '~' on a bool): attributed to the caller of compile()
                self.warnings.append((w.category.__name__, str(w.message), None))
        except _NoFold:
            return node
        except Exception:  # noqa: BLE001 - make_const: the error is cleared, nothing is folded
            return node
        return R._PyAST_Constant(value, None, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)

    def fold_unaryop(self, node):
        arg = node.operand
        if arg.kind != "Constant":
            if node.op == "Not" and arg.kind == "Compare" and len(arg.ops) == 1:
                op = {"Is": "IsNot", "IsNot": "Is", "In": "NotIn", "NotIn": "In"}.get(arg.ops[0])
                if op:
                    arg.ops[0] = op
                    return arg          # COPY_NODE(node, arg): the comparison, with its own location
            return node
        v = arg.value
        if node.op == "Invert":
            return self.const(node, lambda: ~v)
        if node.op == "Not":
            return self.const(node, lambda: not v)
        if node.op == "UAdd":
            return self.const(node, lambda: +v)
        return self.const(node, lambda: -v)

    def fold_binop(self, node):
        lhs, rhs = node.left, node.right
        if lhs.kind != "Constant":
            return node
        lv = lhs.value
        if node.op == "Mod" and rhs.kind == "Tuple" and type(lv) is str and not any(
                e.kind == "Starred" for e in rhs.elts or ()):
            return self.optimize_format(node, lv, rhs.elts or [])
        if rhs.kind != "Constant":
            return node
        rv = rhs.value
        if node.op == "MatMult":
            return node
        fn = _BINOPS[node.op]
        return self.const(node, lambda: fn(lv, rv))

    def optimize_format(self, node, fmt, elts):
        pos = 0
        cnt = 0
        seq = []
        n = len(fmt)
        while True:
            start = pos
            has_percents = False
            while pos < n:
                if fmt[pos] != "%":
                    pos += 1
                elif pos + 1 < n and fmt[pos + 1] == "%":
                    has_percents = True
                    pos += 2
                else:
                    break
            if pos != start:
                text = fmt[start:pos]
                if has_percents:
                    text = text.replace("%%", "%")
                seq.append(R._PyAST_Constant(text, None, -1, -1, -1, -1))
            if pos >= n:
                break
            if cnt >= len(elts):
                return node
            pos += 1
            parsed = self._simple_format_arg_parse(fmt, pos)
            arg = elts[cnt]
            cnt += 1
            if parsed is None:
                return node
            spec, flags, width, prec, pos = parsed
            if spec not in ("s", "r", "a"):
                return node
            buf = ""
            if not (flags & F_LJUST) and width > 0:
                buf += ">"
            if width >= 0:
                buf += "%d" % width
            if prec >= 0:
                buf += ".%d" % prec
            format_spec = R._PyAST_Constant(buf, None, -1, -1, -1, -1) if buf else None
            seq.append(R._PyAST_FormattedValue(arg, ord(spec), format_spec, arg.lineno, arg.col_offset,
                                               arg.end_lineno, arg.end_col_offset))
        if cnt < len(elts):
            return node
        return R._PyAST_JoinedStr(seq, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)

    @staticmethod
    def _simple_format_arg_parse(fmt, pos):
        n = len(fmt)
        flags = 0
        width = prec = -1

        def nextc(p):
            if p >= n:
                return None, p
            return fmt[p], p + 1
        while True:
            ch, pos = nextc(pos)
            if ch is None:
                return None
            if ch == "-":
                flags |= F_LJUST
                continue
            if ch in "+ #0":
                flags |= 2
                continue
            break
        if "0" <= ch <= "9":
            width = 0
            digits = 0
            while "0" <= ch <= "9":
                width = width * 10 + (ord(ch) - 48)
                ch, pos = nextc(pos)
                if ch is None:
                    return None
                digits += 1
                if digits >= 3:
                    return None
        if ch == ".":
            ch, pos = nextc(pos)
            if ch is None:
                return None
            prec = 0
            if "0" <= ch <= "9":
                digits = 0
                while "0" <= ch <= "9":
                    prec = prec * 10 + (ord(ch) - 48)
                    ch, pos = nextc(pos)
                    if ch is None:
                        return None
                    digits += 1
                    if digits >= 3:
                        return None
        return ch, flags, width, prec, pos

    def make_const_tuple(self, elts):
        if any(e.kind != "Constant" for e in elts or ()):
            return None
        return tuple(e.value for e in elts or ())

    def fold_tuple(self, node):
        if node.ctx != "Load":
            return node
        value = self.make_const_tuple(node.elts)
        if value is None:
            return node
        return R._PyAST_Constant(value, None, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)

    def fold_subscr(self, node):
        arg, idx = node.value, node.slice
        if node.ctx != "Load" or arg.kind != "Constant" or idx.kind != "Constant":
            return node
        return self.const(node, lambda: arg.value[idx.value])

    def fold_iter(self, arg):
        if arg.kind == "List":
            if any(e.kind == "Starred" for e in arg.elts or ()):
                return arg
            arg = R._PyAST_Tuple(arg.elts, arg.ctx, arg.lineno, arg.col_offset, arg.end_lineno, arg.end_col_offset)
            value = self.make_const_tuple(arg.elts)
        elif arg.kind == "Set":
            value = self.make_const_tuple(arg.elts)
            if value is not None:
                try:
                    value = frozenset(value)
                except TypeError:
                    value = None
        else:
            return arg
        if value is None:
            return arg
        return R._PyAST_Constant(value, None, arg.lineno, arg.col_offset, arg.end_lineno, arg.end_col_offset)

    # -- traversal -----------------------------------------------------------------------------
    def seq(self, items):
        if items:
            for i, e in enumerate(items):
                if e is not None:
                    items[i] = self.expr(e)

    def opt(self, e):
        return self.expr(e) if e is not None else None

    def body(self, stmts):
        docstring = _docstring(stmts) is not None
        for s in stmts or ():
            self.stmt(s)
        if not docstring and _docstring(stmts) is not None:
            st = stmts[0]
            st.value = R._PyAST_JoinedStr([st.value], st.lineno, st.col_offset, st.end_lineno, st.end_col_offset)

    def module(self, mod):
        self.body(mod.body)

    def expr(self, e):
        self.enter()
        try:
            return self._expr(e)
        finally:
            self.depth -= 1

    def _expr(self, e):
        k = e.kind
        if k == "BoolOp":
            self.seq(e.values)
        elif k == "BinOp":
            e.left = self.expr(e.left)
            e.right = self.expr(e.right)
            return self.fold_binop(e)
        elif k == "UnaryOp":
            e.operand = self.expr(e.operand)
            return self.fold_unaryop(e)
        elif k == "Lambda":
            self.arguments(e.args)
            e.body = self.expr(e.body)
        elif k == "IfExp":
            e.test = self.expr(e.test)
            e.body = self.expr(e.body)
            e.orelse = self.expr(e.orelse)
        elif k == "Dict":
            self.seq(e.keys)
            self.seq(e.values)
        elif k == "Set":
            self.seq(e.elts)
        elif k in ("ListComp", "SetComp", "GeneratorExp"):
            e.elt = self.expr(e.elt)
            for g in e.generators:
                self.comprehension(g)
        elif k == "DictComp":
            e.key = self.expr(e.key)
            e.value = self.expr(e.value)
            for g in e.generators:
                self.comprehension(g)
        elif k in ("Await", "YieldFrom"):
            e.value = self.expr(e.value)
        elif k == "Yield":
            e.value = self.opt(e.value)
        elif k == "Compare":
            e.left = self.expr(e.left)
            self.seq(e.comparators)
            i = len(e.ops) - 1
            if e.ops[i] in ("In", "NotIn"):
                e.comparators[i] = self.fold_iter(e.comparators[i])
        elif k == "Call":
            e.func = self.expr(e.func)
            self.seq(e.args)
            for kw in e.keywords or ():
                kw.value = self.expr(kw.value)
        elif k == "FormattedValue":
            e.value = self.expr(e.value)
            e.format_spec = self.opt(e.format_spec)
        elif k == "JoinedStr":
            self.seq(e.values)
        elif k == "Attribute":
            e.value = self.expr(e.value)
        elif k == "Subscript":
            e.value = self.expr(e.value)
            e.slice = self.expr(e.slice)
            return self.fold_subscr(e)
        elif k == "Starred":
            e.value = self.expr(e.value)
        elif k == "Slice":
            e.lower = self.opt(e.lower)
            e.upper = self.opt(e.upper)
            e.step = self.opt(e.step)
        elif k == "List":
            self.seq(e.elts)
        elif k == "Tuple":
            self.seq(e.elts)
            return self.fold_tuple(e)
        elif k == "Name":
            if e.ctx == "Load" and e.id == "__debug__":
                return R._PyAST_Constant(not self.optimize, None, e.lineno, e.col_offset, e.end_lineno,
                                         e.end_col_offset)
        elif k == "NamedExpr":
            e.value = self.expr(e.value)
        return e

    def comprehension(self, g):
        g.target = self.expr(g.target)
        g.iter = self.expr(g.iter)
        self.seq(g.ifs)
        g.iter = self.fold_iter(g.iter)

    def arguments(self, a):
        for arg in (a.posonlyargs or []) + (a.args or []):
            self.arg(arg)
        if a.vararg is not None:
            self.arg(a.vararg)
        for arg in a.kwonlyargs or ():
            self.arg(arg)
        self.seq(a.kw_defaults)
        if a.kwarg is not None:
            self.arg(a.kwarg)
        self.seq(a.defaults)

    def arg(self, arg):
        if not self.features & CO_FUTURE_ANNOTATIONS:
            arg.annotation = self.opt(arg.annotation)

    def stmt(self, s):
        self.enter()
        try:
            self._stmt(s)
        finally:
            self.depth -= 1

    def _stmt(self, s):
        k = s.kind
        if k in ("FunctionDef", "AsyncFunctionDef"):
            for tp in s.type_params or ():
                self.type_param(tp)
            self.arguments(s.args)
            self.body(s.body)
            self.seq(s.decorator_list)
            if not self.features & CO_FUTURE_ANNOTATIONS:
                s.returns = self.opt(s.returns)
        elif k == "ClassDef":
            for tp in s.type_params or ():
                self.type_param(tp)
            self.seq(s.bases)
            for kw in s.keywords or ():
                kw.value = self.expr(kw.value)
            self.body(s.body)
            self.seq(s.decorator_list)
        elif k == "Return":
            s.value = self.opt(s.value)
        elif k == "Delete":
            self.seq(s.targets)
        elif k == "Assign":
            self.seq(s.targets)
            s.value = self.expr(s.value)
        elif k == "AugAssign":
            s.target = self.expr(s.target)
            s.value = self.expr(s.value)
        elif k == "AnnAssign":
            s.target = self.expr(s.target)
            if not self.features & CO_FUTURE_ANNOTATIONS:
                s.annotation = self.expr(s.annotation)
            s.value = self.opt(s.value)
        elif k == "TypeAlias":
            s.name = self.expr(s.name)
            for tp in s.type_params or ():
                self.type_param(tp)
            s.value = self.expr(s.value)
        elif k == "For":
            s.target = self.expr(s.target)
            s.iter = self.expr(s.iter)
            for b in s.body or ():
                self.stmt(b)
            for b in s.orelse or ():
                self.stmt(b)
            s.iter = self.fold_iter(s.iter)
        elif k == "AsyncFor":
            s.target = self.expr(s.target)
            s.iter = self.expr(s.iter)
            for b in s.body or ():
                self.stmt(b)
            for b in s.orelse or ():
                self.stmt(b)
        elif k in ("While", "If"):
            s.test = self.expr(s.test)
            for b in s.body or ():
                self.stmt(b)
            for b in s.orelse or ():
                self.stmt(b)
        elif k in ("With", "AsyncWith"):
            for item in s.items:
                item.context_expr = self.expr(item.context_expr)
                item.optional_vars = self.opt(item.optional_vars)
            for b in s.body or ():
                self.stmt(b)
        elif k == "Raise":
            s.exc = self.opt(s.exc)
            s.cause = self.opt(s.cause)
        elif k in ("Try", "TryStar"):
            for b in s.body or ():
                self.stmt(b)
            for h in s.handlers or ():
                h.type = self.opt(h.type)
                for b in h.body or ():
                    self.stmt(b)
            for b in s.orelse or ():
                self.stmt(b)
            for b in s.finalbody or ():
                self.stmt(b)
        elif k == "Assert":
            s.test = self.expr(s.test)
            s.msg = self.opt(s.msg)
        elif k == "Expr":
            s.value = self.expr(s.value)
        elif k == "Match":
            s.subject = self.expr(s.subject)
            for case in s.cases:
                self.pattern(case.pattern)
                case.guard = self.opt(case.guard)
                for b in case.body or ():
                    self.stmt(b)

    def pattern(self, p):
        self.enter()
        try:
            self._pattern(p)
        finally:
            self.depth -= 1

    def _pattern(self, p):
        k = p.kind
        if k == "MatchValue":
            p.value = self.expr(p.value)
        elif k == "MatchSequence":
            for q in p.patterns or ():
                self.pattern(q)
        elif k == "MatchMapping":
            self.seq(p.keys)
            for q in p.patterns or ():
                self.pattern(q)
        elif k == "MatchClass":
            p.cls = self.expr(p.cls)
            for q in (p.patterns or []) + (p.kwd_patterns or []):
                self.pattern(q)
        elif k == "MatchAs":
            if p.pattern is not None:
                self.pattern(p.pattern)
        elif k == "MatchOr":
            for q in p.patterns or ():
                self.pattern(q)

    def type_param(self, tp):
        if tp.kind == "TypeVar":
            tp.bound = self.opt(tp.bound)
        tp.default_value = self.opt(tp.default_value)


# =============================================================================================
# symtable.c
# =============================================================================================
DEF_GLOBAL, DEF_LOCAL, DEF_PARAM, DEF_NONLOCAL, USE = 1, 2, 4, 8, 16
DEF_FREE, DEF_FREE_CLASS, DEF_IMPORT, DEF_ANNOT, DEF_COMP_ITER = 32, 64, 128, 256, 512
DEF_TYPE_PARAM, DEF_COMP_CELL = 1024, 2048
DEF_BOUND = DEF_LOCAL | DEF_PARAM | DEF_IMPORT
SCOPE_OFFSET = 12
SCOPE_MASK = DEF_GLOBAL | DEF_LOCAL | DEF_PARAM | DEF_NONLOCAL
LOCAL, GLOBAL_EXPLICIT, GLOBAL_IMPLICIT, FREE, CELL = 1, 2, 3, 4, 5

FunctionBlock, ClassBlock, ModuleBlock, AnnotationBlock = "function", "class", "module", "annotation"
TypeVariableBlock, TypeAliasBlock, TypeParametersBlock = "typevar", "typealias", "typeparams"
NoComprehension, ListComprehension, DictComprehension, SetComprehension, GeneratorExpression = 0, 1, 2, 3, 4

GLOBAL_PARAM = "name '%s' is parameter and global"
NONLOCAL_PARAM = "name '%s' is parameter and nonlocal"
GLOBAL_AFTER_ASSIGN = "name '%s' is assigned to before global declaration"
NONLOCAL_AFTER_ASSIGN = "name '%s' is assigned to before nonlocal declaration"
GLOBAL_AFTER_USE = "name '%s' is used prior to global declaration"
NONLOCAL_AFTER_USE = "name '%s' is used prior to nonlocal declaration"
GLOBAL_ANNOT = "annotated name '%s' can't be global"
NONLOCAL_ANNOT = "annotated name '%s' can't be nonlocal"


def _function_like(ste):
    return ste.type in (FunctionBlock, TypeVariableBlock, TypeAliasBlock, TypeParametersBlock)


def mangle(private, ident):
    if private is None or not ident.startswith("__"):
        return ident
    if ident.endswith("__") or "." in ident:
        return ident
    stripped = private.lstrip("_")
    if not stripped:
        return ident
    return "_" + stripped + ident


def maybe_mangle(private, ste, name):
    if ste.mangled_names is not None and name not in ste.mangled_names:
        return name
    return mangle(private, name)


class STE:
    def __init__(self, table, name, block, key, loc):
        self.table = table
        self.name = name
        self.type = block
        self.key = key
        self.symbols = {}
        self.varnames = []
        self.children = []
        self.directives = None
        self.mangled_names = None
        self.scope_info = None
        cur = table.cur
        self.nested = 1 if cur is not None and (cur.nested or _function_like(cur)) else 0
        self.free = 0
        self.child_free = 0
        self.generator = 0
        self.coroutine = 0
        self.comprehension = NoComprehension
        self.returns_value = 0
        self.needs_class_closure = 0
        self.comp_inlined = 0
        self.comp_iter_target = 0
        self.can_see_class_scope = 0
        self.comp_iter_expr = 0
        self.needs_classdict = 0
        self.lineno, self.col_offset, self.end_lineno, self.end_col_offset = loc


class Symtable:
    def __init__(self, features):
        self.features = features
        self.blocks = {}
        self.stack = []
        self.cur = None
        self.top = None
        self.private = None
        self.global_symbols = None

    # -- blocks -------------------------------------------------------------------------------
    def enter_block(self, name, block, key, loc):
        ste = STE(self, name, block, key, loc)
        self.blocks[key] = ste
        self.stack.append(ste)
        prev = self.cur
        if prev is not None:
            ste.comp_iter_expr = prev.comp_iter_expr
        if prev is not None and prev.mangled_names is not None and block != ClassBlock:
            ste.mangled_names = prev.mangled_names
        self.cur = ste
        if block == AnnotationBlock:
            return
        if block == ModuleBlock:
            self.global_symbols = ste.symbols
        if prev is not None:
            prev.children.append(ste)

    def exit_block(self):
        self.cur = None
        if self.stack:
            self.stack.pop()
            if self.stack:
                self.cur = self.stack[-1]

    def lookup_entry(self, ste, name):
        return ste.symbols.get(maybe_mangle(self.private, ste, name), 0)

    def lookup(self, name):
        return self.lookup_entry(self.cur, name)

    def add_def_helper(self, name, flag, ste, loc):
        mangled = maybe_mangle(self.private, self.cur, name)
        d = ste.symbols
        if mangled in d:
            val = d[mangled]
            if (flag & DEF_PARAM) and (val & DEF_PARAM):
                raise _Stop(_ranged("duplicate argument '%s' in function definition" % name, *loc))
            if (flag & DEF_TYPE_PARAM) and (val & DEF_TYPE_PARAM):
                raise _Stop(_ranged("duplicate type parameter '%s'" % name, *loc))
            val |= flag
        else:
            val = flag
        if ste.comp_iter_target:
            if val & (DEF_GLOBAL | DEF_NONLOCAL):
                raise _Stop(_ranged("comprehension inner loop cannot rebind assignment expression target '%s'"
                                    % name, *loc))
            val |= DEF_COMP_ITER
        d[mangled] = val
        if flag & DEF_PARAM:
            ste.varnames.append(mangled)
        elif flag & DEF_GLOBAL:
            val = flag
            if mangled in self.global_symbols:
                val |= self.global_symbols[mangled]
            self.global_symbols[mangled] = val

    def add_def(self, name, flag, loc):
        if (flag & DEF_TYPE_PARAM) and self.cur.mangled_names is not None:
            self.cur.mangled_names.add(name)
        self.add_def_helper(name, flag, self.cur, loc)

    def record_directive(self, name, loc):
        if self.cur.directives is None:
            self.cur.directives = []
        self.cur.directives.append((maybe_mangle(self.private, self.cur, name),) + tuple(loc))

    def enter_type_param_block(self, name, key, has_defaults, has_kwdefaults, kind, loc):
        current_type = self.cur.type
        self.enter_block(name, TypeParametersBlock, key, loc)
        if current_type == ClassBlock:
            self.cur.can_see_class_scope = 1
            self.add_def("__classdict__", USE, loc)
        if kind == "ClassDef":
            self.add_def(".type_params", DEF_LOCAL, loc)
            self.add_def(".type_params", USE, loc)
            self.add_def(".generic_base", DEF_LOCAL, loc)
            self.add_def(".generic_base", USE, loc)
        if has_defaults:
            self.add_def(".defaults", DEF_PARAM, loc)
        if has_kwdefaults:
            self.add_def(".kwdefaults", DEF_PARAM, loc)

    # -- build ---------------------------------------------------------------------------------
    def build(self, mod):
        self.enter_block("top", ModuleBlock, id(mod), (0, 0, 0, 0))
        self.top = self.cur
        for s in mod.body or ():
            self.visit_stmt(s)
        self.exit_block()
        self.analyze()

    def visit_stmt(self, s):
        k = s.kind
        loc = _at(s)
        if k in ("FunctionDef", "AsyncFunctionDef"):
            self.add_def(s.name, DEF_LOCAL, loc)
            args = s.args
            if args.defaults:
                self.visit_seq(args.defaults)
            if args.kw_defaults:
                self.visit_seq(args.kw_defaults)
            if s.decorator_list:
                self.visit_seq(s.decorator_list)
            if s.type_params:
                self.enter_type_param_block(s.name, id(s.type_params), bool(args.defaults),
                                            any(d is not None for d in args.kw_defaults or ()), k, loc)
                for tp in s.type_params:
                    self.visit_type_param(tp)
            self.visit_annotations(s, args, s.returns)
            self.enter_block(s.name, FunctionBlock, id(s), loc)
            if k == "AsyncFunctionDef":
                self.cur.coroutine = 1
            self.visit_arguments(args)
            for b in s.body:
                self.visit_stmt(b)
            self.exit_block()
            if s.type_params:
                self.exit_block()
        elif k == "ClassDef":
            self.add_def(s.name, DEF_LOCAL, loc)
            if s.decorator_list:
                self.visit_seq(s.decorator_list)
            tmp = self.private
            if s.type_params:
                self.enter_type_param_block(s.name, id(s.type_params), False, False, k, loc)
                self.private = s.name
                self.cur.mangled_names = set()
                for tp in s.type_params:
                    self.visit_type_param(tp)
            self.visit_seq(s.bases)
            for kw in s.keywords or ():
                self.visit_expr(kw.value)
            self.enter_block(s.name, ClassBlock, id(s), loc)
            self.private = s.name
            if s.type_params:
                self.add_def("__type_params__", DEF_LOCAL, loc)
                self.add_def(".type_params", USE, loc)
            for b in s.body:
                self.visit_stmt(b)
            self.exit_block()
            if s.type_params:
                self.exit_block()
            self.private = tmp
        elif k == "TypeAlias":
            self.visit_expr(s.name)
            name = s.name.id
            is_in_class = self.cur.type == ClassBlock
            if s.type_params:
                self.enter_type_param_block(name, id(s.type_params), False, False, k, loc)
                for tp in s.type_params:
                    self.visit_type_param(tp)
            self.enter_block(name, TypeAliasBlock, id(s), loc)
            self.cur.can_see_class_scope = is_in_class
            if is_in_class:
                self.add_def("__classdict__", USE, _at(s.value))
            self.visit_expr(s.value)
            self.exit_block()
            if s.type_params:
                self.exit_block()
        elif k == "Return":
            if s.value is not None:
                self.visit_expr(s.value)
                self.cur.returns_value = 1
        elif k == "Delete":
            self.visit_seq(s.targets)
        elif k == "Assign":
            self.visit_seq(s.targets)
            self.visit_expr(s.value)
        elif k == "AnnAssign":
            if s.target.kind == "Name":
                e_name = s.target
                cur = self.lookup(e_name.id)
                if (cur & (DEF_GLOBAL | DEF_NONLOCAL)) and self.cur.symbols is not self.global_symbols and s.simple:
                    raise _Stop(_ranged((GLOBAL_ANNOT if cur & DEF_GLOBAL else NONLOCAL_ANNOT) % e_name.id, *loc))
                if s.simple:
                    self.add_def(e_name.id, DEF_ANNOT | DEF_LOCAL, _at(e_name))
                elif s.value is not None:
                    self.add_def(e_name.id, DEF_LOCAL, _at(e_name))
            else:
                self.visit_expr(s.target)
            self.visit_annotation(s.annotation)
            if s.value is not None:
                self.visit_expr(s.value)
        elif k == "AugAssign":
            self.visit_expr(s.target)
            self.visit_expr(s.value)
        elif k in ("For", "AsyncFor"):
            self.visit_expr(s.target)
            self.visit_expr(s.iter)
            for b in s.body:
                self.visit_stmt(b)
            for b in s.orelse or ():
                self.visit_stmt(b)
        elif k in ("While", "If"):
            self.visit_expr(s.test)
            for b in s.body:
                self.visit_stmt(b)
            for b in s.orelse or ():
                self.visit_stmt(b)
        elif k == "Match":
            self.visit_expr(s.subject)
            for case in s.cases:
                self.visit_pattern(case.pattern)
                if case.guard is not None:
                    self.visit_expr(case.guard)
                for b in case.body:
                    self.visit_stmt(b)
        elif k == "Raise":
            if s.exc is not None:
                self.visit_expr(s.exc)
                if s.cause is not None:
                    self.visit_expr(s.cause)
        elif k in ("Try", "TryStar"):
            for b in s.body:
                self.visit_stmt(b)
            for h in s.handlers or ():
                if h.type is not None:
                    self.visit_expr(h.type)
                if h.name:
                    self.add_def(h.name, DEF_LOCAL, _at(h))
                for b in h.body:
                    self.visit_stmt(b)
            for b in s.orelse or ():
                self.visit_stmt(b)
            for b in s.finalbody or ():
                self.visit_stmt(b)
        elif k == "Assert":
            self.visit_expr(s.test)
            if s.msg is not None:
                self.visit_expr(s.msg)
        elif k in ("Import", "ImportFrom"):
            for a in s.names:
                self.visit_alias(a)
        elif k in ("Global", "Nonlocal"):
            is_global = k == "Global"
            for name in s.names:
                cur = self.lookup(name)
                if cur & (DEF_PARAM | DEF_LOCAL | USE | DEF_ANNOT):
                    if cur & DEF_PARAM:
                        msg = GLOBAL_PARAM if is_global else NONLOCAL_PARAM
                    elif cur & USE:
                        msg = GLOBAL_AFTER_USE if is_global else NONLOCAL_AFTER_USE
                    elif cur & DEF_ANNOT:
                        msg = GLOBAL_ANNOT if is_global else NONLOCAL_ANNOT
                    else:
                        msg = GLOBAL_AFTER_ASSIGN if is_global else NONLOCAL_AFTER_ASSIGN
                    raise _Stop(_ranged(msg % name, *loc))
                self.add_def(name, DEF_GLOBAL if is_global else DEF_NONLOCAL, loc)
                self.record_directive(name, loc)
        elif k == "Expr":
            self.visit_expr(s.value)
        elif k in ("With", "AsyncWith"):
            for item in s.items:
                self.visit_expr(item.context_expr)
                if item.optional_vars is not None:
                    self.visit_expr(item.optional_vars)
            for b in s.body:
                self.visit_stmt(b)

    def visit_seq(self, items):
        for e in items or ():
            if e is not None:
                self.visit_expr(e)

    def extend_namedexpr_scope(self, e):
        target_name = e.id
        for ste in reversed(self.stack):
            if ste.comprehension:
                target_in_scope = self.lookup_entry(ste, target_name)
                if (target_in_scope & DEF_COMP_ITER) and (target_in_scope & DEF_LOCAL):
                    raise _Stop(_ranged("assignment expression cannot rebind comprehension iteration variable '%s'"
                                        % target_name, *_at(e)))
                continue
            if ste.type == FunctionBlock:
                target_in_scope = self.lookup_entry(ste, target_name)
                if target_in_scope & DEF_GLOBAL:
                    self.add_def(target_name, DEF_GLOBAL, _at(e))
                else:
                    self.add_def(target_name, DEF_NONLOCAL, _at(e))
                self.record_directive(target_name, _at(e))
                self.add_def_helper(target_name, DEF_LOCAL, ste, _at(e))
                return
            if ste.type == ModuleBlock:
                self.add_def(target_name, DEF_GLOBAL, _at(e))
                self.record_directive(target_name, _at(e))
                self.add_def_helper(target_name, DEF_GLOBAL, ste, _at(e))
                return
            if ste.type in (ClassBlock, TypeParametersBlock, TypeAliasBlock, TypeVariableBlock):
                msg = {
                    ClassBlock: "assignment expression within a comprehension cannot be used in a class body",
                    TypeParametersBlock: "assignment expression within a comprehension cannot be used within the "
                                         "definition of a generic",
                    TypeAliasBlock: "assignment expression within a comprehension cannot be used in a type alias",
                    TypeVariableBlock: "assignment expression within a comprehension cannot be used in a TypeVar "
                                       "bound",
                }[ste.type]
                raise _Stop(_ranged(msg, *_at(e)))
        raise RuntimeError("unreachable")

    def handle_namedexpr(self, e):
        if self.cur.comp_iter_expr > 0:
            raise _Stop(_ranged("assignment expression cannot be used in a comprehension iterable expression",
                                *_at(e)))
        if self.cur.comprehension:
            self.extend_namedexpr_scope(e.target)
        self.visit_expr(e.value)
        self.visit_expr(e.target)

    def raise_if_annotation_block(self, name, e):
        t = self.cur.type
        if t == AnnotationBlock:
            msg = "%s cannot be used within an annotation" % name
        elif t == TypeVariableBlock:
            msg = "%s cannot be used within %s" % (name, self.cur.scope_info)
        elif t == TypeAliasBlock:
            msg = "%s cannot be used within a type alias" % name
        elif t == TypeParametersBlock:
            msg = "%s cannot be used within the definition of a generic" % name
        else:
            return
        raise _Stop(_ranged(msg, *_at(e)))

    def raise_if_comprehension_block(self, e):
        t = self.cur.comprehension
        msg = {ListComprehension: "'yield' inside list comprehension", SetComprehension: "'yield' inside set "
               "comprehension", DictComprehension: "'yield' inside dict comprehension"}.get(
            t, "'yield' inside generator expression")
        raise _Stop(_ranged(msg, *_at(e)))

    def visit_expr(self, e):
        k = e.kind
        if k == "NamedExpr":
            self.raise_if_annotation_block("named expression", e)
            self.handle_namedexpr(e)
        elif k == "BoolOp":
            self.visit_seq(e.values)
        elif k == "BinOp":
            self.visit_expr(e.left)
            self.visit_expr(e.right)
        elif k == "UnaryOp":
            self.visit_expr(e.operand)
        elif k == "Lambda":
            if e.args.defaults:
                self.visit_seq(e.args.defaults)
            if e.args.kw_defaults:
                self.visit_seq(e.args.kw_defaults)
            self.enter_block("lambda", FunctionBlock, id(e), _at(e))
            self.visit_arguments(e.args)
            self.visit_expr(e.body)
            self.exit_block()
        elif k == "IfExp":
            self.visit_expr(e.test)
            self.visit_expr(e.body)
            self.visit_expr(e.orelse)
        elif k == "Dict":
            self.visit_seq(e.keys)
            self.visit_seq(e.values)
        elif k == "Set":
            self.visit_seq(e.elts)
        elif k == "GeneratorExp":
            self.handle_comprehension(e, "genexpr", e.generators, e.elt, None)
        elif k == "ListComp":
            self.handle_comprehension(e, "listcomp", e.generators, e.elt, None)
        elif k == "SetComp":
            self.handle_comprehension(e, "setcomp", e.generators, e.elt, None)
        elif k == "DictComp":
            self.handle_comprehension(e, "dictcomp", e.generators, e.key, e.value)
        elif k in ("Yield", "YieldFrom"):
            self.raise_if_annotation_block("yield expression", e)
            if e.value is not None:
                self.visit_expr(e.value)
            self.cur.generator = 1
            if self.cur.comprehension:
                self.raise_if_comprehension_block(e)
        elif k == "Await":
            self.raise_if_annotation_block("await expression", e)
            self.visit_expr(e.value)
            self.cur.coroutine = 1
        elif k == "Compare":
            self.visit_expr(e.left)
            self.visit_seq(e.comparators)
        elif k == "Call":
            self.visit_expr(e.func)
            self.visit_seq(e.args)
            for kw in e.keywords or ():
                if kw is not None:
                    self.visit_expr(kw.value)
        elif k == "FormattedValue":
            self.visit_expr(e.value)
            if e.format_spec is not None:
                self.visit_expr(e.format_spec)
        elif k == "JoinedStr":
            self.visit_seq(e.values)
        elif k == "Attribute":
            self.visit_expr(e.value)
        elif k == "Subscript":
            self.visit_expr(e.value)
            self.visit_expr(e.slice)
        elif k == "Starred":
            self.visit_expr(e.value)
        elif k == "Slice":
            for part in (e.lower, e.upper, e.step):
                if part is not None:
                    self.visit_expr(part)
        elif k == "Name":
            self.add_def(e.id, USE if e.ctx == "Load" else DEF_LOCAL, _at(e))
            if e.ctx == "Load" and _function_like(self.cur) and e.id == "super":
                self.add_def("__class__", USE, _at(e))
        elif k in ("List", "Tuple"):
            self.visit_seq(e.elts)

    def visit_type_param_bound_or_default(self, e, name, key, scope_info):
        if e is None:
            return
        is_in_class = self.cur.can_see_class_scope
        self.enter_block(name, TypeVariableBlock, key, _at(e))
        self.cur.can_see_class_scope = is_in_class
        if is_in_class:
            self.add_def("__classdict__", USE, _at(e))
        self.cur.scope_info = scope_info
        self.visit_expr(e)
        self.exit_block()

    def visit_type_param(self, tp):
        loc = _at(tp)
        if tp.kind == "TypeVar":
            self.add_def(tp.name, DEF_TYPE_PARAM | DEF_LOCAL, loc)
            info = None
            if tp.bound is not None:
                info = "a TypeVar constraint" if tp.bound.kind == "Tuple" else "a TypeVar bound"
            self.visit_type_param_bound_or_default(tp.bound, tp.name, id(tp), info)
            self.visit_type_param_bound_or_default(tp.default_value, tp.name, ("default", id(tp)),
                                                   "a TypeVar default")
        elif tp.kind == "TypeVarTuple":
            self.add_def(tp.name, DEF_TYPE_PARAM | DEF_LOCAL, loc)
            self.visit_type_param_bound_or_default(tp.default_value, tp.name, id(tp), "a TypeVarTuple default")
        else:
            self.add_def(tp.name, DEF_TYPE_PARAM | DEF_LOCAL, loc)
            self.visit_type_param_bound_or_default(tp.default_value, tp.name, id(tp), "a ParamSpec default")

    def visit_pattern(self, p):
        k = p.kind
        if k == "MatchValue":
            self.visit_expr(p.value)
        elif k == "MatchSequence":
            for q in p.patterns or ():
                self.visit_pattern(q)
        elif k == "MatchStar":
            if p.name:
                self.add_def(p.name, DEF_LOCAL, _at(p))
        elif k == "MatchMapping":
            self.visit_seq(p.keys)
            for q in p.patterns or ():
                self.visit_pattern(q)
            if p.rest:
                self.add_def(p.rest, DEF_LOCAL, _at(p))
        elif k == "MatchClass":
            self.visit_expr(p.cls)
            for q in (p.patterns or []) + (p.kwd_patterns or []):
                self.visit_pattern(q)
        elif k == "MatchAs":
            if p.pattern is not None:
                self.visit_pattern(p.pattern)
            if p.name:
                self.add_def(p.name, DEF_LOCAL, _at(p))
        elif k == "MatchOr":
            for q in p.patterns or ():
                self.visit_pattern(q)

    def visit_annotation(self, annotation):
        future = self.features & CO_FUTURE_ANNOTATIONS
        if future:
            self.enter_block("_annotation", AnnotationBlock, id(annotation), _at(annotation))
        self.visit_expr(annotation)
        if future:
            self.exit_block()

    def visit_annotations(self, o, a, returns):
        future = self.features & CO_FUTURE_ANNOTATIONS
        if future:
            self.enter_block("_annotation", AnnotationBlock, id(o), _at(o))
        for arg in (a.posonlyargs or []) + (a.args or []):
            if arg.annotation is not None:
                self.visit_expr(arg.annotation)
        if a.vararg is not None and a.vararg.annotation is not None:
            self.visit_expr(a.vararg.annotation)
        if a.kwarg is not None and a.kwarg.annotation is not None:
            self.visit_expr(a.kwarg.annotation)
        for arg in a.kwonlyargs or ():
            if arg.annotation is not None:
                self.visit_expr(arg.annotation)
        if future:
            self.exit_block()
        if returns is not None:
            self.visit_annotation(returns)

    def visit_arguments(self, a):
        for arg in (a.posonlyargs or []) + (a.args or []) + (a.kwonlyargs or []):
            self.add_def(arg.arg, DEF_PARAM, _at(arg))
        if a.vararg is not None:
            self.add_def(a.vararg.arg, DEF_PARAM, _at(a.vararg))
        if a.kwarg is not None:
            self.add_def(a.kwarg.arg, DEF_PARAM, _at(a.kwarg))

    def visit_alias(self, a):
        name = a.asname if a.asname is not None else a.name
        store_name = name.split(".", 1)[0]
        if name != "*":
            self.add_def(store_name, DEF_IMPORT, _at(a))
        elif self.cur.type != ModuleBlock:
            raise _Stop(_ranged("import * only allowed at module level", *_at(a)))

    def visit_comprehension(self, lc):
        self.cur.comp_iter_target = 1
        self.visit_expr(lc.target)
        self.cur.comp_iter_target = 0
        self.cur.comp_iter_expr += 1
        self.visit_expr(lc.iter)
        self.cur.comp_iter_expr -= 1
        self.visit_seq(lc.ifs)
        if lc.is_async:
            self.cur.coroutine = 1

    def handle_comprehension(self, e, scope_name, generators, elt, value):
        is_generator = e.kind == "GeneratorExp"
        outermost = generators[0]
        self.cur.comp_iter_expr += 1
        self.visit_expr(outermost.iter)
        self.cur.comp_iter_expr -= 1
        self.enter_block(scope_name, FunctionBlock, id(e), _at(e))
        self.cur.comprehension = {"ListComp": ListComprehension, "SetComp": SetComprehension,
                                  "DictComp": DictComprehension}.get(e.kind, GeneratorExpression)
        if outermost.is_async:
            self.cur.coroutine = 1
        cur = self.cur
        self.add_def(".0", DEF_PARAM, (cur.lineno, cur.col_offset, cur.end_lineno, cur.end_col_offset))
        self.cur.comp_iter_target = 1
        self.visit_expr(outermost.target)
        self.cur.comp_iter_target = 0
        self.visit_seq(outermost.ifs)
        for g in generators[1:]:
            self.visit_comprehension(g)
        if value is not None:
            self.visit_expr(value)
        self.visit_expr(elt)
        self.cur.generator = 1 if is_generator else 0
        is_async = self.cur.coroutine and not is_generator
        self.exit_block()
        if is_async:
            self.cur.coroutine = 1

    # -- analysis ------------------------------------------------------------------------------
    def analyze(self):
        self.analyze_block(self.top, None, set(), set(), set(), None)

    def error_at_directive(self, ste, name, msg):
        for data in ste.directives or ():
            if data[0] == name:
                raise _Stop(_ranged(msg, data[1], data[2], data[3], data[4]))
        raise RuntimeError("BUG: internal directive bookkeeping broken")

    def analyze_name(self, ste, scopes, name, flags, bound, local, free, global_, type_params, class_entry):
        if flags & DEF_GLOBAL:
            if flags & DEF_NONLOCAL:
                self.error_at_directive(ste, name, "name '%s' is nonlocal and global" % name)
            scopes[name] = GLOBAL_EXPLICIT
            global_.add(name)
            if bound is not None:
                bound.discard(name)
            return
        if flags & DEF_NONLOCAL:
            if bound is None:
                self.error_at_directive(ste, name, "nonlocal declaration not allowed at module level")
            if name not in bound:
                self.error_at_directive(ste, name, "no binding for nonlocal '%s' found" % name)
            if name in type_params:
                self.error_at_directive(ste, name, "nonlocal binding not allowed for type parameter '%s'" % name)
            scopes[name] = FREE
            ste.free = 1
            free.add(name)
            return
        if flags & DEF_BOUND:
            scopes[name] = LOCAL
            local.add(name)
            global_.discard(name)
            if flags & DEF_TYPE_PARAM:
                type_params.add(name)
            else:
                type_params.discard(name)
            return
        if class_entry is not None:
            class_flags = class_entry.symbols.get(name, 0)
            if class_flags & DEF_GLOBAL:
                scopes[name] = GLOBAL_EXPLICIT
                return
            elif class_flags & DEF_BOUND and not (class_flags & DEF_NONLOCAL):
                scopes[name] = GLOBAL_IMPLICIT
                return
        if bound is not None and name in bound:
            scopes[name] = FREE
            ste.free = 1
            free.add(name)
            return
        if global_ is not None and name in global_:
            scopes[name] = GLOBAL_IMPLICIT
            return
        if ste.nested:
            ste.free = 1
        scopes[name] = GLOBAL_IMPLICIT

    def analyze_block(self, ste, bound, free, global_, type_params, class_entry):
        local = set()
        scopes = {}
        newglobal = set()
        newfree = set()
        newbound = set()
        inlined_cells = set()
        if ste.type == ClassBlock:
            newglobal |= global_
            if bound is not None:
                newbound |= bound
        for name, flags in list(ste.symbols.items()):
            self.analyze_name(ste, scopes, name, flags, bound, local, free, global_, type_params, class_entry)
        if ste.type != ClassBlock:
            if _function_like(ste):
                newbound |= local
            if bound is not None:
                newbound |= bound
            newglobal |= global_
        else:
            newbound.add("__class__")
            newbound.add("__classdict__")
        for entry in list(ste.children):
            new_class_entry = None
            if entry.can_see_class_scope:
                if ste.type == ClassBlock:
                    new_class_entry = ste
                elif class_entry is not None:
                    new_class_entry = class_entry
            inline_comp = entry.comprehension and not entry.generator and not ste.can_see_class_scope
            child_free = set(newfree)
            self.analyze_block(entry, set(newbound), child_free, set(newglobal), set(type_params), new_class_entry)
            if inline_comp:
                self.inline_comprehension(ste, entry, scopes, child_free, inlined_cells)
                entry.comp_inlined = 1
            newfree |= child_free
            if entry.free or entry.child_free:
                ste.child_free = 1
        # splice the children of inlined comprehensions
        children = []
        for entry in ste.children:
            if entry.comp_inlined:
                children.extend(entry.children)
            else:
                children.append(entry)
        ste.children = children
        if _function_like(ste):
            self.analyze_cells(scopes, newfree, inlined_cells)
        elif ste.type == ClassBlock:
            if "__class__" in newfree:
                newfree.discard("__class__")
                ste.needs_class_closure = 1
            if "__classdict__" in newfree:
                newfree.discard("__classdict__")
                ste.needs_classdict = 1
        self.update_symbols(ste.symbols, scopes, bound, newfree, inlined_cells,
                            ste.type == ClassBlock or ste.can_see_class_scope)
        free |= newfree

    @staticmethod
    def analyze_cells(scopes, free, inlined_cells):
        for name, scope in list(scopes.items()):
            if scope != LOCAL:
                continue
            if name not in free and name not in inlined_cells:
                continue
            scopes[name] = CELL
            free.discard(name)

    @staticmethod
    def update_symbols(symbols, scopes, bound, free, inlined_cells, classflag):
        for name, flags in list(symbols.items()):
            if name in inlined_cells:
                flags |= DEF_COMP_CELL
            flags |= scopes.get(name, 0) << SCOPE_OFFSET
            symbols[name] = flags
        for name in list(free):
            if name in symbols:
                if classflag:
                    symbols[name] = symbols[name] | DEF_FREE_CLASS
                continue
            if bound is not None and name not in bound:
                continue
            symbols[name] = FREE << SCOPE_OFFSET

    @staticmethod
    def inline_comprehension(ste, comp, scopes, comp_free, inlined_cells):
        remove_dunder_class = False
        for k, comp_flags in list(comp.symbols.items()):
            if comp_flags & DEF_PARAM:
                continue
            scope = (comp_flags >> SCOPE_OFFSET) & SCOPE_MASK
            only_flags = comp_flags & ((1 << SCOPE_OFFSET) - 1)
            if scope == CELL or only_flags & DEF_COMP_CELL:
                inlined_cells.add(k)
            existing = ste.symbols.get(k)
            if scope == FREE and ste.type == ClassBlock and k == "__class__":
                scope = GLOBAL_IMPLICIT
                comp_free.discard(k)
                remove_dunder_class = True
            if existing is None:
                ste.symbols[k] = only_flags
                scopes[k] = scope
            elif existing & DEF_BOUND:
                if not any(((c.symbols.get(k, 0) >> SCOPE_OFFSET) & SCOPE_MASK) == FREE for c in comp.children) \
                        and ste.type != ClassBlock:
                    comp_free.discard(k)
        comp.free = 1 if comp_free else 0
        if remove_dunder_class:
            comp.symbols.pop("__class__", None)


# =============================================================================================
# compile.c: the code generator's traversal
# =============================================================================================
SCOPE_MODULE, SCOPE_CLASS, SCOPE_FUNCTION, SCOPE_ASYNC_FUNCTION = "module", "class", "function", "async"
SCOPE_LAMBDA, SCOPE_COMPREHENSION, SCOPE_TYPEPARAMS = "lambda", "comprehension", "typeparams"
WHILE_LOOP, FOR_LOOP, TRY_EXCEPT, FINALLY_TRY, FINALLY_END, WITH, ASYNC_WITH = range(7)
HANDLER_CLEANUP, POP_VALUE, EXCEPTION_HANDLER, EXCEPTION_GROUP_HANDLER = range(7, 11)
ASYNC_COMPREHENSION_GENERATOR, STOP_ITERATION = 11, 12
CO_MAXBLOCKS = 21
STACK_USE_GUIDELINE = 30
NO_LOCATION = (-1, -1, -1, -1)
COMP_GENEXP, COMP_LISTCOMP, COMP_SETCOMP, COMP_DICTCOMP = range(4)


class _Unit:
    __slots__ = ("scope_type", "ste", "private", "fblocks")

    def __init__(self, scope_type, ste, private):
        self.scope_type = scope_type
        self.ste = ste
        self.private = private
        self.fblocks = []


class _FBlock:
    __slots__ = ("type", "loc", "datum")

    def __init__(self, type_, loc, datum):
        self.type = type_
        self.loc = loc
        self.datum = datum


def _infer_type(e):
    k = e.kind
    if k == "Tuple":
        return "tuple"
    if k in ("List", "ListComp"):
        return "list"
    if k in ("Dict", "DictComp"):
        return "dict"
    if k in ("Set", "SetComp"):
        return "set"
    if k == "GeneratorExp":
        return "generator"
    if k == "Lambda":
        return "function"
    if k in ("JoinedStr", "FormattedValue"):
        return "str"
    if k == "Constant":
        return type(e.value).__name__
    return None


def _check_is_arg(e):
    if e.kind != "Constant":
        return True
    v = e.value
    return v is None or v is False or v is True or v is Ellipsis


class Codegen:
    def __init__(self, st, features, future_location, warnings):
        self.st = st
        self.features = features
        self.future_location = future_location
        self.warnings = warnings
        self.units = []
        self.optimize = 0

    @property
    def u(self):
        return self.units[-1]

    # -- errors / warnings ---------------------------------------------------------------------
    @staticmethod
    def error(loc, msg):
        lineno, end_lineno, col, end_col = loc[0], loc[2], loc[1], loc[3]
        raise _Stop({"type": "SyntaxError", "msg": msg, "lineno": lineno, "offset": col + 1,
                     "end_lineno": end_lineno, "end_offset": end_col + 1})

    def warn(self, loc, msg):
        self.warnings.append(("SyntaxWarning", msg, loc[0]))

    # -- scopes / blocks ----------------------------------------------------------------------
    def enter_scope(self, scope_type, key):
        ste = self.st.blocks.get(key)
        if ste is None:
            raise KeyError("unknown symbol table entry")
        private = self.units[-1].private if self.units else None
        self.units.append(_Unit(scope_type, ste, private))

    def exit_scope(self):
        self.units.pop()

    def push_fblock(self, loc, type_, datum=None):
        if len(self.u.fblocks) >= CO_MAXBLOCKS:
            self.error(loc, "too many statically nested blocks")
        self.u.fblocks.append(_FBlock(type_, loc, datum))

    def pop_fblock(self):
        self.u.fblocks.pop()

    def unwind_fblock(self, ploc, info, preserve_tos):
        t = info.type
        if t == FINALLY_TRY:
            if preserve_tos:
                self.push_fblock(ploc[0], POP_VALUE)
            for s in info.datum:
                self.visit_stmt(s)
            if preserve_tos:
                self.pop_fblock()
            ploc[0] = NO_LOCATION
        elif t in (WITH, ASYNC_WITH):
            ploc[0] = NO_LOCATION
        elif t == HANDLER_CLEANUP:
            if info.datum:
                self.nameop(ploc[0], info.datum, "Store")
                self.nameop(ploc[0], info.datum, "Del")

    def unwind_fblock_stack(self, ploc, preserve_tos, want_loop):
        blocks = self.u.fblocks
        if not blocks:
            return None
        top = blocks[-1]
        if top.type == EXCEPTION_GROUP_HANDLER:
            self.error(ploc[0], "'break', 'continue' and 'return' cannot appear in an except* block")
        if want_loop and top.type in (WHILE_LOOP, FOR_LOOP):
            return top
        blocks.pop()
        self.unwind_fblock(ploc, top, preserve_tos)
        loop = self.unwind_fblock_stack(ploc, preserve_tos, want_loop)
        blocks.append(top)
        return loop

    # -- names ----------------------------------------------------------------------------------
    def forbidden_name(self, loc, name, ctx):
        if ctx == "Store" and name == "__debug__":
            self.error(loc, "cannot assign to __debug__")
        if ctx == "Del" and name == "__debug__":
            self.error(loc, "cannot delete __debug__")

    def nameop(self, loc, name, ctx):
        self.forbidden_name(loc, name, ctx)

    # -- module / statements ----------------------------------------------------------------------
    def module(self, mod):
        self.enter_scope(SCOPE_MODULE, id(mod))
        self.body(mod.body)
        self.exit_scope()

    def body(self, stmts):
        first = 1 if _docstring(stmts) is not None else 0
        for s in (stmts or [])[first:]:
            self.visit_stmt(s)

    def visit_stmt(self, s):
        k = s.kind
        if k == "FunctionDef":
            self.function(s, False)
        elif k == "AsyncFunctionDef":
            self.function(s, True)
        elif k == "ClassDef":
            self.class_(s)
        elif k == "TypeAlias":
            self.typealias(s)
        elif k == "Return":
            self.return_(s)
        elif k == "Delete":
            for t in s.targets:
                self.visit_expr(t)
        elif k == "Assign":
            self.visit_expr(s.value)
            for t in s.targets:
                self.visit_expr(t)
        elif k == "AugAssign":
            self.augassign(s)
        elif k == "AnnAssign":
            self.annassign(s)
        elif k == "For":
            self.push_fblock(_loc(s), FOR_LOOP)
            self.visit_expr(s.iter)
            self.visit_expr(s.target)
            self.stmts(s.body)
            self.pop_fblock()
            self.stmts(s.orelse)
        elif k == "AsyncFor":
            if self.u.scope_type != SCOPE_ASYNC_FUNCTION:
                self.error(_loc(s), "'async for' outside async function")
            self.visit_expr(s.iter)
            self.push_fblock(_loc(s), FOR_LOOP)
            self.visit_expr(s.target)
            self.stmts(s.body)
            self.pop_fblock()
            self.stmts(s.orelse)
        elif k == "While":
            self.push_fblock(_loc(s), WHILE_LOOP)
            self.jump_if(s.test)
            self.stmts(s.body)
            self.jump_if(s.test)
            self.pop_fblock()
            self.stmts(s.orelse)
        elif k == "If":
            self.jump_if(s.test)
            self.stmts(s.body)
            self.stmts(s.orelse)
        elif k == "Match":
            self.match(s)
        elif k == "Raise":
            if s.exc is not None:
                self.visit_expr(s.exc)
                if s.cause is not None:
                    self.visit_expr(s.cause)
        elif k == "Try":
            if s.finalbody:
                self.try_finally(s, star=False)
            else:
                self.try_except(s)
        elif k == "TryStar":
            if s.finalbody:
                self.try_finally(s, star=True)
            else:
                self.try_star_except(s)
        elif k == "Assert":
            self.assert_(s)
        elif k == "Import":
            for alias in s.names:
                if alias.asname:
                    self.nameop(_loc(s), alias.asname, "Store")
                else:
                    self.nameop(_loc(s), alias.name.split(".", 1)[0], "Store")
        elif k == "ImportFrom":
            self.from_import(s)
        elif k == "Expr":
            if s.value.kind != "Constant":
                self.visit_expr(s.value)
        elif k == "Break":
            self.break_(s)
        elif k == "Continue":
            self.continue_(s)
        elif k == "With":
            self.with_(s, 0)
        elif k == "AsyncWith":
            self.async_with(s, 0)

    def stmts(self, stmts):
        for s in stmts or ():
            self.visit_stmt(s)

    def check_debug_args(self, args):
        for arg in (args.posonlyargs or []) + (args.args or []):
            self.forbidden_name(_loc(arg), arg.arg, "Store")
        if args.vararg is not None:
            self.forbidden_name(_loc(args.vararg), args.vararg.arg, "Store")
        for arg in args.kwonlyargs or ():
            self.forbidden_name(_loc(arg), arg.arg, "Store")
        if args.kwarg is not None:
            self.forbidden_name(_loc(args.kwarg), args.kwarg.arg, "Store")

    def default_arguments(self, args):
        if args.defaults:
            for d in args.defaults:
                self.visit_expr(d)
        if args.kwonlyargs:
            for arg, d in zip(args.kwonlyargs, args.kw_defaults or ()):
                if d is not None:
                    self.visit_expr(d)

    def visit_argannotation(self, annotation):
        if annotation is None:
            return
        if self.features & CO_FUTURE_ANNOTATIONS:
            return
        if annotation.kind == "Starred":
            self.visit_expr(annotation.value)
        else:
            self.visit_expr(annotation)

    def visit_annotations(self, args, returns):
        for arg in args.args or ():
            self.visit_argannotation(arg.annotation)
        for arg in args.posonlyargs or ():
            self.visit_argannotation(arg.annotation)
        if args.vararg is not None and args.vararg.annotation is not None:
            self.visit_argannotation(args.vararg.annotation)
        for arg in args.kwonlyargs or ():
            self.visit_argannotation(arg.annotation)
        if args.kwarg is not None and args.kwarg.annotation is not None:
            self.visit_argannotation(args.kwarg.annotation)
        self.visit_argannotation(returns)

    def type_param_bound_or_default(self, e, key, allow_starred):
        self.enter_scope(SCOPE_TYPEPARAMS, key)
        if allow_starred and e.kind == "Starred":
            self.visit_expr(e.value)
        else:
            self.visit_expr(e)
        self.exit_scope()

    def type_params(self, type_params):
        seen_default = False
        for tp in type_params:
            loc = _loc(tp)
            if tp.kind == "TypeVar":
                if tp.bound is not None:
                    self.type_param_bound_or_default(tp.bound, id(tp), False)
                if tp.default_value is not None:
                    seen_default = True
                    self.type_param_bound_or_default(tp.default_value, ("default", id(tp)), False)
                elif seen_default:
                    self.error(loc, "non-default type parameter '%s' follows default type parameter" % tp.name)
            else:
                if tp.default_value is not None:
                    self.type_param_bound_or_default(tp.default_value, id(tp), tp.kind == "TypeVarTuple")
                    seen_default = True
                elif seen_default:
                    self.error(loc, "non-default type parameter '%s' follows default type parameter" % tp.name)
            self.nameop(loc, tp.name, "Store")

    def function(self, s, is_async):
        args = s.args
        self.check_debug_args(args)
        for d in s.decorator_list or ():
            self.visit_expr(d)
        self.default_arguments(args)
        is_generic = bool(s.type_params)
        if is_generic:
            self.enter_scope(SCOPE_TYPEPARAMS, id(s.type_params))
            self.type_params(s.type_params)
        self.visit_annotations(args, s.returns)
        self.enter_scope(SCOPE_ASYNC_FUNCTION if is_async else SCOPE_FUNCTION, id(s))
        first = 1 if _docstring(s.body) is not None else 0
        add_stop = self.u.ste.coroutine or self.u.ste.generator
        if add_stop:
            self.push_fblock(NO_LOCATION, STOP_ITERATION)
        for b in s.body[first:]:
            self.visit_stmt(b)
        if add_stop:
            self.pop_fblock()
        self.exit_scope()
        if is_generic:
            self.exit_scope()
        self.nameop(_loc(s), s.name, "Store")

    def class_(self, s):
        for d in s.decorator_list or ():
            self.visit_expr(d)
        is_generic = bool(s.type_params)
        if is_generic:
            self.enter_scope(SCOPE_TYPEPARAMS, id(s.type_params))
            self.u.private = s.name
            self.type_params(s.type_params)
        self.enter_scope(SCOPE_CLASS, id(s))
        self.u.private = s.name
        self.body(s.body)
        self.exit_scope()
        self.call_helper(s.bases, s.keywords)
        if is_generic:
            self.exit_scope()
        self.nameop(_loc(s), s.name, "Store")

    def typealias(self, s):
        is_generic = bool(s.type_params)
        if is_generic:
            self.enter_scope(SCOPE_TYPEPARAMS, id(s.type_params))
            self.type_params(s.type_params)
        self.enter_scope(SCOPE_FUNCTION, id(s))
        self.visit_expr(s.value)
        self.exit_scope()
        if is_generic:
            self.exit_scope()
        self.nameop(_loc(s), s.name.id, "Store")

    def return_(self, s):
        loc = _loc(s)
        value = s.value
        preserve_tos = value is not None and value.kind != "Constant"
        if not _function_like(self.u.ste):
            self.error(loc, "'return' outside function")
        if value is not None and self.u.ste.coroutine and self.u.ste.generator:
            self.error(loc, "'return' with value in async generator")
        if preserve_tos:
            self.visit_expr(value)
        elif value is not None:
            loc = _loc(value)
        if value is None or value.lineno != s.lineno:
            loc = _loc(s)
        self.unwind_fblock_stack([loc], preserve_tos, False)

    def break_(self, s):
        origin = _loc(s)
        ploc = [origin]
        loop = self.unwind_fblock_stack(ploc, False, True)
        if loop is None:
            self.error(origin, "'break' outside loop")
        self.unwind_fblock(ploc, loop, False)

    def continue_(self, s):
        origin = _loc(s)
        loop = self.unwind_fblock_stack([origin], False, True)
        if loop is None:
            self.error(origin, "'continue' not properly in loop")

    def try_finally(self, s, star):
        self.push_fblock(_loc(s), FINALLY_TRY, s.finalbody)
        if s.handlers:
            if star:
                self.try_star_except(s)
            else:
                self.try_except(s)
        else:
            self.stmts(s.body)
        self.pop_fblock()
        self.stmts(s.finalbody)
        self.push_fblock(NO_LOCATION, FINALLY_END)
        self.stmts(s.finalbody)
        self.pop_fblock()

    def try_except(self, s):
        loc = _loc(s)
        self.push_fblock(loc, TRY_EXCEPT)
        self.stmts(s.body)
        self.pop_fblock()
        self.stmts(s.orelse)
        n = len(s.handlers or ())
        self.push_fblock(loc, EXCEPTION_HANDLER)
        for i, handler in enumerate(s.handlers or ()):
            hloc = _loc(handler)
            if handler.type is None and i < n - 1:
                self.error(hloc, "default 'except:' must be last")
            if handler.type is not None:
                self.visit_expr(handler.type)
            if handler.name:
                self.nameop(hloc, handler.name, "Store")
                self.push_fblock(hloc, HANDLER_CLEANUP, handler.name)
                self.stmts(handler.body)
                self.pop_fblock()
                self.nameop(NO_LOCATION, handler.name, "Store")
                self.nameop(NO_LOCATION, handler.name, "Del")
                self.nameop(NO_LOCATION, handler.name, "Store")
                self.nameop(NO_LOCATION, handler.name, "Del")
            else:
                self.push_fblock(hloc, HANDLER_CLEANUP, None)
                self.stmts(handler.body)
                self.pop_fblock()
        self.pop_fblock()

    def try_star_except(self, s):
        loc = _loc(s)
        self.push_fblock(loc, TRY_EXCEPT)
        self.stmts(s.body)
        self.pop_fblock()
        self.push_fblock(loc, EXCEPTION_GROUP_HANDLER)
        for handler in s.handlers or ():
            hloc = _loc(handler)
            if handler.type is not None:
                self.visit_expr(handler.type)
            if handler.name:
                self.nameop(hloc, handler.name, "Store")
            self.push_fblock(hloc, HANDLER_CLEANUP, handler.name)
            self.stmts(handler.body)
            self.pop_fblock()
            if handler.name:
                self.nameop(NO_LOCATION, handler.name, "Store")
                self.nameop(NO_LOCATION, handler.name, "Del")
                self.nameop(NO_LOCATION, handler.name, "Store")
                self.nameop(NO_LOCATION, handler.name, "Del")
        self.pop_fblock()
        self.stmts(s.orelse)

    def from_import(self, s):
        fl = self.future_location
        loc = _loc(s)
        after = (loc[0] > fl[2]) or (loc[0] == fl[2] and loc[1] > fl[3])
        if after and s.module == "__future__" and s.level == 0:
            self.error(loc, "from __future__ imports must occur at the beginning of the file")
        for i, alias in enumerate(s.names):
            if i == 0 and alias.name.startswith("*"):
                return
            self.nameop(loc, alias.asname or alias.name, "Store")

    def assert_(self, s):
        test = s.test
        if (test.kind == "Tuple" and test.elts) or (test.kind == "Constant" and type(test.value) is tuple
                                                    and len(test.value) > 0):
            self.warn(_loc(s), "assertion is always true, perhaps remove parentheses?")
        if self.optimize:
            return
        self.jump_if(test)
        if s.msg is not None:
            self.visit_expr(s.msg)

    def with_(self, s, pos):
        item = s.items[pos]
        self.visit_expr(item.context_expr)
        self.push_fblock(_loc(item.context_expr), WITH, s)
        if item.optional_vars is not None:
            self.visit_expr(item.optional_vars)
        pos += 1
        if pos == len(s.items):
            self.stmts(s.body)
        else:
            self.with_(s, pos)
        self.pop_fblock()

    def async_with(self, s, pos):
        item = s.items[pos]
        if self.u.scope_type != SCOPE_ASYNC_FUNCTION:
            self.error(_loc(s), "'async with' outside async function")
        self.visit_expr(item.context_expr)
        self.push_fblock(_loc(item.context_expr), ASYNC_WITH, s)
        if item.optional_vars is not None:
            self.visit_expr(item.optional_vars)
        pos += 1
        if pos == len(s.items):
            self.stmts(s.body)
        else:
            self.async_with(s, pos)
        self.pop_fblock()

    def augassign(self, s):
        e = s.target
        loc = _loc(e)
        if e.kind == "Attribute":
            self.visit_expr(e.value)
        elif e.kind == "Subscript":
            self.visit_expr(e.value)
            if e.slice.kind == "Slice" and e.slice.step is None:
                self.slice(e.slice)
            else:
                self.visit_expr(e.slice)
        elif e.kind == "Name":
            self.nameop(loc, e.id, "Load")
        self.visit_expr(s.value)
        if e.kind == "Name":
            self.nameop(loc, e.id, "Store")

    def annassign(self, s):
        loc = _loc(s)
        targ = s.target
        if s.value is not None:
            self.visit_expr(s.value)
            self.visit_expr(targ)
        if targ.kind == "Name":
            self.forbidden_name(loc, targ.id, "Store")
            if s.simple and self.u.scope_type in (SCOPE_MODULE, SCOPE_CLASS):
                if not self.features & CO_FUTURE_ANNOTATIONS:
                    self.visit_expr(s.annotation)
        elif targ.kind == "Attribute":
            self.forbidden_name(loc, targ.attr, "Store")
            if s.value is None:
                self.visit_expr(targ.value)
        elif targ.kind == "Subscript":
            if s.value is None:
                self.visit_expr(targ.value)
                self.check_ann_subscr(targ.slice)
        if not s.simple:
            if not self.features & CO_FUTURE_ANNOTATIONS and self.u.scope_type in (SCOPE_MODULE, SCOPE_CLASS):
                self.visit_expr(s.annotation)

    def check_ann_subscr(self, e):
        if e.kind == "Slice":
            for part in (e.lower, e.upper, e.step):
                if part is not None:
                    self.visit_expr(part)
        elif e.kind == "Tuple":
            for elt in e.elts or ():
                self.check_ann_subscr(elt)
        else:
            self.visit_expr(e)

    # -- conditions ------------------------------------------------------------------------------
    def jump_if(self, e):
        k = e.kind
        if k == "UnaryOp" and e.op == "Not":
            return self.jump_if(e.operand)
        if k == "BoolOp":
            for v in e.values:
                self.jump_if(v)
            return
        if k == "IfExp":
            self.jump_if(e.test)
            self.jump_if(e.body)
            self.jump_if(e.orelse)
            return
        if k == "Compare" and len(e.ops) > 1:
            self.check_compare(e)
            self.visit_expr(e.left)
            for c in e.comparators:
                self.visit_expr(c)
            return
        self.visit_expr(e)

    def check_compare(self, e):
        left = _check_is_arg(e.left)
        left_expr = e.left
        for op, right_expr in zip(e.ops, e.comparators):
            right = _check_is_arg(right_expr)
            if op in ("Is", "IsNot"):
                if not right or not left:
                    literal = left_expr if not left else right_expr
                    msg = ('"is" with \'%s\' literal. Did you mean "=="?' if op == "Is"
                           else '"is not" with \'%s\' literal. Did you mean "!="?')
                    self.warn(_loc(e), msg % _infer_type(literal))
                    return
            left = right
            left_expr = right_expr

    # -- expressions -------------------------------------------------------------------------------
    def visit_expr(self, e):
        k = e.kind
        loc = _loc(e)
        if k == "NamedExpr":
            self.visit_expr(e.value)
            self.visit_expr(e.target)
        elif k == "BoolOp":
            for v in e.values:
                self.visit_expr(v)
        elif k == "BinOp":
            self.visit_expr(e.left)
            self.visit_expr(e.right)
        elif k == "UnaryOp":
            self.visit_expr(e.operand)
        elif k == "Lambda":
            self.check_debug_args(e.args)
            self.default_arguments(e.args)
            self.enter_scope(SCOPE_LAMBDA, id(e))
            self.visit_expr(e.body)
            self.exit_scope()
        elif k == "IfExp":
            self.jump_if(e.test)
            self.visit_expr(e.body)
            self.visit_expr(e.orelse)
        elif k == "Dict":
            for key, value in zip(e.keys, e.values):
                if key is not None:
                    self.visit_expr(key)
                self.visit_expr(value)
        elif k == "Set":
            self.starunpack(e.elts)
        elif k == "GeneratorExp":
            self.comprehension(e, COMP_GENEXP, e.generators, e.elt, None)
        elif k == "ListComp":
            self.comprehension(e, COMP_LISTCOMP, e.generators, e.elt, None)
        elif k == "SetComp":
            self.comprehension(e, COMP_SETCOMP, e.generators, e.elt, None)
        elif k == "DictComp":
            self.comprehension(e, COMP_DICTCOMP, e.generators, e.key, e.value)
        elif k == "Yield":
            if not _function_like(self.u.ste):
                self.error(loc, "'yield' outside function")
            if e.value is not None:
                self.visit_expr(e.value)
        elif k == "YieldFrom":
            if not _function_like(self.u.ste):
                self.error(loc, "'yield from' outside function")
            if self.u.scope_type == SCOPE_ASYNC_FUNCTION:
                self.error(loc, "'yield from' inside async function")
            self.visit_expr(e.value)
        elif k == "Await":
            if not _function_like(self.u.ste):
                self.error(loc, "'await' outside function")
            if self.u.scope_type not in (SCOPE_ASYNC_FUNCTION, SCOPE_COMPREHENSION):
                self.error(loc, "'await' outside async function")
            self.visit_expr(e.value)
        elif k == "Compare":
            self.check_compare(e)
            self.visit_expr(e.left)
            for c in e.comparators:
                self.visit_expr(c)
        elif k == "Call":
            self.call(e)
        elif k == "JoinedStr":
            for v in e.values:
                self.visit_expr(v)
        elif k == "FormattedValue":
            self.visit_expr(e.value)
            if e.format_spec is not None:
                self.visit_expr(e.format_spec)
        elif k == "Attribute":
            self.visit_expr(e.value)
            if e.ctx == "Store":
                self.forbidden_name(_attr_loc(loc, e), e.attr, "Store")
        elif k == "Subscript":
            self.subscript(e)
        elif k == "Starred":
            if e.ctx == "Store":
                self.error(loc, "starred assignment target must be in a list or tuple")
            self.error(loc, "can't use starred expression here")
        elif k == "Slice":
            self.slice(e)
        elif k == "Name":
            self.nameop(loc, e.id, e.ctx)
        elif k in ("List", "Tuple"):
            if e.ctx == "Store":
                self.assignment_helper(loc, e.elts or [])
            elif e.ctx == "Load":
                self.starunpack(e.elts or [])
            else:
                for elt in e.elts or ():
                    self.visit_expr(elt)

    def starunpack(self, elts, pushed=0):
        n = len(elts or ())
        if n > 2 and all(e.kind == "Constant" for e in elts):
            return
        for elt in elts or ():
            if elt.kind == "Starred":
                self.visit_expr(elt.value)
            else:
                self.visit_expr(elt)

    def assignment_helper(self, loc, elts):
        seen_star = False
        n = len(elts)
        for i, elt in enumerate(elts):
            if elt.kind == "Starred" and not seen_star:
                if i >= (1 << 8) or n - i - 1 >= (2 ** 31 - 1) >> 8:
                    self.error(loc, "too many expressions in star-unpacking assignment")
                seen_star = True
            elif elt.kind == "Starred":
                self.error(loc, "multiple starred expressions in assignment")
        for elt in elts:
            self.visit_expr(elt.value if elt.kind == "Starred" else elt)

    def validate_keywords(self, keywords):
        keywords = keywords or []
        for i, key in enumerate(keywords):
            if key.arg is None:
                continue
            self.forbidden_name(_loc(key), key.arg, "Store")
            for other in keywords[i + 1:]:
                if other.arg and key.arg == other.arg:
                    self.error(_loc(other), "keyword argument repeated: %s" % key.arg)

    def call(self, e):
        self.validate_keywords(e.keywords)
        self.check_caller(e.func)
        self.visit_expr(e.func)
        self.call_helper(e.args, e.keywords, validated=True)

    def call_helper(self, args, keywords, validated=False):
        if not validated:
            self.validate_keywords(keywords)
        args = args or []
        keywords = keywords or []
        ex_call = len(args) + len(keywords) * 2 > STACK_USE_GUIDELINE or any(
            a.kind == "Starred" for a in args) or any(k.arg is None for k in keywords)
        if not ex_call:
            for a in args:
                self.visit_expr(a)
            for k in keywords:
                self.visit_expr(k.value)
            return
        if len(args) == 1 and args[0].kind == "Starred":
            self.visit_expr(args[0].value)
        else:
            self.starunpack(args)
        for k in keywords:
            self.visit_expr(k.value)

    def check_caller(self, e):
        if e.kind in ("Constant", "Tuple", "List", "ListComp", "Dict", "DictComp", "Set", "SetComp", "GeneratorExp",
                      "JoinedStr", "FormattedValue"):
            self.warn(_loc(e), "'%s' object is not callable; perhaps you missed a comma?" % _infer_type(e))

    def check_subscripter(self, e):
        if e.kind == "Constant":
            v = e.value
            if not (v is None or v is Ellipsis or isinstance(v, (int, float, complex, set, frozenset))):
                return
        elif e.kind not in ("Set", "SetComp", "GeneratorExp", "Lambda"):
            return
        self.warn(_loc(e), "'%s' object is not subscriptable; perhaps you missed a comma?" % _infer_type(e))

    def check_index(self, e, s):
        index_type = _infer_type(s)
        if index_type is None or (s.kind == "Constant" and isinstance(s.value, int)):
            return
        if e.kind == "Constant":
            if not isinstance(e.value, (str, bytes, tuple)):
                return
        elif e.kind not in ("Tuple", "List", "ListComp", "JoinedStr", "FormattedValue"):
            return
        self.warn(_loc(e), "%s indices must be integers or slices, not %s; perhaps you missed a comma?"
                  % (_infer_type(e), index_type))

    def subscript(self, e):
        if e.ctx == "Load":
            self.check_subscripter(e.value)
            self.check_index(e.value, e.slice)
        self.visit_expr(e.value)
        if e.slice.kind == "Slice" and e.slice.step is None and e.ctx != "Del":
            self.slice(e.slice)
        else:
            self.visit_expr(e.slice)

    def slice(self, s):
        for part in (s.lower, s.upper, s.step):
            if part is not None:
                self.visit_expr(part)

    # -- comprehensions ----------------------------------------------------------------------------
    def comprehension(self, e, type_, generators, elt, val):
        scope_type = self.u.scope_type
        entry = self.st.blocks[id(e)]
        is_inlined = entry.comp_inlined
        is_async_generator = entry.coroutine
        outermost = generators[0]
        if is_inlined:
            self.visit_expr(outermost.iter)
        else:
            self.enter_scope(SCOPE_COMPREHENSION, id(e))
        if is_async_generator and type_ != COMP_GENEXP and scope_type not in (SCOPE_ASYNC_FUNCTION,
                                                                              SCOPE_COMPREHENSION):
            self.error(_loc(e), "asynchronous comprehension outside of an asynchronous function")
        self.comprehension_generator(generators, 0, elt, val, type_, is_inlined)
        if is_inlined:
            return
        self.exit_scope()
        self.visit_expr(outermost.iter)

    def comprehension_generator(self, generators, gen_index, elt, val, type_, iter_on_stack):
        gen = generators[gen_index]
        if gen.is_async:
            if not iter_on_stack and gen_index != 0:
                self.visit_expr(gen.iter)
            self.push_fblock(_loc(gen.iter), ASYNC_COMPREHENSION_GENERATOR)
            self.visit_expr(gen.target)
            for cond in gen.ifs or ():
                self.jump_if(cond)
            gen_index += 1
            if gen_index < len(generators):
                self.comprehension_generator(generators, gen_index, elt, val, type_, 0)
            else:
                self.visit_expr(elt)
                if type_ == COMP_DICTCOMP:
                    self.visit_expr(val)
            self.pop_fblock()
            return
        if not iter_on_stack and gen_index != 0:
            it = gen.iter
            elts = it.elts if it.kind in ("List", "Tuple") else None
            if elts is not None and len(elts) == 1 and elts[0].kind != "Starred":
                self.visit_expr(elts[0])
            else:
                self.visit_expr(it)
        self.visit_expr(gen.target)
        for cond in gen.ifs or ():
            self.jump_if(cond)
        gen_index += 1
        if gen_index < len(generators):
            self.comprehension_generator(generators, gen_index, elt, val, type_, 0)
        else:
            self.visit_expr(elt)
            if type_ == COMP_DICTCOMP:
                self.visit_expr(val)

    # -- pattern matching ------------------------------------------------------------------------
    def match(self, s):
        self.visit_expr(s.subject)
        cases = s.cases
        m = cases[-1]
        has_default = _wildcard(m.pattern) and len(cases) > 1
        for i in range(len(cases) - has_default):
            m = cases[i]
            pc = {"stores": [], "allow_irrefutable": m.guard is not None or i == len(cases) - 1}
            self.pattern(m.pattern, pc)
            for name in pc["stores"]:
                self.nameop(_loc(m.pattern), name, "Store")
            if m.guard is not None:
                self.jump_if(m.guard)
            self.stmts(m.body)
        if has_default:
            m = cases[-1]
            if m.guard is not None:
                self.jump_if(m.guard)
            self.stmts(m.body)

    def store_name(self, loc, n, pc):
        if n is None:
            return
        self.forbidden_name(loc, n, "Store")
        if n in pc["stores"]:
            self.error(loc, "multiple assignments to name %r in pattern" % n)
        pc["stores"].append(n)

    def subpattern(self, p, pc):
        allow = pc["allow_irrefutable"]
        pc["allow_irrefutable"] = 1
        self.pattern(p, pc)
        pc["allow_irrefutable"] = allow

    def pattern(self, p, pc):
        k = p.kind
        loc = _loc(p)
        if k == "MatchValue":
            if p.value.kind not in ("Constant", "Attribute"):
                self.error(loc, "patterns may only match literals and attribute lookups")
            self.visit_expr(p.value)
        elif k == "MatchSingleton":
            return
        elif k == "MatchSequence":
            patterns = p.patterns or []
            star = -1
            only_wildcard = 1
            star_wildcard = 0
            for i, q in enumerate(patterns):
                if q.kind == "MatchStar":
                    if star >= 0:
                        self.error(loc, "multiple starred names in sequence pattern")
                    star_wildcard = 1 if q.name is None else 0
                    only_wildcard &= star_wildcard
                    star = i
                    continue
                only_wildcard &= 1 if _wildcard(q) else 0
            if only_wildcard:
                return
            if star_wildcard:
                for i, q in enumerate(patterns):
                    if _wildcard(q) or i == star:
                        continue
                    self.subpattern(q, pc)
            else:
                seen_star = False
                n = len(patterns)
                for i, q in enumerate(patterns):
                    if q.kind == "MatchStar" and not seen_star:
                        if i >= (1 << 8) or n - i - 1 >= (2 ** 31 - 1) >> 8:
                            self.error(loc, "too many expressions in star-unpacking sequence pattern")
                        seen_star = True
                    elif q.kind == "MatchStar":
                        self.error(loc, "multiple starred expressions in sequence pattern")
                for q in patterns:
                    self.subpattern(q, pc)
        elif k == "MatchMapping":
            keys = p.keys or []
            patterns = p.patterns or []
            if len(keys) != len(patterns):
                self.error(loc, "keys (%d) / patterns (%d) length mismatch in mapping pattern"
                           % (len(keys), len(patterns)))
            if not keys and not p.rest:
                return
            seen = set()
            for i, key in enumerate(keys):
                if key is None:
                    self.error(_loc(patterns[i]), "can't use NULL keys in MatchMapping (set 'rest' parameter instead)")
                if key.kind == "Constant":
                    if key.value in seen:
                        self.error(loc, "mapping pattern checks duplicate key (%r)" % (key.value,))
                    seen.add(key.value)
                elif key.kind != "Attribute":
                    self.error(loc, "mapping pattern keys may only match literals and attribute lookups")
                self.visit_expr(key)
            for q in patterns:
                self.subpattern(q, pc)
            if p.rest:
                self.store_name(loc, p.rest, pc)
        elif k == "MatchClass":
            patterns = p.patterns or []
            attrs = p.kwd_attrs or []
            kwd_patterns = p.kwd_patterns or []
            if len(attrs) != len(kwd_patterns):
                self.error(loc, "kwd_attrs (%d) / kwd_patterns (%d) length mismatch in class pattern"
                           % (len(attrs), len(kwd_patterns)))
            if attrs:
                for i, attr in enumerate(attrs):
                    self.forbidden_name(_loc(kwd_patterns[i]), attr, "Store")
                    for j in range(i + 1, len(attrs)):
                        if attrs[j] == attr:
                            self.error(_loc(kwd_patterns[j]), "attribute name repeated in class pattern: %s" % attr)
            self.visit_expr(p.cls)
            for q in patterns + kwd_patterns:
                if _wildcard(q):
                    continue
                self.subpattern(q, pc)
        elif k == "MatchStar":
            self.store_name(loc, p.name, pc)
        elif k == "MatchAs":
            if p.pattern is None:
                if not pc["allow_irrefutable"]:
                    if p.name:
                        self.error(loc, "name capture %r makes remaining patterns unreachable" % p.name)
                    self.error(loc, "wildcard makes remaining patterns unreachable")
                self.store_name(loc, p.name, pc)
                return
            self.pattern(p.pattern, pc)
            self.store_name(loc, p.name, pc)
        elif k == "MatchOr":
            old_stores = pc["stores"]
            old_allow = pc["allow_irrefutable"]
            control = None
            alts = p.patterns or []
            for i, alt in enumerate(alts):
                pc["stores"] = []
                pc["allow_irrefutable"] = (i == len(alts) - 1) and old_allow
                self.pattern(alt, pc)
                stores = pc["stores"]
                if i == 0:
                    control = list(stores)
                elif len(stores) != len(control) or any(name not in stores for name in control):
                    self.error(loc, "alternative patterns bind different names")
            pc["stores"] = old_stores
            pc["allow_irrefutable"] = old_allow
            for name in control or ():
                if name in pc["stores"]:
                    self.error(loc, "multiple assignments to name %r in pattern" % name)
                pc["stores"].append(name)


def _wildcard(p):
    """WILDCARD_CHECK: a MatchAs without a name."""
    return p.kind == "MatchAs" and not p.name


def _loc(node):
    """LOC(x): (lineno, col_offset, end_lineno, end_col_offset) in this module's order."""
    return (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)


def _attr_loc(loc, attr):
    """update_start_location_to_match_attr."""
    lineno, col, end_lineno, end_col = loc
    if lineno != attr.end_lineno:
        lineno = attr.end_lineno
        n = len(attr.attr)
        if n <= attr.end_col_offset:
            col = attr.end_col_offset - n
        else:
            col = -1
            end_col = -1
        end_lineno = max(lineno, end_lineno)
        if lineno == end_lineno:
            end_col = max(col, end_col)
    return (lineno, col, end_lineno, end_col)


# =============================================================================================
# the driver
# =============================================================================================
def run(mod):
    """(error dict or None, warnings) of the stages after parsing, for a CPython-shaped Module."""
    warnings = []
    stage = "future.c"
    try:
        features, location = future_from_ast(mod)
        stage = "ast_opt.c"
        _Optimizer(features, warnings).module(mod)
        stage = "symtable.c"
        st = Symtable(features)
        st.build(mod)
        stage = "compile.c"
        Codegen(st, features, location, warnings).module(mod)
    except _Stop as stop:
        error = dict(stop.error)
        error["site"] = stage          # where CPython raises it (list_cpython_syntax_errors.py)
        return error, warnings
    return None, warnings


def check_module(mod):
    """(error dict or None, warnings) for a CPython-shaped Module (deep trees run with room)."""
    from orionparser.graph.py_deep import call_deep

    if mod is None:
        return None, []
    return call_deep(run, mod)
