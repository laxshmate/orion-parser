"""What a type as written can be: the one place that answers "is ``String`` the one of the JDK?" (spec §6.2).

``TypeNames.of(name, scope)`` gives every type that the name can mean in a program that javac accepts, whatever is in the
other files: a ``_Type`` of the file, ``("jdk", "java.lang.String")`` for one of the types in ``LANG``,
``("elsewhere", "Foo")`` for any other type of that simple name.  It follows ``Resolve.findType``: what the scopes of the file
have (``find``), then the single-type imports, the types at the top of the file, the other files of the package, the imports on
demand (with ``java.lang``; two of them with the same name are an error), and for the first part of a dotted name a package.

Some of these answers fall away because of what else is written in the file (``facts``): a literal is accepted only for a type of
the JDK, so ``String s = "a"`` says that no other file of the package has a ``String``.
"""
from __future__ import annotations

LANG = frozenset((
    "Object", "String", "Class", "Enum", "Record", "Number", "Integer", "Long", "Short", "Byte", "Character", "Boolean", "Float",
    "Double", "CharSequence", "Comparable", "Void", "Deprecated", "Override", "FunctionalInterface", "SafeVarargs",
    "SuppressWarnings"))
_STATEMENTS = frozenset((
    "Block", "IfStatement", "WhileStatement", "DoWhileStatement", "ForStatement", "EnhancedForStatement", "LabeledStatement",
    "SwitchStatement", "SwitchBlock", "SwitchGroup", "SwitchRule", "SynchronizedStatement", "TryStatement", "CatchClause"))
_CLASSES = frozenset(("ClassDeclaration", "InterfaceDeclaration", "EnumDeclaration", "RecordDeclaration",
                      "AnnotationInterfaceDeclaration"))


def jdk(name):
    return "jdk", "java.lang." + name


STRING, CLASS, OBJECT = jdk("String"), jdk("Class"), jdk("Object")


def dotted(written):
    """The name of a type as the tree holds it: a string or a Type node."""
    return written if written.__class__ is str else written.get("name", "")


def no_package(options):
    return {item for item in options if item.__class__ is not tuple or item[0] != "package"}


class TypeNames:
    """``find(name, scope)`` and ``member(cls, name)``: (state, declaration, …) as the builder looks up a type; ``results``:
    the values of the ``yield`` or ``return`` statements of a body."""

    def __init__(self, tree, find, member, results, children):
        self.tree = tree
        self.find = find
        self.member = member
        self.results = results
        self.children = children
        self.package = tree["package"]["name"] if tree["package"] else ""
        self.single, self.static = {}, {}       # simple name -> the names in the single(-static) imports
        self.demand = []                        # (name, static?) of the imports on demand
        for item in tree["imports"]:
            if item["onDemand"]:
                self.demand.append((item["name"], item["static"]))
            else:
                (self.static if item["static"] else self.single).setdefault(item["name"].rsplit(".", 1)[-1], []).append(item["name"])
        self.tops = {}                          # the types at the top of the file
        self.members = {}                       # simple name -> the member types that a type in another file can inherit
        self.own = set()                        # the static types that a type of the file declares
        self.places = {}                        # id of a type declaration that is not local -> its _Type
        self.outer = {}                         # simple name -> what it means outside of the types of the file
        self.known = None                       # the simple names that mean a type of the JDK there; "java": the package

    def enter(self, made, top):
        """The types of a declaration at the top of the file."""
        self.tops.setdefault(top.name, top)
        for cls in made:
            self.places[id(cls.ast)] = cls
            if cls.static:
                self.own.add(cls)
            if cls is not top and not cls.private:
                self.members.setdefault(cls.name, set()).add(cls)

    # -- the answer ------------------------------------------------------------------------------
    def of(self, name, scope):
        """The types that a dotted name can mean; none: javac rejects it."""
        if scope.other is not None:             # one of the two holds
            return self.through(name.split("."), scope) | self.through(name.split("."), scope.other)
        return self.through(name.split("."), scope)

    def through(self, names, scope):
        state, found, _ = self.find(names[0], scope)
        if state == "found":
            options = {found}
        else:
            options = {found} if found is not None else self.outside(names[0])
            if state != "nowhere":
                options = options | self.inherited(names[0])
        for part in names[1:]:
            options = {item for option in options for item in self.behind(option, part)}
        options = no_package(options)
        if self.package == "java.lang":         # a file of the JDK
            options |= {jdk(item.name) for item in options if item.__class__ is not tuple
                        and self.tops.get(item.name) is item and item.name in LANG}
        return options

    def inherited(self, name):
        """The types of that name which a type in another file can have as a member."""
        return {("elsewhere", name)} | self.members.get(name, set())

    def behind(self, option, name):
        if option.__class__ is not tuple:
            if not hasattr(option, "members"):  # a type variable
                return ()
            state, found, _ = self.member(option, name)
            return (found,) if state == "found" else () if state == "nowhere" else self.inherited(name)
        kind, where = option
        if kind != "package":
            return self.inherited(name)
        full = f"{where}.{name}"
        if where == self.package and name in self.tops:
            return self.tops[name],
        if where == "java.lang" and name in LANG:
            return jdk(name),
        return (("package", full),) if full == "java.lang" else (("elsewhere", name), ("package", full))

    def outside(self, name):
        """What a simple name that no scope of the file has can be."""
        out = self.outer.get(name)
        if out is None:
            out = self.outer[name] = self.imported(name)
        if len(out) > 1 and name in self.facts():
            sure = {item for item in out if item.__class__ is tuple and item[0] == ("package" if name == "java" else "jdk")}
            return sure or out
        return out

    def imported(self, name):
        if name in self.single:                 # (in an import javac looks for a package first: ``java`` is no type there)
            options = {("package", self.single[name][0].split(".", 1)[0])}
            for part in self.single[name][0].split(".")[1:]:
                options = {item for option in options for item in self.behind(option, part)}
            return no_package(options)
        out = set()
        for written in self.static.get(name, ()):
            options = self.of_static(written.rpartition(".")[0], name)
            if len(options) == 1 and options <= self.own:   # what a type of the file has itself; else it can be no type at all
                return options
            out |= {item for item in options if item.__class__ is not tuple}
        out |= {("elsewhere", name), ("package", name)}
        if name in LANG:                        # another one from an import on demand is an error
            out.add(jdk(name))
            return out
        for written, _ in self.demand:
            options = {item for item in self.of_static(written, name) if item.__class__ is not tuple}
            out |= options
            if any(item in self.own and not item.private and item.outer.name == written.rsplit(".", 1)[-1] for item in options):
                out.discard(("package", name))  # a type is found before a package
        return out

    def of_static(self, written, name):
        """The types that an import from the type (or package) ``written`` can bring."""
        options = {("package", written.split(".", 1)[0])}
        for part in [*written.split(".")[1:], name]:
            options = {item for option in options for item in self.behind(option, part)}
        return no_package(options)

    # -- what the rest of the file says ------------------------------------------------------------
    def facts(self):
        if self.known is None:
            self.known = set()
            for cls in list(self.places.values()):
                for member in cls.members:
                    if member["type"] not in _CLASSES:
                        self.look(member)
        return self.known

    def is_object(self, written, scope):
        """Is it certain that the type is java.lang.Object, which has no members but methods?"""
        return dotted(written).rsplit(".", 1)[-1] == "Object" and self.of(dotted(written), scope) == {OBJECT}

    def prove(self, name):
        """The type as written is one of the JDK, and no scope of the file has the first part of its name.  Is that new?"""
        new = name not in self.facts()
        self.known.add(name)
        return new

    def look(self, member):
        """The declarations of variables and the methods that give a literal to a type.  Not what is in a lambda or an argument.
        A type that takes a literal is one at the top of a package of the JDK, never a member, a local type or a type variable:
        so no scope between the place and the file has the name, and it means the same everywhere outside of the scopes."""
        pending, found = [member], []
        while pending:
            node = pending.pop()
            kind = node["type"]
            if kind in ("FieldDeclaration", "LocalVariableDeclaration"):
                for variable in node["variables"]:
                    value = variable["initializer"]
                    if value is not None:
                        if self.literals(value):
                            found.append(node["fieldType" if kind == "FieldDeclaration" else "variableType"])
                        pending.append(value)
            elif kind == "MethodDeclaration":
                if node["body"] is not None:
                    if any(self.literals(value) for value in self.results(node["body"], "ReturnStatement", self.children)):
                        found.append(node["returnType"])
                    pending.append(node["body"])
            elif kind == "AnnotationElement":
                written, value = node["elementType"], node.get("default")
                if written.__class__ is dict and any(part["arguments"] for part in written.get("segments", ())) \
                        or value is not None and self.literals(value, True):
                    found.append(written)       # (only ``Class`` has type arguments there)
            elif kind in _CLASSES or kind == "NewClass":
                pending += node.get("members", ())
            elif kind in _STATEMENTS or kind in ("Initializer", "ConstructorDeclaration", "CompactConstructorDeclaration",
                                                 "SwitchExpression", "ParenthesizedExpression", "ConditionalExpression",
                                                 "ExpressionStatement", "YieldStatement", "ReturnStatement"):
                pending += self.children(node)
        self.known.update(dotted(written).split(".", 1)[0] for written in found)

    def literals(self, value, constant=False):
        """Can the value be a literal (a class literal in an annotation), so that the type takes it?"""
        pending = [value]
        while pending:
            node = pending.pop()
            kind = node["type"]
            if kind == "Literal":
                if node["raw"] != "null":
                    return True
            elif kind == "ParenthesizedExpression":
                pending.append(node["expression"])
            elif kind == "ConditionalExpression":
                pending += (node["then"], node["else"])
            elif kind == "SwitchExpression":
                for entry in node["body"]["entries"]:
                    body = entry.get("body", entry)
                    if body["type"] in _STATEMENTS:
                        pending += self.results(body, "YieldStatement", self.children)
                    elif body["type"] != "ThrowStatement":
                        pending.append(body["expression"] if body["type"] == "ExpressionStatement" else body)
            elif constant and kind == "ElementValueArrayInitializer":
                pending += node["values"]
            elif constant and kind == "ClassLiteral":
                return True
        return False
