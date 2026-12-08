"""Value-flow facts for function-pointer calls, collected while the C graph is built (spec §6.4).

``CGraphBuilder`` inherits :class:`FlowFacts`.  While it walks the expressions it keeps, per expression node,

* ``val[node]``: the *terms* the expression's value is made of, and
* ``lv[node]``: the *locations* it designates when it is an lvalue,

and appends *facts* (``self.facts``) where a value moves: an assignment, an initializer, an argument, a
``return``, a call.  ``graph.c_indirect`` solves the facts of a graph (one unit, or all units of a project
after the merge) and writes the candidate callees of every function-pointer call.

Terms (what a value is made of)::

    ("f", func, site)   the address of a function (site = "file:line" where the name is written)
    ("a", cont)         the address of a container (``&x``, an array that decays to a pointer)
    ("c", cont)         the contents of a container (the value read from it)
    ("x", reason)       a value that is not known (integer cast to a pointer, ``va_arg`` …)

Containers (a place that can hold the address of a function; the analysis ignores the order of statements)::

    ("v", var)      a variable (local, global, parameter), a struct / union member (one per struct type and
                    member name: ``p->cb`` of every ``struct S`` is one container; the members of a union are
                    one), an array (all elements are one)
    ("r", func)     the return value of a function
    ("p", func, i)  the i-th parameter of a function (the place the actual arguments of every call flow to)
    ("i", call)     the return value of a function-pointer call (the candidates' return values flow to it)
    ("l", node)     a pointer's pointee read through ``*p`` / ``p[i]`` (one per expression)
    ("o", node)     the object of a compound literal
    ("m", name)     a member whose struct could not be resolved (all members of that name)
    ("T",)          memory the analysis cannot tell apart: heap blocks, what an unknown pointer points to

Node references inside facts are ``R(index)`` while building and ``("n", node ID)`` in the graph.
"""
from __future__ import annotations

from . import model as M

PTR, ARR, FUN = "ptr", "array", "func"
_STRUCTS = ("struct", "union")
_INT_WORDS = ("char", "short", "int", "long", "_Bool", "bool", "signed", "unsigned", "__int128", "wchar_t", "size_t")
_SENTINELS = (0, 1, -1)       # SIG_DFL / SIG_IGN / SIG_ERR: integer literals cast to a function pointer
_DEPTH = 8


class R(int):
    """A node reference inside a fact (replaced by ``("n", node ID)`` when the graph is made)."""


class FlowFacts:
    def flow_init(self):
        self.val = {}
        self.lv = {}
        self.facts = []
        self.func_sig = {}
        self.field_owner = {}
        self.func_returns = {}
        self.union_fields = set()
        self.objects = {}
        self._site_files = {}
        self._pseudo = 0

    # -- helpers --------------------------------------------------------------
    def site(self, node):
        data = self.nodes[node]
        file = data["file"]
        path = self._site_files.get(file)
        if path is None:
            path = self._site_files[file] = M.id_path(file, self.root)
        return f"{path}:{data['line']}"

    def kind_of(self, ct):
        """val (not a pointer: scalar, struct, enum) / ptr / arr / fn / ? (type unknown)."""
        ct = self.resolve(ct)
        if ct is None:
            return "?"
        if not ct[1]:
            return "val"
        return {PTR: "ptr", ARR: "arr", FUN: "fn"}.get(ct[1][0], "?")

    def cls_of(self, ct):
        """The call-compatibility class of a type: I int-like, F float, D double, P pointer, S struct, V void."""
        ct = self.resolve(ct)
        if ct is None:
            return "?"
        if ct[1]:
            return "P"
        base = ct[0]
        if isinstance(base, int):
            category = self.nodes[base].get("category")
            return "S" if category in _STRUCTS else "I" if category == "enum" else "?"
        if isinstance(base, tuple):          # a type name that has no declaration (spec §13: assumed type): unknown
            return "?"
        if base == "void":
            return "V"
        if base == "float":
            return "F"
        if base in ("double", "long double", "_Float128"):
            return "D"
        if any(word in base.split() for word in _INT_WORDS):
            return "I"
        return "?"

    def tag_of(self, ct):
        """What the pointer type points at, for the external-call rules: ("s", struct) / ("v",) void /
        ("d",) character or integer data / ("p",) a pointer / None (not a pointer)."""
        ct = self.resolve(ct)
        if ct is None or not ct[1] or ct[1][0] not in (PTR, ARR):
            return None
        target = self.resolve((ct[0], ct[1][1:]))
        if target is None:
            return ("v",)
        if target[1]:
            return ("p",)
        struct = self.struct_of(target)
        if struct is not None:
            return ("s", R(struct))
        return ("v",) if target[0] == "void" else ("d",)

    def object_tag(self, ct):
        """("s", struct) when an object of this type (or an array of them) is a struct / union."""
        ct = self.resolve(ct)
        while ct is not None and ct[1][:1] == (ARR,):
            ct = self.resolve((ct[0], ct[1][1:]))
        if ct is not None and not ct[1]:
            struct = self.struct_of(ct)
            if struct is not None:
                return ("s", R(struct))
        return None

    def cont_of(self, var):
        owner = self.field_owner.get(var)
        if owner is not None and self.nodes[owner].get("category") == "union":
            members = self.fields.get(owner)
            if members:
                var = members[0][1]
        return ("v", R(var))

    def terms(self, node):
        return self.val.get(node) or frozenset()

    @staticmethod
    def ordered(terms):
        return tuple(sorted(terms, key=repr))

    def names_of(self, terms):
        names = []
        for term in terms:
            if term[0] == "c" and term[1][0] == "v":
                names.append(self.nodes[int(term[1][1])]["name"])
            elif term[0] == "c" and term[1][0] == "m":
                names.append(term[1][1])
        return ",".join(sorted(set(names)))

    # -- expressions ------------------------------------------------------------
    def flow_identifier(self, node, target):
        data = self.nodes[target]
        if data["kind"] == M.FUNC:
            site = self.site(node)
            self.val[node] = frozenset({("f", R(target), site)})
            self.facts.append(("addr", R(target), site))
            return
        if data["kind"] != M.VAR:
            return
        ct = self.ctype.get(target)
        kind = self.kind_of(ct)
        cont = self.cont_of(target)
        if kind in ("ptr", "?", "fn"):
            self.val[node] = frozenset({("c", cont)})
            self.lv[node] = (("cont", cont),)
        elif kind == "arr":
            self.lv[node] = (("cont", cont),)
            if self.kind_of(self.deref(ct)) != "val":
                self.val[node] = frozenset({("a", cont)})

    def flow_member(self, node, field, name):
        if field is None:
            cont = ("m", name)
            self.val[node] = frozenset({("c", cont)})
            self.lv[node] = (("cont", cont),)
            return
        ct = self.ctype.get(field)
        kind = self.kind_of(ct)
        cont = self.cont_of(field)
        if kind in ("ptr", "?", "fn"):
            self.val[node] = frozenset({("c", cont)})
            self.lv[node] = (("cont", cont),)
        elif kind == "arr":
            self.lv[node] = (("cont", cont),)
            if self.kind_of(self.deref(ct)) != "val":
                self.val[node] = frozenset({("a", cont)})

    def flow_deref(self, node, pointer, kind):
        """``*p`` / ``p[i]``: the object at ``pointer`` (terms), whose type has this kind."""
        if not pointer:
            return
        site = self.site(node)
        if kind in ("ptr", "?", "fn"):
            pseudo = ("l", R(node))
            self.facts.append(("load", pseudo, self.ordered(pointer), site))
            self.val[node] = frozenset({("c", pseudo)})
            self.lv[node] = (("ptr", self.ordered(pointer)),)
        elif kind == "arr":
            self.val[node] = frozenset(pointer)
            self.lv[node] = (("ptr", self.ordered(pointer)),)

    def flow_unary(self, node, op, child):
        if op == "&":
            terms = {t for t in self.terms(child) if t[0] == "f"}
            for spec in self.lv.get(child, ()):
                if spec[0] == "cont":
                    terms.add(("a", spec[1]))
                else:
                    terms.update(spec[1])
            if terms:
                self.val[node] = frozenset(terms)
        elif op == "*":
            ct = self.resolve(self.ctype.get(child))
            pointer = self.terms(child)
            if ct is not None and (ct[1][:1] == (FUN,) or ct[1][:2] == (PTR, FUN)):
                if pointer:                       # *f, *fp: the function designator again
                    self.val[node] = pointer
                return
            derived = self.deref(ct) if ct is not None else None
            self.flow_deref(node, pointer, self.kind_of(derived) if derived is not None else "?")
        elif op in ("__extension__", "++", "--"):
            if child in self.val:
                self.val[node] = self.val[child]
            if child in self.lv and op == "__extension__":
                self.lv[node] = self.lv[child]
        elif op in ("+", "-"):
            if child in self.val:
                self.val[node] = self.val[child]

    def flow_binary(self, node, op, left, right):
        if op in ("+", "-"):
            terms = self.terms(left) | self.terms(right)
            if terms:
                self.val[node] = frozenset(terms)

    def flow_subscript(self, node, base, index):
        pointer = self.terms(base) | self.terms(index)
        self.flow_deref(node, pointer, self.kind_of(self.ctype.get(node)) if self.ctype.get(node) else "?")

    def is_sentinel(self, node):
        data = self.nodes[node]
        if data["kind"] == M.NUM:
            return data.get("value") in _SENTINELS
        if data["kind"] == M.OPE and data.get("type") == "Unary" and data.get("name") in ("-", "+"):
            for u, v, d in self.edges:
                if u == node and d["layer"] == M.AST:
                    return self.is_sentinel(v)
        return False

    def flow_cast(self, node, child, target_ct):
        terms = set(self.terms(child))
        if self.kind_of(target_ct) in ("ptr", "fn"):
            source = self.resolve(self.ctype.get(child))
            if source is not None and not source[1] and not isinstance(source[0], int) \
                    and not self.is_sentinel(child):
                terms.add(("x", M.WHY_INT_CAST))       # an integer made into a pointer
        elif self.kind_of(target_ct) == "val":
            terms = set()
        if terms:
            self.val[node] = frozenset(terms)
        if child in self.lv and self.kind_of(target_ct) != "val":
            self.lv[node] = self.lv[child]

    def flow_value(self, node, *children):
        terms = set()
        for child in children:
            terms |= self.terms(child)
        if terms:
            self.val[node] = frozenset(terms)

    def flow_write(self, lhs, terms, site):
        if not terms:
            return
        terms = self.ordered(terms)
        for spec in self.lv.get(lhs, ()):
            if spec[0] == "cont":
                self.facts.append(("sub", terms, spec[1], site))
            else:
                self.facts.append(("store", spec[1], terms, site))

    def flow_assign(self, node, op, left, right):
        if op == "=":
            terms = self.terms(right)
            if terms:
                self.flow_write(left, terms, self.site(node))
                self.val[node] = frozenset(terms)
        elif left in self.val:
            self.val[node] = self.val[left]

    def flow_object(self, node, ct):
        """A compound literal is an object of its own: a slot ``("o", node)`` that holds what its braces give."""
        slot = ("o", R(node))
        self.objects[slot] = ct
        kind = self.kind_of(ct)
        if kind == "arr":
            self.lv[node] = (("cont", slot),)
            if self.kind_of(self.deref(ct)) != "val":
                self.val[node] = frozenset({("a", slot)})
        elif kind in ("ptr", "?", "fn"):
            self.lv[node] = (("cont", slot),)
            self.val[node] = frozenset({("c", slot)})
        return slot

    def flow_va_arg(self, node):
        if self.kind_of(self.ctype.get(node)) in ("ptr", "fn", "?"):
            self.val[node] = frozenset({("x", M.WHY_VA_ARG)})

    def flow_slot(self, var, terms, site):
        """An initializer value lands in ``var`` (a variable, a member, or an array)."""
        if not terms:
            return
        terms = self.ordered(terms)
        if isinstance(var, tuple):           # the object of a compound literal
            ct = self.objects[var]
            kind = self.kind_of(ct)
            if kind == "arr" and self.kind_of(self.deref(ct)) == "val":
                struct = self.struct_of(self.deref(ct))
                for member in (self.pointer_members(struct) if struct is not None else ()):
                    self.facts.append(("sub", terms, self.cont_of(member), site))
            elif kind == "val":
                struct = self.struct_of(ct)
                for member in (self.pointer_members(struct) if struct is not None else ()):
                    self.facts.append(("sub", terms, self.cont_of(member), site))
            else:
                self.facts.append(("sub", terms, var, site))
            return
        ct = self.ctype.get(var)
        kind = self.kind_of(ct)
        if kind == "arr":
            element = self.deref(ct)
            if self.kind_of(element) != "val":
                self.facts.append(("sub", terms, self.cont_of(var), site))
                return
            struct = self.struct_of(element)
        elif kind == "val":
            struct = self.struct_of(ct)
            if struct is None:
                return
        else:
            self.facts.append(("sub", terms, self.cont_of(var), site))
            return
        # brace elision into an aggregate: the value may land in any pointer member of it
        if struct is not None:
            for member in self.pointer_members(struct):
                self.facts.append(("sub", terms, self.cont_of(member), site))

    def pointer_members(self, struct, depth=0):
        found = []
        if depth > _DEPTH:
            return found
        for name, var in self.fields.get(struct, ()):
            ct = self.ctype.get(var)
            kind = self.kind_of(ct)
            if kind in ("ptr", "?", "fn"):
                found.append(var)
            elif kind == "arr" and self.kind_of(self.deref(ct)) != "val":
                found.append(var)
            else:
                inner = self.struct_of(self.deref(ct) if kind == "arr" else ct)
                if inner is not None and inner != struct:
                    found += self.pointer_members(inner, depth + 1)
        return found

    # -- calls --------------------------------------------------------------------
    def flow_call(self, node, callee_node, name, direct_target, args):
        """A call: ``direct_target`` is the Func of a call by name (or None), else the call is indirect."""
        site = self.site(node)
        arg_terms = tuple(self.ordered(self.terms(a)) for a in args)
        arg_tags = tuple(self.tag_of(self.ctype.get(a)) for a in args)
        ret_ct = self.ctype.get(node)
        ret_kind = self.kind_of(ret_ct) if ret_ct is not None else "?"
        ret_tag = self.tag_of(ret_ct) if ret_ct is not None else None
        ret_class = self.cls_of(ret_ct) if ret_ct is not None else "?"
        pointer_result = ret_kind in ("ptr", "?", "fn")
        if direct_target is None and self.nodes[node].get("resolved") == M.FUNCPTR:
            callee_terms = self.terms(callee_node)
            self.facts.append(("icall", R(node), self.ordered(callee_terms), arg_terms, arg_tags, ret_tag,
                               self.names_of(callee_terms), len(args), ret_class, pointer_result, site))
            if pointer_result:
                self.val[node] = frozenset({("c", ("i", R(node)))})
            return
        self.facts.append(("dcall", R(node), name, arg_terms, arg_tags, ret_tag, site))
        if direct_target is not None and pointer_result and ret_ct is not None:
            self.val[node] = frozenset({("c", ("r", R(direct_target)))})

    def flow_return(self, expression, site):
        fn = self.fn
        if fn is None:
            return
        terms = self.terms(expression)
        if terms:
            self.facts.append(("ret", R(fn.node), self.ordered(terms), site))

    def flow_param(self, func, position, var, ct):
        site = self.site(var)
        kind = self.kind_of(ct)
        if kind in ("ptr", "?", "fn", "arr"):
            self.facts.append(("sub", (("c", ("p", R(func), position)),), self.cont_of(var), site))
        self.facts.append(("param", R(func), position, self.tag_of(ct)))

    def flow_sig(self, node, chain, ct):
        parameters = [p for p in chain[0]["parameters"] if p["type"] != "Ellipsis"]
        variadic = any(p["type"] == "Ellipsis" for p in chain[0]["parameters"])
        if not parameters:
            count = None                                   # `f()`: unprototyped
        elif len(parameters) == 1 and parameters[0]["type"] != "Identifier" and self.is_void(parameters[0]):
            count = 0
        else:
            count = len(parameters)
        self.func_sig[node] = (count, variadic, self.cls_of(self.returned(ct)) if self.returned(ct) else "?")
        self.func_returns[node] = self.returned(ct)

    # -- the end of the unit ---------------------------------------------------------
    def data_only(self, ct):
        """A pointer to an object (not void, not a function, not a pointer): it never holds a function."""
        ct = self.resolve(ct)
        if ct is None or ct[1][:1] != (PTR,):
            return False
        target = self.resolve((ct[0], ct[1][1:]))
        return target is not None and not target[1] and target[0] != "void"

    def flow_finish(self):
        plain = []
        for node, data in enumerate(self.nodes):
            if data["kind"] == M.VAR and data.get("role") in ("global", "local", "param", "field")                     and node not in self.union_fields and self.data_only(self.ctype.get(node)):
                plain.append(self.cont_of(node))
        for node, ct in self.func_returns.items():
            if self.data_only(ct):
                plain.append(("r", R(node)))
        if plain:
            self.facts.append(("dataonly", tuple(plain)))
        for node, (count, variadic, ret) in self.func_sig.items():
            self.facts.append(("sig", R(node), count, variadic, ret))
        for struct, members in self.fields.items():
            entries = []
            for name, var in members:
                ct = self.ctype.get(var)
                kind = self.kind_of(ct)
                pointer = kind in ("ptr", "?", "fn") or (kind == "arr" and self.kind_of(self.deref(ct)) != "val")
                inner = self.struct_of(self.deref(ct) if kind in ("ptr", "arr") else ct)
                if kind == "arr" and inner is None:
                    inner = self.struct_of(self.deref(self.deref(ct)))
                cont = self.cont_of(var) if pointer else None
                if cont is not None or inner is not None:
                    entries.append((cont, R(inner) if inner is not None else None))
                    if pointer and name is not None:
                        self.facts.append(("fname", name, cont))
            if entries:
                self.facts.append(("members", R(struct), tuple(entries)))
        for node, data in enumerate(self.nodes):
            if data["kind"] == M.VAR and data.get("role") == "global":
                tag = self.object_tag(self.ctype.get(node))
                self.facts.append(("gvar", R(node), tag))

    def flow_encode(self, ids):
        """Facts with node references replaced by ``("n", node ID)``."""
        def encode(item):
            if isinstance(item, R):
                return ("n", ids[item])
            if isinstance(item, tuple):
                return tuple(encode(x) for x in item)
            return item
        return [encode(fact) for fact in self.facts]
