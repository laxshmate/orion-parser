"""Node rewrites shared by the JavaScript (acorn) and TypeScript (typescript-estree) tree shapes."""
import re

from .estree_table import ALWAYS, DEFAULTS, KEYS

_TEMPLATE_KINDS = frozenset(("TEMPLATE", "TEMPLATE_HEAD", "TEMPLATE_MIDDLE", "TEMPLATE_TAIL", "UNTAGGED_TEMPLATE_HEAD",
                            "UNTAGGED_TEMPLATE_MIDDLE", "UNTAGGED_TEMPLATE_TAIL"))
_ACORN_KEYWORDS = frozenset(
    "break case catch continue debugger default do else finally for function if return switch throw try var const while with "
    "new this super class extends export import in instanceof typeof void delete".split())
_OCTAL_LEGACY = re.compile(r"0[0-7]+$")


def number_value(raw):
    """The JavaScript value of a numeric literal's spelling (int when integral and exact)."""
    text = raw.replace("_", "")
    if text[:2] in ("0x", "0X"):
        value = int(text[2:], 16)
    elif text[:2] in ("0o", "0O"):
        value = int(text[2:], 8)
    elif text[:2] in ("0b", "0B"):
        value = int(text[2:], 2)
    elif _OCTAL_LEGACY.match(text):
        value = int(text, 8)
    else:
        value = float(text)
        if value.is_integer() and abs(value) < 2 ** 53:
            return int(value)
        return value
    if value < 2 ** 53:
        return value
    try:
        return float(value)
    except OverflowError:
        return float("inf")


def bigint_value(raw):
    text = raw.replace("_", "")[:-1]
    return int(text, 0) if text[:2].lower() in ("0x", "0o", "0b") else int(text)


class Shaper:
    handlers = {}
    # per node type, from the reference parser's trees (see tools/conformance/gen_estree_defaults.py)
    shebang_is_trivia = False   # typescript-estree reports no comment for a `#!` line
    always = ALWAYS      # attributes always present (null kept)
    defaults = DEFAULTS  # attribute -> value when the grammar has none
    keys = KEYS          # every attribute the reference ever writes; others are dropped
    dropped = frozenset({"modifiers", "modifierIndex", "trailingComma", "hasArgumentList", "parameterListTrailingComma",
                         "parameterProperty"})

    def __init__(self, source):
        self.source = source
        self.identifier_starts = set()
        self.meta_starts = set()

    def fix(self, node):
        handler = self.handlers.get(node["type"])
        if handler is not None:
            replacement = handler(self, node)
            if replacement is not None:
                node = replacement
        return self.apply_table(node)

    def apply_table(self, node):
        kind = node["type"]
        always = self.always.get(kind)
        dropped = self.dropped
        if always is None:
            for key in [k for k in node if k[:1] == "$" or k in dropped]:
                del node[key]
            return node
        allowed = self.keys[kind]
        for key in [k for k, v in node.items() if k in dropped or k[:1] == "$" or (k != "range" and k != "type" and k not in allowed)
                    or (v is None and k not in always)]:
            del node[key]
        for key, value in self.defaults.get(kind, {}).items():
            if key not in node:
                node[key] = [] if value == [] else value
        return node

    def note(self, node):
        """Called for every node before it is rewritten (collects what the token classification needs)."""
        span = node.get("range")
        if span is not None:
            kind = node["type"]
            if kind == "Identifier":
                self.identifier_starts.add(span[0])
            elif kind == "MetaProperty":
                self.meta_starts.add(node["meta"]["range"][0])

    def make_tokens(self, collected):
        """acorn's token list: a word is a Keyword by spelling alone (the tokenizer does not look at the grammar)."""
        source = self.source
        tokens = []
        for item in collected:
            start, end = item["offset"], item["end"]
            if end <= start:
                continue
            text = source[start:end]
            kind = item["type"]
            first = text[0]
            if kind in _TEMPLATE_KINDS:
                label = "Template"
            elif kind == "STRING":
                label = "String"
            elif kind == "NUMBER":
                label = "Numeric"
            elif kind == "REGEXP":
                label = "RegularExpression"
            elif kind == "PRIVATE_NAME":
                label = "PrivateIdentifier"
            elif first.isalpha() or first in "_$\\" or ord(first) > 127:
                # acorn retypes a keyword the parser takes as an identifier name (property names, labels, ...)
                if start in self.identifier_starts and start not in self.meta_starts:
                    label = "Identifier"
                else:
                    label = ("Null" if text == "null" else "Boolean" if text in ("true", "false")
                             else "Keyword" if text in _ACORN_KEYWORDS else "Identifier")
            else:
                label = "Punctuator"
            tokens.append({"type": label, "value": text, "range": [start, end]})
        return tokens

    def skip_trivia(self, pos):
        source = self.source
        n = len(source)
        while pos < n:
            c = source[pos]
            if c.isspace() or c == "\ufeff":
                pos += 1
            elif source.startswith("//", pos):
                while pos < n and source[pos] not in "\n\r\u2028\u2029":
                    pos += 1
            elif source.startswith("/*", pos):
                end = source.find("*/", pos + 2)
                pos = n if end < 0 else end + 2
            elif pos == 0 and source.startswith("#!"):
                while pos < n and source[pos] not in "\n\r\u2028\u2029":
                    pos += 1
            else:
                break
        return pos

    def text(self, node):
        start, end = node["range"]
        return self.source[start:end]

    def directives(self, body):
        """`directive` on the string-literal statements that open a body."""
        for statement in body:
            expression = statement.get("expression") if statement.get("type") == "ExpressionStatement" else None
            if expression is None or expression.get("type") != "Literal" or not isinstance(expression.get("value"), str):
                break
            raw = self.text(expression)
            if raw[:1] not in "'\"" or statement["range"][0] != expression["range"][0]:
                break
            statement["directive"] = raw[1:-1]


def handler(*types):
    def register(function):
        for kind in types:
            Shaper.handlers[kind] = function
        return function
    return register


@handler("NumericLiteral")
def numeric_literal(self, node):
    raw = node["raw"]
    node["type"] = "Literal"
    node["value"] = number_value(raw)


@handler("BigIntLiteral")
def bigint_literal(self, node):
    raw = node["raw"]
    node["type"] = "Literal"
    node["value"] = bigint_value(raw)
    node["bigint"] = raw[:-1].replace("_", "")


def method_value(self, node, value):
    """A method's function starts at its type parameters or parenthesis, after key, brackets and `?`."""
    if "range" not in value:
        position = self.skip_trivia(node["key"]["range"][1])
        if node.get("computed"):
            while self.source.startswith(")", position):  # a parenthesised computed key
                position = self.skip_trivia(position + 1)
            if self.source.startswith("]", position):
                position = self.skip_trivia(position + 1)
        while self.source[position:position + 1] in ("?", "!"):
            position = self.skip_trivia(position + 1)
        value["range"] = [position, node["range"][1]]


@handler("MethodDefinition")
def method_definition(self, node):
    value = node.get("value")
    if value is not None:
        method_value(self, node, value)


@handler("Property")
def property_node(self, node):
    value = node.get("value")
    if value is not None and value.get("type") == "FunctionExpression" and (node.get("method") or node.get("kind") in ("get", "set")):
        method_value(self, node, value)


@handler("TemplateElement")
def template_element(self, node):
    # acorn: the text between the delimiters
    start, end = node["range"]
    node["range"] = [start + 1, end - (1 if node["tail"] else 2)]


@handler("RegExpLiteral")
def regexp_literal(self, node):
    pattern, flags = node["pattern"], node["flags"]
    for key in [k for k in node if k not in ("range",)]:
        del node[key]
    node["type"] = "Literal"
    node["raw"] = self.source[node["range"][0]:node["range"][1]]
    node["value"] = None
    node["regex"] = {"pattern": pattern, "flags": flags}


@handler("Literal")
def literal(self, node):
    if "raw" not in node:
        node["raw"] = self.text(node)


@handler("ExportNamedDeclaration", "ExportDefaultDeclaration")
def export_node(self, node):
    declaration = node.get("declaration")
    if declaration is not None and declaration.get("type") == "VariableDeclaration" and "range" in declaration:
        declaration["range"][1] = max(declaration["range"][1], node["range"][1])


@handler("Program")
def program(self, node):
    node["range"] = [0, len(self.source)]
    self.directives(node["body"])


@handler("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression")
def function_node(self, node):
    body = node.get("body")
    if body is not None and body.get("type") == "BlockStatement":
        self.directives(body["body"])
