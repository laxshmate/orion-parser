"""typescript-estree shape of the TypeScript / TSX / .d.ts tree.

The grammar's internal nodes already use typescript-estree's type names; this pass fills the attributes
the reference always writes (estree_table.py), turns modifier lists into the flags and node types of the
reference, completes ranges the grammar cannot know (leading modifiers, type annotations, method values)
and nests nodes as the reference does.  A handler works on one node before its children are visited.
"""
from bisect import bisect_right
import re

from ..javascript.estree_shape import Shaper as JavaScriptShaper, method_value, number_value
from .estree_table import ALWAYS, DEFAULTS, KEYS
from .jsx_entities import ENTITIES
from .reader_scanner import name_with_escapes

_DROPPED = frozenset({"modifiers", "modifierIndex", "trailingComma", "hasArgumentList", "parameterListTrailingComma",
                      "parameterProperty"})
_EXTRA_DEFAULTS = {
    "ExportNamedDeclaration": {"exportKind": "value"},
    "ExportAllDeclaration": {"exportKind": "value"},
    "ExportSpecifier": {"exportKind": "value"},
    "ImportDeclaration": {"importKind": "value"},
    "ImportSpecifier": {"importKind": "value"},
    "TSImportEqualsDeclaration": {"importKind": "value"},
}
_KEYWORDS = frozenset(
    "break case catch class const continue debugger default delete do else enum export extends finally for function if import "
    "in instanceof new return super switch this throw try typeof var void while with implements interface let package private "
    "protected public static yield".split())
_MODIFIER_WORDS = ("public", "private", "protected", "readonly", "override", "static", "declare", "abstract", "async", "export",
                   "accessor")
_TYPE_RENAMES = {"JSDocNullableType": "TSJSDocNullableType", "JSDocNonNullableType": "TSJSDocNonNullableType",
                 "JSDocAllType": "TSJSDocAllType", "JSDocUnknownType": "TSJSDocUnknownType"}


class Shaper(JavaScriptShaper):
    handlers = dict(JavaScriptShaper.handlers)
    shebang_is_trivia = True
    always = ALWAYS
    keys = KEYS
    defaults = {kind: {**DEFAULTS.get(kind, {}), **_EXTRA_DEFAULTS.get(kind, {})} for kind in set(DEFAULTS) | set(_EXTRA_DEFAULTS)}

    def __init__(self, source):
        super().__init__(source)
        self.identifier_starts = {}
        self.jsx_string_starts = set()
        self.meta_starts = set()
        self.namespaced_starts = set()
        self.member_name_starts = set()
        self.keyword_starts = set()   # words the scanner reports as keywords although a node names them
        self.jsx_spans = []
        self.empty_tokens = []        # (offset, kind) of the tokens the reference makes for what is missing

    def fix(self, node):
        if (node["type"] == "TemplateElement" and node["value"]["cooked"] is None
                and not _SHORT_ESCAPE.search(node["value"]["raw"])):
            node["value"]["cooked"] = lenient_cook(node["value"]["raw"])
        elif node["type"] == "TaggedTemplateExpression":
            for part in node["quasi"]["quasis"]:
                if _SHORT_ESCAPE.search(part["value"]["raw"]):
                    part["value"]["cooked"] = None
        behind = node.pop("endBehind", None)
        node = super().fix(node)
        span = node.get("range")
        if behind is not None:
            span[1] = behind
        if span is not None and span[0] > span[1]:
            # Something missing: the search for its first token has gone on to what stands behind it.
            span[0] = span[1] - (node["type"] == "TSEmptyBodyFunctionExpression")
        return node

    def apply_table(self, node):
        # `declare global` without a block: the reference writes `body: null` (a string-named module has no `body` at all)
        bodyless_global = node["type"] == "TSModuleDeclaration" and node.get("kind") == "global" and node.get("body") is None
        node = super().apply_table(node)
        if bodyless_global:
            node["body"] = None
        return node

    def note(self, node):
        kind = node["type"]
        span = node.get("range")
        if span is None:
            return
        if kind in ("Identifier", "JSXIdentifier", "PrivateIdentifier"):
            if kind == "Identifier" and node["name"] == "" and span[0] >= span[1]:
                # A name or an operand that is missing in the first pass, perhaps with the token before it.  They are noted from right to left.
                self.empty_tokens.append((span[1], "Identifier"))
                if node.pop("afterMissing", None):
                    self.empty_tokens.append((span[1], "Punctuator"))
            else:
                self.identifier_starts[span[0]] = kind
        elif kind == "ArrowFunctionExpression":
            if "missingArrow" in node:
                self.empty_tokens.append((node.pop("missingArrow"), "Punctuator"))
        elif kind in {"TemplateLiteral", "TSTemplateLiteralType"}:
            start, end = node["quasis"][-1]["range"]
            if start == end:
                self.empty_tokens.append((end, "Template"))
        elif kind == "MemberExpression" and not node.get("computed"):
            # typescript-estree: names of a property access inside JSX are JSXIdentifier tokens
            for part in (node["object"], node["property"]):
                if part.get("type") == "Identifier" and "range" in part:
                    self.member_name_starts.add(part["range"][0])
        elif kind in ("JSXElement", "JSXFragment"):
            self.jsx_spans.append(tuple(span))
        elif kind == "JSXMemberExpression":
            leftmost = node["object"]
            while leftmost.get("type") == "JSXMemberExpression":
                leftmost = leftmost["object"]
            if leftmost.get("name") == "this" and "range" in leftmost:
                self.keyword_starts.add(leftmost["range"][0])   # `<this.Tag>`: ThisKeyword
        elif kind in ("JSXOpeningElement", "JSXClosingElement"):
            name = node.get("name")
            if name is not None and name.get("type") == "JSXIdentifier" and name.get("name") == "this" and "range" in name:
                self.keyword_starts.add(name["range"][0])   # `<this />`: the name is ThisKeyword
        elif kind == "JSXNamespacedName":
            self.namespaced_starts.add(node["namespace"]["range"][0])
            self.namespaced_starts.add(node["name"]["range"][0])
        elif kind == "MetaProperty":
            self.meta_starts.add(node["meta"]["range"][0])
        elif kind == "JSXAttribute":
            value = node.get("value")
            if value is not None and value.get("type") == "Literal" and "range" in value:
                self.jsx_string_starts.add(value["range"][0])

    def make_tokens(self, collected):
        """typescript-estree's token list: kinds follow the tree (an identifier node makes a word an Identifier)."""
        source = self.source
        tokens = []
        identifiers = self.identifier_starts
        covered = []
        for start, end in sorted(self.jsx_spans):
            if covered and start <= covered[-1][1]:
                covered[-1][1] = max(covered[-1][1], end)
            else:
                covered.append([start, end])
        cover_starts = [c[0] for c in covered]
        for item in collected:
            start, end = item["offset"], item["end"]
            if end <= start:
                continue
            text = source[start:end]
            kind = item["type"]
            first = text[0]
            if kind in ("JSX_SLASH_GT", "JSX_CLOSE_LT"):
                # tsc scans `/>` and `</` as two tokens
                tokens.append({"type": "Punctuator", "value": text[0], "range": [start, start + 1]})
                tokens.append({"type": "Punctuator", "value": text[-1], "range": [end - 1, end]})
                continue
            if kind in ("TEMPLATE", "TEMPLATE_HEAD", "TEMPLATE_MIDDLE", "TEMPLATE_TAIL", "UNTAGGED_TEMPLATE_HEAD",
                        "UNTAGGED_TEMPLATE_MIDDLE", "UNTAGGED_TEMPLATE_TAIL"):
                label = "Template"
            elif kind == "STRING":
                label = "JSXText" if start in self.jsx_string_starts else "String"
            elif kind in ("JSX_STRING", "JSX_TEXT"):
                label = "JSXText"
            elif kind == "NUMBER":
                label = "Numeric"
            elif kind == "REGEXP":
                label = "RegularExpression"
            elif kind == "PRIVATE_NAME":
                label = "Identifier" if identifiers.get(start) == "Identifier" else "PrivateIdentifier"    # `new.#target` has an ordinary name
            elif kind == "SKIPPED" and "\\" in text and name_with_escapes(text) in _KEYWORDS:
                label = "Keyword"
            elif first.isalpha() or first in "_$\\" or ord(first) > 127 or ord(first) < 32 or text[0] == "#" and source.startswith("#!", start):
                identifier = identifiers.get(start)
                if start in self.keyword_starts:
                    label = "Keyword" if text in _KEYWORDS else "Identifier"
                elif identifier is not None and start not in self.meta_starts:
                    label = "Identifier" if start in self.namespaced_starts else identifier
                    if label == "Identifier" and start in self.member_name_starts and covered:
                        at = bisect_right(cover_starts, start) - 1
                        if at >= 0 and start < covered[at][1]:
                            label = "JSXIdentifier"
                elif text == "null":
                    label = "Null"
                elif text in ("true", "false"):
                    label = "Boolean"
                elif text in _KEYWORDS:
                    label = "Keyword"
                else:
                    label = "Identifier"
            else:
                label = "Punctuator"
            tokens.append({"type": label, "value": text[1:] if label == "PrivateIdentifier" else text, "range": [start, end]})
        for offset, label in reversed(self.empty_tokens):
            at = 0
            while at < len(tokens) and (tokens[at]["range"][0] < offset or tokens[at]["range"] == [offset, offset]):
                at += 1
            tokens.insert(at, {"type": label, "value": "", "range": [offset, offset]})
        return tokens


# With such a number the reference has no text for a part of a tagged template.  It does not look at a backslash before it.
_SHORT_ESCAPE = re.compile(r"\\(?:x(?![0-9a-fA-F]{2})|u(?!\{|[0-9a-fA-F]{4}))")


def handler(*types):
    def register(function):
        for kind in types:
            Shaper.handlers[kind] = function
        return function
    return register


@handler("Program")
def program(self, node):
    node["range"] = [0, len(self.source)]
    self.directives(node["body"])


@handler("Identifier", "ObjectPattern", "ArrayPattern", "RestElement")
def annotated(self, node):
    kind = node["type"]
    if kind == "ArrayPattern" and node.get("$binding"):
        # `var [...x = a]`: the reference reads the element as a binding element with an initializer (an assignment
        # target `[...x = a] = b` keeps its rest element)
        elements = node.get("elements") or ()
        for index, element in enumerate(elements):
            argument = element.get("argument") if element is not None and element.get("type") == "RestElement" else None
            if argument is not None and argument.get("type") == "AssignmentPattern":
                elements[index] = {"type": "AssignmentPattern", "left": argument["left"], "right": argument["right"],
                                   "range": list(element.get("range") or argument["range"])}
    if kind == "ArrayPattern" and not node.get("$binding"):
        for element in node.get("elements") or ():
            if element is not None and element.get("type") == "RestElement":
                element["$assignmentTarget"] = True
    if kind == "RestElement":
        argument = node.get("argument")
        if "propertyName" in node:
            # `{ ...a: b }`: the reference takes the property name as the rest's argument
            argument = node["argument"] = node.pop("propertyName")
            node.pop("computed", None)
        elif argument is not None and argument.get("type") == "AssignmentPattern" and not node.get("$assignmentTarget"):
            # `...x = 1` (a parameter): the initializer is dropped
            argument = node["argument"] = argument["left"]
        if argument is not None and "typeAnnotation" in argument:
            node["typeAnnotation"] = argument.pop("typeAnnotation")
        if argument is not None and argument.get("optional"):
            node["optional"] = True
            argument["optional"] = False
    if kind == "Identifier":
        node.setdefault("decorators", [])
        node.setdefault("optional", False)
    span = node.get("range")
    if span is None:
        return
    annotation = node.get("typeAnnotation")
    if annotation is not None:
        span[1] = max(span[1], annotation["range"][1])
    elif node.get("optional"):
        position = self.skip_trivia(span[1])
        if self.source.startswith("?", position):
            span[1] = position + 1


_MEMBERS = {"PropertyDefinition": "TSAbstractPropertyDefinition", "MethodDefinition": "TSAbstractMethodDefinition",
            "AccessorProperty": "TSAbstractAccessorProperty"}


@handler("PropertyDefinition", "MethodDefinition", "AccessorProperty")
def class_member(self, node):
    kind = node["type"]
    if node.pop("accessor", False) and kind == "PropertyDefinition":
        node["type"] = kind = "AccessorProperty"
    if node.pop("abstract", False):
        node["type"] = _MEMBERS[kind]
    node.pop("async", None)
    node.pop("method", None)
    value = node.get("value")
    if node["type"] in ("TSAbstractPropertyDefinition", "TSAbstractAccessorProperty"):
        node["value"] = None           # the reference drops the initializer of an abstract property
    if kind == "MethodDefinition" and node.get("kind") == "constructor" and node.get("static"):
        node["kind"] = "method"       # `static constructor() {}` is an ordinary method
    if kind == "MethodDefinition" and node.get("kind") == "constructor":
        node["override"] = False
        if value is not None:
            value["async"] = False
    if kind == "MethodDefinition" and node.get("kind") == "constructor" and node.get("decorators"):
        # typescript-estree reads the constructor's name from the first token after the modifiers (decorators are not
        # modifiers): with only decorators in front, that token is the `@` of the first decorator
        if not any(node.get(flag) for flag in ("accessibility", "static", "override", "abstract")):
            node["key"]["range"] = [node["range"][0], node["range"][0] + 1]
            if value is not None:
                # the function starts at the parenthesis after the real `constructor` word
                position = self.skip_trivia(node["decorators"][-1]["range"][1])
                if self.source.startswith("constructor", position):
                    position = self.skip_trivia(position + 11)
                    if value.get("range") is None:
                        value["range"] = [position, node["range"][1]]
                    else:
                        value["range"][0] = max(value["range"][0], position)
        node["decorators"] = []
    if kind == "MethodDefinition" and value is not None:
        if value["type"] == "TSDeclareFunction":
            value["type"] = "TSEmptyBodyFunctionExpression"
        method_value(self, node, value)


_BARE_EXPONENT = re.compile(r"(?<=[\d.])[eE][+-]?$")


@handler("NumericLiteral")
def numeric_literal(self, node):
    """An exponent without digits is reported, but a later parse of the module can drop the diagnostic: 1e+ is 1."""
    raw = node["raw"]
    node["type"] = "Literal"
    decimal = raw[:2].lower() not in {"0x", "0o", "0b"}
    node["value"] = number_value(_BARE_EXPONENT.sub("", raw) if decimal else raw if len(raw.strip("_")) > 2 else "0")


@handler("TemplateElement")
def template_element(self, node):
    """typescript-estree keeps the delimiters in the element's range and the raw text exactly as written."""
    start, end = node["range"]
    if start == end:
        return    # the end of a template that the first pass has supplied
    node["value"]["raw"] = self.source[start + 1:end - (1 if node["tail"] else 2)]


@handler("TSNonNullExpression")
def non_null(self, node):
    """`a?.b!` is a chain ending in a non-null assertion; `(a?.b)!` asserts the chain."""
    inner = node["expression"]
    if inner.get("type") == "ChainExpression" and ")" not in self.source[
            (inner.get("range") or inner["expression"]["range"])[1]:node["range"][1]]:
        node["expression"] = inner["expression"]
        return {"type": "ChainExpression", "expression": node, "range": list(node["range"])}


@handler("ChainExpression")
def chain_expression(self, node):
    """`a?.b`t``: the reference puts the chain around the tag only (and none for `a?.`t``, which has no optional access)."""
    tagged = node["expression"]
    # `a?.b!?.(c)`: one chain; the grammar's inner chain around `a?.b` (from the `!`) is not a separate chain
    probe, optional = tagged, False
    while probe is not None and probe.get("type") in ("MemberExpression", "CallExpression", "TSNonNullExpression"):
        optional = optional or bool(probe.get("optional"))
        key = "object" if probe["type"] == "MemberExpression" else "callee" if probe["type"] == "CallExpression" else "expression"
        child = probe.get(key)
        if (child is not None and child.get("type") == "TSNonNullExpression" and child["expression"].get("type") == "ChainExpression"
                and "range" in child):
            inner = child["expression"]
            end = (inner.get("range") or inner["expression"]["range"])[1]
            if ")" not in self.source[end:child["range"][1]]:
                child["expression"] = inner["expression"]
        probe = probe.get(key)
    if not optional and tagged.get("type") != "TaggedTemplateExpression":
        # no optional access is left in the chain (`a?.`t`.b`): the reference has no chain
        return tagged
    if tagged.get("type") != "TaggedTemplateExpression":
        return None
    tag = tagged["tag"]
    probe = tag
    optional = False
    while probe is not None and probe.get("type") in ("MemberExpression", "CallExpression", "TSNonNullExpression"):
        if probe.get("optional"):
            optional = True
            break
        probe = probe.get("object") or probe.get("callee") or probe.get("expression")
    if optional:
        tagged["tag"] = {"type": "ChainExpression", "expression": tag, "range": list(tag["range"])}
    return tagged


@handler("TSInstantiationExpression")
def instantiation_expression(self, node):
    """`a?.b<T>`: the chain inside the instantiation spans the expression it wraps."""
    chain = node.get("expression")
    if chain is not None and chain.get("type") == "ChainExpression" and "range" not in chain and "range" in chain["expression"]:
        chain["range"] = list(chain["expression"]["range"])


@handler("ThrowStatement")
def throw_statement(self, node):
    """`throw` ending its line: the reference parses a missing expression as an empty identifier (and `note` adds its token)."""
    offset = node.pop("missingArgumentOffset", None)
    if node.get("argument") is None and offset is not None:
        node["argument"] = {"type": "Identifier", "name": "", "range": [offset, offset]}


@handler("TSParenthesizedType")
def parenthesized_type(self, node):
    return self.fix(node["typeAnnotation"])


@handler("TSFunctionType", "TSConstructorType")
def function_type(self, node):
    wrap_parameter_properties(self, node, "params")
    arrow = node.pop("$arrow", None)
    result = node.get("returnType")
    if arrow is not None and result is not None and result.get("type") != "TSTypeAnnotation":
        node["returnType"] = {"type": "TSTypeAnnotation", "typeAnnotation": result, "range": [arrow, result["range"][1]]}


@handler("TSMethodSignature")
def method_signature(self, node):
    wrap_parameter_properties(self, node, "params")
    body = node.get("body")
    if body is not None and "range" in body and "range" in node:
        node["range"][1] = max(node["range"][1], body["range"][1])    # `get x() {}` in a type: the reference keeps the body's extent
    node.setdefault("kind", "method")


def widen_over_modifiers(self, node):
    """A node starts at its first modifier word (the grammar may begin it at a later one)."""
    modifiers = node.get("modifiers")
    span = node.get("range")
    if not modifiers or span is None:
        return
    position = span[0]
    for _ in range(len(modifiers)):
        before = position
        while before > 0 and self.source[before - 1].isspace():
            before -= 1
        match = re.search(r"[A-Za-z]+$", self.source[:before])
        if match is None or match.group() not in modifiers:
            break
        position = match.start()
    span[0] = min(span[0], position)


@handler("TSExportAssignment", "StaticBlock")
def modifier_start(self, node):
    widen_over_modifiers(self, node)


@handler("ExportNamedDeclaration", "ExportDefaultDeclaration", "ExportAllDeclaration")
def export_node(self, node):
    declaration = node.get("declaration")
    if (declaration is not None and node["type"] == "ExportDefaultDeclaration" and "range" in node
            and (declaration.get("modifiers") or []).count("export") > 1):
        # `export export default function () {}`: `default` is only a modifier of the second `export`'s declaration
        return self.fix({"type": "ExportNamedDeclaration", "declaration": declaration, "specifiers": [], "source": None,
                         "attributes": [], "range": node["range"]})
    expression = node["type"] == "ExportDefaultDeclaration" and declaration and not declaration["type"].endswith(("Declaration", "TSDeclareFunction"))
    if (declaration is not None and node["type"] != "ExportAllDeclaration" and not expression and declaration.get("modifiers")
            and declaration["modifiers"][0] != "export" and "range" in node):
        # `declare export function f() {}`: the reference sees no leading `export`, so there is no export declaration
        declaration["range"] = list(node["range"])
        return self.fix(declaration)
    if declaration is not None and node["type"] == "ExportNamedDeclaration" and (
            declaration.get("type") == "ImportDeclaration"
            or (declaration.get("type") == "TSImportEqualsDeclaration" and declaration.get("declare"))):
        # `export import x from "m"` (invalid): the reference keeps the import alone, from the `export` keyword
        declaration["range"] = list(node["range"])
        return self.fix(declaration)
    if declaration is not None:
        if node["type"] == "ExportNamedDeclaration" and (
                declaration.get("type") in ("TSInterfaceDeclaration", "TSTypeAliasDeclaration") or declaration.get("declare")):
            node["exportKind"] = "type"
        elif node["type"] == "ExportDefaultDeclaration":
            node["exportKind"] = "value"
        if declaration.get("type") == "VariableDeclaration" and "range" in declaration:
            declaration["range"][1] = max(declaration["range"][1], node["range"][1])
        # decorators written before `export` are outside the export's range; the declaration starts after `export [default]`
        decorators = declaration.get("decorators")
        position = node["range"][0]
        if decorators and decorators[0]["range"][0] == position:
            for decorator in decorators:
                if self.skip_trivia(position) == decorator["range"][0]:
                    position = decorator["range"][1]
                else:
                    break
            position = self.skip_trivia(position)
            if self.source.startswith("export", position):
                node["range"][0] = position
        after = self.skip_trivia(node["range"][0] + 6) if self.source.startswith("export", node["range"][0]) else None
        if after is not None and node["type"] == "ExportDefaultDeclaration" and self.source.startswith("default", after):
            after = self.skip_trivia(after + 7)
        if after is not None and node["type"] == "ExportDefaultDeclaration" and decorators:
            # `export @dec default class {}`: the declaration starts after `default`, the decorators stay outside
            position = after
            for decorator in decorators:
                if self.skip_trivia(position) == decorator["range"][0]:
                    position = decorator["range"][1]
                else:
                    break
            position = self.skip_trivia(position)
            if position > after and self.source.startswith("default", position):
                after = self.skip_trivia(position + 7)
                decorators = [d for d in decorators if d["range"][0] >= after]
        if after is not None and declaration.get("range") and declaration["range"][0] < after:
            declaration["range"][0] = after
        elif (after is not None and not expression and declaration.get("range") and declaration["range"][0] > after
              and re.match(r"[a-z]+", self.source[after:after + 10]) and re.match(r"[a-z]+", self.source[after:after + 10]).group()
              in _MODIFIER_WORDS):
            declaration["range"][0] = after   # `export export class C {}`: the second `export` belongs to the declaration
        if after is not None and decorators and "range" in declaration:
            # decorators written after `export [default]` belong to the declaration's range
            inside = [d["range"][0] for d in decorators if d["range"][0] >= after]
            if inside:
                declaration["range"][0] = min(declaration["range"][0], min(inside))


@handler("TSImportType")
def import_type(self, node):
    node["source"] = node.pop("argument")
    if node["source"].get("type") != "Literal":
        del node["source"]            # import(T): the reference keeps no source
    keyword = node.pop("attributeKeyword", None)
    if keyword is not None:
        # import("m", { with: { key: "value" } }) : the options are an object expression
        attributes = node.pop("attributes")
        outer, name, inner = node.pop("$options")
        properties = [{"type": "Property", "key": a["key"], "value": a["value"], "kind": "init", "computed": False, "method": False,
                       "shorthand": False, "range": [a["range"][0], a["range"][1]]} for a in attributes]
        self.keyword_starts.add(name[0])
        node["options"] = {"type": "ObjectExpression", "range": outer, "properties": [
            {"type": "Property", "key": {"type": "Identifier", "name": keyword, "range": name}, "computed": False, "kind": "init",
             "method": False, "shorthand": False, "range": [name[0], inner[1]],
             "value": {"type": "ObjectExpression", "range": inner, "properties": properties}}]}
    end = node["range"][1]
    for key in ("qualifier", "typeArguments"):
        child = node.get(key)
        if child is not None and "range" in child:
            end = max(end, child["range"][1])
    node["range"][1] = end


@handler("TSTypeParameter")
def type_parameter(self, node):
    """`const`, `in` and `out` are part of the parameter's range."""
    position = node["name"]["range"][0] if "range" in node["name"] else None
    if position is not None:
        start = position
        for _ in range(6):
            before = start
            while before > 0 and self.source[before - 1].isspace():
                before -= 1
            for word in ("const", "in", "out") + _MODIFIER_WORDS:
                if self.source.endswith(word, 0, before) and not (before - len(word) > 0 and (
                        self.source[before - len(word) - 1].isalnum() or self.source[before - len(word) - 1] in "_$")):
                    start = before - len(word)
                    break
            else:
                break
        node["range"][0] = min(node["range"][0], start)


@handler("TSTypeAnnotation")
def type_annotation(self, node):
    if "range" not in node:
        inner = node["typeAnnotation"]
        while inner["type"] == "TSParenthesizedType":
            inner = inner["typeAnnotation"]
        node["range"] = list(inner["range"])


@handler("TSMappedType")
def mapped_type(self, node):
    if node.get("readonly") is False:
        del node["readonly"]


@handler("TSQualifiedName", "TSTypeQuery")
def this_name(self, node):
    for key in ("left", "exprName"):
        child = node.get(key)
        if child is not None and child.get("type") == "TSThisType":
            child["type"] = "ThisExpression"
            if "range" in child:  # tsc parses `this` in an entity name as an identifier
                self.identifier_starts[child["range"][0]] = "Identifier"


@handler("TSModuleDeclaration")
def module_declaration(self, node):
    node.pop("async", None)
    node["global"] = node.get("kind") == "global"
    body = node.get("body")
    if body is not None and body.get("type") == "TSModuleDeclaration":
        # namespace A.B.C { } is one declaration with a qualified name
        name = node["id"]
        while body is not None and body.get("type") == "TSModuleDeclaration":
            right = body["id"]
            name = {"type": "TSQualifiedName", "left": name, "right": right, "range": [name["range"][0], right["range"][1]]}
            body = body.get("body")
        node["id"], node["body"] = name, body


def heritage(self, items, kind):
    for item in items:
        span = item.get("range")
        if span is not None:
            # `extends (typeof A)`: the clause entry spans the parentheses, its expression does not
            start, end = span
            while True:
                before = start
                while before > 0 and self.source[before - 1].isspace():
                    before -= 1
                after = self.skip_trivia(end)
                if before > 0 and self.source[before - 1] == "(" and self.source[after:after + 1] == ")":
                    start, end = before - 1, after + 1
                else:
                    break
            item["range"] = [start, end]
        if item["type"] == "TSTypeReference":
            item["type"] = kind
            item["expression"] = item.pop("$expression", None) or member_chain(item.pop("typeName"))
            item.pop("typeName", None)
        elif item["type"] == "TSExpressionWithTypeArguments":
            item["type"] = kind


def member_chain(name):
    """A TSQualifiedName as nested MemberExpressions (the reference's heritage expression)."""
    if name["type"] != "TSQualifiedName":
        return name
    return {"type": "MemberExpression", "computed": False, "optional": False, "object": member_chain(name["left"]),
            "property": name["right"], "range": list(name["range"])}


def heritage_clauses(self, node, interface):
    """Misordered or repeated clauses: the reference takes the first `extends` and `implements` clause of a class and
    every `extends` clause of an interface."""
    clauses = node.pop("heritageClauses", None)
    if not clauses:
        return
    if interface:
        node["extends"] = [t for clause in clauses if clause["kind"] == "extends" for t in clause["types"]]
        return
    extends = next((c for c in clauses if c["kind"] == "extends" and c["types"]), None)
    implements = next((c for c in clauses if c["kind"] == "implements"), None)
    if extends is not None:
        first = extends["types"][0]
        if first["type"] == "TSTypeReference":
            node["superClass"] = first.pop("$expression", None) or member_chain(first["typeName"])
        else:
            node["superClass"] = first["expression"]
        if first.get("typeArguments") is not None:
            node["superTypeArguments"] = first["typeArguments"]
    node["implements"] = implements["types"] if implements is not None else []


@handler("ClassDeclaration", "ClassExpression")
def class_node(self, node):
    node.pop("async", None)
    heritage_clauses(self, node, False)
    heritage(self, node.get("implements", ()), "TSClassImplements")


@handler("TSInterfaceDeclaration")
def interface_node(self, node):
    node.pop("async", None)
    heritage_clauses(self, node, True)
    heritage(self, node.get("extends", ()), "TSInterfaceHeritage")


@handler("TSEnumDeclaration")
def enum_node(self, node):
    node.pop("async", None)
    members = node.pop("members", [])
    node["body"] = {"type": "TSEnumBody", "members": members, "range": node.pop("$bodyRange")}


@handler("ClassBody")
def class_body(self, node):
    node["body"] = [m for m in node["body"] if m.get("type") != "SemicolonClassElement"]


@handler("TSTypeAliasDeclaration", "VariableDeclaration")
def declaration_flags(self, node):
    node.pop("async", None)


@handler("FunctionExpression", "FunctionDeclaration", "TSDeclareFunction", "TSEmptyBodyFunctionExpression", "ArrowFunctionExpression")
def function_node(self, node):
    wrap_parameter_properties(self, node, "params")
    if node.pop("in_literal", False):
        # The parameters of a function in an object literal are shown without their decorators.
        for parameter in node.get("params") or ():
            note_dropped(self, parameter.get("decorators"))
            parameter["decorators"] = []
    body = node.get("body")
    if body is not None and body.get("type") == "BlockStatement":
        self.directives(body["body"])


def parameter_property(self, param):
    if param["type"] == "RestElement" and param.get("decorators"):
        param["range"][0] = min(param["range"][0], param["decorators"][0]["range"][0])
    inner = param["left"] if param["type"] == "AssignmentPattern" else param
    end = max(param["range"][1], inner["typeAnnotation"]["range"][1] if inner.get("typeAnnotation") else 0)
    if inner.get("optional") and not inner.get("typeAnnotation"):
        mark = self.skip_trivia(inner["range"][1])
        if self.source.startswith("?", mark):
            end = max(end, mark + 1)
    wrapper = {"type": "TSParameterProperty", "range": [param["range"][0], end], "parameter": param,
               "decorators": param.pop("decorators", []), "readonly": param.pop("readonly", False),
               "override": param.pop("override", False), "static": param.pop("static", False)}
    if "accessibility" in param:
        wrapper["accessibility"] = param.pop("accessibility")
    if param["type"] == "RestElement":
        return wrapper        # a rest parameter is the whole parameter node, modifiers and decorators included
    # the parameter itself starts after its decorators and modifiers
    position = param["range"][0]
    if wrapper["decorators"]:
        position = self.skip_trivia(max(position, wrapper["decorators"][-1]["range"][1]))
    changed = True
    while changed:
        changed = False
        for word in (*_MODIFIER_WORDS, "in", "out"):
            after = self.source[position + len(word):position + len(word) + 1]
            if self.source.startswith(word, position) and not (after.isalnum() or after in "_$"):
                following = self.skip_trivia(position + len(word))
                if self.source[following:following + 1] not in (":", ",", ")", "=", "?", ";", ""):
                    position = following
                    changed = True
    param["range"][0] = position
    return wrapper


@handler("BigIntLiteral")
def bigint_literal(self, node):
    from ..javascript.estree_shape import bigint_literal as shared
    shared(self, node)
    node["bigint"] = str(node["value"])


@handler(*_TYPE_RENAMES)
def jsdoc_type(self, node):
    node["type"] = _TYPE_RENAMES[node["type"]]
    node["id"] = 0     # typescript-estree leaks the compiler's node id for these
    inner = node.get("typeAnnotation")
    if inner is not None and inner.get("type") != "TSTypeAnnotation" and "range" in inner:
        # typescript-estree starts an annotation one character before the type's full start (where a colon would be)
        full_start = inner["range"][0]
        while full_start > 0 and self.source[full_start - 1].isspace():
            full_start -= 1
        node["typeAnnotation"] = {"type": "TSTypeAnnotation", "typeAnnotation": inner,
                                  "range": [max(full_start - 1, 0), inner["range"][1]]}


_ENTITY = re.compile(r"&(?:#\d+|#x[\da-fA-F]+|[0-9a-zA-Z]+);")


def unescape_entities(text):
    """typescript-estree's unescapeStringLiteralText: numeric references and the XHTML entity names."""
    def replace(match):
        entity = match.group()
        item = entity[1:-1]
        if item[0] == "#":
            code = int(item[2:], 16) if item[1] == "x" else int(item[1:], 10)
            return entity if code > 0x10FFFF else chr(code)
        return ENTITIES.get(item) or entity
    return _ENTITY.sub(replace, text) if "&" in text else text


@handler("JSXText")
def jsx_text(self, node):
    node["value"] = unescape_entities(node["raw"])


@handler("JSXAttribute")
def jsx_attribute(self, node):
    value = node.get("value")
    if value is not None and value.get("type") == "Literal" and isinstance(value.get("value"), str):
        start = value["range"][0] if "range" in value else None
        if start is not None and start > 0 and self.source[start - 1] != "=":
            # tsc rescans a JSX attribute string only right after `=`; after trivia it is an ordinary string literal
            value["value"] = unescape_entities(value["value"])
        else:
            value["value"] = unescape_entities(value["raw"][1:-1])


_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v"}
_HEX = "0123456789abcdefABCDEF"


def lenient_cook(raw):
    """tsc's text of a template without a tag or an error report: an invalid escape stays as written."""
    out = []
    i, n = 0, len(raw)
    while i < n:
        char = raw[i]
        if char != "\\":
            out.append(char)
            i += 1
            continue
        i += 1
        if i >= n:
            out.append("\\")
            break
        code = raw[i]
        i += 1
        if code in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[code])
        elif code == "0" and not (i < n and raw[i].isdigit()):
            out.append("\0")
        elif code in "\n\u2028\u2029":
            pass
        elif code == "x" and i + 1 < n and raw[i] in _HEX and raw[i + 1] in _HEX:
            out.append(chr(int(raw[i:i + 2], 16)))
            i += 2
        elif code == "u" and all(c in _HEX for c in raw[i:i + 4]) and len(raw[i:i + 4]) == 4:
            out.append(chr(int(raw[i:i + 4], 16)))
            i += 4
        elif code == "u" and raw[i:i + 1] == "{" and raw.find("}", i) > i + 1 and all(
                c in _HEX for c in raw[i + 1:raw.find("}", i)]) and int(raw[i + 1:raw.find("}", i)], 16) <= 0x10FFFF:
            end = raw.find("}", i)
            out.append(chr(int(raw[i + 1:end], 16)))
            i = end + 1
        elif code in "0123456789xu":
            out.append("\\" + code)       # invalid escape: kept as written
        else:
            out.append(code)
    text = "".join(out)
    if any(0xd800 <= ord(char) <= 0xdfff for char in text):
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")    # pairs that were written as two escapes
    return text


@handler("TSTemplateLiteralType")
def template_literal_type(self, node):
    if not node["types"]:
        for quasi in node["quasis"]:
            if quasi["value"].get("cooked") is None:
                quasi["value"]["cooked"] = lenient_cook(quasi["value"]["raw"])
        # a template without substitutions is a literal type holding a TemplateLiteral
        literal = {"type": "TemplateLiteral", "quasis": node["quasis"], "expressions": [], "range": list(node["range"])}
        return {"type": "TSLiteralType", "literal": literal, "range": list(node["range"])}


def wrap_parameter_properties(self, node, key):
    items = node.get(key)
    if items:
        for index, item in enumerate(items):
            if item.get("parameterProperty"):
                items[index] = parameter_property(self, item)
            elif item.get("decorators") and "range" in item and item["type"] == "RestElement":
                item["range"][0] = min(item["range"][0], item["decorators"][0]["range"][0])
            elif item.get("decorators") and "range" in item:
                item["range"][0] = max(item["range"][0], self.skip_trivia(item["decorators"][-1]["range"][1]))


@handler("TSIndexSignature", "TSCallSignatureDeclaration", "TSConstructSignatureDeclaration")
def signature_node(self, node):
    wrap_parameter_properties(self, node, "params")
    wrap_parameter_properties(self, node, "parameters")


@handler("TSModuleBlock")
def module_block(self, node):
    self.directives(node["body"])


def note_dropped(self, nodes):
    """The names in nodes that the reference does not show still are tokens of the file."""
    pending = list(nodes or ())
    while pending:
        item = pending.pop()
        if item.__class__ is dict:
            if "type" in item:
                self.note(item)
            pending.extend(item.values())
        elif item.__class__ is list:
            pending.extend(item)


@handler("TSMissingDeclaration")
def missing_declaration(self, node):
    """Decorators without a declaration, after a first pass that went on: the reference keeps only their place."""
    note_dropped(self, node.get("decorators"))
    for key in [key for key in node if key not in {"type", "range"}]:
        del node[key]
    node["id"] = 0


@handler("TSImportKeyword")
def import_keyword(self, node):
    node["id"] = 0


def as_pattern(node):
    """`a = 1` where the reference converts a pattern: an AssignmentPattern (tsc parses it as a binary expression)."""
    if node is not None and node.get("type") == "AssignmentExpression" and node.get("operator") == "=":
        return {"type": "AssignmentPattern", "left": node["left"], "right": node["right"], "range": node["range"]}
    return node


@handler("ForInStatement", "ForOfStatement")
def for_in_of(self, node):
    node["left"] = as_pattern(node["left"])


@handler("Property")
def object_property(self, node):
    if node.get("shorthand"):
        node["value"] = as_pattern(node.get("value"))      # `{ a = 1 }` outside a pattern (a recovered error)
    node["optional"] = bool(node.get("optional") and node.get("method"))   # `{ m?() {} }` only
    value = node.get("value")
    if value is not None and value.get("type") == "TSDeclareFunction":
        value["type"] = "TSEmptyBodyFunctionExpression"      # `{ get foo() }`
        value.pop("range", None)
        method_value(self, node, value)
    if value is not None and (node.get("method") or node.get("kind") in {"get", "set"}):
        value["in_literal"] = True
    from ..javascript.estree_shape import property_node as shared
    shared(self, node)
