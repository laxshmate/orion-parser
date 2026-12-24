"""Node 24.20.0 と同じ規則で、JavaScript のファイルを Script / Module / CommonJS のどれで読むかを決める。

正解役は Node 自身(tools/conformance/check_js_module_kind.py)。規則の出どころは Node 24.20.0 の
lib/internal/modules/{cjs/loader.js, esm/get_format.js}、src/node_modules.cc(package.json の読み方)、
src/node_contextify.cc(ShouldRetryAsESM: 構文の検出)。
"""
from __future__ import annotations

import json
import os
import re

from .bindings import bound_names

SOURCE_TYPES = ("auto", "script", "commonjs", "module")
# Node が CommonJS のファイルを包む関数の引数。
WRAPPER_NAMES = ("exports", "require", "module", "__filename", "__dirname")


# Orion の字句の誤りのうち、V8 の文面が "Unexpected …" でないもの。
_ILLEGAL_TOKEN_REASONS = ("invalid identifier escape", "unterminated string", "line break in string",
                          "unterminated RegExp", "invalid character")


class InvalidPackageConfig(ValueError):
    """Node の ERR_INVALID_PACKAGE_CONFIG。"""


_TOKEN = re.compile(r'[ \t\n\r]+|([{}\[\]:,])|("(?:[^"\\\x00-\x1f]|\\[^\x00-\x1f])*")|([^ \t\n\r{}\[\]:,"]+)|(")')


def package_type(raw: bytes):
    """package.json の中身から "module" / "commonjs" / None を返す。壊れていれば ValueError。

    Node は simdjson で最上位の項目だけをたどるので、入れ子の中の誤りや、根のオブジェクトを閉じた後の
    余分な文字(文書の最後が `}` なら)は見逃す。その甘さも同じにする。
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    tokens = []
    for match in _TOKEN.finditer(raw.decode("utf-8")):
        if match.group(4):
            raise ValueError("unterminated string or control character")
        if match.lastindex:
            tokens.append(match.group(match.lastindex))
    if not tokens or tokens[0] != "{" or tokens[-1] != "}":
        raise ValueError("not an object")

    def string(token):
        if not token.startswith('"'):
            raise ValueError("string expected")
        value = json.loads(token)
        value.encode("utf-8")          # a lone surrogate is an error
        return value

    result = None
    tokens = iter(tokens[1:])

    def take():
        token = next(tokens, None)
        if token is None:
            raise ValueError("unexpected end")
        return token

    token = take()
    while token != "}":
        if not token.startswith('"') or take() != ":":
            raise ValueError("key and colon expected")
        key, value = token[1:-1], take()      # keys are compared as written (escapes are not decoded)
        if value in {",", ":"}:
            raise ValueError("value expected")
        if value in {"{", "["}:
            depth = 1
            while depth:
                inner = take()
                depth += 1 if inner in {"{", "["} else -1 if inner in {"}", "]"} else 0
        if key == "name":
            string(value)
        elif key == "type":
            text = string(value)
            if text in {"module", "commonjs"}:
                result = text
        elif key == "exports" and value.startswith('"'):
            string(value)
        token = take()
        if token == ",":
            token = take()
            if token == "}":
                raise ValueError("trailing comma")
        elif token != "}":
            raise ValueError("comma expected")
    return result


def nearest_package_type(path: str):
    """最も近い package.json の "type"。node_modules という名前のディレクトリは越えない。"""
    current = os.path.dirname(path)
    while os.path.dirname(current) != current and os.path.basename(current) != "node_modules":
        candidate = os.path.join(current, "package.json")
        try:
            with open(candidate, "rb") as stream:
                raw = stream.read()
        except OSError:           # missing, a directory, unreadable: keep looking upwards
            current = os.path.dirname(current)
            continue
        try:
            return package_type(raw)
        except ValueError as error:
            raise InvalidPackageConfig(f"Invalid package config {candidate}: {error}") from None
    return None


def file_goal(path):
    """(goal, reason)。goal が None なら、中身で決める(構文の検出)。"""
    real = os.path.realpath(path)          # Node resolves symbolic links before it looks at the name
    name = os.path.basename(real)
    if name.endswith(".mjs"):
        return "module", "extension"
    if name.endswith(".cjs"):
        return "commonjs", "extension"
    if name.endswith(".js"):
        kind = nearest_package_type(real)
        if kind:
            return kind, "package-type"
    return None, None


def has_esm_statement(source, tokens, offset):
    """CommonJS としての最初の誤りが import 文・export 文・import.meta か(Node はそれだけで Module とする)。"""
    for index, token in enumerate(tokens):
        if token["offset"] > offset:
            break
        if token["value"] not in {"import", "export"}:
            continue
        before = tokens[index - 1]["value"] if index else ""
        # the tokens can stop at the error, so what follows the word is read from the source
        after = source[token["offset"] + len(token["value"]):].lstrip()[:1]
        if before not in {".", "?."} and after not in {":", "("}:
            return True
    return False


def _first_esm_only_offset(tree):
    """Module の木で、CommonJS では書けない宣言・式のうち最初のものの位置(無ければ None)。"""
    found = []
    for statement in tree["body"]:
        kind = statement["type"]
        if kind.startswith(("Import", "Export")) and kind != "ImportExpression":
            found.append(statement["range"][0])
        elif kind == "ClassDeclaration" or kind == "VariableDeclaration" and statement["kind"] != "var":
            if kind == "ClassDeclaration":
                names = [statement["id"]["name"]]
            else:
                names = [name for item in statement["declarations"] for name in bound_names(item["id"])]
            if any(name in WRAPPER_NAMES for name in names):
                found.append(statement["range"][0])
    pending = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            if node.get("type") == "MetaProperty" and node["meta"]["name"] == "import":
                found.append(node["range"][0])
            pending.extend(value for value in node.values() if isinstance(value, (dict, list)))
    return min(found, default=None)


def _directly_in_substitution(tokens, offset):
    """offset が、テンプレートの ${…} の直下(括弧にも条件演算子にも包まれていない)の await の次か。

    V8 はここで `}` を求めるので文面が変わる。`${await /a/}` のように、await の次でない位置の誤りは "Unexpected token"。
    """
    stack = [[None, 0]]
    previous = before = None
    for token in tokens:
        if token["offset"] >= offset:
            break
        kind, value = token["type"], token["value"]
        before, previous = previous, value
        if kind.endswith("TEMPLATE_HEAD"):
            stack.append(["template", 0])
        elif kind.endswith("TEMPLATE_TAIL"):
            stack.pop()
        elif kind.endswith("TEMPLATE_MIDDLE"):
            stack[-1][1] = 0
        elif value in {"(", "[", "{"} and not kind.endswith(("STRING", "REGEXP")):
            stack.append([value, 0])
        elif value in {")", "]", "}"} and not kind.endswith(("STRING", "REGEXP")) and len(stack) > 1:
            stack.pop()
        elif value == "?":
            stack[-1][1] += 1
        elif value == ":" and stack[-1][1]:
            stack[-1][1] -= 1
    # `await ++x` reads as `(await++) x` in CommonJS: the expression before the error is complete there too.
    complete = previous == "await" or previous in {"++", "--"} and before == "await"
    return complete and stack[-1] == ["template", 0]


def node_keeps_commonjs(source, module_tree, module_tokens, error):
    """Module としては読めるファイルを、Node が Module に読み直さず CommonJS の誤りのまま拒否するか。

    Node は V8 の誤りの文面で読み直すかを決める。最上位の await が原因でも、テンプレートの ${…} の直下
    ("Missing } in template expression")と、/…/ を割り算と読んで字句の誤りになる場合("Invalid or
    unexpected token")は、文面が一覧に無いので読み直さない。
    """
    first = _first_esm_only_offset(module_tree)
    if first is not None and first <= error.offset:
        return False
    for token in module_tokens:
        if token["offset"] < error.offset <= token["end"] and token["type"] == "REGEXP":
            char = source[error.offset:error.offset + 1]
            return (any(reason in str(error) for reason in _ILLEGAL_TOKEN_REASONS)
                    or char == "@" or not (char.isascii() and char.isprintable()) or source[error.offset - 1] == "#")
    return _directly_in_substitution(module_tokens, error.offset)


def v8_module_error(source, tree, tokens):
    """Module の文法(acorn と同じ)では通るが、Node(V8)が拒否する最初の形の (位置, 理由)。無ければ None。

    `.mjs` や "type": "module" のファイルを Node と同じに判定するときだけ使う(source_type="auto")。
    明示した Module の読み方は、acorn を正解役にしたまま変えない。
    """
    found = [(token["offset"], "HTML comment in a module") for token in tokens
             if token["value"] == "<" and source.startswith("<!--", token["offset"])]
    # await in a class field initializer: V8 (and acorn) reject it even where top-level await is allowed.
    pending = [(tree, False)]
    while pending:
        node, in_field = pending.pop()
        if isinstance(node, list):
            pending.extend((child, in_field) for child in node)
        elif isinstance(node, dict):
            kind = node.get("type")
            if kind == "AwaitExpression" and in_field:
                found.append((node["range"][0], "await in a class field initializer"))
            if kind in {"FunctionExpression", "FunctionDeclaration", "ArrowFunctionExpression"}:
                in_field = False
            if kind == "PropertyDefinition":
                pending.extend(((node["key"], in_field), (node["value"], True)))
            else:
                pending.extend((child, in_field) for child in node.values() if isinstance(child, (dict, list)))
    return min(found, default=None)
