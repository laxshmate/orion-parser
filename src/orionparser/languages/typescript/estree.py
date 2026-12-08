"""typescript-estree shape of the TypeScript / TSX / .d.ts tree.

The grammar's internal nodes already use typescript-estree's type names; this pass fills the attributes
the reference always writes (estree_table.py), turns modifier lists into the flags and node types of the
reference, completes ranges the grammar cannot know (leading modifiers, type annotations, method values)
and nests nodes as the reference does.  A handler works on one node before its children are visited.
"""
from ..javascript.estree_shape import Shaper as JavaScriptShaper
from .estree_table import ALWAYS, DEFAULTS, KEYS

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
_MODIFIER_WORDS = ("public", "private", "protected", "readonly", "override")


class Shaper(JavaScriptShaper):
    handlers = dict(JavaScriptShaper.handlers)

    def fix(self, node):
        handler = self.handlers.get(node["type"])
        if handler is not None:
            replacement = handler(self, node)
            if replacement is not None:
                node = replacement
        return self.apply_table(node)

    def apply_table(self, node):
        kind = node["type"]
        always = ALWAYS.get(kind)
        if always is None:
            for key in [k for k in node if k[:1] == "$" or k in _DROPPED]:
                del node[key]
            return node
        allowed = KEYS[kind]
        for key in [k for k, v in node.items() if k in _DROPPED or k[:1] == "$" or (k != "range" and k != "type" and k not in allowed)
                    or (v is None and k not in always)]:
            del node[key]
        for table in (DEFAULTS, _EXTRA_DEFAULTS):
            for key, value in table.get(kind, {}).items():
                if key not in node:
                    node[key] = [] if value == [] else value
        return node

    def __init__(self, source):
        super().__init__(source)
        self.identifier_starts = {}
        self.jsx_string_starts = set()
        self.meta_starts = set()
        self.namespaced_starts = set()

    def note(self, node):
        kind = node["type"]
        span = node.get("range")
        if span is None:
            return
        if kind in ("Identifier", "JSXIdentifier", "PrivateIdentifier"):
            self.identifier_starts[span[0]] = kind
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
                tokens.append({"type": "Punctuator", "value": text[1], "range": [start + 1, end]})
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
                label = "PrivateIdentifier"
            elif first.isalpha() or first in "_$\\" or ord(first) > 127:
                identifier = identifiers.get(start)
                if identifier is not None and start not in self.meta_starts:
                    label = "Identifier" if start in self.namespaced_starts else identifier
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
        return tokens

    # --- source scanning -------------------------------------------------------------------------
    def skip_trivia(self, pos):
        source = self.source
        n = len(source)
        while pos < n:
            c = source[pos]
            if c.isspace() or c == "﻿":
                pos += 1
            elif source.startswith("//", pos):
                while pos < n and source[pos] not in "\n\r  ":
                    pos += 1
            elif source.startswith("/*", pos):
                end = source.find("*/", pos + 2)
                pos = n if end < 0 else end + 2
            elif pos == 0 and source.startswith("#!"):
                while pos < n and source[pos] not in "\n\r  ":
                    pos += 1
            else:
                break
        return pos


def handler(*types):
    def register(function):
        for kind in types:
            Shaper.handlers[kind] = function
        return function
    return register


@handler("Program")
def program(self, node):
    node["range"] = [0, len(self.source)]
    directives(self, node["body"])


def directives(self, body):
    """`directive` on the string-literal statements that open a body."""
    for statement in body:
        expression = statement.get("expression") if statement.get("type") == "ExpressionStatement" else None
        if (expression is None or expression.get("type") != "Literal" or not isinstance(expression.get("value"), str)
                or expression["range"][0] != statement["range"][0] and False):
            break
        raw = self.text(expression)
        if raw[:1] not in "'\"" or statement["range"][0] != expression["range"][0]:
            break
        statement["directive"] = raw[1:-1]


@handler("Identifier", "ObjectPattern", "ArrayPattern", "RestElement")
def annotated(self, node):
    kind = node["type"]
    if kind == "RestElement":
        argument = node.get("argument")
        if argument is not None and "typeAnnotation" in argument:
            node["typeAnnotation"] = argument.pop("typeAnnotation")
            argument.pop("optional", None)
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
    if kind == "MethodDefinition" and value is not None:
        if value["type"] == "TSDeclareFunction":
            value["type"] = "TSEmptyBodyFunctionExpression"
        method_value(self, node, value)


def method_value(self, node, value):
    """A method's function starts at its type parameters or parenthesis, after key, brackets and `?`."""
    if "range" not in value:
        position = self.skip_trivia(node["key"]["range"][1])
        if node.get("computed") and self.source.startswith("]", position):
            position = self.skip_trivia(position + 1)
        while self.source[position:position + 1] in ("?", "!"):
            position = self.skip_trivia(position + 1)
        value["range"] = [position, node["range"][1]]


@handler("Property")
def property_node(self, node):
    value = node.get("value")
    if value is not None and value.get("type") == "FunctionExpression" and (node.get("method") or node.get("kind") in ("get", "set")):
        method_value(self, node, value)


@handler("TSParenthesizedType")
def parenthesized_type(self, node):
    return self.fix(node["typeAnnotation"])


@handler("TSFunctionType", "TSConstructorType")
def function_type(self, node):
    arrow = node.pop("$arrow", None)
    result = node.get("returnType")
    if arrow is not None and result is not None and result.get("type") != "TSTypeAnnotation":
        node["returnType"] = {"type": "TSTypeAnnotation", "typeAnnotation": result, "range": [arrow, result["range"][1]]}


@handler("TSMethodSignature")
def method_signature(self, node):
    node.setdefault("kind", "method")


@handler("ExportNamedDeclaration", "ExportDefaultDeclaration", "ExportAllDeclaration")
def export_node(self, node):
    declaration = node.get("declaration")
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
        if after is not None and declaration.get("range") and declaration["range"][0] < after:
            declaration["range"][0] = after


@handler("TSImportType")
def import_type(self, node):
    node["source"] = node.pop("argument")
    end = node["range"][1]
    for key in ("qualifier", "typeArguments"):
        child = node.get(key)
        if child is not None and "range" in child:
            end = max(end, child["range"][1])
    node["range"][1] = end


@handler("TSTypeAnnotation")
def type_annotation(self, node):
    if "range" not in node:
        node["range"] = list(node["typeAnnotation"]["range"])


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


@handler("ClassDeclaration", "ClassExpression")
def class_node(self, node):
    node.pop("async", None)
    heritage(self, node.get("implements", ()), "TSClassImplements")


@handler("TSInterfaceDeclaration")
def interface_node(self, node):
    node.pop("async", None)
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
    params = node.get("params")
    if params:
        for index, param in enumerate(params):
            if param.get("parameterProperty"):
                params[index] = parameter_property(self, param)
    body = node.get("body")
    if body is not None and body.get("type") == "BlockStatement":
        directives(self, body["body"])


def parameter_property(self, param):
    inner = param["left"] if param["type"] == "AssignmentPattern" else param
    end = max(param["range"][1], inner["typeAnnotation"]["range"][1] if inner.get("typeAnnotation") else 0)
    wrapper = {"type": "TSParameterProperty", "range": [param["range"][0], end], "parameter": param,
               "decorators": param.pop("decorators", []), "readonly": param.pop("readonly", False),
               "override": param.pop("override", False), "static": False}
    if "accessibility" in param:
        wrapper["accessibility"] = param.pop("accessibility")
    # the parameter itself starts after its decorators and modifiers
    position = param["range"][0]
    if wrapper["decorators"]:
        position = self.skip_trivia(max(position, wrapper["decorators"][-1]["range"][1]))
    changed = True
    while changed:
        changed = False
        for word in _MODIFIER_WORDS:
            after = self.source[position + len(word):position + len(word) + 1]
            if self.source.startswith(word, position) and not (after.isalnum() or after in "_$"):
                position = self.skip_trivia(position + len(word))
                changed = True
    param["range"][0] = position
    return wrapper
