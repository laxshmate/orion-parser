"""cfg and dfg of one Python scope (python-property-graph-spec.md §4.3, §4.4, §17).

The cfg follows what CPython 3.13 compiles (``check_py_cfg_bytecode.py`` compares the two over whole corpora):

* every statement (and statement part: a ``for`` header, an ``except`` clause, a ``case``, the ``__exit__`` of a
  ``with``) is a *unit* with a small program: the instructions its code evaluates, in the compiler's order
  (``Eval``).  The program tells whether the unit can raise (an instruction of ``check_py_cfg_bytecode.RAISES``),
  which reads of locals CPython compiles to ``LOAD_FAST_CHECK`` (``maybe_unbound``), and which constant conditions
  the compiler folds;
* exceptions go to the innermost *region*'s handler: the first ``except`` clause of a ``try``, the copy of a
  ``finally`` body laid for exceptions, the ``__exit__`` of a ``with`` (which may swallow the exception:
  ``suppress`` edge), or the scope's ``Exit(how=raise)``;
* unreachable code (after ``return`` / ``raise`` / ``break`` / ``continue``, constant conditions) has no cfg
  edges and ``reachable=False``; handlers stay reachable as long as their ``try`` / ``with`` is (CPython keeps
  them: the ``SETUP_*`` that installs them is reachable);
* ``maybe_unbound`` is CPython's analysis (``flowgraph.c``: ``add_checks_for_loads_of_uninitialized_variables``):
  a local is maybe unbound where a path from the start (or from a ``del``) reaches the read without a store or an
  earlier read; every instruction of a protected range passes its state to the handler.
"""
from __future__ import annotations

from collections import defaultdict
import operator

from . import model as M
from . import py_model as P

DEF_LOCAL, DEF_NONLOCAL = 0x2, 0x8
LOCAL, GLOBAL_EXPLICIT, GLOBAL_IMPLICIT, FREE, CELL = 1, 2, 3, 4, 5
NOT_CONST = object()
STACK_USE_GUIDELINE = 30

EXCEPT, FINALLY, RAISE, ELSE, SUPPRESS = P.EXCEPT, P.FINALLY, P.RAISE, P.ELSE, P.SUPPRESS


# =============================================================================================
# constants (Python/ast_opt.c, 3.13)
# =============================================================================================
MAX_INT_SIZE = 128
MAX_COLLECTION_SIZE = 256
MAX_STR_SIZE = 4096
MAX_TOTAL_ITEMS = 1024


def _number(e):
    n = e.get("n")
    if isinstance(n, dict):
        try:
            return complex(float(n.get("real", 0)), float(n.get("imag", 0)))
        except (TypeError, ValueError):
            return NOT_CONST
    if isinstance(n, str):
        try:
            return int(n)
        except ValueError:
            try:
                return float(n)
            except ValueError:
                return NOT_CONST
    return n


def _check_complexity(obj, limit):
    if isinstance(obj, tuple):
        limit -= len(obj)
        for item in obj:
            if limit < 0:
                break
            limit = _check_complexity(item, limit)
    elif isinstance(obj, frozenset):
        limit -= len(obj)
    return limit


def _safe_multiply(v, w):
    if isinstance(v, int) and isinstance(w, int) and v and w:
        if v.bit_length() + w.bit_length() > MAX_INT_SIZE:
            return NOT_CONST
    elif isinstance(v, int) and isinstance(w, (tuple, frozenset)):
        size = len(w)
        if size and (v < 0 or v > MAX_COLLECTION_SIZE // size):
            return NOT_CONST
        if size and v and _check_complexity(w, MAX_TOTAL_ITEMS // v) < 0:
            return NOT_CONST
    elif isinstance(v, int) and isinstance(w, (str, bytes)):
        size = len(w)
        if size and (v < 0 or v > MAX_STR_SIZE // size):
            return NOT_CONST
    elif isinstance(w, int) and isinstance(v, (tuple, frozenset, str, bytes)):
        return _safe_multiply(w, v)
    return v * w


def _safe_power(v, w):
    if isinstance(v, int) and isinstance(w, int) and v and w > 0:
        vbits = v.bit_length()
        if vbits > MAX_INT_SIZE // w:
            return NOT_CONST
    return v ** w


def _safe_lshift(v, w):
    if isinstance(v, int) and isinstance(w, int) and v and w:
        vbits = v.bit_length()
        if w > MAX_INT_SIZE or vbits > MAX_INT_SIZE - w:
            return NOT_CONST
    return v << w


def _safe_mod(v, w):
    if isinstance(v, (str, bytes)):
        return NOT_CONST
    return v % w


BINOPS = {"+": operator.add, "-": operator.sub, "*": _safe_multiply, "/": operator.truediv,
          "//": operator.floordiv, "%": _safe_mod, "**": _safe_power, "<<": _safe_lshift, ">>": operator.rshift,
          "|": operator.or_, "^": operator.xor, "&": operator.and_}


def const_value(e):
    """The constant CPython's AST optimizer folds ``e`` to, or NOT_CONST."""
    if not isinstance(e, dict):
        return NOT_CONST
    kind = e.get("type")
    if kind == "Num":
        return _number(e)
    if kind == "Constant":
        value = e.get("value")
        return Ellipsis if value == "..." else value
    if kind == "Str":
        parts = e.get("parts")
        if parts is not None:
            if all(isinstance(part, str) for part in parts):
                return "".join(parts)        # an f-string of literal text: LOAD_CONST
            return NOT_CONST
        if "s" not in e:
            return NOT_CONST
        s = e["s"]
        if e.get("bytes"):
            return s.encode("latin-1") if isinstance(s, str) else s
        return s
    if kind == "Name":
        return True if e.get("id") == "__debug__" else NOT_CONST
    if kind == "Tuple":
        if e.get("ctx", "Load") != "Load":
            return NOT_CONST
        values = []
        for elt in e.get("elts") or ():
            v = const_value(elt)
            if v is NOT_CONST:
                return NOT_CONST
            values.append(v)
        return tuple(values)
    if kind == "UnaryOp":
        v = const_value(e.get("operand"))
        if v is NOT_CONST:
            return NOT_CONST
        op = e.get("op")
        try:
            if op == "not":
                return not v
            if op == "-":
                return -v
            if op == "+":
                return +v
            if op == "~":
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    return ~v
        except Exception:      # noqa: BLE001 - not folded, CPython leaves the operation
            return NOT_CONST
        return NOT_CONST
    if kind == "BinOp":
        op = BINOPS.get(e.get("op"))
        if op is None:
            return NOT_CONST
        left = const_value(e.get("left"))
        if left is NOT_CONST:
            return NOT_CONST
        right = const_value(e.get("right"))
        if right is NOT_CONST:
            return NOT_CONST
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                value = op(left, right)
        except Exception:      # noqa: BLE001
            return NOT_CONST
        return value
    if kind == "Subscript":
        if e.get("ctx", "Load") != "Load":
            return NOT_CONST
        value = const_value(e.get("value"))
        if value is NOT_CONST:
            return NOT_CONST
        index = e.get("slice")
        if isinstance(index, dict) and index.get("type") == "Slice":
            return NOT_CONST
        index = const_value(index)
        if index is NOT_CONST:
            return NOT_CONST
        try:
            return value[index]
        except Exception:      # noqa: BLE001
            return NOT_CONST
    return NOT_CONST


def folded_value(e):
    """The constant a value comes to after CPython folds its constant jumps (``(1, 2) or x`` is ``(1, 2)``,
    ``a if __debug__ else b`` is ``a``), or NOT_CONST."""
    c = const_value(e)
    if c is not NOT_CONST or not isinstance(e, dict):
        return c
    kind = e.get("type")
    if kind == "BoolOp":
        is_or = e.get("op") == "or"
        for operand in (e.get("left"), e.get("right")):
            v = folded_value(operand)
            if v is NOT_CONST:
                return NOT_CONST
            t = truth(v)
            if t is None:
                return NOT_CONST
            if operand is e.get("right") or t == is_or:
                return v
        return NOT_CONST
    if kind == "IfExp":
        test = const_value(e.get("test"))
        if test is NOT_CONST or truth(test) is None:
            return NOT_CONST
        return folded_value(e.get("body") if truth(test) else e.get("orelse"))
    return NOT_CONST


def truth(value):
    try:
        return bool(value)
    except Exception:      # noqa: BLE001
        return None


# =============================================================================================
# units and regions
# =============================================================================================
class Unit:
    __slots__ = ("node", "prog", "region", "succ", "virtual", "always_raise", "reach", "index", "owned",
                 "raising", "push_end", "explicit", "kind", "exc_branch")

    def __init__(self, node, prog, region, virtual=False, kind=""):
        self.node = node
        self.prog = prog
        self.region = region
        self.succ = []              # (unit, outcome, branch, exc)
        self.virtual = virtual      # no graph node of its own (CPython code without a location)
        self.always_raise = False   # RAISE_VARARGS / RERAISE at its end
        self.explicit = False       # a `raise` statement (the raise edge is not implicit)
        self.reach = False
        self.index = 0
        self.owned = []             # handler start units installed by this unit (SETUP_*)
        self.raising = False
        self.push_end = False
        self.kind = kind
        self.exc_branch = None      # branch name of the exception edge into this unit


class Region:
    """Where an exception raised in the region goes: ``target`` (the first unit of the handler); a transparent
    region (the cleanup CPython adds around a handler body: ``POP_EXCEPT``, ``RERAISE``) passes it to its parent."""
    __slots__ = ("kind", "target", "parent", "branch", "transparent")

    def __init__(self, kind, target, parent, branch=RAISE):
        self.kind = kind
        self.target = target
        self.parent = parent
        self.branch = branch
        self.transparent = False


# =============================================================================================
# evaluation of expressions (the compiler's order, Python/compile.c 3.13)
# =============================================================================================
class Eval:
    """Runs a unit's program on a state: ``mask`` = bit set of the fast locals that may be unbound."""

    def __init__(self, flow):
        self.flow = flow
        self.mask = 0
        self.handler = None        # callable(mask): the state at an instruction of a protected range
        self.raised = False
        self.checks = set()
        # locals of slot 64 and up (flowgraph.c fast_scan_many_locals): initialised only by a store or load
        # earlier in the same basic block; ``blk`` = those of the current block, ``final`` = mark the checks
        self.blk = set()
        self.final = False
        self.touch = None
        # names a := of this statement has bound: name -> the possible bindings so far ("outer" = the one before
        # the statement); a read records them (dfg: the reaching definitions of a read after a := of its statement)
        self.wstate = {}
        self.wreads = {}

    def new_block(self):
        self.blk = set()

    def high(self, name):
        if self.touch is not None:
            self.touch(name)
        index = self.flow.slot_index.get(name)
        return index is not None and index >= 64

    # -- events --------------------------------------------------------------------------------
    def push(self):
        if self.handler is not None:
            self.handler(self.mask)

    def op(self):
        self.push()
        self.raised = True

    def nop(self):
        self.push()

    def load_fast(self, name, use):
        self.push()
        if self.high(name):
            if name not in self.blk and self.final:
                if use is not None:
                    self.checks.add(use)
                self.raised = True
            self.blk.add(name)
            return
        bit = self.flow.bit(name)
        if self.mask & bit:
            if use is not None:
                self.checks.add(use)
            self.raised = True
            self.mask &= ~bit

    def store_fast(self, name):
        self.push()
        if self.high(name):
            self.blk.add(name)
            return
        self.mask &= ~self.flow.bit(name)

    def delete_fast(self, name, raising=True):
        """DELETE_FAST fails only on an unbound local: it raises where the local may be unbound (CPython's own
        analysis, check_py_cfg_bytecode.fast_unbound)."""
        self.push()
        if self.high(name):
            if raising and name not in self.blk:
                self.raised = True
            self.blk.discard(name)
            return
        bit = self.flow.bit(name)
        if raising and self.mask & bit:
            self.raised = True
        self.mask |= bit

    def clear(self, name):
        self.push()
        if self.high(name):
            self.blk.discard(name)
            return
        self.mask |= self.flow.bit(name)

    # -- names -------------------------------------------------------------------------------
    def load_name(self, e):
        name = e.get("id")
        if name == "__debug__":
            return
        if self.wstate:
            key = self.flow.slot(e, name)
            if key in self.wstate:
                use = self.flow.b.use_at.get(id(e))
                if use is not None:
                    self.wreads[use] = self.wreads.get(use, frozenset()) | self.wstate[key]
        kind = self.flow.name_kind(e, name)
        if kind == "fast":
            self.load_fast(self.flow.slot(e, name), self.flow.b.use_at.get(id(e)))
        else:
            self.op()

    def store_name(self, e, name=None, table=None):
        name = name if name is not None else e.get("id")
        kind = self.flow.name_kind(e, name, store=True, table=table)
        if kind == "fast":
            self.store_fast(self.flow.slot(e, name, table))
        elif kind == "name":
            self.op()          # STORE_NAME: the namespace may be any mapping
        else:
            self.nop()         # STORE_DEREF / STORE_GLOBAL (allocation only)

    def delete_name(self, e):
        name = e.get("id")
        kind = self.flow.name_kind(e, name, store=True)
        if kind == "fast":
            self.delete_fast(self.flow.slot(e, name))
        else:
            self.op()

    # -- branching helpers -------------------------------------------------------------------
    def alt(self, *branches):
        """Exactly one of the branches runs (each a callable); the state after is the union.  Each branch and
        the code after them are basic blocks of their own (a conditional jump, a label)."""
        start = self.mask
        wstart = dict(self.wstate)
        out = None
        wout = {}
        for branch in branches:
            self.mask = start
            self.wstate = dict(wstart)
            self.new_block()
            branch()
            out = self.mask if out is None else out | self.mask
            for key, value in self.wstate.items():
                wout[key] = wout.get(key, frozenset(["outer"]) if key not in wstart else frozenset()) | value
            for key, value in wstart.items():
                if key not in self.wstate:
                    wout[key] = wout.get(key, frozenset()) | value
        self.mask = start if out is None else out
        self.wstate = wout
        self.new_block()

    def maybe(self, branch):
        self.alt(lambda: None, branch)

    def loop(self, body):
        """``body`` runs zero or more times."""
        start = self.mask
        seen = start
        wseen = dict(self.wstate)
        while True:
            self.mask = seen
            self.wstate = dict(wseen)
            self.new_block()
            body()
            new = seen | self.mask
            wnew = dict(wseen)
            for key, value in self.wstate.items():
                wnew[key] = wnew.get(key, frozenset(["outer"])) | value
            if new == seen and wnew == wseen:
                break
            seen = new
            wseen = wnew
        self.mask = seen
        self.wstate = wseen
        self.new_block()

    # -- values ------------------------------------------------------------------------------
    def value(self, e):
        if not isinstance(e, dict):
            return
        if const_value(e) is not NOT_CONST:
            return
        kind = e.get("type")
        method = getattr(self, "v_" + str(kind), None)
        if method is None:
            self.generic(e)
            return
        method(e)

    def generic(self, e):
        for key, child in e.items():
            if key.startswith("_"):
                continue
            if isinstance(child, dict):
                self.value(child)
            elif isinstance(child, list):
                for item in child:
                    if isinstance(item, dict):
                        self.value(item)
        self.op()

    def v_Name(self, e):
        self.load_name(e)

    def v_Str(self, e):
        for part in e.get("parts") or ():
            self.fvalue(part)

    def fvalue(self, part):
        if not isinstance(part, dict):
            return
        if part.get("type") == "FormattedValue":
            self.value(part.get("value"))
            if part.get("conversion"):
                self.op()
            for spec in part.get("format_spec") or ():
                if isinstance(spec, dict):
                    self.fvalue(spec)
            self.op()
        else:
            self.value(part)

    def v_FormattedValue(self, e):
        self.fvalue(e)

    def v_Attribute(self, e):
        self.value(e.get("value"))
        self.op()

    def v_Subscript(self, e):
        self.value(e.get("value"))
        self.slice_value(e.get("slice"))
        self.op()

    def slice_value(self, s):
        if isinstance(s, dict) and s.get("type") == "Slice":
            for field in ("lower", "upper", "step"):
                if s.get(field) is not None:
                    self.value(s[field])
        else:
            self.value(s)

    def v_Slice(self, e):
        for field in ("lower", "upper", "step"):
            if e.get(field) is not None:
                self.value(e[field])

    def v_Starred(self, e):
        self.value(e.get("value"))
        self.op()

    def sequence(self, elts, kind):
        elts = elts or []
        starred = any(isinstance(x, dict) and x.get("type") == "Starred" for x in elts)
        consts = [const_value(x) for x in elts]
        if not starred and len(elts) > 2 and all(c is not NOT_CONST for c in consts):
            if kind != "Tuple":
                self.nop()       # BUILD_LIST/SET 0 + LIST_EXTEND / SET_UPDATE of a constant: no error
            return
        for x in elts:
            if isinstance(x, dict) and x.get("type") == "Starred":
                if const_value(x.get("value")) is not NOT_CONST:
                    self.nop()   # LIST_EXTEND / SET_UPDATE of a constant: no error
                    continue
                self.value(x.get("value"))
                self.op()        # LIST_EXTEND / SET_UPDATE
            else:
                self.value(x)
                if kind == "Set":
                    self.op()    # BUILD_SET / SET_ADD hash the item
        if kind == "Set" and not elts:
            pass

    def v_Tuple(self, e):
        self.sequence(e.get("elts"), "Tuple")

    def v_List(self, e):
        self.sequence(e.get("elts"), "List")

    def v_Set(self, e):
        self.sequence(e.get("elts"), "Set")

    def v_Dict(self, e):
        keys = e.get("keys") or []
        values = e.get("values") or []
        n = len(values)
        elements = 0

        def subdict(begin, end):
            count = end - begin
            big = count * 2 > STACK_USE_GUIDELINE
            if count > 1 and not big and all(const_value(keys[i]) is not NOT_CONST for i in range(begin, end)):
                for i in range(begin, end):
                    self.value(values[i])
                return
            for i in range(begin, end):
                self.value(keys[i])
                self.value(values[i])
                if big:
                    self.op()      # MAP_ADD
            if not big:
                self.op()          # BUILD_MAP n (n > 0) hashes the keys
        have_dict = False
        for i in range(n):
            if keys[i] is None:
                if elements:
                    subdict(i - elements, i)
                    if have_dict:
                        self.op()
                    have_dict = True
                    elements = 0
                have_dict = True
                self.value(values[i])
                self.op()          # DICT_UPDATE
            else:
                if elements * 2 > STACK_USE_GUIDELINE:
                    subdict(i - elements, i + 1)
                    if have_dict:
                        self.op()
                    have_dict = True
                    elements = 0
                else:
                    elements += 1
        if elements:
            subdict(n - elements, n)
            if have_dict:
                self.op()

    def v_BinOp(self, e):
        self.value(e.get("left"))
        self.value(e.get("right"))
        self.op()

    def v_UnaryOp(self, e):
        operand = e.get("operand")
        self.value(operand)
        if e.get("op") == "not":
            if not bool_producing(operand):
                self.op()          # TO_BOOL
            return
        self.op()

    def boolop_operands(self, e):
        out = []
        op = e.get("op")

        def walk(x):
            if isinstance(x, dict) and x.get("type") == "BoolOp" and x.get("op") == op and not x.get("_paren"):
                walk(x.get("left"))
                walk(x.get("right"))
            else:
                out.append(x)
        walk(e.get("left"))
        walk(e.get("right"))
        return out

    def v_BoolOp(self, e):
        operands = self.boolop_operands(e)
        is_or = e.get("op") == "or"
        self._boolop(operands, is_or)

    def _boolop(self, operands, is_or):
        first, rest = operands[0], operands[1:]
        if not rest:
            self.value(first)
            return
        c = const_value(first)
        if c is not NOT_CONST:
            t = truth(c)
            if t is None:
                self.op()
                self.maybe(lambda: self._boolop(rest, is_or))
                return
            if t == is_or:
                return             # the jump is always taken: the rest is unreachable
            self._boolop(rest, is_or)
            return
        self.value(first)
        self.op()                  # COPY 1; TO_BOOL
        self.maybe(lambda: self._boolop(rest, is_or))

    def compare_chain(self, e):
        """The operands and operators of a comparison: chained ``a < b < c`` is nested in the parser's tree."""
        ops = []
        operands = []
        node = e
        while isinstance(node, dict) and node.get("type") == "Compare":
            ops.append(node.get("op"))
            operands.append(node.get("right"))
            left = node.get("left")
            if isinstance(left, dict) and left.get("type") == "Compare" and not left.get("_paren"):
                node = left
                continue
            operands.append(left)
            break
        ops.reverse()
        operands.reverse()
        return operands, ops

    def v_Compare(self, e):
        operands, ops = self.compare_chain(e)
        if len(ops) == 1:
            self.value(operands[0])
            self.value(operands[1])
            if ops[0] not in ("is", "is not"):
                self.op()
            return
        self.value(operands[0])

        def step(k):
            self.value(operands[k + 1])
            if ops[k] not in ("is", "is not"):
                self.op()
            if k + 1 < len(ops):
                self.op()          # COPY 1; TO_BOOL
                self.maybe(lambda: step(k + 1))
        step(0)

    def v_IfExp(self, e):
        t, f = self.jump(e.get("test"))
        outs = []
        start = self.mask
        wstart = dict(self.wstate)
        wouts = []
        if t is not None:
            self.mask = t
            self.value(e.get("body"))
            outs.append(self.mask)
            wouts.append(self.wstate)
        if f is not None:
            self.mask = f
            self.wstate = dict(wstart)
            self.new_block()       # the jump's target
            self.value(e.get("orelse"))
            outs.append(self.mask)
            wouts.append(self.wstate)
        merged = {}
        for w in wouts:
            for key in set(w) | set(merged):
                merged[key] = merged.get(key, frozenset()) | w.get(key, wstart.get(key, frozenset(["outer"])))
        self.wstate = merged if wouts else wstart
        self.mask = start
        if outs:
            m = 0
            for o in outs:
                m |= o
            self.mask = m
        self.new_block()           # the label after the two branches

    def v_NamedExpr(self, e):
        self.value(e.get("value"))
        self.walrus_store(e.get("target"))

    def walrus_store(self, target):
        kind, name, table = self.flow.walrus_kind(target)
        use = self.flow.b.use_at.get(id(target))
        if use is not None:
            self.wstate[name] = frozenset([use])
        if kind == "fast":
            self.store_fast(name)
        elif kind == "name":
            self.op()
        else:
            self.nop()

    def v_Await(self, e):
        self.value(e.get("value"))
        self.op()
        self.new_block()           # SEND ... END_SEND: a loop of its own

    def v_Yield(self, e):
        if e.get("value") is not None:
            self.value(e.get("value"))
        self.op()

    def v_YieldFrom(self, e):
        self.value(e.get("value"))
        self.op()
        self.new_block()

    def call_args(self, args):
        positional = [a for a in args or () if not (isinstance(a, dict) and a.get("type") in ("keyword", "DictUnpack"))]
        keywords = [a for a in args or () if isinstance(a, dict) and a.get("type") in ("keyword", "DictUnpack")]
        for a in positional:
            if isinstance(a, dict) and a.get("type") == "Starred":
                self.value(a.get("value"))
            else:
                self.value(a)
        for k in keywords:
            self.value(k.get("value"))

    def v_Call(self, e):
        self.value(e.get("func"))
        self.call_args(e.get("args"))
        self.op()

    def v_Lambda(self, e):
        for param in e.get("params") or ():
            if param.get("default") is not None:
                self.value(param["default"])
        self.flow.created(e)

    def v_keyword(self, e):
        self.value(e.get("value"))

    def v_DictUnpack(self, e):
        self.value(e.get("value"))

    def v_GeneratorExp(self, e):
        gens = e.get("generators") or []
        if gens:
            self.value(gens[0].get("iter"))
        self.op()                  # GET_ITER / CALL
        self.flow.created(e)

    def comprehension(self, e):
        """An inlined list / set / dict comprehension (PEP 709)."""
        flow = self.flow
        gens = e.get("generators") or []
        self.value(gens[0].get("iter"))
        self.op()                  # GET_ITER
        saved = flow.comp_saved(e)
        for name in saved:
            self.clear(name)       # LOAD_FAST_AND_CLEAR
        if saved:
            self.nop()             # SWAP
        outer_handler = self.handler
        saved_mask = 0
        for name in saved:
            saved_mask |= flow.bit(name)
        cleanup = [0]
        if saved:
            def inner(mask):
                cleanup[0] |= mask
            self.handler = inner
        kind = e.get("type")

        def gen(k):
            g = gens[k]
            if k:
                self.value(g.get("iter"))
                self.op()          # GET_ITER

            def body():
                self.op()          # FOR_ITER
                self.new_block()
                self.target(g.get("target"), comp=e)
                cont = self.mask
                ifs = g.get("ifs") or []
                alive = True
                outs = []
                for cond in ifs:
                    self.mask = cont
                    t, f = self.jump(cond)
                    if f is not None:
                        outs.append(f)
                    if t is None:
                        alive = False
                        break
                    cont = t
                if alive:
                    self.mask = cont
                    if k + 1 < len(gens):
                        gen(k + 1)
                    else:
                        if kind == "DictComp":
                            self.value(e.get("key"))
                            self.value(e.get("value"))
                            self.op()      # MAP_ADD
                        else:
                            self.value(e.get("elt"))
                            if kind == "SetComp":
                                self.op()  # SET_ADD
                    outs.append(self.mask)
                m = 0
                for o in outs:
                    m |= o
                self.mask = m
            self.loop(body)
        gen(0)
        if saved:
            self.handler = outer_handler
            if outer_handler is not None and cleanup[0]:
                # the cleanup restores the saved locals (STORE_FAST_MAYBE_NULL) and re-raises
                outer_handler(cleanup[0])
                outer_handler(cleanup[0] | saved_mask)
            for name in saved:
                self.clear(name)   # STORE_FAST_MAYBE_NULL
            self.nop()

    def v_ListComp(self, e):
        self.comprehension(e)

    def v_SetComp(self, e):
        self.comprehension(e)

    def v_DictComp(self, e):
        self.comprehension(e)

    # -- jumps ---------------------------------------------------------------------------------
    def jump(self, e):
        """``e`` as a condition: (state when true, state when false); None = that outcome never happens.  The code
        after a conditional jump is a basic block of its own."""
        result = self._jump(e)
        self.new_block()
        return result

    def _jump(self, e):
        start = self.mask
        c = const_value(e)
        if c is not NOT_CONST:
            t = truth(c)
            if t is None:
                self.op()
                return self.mask, self.mask
            return (start, None) if t else (None, start)
        kind = e.get("type") if isinstance(e, dict) else None
        if kind == "UnaryOp" and e.get("op") == "not":
            t, f = self.jump(e.get("operand"))
            return f, t
        if kind == "BoolOp":
            operands = self.boolop_operands(e)
            is_or = e.get("op") == "or"
            return self._jump_bool(operands, is_or)
        if kind == "IfExp":
            t, f = self.jump(e.get("test"))
            ts, fs = [], []
            if t is not None:
                self.mask = t
                a, b = self.jump(e.get("body"))
                ts.append(a)
                fs.append(b)
            if f is not None:
                self.mask = f
                a, b = self.jump(e.get("orelse"))
                ts.append(a)
                fs.append(b)
            return _union(ts), _union(fs)
        if kind == "Compare":
            operands, ops = self.compare_chain(e)
            if len(ops) > 1:
                self.value(operands[0])
                fails = []
                for k, opname in enumerate(ops):
                    self.value(operands[k + 1])
                    if opname not in ("is", "is not"):
                        self.op()
                    fails.append(self.mask)
                return self.mask, _union(fails)
            self.value(operands[0])
            self.value(operands[1])
            if ops[0] not in ("is", "is not"):
                self.op()
            return self.mask, self.mask
        self.value(e)
        self.op()                  # TO_BOOL
        return self.mask, self.mask

    def _jump_bool(self, operands, is_or):
        # and: every operand must be true; or: one true operand is enough
        exits = []                 # states of the short-circuit outcome (false for and, true for or)
        for k, x in enumerate(operands):
            t, f = self.jump(x)
            short, go_on = (t, f) if is_or else (f, t)
            if short is not None:
                exits.append(short)
            if go_on is None:
                other = None
                break
            self.mask = go_on
            other = go_on
        result_short = _union(exits)
        if is_or:
            return result_short, other
        return other, result_short

    # -- targets ---------------------------------------------------------------------------------
    def target(self, t, comp=None):
        if not isinstance(t, dict):
            return
        kind = t.get("type")
        if kind == "Name":
            self.store_name(t)
        elif kind == "Attribute":
            self.value(t.get("value"))
            self.op()
        elif kind == "Subscript":
            self.value(t.get("value"))
            self.slice_value(t.get("slice"))
            self.op()
        elif kind in ("Tuple", "List"):
            self.op()              # UNPACK_SEQUENCE / UNPACK_EX
            self.unpacked(t)
        elif kind == "Starred":
            self.target(t.get("value"))

    def unpacked(self, t):
        for elt in t.get("elts") or ():
            if isinstance(elt, dict) and elt.get("type") == "Starred":
                self.target(elt.get("value"))
            else:
                self.target(elt)

    def delete(self, t):
        if not isinstance(t, dict):
            return
        kind = t.get("type")
        if kind == "Name":
            self.delete_name(t)
        elif kind == "Attribute":
            self.value(t.get("value"))
            self.op()
        elif kind == "Subscript":
            self.value(t.get("value"))
            self.slice_value(t.get("slice"))
            self.op()
        elif kind in ("Tuple", "List"):
            for elt in t.get("elts") or ():
                self.delete(elt)


def _union(masks):
    out = None
    for m in masks:
        if m is None:
            continue
        out = m if out is None else out | m
    return out


def bool_producing(e):
    """An expression whose last instruction leaves a bool, so CPython drops the TO_BOOL after it."""
    if not isinstance(e, dict):
        return False
    kind = e.get("type")
    if kind == "Compare":
        return True
    if kind == "UnaryOp" and e.get("op") == "not":
        return True
    return False


# =============================================================================================
# patterns (compiler_pattern)
# =============================================================================================
def _pattern(ev, p, stores):
    """Events of a ``case`` pattern; capture names (AST dicts) are appended to ``stores`` (stored after the
    match succeeded)."""
    if not isinstance(p, dict):
        return
    kind = p.get("type")
    if kind == "Name":
        if p.get("id") != "_":
            stores.append(p)
        return
    if kind == "MatchAs":
        if p.get("pattern") is not None:
            _pattern(ev, p["pattern"], stores)
        if p.get("name") and p.get("name") != "_":
            stores.append(p)
        return
    if kind == "BinOp" and p.get("op") == "|":
        alts = []

        def flatten(x):
            if isinstance(x, dict) and x.get("type") == "BinOp" and x.get("op") == "|" and not x.get("_paren"):
                flatten(x["left"])
                flatten(x["right"])
            else:
                alts.append(x)
        flatten(p["left"])
        flatten(p["right"])
        found = []
        branches = []
        for alt in alts:
            def run(alt=alt):
                inner = []
                _pattern(ev, alt, inner)
                if not found:
                    found.extend(inner)
            branches.append(run)
        ev.alt(*branches)
        stores.extend(found)
        return
    if kind in ("List", "Tuple"):
        elts = p.get("elts") or []
        only_star_wildcard = len(elts) == 1 and isinstance(elts[0], dict) and elts[0].get("type") == "Starred" \
            and _wildcard(elts[0].get("value"))
        if not only_star_wildcard:
            ev.op()                # GET_LEN / COMPARE_OP / UNPACK / BINARY_SUBSCR
        for elt in elts:
            if isinstance(elt, dict) and elt.get("type") == "Starred":
                value = elt.get("value")
                if isinstance(value, dict) and value.get("type") == "Name" and value.get("id") != "_":
                    stores.append(value)
            else:
                _pattern(ev, elt, stores)
        return
    if kind == "Dict":
        keys = p.get("keys") or []
        values = p.get("values") or []
        real = [k for k in keys if k is not None]
        for key in real:
            ev.value(key)
        if real:
            ev.op()                # GET_LEN / MATCH_KEYS
        for key, value in zip(keys, values):
            if key is None:
                ev.op()            # BUILD_MAP / DICT_UPDATE / DELETE_SUBSCR for **rest
                if isinstance(value, dict) and value.get("type") == "Name":
                    stores.append(value)
            else:
                _pattern(ev, value, stores)
        return
    if kind == "Call":
        ev.value(p.get("func"))
        ev.op()                    # MATCH_CLASS
        for arg in p.get("args") or ():
            if isinstance(arg, dict) and arg.get("type") == "keyword":
                _pattern(ev, arg.get("value"), stores)
            else:
                _pattern(ev, arg, stores)
        return
    if kind == "Constant" and p.get("value") in (None, True, False):
        return                     # singleton: IS_OP
    ev.value(p)
    ev.op()                        # COMPARE_OP ==


def _wildcard(p):
    return isinstance(p, dict) and p.get("type") == "Name" and p.get("id") == "_"


def _irrefutable_pattern(p):
    if not isinstance(p, dict):
        return False
    kind = p.get("type")
    if kind == "Name":
        return True
    if kind == "MatchAs":
        return _irrefutable_pattern(p.get("pattern")) if p.get("pattern") is not None else True
    if kind == "BinOp" and p.get("op") == "|":
        return _irrefutable_pattern(p["left"]) or _irrefutable_pattern(p["right"])
    return False


def find_ann(stmts):
    """compile.c ``find_ann``: an annotated assignment in the body (not in nested scopes, not in ``match``)."""
    for s in stmts or ():
        if not isinstance(s, dict):
            continue
        kind = s.get("type")
        if kind == "AnnAssign":
            return True
        if kind in ("For", "AsyncFor", "While", "If"):
            if find_ann(s.get("body")) or find_ann(s.get("orelse")):
                return True
        elif kind in ("With", "AsyncWith"):
            if find_ann(s.get("body")):
                return True
        elif kind == "Try":
            if any(find_ann(h.get("body")) for h in s.get("handlers") or ()):
                return True
            if find_ann(s.get("body")) or find_ann(s.get("finalbody")) or find_ann(s.get("orelse")):
                return True
    return False


def is_docstring(s):
    if not isinstance(s, dict) or s.get("type") != "Expr":
        return False
    value = s.get("value")
    return isinstance(value, dict) and value.get("type") == "Str" and not value.get("parts") \
        and not value.get("bytes") and "s" in value


def _deletes_anything(items):
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") in ("Tuple", "List"):
            if _deletes_anything(item.get("elts") or []):
                return True
            continue
        return True
    return False


def _swappable(target, value):
    """``a, b = c, d`` (no star, same length): CPython turns BUILD_TUPLE + UNPACK_SEQUENCE into SWAP (2 or 3
    items) or unpacks a tuple it has just built (cannot fail)."""
    if not (isinstance(target, dict) and target.get("type") in ("Tuple", "List")):
        return False
    if not (isinstance(value, dict) and value.get("type") == "Tuple"):
        return False
    telts = target.get("elts") or []
    velts = value.get("elts") or []
    if len(telts) != len(velts):
        return False
    if any(isinstance(x, dict) and x.get("type") == "Starred" for x in telts + velts):
        return False
    return const_value(value) is NOT_CONST


def _const_unpack(target, value):
    """``a, b = 1, 2``: UNPACK_SEQUENCE of a constant tuple of the right length cannot fail."""
    if not (isinstance(target, dict) and target.get("type") in ("Tuple", "List")):
        return False
    telts = target.get("elts") or []
    if any(isinstance(x, dict) and x.get("type") == "Starred" for x in telts):
        return False
    c = folded_value(value)
    return isinstance(c, tuple) and len(c) == len(telts)


# =============================================================================================
# one scope
# =============================================================================================
EXPRESSION_SCOPES = ("lambda", "genexpr", "type params", "type variable", "type alias")
# units after which the next code starts a basic block (a jump), units that start one (a label)
PRE_BINDING_KINDS = ("for-head", "except", "case", "case-next")
NO_FALLTHROUGH_KINDS = ("jump", "with-exit", "reraise", "assert-raise", "try")
LABEL_KINDS = ("for-head", "while-top", "with-store", "except", "case-next", "loop-body", "finally-exc", "R", "X")


class ScopeFlow:
    """cfg of one scope: units with programs, regions, frames; then reachability, maybe_unbound, edges, dfg."""

    def __init__(self, builder, table, entry, exit_, raise_exit, kind, body=None, expr=None, expr_node=None):
        self.b = builder
        self.table = table
        self.entry = entry
        self.exit = exit_
        self.raise_exit = raise_exit
        self.kind = kind
        self.body = body
        self.expr = expr
        self.expr_node = expr_node
        self.units = []
        self.loops = []
        self.frames = []
        self.copies = None
        self.copy_label = None
        self.bits = {}
        self.region = None
        self.first_stmt_ops = 0
        self.slot_index = {}
        self.recording = False
        self.walrus_reads = {}      # Use -> the := of its own statement (or "outer") it may read

    # -- names -----------------------------------------------------------------------------------
    def bit(self, name):
        bit = self.bits.get(name)
        if bit is None:
            bit = self.bits[name] = 1 << len(self.bits)
        return bit

    def mangled(self, name, table=None):
        return self.b.mangle_in(table or self.table, name)

    def name_kind(self, e, name, store=False, table=None):
        info = self.b.name_info.get(id(e)) if e is not None else None
        if info is not None:
            table, mangled = info
        else:
            table = table or self.table
            mangled = self.b.mangle_in(table, name)
        return self.kind_of(table, mangled)

    def slot(self, e, name, table=None):
        info = self.b.name_info.get(id(e)) if e is not None else None
        if info is not None:
            return info[1]
        return self.b.mangle_in(table or self.table, name)

    def kind_of(self, table, mangled):
        """How CPython compiles the name: fast / deref / global / name (compiler_nameop)."""
        t = table
        while t.inlined:
            flags = t.symbols.get(mangled, 0)
            scope = t.scopes.get(mangled)
            if flags & DEF_LOCAL and not flags & DEF_NONLOCAL:
                return "deref" if scope == CELL else "fast"
            if scope == CELL:
                return "deref"
            parent = t.parent
            if parent is not None and parent.kind == "class" and not parent.inlined:
                return "deref" if scope == FREE else "global"
            t = parent
        scope = self.b.scope_of(t, mangled)
        function_like = t.kind == "function"
        if scope == LOCAL:
            return "fast" if function_like else "name"
        if scope in (CELL, FREE):
            return "deref"
        if scope == GLOBAL_EXPLICIT:
            return "global"
        return "global" if function_like else "name"

    def walrus_kind(self, target):
        info = self.b.name_info.get(id(target))
        if info is None:
            return "fast", target.get("id"), None
        table, mangled = info
        return self.kind_of(table, mangled), mangled, table

    def comp_saved(self, e):
        """Names an inlined comprehension saves and clears (LOAD_FAST_AND_CLEAR): its bound locals."""
        table = self.b.st.tables.get(id(e))
        if table is None or not table.inlined:
            return []
        parent = table.parent
        in_class = parent is not None and parent.kind == "class" and not parent.inlined
        out = []
        for name, flags in table.symbols.items():
            if (flags & DEF_LOCAL and not flags & DEF_NONLOCAL) or in_class:
                if table.scopes.get(name) == CELL:
                    continue
                out.append(name)
        return out

    # -- building ------------------------------------------------------------------------------------
    def unit(self, node, prog=None, virtual=False, kind="", region=None):
        u = Unit(node, prog, region if region is not None else self.region, virtual=virtual, kind=kind)
        u.index = len(self.units)
        self.units.append(u)
        return u

    def link(self, preds, unit):
        for source, outcome, branch, exc in preds:
            source.succ.append((unit, outcome, branch, exc))

    def node_of(self, key):
        node = self.b.stmt_of.get(key)
        if node is None or self.copies is None:
            return node
        found = self.copies.get(node)
        if found is None:
            found = self.b.copy_node(node, self.copy_label)
            self.copies[node] = found
        return found

    def copy(self, node, label):
        if self.copy_label:
            label = f"{self.copy_label}.{label}"
        return self.b.copy_node(node, label)

    def static_outcomes(self, prog):
        ev = Eval(self)
        ev.mask = 0
        result = prog(ev) if prog is not None else None
        if isinstance(result, dict):
            return {k for k, v in result.items() if v is not None}
        return {None}

    def items(self, body, preds):
        for s in body or ():
            preds = self.stmt(s, preds)
        return preds

    def simple(self, node, prog, preds, kind=""):
        if self.first_stmt_ops:
            inner = prog
            self.first_stmt_ops = 0

            def prog(ev, inner=inner):
                ev.op()            # SETUP_ANNOTATIONS (module): at the first statement's location
                return inner(ev) if inner is not None else None
        u = self.unit(node, prog, kind=kind)
        self.link(preds, u)
        return u

    def no_code(self, node):
        self.b.nodes[node]["no_code"] = True

    # -- statements -----------------------------------------------------------------------------------
    def stmt(self, s, preds):
        if not isinstance(s, dict):
            return preds
        kind = s.get("type")
        node = self.node_of(id(s))
        if node is None:
            return preds
        b = self.b
        if kind == "Expr":
            value = s.get("value")
            if self.kind == "function" and b.docstring_stmt.get(id(s)):
                self.no_code(node)
                u = self.simple(node, None, preds)
                return [(u, None, M.FLOW, False)]
            if self.kind in ("module", "class") and self.body and self.body[0] is s and is_docstring(s):
                u = self.simple(node, lambda ev: ev.op(), preds)     # __doc__ = ... (STORE_NAME)
                return [(u, None, M.FLOW, False)]
            u = self.simple(node, lambda ev: ev.value(value), preds)
            return [(u, None, M.FLOW, False)]
        if kind == "Assign":
            targets = []
            value = s
            while isinstance(value, dict) and value.get("type") == "Assign":
                targets.append(value["target"])
                value = value["value"]

            def prog(ev, targets=targets, value=value):
                if len(targets) == 1 and _swappable(targets[0], value):
                    for elt in value.get("elts") or ():
                        ev.value(elt)
                    ev.unpacked(targets[0])
                    return None
                if len(targets) == 1 and _const_unpack(targets[0], value):
                    ev.unpacked(targets[0])
                    return None
                ev.value(value)
                for t in targets:
                    ev.target(t)
                return None
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind == "AugAssign":
            target = s.get("target")
            value = s.get("value")

            def prog(ev):
                if isinstance(target, dict) and target.get("type") == "Name":
                    ev.load_name(target)
                    ev.value(value)
                    ev.op()
                    ev.store_name(target)
                else:
                    if isinstance(target, dict) and target.get("type") == "Attribute":
                        ev.value(target.get("value"))
                    elif isinstance(target, dict) and target.get("type") == "Subscript":
                        ev.value(target.get("value"))
                        ev.slice_value(target.get("slice"))
                    ev.op()
                    ev.value(value)
                    ev.op()
                return None
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind == "AnnAssign":
            target = s.get("target")
            value = s.get("value")
            annotation = s.get("annotation")
            module_or_class = self.kind in ("module", "class")
            simple = isinstance(target, dict) and target.get("type") == "Name" and not target.get("_paren")
            future = b.future_annotations
            name_target = isinstance(target, dict) and target.get("type") == "Name"
            if value is None and name_target and (not module_or_class or (not simple and future)):
                self.no_code(node)

            def prog(ev):
                if value is not None:
                    ev.value(value)
                    ev.target(target)
                if name_target:
                    if simple and module_or_class:
                        if not future:
                            ev.value(annotation)
                        ev.op()      # LOAD_NAME __annotations__ / STORE_SUBSCR
                elif value is None and isinstance(target, dict):
                    if target.get("type") == "Attribute":
                        ev.value(target.get("value"))
                    elif target.get("type") == "Subscript":
                        ev.value(target.get("value"))
                        ev.slice_value(target.get("slice"))
                if not simple and not future and module_or_class:
                    ev.value(annotation)
                return None
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind == "Delete":
            target = s.get("target")
            items = target["elts"] if isinstance(target, dict) and target.get("type") == "Tuple" \
                and not target.get("_paren") else [target]
            if not _deletes_anything(items):
                self.no_code(node)         # del () deletes nothing: no instruction

            def prog(ev):
                for item in items:
                    ev.delete(item)
                return None
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind in ("Global", "Nonlocal"):
            self.no_code(node)
            u = self.simple(node, None, preds)
            return [(u, None, M.FLOW, False)]
        if kind == "Pass":
            u = self.simple(node, None, preds, kind="pass")
            return [(u, None, M.FLOW, False)]
        if kind == "Assert":
            test = s.get("test")
            msg = s.get("msg")

            def prog(ev):
                t, f = ev.jump(test)
                fail = None
                if f is not None:
                    ev.mask = f
                    if msg is not None:
                        ev.value(msg)
                    ev.op()          # CALL AssertionError
                    fail = ev.mask
                return {"true": t, "false": fail}
            u = self.simple(node, prog, preds)
            outs = self.static_outcomes(prog)
            if "false" in outs:
                rr = self.unit(None, None, virtual=True, kind="assert-raise")
                rr.always_raise = True
                rr.explicit = True
                self.link([(u, "false", RAISE, False)], rr)
            return [(u, "true", M.FLOW, False)] if "true" in outs else []
        if kind in ("Import", "ImportFrom"):
            names = s.get("names") or []
            table = self.table

            def prog(ev):
                if kind == "ImportFrom":
                    ev.op()          # IMPORT_NAME
                for k, alias in enumerate(names):
                    name = alias.get("name") if isinstance(alias, dict) else None
                    as_name = alias.get("alias") if isinstance(alias, dict) else None
                    if kind == "Import":
                        ev.op()      # IMPORT_NAME (+ IMPORT_FROM for a dotted name with "as")
                        stored = as_name if as_name else (name or "").split(".")[0]
                    else:
                        if name == "*":
                            ev.op()  # CALL_INTRINSIC_1 IMPORT_STAR
                            continue
                        ev.op()      # IMPORT_FROM
                        stored = as_name or name
                    ev.store_name(None, stored, table=table)
                return None
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind in ("FunctionDef", "AsyncFunctionDef"):
            u = self.simple(node, lambda ev: self.def_prog(ev, s), preds)
            return [(u, None, M.FLOW, False)]
        if kind == "ClassDef":
            u = self.simple(node, lambda ev: self.class_prog(ev, s), preds)
            return [(u, None, M.FLOW, False)]
        if kind == "TypeAlias":
            table = self.table

            def prog(ev):
                ev.op()              # CALL_INTRINSIC_1 TYPEALIAS
                ev.store_name(None, s["name"], table=table)
                self.created(s)
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind == "Return":
            value = s.get("value")
            u = self.simple(node, (lambda ev: ev.value(value)) if value is not None else None, preds)
            self.leave([(u, None, M.RETURN, False)], "return")
            return []
        if kind == "Raise":
            exc = s.get("exc")
            cause = s.get("cause")

            def prog(ev):
                if exc is not None:
                    ev.value(exc)
                if cause is not None:
                    ev.value(cause)
                return None
            u = self.simple(node, prog, preds)
            u.always_raise = True
            u.explicit = True
            return []
        if kind in ("Yield", "YieldFrom", "Await"):
            def prog(ev):
                if s.get("value") is not None:
                    ev.value(s.get("value"))
                ev.op()              # YIELD_VALUE / SEND / GET_AWAITABLE
            u = self.simple(node, prog, preds)
            return [(u, None, M.FLOW, False)]
        if kind in ("Break", "Continue"):
            u = self.simple(node, None, preds, kind="jump")
            self.leave([(u, None, M.BREAK if kind == "Break" else M.CONTINUE, False)], kind.lower())
            return []
        if kind == "If":
            test = s.get("test")

            def prog(ev):
                t, f = ev.jump(test)
                return {"true": t, "false": f}
            u = self.simple(node, prog, preds)
            outs = self.static_outcomes(prog)
            then = self.items(s.get("body"), [(u, "true", M.TRUE, False)] if "true" in outs else [])
            orelse = s.get("orelse") or []
            start = [(u, "false", M.FALSE, False)] if "false" in outs else []
            other = self.items(orelse, start) if orelse else start
            return then + other
        if kind == "While":
            return self.while_stmt(s, node, preds)
        if kind in ("For", "AsyncFor"):
            return self.for_stmt(s, node, preds, kind == "AsyncFor")
        if kind == "Try":
            return self.try_stmt(s, node, preds)
        if kind in ("With", "AsyncWith"):
            return self.with_stmt(s, node, preds)
        if kind == "Match":
            return self.match_stmt(s, node, preds)
        u = self.simple(node, None, preds)
        return [(u, None, M.FLOW, False)]

    def def_prog(self, ev, s):
        for deco in s.get("decorators") or ():
            ev.value(deco)
        params = s.get("params") or []
        for p in params:
            if p.get("default") is not None:
                ev.value(p["default"])
        if s.get("type_params"):
            ev.op()                  # the generic parameters' code is called
        elif not self.b.future_annotations:
            for p in params:
                if p.get("annotation") is not None:
                    ev.value(p["annotation"])
            if s.get("returns") is not None:
                ev.value(s["returns"])
        for _ in s.get("decorators") or ():
            ev.op()                  # CALL the decorator
        ev.store_name(None, s["name"], table=self.table)
        self.created(s)

    def class_prog(self, ev, s):
        for deco in s.get("decorators") or ():
            ev.value(deco)
        ev.op()                      # LOAD_BUILD_CLASS / CALL
        if not s.get("type_params"):
            args = s.get("bases") or ()
            positional = [a for a in args if not (isinstance(a, dict) and a.get("type") in ("keyword", "DictUnpack"))]
            keywords = [a for a in args if isinstance(a, dict) and a.get("type") in ("keyword", "DictUnpack")]
            for a in positional:
                ev.value(a.get("value") if isinstance(a, dict) and a.get("type") == "Starred" else a)
            for k in keywords:
                ev.value(k.get("value"))
        ev.store_name(None, s["name"], table=self.table)
        self.created(s)

    # -- leaving through frames ----------------------------------------------------------------------
    def leave(self, preds, kind):
        """``preds`` leave by ``kind`` (return / break / continue) through the open frames."""
        if not preds:
            return
        branch_of = {"return": M.RETURN, "break": M.BREAK, "continue": M.CONTINUE}[kind]
        preds = [(u, o, branch_of if br == M.FLOW else br, e) for u, o, br, e in preds]
        frames = self.frames
        if kind in ("break", "continue"):
            if not self.loops:
                return
            loop = self.loops[-1]
            frames = self.frames[loop["frames"]:]
            if not frames:
                if kind == "break":
                    loop["breaks"].extend(preds)
                else:
                    self.link([(u, o, M.CONTINUE if br == M.FLOW else br, e) for u, o, br, e in preds], loop["head"])
                return
        if frames:
            frames[-1]["pending"][kind].extend(preds)
            return
        self.link(preds, self.exit_unit)

    # -- loops -----------------------------------------------------------------------------------------
    def while_stmt(self, s, node, preds):
        test = s.get("test")

        def prog(ev):
            t, f = ev.jump(test)
            return {"true": t, "false": f}
        top = self.simple(node, prog, preds, kind="while-top")
        outs = self.static_outcomes(prog)
        start = self.unit(None, None, virtual=True, kind="loop-body")
        if "true" in outs:
            self.link([(top, "true", M.TRUE, False)], start)
        loop = {"head": top, "breaks": [], "frames": len(self.frames)}
        self.loops.append(loop)
        out = self.items(s.get("body"), [(start, None, M.FLOW, False)])
        self.loops.pop()
        bottom = self.unit(node, prog, kind="while-bottom")
        self.link([(u, o, M.LOOP_BACK if br == M.FLOW else br, e) for u, o, br, e in out], bottom)
        if "true" in outs:
            self.link([(bottom, "true", M.TRUE, False)], start)
        falses = [(top, "false", M.FALSE, False), (bottom, "false", M.FALSE, False)] if "false" in outs else []
        orelse = s.get("orelse") or []
        if orelse:
            done = self.items(orelse, [(u, o, ELSE, e) for u, o, _, e in falses])
        else:
            done = falses
        return done + loop["breaks"]

    def for_stmt(self, s, node, preds, is_async):
        iterable = s.get("iter")
        target = s.get("target")

        def it_prog(ev):
            ev.value(iterable)
            ev.op()                  # GET_ITER / GET_AITER
        it = self.simple(node, it_prog, preds)

        def head_prog(ev):
            ev.op()                  # FOR_ITER / GET_ANEXT + SEND
            ev.new_block()
            done = ev.mask
            ev.target(target)
            return {"true": ev.mask, "false": done}
        head = self.unit(node, head_prog, kind="for-head")
        self.link([(it, None, M.FLOW, False)], head)
        loop = {"head": head, "breaks": [], "frames": len(self.frames)}
        self.loops.append(loop)
        out = self.items(s.get("body"), [(head, "true", M.TRUE, False)])
        self.loops.pop()
        self.link([(u, o, M.LOOP_BACK if br == M.FLOW else br, e) for u, o, br, e in out], head)
        orelse = s.get("orelse") or []
        # (async for ends by StopAsyncIteration, which the exception table takes to END_ASYNC_FOR at the for
        # statement's own position: a normal edge between statements)
        exhausted = [(head, "false", ELSE if orelse else M.FALSE, False)]
        done = self.items(orelse, exhausted) if orelse else exhausted
        return done + loop["breaks"]

    # -- try -------------------------------------------------------------------------------------------
    def try_stmt(self, s, node, preds):
        try_u = self.simple(node, None, preds, kind="try")
        outer = self.region
        handlers = s.get("handlers") or []
        finalbody = s.get("finalbody") or []
        fin_region = None
        frame = None
        if finalbody:
            fin_region = Region("finally", None, outer, FINALLY)
            frame = {"kind": "finally", "pending": defaultdict(list)}
            self.frames.append(frame)
        inner_outer = fin_region or outer
        h_region = Region("handlers", None, inner_outer, EXCEPT) if handlers else None
        self.region = h_region or inner_outer
        out = self.items(s.get("body"), [(try_u, None, M.FLOW, False)])
        self.region = inner_outer
        else_node = self.node_of(("else", id(s)))
        if else_node is not None:
            self.no_code(else_node)      # the else: / finally: markers are no instruction
            eu = self.unit(else_node, None)
            self.link([(u, o, ELSE if br == M.FLOW else br, e) for u, o, br, e in out], eu)
            out = self.items(s.get("orelse"), [(eu, None, M.FLOW, False)])
        if any(h.get("star") for h in handlers):
            out += self.star_handlers(handlers, try_u, h_region, inner_outer)
            handlers = []
        prev = None
        for k, handler in enumerate(handlers):
            hnode = self.node_of(id(handler))
            cleanup = Region("cleanup", None, inner_outer)
            cleanup.transparent = True
            exc_type = handler.get("exc_type")
            name = handler.get("name")

            def hprog(ev, exc_type=exc_type, name=name, handler=handler):
                miss = None
                if exc_type is not None:
                    ev.value(exc_type)
                    ev.op()          # CHECK_EXC_MATCH
                    miss = ev.mask
                if name:
                    ev.store_name(handler, name, table=self.table)
                return {"true": ev.mask, "false": miss}
            hu = self.unit(hnode, hprog, region=cleanup, kind="except")
            if k == 0:
                h_region.target = hu
                try_u.owned.append(hu)
            elif prev is not None:
                self.link([(prev, "false", M.FALSE, False)], hu)
            if name:
                as_cleanup = self.unit(None, lambda ev, name=name, handler=handler: self.as_cleanup(ev, handler, name),
                                       virtual=True, kind="as-cleanup", region=cleanup)
                as_cleanup.always_raise = True
                body_region = Region("as", as_cleanup, cleanup, RAISE)
                try_u.owned.append(as_cleanup)
                self.frames.append({"kind": "handler-as", "pending": defaultdict(list), "name": name,
                                    "handler": handler, "outer": inner_outer})
            else:
                body_region = cleanup
            self.region = body_region
            hout = self.items(handler.get("body"), [(hu, "true", M.TRUE, False)])
            self.region = inner_outer
            if name:
                hframe = self.frames.pop()
                self.close_handler_frame(hframe)
                normal = self.unit(None, lambda ev, name=name, handler=handler: self.as_cleanup(ev, handler, name),
                                   virtual=True, kind="as-cleanup-normal", region=inner_outer)
                self.link(hout, normal)
                hout = [(normal, None, M.FLOW, False)]
            out += hout
            prev = hu if exc_type is not None else None
        if prev is not None:
            rr = self.unit(None, None, virtual=True, kind="reraise", region=prev.region)
            rr.always_raise = True
            rr.explicit = True
            self.link([(prev, "false", RAISE, False)], rr)
        if frame is None:
            self.region = outer
            return out
        self.frames.pop()
        self.region = outer
        fin_node = self.node_of(("finally", id(s)))
        self.no_code(fin_node)
        fu = self.unit(fin_node, None)
        self.link([(u, o, FINALLY if br == M.FLOW else br, e) for u, o, br, e in out], fu)
        out = list(self.items(finalbody, [(fu, None, M.FLOW, False)]))
        # the copy for exceptions
        saved = (self.copies, self.copy_label)
        self.copies, self.copy_label = {}, (self.copy_label + "." if self.copy_label else "") + "raise"
        fin_cleanup = Region("fincleanup", None, outer)
        fin_cleanup.transparent = True
        self.region = fin_cleanup
        copy_node = self.node_of(("finally", id(s)))
        self.no_code(copy_node)
        cu = self.unit(copy_node, None, kind="finally-exc")
        fin_region.target = cu
        try_u.owned.append(cu)
        ends = self.items(finalbody, [(cu, None, M.FLOW, False)])
        rr = self.unit(None, None, virtual=True, kind="reraise")
        rr.always_raise = True
        rr.explicit = True
        self.link(ends, rr)
        self.region = outer
        self.copies, self.copy_label = saved
        # one more copy per kind of exit that crosses it
        for pending in ("return", "break", "continue"):
            sources = frame["pending"].get(pending)
            if not sources:
                continue
            saved = (self.copies, self.copy_label)
            self.copies, self.copy_label = {}, (self.copy_label + "." if self.copy_label else "") + pending
            copy_fin = self.node_of(("finally", id(s)))
            self.no_code(copy_fin)
            pu = self.unit(copy_fin, None)
            self.link(sources, pu)
            ends = self.items(finalbody, [(pu, None, M.FLOW, False)])
            self.copies, self.copy_label = saved
            self.leave(ends, pending)
        return out

    def star_handlers(self, handlers, try_u, h_region, inner_outer):
        """``except*`` (compiler_try_star_except): every clause is tried in turn, whether an earlier one matched
        or not; after the last one the unhandled part is re-raised, or the statement ends."""
        cleanup = Region("cleanup", None, inner_outer)
        cleanup.transparent = True

        def final_prog(ev):
            ev.op()                  # CALL_INTRINSIC_2 PREP_RERAISE_STAR
            return {"reraise": ev.mask, "none": ev.mask}
        final = self.unit(None, final_prog, virtual=True, kind="star-final", region=cleanup)
        rr = self.unit(None, None, virtual=True, kind="reraise", region=cleanup)
        rr.always_raise = True
        rr.explicit = True
        self.link([(final, "reraise", RAISE, False)], rr)
        # an exception raised in the last clause's body is re-raised for sure (it is on the list PREP_RERAISE_STAR
        # gets): that path has no "nothing to re-raise" way out
        # (CPython's own analyses still see the "nothing to re-raise" jump there: the maybe-unbound analysis takes it,
        # the cfg edges do not -- ``emit`` drops it)
        final_raised = self.unit(None, final_prog, virtual=True, kind="star-final-raised", region=cleanup)
        self.link([(final_raised, "reraise", RAISE, False)], rr)
        headers = []
        for handler in handlers:
            exc_type = handler.get("exc_type")
            name = handler.get("name")

            def hprog(ev, exc_type=exc_type, name=name, handler=handler):
                if exc_type is not None:
                    ev.value(exc_type)
                ev.op()              # CHECK_EG_MATCH
                miss = ev.mask
                if name:
                    ev.store_name(handler, name, table=self.table)
                return {"true": ev.mask, "false": miss}
            headers.append(self.unit(self.node_of(id(handler)), hprog, region=cleanup, kind="except"))
        h_region.target = headers[0]
        try_u.owned.append(headers[0])
        for k, (handler, hu) in enumerate(zip(handlers, headers)):
            following = headers[k + 1] if k + 1 < len(headers) else final
            # the first clause that does not match leaves the whole exception: it is re-raised for sure
            self.link([(hu, "false", M.FALSE, False)], final_raised if k == 0 and following is final else following)
            name = handler.get("name")
            cleanup_prog = (lambda ev, name=name, handler=handler: self.as_cleanup(ev, handler, name)) if name else None
            exc_unit = self.unit(None, cleanup_prog, virtual=True, kind="star-exc", region=cleanup)
            self.link([(exc_unit, None, M.FLOW, False)], following if following is not final else final_raised)
            try_u.owned.append(exc_unit)
            self.region = Region("starbody", exc_unit, cleanup, RAISE)
            hout = self.items(handler.get("body"), [(hu, "true", M.TRUE, False)])
            self.region = inner_outer
            normal = self.unit(None, cleanup_prog, virtual=True, kind="star-end", region=inner_outer)
            self.link(hout, normal)
            self.link([(normal, None, M.FLOW, False)], following)
        return [(final, "none", M.FLOW, False), (final_raised, "none", M.FLOW, False)]

    def as_cleanup(self, ev, handler, name):
        """``name = None; del name`` at the end of ``except ... as name`` (the del cannot fail after the store)."""
        kind = self.name_kind(handler, name, store=True, table=self.table)
        if kind == "fast":
            slot = self.slot(handler, name, table=self.table)
            ev.store_fast(slot)
            ev.delete_fast(slot, raising=False)
        elif kind == "name":
            ev.op()
        else:
            ev.op()                  # DELETE_DEREF / DELETE_GLOBAL

    def close_handler_frame(self, frame):
        """``return`` / ``break`` / ``continue`` out of ``except ... as name``: name = None; del name first."""
        for pending in ("return", "break", "continue"):
            sources = frame["pending"].get(pending)
            if not sources:
                continue
            u = self.unit(None, lambda ev, f=frame: self.as_cleanup(ev, f["handler"], f["name"]), virtual=True,
                          kind="as-cleanup-" + pending, region=frame["outer"])
            self.link(sources, u)
            branch = {"return": M.RETURN, "break": M.BREAK, "continue": M.CONTINUE}[pending]
            self.leave([(u, None, branch, False)], pending)

    # -- with ------------------------------------------------------------------------------------------
    def with_stmt(self, s, node, preds):
        b = self.b
        items = s.get("items") or []
        outer = self.region
        exit_node = self.node_of(("with-exit", id(s)))
        exc_node = self.copy(exit_node, "raise")
        b.nodes[exc_node]["how"] = "exception"
        regions = []
        exc_units = []
        current = preds
        for k, item in enumerate(items):
            context = item.get("context")
            alias = item.get("alias")

            def enter_prog(ev, context=context):
                ev.value(context)
                ev.op()              # BEFORE_WITH (+ await)
            if k == 0:
                enter = self.simple(node, enter_prog, current)
            else:
                enter = self.unit(node, enter_prog)
                self.link(current, enter)
            cleanup = Region("withcleanup", None, self.region)
            cleanup.transparent = True

            def exc_prog(ev):
                ev.op()              # WITH_EXCEPT_START (+ await), TO_BOOL
                return {"true": ev.mask, "false": ev.mask}
            xu = self.unit(exc_node, exc_prog, region=cleanup, kind="with-exc")
            rr = self.unit(None, None, virtual=True, kind="reraise", region=cleanup)
            rr.always_raise = True
            rr.explicit = True
            self.link([(xu, "false", RAISE, False)], rr)
            region = Region("with", xu, self.region, RAISE)
            enter.owned.append(xu)
            self.region = region
            store = self.unit(node, (lambda ev, alias=alias: ev.target(alias)) if alias is not None else None,
                              kind="with-store")
            self.link([(enter, None, M.FLOW, False)], store)
            regions.append(region)
            exc_units.append(xu)
            current = [(store, None, M.FLOW, False)]
        frame = {"kind": "with", "pending": defaultdict(list)}
        self.frames.append(frame)
        out = self.items(s.get("body"), current)
        self.frames.pop()
        # the normal way out: __exit__ of each item, innermost first; an exception item k's __exit__ swallowed
        # continues where item k's block ends (before the __exit__ of item k - 1, or after the statement)
        for k in range(len(items) - 1, -1, -1):
            self.region = regions[k - 1] if k > 0 else outer
            eu = self.unit(exit_node, lambda ev: ev.op(), kind="with-exit")
            self.link(out, eu)
            out = [(eu, None, M.FLOW, False), (exc_units[k], "true", SUPPRESS, False)]
        self.region = outer
        for pending in ("return", "break", "continue"):
            sources = frame["pending"].get(pending)
            if not sources:
                continue
            copy = self.copy(exit_node, pending)
            b.nodes[copy]["how"] = pending
            current = sources
            branch = {"return": M.RETURN, "break": M.BREAK, "continue": M.CONTINUE}[pending]
            for k in range(len(items) - 1, -1, -1):
                self.region = regions[k - 1] if k > 0 else outer
                cu = self.unit(copy, lambda ev: ev.op(), kind="with-exit-" + pending)
                self.link(current, cu)
                current = [(cu, None, branch, False)]
            self.region = outer
            self.leave(current, pending)
        return out

    # -- match -----------------------------------------------------------------------------------------
    def match_stmt(self, s, node, preds):
        subject = s.get("subject")
        mu = self.simple(node, lambda ev: ev.value(subject), preds)
        cases = s.get("cases") or []
        out = []
        has_default = len(cases) > 1 and _wildcard(cases[-1].get("pattern"))
        prev = [(mu, None, M.CASE, False)]
        for k, case in enumerate(cases):
            cnode = self.node_of(id(case))
            pattern = case.get("pattern")
            guard = case.get("guard")
            default = has_default and k == len(cases) - 1

            def cprog(ev, pattern=pattern, guard=guard, default=default):
                misses = []
                irrefutable = default or _irrefutable_pattern(pattern)
                if not default:
                    stores = []
                    _pattern(ev, pattern, stores)
                    if not (isinstance(pattern, dict) and pattern.get("type") == "Name"):
                        ev.new_block()     # the pattern's checks jump to the failure
                    if not irrefutable:
                        misses.append(ev.mask)
                    for name in stores:
                        ev.store_name(name, name.get("id") if name.get("type") == "Name" else name.get("name"))
                hit = ev.mask
                if guard is not None:
                    t, f = ev.jump(guard)
                    if f is not None:
                        misses.append(f)
                    hit = t
                return {"true": hit, "false": _union(misses)}
            cu = self.unit(cnode, cprog, kind="case" if k == 0 else "case-next")
            self.link(prev, cu)
            outs = self.static_outcomes(cprog)
            out += self.items(case.get("body"), [(cu, "true", M.TRUE, False)] if "true" in outs else [])
            prev = [(cu, "false", M.FALSE, False)] if "false" in outs else []
        return out + prev

    # -- the whole scope ---------------------------------------------------------------------------------
    def build(self):
        self.r_unit = self.unit(self.raise_exit, None, kind="R")
        self.region = Region("root", self.r_unit, None, RAISE)
        self.exit_unit = self.unit(self.exit, None, kind="X")
        entry_prog = None
        if self.kind == "class":
            entry_prog = lambda ev: ev.op()    # noqa: E731 - LOAD_NAME __name__ (+ SETUP_ANNOTATIONS)
        self.entry_unit = self.unit(self.entry, entry_prog, kind="E")
        preds = [(self.entry_unit, None, M.FLOW, False)]
        if self.kind in EXPRESSION_SCOPES:
            u = self.unit(self.expr_node, self.expr_prog(), kind="expr")
            self.link(preds, u)
            self.link([(u, None, M.RETURN, False)], self.exit_unit)
            return
        if self.kind == "module" and find_ann(self.body):
            self.first_stmt_ops = 1
        out = self.items(self.body, preds)
        if self.kind == "class":
            # the class body ends by storing __static_attributes__ (and __classcell__): STORE_NAME, attributed
            # to the statement that ran last
            epilogue = self.unit(None, lambda ev: ev.op(), virtual=True, kind="class-epilogue")
            self.link(out, epilogue)
            out = [(epilogue, None, M.FLOW, False)]
        self.link(out, self.exit_unit)

    def expr_prog(self):
        expr = self.expr
        kind = self.kind
        if kind == "genexpr":
            def prog(ev):
                gens = expr.get("generators") or []

                def gen(k):
                    g = gens[k]
                    if k:
                        ev.value(g.get("iter"))
                        ev.op()

                    def body():
                        ev.op()      # FOR_ITER
                        ev.new_block()
                        ev.target(g.get("target"))
                        cont = ev.mask
                        outs = []
                        alive = True
                        for cond in g.get("ifs") or ():
                            ev.mask = cont
                            t, f = ev.jump(cond)
                            if f is not None:
                                outs.append(f)
                            if t is None:
                                alive = False
                                break
                            cont = t
                        if alive:
                            ev.mask = cont
                            if k + 1 < len(gens):
                                gen(k + 1)
                            else:
                                ev.value(expr.get("elt"))
                                ev.op()   # YIELD_VALUE
                            outs.append(ev.mask)
                        ev.mask = _union(outs) or 0
                    ev.loop(body)
                gen(0)
            return prog
        if kind == "type params":
            owner = self.table.node if isinstance(self.table.node, dict) else {}
            future = self.b.future_annotations

            def prog(ev):
                ev.op()              # CALL_INTRINSIC_1 TYPEVAR ...
                for param in owner.get("type_params") or ():
                    name = param.get("name") if isinstance(param, dict) else None
                    if name:
                        ev.store_fast(self.b.mangle_in(self.table, name.lstrip("*")))
                if owner.get("type") == "ClassDef":
                    for a in owner.get("bases") or ():
                        if isinstance(a, dict) and a.get("type") in ("keyword", "DictUnpack", "Starred"):
                            ev.value(a.get("value"))
                        else:
                            ev.value(a)
                elif owner.get("type") in ("FunctionDef", "AsyncFunctionDef") and not future:
                    for param in owner.get("params") or ():
                        if param.get("annotation") is not None:
                            ev.value(param["annotation"])
                    if owner.get("returns") is not None:
                        ev.value(owner["returns"])
            return prog
        return lambda ev: ev.value(expr)

    # -- analysis ------------------------------------------------------------------------------------------
    def handler_of(self, u):
        region = u.region
        while region is not None and getattr(region, "transparent", False):
            region = region.parent
        return region

    def created(self, ast_node):
        """The code object of a nested scope is built (a reachable def / class / lambda / ... evaluates it)."""
        if self.recording:
            self.b.created_scopes.add(id(ast_node))

    def number_slots(self):
        """co_varnames order (parameters, then locals as the compiler first meets them): needed only when the code
        has more than 64 locals (fast_scan_many_locals)."""
        params = self.b.scope_params(self.table, self.kind)
        order = list(dict.fromkeys(params))
        seen = set(order)

        def touch(name):
            if name not in seen:
                seen.add(name)
                order.append(name)
        for u in self.units:
            if u.prog is None:
                continue
            ev = Eval(self)
            ev.touch = touch
            u.prog(ev)
        if len(order) > 64:
            self.slot_index = {name: k for k, name in enumerate(order)}

    def inherits(self):
        """unit -> the unit whose basic block it continues (single fall-through predecessor, no label between)."""
        preds = defaultdict(list)
        for u in self.units:
            for v, outcome, branch, exc in u.succ:
                preds[v].append((u, outcome, branch))
        out = {}
        for v in self.units:
            ps = preds.get(v, [])
            if len(ps) != 1:
                continue
            u, outcome, branch = ps[0]
            if u.kind in NO_FALLTHROUGH_KINDS or v.kind in LABEL_KINDS:
                continue
            # a for loop's body follows the target store, a case's body its captures (or guard) in the same block
            if outcome is not None and not (outcome == "true" and u.kind in ("for-head", "case", "case-next")):
                continue
            out[v] = u
        return out

    def analyze(self):
        units = self.units
        self.number_slots()
        # reachability: normal edges and the handlers a reachable unit installs (CPython keeps the handler
        # blocks of a reachable SETUP_FINALLY / SETUP_WITH / SETUP_CLEANUP)
        stack = [self.entry_unit]
        self.entry_unit.reach = True
        while stack:
            u = stack.pop()
            for v in [v for v, _, _, _ in u.succ] + list(u.owned):
                if not v.reach:
                    v.reach = True
                    stack.append(v)
        # maybe-unbound fast locals: CPython's analysis on the units (every instruction of a protected range
        # passes its state to the handler)
        param_mask = 0
        for name in self.b.scope_params(self.table, self.kind):
            param_mask |= self.bit(name)
        state = {self.entry_unit: ~param_mask}
        same_region = {u: any(v.region is u.region for v, _, _, _ in u.succ) for u in units}
        work = [self.entry_unit]
        queued = {self.entry_unit}
        checks = set()
        while work:
            u = work.pop()
            queued.discard(u)
            mask = state.get(u, 0)
            region = self.handler_of(u)
            target = region.target if region is not None else None
            pushed = [mask]
            ev = Eval(self)
            ev.mask = mask
            ev.handler = pushed.append if target is not None else None
            result = u.prog(ev) if u.prog is not None else None
            checks |= ev.checks
            outs = result if isinstance(result, dict) else {None: ev.mask}
            if target is not None:
                if u.always_raise or same_region[u]:
                    pushed.extend(m for m in outs.values() if m is not None)
                m = 0
                for p in pushed:
                    m |= p
                old = state.get(target)
                if old is None or (old | m) != old:
                    state[target] = m if old is None else old | m
                    if target.reach and target not in queued:
                        queued.add(target)
                        work.append(target)
            for v, outcome, _, _ in u.succ:
                m = outs.get(outcome) if outcome in outs else outs.get(None)
                if m is None:
                    continue
                old = state.get(v)
                if old is None or (old | m) != old:
                    state[v] = m if old is None else old | m
                    if v.reach and v not in queued:
                        queued.add(v)
                        work.append(v)
        self.state = state
        inherit = self.inherits()
        end_blk = {}
        for u in units:
            if not u.reach:
                continue
            ev = Eval(self)
            ev.final = True
            self.recording = True
            ev.mask = state.get(u, 0)
            source = inherit.get(u)
            if source is not None:
                ev.blk = set(end_blk.get(source, ()))
            if u.prog is not None:
                u.prog(ev)
            end_blk[u] = ev.blk
            for use, defs in ev.wreads.items():
                self.walrus_reads[use] = self.walrus_reads.get(use, frozenset()) | defs
            checks |= ev.checks
            u.raising = ev.raised or u.always_raise
        self.recording = False
        self.checks = checks

    # -- edges -------------------------------------------------------------------------------------------
    def emit(self):
        """cfg edges between graph nodes; virtual units (code without a line of its own) are contracted."""
        b = self.b
        succ = defaultdict(list)
        for u in self.units:
            if not u.reach:
                continue
            for v, outcome, branch, exc in u.succ:
                if u.kind == "star-final-raised" and outcome == "none":
                    continue          # an exception raised in an except* body is always re-raised
                if v.reach:
                    # a for loop's exhaustion, an except clause or case that does not match: before the binding
                    pre = outcome == "false" and u.kind in PRE_BINDING_KINDS
                    succ[u].append((v, branch, exc, True, pre))
            if u.raising:
                region = self.handler_of(u)
                if region is not None and region.target is not None:
                    # a raise statement's edge is "raise" wherever it goes; an implicit exception's edge is named
                    # after its handler (except / finally / raise)
                    succ[u].append((region.target, RAISE if u.explicit else region.branch, True, not u.explicit,
                                    True))

        def ends(v, branch, exc, implicit, seen):
            if not v.virtual:
                yield v, branch, exc, implicit
                return
            if v in seen:
                return
            seen = seen | {v}
            for w, br2, exc2, imp2, _ in succ.get(v, ()):
                yield from ends(w, branch if branch != M.FLOW else br2, exc or exc2, implicit and imp2, seen)
        edges = set()
        dfg_edges = set()
        for u in self.units:
            if not u.reach or u.virtual:
                continue
            for v, branch, exc, implicit, pre in succ.get(u, ()):
                for w, br, ex, imp in ends(v, branch, exc, implicit, frozenset()):
                    if w.node == u.node:
                        continue
                    edges.add((u.node, w.node, br, ex, imp and ex))
                    dfg_edges.add((u.node, w.node, pre or exc))
        reach_nodes = {u.node for u in self.units if u.reach and not u.virtual}
        for u, v, branch, exc, implicit in sorted(edges, key=lambda e: (e[0], e[1], str(e[2]), e[3], e[4])):
            attrs = {"layer": M.CFG, "branch": branch}
            if exc:
                attrs["exc"] = True
            if implicit:
                attrs["implicit"] = True
            b.edges.append((u, v, attrs))
        self.graph_edges = sorted(dfg_edges)
        self.reach_nodes = reach_nodes
        for u in self.units:
            if u.node is not None and not u.virtual and u.node not in reach_nodes and                     u.node not in (self.raise_exit, self.exit):
                b.nodes[u.node]["reachable"] = False
        for use in self.checks:
            b.nodes[use]["maybe_unbound"] = True

    def run(self):
        self.build()
        self.analyze()
        self.emit()
        self.dataflow()

    # -- reaching definitions (dfg) ----------------------------------------------------------------------
    def dataflow(self):
        b = self.b
        nodes = b.nodes
        order = []
        seen = set()
        for u in self.units:
            if u.reach and not u.virtual and u.node not in seen:
                seen.add(u.node)
                order.append(u.node)
        preds = defaultdict(list)
        for u, v, exc in self.graph_edges:
            preds[v].append((u, exc))
        defs = []
        site_bit = {}
        gen = {}
        kill = {}
        masks = defaultdict(int)
        uses_at = {}
        params = b.param_vars.get(self.table.graph_node, []) if self.kind in ("function", "lambda") else []
        mid_binding = set()
        for node in order:
            sites = []
            if node == self.entry:
                sites = [(var, var, True) for var in params]
            original = b.copy_of.get(node, node)
            for site, var in b.stmt_defs.get(original, ()):
                sites.append((site, var, True))
            reads = []
            for use, var, access, partial in b.stmt_uses.get(original, ()):
                if access in ("write", "del", "readwrite"):
                    sites.append((use, var, use not in b.walrus_maybe))
                if partial:
                    sites.append((use, var, False))
                if access in ("read", "call", "readwrite") or partial:
                    reads.append((use, var))
            if reads:
                uses_at[node] = reads
            gen_bits = 0
            kill_vars = set()
            last_full = {}
            for position, (site, var, full) in enumerate(sites):
                if full:
                    last_full[var] = position
            for position, (site, var, full) in enumerate(sites):
                defs.append((site, var))
                bit = len(defs) - 1
                site_bit.setdefault((site, var), bit)
                masks[var] |= 1 << bit
                if var in last_full and position < last_full[var]:
                    continue
                gen_bits |= 1 << bit
                if full:
                    kill_vars.add(var)
            gen[node] = gen_bits
            kill[node] = kill_vars
            if any(site in b.walrus_uses for site, _, _ in sites):
                mid_binding.add(node)
        if not defs:
            return
        kill_mask = {}
        for node, vars_ in kill.items():
            m = 0
            for var in vars_:
                m |= masks.get(var, 0)
            kill_mask[node] = m
        incoming = {node: 0 for node in order}
        outgoing = {node: gen.get(node, 0) for node in order}
        changed = True
        while changed:
            changed = False
            for node in order:
                value = 0
                for pred, exc in preds.get(node, ()):
                    if pred not in incoming:
                        continue
                    if exc:
                        # an exception leaves its statement before the statement's binding (a `:=` inside it
                        # may have bound already); so do a for loop's exhaustion and a failed except / case
                        value |= incoming[pred]
                        if pred in mid_binding:
                            value |= outgoing[pred]
                    else:
                        value |= outgoing[pred]
                if value != incoming[node]:
                    changed = True
                incoming[node] = value
                out = gen.get(node, 0) | (value & ~kill_mask.get(node, 0))
                if out != outgoing[node]:
                    outgoing[node] = out
                    changed = True
        edges = b.edges
        node_ids = b.node_ids
        for node, reads in uses_at.items():
            reaching = incoming[node]
            original = b.copy_of.get(node, node)
            if nodes[original].get("kind") == M.SEL and nodes[original].get("type") == "case":
                reaching = outgoing[node]
            for use, var in reads:
                bits = reaching & masks[var]
                seen_defs = self.walrus_reads.get(use)
                if seen_defs is not None:
                    # a read the statement's own := may have bound before it (in the compiler's order)
                    bits = bits if "outer" in seen_defs else 0
                    for site in seen_defs:
                        bit = site_bit.get((site, var))
                        if bit is not None:
                            bits |= 1 << bit
                while bits:
                    low = bits & -bits
                    bit = low.bit_length() - 1
                    bits ^= low
                    edges.append((defs[bit][0], use, {"layer": M.DFG, "var": node_ids[var]}))
