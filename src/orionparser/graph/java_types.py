"""The type of an expression, as far as the file decides it (spec §6.2): what a ``switch`` expression without a type needs.

A type is a ``Type``, NULL, or None when it is not known.  The rules are those of ``Attr`` in javac 21: ``Operators`` for
the operators, ``Attr.condType`` for ``? :`` and ``switch`` (JLS §15.25, §15.28.1).  Whether a name is a type of the JDK is
asked of ``java_typenames``.  Methods are not chosen: a call has no known type.
"""
from __future__ import annotations

from collections import namedtuple

from . import java_constant as K
from .java_typenames import CLASS, LANG, OBJECT, STRING, dotted, jdk

# ``what``: a primitive type, a _Type or type variable of the file, ("jdk", name), ("outside", name) for one and the same
# type in the whole file, or an object of its own when nothing is known but that it is no primitive type; ``arguments``:
# () without, None when they are not known; ``value``: of a constant, K.UNKNOWN when it may be one
Type = namedtuple("Type", "what arguments dimensions value", defaults=((), 0, None))
NULL = "null"
_BOXES = {"byte": "Byte", "short": "Short", "char": "Character", "int": "Integer", "long": "Long", "float": "Float",
          "double": "Double", "boolean": "Boolean"}
_UNBOXED = {jdk(box): kind for kind, box in _BOXES.items()}
_ABOVE = {STRING: {jdk("CharSequence"), jdk("Comparable")}, jdk("Boolean"): {jdk("Comparable")},
          **{jdk(_BOXES[kind]): {jdk("Number"), jdk("Comparable")} for kind in K.NUMERIC}, jdk("Character"): {jdk("Comparable")}}
_KNOWN = {jdk(name) for name in ("String", "Class", "Object", "Number", "CharSequence", "Comparable")}
_LEAST = ("byte", "char", "short", "int", "long", "float", "double", "boolean")
_WIDER = {"byte": {"short", "int", "long", "float", "double"}, "char": {"int", "long", "float", "double"},
          "short": {"int", "long", "float", "double"}, "int": {"long", "float", "double"}, "long": {"float", "double"},
          "float": {"double"}, "double": set(), "boolean": set()}
_OF_OBJECT = frozenset(("getClass", "hashCode", "equals", "clone", "toString", "notify", "notifyAll", "wait", "finalize"))
_TESTS = frozenset(("==", "!=", "<", ">", "<=", ">=", "&&", "||"))


class Anonymous:
    """The type of an anonymous class: nothing else is a subtype of it."""
    __slots__ = ("base",)

    def __init__(self, base):
        self.base = base


class Bound:
    """The least upper bound of some types, which is a supertype of each of them."""
    __slots__ = ("parts",)

    def __init__(self, parts):
        self.parts = parts


def primitive(kind):
    return kind is not None and kind is not NULL and kind.what.__class__ is str and not kind.dimensions


def unboxed(kind):
    """The name of the primitive type that a type can be converted to, or None."""
    return None if kind is NULL or kind.dimensions else kind.what if kind.what.__class__ is str else _UNBOXED.get(kind.what)


def boxed(kind):
    return Type(jdk(_BOXES[kind.what])) if primitive(kind) else kind


class Types:
    """``target(node)``: the _Var that a walked NameExpression or MemberAccess names, or None; ``first(node)``: the one that a
    dotted name begins with; ``field(cls, name)``: a field of a type; ``constant(node)``: the value of an expression;
    ``supers(cls)``: the supertypes, None for one that is not known; ``values(switch)``: (value, is it a rule?) of its results."""

    def __init__(self, names, target, first, field, constant, supers, values):
        self.names = names
        self.target = target
        self.first = first
        self.field = field
        self.constant = constant
        self.supers = supers
        self.values = values
        self.places = {}                # id of a node with a type in it -> the scope there; of ``this`` -> the class
        self.inferred = {}              # _Var declared with ``var`` -> its type

    # -- written types ---------------------------------------------------------------------------
    def written(self, value, dimensions, scope):
        if value.__class__ is dict:
            if value.get("type") != "Type":
                return None
            dimensions += value.get("dimensions", 0)
        name = dotted(value)
        if name in K.PRIMITIVE:
            return Type(name, (), dimensions)
        if name in ("var", "void"):
            return None
        options = self.names.of(name, scope)
        what = next(iter(options)) if len(options) == 1 else None
        if what is None or what.__class__ is tuple and what[0] != "jdk":
            what = ("outside", name) if self.names.find(name.split(".", 1)[0], scope)[0] == "nowhere" else object()
        arguments = ()
        for segment in value.get("segments", ()) if value.__class__ is dict else ():
            for item in segment["arguments"] or ():
                kind = self.written(item, 0, scope) if item.__class__ is str or item.get("type") == "Type" else None
                if kind is None or arguments is None:
                    arguments = None            # (a wildcard is another type at each use)
                else:
                    arguments += (kind,)
        return Type(what, arguments, dimensions)

    def variable(self, var):
        if var.written is None or dotted(var.written) == "var":
            return self.inferred.get(var)
        kind = self.written(var.written, var.dims, var.scope)
        pending = [kind]
        while pending:
            item = pending.pop()
            if item is not None:
                if hasattr(item.what, "local") and item.what.local and item.what.ast["range"][0] > var.ast["range"][0]:
                    return None                 # a local type that is declared behind the variable
                pending += item.arguments or ()
        return kind

    # -- relations ---------------------------------------------------------------------------------
    def fits(self, kind, above):
        """Is a value of the one type certainly assignable to the other?  Both are no primitive types."""
        if kind is not NULL and kind.what.__class__ is Anonymous:
            kind = kind.what.base
        if kind is not NULL and kind.what.__class__ is Bound and not kind.dimensions:
            return kind is above or all(self.fits(part, above) for part in kind.what.parts)
        if above is not NULL and above.what.__class__ is Bound and not above.dimensions:
            return any(self.fits(kind, part) for part in above.what.parts)
        if kind is NULL or above == Type(OBJECT) or kind == above and None not in (kind.arguments, above.arguments):
            return True
        if above is NULL:
            return False
        if kind.what == above.what and kind.dimensions == above.dimensions and kind.arguments == ():
            return True                         # without type arguments (an unchecked conversion)
        if above.arguments != ():
            return not kind.dimensions and not above.dimensions and self.extends(kind, above)
        if above.dimensions:                    # (a primitive type as an element is a type of its own)
            return kind.dimensions >= above.dimensions and above.what not in K.PRIMITIVE and (
                kind.what not in K.PRIMITIVE or kind.dimensions > above.dimensions) and self.fits(
                kind._replace(dimensions=kind.dimensions - above.dimensions), above._replace(dimensions=0))
        if kind.dimensions:
            return False
        if kind.what == above.what or above.what in _ABOVE.get(kind.what, ()):
            return True
        pending, seen = [kind.what], set()
        while pending:
            current = pending.pop()
            if current is above.what:
                return True
            if hasattr(current, "members") and id(current) not in seen:
                seen.add(id(current))
                pending += self.supers(current)
        return False

    def extends(self, kind, above):
        """Is the type, with its type arguments, written behind a class of the file without type variables that it is or extends?"""
        pending, seen = [kind.what], set()
        while pending:
            cls = pending.pop()
            if not hasattr(cls, "members") or cls.params or cls in seen:
                continue
            seen.add(cls)
            for parent in cls.parents:
                found = self.written(parent, 0, cls.header) if parent.__class__ in (str, dict) else None
                if found is not None:
                    if found == above and None not in (found.arguments, above.arguments):
                        return True
                    pending.append(found.what)
        return False

    def top(self, kinds, count):
        """Is there one among the first ``count`` types that all of them are assignable to?  The first such type, True when it is
        not known, None when it is not certain.  (None in ``kinds``: any type but the one of ``null``.)"""
        different, candidates = {}, []          # equal types with known type arguments count once
        for index, kind in enumerate(kinds):
            kind = kind and boxed(kind)
            key = index if kind is None or kind is not NULL and kind.arguments is None else kind
            if key not in different:
                different[key] = kind
                if index < count:
                    candidates.append(key)
        for key in candidates:
            above, rest = different[key], [kind for other, kind in different.items() if other != key]
            if above is None:
                if all(kind is NULL for kind in rest):
                    return True
            elif above is not NULL and (above == Type(OBJECT) or all(kind is not None and self.fits(kind, above) for kind in rest)):
                return above
        return None

    def common(self, kinds):
        """``Attr.condType``."""
        if None in kinds:
            return None
        if all(kind is NULL for kind in kinds):
            return NULL
        if NULL not in kinds:
            names = [unboxed(kind) for kind in kinds]
            if all(kind._replace(value=None) == kinds[0]._replace(value=None) and kind.arguments is not None for kind in kinds):
                return kinds[0]._replace(value=None)
            if None not in names:
                for index, small in enumerate(names):
                    if small in ("byte", "short", "char"):
                        rest = [kind for number, kind in enumerate(kinds) if number != index]
                        if all(kind.what == "int" and kind.value is not None for kind in rest):
                            if any(kind.value is K.UNKNOWN for kind in rest):
                                return None
                            if all(K.assignable(kind.value, small) for kind in rest):
                                return Type(small)
                for least in _LEAST:
                    if all(name == least or least in _WIDER[name] for name in names):
                        return Type(least)
            elif any(kind.what.__class__ in (tuple, object) and kind.what not in _KNOWN and not kind.dimensions for kind in kinds):
                return None                     # one of them can be a box
        kinds = [boxed(kind) for kind in kinds]
        kinds = [kind for kind in kinds if kind is not NULL]
        above = [self.above(kind) for kind in kinds]
        if any(one is not None and one and other is not None and one.isdisjoint(other) for one in above for other in above):
            return self.top(kinds, len(kinds)) or Type(OBJECT)      # a type of the file and another one that share nothing
        return self.top(kinds, len(kinds)) or Type(Bound(kinds))

    def above(self, kind):
        """The types of the file that a type is a subtype of; empty for a type of the JDK that has none, None: not known."""
        if kind.what.__class__ is Anonymous:
            kind = kind.what.base
        if kind.dimensions or kind.what in _UNBOXED or kind.what == STRING:
            return set()
        if not hasattr(kind.what, "members") or kind.what.category not in ("class", "interface"):
            return None
        found, pending = set(), [kind.what]
        while pending:
            current = pending.pop()
            if current is None or current.category not in ("class", "interface"):
                return None
            if current not in found:
                found.add(current)
                pending += self.supers(current)
        return found

    # -- expressions (a generator for ``run``) -------------------------------------------------------
    def of(self, node):
        kind = node["type"]
        if kind == "ParenthesizedExpression":
            return (yield self.of(node["expression"]))
        if kind == "Literal":
            value = K.literal(node)
            return NULL if value is None else self.constant_type(value)
        if kind in ("NameExpression", "MemberAccess"):
            var = self.target(node)
            found = self.variable(var) if var else self.behind(node) if kind == "NameExpression" else None
            if found and primitive(found) and kind == "NameExpression":
                return found._replace(value=self.constant(node))
            return found
        if kind == "AssignmentExpression":
            found = yield self.of(node["left"])
            return found and found._replace(value=None)
        if kind == "UnaryExpression":
            operand = yield self.of(node["operand"])
            if operand is None or operand is NULL:
                return Type("boolean") if node["operator"] == "!" else None
            if node["operator"] in ("++", "--"):
                return operand._replace(value=None)
            name = self.numeric(operand)
            return None if name is None else self.valued(node, name if name == "boolean" else K.promote(name))
        if kind == "BinaryExpression":
            return (yield self.binary(node))
        if kind == "InstanceOfExpression":
            return Type("boolean")
        if kind == "ConditionalExpression":
            then = yield self.of(node["then"])
            other = yield self.of(node["else"])
            found = self.common([then, other])
            return self.valued(node, found.what) if primitive(found) else found
        if kind == "SwitchExpression":
            kinds = []
            for value, _ in self.values(node):
                kinds.append((yield self.of(value)))
            return self.common(kinds)
        if kind == "CastExpression":
            found = id(node) in self.places and self.written(node["target"], 0, self.places[id(node)]) or None
            if found and found.what.__class__ is tuple and not found.dimensions and primitive((yield self.of(node["operand"]))) \
                    and found.what[1].rsplit(".", 1)[-1] in LANG:
                found = Type(jdk(found.what[1].rsplit(".", 1)[-1]))     # nothing else takes a value of a primitive type
            return self.valued(node, found.what) if primitive(found) else found
        if kind == "NewClass":
            return self.new(node)
        if kind == "NewArray":
            if id(node) not in self.places:
                return None
            return self.written(node["elementType"], len(node["dimensions"]), self.places[id(node)])
        if kind == "ArrayAccess":
            array = yield self.of(node["array"])
            return array._replace(dimensions=array.dimensions - 1) if array and array is not NULL and array.dimensions else None
        if kind == "ThisExpression":
            cls = self.places.get(id(node))
            return Type(cls, None if cls.params else ()) if cls is not None else None
        if kind == "ClassLiteral":
            scope = self.places.get(id(node))
            what = scope and self.written(node["name"], node["dimensions"], scope)
            return Type(CLASS, (boxed(what),) if what else None)
        if kind == "MethodInvocation" and node["receiver"] is None and id(node) in self.places:
            return self.method(node["name"], self.places[id(node)])
        return None

    def method(self, name, scope):
        """What a method gives that is the only one of its name in the types around, when nothing of them is unknown."""
        found, pending, seen = None, [], set()
        while scope is not None:
            if scope.cls is not None:
                pending.append(scope.cls)
            scope = scope.parent
        while pending:
            cls = pending.pop()
            if cls is None or name in cls.implicit:
                return None
            if id(cls) in seen:
                continue
            seen.add(id(cls))
            pending += self.supers(cls)
            for member in cls.members:
                if member["type"] == "MethodDeclaration" and member["name"] == name:
                    if found is not None:
                        return None
                    found = member, cls
        if found is None or found[0]["typeParameters"] or found[1].params or self.names.static or name in _OF_OBJECT \
                or any(static for _, static in self.names.demand):
            return None
        return self.written(found[0]["returnType"], found[0].get("dimensions", 0), found[1].scope)

    def behind(self, node):
        """The type of ``a.x``, ``a.length``: a field behind a variable."""
        first, *names = node["name"].split(".")
        found = self.first(node) if names else None
        found = found and self.variable(found)
        for name in names:
            if found is None or primitive(found):
                return None
            if found.dimensions:
                found = Type("int") if name == "length" else None
            else:
                field = self.field(found.what, name) if hasattr(found.what, "members") and not found.what.params else None
                found = field and self.variable(field)
        return found

    def new(self, node):
        if id(node) not in self.places or node.get("qualifier") is not None:
            return None
        found = self.written(node["name"], 0, self.places[id(node)])
        if found and node.get("diamond"):
            found = found._replace(arguments=None)
        return found if found is None or "members" not in node or found == Type(OBJECT) else Type(Anonymous(found))

    def constant_type(self, value):
        return Type(STRING) if value[0] == "String" else Type(value[0], value=value)

    def valued(self, node, name):
        value = self.constant(node)
        return Type(name, value=value)

    @staticmethod
    def numeric(kind):
        """What an operator makes of an operand: javac accepts nothing but a primitive type or a box there."""
        name = unboxed(kind)
        if name is None and not kind.dimensions and kind.what.__class__ is tuple:
            name = _UNBOXED.get(jdk(kind.what[1].rsplit(".", 1)[-1]))
        return name

    @staticmethod
    def text(kind):
        """The same for the operand of a ``+`` that is a String (or behind a String)."""
        return kind is not None and kind is not NULL and not kind.dimensions and kind.what.__class__ is tuple \
            and kind.what[1].rsplit(".", 1)[-1] == "String"

    def binary(self, node):
        operator = node["operator"]
        if operator in _TESTS:
            return Type("boolean")
        left = yield self.of(node["left"])
        right = yield self.of(node["right"])
        if operator == "+" and (self.text(left) or self.text(right)):
            return Type(STRING)
        if left is None or right is None or left is NULL or right is NULL:
            return None
        one, other = self.numeric(left), self.numeric(right)
        if one is None or other is None:
            return None
        if operator in ("<<", ">>", ">>>"):
            return self.valued(node, K.promote(one))
        if one == other == "boolean":
            return Type("boolean")
        return self.valued(node, K._binary_type(one, other)) if "boolean" not in (one, other) else None
