"""Java AST → property graph, stage JA1: declarations and the names one file decides (the ``ast`` and ``ref`` layers).

``build_java_graph(source, path=…)`` parses one file with the project's own parser and returns a
``networkx.MultiDiGraph`` (docs/specs/java-property-graph-spec.md §5, §6).

The tree is walked once, in source order, without recursion (an explicit stack of (handler, node, context)).  The
members of a class are known before its body is walked (``_Type``, made for the whole file first and for a local class
where it stands), a local variable is entered in its scope where it is declared, so that a name is looked up as soon as
the walk reaches it.  Pattern variables come into scope by flow (``java_reach``).

A name is bound only when the file decides it.  When a type between the use and the declaration has a supertype that is
not declared in the file (or not decided), it may inherit a member of the name: the use goes to an ``Unresolved`` with
the reason (``java_model.REASON_*``).  Types, imports and members that need the type of an expression come with JA2/JA3.
"""
from __future__ import annotations

from bisect import bisect_right
from itertools import product
import re

import networkx as nx

from . import java_constant as K
from . import java_model as J
from . import model as M
from .java_reach import Reach, assigned_twice, case_labels, pattern_variables
from .java_typenames import CLASS, STRING, TypeNames
from .java_types import Types
from .java_untyped import Untyped, results

TEXT_LIMIT = 120
_SPACE = re.compile(r"\s+")
_FROM_OBJECT = re.compile(r"\bextends\s+(?:java\.lang\.)?Object\b")
_BREAK = re.compile(r"\r\n|[\r\n]")
_NOT_TYPES = K.PRIMITIVE | {"void", "var"}
_CATEGORY = {"ClassDeclaration": J.C_CLASS, "InterfaceDeclaration": J.C_INTERFACE, "EnumDeclaration": J.C_ENUM,
             "RecordDeclaration": J.C_RECORD, "AnnotationInterfaceDeclaration": J.C_ANNOTATION}
_CLASSES = frozenset(_CATEGORY)
_ANNOTATIONS = frozenset(("MarkerAnnotation", "NormalAnnotation", "SingleElementAnnotation"))
_CONDITIONS = frozenset(("IfStatement", "WhileStatement", "DoWhileStatement", "ForStatement", "ConditionalExpression",
                         "AssertStatement"))
# arguments whose type can depend on the method that is called; also calls, ``new C<>()`` and lambdas (which have a scope)
_DEFERRED = frozenset(("ParenthesizedExpression", "ConditionalExpression", "SwitchExpression", "MethodReference"))
_INTRODUCES = frozenset(("IfStatement", "WhileStatement", "DoWhileStatement", "ForStatement", "LabeledStatement"))
_FOUND, _BLOCKED, _UNCERTAIN, _NOWHERE = "found", "blocked", "uncertain", "nowhere"
_UNSET = object()
_ERRONEOUS = object()                           # a value without a type for javac (``java_untyped``)
_PERHAPS = object()                             # that, or something else that is not known
_OF_ENUM = frozenset(("values", "valueOf", "name", "ordinal", "compareTo", "getDeclaringClass", "describeConstable"))
_SAMPLES = {"String": ("String", "a"), "boolean": ("boolean", True), **{kind: K.convert(("int", 1), kind) for kind in K.NUMERIC}}


class _Map:
    """UTF-16 offsets → (line, column in characters), both 1-based."""

    def __init__(self, source):
        self.astral = []                # UTF-16 offsets of the characters above U+FFFF (they take two units)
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


class _Scope:
    """``kind``: file, header (the type variables a class header sees), class, func (also an initializer block), field
    (the type and the initializer of a field), block, group (the statements of one ``case A:``) or flow (pattern
    variables)."""
    __slots__ = ("kind", "parent", "vars", "types", "cls", "certain", "around", "static", "clause", "near", "other", "dropped")

    def __init__(self, kind, parent, cls=None, certain=True, around=None, static=False, near=None, other=None):
        self.kind = kind
        self.parent = parent
        self.vars = {}
        self.types = {}
        self.cls = cls
        self.certain = certain
        self.around = around            # header: the _Type around the class
        self.static = static            # func, field: static; header: the class is
        self.clause = kind == "header"  # not in a part of an expression (``branch``)
        self.near = near                # header: the innermost scope around it, when that is not ``parent``
        self.other = other              # header: the same with another ``near``; which one holds is not known
        self.dropped = False            # func: a lambda that javac may not look at (``looked_at``)


class _Outermost:
    """What ``get`` finds in all scopes inside of the innermost class body.  Of two with the same name the outer one counts:
    javac enters them in the scope of a header from the newest to the oldest, and finds what was entered last
    (``TypeEnter.baseEnv``).  (An annotation of a type at the top is in no class body; javac rejects a call there.)"""
    __slots__ = ("scope", "what")

    def __init__(self, scope, what):
        self.scope = scope
        self.what = what

    def get(self, name):
        found, scope, what = None, self.scope, self.what
        while scope.cls is None and scope.parent is not None:
            if scope.certain:
                found = getattr(scope, what).get(name, found)
            scope = scope.parent
        if what == "types" and scope.cls is not None and scope.cls.local:
            found = scope.cls.params.get(name, found)
        return found


class _Owner:
    """What a piece of code belongs to: a Func, or a Type / the file for what is outside of every Func."""
    __slots__ = ("node", "tail", "qualname")

    def __init__(self, node, tail, qualname):
        self.node = node
        self.tail = tail                # the ID without the path
        self.qualname = qualname


class _TypeParam:
    __slots__ = ("name", "node", "ast", "scope", "method")

    def __init__(self, ast, scope=None):
        self.name = ast["name"]
        self.ast = ast
        self.node = None
        self.scope = scope              # where its bounds are looked up
        self.method = scope is not None  # of a method or constructor (that of a class gets its scope in ``enter_scopes``)


class _Type:
    """A class, interface, enum, record or annotation interface, with the members it declares."""
    __slots__ = ("name", "category", "nesting", "ast", "members", "outer", "scope", "header", "fields", "types",
                 "parents", "supers", "node", "owner", "inits", "inherited", "private", "params", "static", "local",
                 "places", "implicit")

    def __init__(self, name, category, nesting, ast, members, outer, parents, params):
        self.name = name
        self.category = category
        self.nesting = nesting
        self.ast = ast
        self.members = members
        self.outer = outer              # the type around it, None at the top
        self.fields = {}
        self.types = {}
        self.parents = parents          # the supertypes as written, or a _Type (the body of an enum constant)
        self.supers = None              # the same as _Type, None for one that is not decided
        self.params = params
        self.node = self.owner = self.scope = self.header = None
        self.inits = {}                 # static? -> _Owner of the initializer Func
        self.inherited = {}
        self.private = "private" in ast.get("modifiers", ())
        self.places = {}                # static? -> the scope of its fields' types and initializers
        self.implicit = _OF_ENUM if category == J.C_ENUM else {part["name"] for part in ast.get("components", ())} \
            if category == J.C_RECORD else ()       # the methods it has without a declaration
        # JLS §8.1.3, §8.5.1, §8.9, §8.10, §9.1.1.3, §9.5
        self.static = nesting in (J.N_MEMBER, J.N_LOCAL) and (
            category != J.C_CLASS or "static" in ast.get("modifiers", ())
            or nesting == J.N_MEMBER and outer.category in (J.C_INTERFACE, J.C_ANNOTATION))
        self.local = nesting in (J.N_LOCAL, J.N_ANONYMOUS) or outer is not None and outer.local


class _Var:
    __slots__ = ("name", "kind", "node", "owner", "scope", "written", "dims", "init", "final", "private", "static",
                 "constant", "captured", "maybe_captured", "writes", "maybe_written", "ast", "untyped", "text", "samples")

    def __init__(self, name, kind, ast, written, dims, *, init=None, final=False, private=False, static=False,
                 owner=None, scope=None):
        self.name = name
        self.kind = kind
        self.ast = ast
        self.written = written          # the declared type: a Type node, a string or None
        self.dims = dims                # the dimensions behind the name
        self.init = init
        self.final = final
        self.private = private
        self.static = static
        self.owner = owner              # the _Owner of a local variable or parameter, None for a member
        self.scope = scope              # the _Scope its initializer is looked up in
        self.node = None
        self.constant = _UNSET
        self.captured = False
        self.maybe_captured = False     # used from inside, if the name is not something else
        self.writes = []                # the NameExpressions that are assigned
        self.maybe_written = False
        self.untyped = False            # can it be without a type for javac (``java_untyped``)?
        self.samples = None             # one constant of each type that it can have (``sampled``)
        self.text = None                # can its type be java.lang.String (``is_text``)?


class _Value:
    """Of the value of an element of an annotation: the annotation."""
    __slots__ = ("annotation", "scope", "name")

    def __init__(self, annotation, scope):
        self.annotation = annotation
        self.scope = scope              # where the name of the annotation is looked up
        self.name = None                # the NameExpression in it that is looked at


class _Ctx:
    """Where the walk is: immutable, shared by the siblings of a node."""
    __slots__ = ("scope", "parent", "owner", "cls", "labels", "entry", "near", "argument", "constant")

    def __init__(self, scope, parent, owner, cls, labels, entry=None, near=None, argument=None, constant=None):
        self.scope = scope
        self.parent = parent            # index of the enclosing graph node (ast layer)
        self.owner = owner
        self.cls = cls                  # the _Type whose instance ``this`` is
        self.labels = labels            # (name, Label node, outer labels) or None
        self.entry = entry              # where the names in type annotations are looked up, None: in ``scope``
        self.near = near                # what the innermost scope is for javac: None (that of ``scope``) or _EMPTY, _ALL
        self.argument = argument        # of a call around, if javac puts off looking at it: (the argument, the _Ctx of the
                                        # call, the call)
        self.constant = constant        # in an annotation: the _Value; javac takes only constants there

    def but(self, **changes):
        out = _Ctx(self.scope, self.parent, self.owner, self.cls, self.labels, self.entry, self.near, self.argument, self.constant)
        for key, value in changes.items():
            setattr(out, key, value)
        return out


def _names(value):
    """The dotted name of a type as the tree holds it: a string or a Type node."""
    return value if value.__class__ is str else value.get("name", "")


def spell(value, dims=0, arguments=True):
    """A type as one string: ``Map.Entry<K,V[]>[]``; without ``arguments`` also without the qualifier."""
    out, pending = [], [(value, dims)]
    while pending:
        item, more = pending.pop()
        if item.__class__ is str:
            out.append(item if arguments or more is None else item.rsplit(".", 1)[-1])
            if more:
                out.append("[]" * more)
            continue
        kind = item.get("type")
        if kind == "Wildcard":
            out.append("?" if item["bound"] is None else f"? {item['boundKind']} ")
            if item["bound"] is not None:
                pending.append((item["bound"], 0))
            continue
        if kind == "IntersectionType":
            parts = [(bound, 0) for bound in item["bounds"]]
            pending.extend(reversed([p for part in parts for p in (("&", None), part)][1:]))
            continue
        more = (more or 0) + item.get("dimensions", 0)
        if not arguments or "segments" not in item:
            pending.append((item["name"], more))
            continue
        parts = []
        for index, segment in enumerate(item["segments"]):
            parts.append((("." if index else "") + segment["name"], None))
            if segment["arguments"]:
                parts.append(("<", None))
                for number, argument in enumerate(segment["arguments"]):
                    parts += [(",", None), (argument, 0)] if number else [(argument, 0)]
                parts.append((">", None))
        parts.append(("[]" * more, None))
        pending.extend(reversed(parts))
    return "".join(out)


def children(node):
    """The child nodes in source order (the untyped dicts of the tree are looked through)."""
    found, pending = [], [value for key, value in node.items() if key != "ranges"]
    while pending:
        value = pending.pop()
        if value.__class__ is list:
            pending.extend(value)
        elif value.__class__ is dict:
            if "type" in value:
                found.append(value)
            elif "range" in value:              # a type segment or an annotation element
                pending.extend(v for k, v in value.items() if k != "ranges")
    if len(found) > 1:
        found.sort(key=lambda child: (child["range"][0], child["range"][1]))
    return found


class _Builder:
    def __init__(self, source, path, tree, before=None):
        self.source = source
        self.learned = before.learned if before else {}     # ``call_key`` -> generic? -> can the method be that?
        self.waiting = set()            # the keys of calls whose method was not decided when they were looked at
        self.from_object = _FROM_OBJECT.search(source) is not None
        self.undecided = False          # is there such a call?
        self.again = False              # has something been learned that can decide one of them?
        self.file = path
        self.tree = tree
        self.map = _Map(source)
        self.nodes, self.ids, self.edges = [], [], []
        self.alloc = M.IdAllocator()
        self.path = M.id_path(path)
        self.stack = []
        self.child_count = {}
        self.unresolved = {}
        self.declared = {}              # id of a declaring node -> _Var
        self.targets = {}               # id of a NameExpression -> _Var, None (not a constant) or K.UNKNOWN
        self.types = {}                 # id of a type declaration -> _Type
        self.locals = []
        self.choices = {}               # id of an argument -> what is known of the method (``choice``)
        self.given = {}                 # id of an argument -> the ids of the nodes that can be its value (``gives``)
        self.behind = {}                # _TypeParam -> what its members come from (``bounds``)
        self.elements = {}              # id of an annotation interface -> the types of its elements (``element_types``)
        self.names = TypeNames(tree, self.find_type, lambda cls, name: self.member(cls, name, "types"), results, children)
        if before is not None:
            self.names.known = before.names.known
        self.untyped = Untyped(self.untyped_head, children)
        self.typing = self.untyped.types = Types(self.names, self.named_variable, lambda node: self.first_of.get(id(node)),
                                                 lambda cls, name: self.member(cls, name, "fields")[1], self.constant_of,
                                                 self.supers, self.untyped.values)
        self.conditions = set()         # names that the file does not declare and has as a condition: boolean (or Boolean)
        self.inheritable = {}           # (id of an annotation, a name in it, a _Var) -> ``can_inherit``
        self.standing = {}              # the same -> ``can_stand``
        self.sure = None                # a name that no type inherits from outside of the file (``certain``)
        self.first_of = {}              # id of a dotted NameExpression -> the _Var it begins with
        self.heads = set()               # the ids of the NameExpressions and calls that begin with such a variable
        self.bodies = {}                # id of an _Owner -> its blocks and expressions
        self.reach = Reach(self.constant_of)
        self.package = tree["package"]["name"] if tree["package"] else ""
        imports = tree["imports"]
        self.imported = {i["name"].rsplit(".", 1)[-1] for i in imports if not i["static"] and not i["onDemand"]}
        self.static_imported = {i["name"].rsplit(".", 1)[-1] for i in imports if i["static"] and not i["onDemand"]}
        self.static_on_demand = any(i["static"] and i["onDemand"] for i in imports)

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

    def numbered(self, ctx):
        return self.alloc.numbered(self.path, ctx.owner.tail)

    def tail(self, node):
        return self.ids[node][len(self.path) + 2:]

    def named(self, qualname):
        return self.alloc.scoped(self.path, qualname)

    def block(self, span, ctx, scope_kind, scope="block", role="body"):
        parent = self.nodes[ctx.parent]
        depth = parent["depth"] + 1 if parent["kind"] == M.BLOCK else 1
        node = self.add(M.BLOCK, self.numbered(ctx), span, depth=depth, scope_kind=scope_kind)
        self.child(ctx.parent, node, role)
        return ctx.but(parent=node, scope=_Scope(scope, ctx.scope), near=None)

    def push(self, *items):
        """Work in source order: (handler, node, context)."""
        self.stack.extend(reversed(items))

    def visit(self, node, ctx):
        return self.handlers[node["type"]], node, ctx

    def visits(self, nodes, ctx):
        return [self.visit(node, ctx) for node in nodes if node.__class__ is dict]

    # -- type annotations inside of code (spec §6.2) -----------------------------------------------
    # Before javac looks at the body of a method, constructor or initializer block, or at the initializer of a field, it
    # looks at all type annotations in it, with the scope from before the code: nothing the code declares is seen.  That
    # scope is ``ctx.entry``.  In a body the declared types of local variables are left for later (``declaring``).

    def noted(self, nodes, ctx):
        """Work for the annotations of a type."""
        return [(_Builder.on_type_annotation, node, ctx) for node in nodes]

    def on_type_annotation(self, node, ctx):
        """What is in it is looked up in ``entry``, and its name too.  Only the name of one on the type of an anonymous
        class is looked up where the type stands: javac looks at the type before it makes the class."""
        entry = ctx if ctx.entry is None else ctx.but(scope=ctx.entry)
        cls = self.type_of(node["name"], ctx.scope)
        if cls is not None and cls.category == J.C_ANNOTATION:
            self.on_types_only(cls)
        self.annotation(node, ctx if entry.scope.kind == "header" else entry, entry)

    @staticmethod
    def declaring(ctx):
        """The context for the annotations and the type of a local variable: in the initializer of a field its type
        annotations are looked up like all others, in a body where the declaration stands."""
        return ctx if ctx.entry is None or ctx.entry.kind == "class" else ctx.but(entry=None)

    # -- types of the file -----------------------------------------------------------------------
    def make_type(self, ast, outer, scope, nesting):
        """The _Type of a declaration and of the types it declares; ``scope``: the scope around it."""
        first = None
        pending = [(ast, outer, scope, nesting)]
        made = []
        while pending:
            ast, outer, scope, nesting = pending.pop(0)
            parents = [*ast.get("extends", ()), *ast.get("implements", ())]
            cls = _Type(ast["name"], _CATEGORY[ast["type"]], nesting, ast, ast["members"], outer, parents,
                        {p["name"]: _TypeParam(p) for p in ast.get("typeParameters", ())})
            self.enter_scopes(cls, scope)
            pending += self.enter_members(cls)
            if nesting == J.N_MEMBER:
                outer.types.setdefault(cls.name, cls)
            self.types[id(ast)] = cls
            made.append(cls)
            first = first or cls
        return first, made

    def make_body(self, name, category, ast, members, outer, scope, parents):
        """The _Type of an anonymous class or of the body of an enum constant."""
        cls = _Type(name, category, J.N_ANONYMOUS, ast, members, outer, parents, {})
        self.enter_scopes(cls, scope)
        made, pending = [cls], self.enter_members(cls)
        for item in pending:
            made += self.make_type(*item)[1]
        self.settle(made)
        return cls

    def enter_scopes(self, cls, scope):
        cls.header = _Scope("header", scope, around=cls.outer, static=cls.static)
        cls.header.types = cls.params
        for param in cls.params.values():
            param.scope = cls.header
        cls.scope = _Scope("class", scope, cls)
        cls.scope.vars, cls.scope.types = cls.fields, cls.types
        cls.places = {static: _Scope("field", cls.scope, static=static) for static in (True, False)}

    def enter_members(self, cls):
        """Enter the fields; the member types as work for ``make_type``."""
        implicit = cls.category in (J.C_INTERFACE, J.C_ANNOTATION)
        for constant in cls.ast.get("constants", ()):
            self.enter_field(cls, _Var(constant["name"], J.D_ENUM, constant, cls.name, 0, final=True, static=True,
                                       scope=cls.scope))
        for part in cls.ast.get("components", ()):
            self.enter_field(cls, _Var(part["name"], J.D_RECORD, part, part["parameterType"], int(part["variadic"]),
                                       final=True, private=True, scope=cls.scope))
        types = []
        for member in cls.members:
            kind = member["type"]
            if kind == "FieldDeclaration":
                modifiers = member["modifiers"]
                static = implicit or "static" in modifiers
                for variable in member["variables"]:
                    self.enter_field(cls, _Var(
                        variable["name"], J.D_STATIC if static else J.D_FIELD, variable, member["fieldType"],
                        variable["dimensions"], init=variable["initializer"], final=implicit or "final" in modifiers,
                        private="private" in modifiers, static=static, scope=cls.places[static]))
            elif kind in _CATEGORY:
                types.append((member, cls, cls.scope, J.N_MEMBER))
        return types

    def enter_field(self, cls, var):
        cls.fields.setdefault(var.name, var)
        self.declared[id(var.ast)] = var

    def settle(self, made):
        """Decide the supertypes and the constants of classes in a local scope now: later declarations of the block
        must not be seen."""
        for cls in made:
            self.supers(cls)
        for cls in made:
            for var in cls.fields.values():
                if var.final and var.init is not None:
                    self.constant(var)

    def supers(self, cls):
        if cls.supers is None:
            cls.supers = (None,)            # asked for again while it is looked up: not decided
            found = [parent if parent is None or parent.__class__ is _Type else self.type_of(parent, cls.header)
                     for parent in cls.parents]
            cls.supers = tuple(parent for parent, written in zip(found, cls.parents) if parent is not None or written is None
                               or not self.names.is_object(written, cls.header))
        return cls.supers

    def inherited(self, cls, name, what):
        """(member, open types) of the supertypes of ``cls``: a member that the file decides, or None and the types
        with a supertype that may have it.  ``what``: "fields" or "types".

        A member that is found is the only one an accepted program can have: a second one from another supertype would
        make the name ambiguous (JLS §8.3, §8.5).  A private member is not inherited, and hides what is behind it.
        """
        key = what, name
        known = cls.inherited.get(key)
        if known is not None:
            return known
        hits, opened, seen = [], [], {id(cls)}
        pending = [cls]
        while pending:
            current = pending.pop()
            if what == "types" and name == "EnumDesc" and current.category == J.C_ENUM:
                opened.append(current)          # java.lang.Enum declares it; its fields are private
            for parent in self.supers(current):
                if parent is None:
                    if current not in opened:
                        opened.append(current)
                elif id(parent) not in seen:
                    seen.add(id(parent))
                    own = getattr(parent, what).get(name)
                    if own is None:
                        pending.append(parent)
                    elif not own.private:
                        hits.append(own)
        result = (hits[0], ()) if len(hits) == 1 else (None, tuple(opened) if not hits else (cls,))
        cls.inherited[key] = result
        return result

    # -- lookup ----------------------------------------------------------------------------------
    def find(self, name, scope, what):
        """(state, declaration, detail) of a simple name: ``detail`` is the class a field is a member of, or the
        types with an open supertype (then the declaration is what stands further out, if nothing is inherited).
        "uncertain": the declaration is in scope or not."""
        return self.find_field(name, scope) if what == "fields" else self.find_type(name, scope)

    @staticmethod
    def beside(header):
        """The innermost scope around a class, without the ones of pattern variables."""
        if header.near is not None:
            return header.near
        scope = header.parent
        while scope.kind == "flow":
            scope = scope.parent
        return scope

    def find_field(self, name, scope):
        """In the header of a class javac asks the innermost block and then the members of the class around it, also
        the inherited ones, before the scopes between the two."""
        blocked = None
        while scope is not None:
            found = scope.vars.get(name)
            cls = scope.cls
            if scope.around is not None and found is None:
                near = self.beside(scope)
                if near.kind in ("block", "group"):
                    found = near.vars.get(name)
                if found is None:
                    state, found, opened = self.member(scope.around, name, "fields")
                    if state is _FOUND:
                        return (_FOUND, found, scope.around) if blocked is None else (_BLOCKED, found, blocked)
                    if state is _BLOCKED and blocked is None and name != self.sure:
                        blocked = opened
            if found is not None:
                if blocked is not None:
                    return _BLOCKED, found, blocked
                if not scope.certain:
                    return _UNCERTAIN, found, ()
                return _FOUND, found, cls
            if cls is not None:
                found, opened = self.inherited(cls, name, "fields")
                if found is not None:
                    return (_FOUND, found, cls) if blocked is None else (_BLOCKED, found, blocked)
                if opened and blocked is None and name != self.sure:
                    blocked = opened
            scope = scope.parent
        return (_NOWHERE, None, ()) if blocked is None else (_BLOCKED, None, blocked)

    def find_type(self, name, scope):
        """A type as javac looks for it (``Resolve.findType``; spec §6.2): one class body after the other, from the
        inside.  In each, first the type variables and local types of its code (then the type variables of the class),
        next the member types it declares, then the inherited ones.  A type variable gives way to a member type that
        the class declares when it is one of the class itself, or when something static stands between it and the use;
        in the header of a class it never does.  (``detail`` of a type variable: something static hides it, so javac
        rejects the use.)  A header has a body of its own: the type variables of the class, the
        local types of the innermost block, the type variables of a local class around it, the members of the class
        around it."""
        header = scope.clause
        blocked = None
        static = False                          # is there something static between the use and the scope?
        while scope.parent is not None:
            if scope.kind == "header":
                around, near = scope.around, self.beside(scope)
                found = scope.types.get(name)
                if found is None and near.kind in ("block", "group"):
                    found = near.types.get(name)
                if found is None and near.kind == "class" and around.local:
                    found = around.params.get(name)
                if found is not None and not header and around is not None and not self.of_code(found):
                    found = around.types.get(name, found)       # (``branch``: the rule of a body, as below)
                state, opened = _FOUND, ()
                if found is None and around is not None:
                    state, found, opened = self.member(around, name, "types")
                if found is not None:
                    return (_FOUND, found, ()) if blocked is None else (_BLOCKED, found, blocked)
                if opened and blocked is None:
                    blocked = opened
                static = static or scope.static
                scope = scope.parent
                continue
            variable, of_code, here = None, False, False
            while scope.cls is None:
                if variable is None:
                    variable = scope.types.get(name)
                if scope.kind == "func" and variable is not None:
                    of_code = True              # not so in the initializer of a field outside of a lambda
                here = here or scope.static
                scope = scope.parent
            cls = scope.cls
            hidden = static
            if variable is None:
                variable, hidden = cls.params.get(name), static or here
            hidden = hidden and variable.__class__ is _TypeParam
            found = cls.types.get(name)
            if variable is not None and (header or found is None or of_code and not hidden):
                if blocked is None:
                    return _FOUND, variable, hidden
                # an error for javac: if it accepts the program, one of the open types has the name
                return _BLOCKED, None if hidden else variable, blocked
            if found is None:
                found, opened = self.inherited(cls, name, "types")
                if opened and blocked is None:
                    blocked = opened
            if found is not None:
                return (_FOUND, found, ()) if blocked is None else (_BLOCKED, found, blocked)
            static = static or here or cls.static
            scope = scope.parent
        found = scope.types.get(name)
        if blocked is not None:
            return _BLOCKED, found, blocked
        return (_FOUND, found, ()) if found is not None else (_NOWHERE, None, ())

    @staticmethod
    def of_code(found):
        """Is a type that a header sees before the members of the class around it a local type?  One in the initializer
        of a field, outside of a lambda, does not count.  Of the type variables those of a method do."""
        if found.__class__ is _TypeParam:
            return found.method
        scope = found.header.parent
        while scope.cls is None and scope.kind != "func":
            scope = scope.parent
        return scope.kind == "func"

    @staticmethod
    def top(scope):
        """The type at the top of the file whose private members the code of a scope can use (JLS §6.6.1).  None in the
        header of such a type: for javac it is outside of the type."""
        while scope is not None and scope.cls is None and scope.kind != "header":
            scope = scope.parent
        cls = scope and (scope.around if scope.kind == "header" else scope.cls)
        while cls is not None and cls.outer is not None:
            cls = cls.outer
        return cls

    def member(self, cls, name, what):
        """(state, declaration, open types) of a member of a type of the file."""
        own = getattr(cls, what).get(name)
        if own is not None:
            return _FOUND, own, ()
        found, opened = self.inherited(cls, name, what)
        return (_FOUND, found, ()) if found is not None else (_BLOCKED, None, opened) if opened else (_NOWHERE, None, ())

    def type_of(self, value, scope):
        """The _Type a type as written names, or None."""
        if value.__class__ is dict and value.get("dimensions"):
            return None
        names = _names(value).split(".")
        if names[0] in _NOT_TYPES:
            return None
        state, found, _ = self.find(names[0], scope, "types")
        for name in names[1:]:
            if state is not _FOUND or found.__class__ is not _Type:
                return None
            state, found, _ = self.member(found, name, "types")
        return found if state is _FOUND and found.__class__ is _Type else None

    def static_import_may_have(self, name):
        return self.static_on_demand or name in self.static_imported

    def outside(self, name, static=False):
        """The reason for a name the file does not declare."""
        if static:
            if name in self.static_imported:
                return J.REASON_IMPORT
            return J.REASON_STATIC_IMPORT if self.static_on_demand else J.REASON_OUTSIDE
        return J.REASON_IMPORT if name in self.imported or name in self.static_imported else J.REASON_OUTSIDE

    def resolve(self, names, scope, mode):
        """[(space, state, declaration, detail or reason)] per part of a dotted name (JLS §6.5).

        ``mode``: "type" (every part is a package or a type), "value" (the last part is a variable) or "head" (what
        stands before ``.m()`` or ``::``: a variable, else a type)."""
        parts = self.resolve_in(names, scope, mode)
        if scope.other is None:
            return parts
        others = self.resolve_in(names, scope.other, mode)
        if parts[0][2] is others[0][2]:         # (the first part decides the others)
            return parts
        out = [(self.space_of(0, names, mode), _NOWHERE, None, (J.REASON_METHOD, (), (parts[0][2], others[0][2])))]
        for index in range(1, len(names)):      # (two types can inherit one member)
            one, other = parts[index], others[index]
            out.append(one if one[1] is _FOUND and other[1] is _FOUND and one[2] is other[2]
                       else (self.space_of(index, names, mode), _NOWHERE, None, (J.REASON_HEAD, ())))
        return out

    @staticmethod
    def space_of(index, names, mode):
        """What a part of a dotted name can be before it is looked up."""
        return J.SP_AMBIGUOUS if index < len(names) - 1 or mode == "head" else J.SP_TYPE if mode == "type" else J.SP_VALUE

    def meaning(self, names, parts, scope, mode):
        """What a name in an annotation on the type of an anonymous class means in a program that javac accepts: a
        variable or type, None when there is no such program, K.UNKNOWN when the file does not decide it, _ERRONEOUS,
        _PERHAPS.  A value has to be a constant or the constant of an enum, and a type variable alone is no type there
        (``T.class``, a cast, an annotation); behind ``T.`` stands a member of its bounds that is not private."""
        _, state, first, detail = parts[0]
        if first.__class__ is _Var and first.untyped:
            return _ERRONEOUS if state is _FOUND else _PERHAPS
        if first.__class__ is _Var and len(names) > 1:
            return None                         # behind this variable, or a field that is inherited instead, stands no constant
        if state is not _FOUND and len(names) > 1:  # (behind a field that is inherited or imported stands no constant)
            state, first, detail = self.find(names[0], scope, "types")
        if state is not _FOUND:
            return K.UNKNOWN
        if first.__class__ is _TypeParam and detail:
            return None
        if first.__class__ is _Var and not first.static and scope.around is not None and scope.around.static \
                and detail is not scope.around and self.beside(scope).vars.get(names[0]) is not first:
            return None                         # javac has left the static class when it finds the variable
        pending, seen, meant = [(first, 1, False)], set(), []
        while pending:
            found, index, variable = pending.pop()
            if (id(found), index, variable) in seen:
                continue
            seen.add((id(found), index, variable))
            if index == len(names):
                if found.__class__ is not _TypeParam:
                    meant.append(found)
            elif found.__class__ is _TypeParam:
                bounds, decided = self.bounds(found)
                if not decided:
                    return K.UNKNOWN
                pending += [(bound, index, True) for bound in bounds]
            elif found.__class__ is _Type:      # (what stands behind a variable is no constant)
                for what in ("types",) if mode == "type" else ("fields", "types"):
                    state, member, _ = self.member(found, names[index], what)
                    if state is _BLOCKED and (what == "types" or index == len(names) - 1):
                        return K.UNKNOWN
                    if state is _FOUND and not (member.private and (variable or self.top(scope) is not self.top(found.scope))):
                        if what == "types" or member.static:
                            pending.append((member, index + 1, False))
                        break
        return K.UNKNOWN if len(meant) > 1 else meant[0] if meant else None

    # -- expressions without a type for javac (``java_untyped``) --------------------------------------
    def note_head(self, node, parts):
        if self.untyped.met:
            _, state, found, detail = parts[0]
            if state is _FOUND and found.__class__ is _Var and len(parts) > 1:
                self.first_of[id(node)] = found
            if any(var.__class__ is _Var and var.untyped for var in
                   (detail[2] if state is not _FOUND and len(detail) > 2 else (found,))):
                self.heads.add(id(node))

    def untyped_head(self, node, scope):
        """Can the variable that a NameExpression or the name of a call begins with be without a type?  ``scope``: where the
        node is, None when it has been walked."""
        if scope is None or id(node) in self.heads:
            return id(node) in self.heads
        return (node["type"] == "NameExpression" or "." in node["name"]) and self.untyped_name(node, scope)

    def untyped_name(self, node, scope):
        name = node["name"].split(".", 1)[0]
        return any(var.__class__ is _Var and var.untyped for var in
                   (self.find_field(name, around)[1] for around in (scope, scope.other) if around is not None))

    def named_variable(self, node):
        """The _Var that a NameExpression or MemberAccess names, which has been walked, or None."""
        found = self.targets.get(id(node))
        return found if found.__class__ is _Var else None

    def typed_at(self, node, ctx):
        """Note where an expression with a type written in it stands (``java_types``)."""
        if self.untyped.met:
            self.typing.places[id(node)] = ctx.scope

    def on_inferred(self, item, ctx):
        """The type of a ``var`` variable, behind the expression that it comes from."""
        var, source = item
        var.untyped = self.untyped.of(source)
        if self.untyped.met and not var.untyped:
            self.typing.inferred[var] = K.run(self.typing.of(source))

    def bounds(self, param):
        """(types, are they all in the file?) that the members of a type variable come from, through the bounds that are
        type variables too."""
        known, pending = self.behind, [param]
        while pending:
            current = pending[-1]
            if known.get(current) is not None:
                pending.pop()
                continue
            types, decided, waiting = {}, True, []
            for written in current.ast["bounds"]:
                state, found = self.bound(written, current.scope)
                if state is not _FOUND:
                    decided = False
                elif found.__class__ is _Type:
                    types[id(found)] = found
                elif found not in known:
                    waiting.append(found)
                elif known[found] is not None:  # (else a cycle, which javac rejects)
                    types.update((id(item), item) for item in known[found][0])
                    decided = decided and known[found][1]
            known[current] = None
            if waiting:
                pending += waiting
            else:
                known[current] = tuple(types.values()), decided
        return known[param]

    def bound(self, written, scope):
        """(state, type or type variable) of a bound."""
        name = _names(written)
        if "." not in name:
            return self.find(name, scope, "types")[:2]
        found = self.type_of(written, scope)
        return _NOWHERE if found is None else _FOUND, found

    # -- the values of annotations (JLS §9.7.1; spec §6.2) -------------------------------------------
    def element_types(self, cls):
        """name -> (what its type can be, is it an array?) of the elements of an annotation interface: a set with a primitive type
        or what ``java_typenames`` says."""
        known = self.elements.get(id(cls))
        if known is None:
            known = self.elements[id(cls)] = {}
            for member in cls.members:
                if member["type"] == "AnnotationElement":
                    written = member["elementType"]
                    dims = member.get("dimensions", 0) + (written.get("dimensions", 0) if written.__class__ is dict else 0)
                    name = _names(written)
                    known[member["name"]] = {name} if name in K.PRIMITIVE else self.names.of(name, cls.scope), dims > 0
        return known

    def on_types_only(self, cls):
        """An annotation of the interface is on a type: javac accepts that only behind java.lang.annotation.Target."""
        targets = [item["name"] for item in cls.ast["modifiers"] if item.__class__ is dict
                   and item["name"].rsplit(".", 1)[-1] == "Target"]
        if targets == ["java.lang.annotation.Target"] and self.names.prove("java"):
            self.elements.clear()
            self.again = self.again or self.undecided or self.untyped.met or self.from_object

    def wanted(self, annotation, element, scope):
        """What ``element_types`` says of an element of an annotation, None when the annotation is not one of the file."""
        cls = self.type_of(annotation["name"], scope)
        return self.element_types(cls).get(element) if cls is not None and cls.category == J.C_ANNOTATION else None

    def suits(self, value, wanted, scope, mean):
        """Can javac accept the value for an element of an annotation?  ``wanted``: its type, None when not known;
        ``mean``: what a NameExpression in the value means (``meaning``); ``scope``: where annotations in it are looked up."""
        types, array = wanted or (None, True)
        return (array or value["type"] != "ElementValueArrayInitializer") and all(
            self.fits(kind, types) for kind in self.kinds(value, scope, mean))

    def kinds(self, value, scope, mean):
        """What the value, or each one of an array, is: a set of the types that an annotation can be, CLASS, the _Type of the enum
        it is a constant of, (constant, does only its type count?), a list of such pairs, None for something that no element
        takes, _ERRONEOUS or K.UNKNOWN."""
        return [self.kind(item, scope, mean) for item in (value["values"] if value["type"] == "ElementValueArrayInitializer"
                                                          else [value])]

    @staticmethod
    def fits(kind, types):
        """... for an element that has one of the types?"""
        if kind is None or kind is K.UNKNOWN or not types:
            return kind is not None
        if kind.__class__ is list:
            return any(_Builder.fits(item, types) for item in kind)
        if kind.__class__ is set:
            return not kind or not kind.isdisjoint(types)
        if kind is _ERRONEOUS:                  # javac reports only an enum and an annotation that it is not
            return any(item in K.PRIMITIVE or item in (STRING, CLASS) for item in types)
        if kind is CLASS or kind.__class__ is _Type:
            return kind in types
        constant, sampled = kind
        return any(constant[0] == "String" if item == STRING else item in K.PRIMITIVE and K.assignable(constant, item, not sampled)
                   for item in types)

    def kind(self, value, scope, mean):
        while value["type"] == "ParenthesizedExpression":
            value = value["expression"]
        if value["type"] in _ANNOTATIONS:
            return self.names.of(value["name"], scope)
        if value["type"] == "ClassLiteral":
            return CLASS
        if self.untyped.met and value["type"] != "ConditionalExpression":   # (that has the type of the element)
            if self.untyped.of_value(value, lambda node: mean(node) is _ERRONEOUS):
                return _ERRONEOUS
            if self.untyped.of_value(value, lambda node: mean(node) in (_ERRONEOUS, _PERHAPS)):
                return K.UNKNOWN
        if value["type"] == "NameExpression":
            found = mean(value)
            if found.__class__ is _Var and found.kind == J.D_ENUM:
                return found.scope.cls
        loose, zero, chosen, unknown = K.Loose(), K.Loose(True), {}, {}

        def named(node):
            if id(node) in chosen:
                return chosen[id(node)]
            found = mean(node)
            if found.__class__ is tuple:        # a sample
                loose.used = True
                return found
            if found.__class__ is not _Var:
                if found is not K.UNKNOWN and found is not _PERHAPS:
                    return None
                unknown[id(node)] = self.samples(node, scope)   # (without a type it gives no constant)
                return K.UNKNOWN
            constant = yield self.constant_value(found)
            if constant is K.UNKNOWN:           # if it is a constant, its type is known
                sample = _SAMPLES.get("String" if found.text else _names(found.written))
                if sample is None:
                    unknown[id(node)] = self.sampled(found)
                else:
                    loose.used = True
                    return sample
            return constant

        constant = K.run(K.evaluate(value, named, loose))
        if constant is None and loose.used and K.run(K.evaluate(value, named, zero)) is not None:
            return K.UNKNOWN                    # by another value than that of the sample it can be possible
        if constant is not K.UNKNOWN:
            return constant and (constant, loose.used)
        if value["type"] == "NameExpression" and mean(value).__class__ is not _Var:
            return constant                     # it can be the constant of an enum
        return self.any_type(value, named, chosen, unknown)

    @staticmethod
    def any_type(value, named, chosen, unknown):
        """The values that an expression can have, as a list with one for each type: every unknown name in it stands for a
        constant of one of the types in ``unknown``."""
        size = value["range"][1] - value["range"][0]
        if None in unknown.values() or len(unknown) > 2 or size > (2000 if len(unknown) == 1 else 200):
            return K.UNKNOWN
        found = {}
        for samples in product(*unknown.values()):
            chosen.update(zip(unknown, samples))
            constant = K.run(K.evaluate(value, named, K.Loose(True)))
            if constant is not None:
                found[constant[0]] = constant, True
        chosen.clear()
        return list(found.values()) or None

    def samples(self, node, scope):
        """The constants that an undecided name can stand for, one of each type."""
        name = node["name"]
        return (_SAMPLES["boolean"],) if name in self.conditions and self.find_field(name, scope)[0] is _NOWHERE \
            else tuple(_SAMPLES.values())

    def sampled(self, var):
        """The same for a variable declared with ``var`` whose initializer is not decided; None: not known."""
        if var.samples is None:
            chosen, unknown = {}, {}

            def named(node):
                if id(node) in chosen:
                    return chosen[id(node)]
                constant = yield self.named_constant(node, var.scope)
                if constant is K.UNKNOWN:
                    target = self.targets.get(id(node))
                    sample = None if target.__class__ is not _Var else _SAMPLES.get("String" if target.text else _names(target.written))
                    unknown[id(node)] = self.samples(node, var.scope) if target.__class__ is not _Var else sample and (sample,)
                return constant

            K.run(K.evaluate(var.init, named, K.Loose(True)))
            found = self.any_type(var.init, named, chosen, unknown)
            var.samples = False if found is K.UNKNOWN else tuple(constant for constant, _ in found or ())
        return None if var.samples is False else var.samples

    def certain(self, names, parts, ctx):
        """``parts`` of a name in the value of an annotation; decided when it cannot be a field that is inherited from outside
        of the file: javac rejects every such field there."""
        _, state, found, _ = parts[0]
        if state is not _BLOCKED or found.__class__ is not _Var or self.can_inherit(names[0], found, ctx.constant, ctx.scope):
            return parts
        self.sure = names[0]
        parts = self.resolve(names, ctx.scope, "value")
        self.sure = None
        return parts

    def can_inherit(self, name, var, place, scope):
        """Does a type of such a field exist with which javac accepts all values of the annotation?  ``var``: what the name is
        if it is not inherited.  (An enum constant is inherited only by the bodies of the enum, which the file has.)"""
        key = id(place.annotation), name, var
        known = self.inheritable.get(key)
        if known is None:
            values = self.annotation_values(place.annotation, place.scope)
            means = {}

            def mean(node):
                names = node["name"].split(".")
                if names[0] == name:
                    return sample if len(names) == 1 else None      # (behind a variable stands no constant)
                if id(node) not in means:
                    means[id(node)] = K.UNKNOWN if scope.other is not None else self.meaning(
                        names, self.resolve_in(names, scope, "value"), scope, "value")
                return means[id(node)]

            known = False
            for sample in _SAMPLES.values():
                if self.all_suit(values, mean):
                    known = True
                    break
            self.inheritable[key] = known
        return known

    def annotation_values(self, annotation, scope):
        """(value, name of the element, the annotation, the scope) of an annotation and of those in its values."""
        out, pending = [], [annotation]
        while pending:
            item = pending.pop()
            for name, value in self.pairs(item):
                out.append((value, name, item, scope))
                for part in value["values"] if value["type"] == "ElementValueArrayInitializer" else [value]:
                    while part["type"] == "ParenthesizedExpression":
                        part = part["expression"]
                    if part["type"] in _ANNOTATIONS:
                        pending.append(part)
        return out

    @staticmethod
    def pairs(annotation):
        return [("value", annotation["value"])] if annotation["type"] == "SingleElementAnnotation" \
            else [(pair["name"], pair["value"]) for pair in annotation.get("elements", ())]

    def all_suit(self, values, mean, elsewhere=None):
        """Can javac accept all the values (``annotation_values``)?  ``elsewhere``: (name of an annotation, element, scope) ->
        the ``families`` of its values, when the annotation can be from elsewhere: what it takes is not known, but it is one type."""
        elsewhere = {} if elsewhere is None else elsewhere
        for value, name, annotation, scope in values:
            wanted = self.wanted(annotation, name, scope)
            if not self.suits(value, wanted, scope, mean):
                return False
            if wanted is None:
                state = self.find_type(annotation["name"].split(".", 1)[0], scope)[0]
                families = elsewhere.setdefault((annotation["name"], name, state is _NOWHERE or scope), set())
                families.update(self.families(value, self.kinds(value, scope, mean)))
                if len(families) > 1:
                    return False
        return True

    def resolve_in(self, names, scope, mode):
        out = []
        previous = None                         # what the part before means: _Type, _Var or None
        for index, name in enumerate(names):
            space = self.space_of(index, names, mode)
            state, found, detail = _NOWHERE, None, ()
            if index == 0:
                reason = self.outside(name)
                if mode != "type":
                    state, found, detail = self.find(name, scope, "fields")
                    if state is _FOUND:
                        space = J.SP_VALUE
                    elif state is _NOWHERE and space == J.SP_VALUE:
                        reason = self.outside(name, static=True)
                    elif state is _NOWHERE and self.static_import_may_have(name):
                        reason = J.REASON_STATIC_IMPORT
                    elif state is _NOWHERE:
                        state, found, detail = self.find(name, scope, "types")
                        space = J.SP_TYPE if state is _FOUND else space
                    elif state is _BLOCKED and found is None and space != J.SP_VALUE:
                        found = self.find(name, scope, "types")[1]
                else:
                    state, found, detail = self.find(name, scope, "types")
                    space = J.SP_TYPE if state is _FOUND else space
            elif previous is None:
                reason = J.REASON_HEAD
            elif previous.__class__ is _Var:
                space, reason = J.SP_VALUE, J.REASON_MEMBER
            else:
                reason = J.REASON_MEMBER
                if previous.__class__ is _Type:
                    if mode != "type":
                        state, found, detail = self.member(previous, name, "fields")
                        if state is _FOUND and space != J.SP_VALUE and found.private and self.top(scope) is not self.top(previous.scope):
                            # javac passes over a field that is private there and takes the type of that name (spec §6.3)
                            other = self.member(previous, name, "types")
                            if other[0] is not _NOWHERE:
                                state, found, detail = other
                        if found.__class__ is _Type:
                            space = J.SP_TYPE
                        elif state is _FOUND:
                            space, detail = J.SP_VALUE, None
                    if state is _NOWHERE and space != J.SP_VALUE:
                        state, found, detail = self.member(previous, name, "types")
                        space = J.SP_TYPE if state is _FOUND or mode == "type" else space
            if state is _FOUND:
                out.append((space, state, found, detail))
                previous = found
                continue
            if state is _BLOCKED:
                reason = J.REASON_INHERITED
            elif state is _UNCERTAIN:
                reason = J.REASON_FLOW
            out.append((space, state, found, (reason, detail)))
            # behind a variable everything is a member, also when it is not known which
            previous = _MEMBER if space == J.SP_VALUE else None
        return out

    # -- constants (JLS §15.29) --------------------------------------------------------------------
    def constant(self, var):
        return K.run(self.constant_value(var)) if var.constant is _UNSET else var.constant

    def constant_value(self, var):
        """Generator: the value of a constant variable (JLS §4.12.4), None or K.UNKNOWN."""
        if var.constant is not _UNSET:
            return var.constant
        var.constant = None
        if not var.final or var.init is None or var.dims or var.written is None:
            return None
        written = var.written
        name = _names(written)
        if written.__class__ is dict and written.get("dimensions"):
            return None
        if name not in K.PRIMITIVE and name != "var":
            if not self.is_text(var):
                return None
            name = "String"
        value = yield K.evaluate(var.init, lambda node: self.named_constant(node, var.scope))
        if value is not None and value is not K.UNKNOWN and name != "var":
            value = K.convert(value, name)
        var.constant = value
        return value

    def is_text(self, var):
        """Can the type of the variable, which has no dimensions, be java.lang.String?"""
        if var.text is None:
            name = _names(var.written)
            var.text = name.rsplit(".", 1)[-1] == "String" and STRING in self.names.of(name, var.scope)
        return var.text

    def named_constant(self, node, scope):
        target = self.targets.get(id(node), _UNSET)
        if target is _UNSET:
            target = self.constant_target(self.resolve(node["name"].split("."), scope, "value"))
        if target.__class__ is _Var:
            return (yield self.constant_value(target))
        return target

    @staticmethod
    def constant_target(parts):
        """What a name in a constant expression leads to: only ``x`` and ``Type.x`` can be constant."""
        space, state, found, detail = parts[-1]
        if len(parts) > 1 and parts[-2][0] == J.SP_VALUE:
            return None
        return found if state is _FOUND else K.UNKNOWN

    def constant_of(self, node):
        """The value of an expression that has been walked."""
        return K.run(K.evaluate(node, lambda name: self.named_constant(name, None)))

    # -- uses ------------------------------------------------------------------------------------
    def use(self, name, span, ctx, space, access, found, *, reason=None, role=None, blocked=(), lexical=None, this=None,
            **attrs):
        if blocked:
            attrs["blocked_by"] = blocked
            if lexical is not None:
                attrs["lexical"] = lexical
        self.maybe_capture(lexical, ctx)
        if this is not None:
            attrs["implicit_this"] = this
        node = self.add(M.USE, self.numbered(ctx), span, name=name, access=access, space=space, **attrs)
        self.child(ctx.parent, node, role or (J.R_TYPE if access in (J.A_TYPE, J.A_IMPORT) else "operand"))
        if found is not None:
            extra = {}
            if found.__class__ is _Var and found.owner is not None and found.owner is not ctx.owner:
                extra["closure"] = found.captured = True
            self.ref(node, found, access, **extra)
        elif reason is not None:
            self.unresolved_edge(node, name, space, access, reason)
        return node

    def maybe_capture(self, var, ctx):
        """A name that is not decided can be this variable, in an annotation only when it can stand there."""
        if var.__class__ is _Var and var.owner is not None and var.owner is not ctx.owner and not var.maybe_captured \
                and (ctx.constant is None or self.can_stand(var, ctx.constant, ctx.scope)):
            var.maybe_captured = True

    def can_stand(self, var, place, scope):
        """Can javac accept the variable for the name that is looked at in the value of an annotation, there and at every other
        place of the annotation with that name?"""
        if not var.untyped and self.constant(var) is None:
            return False
        if place.name is None:
            return True
        name = place.name["name"].split(".", 1)[0]
        key = id(place.annotation), name, var
        known = self.standing.get(key)
        if known is None:
            alone = _ERRONEOUS if var.untyped else var

            def mean(node):
                if node["name"].split(".", 1)[0] == name:
                    return alone
                return _PERHAPS if self.untyped_name(node, scope) else K.UNKNOWN

            known = self.standing[key] = self.all_suit(self.annotation_values(place.annotation, place.scope), mean)
        return known

    def unresolved_edge(self, node, name, space, access, reason):
        what = {J.SP_TYPE: M.WHAT_TYPE, J.SP_METHOD: M.WHAT_CALLEE}.get(space, M.WHAT_SYMBOL)
        key = name, what, reason
        target = self.unresolved.get(key)
        if target is None:
            target = self.unresolved[key] = self.add(M.UNRESOLVED, self.named(f"?{name}"), self.nodes[node]["range"],
                                                     name=name, what=what, reason=reason)
            self.child(0, target, J.R_SYMBOL)
        self.ref(node, target, access, M.UNRESOLVED_CALL)

    def path_uses(self, names, places, ctx, mode, access=J.A_READ, parts=None):
        """The uses of a dotted name, one per part.  Returns the meaning of the last part."""
        if parts is None:
            parts = self.resolve(names, ctx.scope, mode)
        for index, (name, place, part) in enumerate(zip(names, places, parts)):
            space, state, found, detail = part
            how = J.A_TYPE if space == J.SP_TYPE else access if index == len(names) - 1 and space == J.SP_VALUE else J.A_READ
            if state is _FOUND:
                this = detail if found.__class__ is _Var and detail is not None and not found.static else None
                self.use(name, place, ctx, space, how, found, this=this)
            else:
                reason, blocked, *either = detail
                for var in either[0] if either else ():
                    self.maybe_capture(var, ctx)
                self.use(name, place, ctx, space, how, None, reason=reason, blocked=blocked, lexical=found)
        return parts[-1]

    def method_use(self, name, place, ctx, access):
        self.use(name, place, ctx, J.SP_METHOD, access, None, reason=J.REASON_METHOD, role="callee")

    def type_name(self, name, places, ctx):
        if name not in _NOT_TYPES:
            self.path_uses(name.split("."), places, ctx, "type", J.A_TYPE)

    def type_items(self, holder, field, ctx):
        """Work for a field that holds a type or a list of types, each a string or a node."""
        value = holder.get(field)
        if value is None or value.__class__ is str and value in _NOT_TYPES:
            return []
        places = holder.get("ranges", {}).get(field)
        if value.__class__ is not list:
            value, places = [value], [places]
        out = []
        for index, item in enumerate(value):
            if item.__class__ is str:
                out.append((_Builder.on_type_string, (item, places[index]), ctx))
            else:
                out.append(self.visit(item, ctx))
        return out

    def on_type_string(self, item, ctx):
        self.type_name(item[0], item[1], ctx)

    def on_type(self, node, ctx):
        """A Type node: its name, and behind each part the annotations and type arguments."""
        name = node["name"]
        if name in _NOT_TYPES:
            self.push(*self.noted(node.get("annotations", ()), ctx), *self.extras(node, ctx))
            return
        self.typed(node, ctx, self.resolve(name.split("."), ctx.scope, "type"))

    def typed(self, node, ctx, parts):
        names, places = node["name"].split("."), node["ranges"]["name"]
        # the uses are made at once, the rest is work; the numbering stays in the order of the walk
        self.path_uses(names, places, ctx, "type", J.A_TYPE, parts)
        self.on_noted(node, ctx)

    def on_noted(self, node, ctx):
        """A node with annotations on a type and other children."""
        self.push(*((_Builder.on_type_annotation, child, ctx) if child["type"] in _ANNOTATIONS else self.visit(child, ctx)
                    for child in children(node)))

    def extras(self, node, ctx):
        return [note for some in node.get("dimensionAnnotations", ()) for note in self.noted(some, ctx)]

    # -- the walk --------------------------------------------------------------------------------
    def build(self):
        tree = self.tree
        unit = J.U_MODULE if tree["module"] else J.U_ORDINARY
        if self.path.rsplit("/", 1)[-1] == "package-info.java":
            unit = J.U_PACKAGE
        node = self.add(M.FILE, f"{self.path}::@file", (0, self.map.length16), path=self.file, package=self.package,
                        unit_kind=unit)
        self.nodes[node]["text"] = self.path
        scope = _Scope("file", None)
        ctx = _Ctx(scope, node, _Owner(node, "<file>", ""), None, None)
        tops = []
        for ast in tree["declarations"]:
            if ast["type"] in _CATEGORY:
                cls, made = self.make_type(ast, None, scope, J.N_TOP)
                scope.types.setdefault(cls.name, cls)
                self.names.enter(made, cls)
                tops.append((_Builder.on_type_body, cls, ctx))
        if self.from_object:
            self.names.facts()                  # they are needed to know such a supertype, and come before all other questions
            for cls in self.types.values():
                cls.supers = None
                cls.inherited.clear()
        items = []
        if tree["package"]:
            items.append((_Builder.on_package, tree["package"], ctx))
        items += [(_Builder.on_import, item, ctx) for item in tree["imports"]]
        if tree["module"]:
            items.append((_Builder.on_module, tree["module"], ctx))
        self.push(*items, *tops)
        stack = self.stack
        while stack:
            handler, item, ctx = stack.pop()
            handler(self, item, ctx)
        self.finish()
        return self.graph()

    def on_generic(self, node, ctx):
        self.push(*(self.visit(child, ctx) for child in children(node)))

    def on_leaf(self, node, ctx):
        pass

    # -- the head of a file ------------------------------------------------------------------------
    def package_uses(self, name, places, ctx):
        names = name.split(".")
        for index, (part, place) in enumerate(zip(names, places)):
            self.use(part, place, ctx, J.SP_PACKAGE, J.A_READ, None, fqn=".".join(names[:index + 1]))

    def module_use(self, name, places, ctx):
        self.use(name, [places[0][0], places[-1][1]], ctx, J.SP_MODULE, J.A_READ, None, fqn=name)

    def on_package(self, node, ctx):
        self.push(*self.visits(node["annotations"], ctx),
                  (_Builder.on_package_name, (node["name"], node["ranges"]["name"]), ctx))

    def on_package_name(self, item, ctx):
        self.package_uses(*item, ctx)

    def on_import(self, node, ctx):
        names = node["name"].split(".")
        last = len(names) - 1
        type_at = last - 1 if node["static"] and not node["onDemand"] else last
        for index, (name, place) in enumerate(zip(names, node["ranges"]["name"])):
            is_type = index == type_at and (node["static"] or not node["onDemand"])
            self.use(name, place, ctx, J.SP_TYPE if is_type else J.SP_AMBIGUOUS, J.A_IMPORT, None, reason=J.REASON_IMPORT)

    def on_module(self, node, ctx):
        index = self.add(M.TYPE, self.named(node["name"]), node["range"], name=node["name"], qualname=node["name"],
                         category=J.C_MODULE, name_range=node["nameRange"], open=node["open"])
        self.child(ctx.parent, index, "decl")
        ctx = ctx.but(parent=index, owner=_Owner(index, self.tail(index), node["name"]))
        self.push(*self.visits(node["annotations"], ctx), (_Builder.on_directives, node, ctx))

    def on_directives(self, node, ctx):
        self.module_use(node["name"], node["ranges"]["name"], ctx)
        for item in node["directives"]:
            kind, places = item["type"], item["ranges"]
            if kind == "Requires":
                self.module_use(item["name"], places["name"], ctx)
            elif kind in ("Exports", "Opens"):
                self.package_uses(item["name"], places["name"], ctx)
                for name, place in zip(item["targets"], places.get("targets", ())):
                    self.module_use(name, place, ctx)
            else:
                self.type_name(item["name"], places["name"], ctx)
                for name, place in zip(item.get("implementations", ()), places.get("implementations", ())):
                    self.type_name(name, place, ctx)

    # -- types -----------------------------------------------------------------------------------
    def on_type_declaration(self, node, ctx):
        cls = self.types.get(id(node))
        if cls is None:
            cls = self.local_type(node, ctx)
        self.on_type_body(cls, ctx)

    def local_type(self, node, ctx):
        cls, made = self.make_type(node, ctx.cls, ctx.scope, J.N_LOCAL)
        scope = ctx.scope
        while scope.kind == "flow":
            scope = scope.parent
        scope.types[cls.name] = cls
        self.settle(made)
        return cls

    def modifiers(self, node):
        return [m for m in node.get("modifiers", ()) if m.__class__ is str]

    def on_type_body(self, cls, ctx):
        """The Type node, the header and the members."""
        ast, name = cls.ast, cls.name
        anonymous = cls.nesting == J.N_ANONYMOUS
        outer = ctx.owner.qualname
        attrs = {}
        if cls.nesting == J.N_TOP:
            qualname = name
        elif anonymous and ast["type"] == "EnumConstant":
            qualname = f"{cls.outer.owner.qualname}.{ast['name']}.<body>"
        elif anonymous:
            qualname = f"{outer}.<anonymous {name}>"
        else:
            qualname = f"{outer}.{name}"
        if cls.nesting in (J.N_TOP, J.N_MEMBER):
            around = self.nodes[cls.outer.node] if cls.outer else None
            if around is None:
                attrs["binary_name"] = f"{self.package}.{name}" if self.package else name
            elif "binary_name" in around:
                attrs["binary_name"] = f"{around['binary_name']}${name}"
            if "binary_name" in attrs:
                attrs["fqn"] = f"{self.package}.{qualname}" if self.package else qualname
        if not anonymous:
            attrs["name_range"] = ast["nameRange"]
        span = ast["ranges"]["members" if ast["type"] == "NewClass" else "body"] if anonymous else ast["range"]
        cls.node = node = self.add(M.TYPE, self.named(qualname), span, name=name, qualname=qualname, category=cls.category,
                                   nesting=cls.nesting, modifiers=[] if anonymous else self.modifiers(ast), **attrs)
        self.child(ctx.parent, node, "decl")
        cls.owner = _Owner(node, self.tail(node), qualname)
        head = ctx.but(scope=cls.header, parent=node, owner=cls.owner, cls=cls, labels=None, entry=None,
                       near=None, argument=None, constant=None)
        body = head.but(scope=cls.scope)
        items = []
        if not anonymous:
            items += self.visits(ast["modifiers"], head)
            items += [(_Builder.on_type_parameter, p, head) for p in cls.params.values()]
            for part in ast.get("components", ()):
                items.append((_Builder.on_component, part, body))
            for field in ("extends", "implements", "permits"):
                items += self.type_items(ast, field, head)
        spans = {True: [], False: []}
        constants = ast.get("constants", ())
        for constant in constants:
            spans[True].append(constant["range"])
        for member in cls.members:
            if member["type"] == "FieldDeclaration":
                for variable in member["variables"]:
                    if variable["initializer"] is not None:
                        spans[self.declared[id(variable)].static].append(variable["range"])
            elif member["type"] == "Initializer":
                spans[member["static"]].append(member["range"])
        for static, found in spans.items():
            if found:
                kind = J.F_STATIC if static else J.F_INSTANCE
                cls.inits[static] = self.function(body, kind, f"<{kind}>", f"{qualname}.<{kind}>",
                                                  [found[0][0], found[-1][1]], is_static=static)
        items += [(_Builder.on_enum_constant, constant, body) for constant in constants]
        items += self.visits(cls.members, body)
        self.push(*items)

    def on_type_parameter(self, param, ctx):
        ast = param.ast
        qualname = f"{ctx.owner.qualname}.<{param.name}>"
        param.node = self.add(M.TYPE, self.named(qualname), ast["range"], name=param.name, qualname=qualname,
                              category=J.C_TYPE_PARAM, name_range=ast["nameRange"],
                              bounds=[spell(bound) for bound in ast["bounds"]])
        self.child(ctx.parent, param.node, "param")
        ctx = ctx.but(parent=param.node)
        self.push(*self.visits(ast.get("annotations", ()), ctx), *self.type_items(ast, "bounds", ctx))

    def on_component(self, part, ctx):
        self.push(*self.visits(part["modifiers"], ctx), self.visit(part["parameterType"], ctx),
                  *self.visits(part.get("varargAnnotations", ()), ctx), (_Builder.on_component_name, part, ctx))

    def on_component_name(self, part, ctx):
        var = _Var(part["name"], J.D_COMPONENT, part, part["parameterType"], int(part["variadic"]), final=True)
        self.declare(var, part, ctx)
        field = self.declared[id(part)]
        self.declare(field, part, ctx, implicit=True)
        self.nodes[field.node]["component"] = var

    def function(self, ctx, kind, name, qualname, span, *, name_range=None, **attrs):
        if name_range is not None:
            attrs["name_range"] = name_range
        node = self.add(M.FUNC, self.named(qualname), span, name=name, qualname=qualname, func_kind=kind, **attrs)
        self.child(ctx.parent, node, "body")
        return _Owner(node, self.tail(node), qualname)

    def code(self, node, ctx):
        """Work for an expression or a block that belongs to the Func of the context; kept for ``finish``."""
        self.bodies.setdefault(id(ctx.owner), []).append(node)
        return self.visit(node, ctx)

    # -- variables -------------------------------------------------------------------------------
    def declare(self, var, node, ctx, *, init=False, **attrs):
        """The Var node, in the scope of the nearest node of the context."""
        written = var.written
        if written is not None:
            attrs["declared_type"] = written if written.__class__ is str and not var.dims else spell(written, var.dims)
        if var.kind in (J.D_STATIC, J.D_ENUM):
            attrs["is_static"] = True
        var.node = self.add(M.VAR, self.named(f"{self.tail(ctx.parent)}:{var.name}"), node["range"], name=var.name,
                            role=J.ROLE_OF.get(var.kind, J.R_LOCAL), decl_kind=var.kind, name_range=node["nameRange"],
                            scope=self.ids[ctx.parent], is_final=var.final, **attrs)
        self.child(ctx.parent, var.node, "param" if var.kind in (J.D_PARAM, J.D_LAMBDA) else "decl")
        self.ref(ctx.parent, var, J.A_BIND, init=init, range=list(node["nameRange"]))
        if var.owner is not None:
            self.locals.append(var)

    def local(self, name, kind, ast, written, dims, ctx, **more):
        """A local variable or parameter, entered in the scope that holds the variables here.  The group of a ``switch``
        has its variables too: only those are seen first in the header of a class of the group (``find_field``)."""
        var = _Var(name, kind, ast, written, dims, owner=ctx.owner, scope=ctx.scope, **more)
        self.declared[id(ast)] = var
        if var.final and var.init is not None:
            self.is_text(var)                   # before the types that are declared behind it
        scope = ctx.scope
        while scope.kind in ("flow", "group"):
            if scope.kind == "group":
                scope.vars[name] = var
            scope = scope.parent
        scope.vars[name] = var
        return var

    def on_enum_constant(self, node, ctx):
        var = self.declared[id(node)]
        init = ctx.cls.inits[True]
        inner = ctx.but(parent=init.node, owner=init, scope=ctx.cls.places[True], entry=ctx.cls.scope)
        items = [*self.visits(node["annotations"], ctx), (_Builder.on_field_name, node, ctx),
                 *(self.code(argument, inner) for argument in node["arguments"] or ())]
        if node["body"] is not None:
            items.append((_Builder.on_enum_body, node, inner))
        self.push(*items)

    def on_enum_body(self, node, ctx):
        cls = self.make_body(node["name"], J.C_CLASS, node, node["body"], ctx.cls, ctx.scope, [ctx.cls])
        self.on_type_body(cls, ctx)

    def on_field(self, node, ctx):
        ctx = ctx.but(scope=ctx.cls.places[self.declared[id(node["variables"][0])].static])
        items = [*self.visits(node["modifiers"], ctx), self.visit(node["fieldType"], ctx)]
        for variable in node["variables"]:
            items += [(_Builder.on_field_name, variable, ctx), *self.extras(variable, ctx)]
            if variable["initializer"] is not None:
                init = ctx.cls.inits[self.declared[id(variable)].static]
                items.append(self.code(variable["initializer"],
                                       ctx.but(parent=init.node, owner=init, entry=ctx.cls.scope)))
        self.push(*items)

    def on_field_name(self, node, ctx):
        var = self.declared[id(node)]
        self.declare(var, node, ctx, init=node.get("initializer") is not None or var.kind == J.D_ENUM)

    def on_initializer(self, node, ctx):
        init = ctx.cls.inits[node["static"]]
        scope = _Scope("func", ctx.scope, static=node["static"])
        self.push(self.code(node["body"], ctx.but(parent=init.node, owner=init, scope=scope, entry=scope)))

    def on_local_variables(self, node, ctx, kind=J.D_LOCAL):
        """The annotations and the type belong to the first variable: javac looks at them when that one is in scope."""
        var = self.declarator(node, node["variables"][0], kind, ctx)
        if _names(var.written) == "var" and ctx.entry is not None and ctx.entry.kind == "class" \
                and ctx.owner in ctx.cls.inits.values():
            # in the initializer of a field it has no type before its own initializer has been looked at, and javac does
            # not say so; in a method, an initializer block or a lambda it rejects every use there
            var.untyped = self.untyped.met = True
        head = self.declaring(ctx)
        items = [*self.visits(node["modifiers"], head), self.visit(node["variableType"], head)]
        for variable in node["variables"]:
            items += [(_Builder.on_declarator, (node, variable, kind), ctx), *self.extras(variable, head)]
            if variable["initializer"] is not None:
                items.append(self.visit(variable["initializer"], ctx))
                if _names(node["variableType"]) == "var":
                    items.append((_Builder.on_inferred, (var, variable["initializer"]), ctx))
        self.push(*items)

    def on_for_variables(self, node, ctx):
        self.on_local_variables(node, ctx, J.D_FOR)

    def on_resource_variable(self, node, ctx):
        self.on_local_variables(node, ctx, J.D_RESOURCE)

    def declarator(self, node, variable, kind, ctx):
        return self.local(variable["name"], kind, variable, node["variableType"], variable["dimensions"], ctx,
                          init=variable["initializer"], final=node["final"] or kind == J.D_RESOURCE)

    def on_declarator(self, item, ctx):
        node, variable, kind = item
        var = self.declared.get(id(variable)) or self.declarator(node, variable, kind, ctx)
        self.declare(var, variable, ctx, init=var.init is not None)

    def on_parameter(self, node, ctx, kind=J.D_PARAM, untyped=False):
        head = self.declaring(ctx)
        self.push(*self.visits(node["modifiers"], head), self.visit(node["parameterType"], head),
                  *self.noted(node.get("varargAnnotations", ()), head),
                  (_Builder.on_parameter_name, (node, kind, untyped), ctx), *self.extras(node, head))

    def on_parameter_name(self, item, ctx):
        node, kind, untyped = item
        var = self.local(node["name"], kind, node, node["parameterType"], node["dimensions"] + node["variadic"], ctx,
                         final=node["final"])
        if _names(var.written) == "var":
            var.untyped = untyped
        extra = {"is_varargs": True} if node["variadic"] else {}
        self.declare(var, node, ctx, init=True, **extra)

    def on_lambda_parameter(self, item, ctx):
        node, untyped = item
        if node["type"] == "Parameter":
            self.on_parameter(node, ctx, J.D_LAMBDA, untyped)
        else:
            var = self.local(node["name"], J.D_LAMBDA, node, None, 0, ctx)
            var.untyped = untyped
            self.declare(var, node, ctx, init=True)

    def on_for_each_variable(self, node, ctx):
        self.on_parameter(node["variable"], ctx, J.D_FOR_EACH)

    # -- members ---------------------------------------------------------------------------------
    def on_method(self, node, ctx):
        kind = {"MethodDeclaration": J.F_METHOD, "ConstructorDeclaration": J.F_CONSTRUCTOR,
                "CompactConstructorDeclaration": J.F_COMPACT, "AnnotationElement": J.F_ELEMENT}[node["type"]]
        cls = ctx.cls
        parameters = node.get("parameters", ())
        if kind == J.F_COMPACT:
            parameters = cls.ast["components"]
        types = ",".join(spell(p["parameterType"], p["dimensions"], arguments=False) + ("..." if p["variadic"] else "")
                         for p in parameters)
        name = node["name"] if kind in (J.F_METHOD, J.F_ELEMENT) else "<init>"
        modifiers = self.modifiers(node)
        attrs = {"signature": f"{name}({types})", "modifiers": modifiers, "is_static": "static" in modifiers,
                 "is_definition": node.get("body") is not None,
                 "is_varargs": bool(parameters) and parameters[-1]["variadic"],
                 "throws": [spell(t) for t in node.get("throws", ())]}
        result = node.get("returnType", node.get("elementType"))
        if result is not None:
            attrs["ret_type"] = spell(result, node.get("dimensions", 0))
        owner = self.function(ctx, kind, name, f"{ctx.owner.qualname}.{name}({types})", node["range"],
                              name_range=node["nameRange"], **attrs)
        head = ctx.but(parent=owner.node, owner=owner)
        scope = _Scope("func", ctx.scope, static="static" in modifiers)
        params = {p["name"]: _TypeParam(p, scope) for p in node.get("typeParameters", ())}
        scope.types = params
        inner = head.but(scope=scope)
        items = [*self.visits(node["modifiers"], inner),    # (an annotation sees what the head of the method sees)
                 *((_Builder.on_type_parameter, p, inner) for p in params.values()),
                 *self.visits(node.get("resultAnnotations", ()), inner),
                 *self.type_items(node, "returnType", inner), *self.type_items(node, "elementType", inner)]
        receiver = node.get("receiverParameter")
        if receiver is not None:
            items.append((_Builder.on_receiver, receiver, inner))
        if kind == J.F_COMPACT:
            items.append((_Builder.on_compact_parameters, parameters, inner))
        else:
            items += [(_Builder.on_parameter, p, inner) for p in parameters]
        items += self.extras(node, inner)
        items += self.type_items(node, "throws", inner)
        if node.get("default") is not None:
            items.append(self.visit(node["default"], head))
        if node.get("body") is not None:
            items.append(self.code(node["body"], inner.but(entry=scope)))
        self.push(*items)

    def on_compact_parameters(self, parameters, ctx):
        for part in parameters:                 # JLS §8.10.4: the parameters are those of the header
            var = self.local(part["name"], J.D_PARAM, {"type": "Parameter"}, part["parameterType"], int(part["variadic"]), ctx)
            extra = {"is_varargs": True} if part["variadic"] else {}
            self.declare(var, part, ctx, init=True, implicit=True, **extra)

    def on_receiver(self, node, ctx):
        self.push(*self.visits(node["annotations"], ctx), self.visit(node["receiverType"], ctx),
                  (_Builder.on_receiver_name, node, ctx))

    def on_receiver_name(self, node, ctx):
        if node["qualifier"] is not None:       # ``Outer this`` of an inner class's constructor
            self.enclosing_use(node["qualifier"], node["ranges"]["qualifier"], ctx)

    def on_lambda(self, node, ctx):
        owner = self.function(ctx, J.F_LAMBDA, "<lambda>", f"{ctx.owner.qualname}.<lambda>", node["range"],
                              is_definition=True)
        inner = ctx.but(parent=owner.node, owner=owner, scope=_Scope("func", ctx.scope), labels=None, near=None)
        untyped = self.untyped.parameter(node)
        inner.scope.dropped = id(node) in self.untyped.passed
        self.push(*((_Builder.on_lambda_parameter, (p, untyped), inner) for p in node["parameters"]),
                  self.code(node["body"], inner))

    # -- statements ------------------------------------------------------------------------------
    def on_block(self, node, ctx):
        self.on_statements((node["statements"], 0), self.block(node["range"], ctx, J.S_BLOCK))

    def on_statements(self, item, ctx):
        """The statements from an index on; behind one that can introduce pattern variables the scope changes."""
        statements, index = item
        if index:
            names, certain = self.reach.introduced(statements[index - 1])
            ctx = self.flow(ctx, names, certain)
        items = []
        while index < len(statements):
            statement = statements[index]
            index += 1
            items.append(self.visit(statement, ctx))
            if statement["type"] in _INTRODUCES and index < len(statements):
                items.append((_Builder.on_statements, (statements, index), ctx))
                break
        self.push(*items)

    def inside(self, ctx, names=()):
        """The context for a part of a statement or an expression that has a scope of its own for javac, whether it has
        pattern variables or not.  That is seen in the type of an anonymous class (``anonymous_type``)."""
        return self.flow(ctx if ctx.near is _EMPTY else ctx.but(near=_EMPTY), names)

    def flow(self, ctx, names, certain=True):
        """The context with the pattern variables ``names`` (Parameter nodes) in scope."""
        if not names:
            return ctx
        scope = _Scope("flow", ctx.scope, certain=certain)
        for node in names:
            scope.vars[node["name"]] = self.pattern_variable(node, ctx)
        return ctx.but(scope=scope)

    def pattern_variable(self, node, ctx):
        var = self.declared.get(id(node))
        if var is None:
            var = self.declared[id(node)] = _Var(node["name"], J.D_PATTERN, node, node["parameterType"],
                                                 node["dimensions"], final=node["final"], owner=ctx.owner, scope=ctx.scope)
        return var

    def on_type_pattern(self, node, ctx):
        node = node["variable"]
        head = ctx if ctx.entry is None else ctx.but(entry=None)        # looked at where the pattern stands
        self.push(*self.visits(node["modifiers"], head), self.visit(node["parameterType"], head),
                  (_Builder.on_pattern_name, node, ctx), *self.extras(node, head))

    def on_pattern_name(self, node, ctx):
        self.declare(self.pattern_variable(node, ctx), node, ctx, init=True)

    def on_if(self, node, ctx):
        when_true, when_false = self.reach.bindings(node["condition"])
        items = [self.visit(node["condition"], ctx), self.visit(node["then"], self.inside(ctx, when_true))]
        if node["else"] is not None:
            items.append(self.visit(node["else"], self.inside(ctx, when_false)))
        self.push(*items)

    def on_while(self, node, ctx):
        inner = self.inside(ctx, self.reach.bindings(node["condition"])[0])
        self.push(self.visit(node["condition"], ctx), self.visit(node["body"], inner))

    def on_for(self, node, ctx):
        ctx = self.block(node["range"], ctx, J.S_FOR)
        init, condition = node["init"], node["condition"]
        items = [(_Builder.on_for_variables, init, ctx)] if init.__class__ is dict else self.visits(init, ctx)
        inner = self.inside(ctx)
        if condition is not None:
            items.append(self.visit(condition, ctx))
            inner = self.flow(inner, self.reach.bindings(condition)[0])
        self.push(*items, *self.visits(node["update"], inner), self.visit(node["body"], inner))

    def on_for_each(self, node, ctx):
        inner = self.block(node["range"], ctx, J.S_FOR)
        items = [(_Builder.on_for_each_variable, node, inner),
                 self.visit(node["iterable"], self.inside(inner.but(scope=ctx.scope)))]
        if _names(node["variable"]["parameterType"]) == "var":
            items.append((_Builder.on_for_each_type, node, inner))
        self.push(*items, self.visit(node["body"], inner))

    def on_for_each_type(self, node, ctx):
        self.on_inferred((self.declared[id(node["variable"])], node["iterable"]), ctx)

    def on_labeled(self, node, ctx):
        label = self.add(M.LABEL, self.numbered(ctx), node["range"], name=node["label"], name_range=node["nameRange"])
        self.child(ctx.parent, label, J.R_LABEL)
        self.push(self.visit(node["body"], ctx.but(labels=(node["label"], label, ctx.labels))))

    def on_jump(self, node, ctx):
        if node["label"] is None:
            return
        labels = ctx.labels
        while labels is not None and labels[0] != node["label"]:
            labels = labels[2]
        # without the label javac rejects the program, but only after parsing it
        target = {"reason": J.REASON_LABEL} if labels is None else {"binds_to": self.ids[labels[1]]}
        jump = self.add(M.JUMP, self.numbered(ctx), node["range"], type="break" if node["type"][0] == "B" else "continue",
                        label=node["label"], **target)
        self.child(ctx.parent, jump, "body")

    def on_try(self, node, ctx):
        items = []
        if node["resources"]:
            inner = self.block([node["resources"][0]["range"][0], node["body"]["range"][1]], ctx, J.S_RESOURCES)
            for resource in node["resources"]:
                if resource["type"] == "LocalVariableDeclaration":
                    items.append((_Builder.on_resource_variable, resource, inner))
                else:
                    items.append(self.visit(resource, inner))
            items.append(self.visit(node["body"], inner))
        else:
            items.append(self.visit(node["body"], ctx))
        items += self.visits(node["catches"], ctx)
        if node["finally"] is not None:
            items.append(self.visit(node["finally"], ctx))
        self.push(*items)

    def on_catch(self, node, ctx):
        ctx = self.block(node["range"], ctx, J.S_CATCH)
        param = node["parameter"]
        head = self.declaring(ctx)
        self.push(*self.visits(param["modifiers"], head), *self.type_items(param, "types", head),
                  (_Builder.on_catch_name, param, ctx), *self.extras(param, head), self.visit(node["body"], ctx))

    def on_catch_name(self, node, ctx):
        types = node["types"]
        final = "final" in node["modifiers"] or len(types) > 1      # JLS §14.20
        var = self.local(node["name"], J.D_CATCH, node, "|".join(map(spell, types)), 0, ctx, final=final)
        self.declare(var, node, ctx, init=True)

    # -- switch ----------------------------------------------------------------------------------
    def on_switch(self, node, ctx):
        self.push(self.visit(node["selector"], ctx), (_Builder.on_switch_body, node, ctx))

    def on_switch_body(self, node, ctx):
        ctx = self.block(node["body"]["range"], ctx, J.S_SWITCH)
        kind = self.selector(node, ctx)
        items = []
        for entry in node["body"]["entries"]:
            items.append((_Builder.on_entry, (entry, kind), ctx))
        self.push(*items)

    def on_entry(self, item, ctx):
        """The labels of an entry, then its statements in the scope of what the labels introduce."""
        entry, kind = item
        items, inner = [], ctx
        for label in case_labels(entry):
            if label["type"] == "CaseConstants":
                for value in label["values"]:
                    if value["type"] == "NameExpression" and "." not in value["name"]:
                        items.append((_Builder.on_case_name, (value, kind), ctx))
                    else:
                        items.append(self.visit(value, ctx))
            elif label["type"] == "CasePattern":
                items.append(self.visit(label["pattern"], ctx))
                inner = self.inside(inner, pattern_variables(label["pattern"]))
                if label["guard"] is not None:
                    items.append(self.visit(label["guard"], inner))
                    inner = self.flow(inner, self.reach.bindings(label["guard"])[0])
        if entry["type"] == "SwitchGroup":
            items.append((_Builder.on_statements, (entry["statements"], 0),
                          inner.but(scope=_Scope("group", inner.scope), near=None)))
        else:
            items.append(self.visit(entry["body"], inner))
        self.push(*items)

    def selector(self, node, ctx):
        """What a simple name in a ``case`` can be (JLS §14.11.1): the constant of an enum (its _Type), a constant
        variable (False), or not known without the type of the selector (None)."""
        for entry in node["body"]["entries"]:
            for label in case_labels(entry):
                for value in label.get("values", ()):
                    while value["type"] == "ParenthesizedExpression":
                        value = value["expression"]
                    if value["type"] in ("UnaryExpression", "BinaryExpression", "CastExpression") \
                            or value["type"] == "Literal" and value["raw"] != "null":
                        return False
        return self.enum_type(node["selector"], ctx)

    def enum_type(self, node, ctx):
        """The type of an expression as far as names and written types tell it: a _Type that is an enum, False for
        something that is no enum, None when it is not known."""
        dims = 0
        while node["type"] in ("ParenthesizedExpression", "ArrayAccess"):
            dims += node["type"] == "ArrayAccess"
            node = node["array"] if node["type"] == "ArrayAccess" else node["expression"]
        kind = node["type"]
        if kind in ("Literal", "UnaryExpression", "BinaryExpression"):
            return False
        if kind == "ThisExpression" and "qualifier" not in node and not dims:
            return self.as_enum(ctx.cls)
        if kind == "CastExpression":
            written, scope = node["target"], ctx.scope
        elif kind in ("NameExpression", "MemberAccess"):
            var = self.targets.get(id(node))
            if var.__class__ is not _Var or var.written is None:
                return None
            if var.kind == J.D_ENUM:
                return None
            written, dims, scope = var.written, dims - var.dims, var.scope
            if var.owner is None and scope is None:
                return None
        else:
            return None
        if written.__class__ is dict:
            dims -= written.get("dimensions", 0)
        if dims:
            return None
        name = _names(written)
        if name in K.PRIMITIVE:
            return False
        if name == "var" or scope is None or not self.lasting(scope):
            return None
        return self.as_enum(self.type_of({**written, "dimensions": 0} if written.__class__ is dict else written, scope))

    @staticmethod
    def lasting(scope):
        """Does a type name mean the same in the scope now as at an earlier declaration?  Not when a local class can
        have been declared since."""
        while scope is not None:
            if scope.kind in ("block", "group") and scope.types:
                return False
            scope = scope.parent
        return True

    @staticmethod
    def as_enum(cls):
        if cls is None:
            return None
        if cls.nesting == J.N_ANONYMOUS:
            return None
        return cls if cls.category == J.C_ENUM else False

    def on_case_name(self, item, ctx):
        node, kind = item
        name, place = node["name"], node["ranges"]["name"][0]
        constant = kind.fields.get(name) if kind.__class__ is _Type else None
        if constant is not None and constant.kind == J.D_ENUM:
            self.targets[id(node)] = constant
            self.use(name, place, ctx, J.SP_VALUE, J.A_READ, constant)
        elif kind is None:
            self.targets[id(node)] = K.UNKNOWN
            self.maybe_capture(self.find(name, ctx.scope, "fields")[1], ctx)
            self.use(name, place, ctx, J.SP_VALUE, J.A_READ, None, reason=J.REASON_CASE)
        else:
            self.on_name(node, ctx)

    # -- expressions -----------------------------------------------------------------------------
    def on_name(self, node, ctx, access=J.A_READ):
        names = node["name"].split(".")
        parts = self.resolve(names, ctx.scope, "value")
        if ctx.constant is not None:
            parts = self.certain(names, parts, ctx)
            ctx.constant.name = node
        self.note_head(node, parts)
        self.path_uses(names, node["ranges"]["name"], ctx, "value", access, parts)
        target = self.targets[id(node)] = self.constant_target(parts)
        if access != J.A_READ and target.__class__ is _Var and target.owner is not None:
            target.writes.append(node)
        elif access != J.A_READ and parts[-1][1] is _UNCERTAIN:
            parts[-1][2].maybe_written = True

    def on_head(self, node, ctx):
        """What stands before ``.m()`` or ``::``: a variable or a type."""
        self.on_call_head((node, node["name"].split("."), node["ranges"]["name"]), ctx)

    def on_receiver_expression(self, node, ctx):
        if node["type"] == "NameExpression":
            self.on_head(node, ctx)
        else:
            handler, node, ctx = self.visit(node, ctx)
            handler(self, node, ctx)

    def on_member(self, node, ctx, access=J.A_READ):
        self.push((_Builder.on_receiver_expression, node["receiver"], ctx), (_Builder.on_member_name, (node, access), ctx))

    def on_member_name(self, item, ctx):
        node, access = item
        receiver, name = node["receiver"], node["name"]
        state, found, opened = _NOWHERE, None, ()
        if receiver["type"] in ("ThisExpression", "SuperExpression") and ctx.cls is not None:
            cls = self.instance(receiver, ctx)
            if cls is None:
                pass
            elif receiver["type"] == "ThisExpression":
                state, found, opened = self.member(cls, name, "fields")
            else:
                state, found, opened = self.super_field(cls, name)
        reason = J.REASON_INHERITED if state is _BLOCKED else J.REASON_MEMBER
        self.targets[id(node)] = found
        self.use(name, node["ranges"]["name"][0], ctx, J.SP_VALUE, access, found, reason=reason, blocked=opened,
                 role="member")

    def super_field(self, cls, name):
        """``super.x``: the field of the superclass (JLS §15.11.2)."""
        if cls.category != J.C_CLASS or not cls.parents:
            return _NOWHERE, None, ()
        if cls.nesting != J.N_ANONYMOUS and not cls.ast.get("extends"):
            return _NOWHERE, None, ()
        parent = self.supers(cls)[0]
        if parent is None:
            return _BLOCKED, None, (cls,)
        return self.member(parent, name, "fields")

    def on_call(self, node, ctx):
        self.typed_at(node, ctx)
        names, places = node["name"].split("."), node["ranges"]["name"]
        items = []
        if node["receiver"] is not None:
            items.append((_Builder.on_receiver_expression, node["receiver"], ctx))
        elif len(names) > 1:
            items.append((_Builder.on_call_head, (node, names[:-1], places[:-1]), ctx))
        items += self.visits(node.get("typeArguments", ()), ctx)
        items.append((_Builder.on_method_name, (names[-1], places[-1], J.A_CALL), ctx))
        self.push(*items, *self.arguments(node, ctx))

    def arguments(self, node, ctx):
        """The arguments of a call.  Those whose type depends on the method javac looks at later, in a copy of the scopes
        around that is one single scope (``DeferredAttr``)."""
        self.untyped.enter_call(node, ctx.scope)
        written = node.get("typeArguments") or node.get("constructorTypeArguments")     # nothing depends on them then
        return [self.visit(item, ctx.but(near=_ALL, argument=None if written else (item, ctx, node))
                           if item["type"] in _DEFERRED
                           or item["type"] == "MethodInvocation" and not item.get("typeArguments")
                           or item["type"] == "NewClass" and item.get("diamond") else ctx)
                for item in node["arguments"] or ()]

    def on_call_head(self, item, ctx):
        node, names, places = item
        parts = self.resolve(names, ctx.scope, "head")
        self.note_head(node, parts)
        self.path_uses(names, places, ctx, "head", parts=parts)

    def on_method_name(self, item, ctx):
        self.method_use(item[0], item[1], ctx, item[2])

    def on_method_reference(self, node, ctx):
        self.push((_Builder.on_receiver_expression, node["qualifier"], ctx), *self.visits(node["typeArguments"], ctx),
                  (_Builder.on_method_name, (node["name"], node["ranges"]["name"][0], J.A_METHOD_REF), ctx))

    def on_constructor_call(self, node, ctx):
        items = [self.visit(node["qualifier"], ctx)] if node.get("qualifier") else []
        items += self.visits(node.get("typeArguments", ()), ctx)
        items.append((_Builder.on_method_name, (node["target"], node["ranges"]["target"][0], J.A_CALL), ctx))
        self.push(*items, *self.arguments(node, ctx))

    def on_new(self, node, ctx):
        self.typed_at(node, ctx)
        qualifier = node.get("qualifier")
        items = [self.visit(qualifier, ctx)] if qualifier is not None else []
        items += self.visits(node.get("constructorTypeArguments", ()), ctx)
        named = ctx if "members" not in node else self.anonymous_type(node, ctx)
        if qualifier is None:
            items += self.type_items(node, "name", named)
        else:
            items.append((_Builder.on_inner_name, node, named))
        items += self.arguments(node, ctx)
        if "members" in node:
            items.append((_Builder.on_anonymous, node, ctx))
        self.push(*items)

    def anonymous_type(self, node, ctx):
        """The context for the type of an anonymous class.  Its annotations are annotations on the class (or on its
        ``extends``): javac looks them up in the header of the class, and what they use is used from inside the class."""
        if node["name"].__class__ is str:
            return ctx                          # no annotations
        near, other = ctx.near, None
        if node.get("diamond") and near is not _ALL and ctx.argument is not None and self.gives(ctx.argument[0], node):
            # ``new C<>() { }`` is the value of an argument.  If the method that is chosen is generic (and the call has no
            # type arguments), javac looks at the class when it has inferred them, again in a copy of the scopes; else
            # where it stands.  That needs the choice, but for the constructor of a ``new D<>()``.
            generic = True if ctx.argument[2].get("diamond") else self.choice(*ctx.argument)
            if generic:
                near = _ALL
            elif generic is None:
                other = self.all_of(ctx.scope)
        header = _Scope("header", ctx.scope, around=ctx.cls, near=self.all_of(ctx.scope) if near is _ALL else near)
        if other is not None:
            header.other = _Scope("header", ctx.scope, around=ctx.cls, near=other)
        owner = _Owner(ctx.owner.node, ctx.owner.tail, ctx.owner.qualname)
        return ctx.but(entry=header, owner=owner)

    @staticmethod
    def all_of(scope):
        """The variables and types of all scopes inside of the innermost class body, as one block (``_Outermost``)."""
        out = _Scope("block", None)
        out.vars, out.types = _Outermost(scope, "vars"), _Outermost(scope, "types")
        return out

    def gives(self, expression, node):
        """Can the value of the expression be that of the node?"""
        known = self.given.get(id(expression))
        if known is None:
            known = self.given[id(expression)] = {id(item) for item, _, _ in self.values(expression, ())}
        return id(node) in known

    def values(self, expression, scope):
        """What the value of the expression can be, through ``( )`` and ``? :``, with the scope around it and the
        innermost one, which has only the pattern variables of a condition.  (javac 21 rejects a class with an
        annotation on its type behind ``switch`` or a lambda there.)  ``scope``: a _Ctx, or () when nobody asks."""
        pending = [(expression, scope, _EMPTY)]
        while pending:
            item, scope, near = pending.pop()
            if item["type"] == "ParenthesizedExpression":
                pending.append((item["expression"], scope, near))
            elif item["type"] == "ConditionalExpression":
                for part, names in zip(("then", "else"), self.reach.bindings(item["condition"]) if scope else ((), ())):
                    inner, near = scope, _EMPTY
                    if names:
                        inner, near = self.flow(scope, names), _Scope("block", None)
                        near.vars = inner.scope.vars
                    pending.append((item[part], inner, near))
            else:
                yield item, scope, near

    def choice(self, argument, ctx, call):
        """Is the method generic that gets the argument?  None when the file does not decide it.  Here only what the
        names in the annotations say: all of them have a meaning that javac accepts, with one and the same method.  Another
        call of the same method with arguments of the same types (``call_key``) chooses the same."""
        key = id(argument)
        if key not in self.choices:
            possible, elsewhere = {False: True, True: True}, {False: {}, True: {}}
            for item, inner, near in self.values(argument, ctx):
                if item["type"] == "NewClass" and item.get("diamond") and "members" in item and item["name"].__class__ is dict:
                    headers = {False: _Scope("header", inner.scope, around=ctx.cls, near=near),
                               True: _Scope("header", inner.scope, around=ctx.cls, near=self.all_of(inner.scope))}
                    written = list(self.annotation_parts(item["name"]))
                    for generic, header in headers.items():
                        possible[generic] = possible[generic] and self.accepted(
                            written, header, inner.scope, elsewhere[generic])
            same = self.call_key(call, ctx)
            if same is not None:
                known = self.learned.setdefault(same, {False: True, True: True})
                if self.looked_at(ctx.scope):
                    for generic in known:
                        known[generic] = known[generic] and possible[generic]
                possible = {generic: possible[generic] and known[generic] for generic in known}
            self.choices[key] = None if possible[True] == possible[False] else possible[True]
            self.undecided = self.undecided or self.choices[key] is None
            if same is not None:
                if self.choices[key] is None:
                    self.waiting.add(same)
                elif same in self.waiting:
                    self.again = True           # an earlier call is decided now
        return self.choices[key]

    @staticmethod
    def looked_at(scope):
        """javac can drop the body of a lambda that an argument without a type stands next to, without looking at it."""
        while scope is not None:
            if scope.dropped:
                return False
            scope = scope.parent
        return True

    def call_key(self, node, ctx):
        """What decides which method is chosen, when it is plain to see: the name and the arguments, all of them ``null``, other
        literals or ``new C<>()`` without arguments of its own, also behind ``( )`` and ``? :``.  None otherwise."""
        if ctx.cls is None:                     # an annotation outside of every class: javac rejects a call there
            return None
        if node.get("receiver") is not None or node.get("qualifier") is not None or node["type"] not in ("MethodInvocation", "NewClass"):
            return None
        if node["type"] == "NewClass":
            head = self.type_key(node["name"], ctx),
        elif "." not in node["name"]:
            head = ctx.cls.ast["range"][0], node["name"]
        elif self.find_field(node["name"].split(".", 1)[0], ctx.scope)[1] is None:
            head = self.type_key(node["name"].rpartition(".")[0], ctx), node["name"]
        else:
            return None
        out = [node["type"], head]
        for argument in node["arguments"] or ():
            shapes = set()
            for value, _, _ in self.values(argument, ()):
                if value["type"] == "Literal" and (value["raw"] == "null" or value is argument):
                    constant = K.literal(value)
                    shapes.add(constant and constant[0])
                elif value["type"] == "NewClass" and value.get("diamond") and not value["arguments"] and value.get("qualifier") is None:
                    shapes.add((self.type_key(value["name"], ctx), "members" in value))
                else:
                    return None
            if len(shapes) > 1:
                shapes.discard(None)            # (what takes the other value takes ``null``)
            out.append(frozenset(shapes))
        return tuple(out) if None not in head and not any(
            shape.__class__ is tuple and shape[0] is None for part in out[2:] for shape in part) else None

    def type_key(self, written, ctx):
        """The same for two types as written when they are the same type in every program; None: not known."""
        if written.__class__ is dict and any(part["arguments"] for part in written.get("segments", ())):
            return None
        name = _names(written)
        cls = self.type_of(name, ctx.scope)
        if cls is not None:
            return cls.ast["range"][0]
        state, found, _ = self.find_type(name.split(".", 1)[0], ctx.scope)
        if state is _BLOCKED:                   # the same in the same class
            return name, ctx.cls.ast["range"][0], found.ast["range"][0] if found is not None else None
        return name if state is _NOWHERE else None

    def accepted(self, written, header, around, elsewhere):
        """Can a program that javac accepts have the annotations (``annotation_parts``) with the header of the class?
        ``elsewhere``: (name of an annotation, element) -> the ``families`` of its values in the argument, when the
        annotation is from elsewhere."""
        means, unclaused = {}, self.unclaused(header)

        def mean(node):
            return means[id(node)]

        for item, clause, _ in written:
            if item["type"] in ("NameExpression", "ClassLiteral"):
                names, mode = item["name"].split("."), "value" if item["type"] == "NameExpression" else "type"
                scope = header if clause else unclaused
                means[id(item)] = meaning = self.meaning(names, self.resolve_in(names, scope, mode), scope, mode)
                if mode == "type" and meaning is None:
                    return False
        for item, _, inside in written:
            cls = None if inside or item["type"] not in _ANNOTATIONS else self.type_of(item["name"], around)
            if cls is not None and cls.category == J.C_ANNOTATION:
                self.on_types_only(cls)
        for item, clause, inside in written:
            if item["type"] in _ANNOTATIONS:
                scope = (header if clause else unclaused) if inside else around
                if not self.all_suit([(value, name, item, scope) for name, value in self.pairs(item)], mean, elsewhere):
                    return False
        return True

    @staticmethod
    def families(value, kinds):
        """What no single type of an element takes together: numbers, "boolean", "String", class literals, the annotations of one
        name and the constants of every enum."""
        for item, kind in zip(value["values"] if value["type"] == "ElementValueArrayInitializer" else [value], kinds):
            if kind.__class__ is set:
                while item["type"] == "ParenthesizedExpression":
                    item = item["expression"]
                yield "@" + item["name"].rsplit(".", 1)[-1]
            elif kind.__class__ is tuple and kind is not CLASS:
                yield "number" if kind[0][0] in K.NUMERIC else kind[0][0]
            elif kind.__class__ is list:
                names = {"number" if constant[0] in K.NUMERIC else constant[0] for constant, _ in kind}
                if len(names) == 1:
                    yield names.pop()
            elif kind is not None and kind is not K.UNKNOWN and kind is not _ERRONEOUS:
                yield kind

    @staticmethod
    def annotation_parts(written):
        """(node, is it looked up as in the header of a class: ``branch``, is it in an annotation) of the annotations of a
        type, and of the values that are names and the class literals in them."""
        pending = [(written, True, False)]
        while pending:
            item, clause, inside = pending.pop()
            kind = item["type"]
            if kind == "NameExpression":
                yield item, clause, inside
            elif kind == "ClassLiteral":
                if item["name"] not in _NOT_TYPES:
                    yield item, clause, inside
            else:
                if kind in _ANNOTATIONS:
                    yield item, clause, inside
                    inside = True
                for child in children(item):
                    pending.append((child, True if child["type"] in _ANNOTATIONS and kind == "Type" else clause and not (
                        kind == "BinaryExpression" and child is item["right"] or kind == "CastExpression" and child is item["operand"]
                        or kind == "ConditionalExpression" and child is not item["condition"]), inside))

    def inner_type(self, node, ctx):
        """``this.new C()``: (state, type, open types) of the member C; other receivers need the type of an expression."""
        if node["qualifier"]["type"] != "ThisExpression":
            return _NOWHERE, None, ()
        return self.member(self.instance(node["qualifier"], ctx), _names(node["name"]), "types")

    def on_inner_name(self, node, ctx):
        value = node["name"]
        state, found, opened = self.inner_type(node, ctx)
        reason = J.REASON_INHERITED if state is _BLOCKED else J.REASON_MEMBER
        part = (J.SP_TYPE, state, found, None if state is _FOUND else (reason, opened))
        if value.__class__ is str:
            self.path_uses([value], node["ranges"]["name"], ctx, "type", J.A_TYPE, [part])
        else:
            self.typed(value, ctx, [part])

    def on_anonymous(self, node, ctx):
        value = node["name"]
        if node.get("qualifier") is not None:
            parent = self.inner_type(node, ctx)[1]
        else:
            parent = self.type_of(value, ctx.scope)
        cls = self.make_body(_names(value).rsplit(".", 1)[-1], J.C_CLASS, node, node["members"], ctx.cls, ctx.scope,
                             [parent])
        self.on_type_body(cls, ctx)

    def on_new_array(self, node, ctx):
        self.typed_at(node, ctx)
        self.push(*self.type_items(node, "elementType", ctx), *self.visits(node["dimensions"], ctx),
                  *self.visits([node["initializer"]], ctx))

    def on_dimension(self, node, ctx):
        """``[n]``: javac passes over the size when it looks for the type annotations of a body or an initializer.  What
        a lambda in it declares is looked at where it stands."""
        size = ctx if ctx.entry is None else ctx.but(entry=None)
        self.push(*self.noted(node["annotations"], ctx), *self.visits([node["size"]], size))

    def on_class_literal(self, node, ctx):
        self.typed_at(node, ctx)
        self.type_name(node["name"], node["ranges"]["name"], ctx)

    def on_intersection(self, node, ctx):
        self.push(*self.type_items(node, "bounds", ctx))

    def enclosing(self, name, cls):
        """The type of the simple name around (or at) a type; two nested ones never have the same name (JLS §8.1)."""
        while cls is not None and (cls.name != name or cls.nesting == J.N_ANONYMOUS):
            cls = cls.outer
        return cls

    def instance(self, node, ctx):
        return self.qualified_instance(node, ctx)[0]

    def qualified_instance(self, node, ctx):
        """The class whose instance ``this`` / ``super`` is (JLS §15.8.4, §15.11.2, §15.12.1), and whether the
        qualifier names that class (not an interface of it).  None: the file does not decide it."""
        qualifier = node.get("qualifier")
        if qualifier is None:
            return ctx.cls, False
        names = qualifier.split(".")
        cls = self.enclosing(names[-1], ctx.cls)
        if node["type"] == "SuperExpression":
            # ``I.super``: a class around, or an interface that the innermost class has as a direct supertype.  What
            # counts is the type that the name means: both can have the same simple name.
            if cls is None or cls.category in (J.C_INTERFACE, J.C_ANNOTATION):
                return ctx.cls, False
            if self.names_interface(ctx.cls, names[-1]):
                _, state, found, _ = self.resolve(names, ctx.scope, "type")[-1]
                if state is not _FOUND:
                    return None, False
                if found is not cls:
                    return ctx.cls, False
        return cls or ctx.cls, cls is not None

    def names_interface(self, cls, name):
        """Is a direct supertype of the class written with this simple name, and can it be an interface?"""
        if cls.nesting == J.N_ANONYMOUS:
            parent = self.supers(cls)[0]
            return cls.name == name and cls.ast["type"] == "NewClass" and (parent is None or parent.category == J.C_INTERFACE)
        written = cls.ast.get("extends" if cls.category in (J.C_INTERFACE, J.C_ANNOTATION) else "implements", ())
        return any(_names(item).rsplit(".", 1)[-1] == name for item in written)

    def on_this(self, node, ctx):
        if self.untyped.met:
            self.typing.places[id(node)] = self.instance(node, ctx)
        self.receiver(node, ctx, J.OPE_THIS)

    def on_super(self, node, ctx):
        self.receiver(node, ctx, J.OPE_SUPER)

    def receiver(self, node, ctx, kind):
        cls, named = self.qualified_instance(node, ctx)
        meaning = {"binds_to_undecided": True} if cls is None else {"binds_to": cls}
        index = self.add(M.OPE, self.numbered(ctx), node["range"], type=kind, qualified="qualifier" in node, **meaning)
        self.child(ctx.parent, index, "operand")
        if "qualifier" in node:
            inner = ctx.but(parent=index)
            places = node["ranges"]["qualifier"]
            if named:
                self.enclosing_use(node["qualifier"], places, inner)
            else:
                self.type_name(node["qualifier"], places, inner)

    def enclosing_use(self, name, places, ctx):
        """The name of a type around: it is known whatever the types between inherit."""
        names = name.split(".")
        cls = self.enclosing(names[-1], ctx.cls)
        parts = self.resolve(names, ctx.scope, "type")
        if cls is not None:
            parts[-1] = J.SP_TYPE, _FOUND, cls, None
        self.path_uses(names, places, ctx, "type", J.A_TYPE, parts)

    def on_assignment(self, node, ctx):
        self.push(self.target(node["left"], ctx, J.A_WRITE if node["operator"] == "=" else J.A_READWRITE),
                  self.visit(node["right"], ctx))

    def target(self, node, ctx, access):
        while node["type"] == "ParenthesizedExpression":
            node = node["expression"]
        if node["type"] == "NameExpression":
            return (lambda self, n, c: self.on_name(n, c, access), node, ctx)
        if node["type"] == "MemberAccess":
            return (lambda self, n, c: self.on_member(n, c, access), node, ctx)
        return self.visit(node, ctx)

    def on_unary(self, node, ctx):
        if node["operator"] in ("++", "--"):
            self.push(self.target(node["operand"], ctx, J.A_READWRITE))
        else:
            self.push(self.visit(node["operand"], ctx))

    @staticmethod
    def branch(ctx):
        """The context for the branches of ``?:``, the right side of a binary operator and the operand of a cast in an
        annotation on a class: it is no longer the header for javac."""
        scope = ctx.scope
        if not scope.clause:
            return ctx
        inner = _Builder.unclaused(scope)
        if scope.other is not None:
            inner.other = _Builder.unclaused(scope.other)
        return ctx.but(scope=inner)

    @staticmethod
    def unclaused(header):
        out = _Scope("header", header.parent, around=header.around, near=header.near,
                     static=header.around is not None and header.around.static)
        out.types, out.clause = header.types, False
        return out

    def on_binary(self, node, ctx):
        right = self.inside(self.branch(ctx))
        if node["operator"] in ("&&", "||"):
            right = self.flow(right, self.reach.bindings(node["left"])[node["operator"] == "||"])
        self.push(self.visit(node["left"], ctx), self.visit(node["right"], right))

    def on_cast(self, node, ctx):
        self.typed_at(node, ctx)
        inner = self.branch(ctx)
        self.push(*(self.visit(child, inner if child is node["operand"] else ctx) for child in children(node)))

    def note_condition(self, node, ctx):
        if node["type"] == "NameExpression" and "." not in node["name"] and self.find_field(node["name"], ctx.scope)[0] is _NOWHERE:
            self.conditions.add(node["name"])

    def on_conditional(self, node, ctx):
        self.note_condition(node["condition"], ctx)
        when_true, when_false = self.reach.bindings(node["condition"])
        inner = self.inside(self.branch(ctx))
        self.push(self.visit(node["condition"], ctx), self.visit(node["then"], self.flow(inner, when_true)),
                  self.visit(node["else"], self.flow(inner, when_false)))

    def on_annotation(self, node, ctx):
        self.annotation(node, ctx, ctx)

    def annotation(self, node, named, ctx):
        self.type_name(node["name"], node["ranges"]["name"], named)
        if node["type"] == "SingleElementAnnotation":
            self.push(self.visit(node["value"], ctx.but(constant=_Value(node, named.scope))))
        items = []
        for pair in node.get("elements", ()):
            items += [(_Builder.on_method_name, (pair["name"], pair["nameRange"], J.A_ELEMENT), ctx),
                      self.visit(pair["value"], ctx.but(constant=_Value(node, named.scope)))]
        self.push(*items)

    handlers = {
        "Type": on_type, "IntersectionType": on_intersection, "MarkerAnnotation": on_annotation,
        "NormalAnnotation": on_annotation, "SingleElementAnnotation": on_annotation,
        "ClassDeclaration": on_type_declaration, "InterfaceDeclaration": on_type_declaration, "EnumDeclaration": on_type_declaration,
        "RecordDeclaration": on_type_declaration, "AnnotationInterfaceDeclaration": on_type_declaration,
        "FieldDeclaration": on_field, "MethodDeclaration": on_method,
        "ConstructorDeclaration": on_method, "CompactConstructorDeclaration": on_method, "AnnotationElement": on_method,
        "Initializer": on_initializer, "EmptyDeclaration": on_leaf, "EmptyStatement": on_leaf, "Literal": on_leaf,
        "Block": on_block, "LocalVariableDeclaration": on_local_variables, "IfStatement": on_if, "WhileStatement": on_while,
        "ForStatement": on_for, "EnhancedForStatement": on_for_each, "LabeledStatement": on_labeled,
        "BreakStatement": on_jump, "ContinueStatement": on_jump, "TryStatement": on_try, "CatchClause": on_catch,
        "SwitchStatement": on_switch, "SwitchExpression": on_switch, "ConstructorInvocation": on_constructor_call,
        "NameExpression": on_name, "MemberAccess": on_member, "MethodInvocation": on_call,
        "MethodReference": on_method_reference, "NewClass": on_new, "NewArray": on_new_array,
        "ClassLiteral": on_class_literal, "ThisExpression": on_this, "SuperExpression": on_super,
        "LambdaExpression": on_lambda, "AssignmentExpression": on_assignment, "UnaryExpression": on_unary,
        "BinaryExpression": on_binary, "CastExpression": on_cast,
        "ConditionalExpression": on_conditional, "TypePattern": on_type_pattern, "Wildcard": on_noted,
        "ArrayDimension": on_dimension,
    }
    handlers.update(dict.fromkeys(             # nodes that neither declare nor name anything: their children in order
        ("ArrayAccess", "ArrayInitializer", "AssertStatement", "DoWhileStatement",
         "ElementValueArrayInitializer", "ExpressionStatement", "InstanceOfExpression", "ParenthesizedExpression",
         "RecordPattern", "ReturnStatement", "SynchronizedStatement", "ThrowStatement", "YieldStatement"),
        on_generic))

    # -- after the walk --------------------------------------------------------------------------
    def finish(self):
        self.effectively_final()
        for var in self.declared.values():
            if var.node is None:
                continue
            data = self.nodes[var.node]
            value = self.constant(var)
            if value is K.UNKNOWN:
                data["constant_undecided"] = True
            elif value is not None:
                data["constant"] = K.attribute(value)
                data["constant_type"] = value[0]
        for var in self.locals:
            if var.maybe_captured and not var.captured:
                self.nodes[var.node]["captured_undecided"] = True
            else:
                self.nodes[var.node]["captured"] = var.captured

    def effectively_final(self):
        """JLS §4.12.4 for the variables without ``final``: never assigned again, or only where they are definitely
        unassigned.

        The specification says the latter only of variables without an initializer.  javac says it of every variable
        and counts the initializer as an assignment, which makes a difference in three places (spec §5.4): a variable
        initialized in one ``case`` and assigned in a later one, one that its own initializer assigns, and code no way
        leads to (``has_cut``), where every variable is definitely unassigned (§16)."""
        written = {}
        for var in self.locals:
            data = self.nodes[var.node]
            if var.final or not self.nodes[var.owner.node].get("is_definition", True):
                continue                        # (nothing asks it of a parameter without a body; javac does not say)
            data["effectively_final"] = not var.writes
            if var.writes:
                written.setdefault(id(var.owner), []).append(var)
        for owner, found in written.items():
            bodies = self.bodies[owner]
            if not any(var.kind in (J.D_LOCAL, J.D_FOR) and var.init is None or self.in_group(var.scope) for var in found) \
                    and not any(self.has_cut(body) for body in bodies):
                continue                        # every one is assigned from its declaration on
            targets, bits, first = {}, {}, 0
            for index, var in enumerate(found):
                bits[id(var.ast)] = 1 << index
                if var.kind in (J.D_PARAM, J.D_LAMBDA):
                    first |= 1 << index
                for node in var.writes:
                    targets[id(node)] = 1 << index
            again = uncertain = 0
            for body in bodies:
                twice, unsure = assigned_twice(self.reach, body, first, targets, bits, children)
                again |= twice
                if unsure:
                    uncertain |= twice
            for index, var in enumerate(found):
                data = self.nodes[var.node]
                if uncertain >> index & 1:
                    del data["effectively_final"]
                    data["effectively_final_undecided"] = True
                elif not again >> index & 1:
                    data["effectively_final"] = True
        for var in self.locals:
            data = self.nodes[var.node]
            if var.maybe_written and data.get("effectively_final"):
                del data["effectively_final"]
                data["effectively_final_undecided"] = True

    def has_cut(self, body):
        """Is there code that is allowed though no way leads to it: behind a condition that is constant, or the update
        of a ``for`` / the condition of a ``do`` whose body never gets to its end?"""
        pending = [body]
        while pending:
            node = pending.pop()
            kind = node["type"]
            if kind in _CLASSES or kind == "LambdaExpression":
                continue
            if kind == "SwitchExpression":      # as a condition: a way for true, a way for false
                return True
            if kind in _CONDITIONS and node["condition"] is not None:
                if self.reach.truth(node["condition"]) is not None:
                    return True
            elif kind == "BinaryExpression" and node["operator"] in ("&&", "||"):
                if self.reach.truth(node["left"]) is not None or self.reach.truth(node["right"]) is not None:
                    return True
            if kind in ("ForStatement", "DoWhileStatement") and self.reach.ends(node["body"])[0] is not True:
                return True
            pending.extend(children(node))
        return False

    @staticmethod
    def in_group(scope):
        while scope.kind == "flow":
            scope = scope.parent
        return scope.kind == "group"

    def graph(self):
        g = nx.MultiDiGraph()
        g.graph.update(language="java", schema=J.JAVA_GRAPH_SCHEMA_VERSION, file=self.file)
        ids = self.ids
        for data in self.nodes:
            for key in ("binds_to", "implicit_this", "lexical", "component"):
                value = data.get(key)
                if value is not None and value.__class__ is not str:
                    data[key] = ids[value.node]
            if "blocked_by" in data:
                data["blocked_by"] = [ids[cls.node] for cls in data["blocked_by"]]
        for index, data in enumerate(self.nodes):
            g.add_node(ids[index], **data)
        for u, v, attrs in self.edges:
            g.add_edge(ids[u], ids[v if v.__class__ is int else v.node], **attrs)
        return g


_EMPTY = _Scope("block", None)                     # a scope without declarations
_ALL = "all"                                       # a copy of all scopes inside of the class body (``all_of``)
_MEMBER = _Var("", J.D_FIELD, None, None, 0)       # stands for a variable that is not known


def build_java_graph(source, *, path="<input>", tree=None):
    """The property graph of one Java file (§5, §6): ``ast`` and ``ref`` layers.

    ``tree``: the AST with positions when the caller has parsed the file already.  A syntax error raises the parser's
    ValueError.
    """
    if tree is None:
        from ..languages.java.pipeline import JavaPipeline

        tree = JavaPipeline().parse(source)
    builder = None
    for _ in range(3):                          # (what is learned at a later place: ``_Builder.choice``)
        builder = _Builder(source, path, tree, builder)
        graph = builder.build()
        if not builder.again:
            break
    return graph
