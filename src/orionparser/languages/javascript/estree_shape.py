"""Node rewrites shared by the JavaScript (acorn) and TypeScript (typescript-estree) tree shapes."""
import re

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

    def __init__(self, source):
        self.source = source

    def fix(self, node):
        handler = self.handlers.get(node["type"])
        if handler is not None:
            replacement = handler(self, node)
            if replacement is not None:
                return replacement
        return node

    def note(self, node):
        """Called for every node before it is rewritten (collects what the token classification needs)."""

    def make_tokens(self, collected):
        return []

    def text(self, node):
        start, end = node["range"]
        return self.source[start:end]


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
    node["bigint"] = str(node["value"])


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
