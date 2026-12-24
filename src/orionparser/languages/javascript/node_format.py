"""Node 24.20.0 と同じ規則で、JavaScript のファイルを Script / Module / CommonJS のどれで読むかを決める。

正解役は Node 自身(tools/conformance/check_js_module_kind.py)。規則の出どころは Node 24.20.0 の
lib/internal/modules/{cjs/loader.js, esm/get_format.js}、src/node_modules.cc(package.json の読み方)、
src/node_contextify.cc(ShouldRetryAsESM: 構文の検出)。V8 の誤りの文面は v8_commonjs.py で求める。
"""
from __future__ import annotations

import json
import os
import re

SOURCE_TYPES = ("auto", "script", "commonjs", "module")
# Node が CommonJS のファイルを包む関数の引数。
WRAPPER_NAMES = ("exports", "require", "module", "__filename", "__dirname")


# Node の src/node_contextify.cc が CommonJS の誤りの文面と比べる 3 つの一覧。
_ESM_ONLY = ("Cannot use import statement outside a module", "Unexpected token 'export'", "Cannot use 'import.meta' outside a module")
_ONLY_IN_COMMONJS = (*(f"Identifier '{name}' has already been declared" for name in WRAPPER_NAMES),
                     "await is only valid in async functions and the top level bodies of modules")
_MAYBE_AWAIT = ("missing ) after argument list", "Unexpected ")


class InvalidPackageConfig(ValueError):
    """package.json が原因で Node がファイルを読めない(ERR_INVALID_PACKAGE_CONFIG か、JSON.parse の SyntaxError)。"""


# One match per token as simdjson indexes them: an operator, a string, or a run of other characters (a quote that
# directly follows such a run belongs to it: `0"1.0"` is one token; a backslash escapes a quote anywhere).
# Group 4 is a string that does not end.
_STRING = r'"(?:[^"\\\x00-\x1f]|\\[^\x00-\x1f])*"'
_TOKEN = re.compile(rf'[ \t\n\r]+|([{{}}\[\]:,])|({_STRING})|((?:\\["\\]|[^ \t\n\r{{}}\[\]:,"])+(?:{_STRING})?)|(")')


class _PackageReader:
    """The part of simdjson's on-demand reader that Node uses: tokens, a position and a depth.

    Skipping a value only counts brackets, so most errors inside a value are not seen.
    """

    def __init__(self, text):
        self.text = text
        self.tokens = []
        for match in _TOKEN.finditer(text):
            if match.group(4):
                raise ValueError("unterminated string or control character")
            if match.lastindex:
                self.tokens.append((match.start(), match.group()))
        self.position = 0
        self.depth = 1

    def peek(self):
        return self.tokens[self.position][1] if self.position < len(self.tokens) else ""

    def take(self):
        token = self.peek()
        self.position += 1
        return token

    def key(self):
        """A key and its colon; the depth becomes that of the value."""
        key = self.take()
        if not key.startswith('"'):
            raise ValueError("key expected")
        if self.take() != ":":
            raise ValueError("colon expected")
        self.depth += 1
        return key[1:-1]      # compared as written: escapes are not decoded

    def string(self):
        token = self.peek()
        if not token.startswith('"'):
            raise ValueError("string expected")
        self.position += 1
        self.depth -= 1
        value = json.loads(token)
        value.encode("utf-8")          # a lone surrogate is an error
        return value

    def skip_to(self, depth):
        """simdjson's skip_child: leave everything deeper than `depth`."""
        if self.depth <= depth:
            return
        token = self.take()
        if token in {"]", "}"} or token not in {"[", "{", ":", ","} and not (token.startswith('"') and self.peek() == ":"):
            self.depth -= 1
            if self.depth <= depth:
                return
        elif token.startswith('"'):
            self.position += 1         # the colon after a key
        while self.position < len(self.tokens):
            token = self.take()
            if token in {"[", "{"}:
                self.depth += 1
            elif token in {"]", "}"}:
                self.depth -= 1
                if self.depth <= depth:
                    return
        raise ValueError("not enough closing braces")

    def raw(self):
        """The text of an object or array. Only the first key of an object is checked."""
        start = self.tokens[self.position][0]
        depth = self.depth - 1
        opening = self.take()
        if self.peek() == {"{": "}", "[": "]"}[opening]:
            self.position += 1
            self.depth = depth
        elif opening == "[":
            self.depth += 1            # inside an array the depth is that of the elements
        elif self.peek().startswith('"'):
            self.key()
        self.skip_to(depth)
        return self.text[start:self.tokens[self.position][0] if self.position < len(self.tokens) else len(self.text)]


def _reject_constant(name):
    raise ValueError(f"{name} is not JSON")


def package_type(raw: bytes):
    """package.json の ("module" / "commonjs" / None, ES モジュールとして読むときだけの誤り)。壊れていれば ValueError。

    Node は simdjson で最上位の項目だけをたどる(_PackageReader)。`exports` と `imports` は、値の文字が `{` か `[` で
    始まれば JSON.parse でも読むが、`node ファイル` がそうするのは ES モジュールとして読むときだけ。甘い所も厳しい所も同じにする。
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    reader = _PackageReader(raw.decode("utf-8"))
    tokens = reader.tokens
    if not tokens or reader.take() != "{" or tokens[-1][1] != "}":
        raise ValueError("not an object")
    result = None
    json_texts = {}
    more = reader.peek() != "}"
    while more:
        key = reader.key()
        first = reader.peek()[:1]
        if key == "name":
            reader.string()
        elif key == "main" and first == '"':
            try:
                reader.string()
            except ValueError:          # the value of "main" is optional
                pass
        elif key == "type":
            value = reader.string()
            if value in {"module", "commonjs"}:
                result = value
        elif key in {"exports", "imports", "scripts"}:
            if first == "{" or first == "[" and key != "scripts":
                json_texts[key] = reader.raw()
            elif first == '"' and key != "scripts":
                json_texts[key] = reader.string()
        reader.skip_to(1)
        separator = reader.take()
        if separator not in {",", "}"}:
            raise ValueError("comma expected")
        more = separator == ","
    for key in ("imports", "exports"):
        if json_texts.get(key, "").startswith(("{", "[")):
            try:
                json.loads(json_texts[key], parse_constant=_reject_constant, parse_int=str)
            except ValueError as error:
                return result, f'"{key}" is not valid JSON: {error}'
    return result, None


def nearest_package_type(path: str):
    """最も近い package.json の package_type。node_modules という名前のディレクトリは越えない。"""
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
            kind, module_error = package_type(raw)
        except ValueError as error:
            raise InvalidPackageConfig(f"Invalid package config {candidate}: {error}") from None
        return kind, module_error and InvalidPackageConfig(f"{candidate}: {module_error}")
    return None, None


def file_goal(path):
    """(goal, reason, 構文の検出で Module になったときの誤り)。goal が None なら、中身で決める(構文の検出)。"""
    real = os.path.realpath(path)          # Node resolves symbolic links before it looks at the name
    name = os.path.basename(real)
    if name.endswith(".mjs"):
        return "module", "extension", None
    if name.endswith(".cjs"):
        return "commonjs", "extension", None
    if name.endswith(".js"):
        kind, module_error = nearest_package_type(real)
        if kind == "module" and module_error:
            raise module_error
        return (kind, "package-type", None) if kind else (None, None, module_error)
    return None, None, None


def has_esm_syntax(message):
    """CommonJS としての最初の誤りが import 文・export・import.meta か(Node はそれだけで Module とする)。"""
    return message.startswith(_ESM_ONLY)


def may_be_module(message):
    """CommonJS としての最初の誤りの文面(V8)が、Module としても読んでみるものか。ほかの文面なら Node はその誤りで拒否する。"""
    return message.startswith((*_ESM_ONLY, *_ONLY_IN_COMMONJS, *_MAYBE_AWAIT))


def html_comment(source, tokens):
    """Module の中の `<!--` の位置(無ければ None)。

    acorn は `a <!--b` を `a < !(--b)` と読むが、V8 は拒否する。Node と同じに判定するとき(source_type="auto")だけ
    使い、明示した Module の読み方は acorn を正解役にしたまま変えない。
    """
    return next((token["offset"] for token in tokens if token["value"] == "<" and source.startswith("<!--", token["offset"])), None)
