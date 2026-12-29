"""Which expressions can have no type for javac 21, though it reports nothing (spec §6.2).

In the initializer of a field (in a ``switch`` expression) a ``var`` variable has an erroneous type while javac looks at
its own initializer.  What is computed from it has none either, without a message, and it can go on to variables that get
their type from such an expression: ``var k = k = 1`` leaves ``k`` without a type behind its declaration.  The answers here
are those of ``Attr``, ``Operators``, ``ArgumentAttr`` and ``Attr.condType``.  False: it has a type in every program that
javac accepts; True: it has none, or that depends on the method that is chosen or on the types of expressions.
"""
from __future__ import annotations

from .java_constant import PRIMITIVE, literal, run

_STATEMENTS = frozenset((
    "Block", "IfStatement", "WhileStatement", "DoWhileStatement", "ForStatement", "EnhancedForStatement", "LabeledStatement",
    "SwitchStatement", "SwitchBlock", "SwitchGroup", "SwitchRule", "SynchronizedStatement", "TryStatement", "CatchClause"))
_OPERATORS = frozenset(("ParenthesizedExpression", "MemberAccess", "UnaryExpression", "BinaryExpression",
                        "ConditionalExpression", "CastExpression"))
_PART = {"ParenthesizedExpression": "expression", "MemberAccess": "receiver", "ArrayAccess": "array",
         "AssignmentExpression": "left", "UnaryExpression": "operand",
         "ConditionalExpression": "then"}      # (of ``? :`` the last operand without a type takes that of the other one)


def results(body, kind, children):
    """The values of the ``yield`` (or ``return``: ``kind``) statements in a body, in source order."""
    pending, out = [body], []
    while pending:
        node = pending.pop()
        if node["type"] == kind:
            if node["expression"] is not None:
                out.append(node["expression"])
        elif node["type"] in _STATEMENTS:
            pending += [child for child in reversed(children(node)) if child["type"] in _STATEMENTS or child["type"] == kind]
    return out


class Untyped:
    """``head(node, scope)``: does a NameExpression or the name of a call begin with a variable that can have no type?  In
    ``scope`` when the walk has not come to the node yet."""

    def __init__(self, head, children, variable):
        self.head = head
        self.children = children
        self.variable = variable        # NameExpression -> the primitive type of the variable it names, or None
        self.met = False                # has there been a variable without a type?  Else nothing is asked
        self.known = {}                 # id of a call or switch -> the answer, when all of it has been walked
        self.ahead = {}                 # the same for one that has not
        self.early = {}                 # id of a call -> the answer for the lambdas in its arguments
        self.passed = {}                # id of a lambda or a ``new C<>()`` -> (the call it is an argument of, the scope there)

    # -- questions -------------------------------------------------------------------------------
    def of(self, expression):
        """An expression that has been walked."""
        return self.met and run(self.expression(expression, lambda node: self.head(node, None)))

    def of_value(self, value, head):
        """A value of an annotation, where javac takes nothing but names, literals and operators: False for the others."""
        pending = [value]
        while pending:
            node = pending.pop()
            if node["type"] in _OPERATORS:
                pending += self.children(node)
            elif node["type"] not in ("Literal", "NameExpression", "Type"):
                return False
            if node.get("operator") in ("++", "--"):
                return False
        return run(self.expression(value, head))

    def parameter(self, node):
        """A parameter without a written type of a lambda: does the call give it none?"""
        asked = []
        while self.met and id(node) in self.passed:
            node, scope = self.passed[id(node)]
            asked.append(id(node))
            if id(node) not in self.early:
                self.early[id(node)] = run(self.operands(node, lambda item: self.head(item, scope), True, True))
            if self.early[id(node)]:
                self.early.update(dict.fromkeys(asked, True))
                return True
        return False

    def enter_call(self, call, scope):
        """Note what the call gives a type: arguments, also behind ``( )``, ``? :``, ``switch`` and the result of a lambda."""
        if not self.met:
            return
        pending = list(call["arguments"] or ())
        while pending:
            node = pending.pop()
            kind = node["type"]
            if kind == "ParenthesizedExpression":
                pending.append(node["expression"])
            elif kind == "ConditionalExpression":
                pending += (node["then"], node["else"])
            elif kind == "SwitchExpression":
                pending += [value for value, _ in self.values(node)]
            elif kind == "NewClass" and node.get("diamond"):    # (javac does not say that it is wrong in such a call)
                self.passed[id(node)] = call, scope
            elif kind == "LambdaExpression":
                self.passed[id(node)] = call, scope
                body = node["body"]
                pending += results(body, "ReturnStatement", self.children) if body["type"] == "Block" else [body]

    # -- answers (generators for ``run``) ---------------------------------------------------------
    def expression(self, node, head, early=False):
        """``early``: part of it has not been walked."""
        while True:
            kind = node["type"]
            if kind == "NameExpression":
                return head(node)
            if kind in _PART:
                node = node[_PART[kind]]
            elif kind == "BinaryExpression":
                if (yield self.expression(node["right"], head, early)):
                    return True
                node = node["left"]
            elif kind in ("MethodInvocation", "NewClass", "SwitchExpression"):
                known = self.ahead if early else self.known
                if id(node) not in known:
                    known[id(node)] = yield (self.switch if kind == "SwitchExpression" else self.operands)(node, head, early)
                return known[id(node)]
            else:                               # a cast, ``instanceof``, an array, a literal, ``this``, a lambda, …
                return False

    def operands(self, node, head, early, inner=False):
        """A call has none when the receiver or an argument has none, whatever the method is.  ``new C()`` has one all the
        same, but not ``new C<>()``; ``inner``: asked for the lambdas in its arguments, for which that is no difference."""
        if node.get("receiver") is not None or node.get("qualifier") is not None:
            if (yield self.expression(node.get("receiver") or node["qualifier"], head, early)):
                return True
        elif node["type"] == "MethodInvocation" and head(node):
            return True
        for item in node["arguments"] or ():
            while item["type"] == "ParenthesizedExpression":
                item = item["expression"]
            if item["type"] == "MethodReference":   # (it depends on the method)
                item = item["qualifier"]
            elif item["type"] in ("ConditionalExpression", "SwitchExpression") \
                    or node["type"] == "NewClass" and not node.get("diamond") and not inner:
                continue                        # a ``? :`` and a ``switch`` get their type from the method
            if (yield self.expression(item, head, early)):
                return True
        return False

    def values(self, node):
        """(expression, is it a rule ``case A -> expression``?) of a ``switch`` expression."""
        for entry in node["body"]["entries"]:
            body = entry.get("body", entry)
            if body["type"] in _STATEMENTS:
                for value in results(body, "YieldStatement", self.children):
                    yield value, False
            elif body["type"] != "ThrowStatement":
                yield body["expression"] if body["type"] == "ExpressionStatement" else body, True

    def switch(self, node, head, early):
        """It has the first type that all the others are subtypes of, and one that is erroneous is a subtype and a
        supertype of every type."""
        values = list(self.values(node))
        if early and not all(rule for _, rule in values):
            return True                         # (a value can use what is declared in the switch)
        answers = []
        for value, _ in values:
            answers.append((yield self.expression(value, head, early)))
        if True not in answers:
            return False
        kinds = [None if answer else self.kind(*value) for value, answer in zip(values, answers)]
        if all(kind == "null" for kind in kinds[:answers.index(True)]):
            return True
        typed = [kind for kind, answer in zip(kinds, answers) if not answer and kind != "null"]
        return len(typed) > 1 and (None in typed or len(set(typed)) > 1)

    def kind(self, value, rule):
        """The type of a value when that is plain to see: a primitive type (it is boxed), "String", "null" or a class (only
        in a rule: nothing is declared between two of them), None for the others."""
        while value["type"] == "ParenthesizedExpression":
            value = value["expression"]
        if value["type"] == "Literal":
            constant = literal(value)
            return "null" if constant is None else constant[0]
        if value["type"] == "NameExpression":
            return self.variable(value)
        if value["type"] == "CastExpression":
            target = value["target"]
            name = target.get("name")
            if target.get("dimensions") or name not in PRIMITIVE and "segments" in target or name.__class__ is not str:
                return None
            return name if name in PRIMITIVE else ("class", name) if rule else None
        if value["type"] == "NewClass" and rule and not value.get("diamond") and "members" not in value \
                and value.get("qualifier") is None and value["name"].__class__ is str:
            return "class", value["name"]
        return None
