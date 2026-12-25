"""Compare the positions of the Java AST with javac's, node by node (java-property-graph-spec.md 5.2, 15).

For every file the Orion tree is projected onto the tree javac's parser builds, by one declared rule per kind of node,
and the projection has to be the *same tree*: same nodes in the same order and depth, same kind, same start and end,
same names, same documentation comments.  So nothing of javac can stay unmatched without a difference, and:

- every Orion node is used by a rule: its `range` is the range of a javac node (`same`), or is derived from javac's
  and the tokens (the rule says how), or it has no javac node and only its brackets are checked (`Orion only`);
- a javac node without an Orion node carries a named category (`EXCLUDED`);
- where javac's own range is not the source text of the construct, the rule is named too (`QUIRKS`), and the
  projection predicts javac's value exactly.

RULES, EXCLUDED and QUIRKS below are the complete list of these names.

Beside that every range is checked against the text (names are read back from the file), and `loc` against `range`.

  check_java_positions.py --jdk JDK                 the special cases below, the fixtures, and the mutations
  check_java_positions.py --jdk JDK --langtools DIR the pinned langtools inputs javac and Orion accept
  check_java_positions.py --jdk JDK --all --state S the whole source archive; run again with the same --state to go on
  check_java_positions.py --jdk JDK --sample N      every Nth file of the archive
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from check_java_modules import ROOT, root_kind, source_archive
from java_position_cases import CASES
from orionparser.languages.java.lexer import JavaSource, ignorable
from orionparser.languages.java.pipeline import JavaPipeline

sys.setrecursionlimit(200_000)
FIXTURES = ROOT / "tests/languages/java/fixtures"
EXPORTS = [flag for package in ("tree", "parser")
           for flag in ("--add-exports", f"jdk.compiler/com.sun.tools.javac.{package}=ALL-UNNAMED")]
EXPORTS += ["--add-opens", "jdk.compiler/com.sun.tools.javac.parser=ALL-UNNAMED"]
PRIMITIVES = frozenset("boolean byte char double float int long short void".split())

# javac nodes that stand for no Orion node and no range of a string field.
EXCLUDED = {
    "empty modifiers": "MODIFIERS without a modifier or annotation; javac gives it no position",
    "method modifiers at <": "MODIFIERS of a method with type parameters and no modifier: empty, at the `<`",
    "enum constant type": "the IDENTIFIER of the enum's name javac writes as type and class of a constant; no end",
    "compact parameter": "the parameters javac copies from the record header into a compact constructor; no end",
}
# javac nodes whose range is not the text of the construct.
QUIRKS = {
    "enum constant value": "NEW_CLASS of a constant: from its arguments or body, or its name without an end",
    "enum constant body": "ENUM (the class body of a constant) starts at the constant's name",
    "stray semicolon": "EMPTY_STATEMENT before the first type declaration ends where the token before it ends",
    "unit end": "COMPILATION_UNIT ends with the last declaration; stray semicolons alone are dropped",
    "module": "MODULE starts at `module` when there is no annotation, not at `open`, and ends with the file or "
              "at the Ctrl-Z that ends its input",
    "lambda var": "VARIABLE of a lambda parameter with modifiers and `var` starts at `var`",
    "separator": "a VARIABLE (or resource) takes the `,` or `;` that follows it",
    "intersection": "INTERSECTION_TYPE starts at the `(` of the cast",
    "annotated reference": "MEMBER_REFERENCE after annotations starts behind them",
    "after an annotated reference": "an expression whose first operand is such a reference starts where that starts",
    "escaped brackets": "in `>>` or `>>>` written with Unicode escapes the brackets count as one character each, but the last",
    "annotated qualifier": "ANNOTATED_TYPE of such a reference ends with the whole reference",
    "type arguments first": "IDENTIFIER of `<T>this(...)` starts at the `<`",
    "pushed back": "a type before annotations of an ellipsis ends with the annotations",
}
# The other rules: where the predicted range comes from.
RULES = {
    "node": "the `range` of an Orion node",
    "field": "`ranges` of a name, type, modifier or bracket the tree keeps as a string or a number; "
             "the ARRAY_TYPEs of one run of brackets all end with the last one",
    "nameRange": "`nameRange`",
    "field and `@`": "modifiers of an annotation interface: javac counts the `@` of `@interface`",
    "segment": "PARAMETERIZED_TYPE: from the start of the type to the end of a `segments` entry",
    "derived": "ANNOTATED_TYPE, annotated wildcard, UNION_TYPE: from the first part to the last",
    "declarator": "VARIABLE: from the start of the declaration (common to `int a, b`) to the declarator, with the `,` or `;` that follows",
    "dimension": "ARRAY_TYPE in an array creation: `range` of the ArrayDimension nodes",
    "parentheses of the header": "PARENTHESIZED: the condition and the parentheses around it",
    "statement of an expression": "EXPRESSION_STATEMENT in the head of a `for`: the range of the expression",
    "expression with its `;`": "EXPRESSION_STATEMENT of a switch rule: the expression and the `;`",
    "without the `;`": "METHOD_INVOCATION of `this(...)` / `super(...)`: the ConstructorInvocation without its `;`",
    "one per label": "CASE: from a label to its `:`, the last one to the end of the group",
    "label of a constant": "CONSTANT_CASE_LABEL: the range of the constant",
    "label of a pattern": "PATTERN_CASE_LABEL: the range of the pattern",
    "`default` after `null`": "DEFAULT_CASE_LABEL of `case null, default`: the token",
}


# Kinds that start with their first operand.
LEFT_FIRST = frozenset("""CONDITIONAL_EXPRESSION INSTANCE_OF MULTIPLY DIVIDE REMAINDER PLUS MINUS LEFT_SHIFT RIGHT_SHIFT
UNSIGNED_RIGHT_SHIFT LESS_THAN GREATER_THAN LESS_THAN_EQUAL GREATER_THAN_EQUAL EQUAL_TO NOT_EQUAL_TO AND XOR OR CONDITIONAL_AND
CONDITIONAL_OR""".split())


class Node:
    """``text_end``: where the text of the type ends, when javac's end is another (escaped brackets)."""
    __slots__ = ("kind", "start", "end", "children", "rule", "name", "pos", "doc", "text_end")

    def __init__(self, kind, start, end, children=(), rule="", name="", pos=None, doc=None):
        self.kind, self.start, self.end, self.children = kind, start, end, list(children)
        self.rule, self.name, self.pos, self.doc = rule, name, pos, doc
        self.text_end = None


class Projection:
    """The javac tree the Orion tree stands for.  Offsets are UTF-16."""

    def __init__(self, raw, tree):
        self.raw, self.tree, self.text = raw, tree, Text(raw)
        self.units = units = [0]
        for c in raw:
            units.append(units[-1] + 1 + (c > "\uffff"))
        source = JavaSource(raw)
        self.starts, self.ends, self.values = [], [], []
        for token in source.tokens():
            self.starts.append(units[token.lexpos])
            self.ends.append(units[token.endlexpos])
            self.values.append(token.value)
        self.used = {}
        self.problems = []
        self.rules = Counter()

    # -- helpers

    def problem(self, what, node, detail):
        self.problems.append(f"{what}: {node.get('type', 'untyped')} {node.get('range')}: {detail}")

    def next(self, offset):
        """Index of the first token at or after an offset."""
        return bisect_left(self.starts, offset)

    def previous(self, offset):
        return bisect_right(self.ends, offset) - 1

    def after(self, offset, value):
        """End of the token after an offset, which has to be `value`."""
        i = self.next(offset)
        if i == len(self.starts) or self.values[i] != value:
            self.problems.append(f"token: expected {value!r} after {offset}")
            return offset
        return self.ends[i]

    def before(self, offset, value):
        i = self.previous(offset)
        if i < 0 or self.values[i] != value:
            self.problems.append(f"token: expected {value!r} before {offset}")
            return offset
        return self.starts[i]

    def use(self, node, rule):
        if id(node) in self.used:
            self.problem("rule", node, "used twice")
        self.used[id(node)] = key = node.get("type") or ("Segment" if "arguments" in node else "ElementPair"), rule
        self.rules[key] += 1

    def own(self, node, start, end, rule):
        """An Orion node with no javac node of the same range: its range has to be what the rule derives."""
        self.use(node, rule)
        if node["range"] != [start, end]:
            self.problem("range", node, f"{rule}: expected {[start, end]}")

    def same(self, node, kind, children=(), rule="same", name="", pos=None, doc=False):
        self.use(node, f"{kind}: {rule}")
        doc = node.get("docRange") if doc else None
        tree = Node(kind, *node["range"], children, "node", name, pos, doc)
        first = tree.children[0] if tree.children else None
        if first is not None and first.rule in ("annotated reference", "after an annotated reference") and kind in LEFT_FIRST:
            tree.start, tree.rule = first.start, "after an annotated reference"
        last = tree.children[-1] if tree.children else None
        if last is not None and last.text_end == tree.end:      # it ends with the type in its last child
            tree.text_end, tree.end, tree.rule = tree.end, last.end, "escaped brackets"
        return tree

    def places(self, node, field):
        return node.get("ranges", {}).get(field)

    def name_of(self, node, rule="field"):
        return self.qualified(self.places(node, "name"), rule)

    def qualified(self, places, rule="field"):
        """IDENTIFIER and MEMBER_SELECTs of the segments of one name."""
        if not places:
            self.problems.append("field: a name without ranges")
            return Node("IDENTIFIER", None, None)
        tree = Node("IDENTIFIER", *places[0], rule=rule)
        for place in places[1:]:
            tree = Node("MEMBER_SELECT", places[0][0], place[1], [tree], rule)
        return tree

    # -- types

    def annotations(self, values, kind="ANNOTATION"):
        return [self.annotation(value, kind) for value in values or [] if isinstance(value, dict)]

    def annotation(self, node, kind="ANNOTATION"):
        arguments = []
        if node["type"] == "SingleElementAnnotation":
            arguments = [self.value(node["value"])]
        for pair in node.get("elements", []):
            self.use(pair, "ASSIGNMENT: same")
            arguments.append(Node("ASSIGNMENT", *pair["range"], [Node("IDENTIFIER", *pair["nameRange"], rule="nameRange"),
                                                                 self.value(pair["value"])], "node"))
        return self.same(node, kind, [self.name_of(node), *arguments])

    def value(self, node):
        if node["type"].endswith("Annotation"):
            return self.annotation(node)
        return self.expression(node)

    @staticmethod
    def annotated(tree, annotations):
        """ANNOTATED_TYPE: starts at the annotations, or at the type they stand inside (`a.@A B`, `int @A []`)."""
        if not annotations:
            return tree
        start = tree.start if tree.kind in ("ARRAY_TYPE", "MEMBER_SELECT") else annotations[0].start
        whole = Node("ANNOTATED_TYPE", start, tree.end, [*annotations, tree], "derived")
        if tree.text_end is not None:
            whole.text_end, whole.rule = tree.text_end, "escaped brackets"
        return whole

    def brackets(self, tree, places, annotations):
        """One run of `[]`: the first bracket is the outermost array."""
        for i in reversed(range(len(places or ()))):
            tree = Node("ARRAY_TYPE", tree.start, places[-1][1], [tree], "field")
            if annotations and annotations[i]:
                tree = self.annotated(tree, self.annotations(annotations[i], "TYPE_ANNOTATION"))
        return tree

    def dimensions(self, tree, owner):
        places = self.places(owner, "dimensions")
        if len(places or ()) != owner.get("dimensions", 0):
            self.problem("field", owner, "dimensions without ranges")
        return self.brackets(tree, places, owner.get("dimensionAnnotations"))

    def type(self, value, places=None, diamond=None):
        """A type: a node, or a string with its places.  The node and its last segment take a `<>` that follows."""
        if isinstance(value, str):
            if value in PRIMITIVES:
                return Node("PRIMITIVE_TYPE", *places[0], rule="field")
            return self.qualified(places)
        if value["type"] == "Wildcard":
            return self.wildcard(value)
        annotations = self.annotations(value.get("annotations"), "TYPE_ANNOTATION")
        if value["name"] in PRIMITIVES:
            place = self.places(value, "name")[0]
            tree = self.annotated(Node("PRIMITIVE_TYPE", *place, rule="field"), annotations)
        else:
            places = self.places(value, "name")
            segments = value.get("segments") or [None] * len(places)
            if len(segments) != len(places):
                self.problem("field", value, "segments and ranges differ")
            tree = None
            for segment, place in zip(segments, places):
                if tree is None:
                    tree = self.annotated(Node("IDENTIFIER", *place, rule="field"), annotations)
                else:
                    tree = Node("MEMBER_SELECT", tree.start, place[1], [tree], "field")
                if segment is None:
                    continue
                own = self.annotations(segment.get("annotations"), "TYPE_ANNOTATION")
                if segment["nameRange"] != place:
                    self.problem("range", segment, f"nameRange is not the range in the name {place}")
                start, end = own[0].start if own else place[0], place[1]
                text_end = None
                tree = self.annotated(tree, own)
                if segment["arguments"]:
                    arguments = [self.type(argument) for argument in segment["arguments"]]
                    end, text_end = self.closing(arguments[-1].end)
                    tree = Node("PARAMETERIZED_TYPE", tree.start, end, [tree, *arguments], "segment")
                    if text_end != end:
                        tree.text_end, tree.rule = text_end, "escaped brackets"
                if diamond and segment is segments[-1]:
                    end = diamond[1]
                self.own(segment, start, end if text_end is None else text_end, "from its annotations or name to its type arguments")
        tree = self.dimensions(tree, value)
        start = min(tree.start, annotations[0].start) if annotations else tree.start
        if diamond:
            self.own(value, start, diamond[1], f"{tree.kind} with `<>`")
        else:
            self.own(value, start, tree.end if tree.text_end is None else tree.text_end, f"{tree.kind}: same")
        return tree

    def closing(self, offset):
        """End of the `>` that follows an offset: a token, or one character of a `>>` or `>>>`.  Twice: for javac, which
        counts one per character, and in the text, where the character may be an escape."""
        i = bisect_right(self.starts, offset) - 1
        if i < 0 or self.ends[i] <= offset:
            i += 1
        if i == len(self.starts) or set(self.values[i]) != {">"}:
            self.problems.append(f"token: expected '>' after {offset}")
            return offset, offset
        end = max(offset, self.starts[i]) + 1
        number = end - self.starts[i]
        if number == len(self.values[i]):
            return self.ends[i], self.ends[i]
        spelled = [m.end() for m in re.finditer(ESCAPED, self.text.raw[self.text.at(self.starts[i]):self.text.at(self.ends[i])])]
        return end, self.starts[i] + spelled[number - 1]

    def wildcard(self, node):
        annotations = self.annotations(node.get("annotations"), "TYPE_ANNOTATION")
        kind = {None: "UNBOUNDED_WILDCARD", "extends": "EXTENDS_WILDCARD", "super": "SUPER_WILDCARD"}[node["boundKind"]]
        bound = [self.type(node["bound"])] if node["bound"] else []
        if not annotations:
            return self.same(node, kind, bound)
        whole = self.same(node, "ANNOTATED_TYPE", [*annotations, *bound])
        inner = Node(kind, self.starts[self.next(annotations[-1].end)], whole.end, bound, "derived")
        whole.children = [*annotations, inner]
        return whole

    def types(self, node, field):
        values = node.get(field) or []
        places = self.places(node, field) or [None] * len(values)
        if len(places) != len(values) or any(isinstance(v, str) != (p is not None) for v, p in zip(values, places)):
            self.problem("field", node, f"{field} and its ranges differ")
        return [self.type(value, place) for value, place in zip(values, places)]

    def type_parameters(self, node):
        return [self.same(p, "TYPE_PARAMETER", [*self.annotations(p.get("annotations"), "TYPE_ANNOTATION"),
                                               *self.types(p, "bounds")], name=p["name"], pos=self.name_or_annotation(p))
                for p in node.get("typeParameters", [])]

    @staticmethod
    def name_or_annotation(parameter):
        return parameter["range"][0]

    # -- declarations

    def modifiers(self, node, field="modifiers", extra=(), at=None, rule="empty modifiers"):
        values = node.get(field) or []
        places = self.places(node, field) or [None] * len(values)
        if len(places) != len(values) or any(isinstance(v, str) != (p is not None) for v, p in zip(values, places)):
            self.problem("field", node, f"{field} and its ranges differ")
        annotations = self.annotations(values)
        extra = self.annotations(extra)
        if not values:
            return Node("MODIFIERS", at, at, extra, rule)
        spans = [value["range"] if place is None else place[0] for value, place in zip(values, places)]
        return Node("MODIFIERS", spans[0][0], spans[-1][1], [*annotations, *extra], "field")

    def declared_type(self, node, field, owner):
        """The type of a variable: its own brackets, then the declarator's."""
        if node[field]["name"] == "var" and "segments" not in node[field] and field != "fieldType":
            self.type(node[field])
            return []
        return [self.dimensions(self.type(node[field]), owner)]

    def variables(self, node, field, last=None):
        """One VARIABLE per declarator.  `last`: the end of the last one (None: its own end)."""
        head = node["range"][0]
        result = []
        for i, declarator in enumerate(node["variables"]):
            if i:                       # javac hangs the same modifiers and type under every variable
                saved = self.used
                self.used = {}
                rules, self.rules = self.rules, Counter()
            modifiers = self.modifiers(node)
            types = self.declared_type(node, field, declarator)
            if i:                       # but the brackets behind a name, and their annotations, are its own
                again, self.used, self.rules = self.used, saved, rules
                for key, what in again.items():
                    if key not in saved:
                        saved[key] = what
                        rules[what] += 1
            value = [] if declarator["initializer"] is None else [self.expression(declarator["initializer"])]
            start, end = declarator["range"]
            if i + 1 < len(node["variables"]):
                stop = self.after(end, ",")
            else:
                stop = end if last is None else last
            own_end = value[0].text_end or value[0].end if value else self.dimension_end(declarator)
            self.own(declarator, declarator["nameRange"][0], own_end, "VARIABLE from the name, without separator")
            result.append(Node("VARIABLE", head, stop, [modifiers, *types, *value], "declarator", declarator["name"],
                               declarator["nameRange"][0], node.get("docRange") if field == "fieldType" else None))
        end = result[-1].end
        self.own(node, head, end, "VARIABLE: from the first, to the end of the last")
        return result

    def dimension_end(self, node):
        places = self.places(node, "dimensions")
        return places[-1][1] if places else node["nameRange"][1]

    def parameter(self, node, lambda_parameter=False):
        name, start = node["name"], node["nameRange"][0]
        if node["type"] == "InferredParameter":
            return self.same(node, "VARIABLE", [self.modifiers({})], name=name, pos=start)
        modifiers = self.modifiers(node)
        if node["variadic"]:
            places = node["ranges"]["variadic"]
            types = [self.variadic(node["parameterType"], places, node.get("varargAnnotations"))]
        else:
            types = self.declared_type(node, "parameterType", node)
        tree = self.same(node, "VARIABLE", [modifiers, *types], name=name, pos=start)
        if lambda_parameter and not types and node["modifiers"]:
            tree.start, tree.rule = node["parameterType"]["range"][0], "lambda var"
        return tree

    def variadic(self, node, ellipsis, annotations):
        """`T... x`: the array of the ellipsis is the innermost one."""
        annotations = self.annotations(annotations, "TYPE_ANNOTATION")
        tree = self.type(node)
        if annotations:                 # javac reads them as part of the type first, and gives them back
            last = annotations[-1].end
            top = tree
            if top.kind == "ANNOTATED_TYPE" and top.children[-1].kind in ("IDENTIFIER", "PRIMITIVE_TYPE"):
                top.end = last          # `@A T`: its end is that of the type
                top = top.children[-1]
            top.end, top.rule = last, "pushed back"
            while top.kind == "ARRAY_TYPE" or top.kind == "ANNOTATED_TYPE" and top.children[-1].kind == "ARRAY_TYPE":
                top.end, top.rule = last, "pushed back"
                top = top.children[-1]
        outer, inner = None, tree
        while inner.kind == "ARRAY_TYPE" or inner.kind == "ANNOTATED_TYPE" and inner.children[-1].kind == "ARRAY_TYPE":
            outer, inner = inner, inner.children[-1]
        array = self.annotated(Node("ARRAY_TYPE", inner.start, ellipsis[1], [inner], "field"), annotations)
        if outer is None:
            return array
        outer.children[-1] = array
        tree.end = ellipsis[1]
        return tree

    def receiver(self, node):
        whole = node["nameRange"]
        name = Node("IDENTIFIER", *whole, rule="nameRange")
        if node["qualifier"]:
            name = Node("MEMBER_SELECT", *whole, [self.qualified(self.places(node, "qualifier"))], "nameRange")
        return self.same(node, "VARIABLE", [self.modifiers(node, "annotations"), self.type(node["receiverType"]), name],
                         name="this", pos=whole[0])

    def catch_parameter(self, node):
        types = self.types(node, "types")
        if len(types) > 1:
            types = [Node("UNION_TYPE", types[0].start, types[-1].end, types, "derived")]
        return self.same(node, "VARIABLE", [self.modifiers(node), self.dimensions(types[0], node)], name=node["name"],
                         pos=node["nameRange"][0])

    def class_body(self, node, field="members"):
        """The braces, and the members."""
        start, end = node["ranges"][field]
        if self.values[self.next(start)] != "{" or self.starts[self.next(start)] != start or \
                self.values[self.previous(end)] != "}" or self.ends[self.previous(end)] != end:
            self.problem("range", node, f"{field} is not a pair of braces")
        return start, end

    def declaration(self, node):
        """CLASS, INTERFACE, ENUM, RECORD, ANNOTATION_TYPE."""
        kind = {"AnnotationInterfaceDeclaration": "ANNOTATION_TYPE"}.get(
            node["type"], node["type"].removesuffix("Declaration").upper())
        _, end = self.class_body(node)
        if end != node["range"][1]:
            self.problem("range", node, "the body does not end the declaration")
        keyword = self.previous(node["nameRange"][0])
        start = self.starts[keyword]
        if self.values[keyword] != {"ANNOTATION_TYPE": "interface"}.get(kind, kind.lower()):
            self.problem("range", node, "nameRange does not follow the keyword")
        if kind == "ANNOTATION_TYPE":
            modifiers = self.annotation_modifiers(node, self.starts[keyword - 1])
        else:
            modifiers = self.modifiers(node)
        members = []
        for constant in node.get("constants", []):
            members.append(self.constant(constant, node["name"]))
        components = node.get("components", [])
        members += [self.parameter(component) for component in components]
        members += self.members(node["members"], components)
        children = [modifiers, *self.type_parameters(node), *self.types(node, "extends"), *self.types(node, "implements"),
                    *self.types(node, "permits"), *members]
        return self.same(node, kind, children, name=node["name"], pos=start, doc=True)

    def annotation_modifiers(self, node, at):
        """javac counts the `@` of `@interface` as a modifier."""
        tree = self.modifiers(node)
        if tree.start is None:
            tree.start = at
        tree.end, tree.rule = self.after(at, "@"), "field and `@`"
        return tree

    def constant(self, node, enum):
        start, name_end = node["nameRange"]
        def named():
            return Node("IDENTIFIER", start, None, rule="enum constant type")
        modifiers = self.modifiers(node, "annotations")
        arguments = [self.expression(argument) for argument in node["arguments"] or []]
        body, end = [], None
        value = start
        if node["body"] is not None:
            opening, end = self.class_body(node, "body")
            body = [Node("ENUM", start, end, [self.modifiers({}), *self.members(node["body"], ())], "enum constant body",
                         pos=start)]
            value = opening
        if arguments:
            value = self.before(node["arguments"][0]["range"][0], "(")
            end = end or self.after(node["arguments"][-1]["range"][1], ")")
        elif body and node["arguments"] is not None:
            value = self.starts[self.next(name_end)]
        create = Node("NEW_CLASS", value, end, [named(), *arguments, *body], "enum constant value")
        return self.same(node, "VARIABLE", [modifiers, named(), create], name=node["name"], pos=node["range"][0], doc=True)

    def members(self, members, components):
        result = []
        for node in members:
            kind = node["type"]
            if kind == "EmptyDeclaration":
                self.semicolon(node, "Orion only: `;` between members")
            elif kind == "FieldDeclaration":
                result += self.variables(node, "fieldType", self.after(node["variables"][-1]["range"][1], ";"))
            elif kind == "Initializer":
                body = node["body"]
                self.own(body, self.before_brace(body), node["range"][1], "BLOCK without `static`")
                if node["static"] and self.values[self.next(node["range"][0])] != "static":
                    self.problem("range", node, "does not start at `static`")
                if not node["static"] and node["range"] != body["range"]:
                    self.problem("range", node, "is not its block")
                result.append(self.same(node, "BLOCK", self.statements(body["statements"])))
            elif kind == "AnnotationElement":
                default = [] if node["default"] is None else [self.value(node["default"])]
                result.append(self.same(node, "METHOD", [self.modifiers(node), self.dimensions(self.type(node["elementType"]), node),
                                                         *default], name=node["name"], pos=node["nameRange"][0], doc=True))
            elif kind in ("MethodDeclaration", "ConstructorDeclaration", "CompactConstructorDeclaration"):
                result.append(self.method(node, components))
            else:
                result.append(self.declaration(node))
        return result

    def before_brace(self, block):
        start = block["range"][0]
        return start if self.raw_at(start) == "{" else -1

    def raw_at(self, offset):
        i = self.next(offset)
        return self.values[i] if i < len(self.starts) and self.starts[i] == offset else None

    def semicolon(self, node, rule):
        start, end = node["range"]
        if self.raw_at(start) != ";" or self.ends[self.next(start)] != end:
            self.problem("range", node, "is not a `;`")
        self.use(node, rule)

    def method(self, node, components):
        name = "<init>" if node["type"] != "MethodDeclaration" else node["name"]
        generic = node.get("typeParameters")
        if generic and not node["modifiers"]:
            at = self.before(generic[0]["range"][0], "<")
            modifiers = self.modifiers(node, extra=node.get("resultAnnotations", ()), at=at, rule="method modifiers at <")
        else:
            modifiers = self.modifiers(node, extra=node.get("resultAnnotations", ()))
        result = []
        if name != "<init>":
            result = [self.dimensions(self.type(node["returnType"], self.places(node, "returnType")), node)]
        parameters = [self.parameter(parameter) for parameter in node.get("parameters", [])]
        if node["type"] == "CompactConstructorDeclaration":
            parameters = [self.compact_parameter(component) for component in components]
        receiver = [self.receiver(node["receiverParameter"])] if "receiverParameter" in node else []
        body = [] if node["body"] is None else [self.statement(node["body"])]
        return self.same(node, "METHOD", [modifiers, *result, *self.type_parameters(node), *parameters, *receiver,
                                          *self.types(node, "throws"), *body], name=name, pos=node["nameRange"][0], doc=True)

    def compact_parameter(self, component):
        used, rules, self.used, self.rules = self.used, self.rules, {}, Counter()
        tree = self.parameter(component)
        self.used, self.rules = used, rules
        start = component["range"][0]
        modifiers = tree.children[0]
        annotations = [child for child in modifiers.children if child.kind == "ANNOTATION"]
        tree.children[0] = Node("MODIFIERS", start if annotations else None,
                                annotations[-1].end if annotations else None, annotations, "compact parameter")
        tree.pos, tree.end, tree.rule = start, None, "compact parameter"
        return tree

    # -- statements

    def statements(self, nodes):
        result = []
        for node in nodes:
            if node["type"] == "LocalVariableDeclaration":
                result += self.variables(node, "variableType", self.after(node["variables"][-1]["range"][1], ";"))
            else:
                result.append(self.statement(node))
        return result

    def condition(self, node):
        """The PARENTHESIZED javac makes of the condition in the header of a statement."""
        tree = self.expression(node)
        return Node("PARENTHESIZED", self.before(node["range"][0], "("),
                    self.after(node["range"][1], ")"), [tree], "parentheses of the header")

    def statement(self, node):
        kind = node["type"]
        same = self.same
        if kind == "Block":
            return same(node, "BLOCK", self.statements(node["statements"]))
        if kind == "ExpressionStatement":
            return same(node, "EXPRESSION_STATEMENT", [self.expression(node["expression"])])
        if kind == "IfStatement":
            branches = [self.statement(node[field]) for field in ("then", "else") if node[field] is not None]
            return same(node, "IF", [self.condition(node["condition"]), *branches])
        if kind == "WhileStatement":
            return same(node, "WHILE_LOOP", [self.condition(node["condition"]), self.statement(node["body"])])
        if kind == "DoWhileStatement":
            return same(node, "DO_WHILE_LOOP", [self.statement(node["body"]), self.condition(node["condition"])])
        if kind == "ForStatement":
            init = node["init"]
            if isinstance(init, dict):
                init = self.variables(init, "variableType")
            else:
                init = [self.expression_statement(value) for value in init]
            condition = [] if node["condition"] is None else [self.expression(node["condition"])]
            update = [self.expression_statement(value) for value in node["update"]]
            return same(node, "FOR_LOOP", [*init, *condition, *update, self.statement(node["body"])])
        if kind == "EnhancedForStatement":
            return same(node, "ENHANCED_FOR_LOOP", [self.parameter(node["variable"]), self.expression(node["iterable"]),
                                                    self.statement(node["body"])])
        if kind == "LabeledStatement":
            if node["nameRange"][0] != node["range"][0]:
                self.problem("range", node, "does not start with the label")
            return same(node, "LABELED_STATEMENT", [self.statement(node["body"])], name=node["label"])
        if kind in ("ReturnStatement", "ThrowStatement", "YieldStatement"):
            value = [] if node["expression"] is None else [self.expression(node["expression"])]
            return same(node, kind.removesuffix("Statement").upper(), value)
        if kind in ("BreakStatement", "ContinueStatement", "EmptyStatement"):
            return same(node, {"Empty": "EMPTY_STATEMENT"}.get(kind[:5], kind.removesuffix("Statement").upper()))
        if kind == "AssertStatement":
            detail = [] if node["detail"] is None else [self.expression(node["detail"])]
            return same(node, "ASSERT", [self.expression(node["condition"]), *detail])
        if kind == "SynchronizedStatement":
            return same(node, "SYNCHRONIZED", [self.condition(node["monitor"]), self.statement(node["body"])])
        if kind == "TryStatement":
            return self.try_statement(node)
        if kind == "SwitchStatement":
            return self.switch(node, "SWITCH")
        if kind == "ConstructorInvocation":
            return self.constructor_invocation(node)
        return self.declaration(node)

    def expression_statement(self, node):
        tree = self.expression(node)
        return Node("EXPRESSION_STATEMENT", tree.start, tree.end, [tree], "statement of an expression")

    def try_statement(self, node):
        resources = []
        for resource in node["resources"]:
            end = resource["range"][1]
            i = self.next(end)
            stop = self.ends[i] if self.values[i] == ";" else end
            if resource["type"] == "LocalVariableDeclaration":
                tree, = self.variables(resource, "variableType")
            else:
                tree = self.expression(resource)
            if stop != end:
                tree.end, tree.rule = stop, "separator"
            resources.append(tree)
        catches = [self.same(clause, "CATCH", [self.catch_parameter(clause["parameter"]), self.statement(clause["body"])])
                   for clause in node["catches"]]
        cleanup = [] if node["finally"] is None else [self.statement(node["finally"])]
        return self.same(node, "TRY", [*resources, self.statement(node["body"]), *catches, *cleanup])

    def switch(self, node, kind):
        body = node["body"]
        condition = self.condition(node["selector"])
        self.own(body, self.starts[self.next(condition.end)], node["range"][1], "braces of the switch")
        if self.raw_at(body["range"][0]) != "{":
            self.problem("range", body, "does not start at the brace")
        cases = []
        for entry in body["entries"]:
            if entry["type"] == "SwitchRule":
                labels, end = self.label(entry["label"])
                self.after(end, "->")
                value = entry["body"]
                if value["type"] == "Block":
                    content = self.statement(value)
                elif value["type"] == "ThrowStatement":
                    content = self.statement(value)
                else:
                    content = self.expression(value)
                    if kind == "SWITCH":
                        content = Node("EXPRESSION_STATEMENT", content.start, self.after(value["range"][1], ";"), [content],
                                       "expression with its `;`")
                cases.append(self.same(entry, "CASE", [*labels, content]))
                continue
            group = []
            for i, label in enumerate(entry["labels"]):
                labels, end = self.label(label)
                colon = self.after(end, ":")
                statements = self.statements(entry["statements"]) if i == len(entry["labels"]) - 1 else []
                group.append(Node("CASE", label["range"][0], statements[-1].end if statements else colon,
                                  [*labels, *statements], "one per label"))
            self.own(entry, group[0].start, group[-1].end, "CASE: from the first label to the last statement")
            cases += group
        return self.same(node, kind, [condition, *cases])

    def label(self, node):
        start = node["range"][0]
        if node["type"] == "DefaultLabel":
            return [self.same(node, "DEFAULT_CASE_LABEL")], node["range"][1]
        if self.raw_at(start) != "case":
            self.problem("range", node, "does not start at `case`")
        if node["type"] == "CaseConstants":
            labels = []
            for value in node["values"]:
                tree = self.expression(value)
                labels.append(Node("CONSTANT_CASE_LABEL", tree.start, tree.end, [tree], "label of a constant"))
            end = labels[-1].end
            if node["includesDefault"]:
                last = self.next(self.after(end, ","))
                end = self.after(self.starts[last], "default")
                labels.append(Node("DEFAULT_CASE_LABEL", self.starts[last], end, rule="`default` after `null`"))
        else:
            tree = self.pattern(node["pattern"])
            labels, end = [Node("PATTERN_CASE_LABEL", tree.start, tree.end, [tree], "label of a pattern")], tree.end
            if node["guard"] is not None:
                labels.append(self.expression(node["guard"]))
                end = node["guard"]["range"][1]
        self.own(node, start, end, "from `case` to the last label or guard")
        return labels, end

    def pattern(self, node):
        if node["type"] == "TypePattern":
            return self.same(node, "BINDING_PATTERN", [self.parameter(node["variable"])])
        return self.same(node, "DECONSTRUCTION_PATTERN", [self.type(node["recordType"]), *map(self.pattern, node["components"])])

    def constructor_invocation(self, node):
        place = node["ranges"]["target"][0]
        types = [self.type(value) for value in node.get("typeArguments", [])]
        target = Node("IDENTIFIER", *place, rule="field")
        if types and "qualifier" not in node:
            target = Node("IDENTIFIER", self.before(types[0].start, "<"), place[1], rule="type arguments first")
        if "qualifier" in node:
            qualifier = self.expression(node["qualifier"])
            target = Node("MEMBER_SELECT", qualifier.start, place[1], [qualifier], "field")
        arguments = [self.expression(value) for value in node["arguments"]]
        end = node["range"][1]
        call = Node("METHOD_INVOCATION", target.start, self.ends[self.previous(end) - 1], [*types, target, *arguments],
                    "without the `;`")
        self.after(call.end, ";")
        return self.same(node, "EXPRESSION_STATEMENT", [call])

    # -- expressions

    def expression(self, node):
        kind = node["type"]
        same = self.same
        if kind == "NameExpression":
            tree = self.name_of(node)
            self.own(node, tree.start, tree.end, f"{tree.kind}: same")
            return tree
        if kind == "Literal":
            return same(node, root_kind(node))
        if kind in ("BinaryExpression", "AssignmentExpression"):
            return same(node, root_kind(node), [self.expression(node["left"]), self.expression(node["right"])])
        if kind == "UnaryExpression":
            operand, tag = node["operand"], root_kind(node)
            if tag.endswith("LITERAL"):
                self.own(operand, self.starts[self.next(node["range"][0]) + 1], node["range"][1], "literal inside `-1`")
                return same(node, tag, rule="`-` and the number")
            return same(node, tag, [self.expression(operand)])
        if kind == "MethodInvocation":
            types = [self.type(value) for value in node.get("typeArguments", [])]
            if node["receiver"] is None:
                select = self.name_of(node)
            else:
                select = self.select(node, node["receiver"])
            return same(node, "METHOD_INVOCATION", [*types, select, *map(self.expression, node["arguments"])])
        if kind == "MemberAccess":
            tree = self.select(node, node["receiver"])
            self.own(node, tree.start, tree.end, "MEMBER_SELECT: same")
            return tree
        if kind in ("ThisExpression", "SuperExpression"):
            if node.get("qualifier"):
                return same(node, "MEMBER_SELECT", [self.qualified(self.places(node, "qualifier"))])
            return same(node, "IDENTIFIER")
        if kind == "ParenthesizedExpression":
            return same(node, "PARENTHESIZED", [self.expression(node["expression"])])
        if kind == "ConditionalExpression":
            return same(node, "CONDITIONAL_EXPRESSION", [self.expression(node[f]) for f in ("condition", "then", "else")])
        if kind == "ArrayAccess":
            return same(node, "ARRAY_ACCESS", [self.expression(node["array"]), self.expression(node["index"])])
        if kind == "NewClass":
            return self.new_class(node)
        if kind == "NewArray":
            return self.new_array(node)
        if kind in ("ArrayInitializer", "ElementValueArrayInitializer"):
            return same(node, "NEW_ARRAY", map(self.value, node["values"]))
        if kind == "LambdaExpression":
            body = self.statement(node["body"]) if node["body"]["type"] == "Block" else self.expression(node["body"])
            return same(node, "LAMBDA_EXPRESSION", [*(self.parameter(p, True) for p in node["parameters"]), body])
        if kind == "MethodReference":
            return self.method_reference(node)
        if kind == "ClassLiteral":
            tree = self.dimensions(self.type(node["name"], self.places(node, "name")), node)
            return same(node, "MEMBER_SELECT", [tree])
        if kind == "CastExpression":
            return self.cast(node)
        if kind == "InstanceOfExpression":
            test = node["test"]
            test = self.type(test) if test["type"] == "Type" else self.pattern(test)
            return same(node, "INSTANCE_OF", [self.expression(node["operand"]), test])
        if kind == "SwitchExpression":
            return self.switch(node, "SWITCH_EXPRESSION")
        raise ValueError(f"no rule for {kind}")

    def select(self, node, receiver):
        tree = self.expression(receiver)
        return Node("MEMBER_SELECT", tree.start, self.places(node, "name")[0][1], [tree], "field")

    def cast(self, node):
        target = node["target"]
        if target["type"] == "IntersectionType":
            bounds = self.types(target, "bounds")
            self.own(target, bounds[0].start, bounds[-1].end, "INTERSECTION_TYPE without the `(`")
            tree = Node("INTERSECTION_TYPE", node["range"][0], bounds[-1].end, bounds, "intersection")
        else:
            tree = self.type(target)
        return self.same(node, "TYPE_CAST", [tree, self.expression(node["operand"])])

    def new_class(self, node):
        enclosing = [self.expression(node["qualifier"])] if "qualifier" in node else []
        value = node["name"]
        diamond = node.get("ranges", {}).get("diamond")
        if bool(diamond) != bool(node.get("diamond")):
            self.problem("field", node, "diamond without a range")
        if isinstance(value, str):
            tree = self.type(value, self.places(node, "name"))
        else:
            tree = self.type(value, diamond=diamond)
        if diamond:
            if self.after(self.after(diamond[0], "<"), ">") != diamond[1]:
                self.problem("range", node, "diamond is not `<>`")
            tree = Node("PARAMETERIZED_TYPE", tree.start, diamond[1], [tree], "field")
        types = [self.type(value) for value in node.get("constructorTypeArguments", [])]
        body = []
        if "members" in node:
            body = [Node("CLASS", *self.class_body(node), [self.modifiers({}), *self.members(node["members"], ())], "field")]
        return self.same(node, "NEW_CLASS", [*enclosing, tree, *types, *map(self.expression, node["arguments"]), *body])

    def new_array(self, node):
        dimensions = node["dimensions"]
        places = []
        sized, annotations, unsized = [], [], []
        for dimension in dimensions:
            own = self.annotations(dimension["annotations"], "TYPE_ANNOTATION")
            opening = self.next(own[-1].end if own else dimension["range"][0])
            start = own[0].start if own else self.starts[opening]
            if self.values[opening] != "[":
                self.problem("range", dimension, "does not start at the bracket")
            if dimension["size"] is None:
                end = self.after(self.ends[opening], "]")
                places.append([self.starts[opening], end])
                unsized.append(own)
            else:
                sized.append(self.expression(dimension["size"]))
                annotations += own
                end = self.after(dimension["size"]["range"][1], "]")
            self.own(dimension, start, end, "Orion only: one pair of brackets")
        tree = self.type(node["elementType"], (node.get("ranges", {}).get("elementType")))
        values = []
        if node["initializer"] is not None:
            initializer = node["initializer"]
            self.own(initializer, self.starts[self.next(places[-1][1])], node["range"][1], "the braces of NEW_ARRAY")
            values = [self.value(value) for value in initializer["values"]]
            annotations = unsized.pop(0)
            places.pop(0)
        for i in reversed(range(len(places))):
            tree = Node("ARRAY_TYPE", tree.start, places[-1][1], [tree], "dimension")
            tree = self.annotated(tree, unsized[i])
        return self.same(node, "NEW_ARRAY", [tree, *sized, *values, *annotations])

    def method_reference(self, node):
        qualifier = node["qualifier"]
        types = [self.type(value) for value in node["typeArguments"]]
        if self.places(node, "name")[0][1] != node["range"][1]:
            self.problem("range", node, "does not end with the name")
        if qualifier["type"] != "Type":
            return self.same(node, "MEMBER_REFERENCE", [self.expression(qualifier), *types])
        if not qualifier.get("annotations"):
            return self.same(node, "MEMBER_REFERENCE", [self.type(qualifier), *types])
        annotations = self.annotations(qualifier["annotations"], "TYPE_ANNOTATION")
        plain = {k: v for k, v in qualifier.items() if k != "annotations"}
        plain["range"] = [self.starts[self.next(annotations[-1].end)], qualifier["range"][1]]
        self.keep = [*getattr(self, "keep", []), plain]
        tree = self.type(plain)
        self.own(qualifier, annotations[0].start, tree.end, "the annotations and the type")
        self.own(node, annotations[0].start, node["range"][1], "MEMBER_REFERENCE with its annotations")
        inner = tree.start
        tree = self.annotated(tree, annotations)
        tree.end, tree.rule = node["range"][1], "annotated qualifier"
        return Node("MEMBER_REFERENCE", inner, node["range"][1], [tree, *types], "annotated reference")

    # -- the unit

    def unit(self):
        tree = self.tree
        children = []
        package, module = tree["package"], tree["module"]
        if package is not None:
            children.append(self.same(package, "PACKAGE", [*self.annotations(package["annotations"]), self.name_of(package)],
                                      doc=True))
        for node in tree["imports"]:
            name = self.name_of(node)
            if node["onDemand"]:
                name = Node("MEMBER_SELECT", name.start, node["ranges"]["onDemand"][1], [name], "field")
            children.append(self.same(node, "IMPORT", [name]))
        declarations = tree["declarations"]
        stray = all(node["type"] == "EmptyDeclaration" for node in declarations)
        first = True
        for node in declarations:
            if node["type"] != "EmptyDeclaration":
                children.append(self.declaration(node))
                first = False
            elif stray:
                self.semicolon(node, "Orion only: `;` and no declaration (javac drops it)")
            elif first:
                self.semicolon(node, "EMPTY_STATEMENT: stray semicolon")
                i = self.previous(node["range"][0])
                children.append(Node("EMPTY_STATEMENT", node["range"][0], self.ends[i] if i >= 0 else 0, rule="stray semicolon"))
            else:
                self.semicolon(node, "EMPTY_STATEMENT: same")
                children.append(Node("EMPTY_STATEMENT", *node["range"], rule="node"))
        if module is not None:
            start, end = module["range"]
            if end != self.ends[-1]:
                self.problem("range", module, "does not end with the last token")
            if module["open"] and not module["annotations"]:
                if self.raw_at(start) != "open":
                    self.problem("range", module, "does not start at `open`")
                start = self.starts[self.next(start) + 1]
            self.use(module, "MODULE: without `open`, to the end of the file")
            last = self.end_of_input()
            children.append(Node("MODULE", start, last, [*self.annotations(module["annotations"]), self.name_of(module),
                                                        *map(self.directive, module["directives"])],
                                 "node" if module["range"] == [start, last] else "module",
                                 doc=module.get("docRange")))
        self.use(tree, "COMPILATION_UNIT: first to last token")
        if self.starts:
            if tree["range"] != [self.starts[0], self.ends[-1]]:
                self.problem("range", tree, "is not the first to the last token")
            last = children[-1].end if children else self.ends[-1]
            return Node("COMPILATION_UNIT", tree["range"][0], last, children,
                        "node" if last == tree["range"][1] else "unit end", doc=tree.get("docRange"))
        if tree["range"] != [self.units[-1]] * 2:
            self.problem("range", tree, "is not the end of a file without tokens")
        return Node("COMPILATION_UNIT", tree["range"][0], 0, [], "unit end", doc=tree.get("docRange"))

    def end_of_input(self):
        """The end of the file, or the Ctrl-Z javac takes for it (JLS 3.5)."""
        at = self.text.at(self.ends[-1])
        rest = re.match(r"(?:[ \t\f\r\n]|/\*(?:[^*]|\*(?!/))*\*/|//[^\r\n]*(?:[\r\n]|\Z))*(\x1a|\\u+001[aA])?", self.raw[at:])
        return self.units[-1] if rest[1] is None else self.units[at + rest.start(1)]

    def directive(self, node):
        kind = node["type"]
        field = {"Exports": "targets", "Opens": "targets", "Provides": "implementations"}.get(kind)
        names = [self.qualified(place) for place in self.places(node, field) or []] if field else []
        if field and len(names) != len(node[field]):
            self.problem("field", node, f"{field} without ranges")
        return self.same(node, kind.upper(), [self.name_of(node), *names])


# -- checks of the ranges against the file itself

POSITION_LISTS = {"extends", "implements", "permits", "throws", "types", "bounds", "targets", "implementations", "modifiers",
                  "annotations"}
SPANS = {"members": "{}", "body": "{}", "diamond": "<>", "variadic": "...", "onDemand": "*", "static": "static", "open": "open"}

BRACKETS = {"members", "body", "diamond"}


def dicts(tree):
    stack = [tree]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            yield value
            stack.extend(v for k, v in value.items() if k not in ("range", "loc", "nameRange", "ranges", "docRange"))
        elif isinstance(value, list):
            stack.extend(value)


class Text:
    """Reads names back from the file, and works out lines and columns without the parser's tables."""

    def __init__(self, raw):
        self.raw = raw
        self.index = {}
        at = 0
        self.wide = raw and max(raw) > "\uffff"
        if self.wide:
            for i, c in enumerate(raw):
                self.index[at] = i
                at += 1 + (c > "\uffff")
            self.index[at] = len(raw)
        lines, line, start, i = [], 1, 0, 0
        self.lines = lines               # (first index, line)
        lines.append(0)
        while i < len(raw):
            c = raw[i]
            i += 1
            if c == "\r" and raw[i:i+1] == "\n":
                i += 1
            if c in "\r\n":
                lines.append(i)

    def at(self, offset):
        return self.index[offset] if self.wide else offset

    def name(self, span):
        text = self.raw[self.at(span[0]):self.at(span[1])]
        if "\\" in text:
            text = re.sub(r"\\u+([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text)
            text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")
        if not text.isalnum():
            text = "".join(c for c in text if not ignorable(c))
        return text

    def place(self, index):
        line = bisect_right(self.lines, index)
        return line, index - self.lines[line-1] + 1


def check_text(raw, tree, problems, counts):
    text = Text(raw)

    def names(node, what, spans, value):
        found = ".".join(text.name(span) for span in spans)
        counts["names read back"] += len(spans)
        if found != value or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            problems.append(f"text: {node.get('type')} {node['range']} {what}: {found!r} for {value!r}")

    for node in dicts(tree):
        counts["Orion nodes"] += 1
        span, loc = node.get("range"), node.get("loc")
        if span is None or loc is None:
            problems.append(f"missing: {node.get('type')} has no position")
            counts["Orion nodes without position"] += 1
            continue
        start, end = text.at(span[0]), text.at(span[1])
        line, col = text.place(start)
        end_line, end_col = text.place(max(start, end - 1))
        if loc != {"line": line, "col": col, "end_line": end_line, "end_col": end_col}:
            problems.append(f"loc: {node.get('type')} {span}: {loc}")
        if "name" in node and "nameRange" in node and node.get("type") not in (
                "ReceiverParameter", "ImportDeclaration", "PackageDeclaration", "ModuleDeclaration"):
            names(node, "nameRange", [node["nameRange"]], node["name"])
        if node.get("type") == "LabeledStatement":
            names(node, "nameRange", [node["nameRange"]], node["label"])
        if node.get("type") in _NAMED and "nameRange" not in node:
            problems.append(f"missing: {node['type']} {span} has no nameRange")
        for field, places in node.get("ranges", {}).items():
            value = node.get(field)
            if field in SPANS:
                got = text.raw[text.at(places[0]):text.at(places[1])]
                wanted = SPANS[field]
                if not (_opens(text, places, wanted) if field in BRACKETS else text.name(places) == wanted and value):
                    problems.append(f"text: {node.get('type')} {span} {field}: {got[:20]!r}")
            elif field == "dimensions":
                if len(places) != value or not all(_opens(text, place, "[]") for place in places):
                    problems.append(f"text: {node.get('type')} {span} dimensions {places}")
            elif field in POSITION_LISTS:
                for item, place in zip(value, places, strict=True):
                    if place is not None:
                        spelled = [place[0]] if item == "non-sealed" else place
                        names(node, field, spelled, item)
            else:
                names(node, field, places, value)
        for field in ("name", "label", "qualifier", "target", "elementType", "returnType"):
            if isinstance(node.get(field), str) and field not in node.get("ranges", {}) and "nameRange" not in node:
                problems.append(f"missing: {node.get('type')} {span} has no range for {field}")
        for field in ("static", "open", "variadic", "onDemand", "diamond"):
            if node.get(field) is True and field not in node.get("ranges", {}):
                problems.append(f"missing: {node.get('type')} {span} has no range for {field}")
        for field in POSITION_LISTS:
            if field not in node.get("ranges", {}) and any(isinstance(item, str) for item in node.get(field) or ()):
                problems.append(f"missing: {node.get('type')} {span} has no ranges for {field}")
        if "nameRange" in node and node.get("type") in ("ImportDeclaration", "PackageDeclaration", "ModuleDeclaration"):
            places = node.get("ranges", {}).get("name", [[None, None]])
            if node["nameRange"] != [places[0][0], places[-1][1]]:
                problems.append(f"range: {node['type']} {span}: nameRange")
        if "docRange" in node:
            counts["doc comments"] += 1
            comment = text.raw[text.at(node["docRange"][0]):text.at(node["docRange"][1])]
            if "\\" in comment:
                comment = JavaSource(comment).text
            if not comment.startswith("/**") or not comment.endswith("*/") or "*/" in comment[3:-2]:
                problems.append(f"text: {node['type']} {span} docRange: {comment[:20]!r}")


_NAMED = frozenset("""ClassDeclaration InterfaceDeclaration EnumDeclaration RecordDeclaration AnnotationInterfaceDeclaration
MethodDeclaration ConstructorDeclaration CompactConstructorDeclaration AnnotationElement VariableDeclarator Parameter
InferredParameter RecordComponent CatchParameter ReceiverParameter TypeParameter LabeledStatement EnumConstant
PackageDeclaration ImportDeclaration ModuleDeclaration""".split())


def _opens(text, span, pair):
    """Do the first and the last character of a range make this pair of brackets?"""
    raw = text.raw[text.at(span[0]):text.at(span[1])]
    first, last = re.match(ESCAPED, raw), re.search(ESCAPED + r"\Z", raw[-20:])
    return first is not None and last is not None and [
        chr(int(m[1], 16)) if m[1] else m[0] for m in (first, last)] == list(pair)


ESCAPED = r"(?s:\\u+([0-9a-fA-F]{4})|.)"


# -- comparison

def flatten(root):
    stack = [(0, root)]
    while stack:
        depth, node = stack.pop()
        yield depth, node
        stack.extend((depth + 1, child) for child in reversed(node.children))


def compare(raw, tree, reference):
    """Problems and counts of one accepted file.  `reference`: the oracle's rows."""
    problems, counts = [], Counter()
    try:
        check_text(raw, tree, problems, counts)
    except (KeyError, IndexError, TypeError, ValueError) as error:
        return [*problems, f"text: {type(error).__name__} {error}"], counts
    if counts["Orion nodes without position"]:
        return problems, counts
    projection = Projection(raw, tree)
    try:
        root = projection.unit()
    except (KeyError, IndexError, TypeError) as error:
        return [*problems, *projection.problems, f"rule: {type(error).__name__} {error}"], counts
    problems += projection.problems
    for node in dicts(tree):
        if id(node) not in projection.used:
            problems.append(f"rule: {node.get('type')} {node['range']} is used by no rule")
    for (kind, rule), n in projection.rules.items():
        counts[f"rule\t{kind}\t{rule}"] += n
    expected = list(flatten(root))
    counts["javac nodes"] += len(reference)
    text = Text(raw)
    plain = not text.wide and "\t" not in raw
    if len(expected) != len(reference):
        problems.append(f"tree: {len(expected)} nodes expected, javac has {len(reference)}")
    for (depth, node), row in zip(expected, reference):
        start = None if row[2] == "-" else int(row[2])
        end = None if row[3] == "-" else int(row[3])
        if (depth, node.kind) != (int(row[0]), row[1]):
            problems.append(f"tree: expected {node.kind} {node.start, node.end} at depth {depth}, "
                            f"javac {row[1]} {start, end} at {row[0]} ({node.rule})")
            break
        if (node.start, node.end) != (start, end):
            problems.append(f"javac: {node.kind} ({node.rule}): expected {[node.start, node.end]}, javac {[start, end]}")
        else:
            counts["javac nodes with the predicted range"] += 1
        counts[f"javac\t{node.rule}\t{node.kind}"] += 1
        if node.rule not in RULES and node.rule not in EXCLUDED and node.rule not in QUIRKS:
            problems.append(f"rule: {node.kind} {[start, end]}: {node.rule!r} is not declared")
        if row[7] != node.name:
            problems.append(f"name: {node.kind} {[start, end]}: expected {node.name!r}, javac {row[7]!r}")
        if node.pos is not None and node.pos != int(row[6]):
            problems.append(f"pos: {node.kind} {[start, end]}: expected {node.pos}, javac {row[6]}")
        doc = row[8]
        if doc != ("-" if node.doc is None else f"{node.doc[0]}:{node.doc[1]}"):
            problems.append(f"doc: {node.kind} {[start, end]}: expected {node.doc}, javac {doc}")
        if plain and start is not None and start < len(raw):
            line, col = text.place(start)
            if row[4] != f"{line}:{col}":
                problems.append(f"loc: {node.kind} {[start, end]}: {line}:{col}, javac {row[4]}")
    return problems, counts


def oracle(jdk, classes, paths):
    """{path: None if rejected, else rows}"""
    # (javac walks long chains of `+` recursively)
    command = [jdk / "bin/java", "-Xss512m", *EXPORTS, "-cp", classes, "JavaPositionOracle", "--names", *paths]
    output = subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode("utf-8")
    result, rows = {}, None
    for line in output.split("\n"):
        row = line.split("\t")
        if row[0] == "file":
            rows = [] if row[2] == "accepted" else None
            result[row[1]] = rows
        elif rows is not None and len(row) > 1:
            rows.append(row)
    return result


def check_files(jdk, classes, paths):
    """(problems by path, counts) of files both sides are expected to accept."""
    references = oracle(jdk, classes, paths)
    problems, counts = {}, Counter()
    pipeline = JavaPipeline(positions=True)
    for path in paths:
        counts["files"] += 1
        reference = references.pop(str(path))
        result = pipeline.analyze_file(path)
        if reference is None or not result.success:
            if reference is None and not result.success:
                counts["files both reject"] += 1
            else:
                counts["files one side rejects"] += 1
                counts[f"one side rejects\t{path.name}\t{'javac' if reference is None else 'Orion'}"] += 1
            continue
        counts["files compared"] += 1
        found, more = compare(pipeline.preprocess_file(path), result.ast, reference)
        counts.update(more)
        if found:
            problems[str(path)] = found
    return problems, counts


# -- mutations: a wrong position anywhere has to be found

POSITION_KEYS = ("range", "nameRange", "docRange")


def mutants_of(tree, seen):
    """(what, undo) after changing one place of a tree: the first of each kind of place not in `seen`."""
    def moves(span):
        yield "start + 1", [span[0] + 1, span[1]]
        yield "end + 1", [span[0], span[1] + 1]
        yield "end - 1", [span[0], span[1] - 1]
        if span[0]:
            yield "start - 1", [span[0] - 1, span[1]]
        yield "swapped", [span[1], span[0]]

    def spans(value):
        if isinstance(value, list) and value and isinstance(value[0], int):
            yield value
        elif isinstance(value, list):
            for item in value:
                yield from spans(item)

    for node in list(dicts(tree)):
        kind = node.get("type") or ("Segment" if "arguments" in node else "ElementPair")
        places = [(f"{kind}.{key}", node[key]) for key in POSITION_KEYS if key in node]
        for field, value in node.get("ranges", {}).items():
            places += [(f"{kind}.ranges.{field}", span) for span in spans(value)][:1]
            places += [(f"{kind}.ranges.{field} (last)", span) for span in spans(value)][-1:]
        for place, span in places:
            old = list(span)
            for move, new in moves(old):
                if (place, move) in seen or new == old:
                    continue
                seen.add((place, move))
                span[:] = new
                yield f"{place}: {move}"
                span[:] = old
        for key in node["loc"]:
            if (kind, key) not in seen:
                seen.add((kind, key))
                node["loc"][key] += 1
                yield f"{kind}.loc.{key}: + 1"
                node["loc"][key] -= 1
        for field in list(node.get("ranges", {})):
            if (kind, field, "dropped") not in seen:
                seen.add((kind, field, "dropped"))
                old = node["ranges"].pop(field)
                yield f"{kind}.ranges.{field}: dropped"
                node["ranges"][field] = old
        for key in (*POSITION_KEYS, "ranges"):
            if key in node and (kind, key, "dropped") not in seen:
                seen.add((kind, key, "dropped"))
                old = node.pop(key)
                yield f"{kind}.{key}: dropped"
                node[key] = old


# (name, file, text, replacement): the parser itself made wrong
SOURCE_MUTANTS = [
    ("end of a split `>>`", "pipeline", "token.endlexpos = rest.lexpos", "pass"),
    ("end of `[]`", "pipeline", "token.endlexpos = following.endlexpos", "pass"),
    ("end of `non-sealed`", "pipeline", "token.endlexpos = sealed.endlexpos", "pass"),
    ("code points for UTF-16", "positions", 'if raw and max(raw) > "\\uffff":', "if False:"),
    ("columns from 0", "positions", '"col": start - starts[line-1] + 1', '"col": start - starts[line-1]'),
    ("end column behind the end", "positions", "span[0], span[1] - 1\n", "span[0], span[1]\n"),
    ("`;` of a local variable", "positions", "self.widen(p.slice[2].value, p.slice[3].span[1])", "pass"),
    ("merged switch groups", "positions", "self.widen(value[-1], p.slice[2].span[1])", "pass"),
    ("end at the first symbol", "positions", "end = symbols[i].span[1]", "end = symbols[1].span[1] if symbols[1].span else symbols[i].span[1]"),
    ("start at the last symbol", "positions", "start = symbol.span[0]\n                break", "start = symbol.span[0]"),
    ("copies lose their ranges", "positions", "        if id(old) in self.fields:\n", "        if False:\n"),
    ("copies lose their names", "positions", "        if id(old) in self.names:\n", "        if False:\n"),
    ("segments without type arguments", "positions", "self.widen(segment, end)", "pass"),
    ("`super` with its member", "positions", "s[3 if qualified else 1]", "s[-1]"),
    ("outer instance with `.new`", "positions", "        if len(s) > 2 and s[1].type == \"name\":\n            self.name_node(value, s[1])",
     "        if len(s) > 2 and s[1].type == \"name\":\n            self.put(value, \"name\", s[1].at)"),
    ("body of an anonymous class", "positions", "self.widen(value, s[4].span[1])", "pass"),
    ("`throw` of a switch rule", "positions", "_join(s[3], s[5])", "_join(s[1], s[5])"),
    ("number after a minus", "positions", 'self.node(value["operand"], s[2].span)', 'self.node(value["operand"], _join(s[1], s[2]))'),
    ("lambda parameter", "positions", "self.node(value[-1], span)", "self.node(value[-1], (span[0], span[1] + 1))"),
    ("annotated type of instanceof", "positions", 'self.node(value["test"], _join(s[3], s[4]))', 'self.node(value["test"], s[4].span)'),
    ("first doc comment instead of the last", "lexer", 's.startswith("*", start + 2)', 'doc is None and s.startswith("*", start + 2)'),
    ("every comment is a doc comment", "lexer", 'if s.startswith("*", start + 2):', "if True:"),
    ("doc comment of the unit", "positions", 'if tree["imports"] or not types:', "if not types:"),
    ("unit is the whole file", "positions", "(tree, source.first, source.last)", "(tree, 0, end)"),
    ("only LF ends a line", "lexer", 'self.line_starts = [0, *(m.end() for m in _NEWLINE.finditer(source))]',
     'self.line_starts = [0, *(i + 1 for i, c in enumerate(source) if c == "\\n")]'),
    ("offsets of the translated text", "lexer", "token.lexpos = self.offsets[start]", "token.lexpos = start"),
    ("name of a qualified name's last part only", "positions", "(*s[1].at, s[3].span)", "(s[3].span,)"),
    ("modifiers shifted by one item", "positions", "s[1].at.append(_places(s[-1]))", "s[1].at.insert(0, _places(s[-1]))"),
]


def mutated_pipeline(name, old, new):
    """The pipeline class of a copy of the package with one text replaced."""
    folder = ROOT / "src/orionparser/languages/java"
    text = (folder / f"{name}.py").read_text()
    if text.count(old) != 1:
        raise ValueError(f"mutant: {old!r} is {text.count(old)} times in {name}.py")
    package = "orionparser.languages.java_mutant"
    for module in [module for module in sys.modules if module.startswith(package)]:
        del sys.modules[module]
    with tempfile.TemporaryDirectory() as directory:
        for path in folder.iterdir():
            if path.is_file():
                (Path(directory) / path.name).write_bytes(path.read_bytes())
        (Path(directory) / f"{name}.py").write_text(text.replace(old, new))
        spec = importlib.util.spec_from_file_location(package, Path(directory) / "__init__.py",
                                                      submodule_search_locations=[directory])
        module = importlib.util.module_from_spec(spec)
        sys.modules[package] = module
        spec.loader.exec_module(module)
        return importlib.import_module(package + ".pipeline").JavaPipeline


def check_mutations(paths, references):
    """(number of mutants, those not found)"""
    undetected, seen, total = [], set(), 0
    pipeline = JavaPipeline(positions=True)
    files = [(path, pipeline.preprocess_file(path), references[str(path)]) for path in paths]
    files = [(path, raw, rows) for path, raw, rows in files if rows is not None]
    for path, raw, rows in files:
        tree = pipeline.parse(raw)
        for mutant in mutants_of(tree, seen):
            total += 1
            if not compare(raw, tree, rows)[0]:
                undetected.append(f"{path.name}: {mutant}")
        if compare(raw, tree, rows)[0]:
            raise ValueError(f"{path.name}: not restored after the mutations")
    print(f"{total} places changed in the finished trees, {len(undetected)} not found", flush=True)
    for name, module, old, new in SOURCE_MUTANTS:
        mutant = mutated_pipeline(module, old, new)(positions=True)
        hits = 0
        for path, raw, rows in files:
            try:
                hits += bool(compare(raw, mutant.parse(raw), rows)[0])
            except Exception as error:      # a mutant may break the parser or the projection altogether
                hits += 1
        total += 1
        print(f"  mutant {name!r}: found in {hits} files", flush=True)
        if not hits:
            undetected.append(name)
    print(f"{total} mutations, {len(undetected)} not found")
    return undetected


# -- running

def fingerprint():
    digest = hashlib.sha256()
    for path in [*sorted((ROOT / "src/orionparser/languages/java").glob("*.*")), Path(__file__),
                 ROOT / "tools/conformance/check_java_modules.py", ROOT / "tools/conformance/JavaPositionOracle.java"]:
        digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


def run_bundle(job):
    jdk, classes, archive, names = job
    with tempfile.TemporaryDirectory() as directory, ZipFile(archive) as sources:
        paths = []
        for name in names:
            path = Path(directory) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(sources.read(name))
            paths.append(path)
        problems, counts = check_files(jdk, classes, paths)
        return {str(Path(path).relative_to(directory)): found[:5] for path, found in problems.items()}, dict(counts)


def check_archive(args, classes):
    archive = source_archive(args.jdk, args.source_zip)
    with ZipFile(archive) as sources:
        names = sorted(name for name in sources.namelist() if name.endswith(".java"))[::args.sample or 1]
    header = {"fingerprint": fingerprint(), "files": len(names), "bundle": args.bundle}
    done = {}
    if args.state and args.state.exists():
        lines = [json.loads(line) for line in args.state.read_text().splitlines(keepends=True) if line.endswith("\n")]
        if lines and lines[0] != header:
            raise SystemExit(f"{args.state} is from another version of the parser or the check: {lines[0]}")
        done = {line["start"]: line for line in lines[1:]}
        args.state.write_text("".join(json.dumps(line) + "\n" for line in lines or [header]))
    elif args.state:
        args.state.write_text(json.dumps(header) + "\n")
    starts = [start for start in range(0, len(names), args.bundle) if start not in done]
    jobs = [(args.jdk, classes, archive, names[start:start+args.bundle]) for start in starts]
    with ProcessPoolExecutor(args.jobs) as pool:
        for start, (problems, counts) in zip(starts, pool.map(run_bundle, jobs)):
            done[start] = {"start": start, "problems": problems, "counts": counts}
            if args.state:
                with args.state.open("a") as stream:
                    stream.write(json.dumps(done[start]) + "\n")
    problems, counts = {}, Counter()
    for start in sorted(done):
        problems.update(done[start]["problems"])
        counts.update(done[start]["counts"])
    return problems, counts


def report(title, problems, counts, tables):
    print(f"== {title}")
    for what in ("files", "files compared", "files both reject", "files one side rejects", "Orion nodes",
                 "Orion nodes without position", "javac nodes", "javac nodes with the predicted range", "names read back",
                 "doc comments"):
        print(f"{counts[what]:10} {what}")
    for key, n in sorted(counts.items()):
        if key.startswith("one side rejects"):
            _, name, side = key.split("\t")
            print(f"           only {side} rejects {name}")
    if tables:
        rules, kinds = Counter(), {}
        for key, n in counts.items():
            if key.startswith("javac\t"):
                _, rule, kind = key.split("\t")
                rules[rule] += n
                kinds.setdefault(rule, Counter())[kind] += n
        for name, table in (("rules", RULES), ("quirks of javac", QUIRKS), ("excluded: no Orion node", EXCLUDED)):
            print(f"-- {name}")
            for rule in table:
                print(f"{rules[rule]:10} {rule}: " + ", ".join(f"{k} {n}" for k, n in kinds.get(rule, Counter()).most_common()))
        print("-- Orion nodes: type, rule, count")
        for key, n in sorted(counts.items()):
            if key.startswith("rule\t"):
                _, kind, rule = key.split("\t")
                print(f"{n:10} {kind}: {rule}")
    print(f"{sum(map(len, problems.values())):10} differences in {len(problems)} files")
    for path, found in list(problems.items())[:20]:
        print(path, *found[:5], sep="\n    ")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jdk", type=Path, default=ROOT / ".venv/toolchains/jdk-21.0.2")
    cli.add_argument("--source-zip", type=Path, help="pinned OpenJDK source archive for an alternate JDK installation")
    cli.add_argument("--langtools", type=Path, help="the pinned langtools inputs of check_java_public.py")
    cli.add_argument("--all", action="store_true")
    cli.add_argument("--sample", type=int, help="every Nth file of the source archive")
    cli.add_argument("--state", type=Path, help="JSON lines, one per finished bundle")
    cli.add_argument("--bundle", type=int, default=100)
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--tables", action="store_true", help="print the counts per rule")
    cli.add_argument("--no-mutations", action="store_true")
    args = cli.parse_args()
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        subprocess.run([args.jdk / "bin/javac", "-d", stage, ROOT / "tools/conformance/JavaPositionOracle.java"], check=True)
        if args.all or args.sample:
            problems, counts = check_archive(args, stage)
            report("source archive", problems, counts, args.tables)
            failed = problems or counts["files one side rejects"] or counts["files compared"] != counts["files"]
        elif args.langtools:
            paths = sorted(args.langtools.rglob("*.java"))
            problems, counts = check_files(args.jdk, stage, paths)
            report("langtools inputs", problems, counts, args.tables)
            failed = problems
        else:
            paths = []
            for i, (name, source) in enumerate(CASES.items()):
                path = stage / f"case{i:03}" / (name.replace(" ", "_") + ".java")
                path.parent.mkdir()
                path.write_bytes(source.encode("utf-8"))
                paths.append(path)
            paths += sorted(FIXTURES.rglob("*.java"))
            problems, counts = check_files(args.jdk, stage, paths)
            report("special cases and fixtures", problems, counts, args.tables)
            failed = problems or counts["files compared"] != counts["files"]
            if not failed and not args.no_mutations:
                failed = check_mutations(paths, oracle(args.jdk, stage, paths))
                for mutant in failed:
                    print("not found:", mutant)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
