"""V8 が CommonJS のファイル(5 つの引数を持つ関数の本体)を読んだときの、最初の構文エラーの文面を求める。

Node 24.20.0 は、この文面だけを見て `.js` を Module に読み直すかを決める(node_format.may_be_module)。
文面は文法の違反の種類だけでなく、V8 のどの関数が誤りに気づくかで決まる。`await` を識別子として読むと、後ろの
`/…/` は割り算になり、正規表現の中身が式として読まれる。そこで、V8 の構文解析器(src/parsing/parser-base.h、
expression-scope.h、scanner-inl.h)と同じ形の再帰下降で、木を作らずに読む。関数の名前は V8 の Parse… に合わせた。

対象は「Module としては正しい」ファイルだけなので、Module でも誤りになる形のうち、読み違えた後の文字列にしか
出てこないもの(同じスコープの二重宣言、strict の関数の引数など)は一部しか見ない。
正解役との突き合わせ: tools/conformance/check_js_module_kind.py detect。
"""
from __future__ import annotations

import sys
import threading

from .identifiers import IDENTIFIER_ESCAPE, identifier_char
from .node_format import WRAPPER_NAMES
from .regexp import check_capture_count, parse_pattern, scan_flags

IMPORT_OUTSIDE = "Cannot use import statement outside a module"
IMPORT_META_OUTSIDE = "Cannot use 'import.meta' outside a module"
AWAIT_OUTSIDE = "await is only valid in async functions and the top level bodies of modules"
UNTERMINATED_ARGUMENTS = "missing ) after argument list"
UNTERMINATED_SUBSTITUTION = "Missing } in template expression"
ILLEGAL = "Invalid or unexpected token"
BAD_TARGET = "Invalid destructuring assignment target"
OCTAL = "Octal literals are not allowed in strict mode."

_KEYWORDS = frozenset("""break case catch class const continue debugger default delete do else enum export extends false finally
    for function if import in instanceof new null return super switch this throw true try typeof var void while with""".split())
_STRICT_WORDS = frozenset("implements interface package private protected public".split())
_IDENTIFIERS = frozenset({"id", "await", "yield", "let", "static", "strict word", "escaped strict word"})
_NAMES = _IDENTIFIERS | _KEYWORDS | {"escaped keyword"}
_LITERALS = frozenset({"null", "true", "false", "number", "string"})
_PUNCTUATORS = tuple(sorted("""{ } ( ) [ ] ; , < > <= >= == != === !== + - * / % ** ++ -- << >> >>> & | ^ ! ~ && || ?? ? ?. : = += -= *= /=
    %= **= <<= >>= >>>= &= |= ^= &&= ||= ??= => . ...""".split(), key=len, reverse=True))
_BINARY = {"|": 6, "^": 7, "&": 8, "==": 9, "!=": 9, "===": 9, "!==": 9, "<": 10, ">": 10, "<=": 10, ">=": 10, "instanceof": 10,
           "in": 10, "<<": 11, ">>": 11, ">>>": 11, "+": 12, "-": 12, "*": 13, "/": 13, "%": 13, "**": 14, "||": 4, "&&": 5, "??": 3}
_ASSIGNMENTS = frozenset("= += -= *= /= %= **= <<= >>= >>>= &= |= ^= &&= ||= ??=".split())
_UNARY = frozenset({"+", "-", "!", "~", "delete", "typeof", "void"})
_TEMPLATES = frozenset({"template span", "template tail"})
_AFTER_LET = frozenset({"{", "[", "id", "static", "let", "yield", "await"})
_AFTER_PROPERTY_NAME = {":": "value", ",": "shorthand", "}": "shorthand or field", "=": "assign", "(": "method", "*": "field",
                        ";": "field"}
_LINE_BREAKS = "\n\r\u2028\u2029"
_HEX = frozenset("0123456789abcdefABCDEF")


class V8SyntaxError(Exception):
    def __init__(self, message, start, end, *, unread=False):
        super().__init__(message)
        self.message, self.start, self.end = message, start, end
        self.unread = unread      # reported at the next token, without reading it

    def overridden_by(self, other):
        """V8 keeps the first error it reports unless a later one ends before it."""
        return other is not None and other.end < self.start


class Token:
    __slots__ = ("type", "start", "end", "line_break", "value", "escaped", "error")

    def __init__(self, type_, start, end, line_break, value="", escaped=False, error=None):
        self.type, self.start, self.end, self.line_break = type_, start, end, line_break
        self.value, self.escaped, self.error = value, escaped, error


class Node:
    """What the later checks ask about an expression: identifier, property, pattern, assignment, call, private name or other."""
    __slots__ = ("kind", "name", "grouped", "start")

    def __init__(self, kind, start, name=None):
        self.kind, self.start, self.name, self.grouped = kind, start, name, False

    @property
    def is_reference(self):
        return self.kind in {"identifier", "property"}


class ExpressionScope:
    """V8's ExpressionScope: errors that count only if the text turns out to be an expression, a pattern or parameters."""

    def __init__(self, kind, lexical=False, is_async=False):
        self.kind = kind                 # expression / arrow head / declaration
        self.lexical = lexical           # a let or const at the top of the file: checked against the wrapper's names
        self.is_async = is_async
        self.errors = {}                 # "expression" / "pattern" -> V8SyntaxError
        self.declaration_error = None
        self.names = []

    def expression_error(self, message, start, end):
        if self.kind != "declaration":
            self.errors.setdefault("expression", V8SyntaxError(message, start, end))

    def pattern_error(self, message, start, end):
        if self.kind == "declaration":
            raise V8SyntaxError(message, start, end)
        self.errors.setdefault("pattern", V8SyntaxError(message, start, end))

    def parameter_error(self, message, start, end):
        if self.kind == "declaration":
            raise V8SyntaxError(message, start, end)
        if self.kind == "arrow head" and self.declaration_error is None:
            self.declaration_error = V8SyntaxError(message, start, end)


class Function:
    """V8's FunctionState and the parts of the function's scope the parser asks about."""

    def __init__(self, *, is_async=False, is_generator=False, strict=False, super_property=False, super_call=False,
                 static_block=False, initializer=False):
        self.is_async, self.is_generator, self.strict = is_async, is_generator, strict
        self.super_property, self.super_call = super_property, super_call
        self.static_block, self.initializer = static_block, initializer
        self.targets = []                # enclosing loops, switches and labels


class Scanner:
    def __init__(self, source):
        self.source = source
        self.current = Token("start", 0, 0, False)
        self.ahead = []
        self.octal = None                # the last legacy octal literal or escape
        self.position = 0
        if source.startswith("#!"):
            self.position = self.line_end(0)

    def line_end(self, index):
        source = self.source
        while index < len(source) and source[index] not in _LINE_BREAKS:
            index += 1
        return index

    def peek(self, distance=0):
        while len(self.ahead) <= distance:
            self.ahead.append(self.scan())
        return self.ahead[distance]

    def next(self):
        self.current = self.peek()
        del self.ahead[0]
        return self.current

    def rescan(self, token):
        """Replace the next token by one read in another way (a regular expression, the rest of a template)."""
        self.ahead = [token]
        self.position = token.end

    def scan(self):
        source, index = self.source, self.position
        line_break = index == 0
        while index < len(source):
            char = source[index]
            if char in _LINE_BREAKS:
                line_break = True
                index += 1
            elif char in " \t\v\f\ufeff\xa0" or (not char.isascii() and char.isspace() and char != "\x85"):
                index += 1
            elif source.startswith("//", index) or source.startswith("<!--", index) or (line_break and source.startswith("-->", index)):
                index = self.line_end(index)
            elif source.startswith("/*", index):
                end = source.find("*/", index + 2)
                if end < 0:
                    return self.finish(Token("illegal", index, len(source), line_break, error=ILLEGAL))
                line_break = line_break or any(char in _LINE_BREAKS for char in source[index:end])
                index = end + 2
            else:
                return self.finish(self.token(index, line_break))
        return self.finish(Token("end", len(source), len(source), line_break))

    def finish(self, token):
        self.position = token.end
        return token

    def token(self, start, line_break):
        source = self.source
        char = source[start]
        if char in "'\"":
            return self.string(start, line_break)
        if char == "`":
            return self.template(start, line_break)
        if char.isdigit() and char.isascii() or char == "." and source[start + 1:start + 2].isdigit() and source[start + 1].isascii():
            return self.number(start, line_break)
        if char == "#":
            if start + 1 < len(source) and (source[start + 1] == "\\" or identifier_char(source[start + 1], True)):
                token = self.word(start + 1, line_break)
                return Token("illegal" if token.error else "private name", start, token.end, line_break, token.value, error=token.error)
            return Token("illegal", start, start + 1, line_break, error=ILLEGAL)
        if char == "\\" or identifier_char(char, True):
            return self.word(start, line_break)
        for text in _PUNCTUATORS:
            if source.startswith(text, start):
                if text == "?." and source[start + 2:start + 3].isdigit():
                    continue
                return Token(text, start, start + len(text), line_break, text)
        return Token("illegal", start, start + 1, line_break, error=ILLEGAL)

    def word(self, start, line_break):
        source, index, chars, escaped = self.source, start, [], False
        while index < len(source):
            char = source[index]
            if char == "\\":
                match = IDENTIFIER_ESCAPE.match(source, index)
                code = int(match[1] or match[2], 16) if match else 0x110000
                if code > 0x10ffff or not identifier_char(chr(code), not chars):
                    if source[index + 1:index + 2] != "u" or match and code <= 0x10ffff:
                        message = ILLEGAL
                    else:
                        message = "Undefined Unicode code-point" if match else "Invalid Unicode escape sequence"
                    return Token("illegal", start, index + 1, line_break, error=message)
                char, index, escaped = chr(code), match.end(), True
            elif identifier_char(char, not chars):
                index += 1
            else:
                break
            chars.append(char)
        name = "".join(chars)
        if name in _STRICT_WORDS or escaped and name in {"let", "static"}:
            kind = "escaped strict word" if escaped else "strict word"
        elif name in {"await", "yield", "let", "static"}:
            kind = name
        elif name in _KEYWORDS:
            kind = "escaped keyword" if escaped else name
        else:
            kind = "id"
        # V8 compares lengths to find escapes, and has already stepped into a character outside the BMP that follows.
        escaped = escaped or index < len(source) and source[index] > "\uffff"
        return Token(kind, start, index, line_break, name, escaped)

    def digits(self, index, allowed):
        """The end of a run of digits with separators, and the error in the separators."""
        source = self.source
        separated = False
        while index < len(source) and (source[index] in allowed or source[index] == "_"):
            if source[index] == "_":
                if separated or source[index + 1:index + 2] == "_":
                    return index + 1, "Only one underscore is allowed as numeric separator"
                separated = True
            else:
                separated = False
            index += 1
        return index, "Numeric separators are not allowed at the end of numeric literals" if separated else None

    def number(self, start, line_break):
        source, decimal = self.source, "0123456789"
        error = None
        radix = {"x": _HEX, "o": "01234567", "b": "01"}.get(source[start + 1:start + 2].lower()) if source[start] == "0" else None
        integer = True
        if radix:
            index = start + 2
            if source[index:index + 1] == "" or source[index] not in radix:
                error = ILLEGAL
            else:
                index, error = self.digits(index, radix)
        else:
            legacy = source[start] == "0" and source[start + 1:start + 2] and source[start + 1] in decimal
            if legacy:
                index = start
                while source[index:index + 1] and source[index] in decimal:
                    index += 1
                octal = not set(source[start:index]) & {"8", "9"}
                message = OCTAL if octal else "Decimals with leading zeros are not allowed in strict mode."
                if source[index:index + 1] == "_":
                    error = "Numeric separator can not be used after leading 0."
                integer = False
            else:
                index, error = (start, None) if source[start] == "." else self.digits(start, decimal)
                if source[start] == "0" and source[start + 1:start + 2] == "_":
                    error = "Numeric separator can not be used after leading 0."
                octal = False
            if not error and not octal and source[index:index + 1] == ".":
                integer = False
                index += 1
                if source[index:index + 1] == "_":
                    error = ILLEGAL
                else:
                    index, error = self.digits(index, decimal)
            if legacy:
                self.octal = V8SyntaxError(message, start, index)
        if not error and integer and source[index:index + 1] == "n":
            index += 1
        elif not error and not radix and source[index:index + 1] in {"e", "E"} and not (legacy and octal):
            index += 1
            if source[index:index + 1] in {"+", "-"}:
                index += 1
            if not source[index:index + 1] or source[index] not in decimal:
                error = ILLEGAL
            else:
                index, error = self.digits(index, decimal)
        if not error and index < len(source) and (source[index] in decimal or source[index] == "\\" or identifier_char(source[index], True)):
            error = ILLEGAL
        return Token("illegal" if error else "number", start, max(index, start + 1), line_break, source[start:index], error=error)

    def escape(self, index, in_template):
        """The end of the escape whose backslash is at `index`, and its error."""
        source = self.source
        char = source[index + 1:index + 2]
        if char == "\r" and source[index + 2:index + 3] == "\n":
            return index + 3, None
        if char == "x":
            digits = source[index + 2:index + 4]
            if len(digits) < 2 or not _HEX.issuperset(digits):
                return index + 2, "Invalid hexadecimal escape sequence"
            return index + 4, None
        if char == "u":
            if source[index + 2:index + 3] == "{":
                end = index + 3
                while source[end:end + 1] and source[end] in _HEX:
                    end += 1
                if end == index + 3 or source[end:end + 1] != "}":
                    return end, "Invalid Unicode escape sequence"
                if int(source[index + 3:end], 16) > 0x10ffff:
                    return end, "Undefined Unicode code-point"
                return end + 1, None
            digits = source[index + 2:index + 6]
            if len(digits) < 4 or not _HEX.issuperset(digits):
                return index + 2, "Invalid Unicode escape sequence"
            return index + 6, None
        if char and char in "0123456789" and (char != "0" or source[index + 2:index + 3] in tuple("0123456789")):
            if in_template:
                return index + 2, "Octal escape sequences are not allowed in template strings."
            message = "\\8 and \\9 are not allowed in strict mode." if char in "89" else "Octal escape sequences are not allowed in strict mode."
            self.octal = V8SyntaxError(message, index, index + 1)
        return index + 2, None

    def string(self, start, line_break):
        source, quote, index = self.source, self.source[start], start + 1
        while index < len(source) and source[index] != quote:
            if source[index] in "\n\r":
                return Token("illegal", start, index, line_break, error=ILLEGAL)
            if source[index] == "\\" and index + 1 < len(source):
                index, error = self.escape(index, False)
                if error:
                    return Token("illegal", start, index, line_break, error=error)
            else:
                index += 1
        if index >= len(source):
            return Token("illegal", start, len(source), line_break, error=ILLEGAL)
        return Token("string", start, index + 1, line_break, source[start + 1:index])

    def template(self, start, line_break=False):
        """A piece of a template from its opening ` or the } that ends a substitution. `error` is a bad escape."""
        source, index, error = self.source, start + 1, None
        while index < len(source):
            if source[index] == "`":
                return Token("template tail", start, index + 1, line_break, error=error)
            if source.startswith("${", index):
                return Token("template span", start, index + 2, line_break, error=error)
            if source[index] == "\\":
                index, problem = self.escape(index, True)
                error = error or problem
            else:
                index += 1
        return Token("template span", start, len(source), line_break, error=error)

    def regexp(self, start, line_break):
        source, index, in_class = self.source, start + 1, False
        while index < len(source) and source[index] not in _LINE_BREAKS and (in_class or source[index] != "/"):
            if source[index] == "\\":
                index += 1
                if index == len(source) or source[index] in _LINE_BREAKS:
                    break
            elif source[index] == "[":
                in_class = True
            elif source[index] == "]":
                in_class = False
            index += 1
        if index >= len(source) or source[index] != "/":
            return Token("illegal", start, index, line_break, error="Invalid regular expression: missing /")
        end = index + 1
        while end < len(source) and identifier_char(source[end], False):
            end += 1
        flags = source[index + 1:end]
        if len(set(flags)) < len(flags) or not set(flags) <= set("dgimsuvy") or {"u", "v"} <= set(flags):
            return Token("illegal", start, end, line_break, error="Invalid regular expression flags")
        error = None if self.valid_pattern(source[start + 1:index], flags) else "Invalid regular expression"
        return Token("illegal" if error else "regexp", start, end, line_break, error=error)

    @staticmethod
    def valid_pattern(pattern, flags):
        captures, named, in_class, index = 0, False, False, 0
        while index < len(pattern):
            char = pattern[index]
            if char == "\\":
                index += 1
            elif char in "[]":
                in_class = char == "["
            elif char == "(" and not in_class:
                group = pattern.startswith("(?<", index) and pattern[index + 3:index + 4] not in {"=", "!"}
                named = named or group
                captures += group or pattern[index + 1:index + 2] != "?"
            index += 1

        def failure(offset, message):
            return ValueError(message)
        try:
            active, _ = scan_flags(flags, 0, 2024)
            check_capture_count(captures, 0, failure)
            parse_pattern(pattern, active, 0, captures, named, failure, False, [], [])
        except ValueError:
            return False
        return True


class V8Parser(Scanner):
    """A recogniser with the control flow of V8's ParserBase, for a file wrapped in Node's CommonJS function."""

    def __init__(self, source):
        super().__init__(source)
        self.function = Function()
        self.scopes = []                 # expression scopes
        self.accept_in = True
        self.blocks = 0                  # nesting of block scopes inside the current function
        self.nesting = 0                 # nesting of functions and classes
        self.arrow_is_async = False      # of the arrow head just read
        self.classes = []                # (declared private names, references) of the enclosing classes

    # ---- tokens and errors ----
    def check(self, kind):
        if self.peek().type == kind:
            self.next()
            return True
        return False

    def is_word(self, token, word):
        return token.type == "id" and token.value == word

    def expect(self, kind):
        token = self.next()
        if token.type != kind:
            self.unexpected(token)

    def fail(self, message, token=None, *, unread=False):
        token = token or self.current
        raise V8SyntaxError(message, token.start, token.end, unread=unread)

    def unexpected(self, token, *, unread=False):
        kind = token.type
        if kind == "illegal":
            message = token.error
        elif kind == "end":
            message = "Unexpected end of input"
        elif kind in {"number", "string"}:
            message = "Unexpected " + kind
        elif kind in {"await", "enum"}:
            message = "Unexpected reserved word"
        elif kind in {"let", "static", "yield", "strict word"} and self.function.strict:
            message = "Unexpected strict mode reserved word"
        elif kind in {"id", "private name", "let", "static", "yield", "strict word"}:
            message = f"Unexpected identifier '{'#' if kind == 'private name' else ''}{token.value}'"
        elif kind in _TEMPLATES:
            message = "Unexpected template string"
        elif kind.startswith("escaped"):
            message = "Keyword must not contain escaped characters"
        else:
            message = f"Unexpected token '{token.value}'"
        self.fail(message, token, unread=unread)

    def expect_semicolon(self):
        token = self.peek()
        if token.type == ";":
            self.next()
        elif not token.line_break and token.type not in {"}", "end"}:
            if self.current.type == "await" and not self.function.is_async:
                self.fail(AWAIT_OUTSIDE)
            self.unexpected(self.next())

    # ---- expression scopes ----
    @property
    def scope(self):
        return self.scopes[-1]

    def in_scope(self, scope, read, accept_in=None):
        """read() inside an expression scope. Errors recorded there are reported even after a failure (V8 goes on)."""
        outer, self.accept_in = self.accept_in, self.accept_in if accept_in is None else accept_in
        self.scopes.append(scope)
        try:
            return read()
        except V8SyntaxError as error:
            recorded = scope.errors.get("expression")
            if error.overridden_by(recorded):
                raise recorded from None
            raise
        finally:
            self.scopes.pop()
            self.accept_in = outer

    def validated(self, read, accept_in=None):
        scope = ExpressionScope("expression")
        result = self.in_scope(scope, read, accept_in)
        if "expression" in scope.errors:
            raise scope.errors["expression"]
        return result

    def accumulate(self, items):
        """Run each step of `items` with fresh errors and keep the first error of each kind (V8's AccumulationScope)."""
        scope, kept = self.scope, {}
        try:
            for _ in items:
                for kind, error in scope.errors.items():
                    kept.setdefault(kind, error)
                scope.errors = {}
        finally:
            for kind, error in scope.errors.items():
                kept.setdefault(kind, error)
            scope.errors = kept

    def with_in(self, read, accept_in=True):
        outer, self.accept_in = self.accept_in, accept_in
        try:
            return read()
        finally:
            self.accept_in = outer

    def in_function(self, function, read):
        outer = self.function, self.blocks
        self.function, self.blocks = function, 0
        self.nesting += 1
        try:
            return read()
        finally:
            self.function, self.blocks = outer
            self.nesting -= 1

    def variable(self, token):
        """An identifier in the current expression scope: a use, or the declaration of a let / const."""
        if self.scopes:
            scope = self.scope
            if scope.kind == "arrow head":
                scope.names.append(token.value)
            elif scope.lexical:
                if token.value == "let":
                    self.fail("let is disallowed as a lexically bound name", token)
                self.declare(token.value, token.start, token.end)
        return Node("identifier", token.start, token.value)

    def declare(self, name, start, end):
        if name in WRAPPER_NAMES and not self.blocks and not self.nesting:
            raise V8SyntaxError(f"Identifier '{name}' has already been declared", start, end)

    # ---- identifiers ----
    def valid_identifier(self, token, function=None):
        function = function or self.function
        if token.type == "id":
            return True
        if token.type == "await":
            return not (function.is_async or function.static_block)
        if token.type == "yield":
            return not function.is_generator and not self.function.strict
        return token.type in {"let", "static", "strict word", "escaped strict word"} and not self.function.strict

    def classify_identifier(self, token):
        if token.value == "arguments" and self.function.initializer:
            self.fail("'arguments' is not allowed in class field initializer or static initialization block", token)
        if not self.valid_identifier(token):
            self.unexpected(token)
        if token.type == "await":
            for scope in reversed(self.scopes):
                if scope.kind == "arrow head" and scope.is_async:
                    scope.parameter_error("Can not use 'await' as identifier inside an async function", token.start, token.end)
        return token

    def identifier(self, function=None):
        token = self.next()
        if not self.valid_identifier(token, function):
            self.unexpected(token)
        return token

    def is_strict_target(self, node):
        return node.kind == "identifier" and self.function.strict and node.name in {"eval", "arguments"}

    # ---- statements ----
    def first_error(self):
        """The message of the first error, or None if V8 accepts the file."""
        try:
            self.statement_list("end", directives=True)
            error = None
        except V8SyntaxError as found:
            error = found
        if self.function.strict and self.octal and (error is None or error.overridden_by(self.octal)):
            error = self.octal
        return error

    def statement_list(self, end, directives=False):
        while directives and self.peek().type == "string":
            token = self.peek()
            self.statement_list_item()
            # the statement is a directive only if it is the string alone
            if self.current is not token and not (self.current.type == ";" and self.only_string(token)):
                break
            if token.value == "use strict":
                self.function.strict = True
        while self.peek().type != end:
            self.statement_list_item()

    def only_string(self, token):
        between = Scanner(self.source)
        between.position = token.end
        return between.scan().start == self.current.start

    def starts_let(self):
        kind = self.peek(1).type
        return kind in _AFTER_LET or kind in {"strict word", "escaped strict word"} and not self.function.strict

    def starts_async_function(self):
        token = self.peek()
        return (self.is_word(token, "async") and not token.escaped and self.peek(1).type == "function"
                and not self.peek(1).line_break)

    def statement_list_item(self):
        token = self.peek()
        kind = token.type
        if kind == "function":
            self.next()
            self.hoistable_declaration(False)
        elif kind == "class":
            self.next()
            self.class_declaration()
        elif kind in {"var", "const"} or kind == "let" and self.starts_let():
            self.variable_declarations()
            self.expect_semicolon()
        elif (self.is_word(token, "using") and not token.escaped
              and self.peek(1).type == "id" and not self.peek(1).line_break):
            self.variable_declarations()
            self.expect_semicolon()
        elif self.starts_async_function():
            self.next()
            self.next()
            self.hoistable_declaration(True)
        else:
            self.statement(labelled_function=True)

    def hoistable_declaration(self, is_async):
        is_generator = self.check("*")
        if self.peek().type == "(":
            self.next()
            self.fail("Function statements require a function name")
        self.identifier()
        self.function_literal(Function(is_async=is_async, is_generator=is_generator, strict=self.function.strict))

    def class_declaration(self):
        start = self.current.start
        name = self.identifier()
        self.validated(lambda: self.class_literal(name))
        self.declare(name.value, start, self.current.end)

    def statement(self, labels=(), labelled_function=False):
        token = self.peek()
        kind = token.type
        method = self._STATEMENTS.get(kind)
        if method:
            method(self, labels) if kind in {"do", "while", "for", "switch", "{"} else method(self)
        elif kind == ";":
            self.next()
        elif kind == "function":
            self.fail("In strict mode code, functions can only be declared at top level or inside a block." if self.function.strict else
                      "In non-strict mode code, functions can only be declared at top level, inside a block, or as the body of an if statement.",
                      token)
        elif kind == "var":
            self.variable_declarations()
            self.expect_semicolon()
        elif self.starts_async_function():
            self.fail("Async functions can only be declared at the top level or inside a block.", token)
        else:
            self.expression_or_labelled_statement(labels, labelled_function)

    def expression_or_labelled_statement(self, labels, labelled_function):
        token = self.peek()
        if token.type == "class":
            self.unexpected(self.next())
        if token.type == "let":
            following = self.peek(1)
            if following.type == "[" or following.type in {"{", "id"} and not following.line_break:
                self.fail("Lexical declaration cannot appear in a single-statement context", token)
        node = self.validated(self.expression_cover, True)
        if (self.peek().type == ":" and token.type in _IDENTIFIERS and node.kind == "identifier" and not node.grouped
                and self.current is token):
            if any(token.value in target[1] for target in self.function.targets) or token.value in labels:
                self.fail(f"Label '{token.value}' has already been declared")
            self.next()
            if self.peek().type == "function" and not self.function.strict and labelled_function:
                self.function_declaration()
            else:
                self.targeted("label", (*labels, token.value), lambda: self.statement((*labels, token.value), labelled_function))
            return
        self.expect_semicolon()

    def function_declaration(self):
        self.next()
        if self.check("*"):
            self.fail("Generators can only be declared at the top level or inside a block.")
        self.hoistable_declaration(False)

    def targeted(self, kind, labels, read):
        self.function.targets.append((kind, labels))
        try:
            read()
        finally:
            self.function.targets.pop()

    def scoped(self, read):
        """read() inside a block scope: its declarations do not meet the wrapper's names."""
        self.blocks += 1
        try:
            return read()
        finally:
            self.blocks -= 1

    def block(self, labels=()):
        self.expect("{")
        self.scoped(lambda: self.statement_list("}"))
        self.next()

    def expression(self):
        return self.validated(self.expression_cover, True)

    def parenthesized(self):
        self.expect("(")
        self.expression()
        self.expect(")")

    def scoped_statement(self):
        if self.function.strict or self.peek().type != "function":
            self.statement()
        else:
            self.scoped(self.function_declaration)

    def if_statement(self):
        self.next()
        self.parenthesized()
        self.scoped_statement()
        if self.check("else"):
            self.scoped_statement()

    def do_statement(self, labels):
        self.next()
        self.targeted("loop", labels, self.statement)
        self.expect("while")
        self.parenthesized()
        self.check(";")

    def while_statement(self, labels):
        self.next()
        self.parenthesized()
        self.targeted("loop", labels, self.statement)

    def jump_statement(self):
        kind = self.next().type
        token = self.peek()
        label = None
        if not token.line_break and token.type not in {";", "}", "end"}:
            label = self.identifier().value
        targets = self.function.targets
        if label is None:
            found = any(target[0] == "loop" or target[0] == "switch" and kind == "break" for target in targets)
        else:
            found = any(label in target[1] and (kind == "break" or target[0] == "loop") for target in targets)
        if not found:
            if label is None:
                self.fail("Illegal break statement" if kind == "break" else "Illegal continue statement: no surrounding iteration statement")
            if any(label in target[1] for target in targets):
                self.fail(f"Illegal continue statement: '{label}' does not denote an iteration statement")
            self.fail(f"Undefined label '{label}'")
        self.expect_semicolon()

    def return_statement(self):
        self.next()
        if self.function.static_block:
            self.fail("Illegal return statement")
        token = self.peek()
        if not token.line_break and token.type not in {";", "}", "end"}:
            self.expression()
        self.expect_semicolon()

    def throw_statement(self):
        self.next()
        if self.peek().line_break:
            self.fail("Illegal newline after throw")
        self.expression()
        self.expect_semicolon()

    def with_statement(self):
        self.next()
        if self.function.strict:
            self.fail("Strict mode code may not include a with statement")
        self.parenthesized()
        self.scoped(self.statement)

    def switch_statement(self, labels):
        self.next()
        self.parenthesized()
        self.targeted("switch", labels, lambda: self.scoped(self.switch_body))

    def switch_body(self):
        self.expect("{")
        default_seen = False
        while self.peek().type != "}":
            if self.check("case"):
                self.expression()
            else:
                self.expect("default")
                if default_seen:
                    self.fail("More than one default clause in switch statement")
                default_seen = True
            self.expect(":")
            while self.peek().type not in {"case", "default", "}"}:
                self.statement_list_item()
        self.next()

    def try_statement(self):
        self.next()
        self.block()
        if self.peek().type not in {"catch", "finally"}:
            self.fail("Missing catch or finally after try")
        if self.check("catch"):
            if self.check("("):
                if self.peek().type in _IDENTIFIERS:
                    self.identifier()
                else:
                    self.scoped(lambda: self.in_scope(ExpressionScope("declaration"), self.binding_pattern))
                self.expect(")")
            self.block()
        if self.check("finally"):
            self.block()

    def debugger_statement(self):
        self.next()
        self.expect_semicolon()

    # ---- declarations ----
    def in_or_of(self):
        token = self.peek()
        return token.type == "in" or self.is_word(token, "of") and not token.escaped

    def variable_declarations(self, in_for=False):
        """The names' count, and whether the first has an initializer (for for-in / for-of)."""
        kind = self.next().type
        scope = ExpressionScope("declaration", lexical=kind != "var")
        return self.in_scope(scope, lambda: self.declarators(kind, in_for))

    def declarators(self, kind, in_for):
        count, initialized, simple = 0, False, True
        while True:
            start = self.peek().start
            simple = self.peek().type in _IDENTIFIERS
            count += 1
            if simple:
                token = self.classify_identifier(self.next())
                if self.function.strict and token.value in {"eval", "arguments"}:
                    self.fail("Unexpected eval or arguments in strict mode")
                self.variable(token)
            else:
                self.binding_pattern()
            if self.check("="):
                initialized = True
                self.with_in(self.assignment, not in_for)
            elif (not in_for or not self.in_or_of()) and (kind not in {"var", "let"} or not simple):
                raise V8SyntaxError(f"Missing initializer in {'const' if simple else 'destructuring'} declaration", start, self.current.end)
            if not self.check(","):
                return count, initialized, simple

    def binding_pattern(self):
        token = self.peek()
        if token.type in _IDENTIFIERS:
            self.classify_identifier(self.next())
            if self.function.strict and token.value in {"eval", "arguments"}:
                self.fail("Unexpected eval or arguments in strict mode")
            return self.variable(token)
        if token.type == "[":
            return self.array_literal()
        if token.type == "{":
            return self.object_literal()
        return self.unexpected(self.next())

    # ---- for ----
    def for_statement(self, labels):
        self.scoped(lambda: self.for_parts(labels))

    def for_parts(self, labels):
        self.next()
        is_await = self.function.is_async and self.check("await")
        self.expect("(")
        token = self.peek()
        starts_with_let = token.type == "let"
        if token.type in {"var", "const"} or starts_with_let and self.starts_let():
            count, initialized, simple = self.variable_declarations(in_for=True)
            if self.in_or_of():
                is_of = self.next().type != "in"
                where = "for-await-of" if is_await else "for-of" if is_of else "for-in"
                if count != 1:
                    self.fail(f"Invalid left-hand side in {where} loop: Must have a single binding.", token)
                if initialized and (is_of or self.function.strict or token.type != "var" or not simple):
                    self.fail(f"{where} loop variable declaration may not have an initializer.", token)
                return self.for_each_rest(is_of, labels)
        elif token.type != ";":
            scope = ExpressionScope("expression")
            is_of = self.in_scope(scope, lambda: self.for_target(token, starts_with_let, is_await), accept_in=False)
            if is_of is not None:
                return self.for_each_rest(is_of, labels)
            if "expression" in scope.errors:
                raise scope.errors["expression"]
        if is_await:
            self.unexpected(self.next())
        self.expect(";")
        if self.peek().type != ";":
            self.expression()
        self.expect(";")
        if self.peek().type != ")":
            self.expression()
        self.expect(")")
        return self.targeted("loop", labels, self.statement)

    def for_target(self, first, starts_with_let, is_await):
        """True (of) / False (in) for a loop over a value, None for the first part of an ordinary loop."""
        node = self.left_hand_side() if is_await else self.expression_cover()
        after_async = self.is_word(self.current, "async") and not self.current.escaped
        if not self.in_or_of():
            return None
        is_of = self.next().type != "in"
        if is_of and not is_await and (starts_with_let or after_async):
            self.fail("The left-hand side of a for-of loop may not " + ("start with 'let'." if starts_with_let else "be 'async'."), first)
        if node.kind == "pattern":
            self.validate_pattern(node, first.start, node.start)
        elif not node.is_reference or self.is_strict_target(node):
            self.rewrite_target(node, first.start, self.current.start, "Invalid left-hand side in for-loop", False)
        return is_of

    def for_each_rest(self, is_of, labels):
        if is_of:
            self.with_in(self.assignment)
        else:
            self.expression()
        self.expect(")")
        self.targeted("loop", labels, self.statement)

    # ---- expressions ----
    def expression_cover(self):
        """ParseExpressionCoverGrammar: a comma list that may turn out to be arrow parameters."""
        last = None

        def items():
            nonlocal last
            while True:
                yield
                if self.peek().type == "...":
                    last = self.arrow_rest()
                    return
                start = self.peek().start
                node = self.assignment_cover()
                self.classify_arrow_parameter(node, start)
                last = Node("other", start) if last else node
                if not self.check(","):
                    return
                if self.peek().type == ")" and self.peek(1).type == "=>":
                    return
        self.accumulate(items())
        return last

    def arrow_rest(self):
        ellipsis = self.next()
        start = self.peek().start
        node = self.binding_pattern()
        self.classify_arrow_parameter(node, start)
        if self.peek().type == "=":
            self.fail("Rest parameter may not have a default initializer")
        if self.peek().type == ",":
            self.fail("Rest parameter must be last formal parameter")
        if self.peek().type != ")" or self.peek(1).type != "=>":
            self.unexpected(ellipsis)
        return Node("other", start)

    def classify_arrow_parameter(self, node, start):
        scope = self.scope
        if node.grouped or node.kind not in {"identifier", "pattern", "assignment"}:
            scope.parameter_error(BAD_TARGET, start, self.current.end)
        elif self.is_strict_target(node) and scope.kind == "arrow head":
            scope.parameter_error("Unexpected eval or arguments in strict mode", start, self.current.end)

    def assignment(self):
        return self.validated(self.assignment_cover)

    def assignment_cover(self):
        token = self.peek()
        start = token.start
        if token.type == "yield" and self.function.is_generator:
            return self.yield_expression()
        node = self.conditional()
        operator = self.peek().type
        if operator == "=>":
            if node.kind != "identifier" and not node.grouped:
                raise V8SyntaxError("Malformed arrow function parameter list", node.start, self.current.start)
            return self.arrow_function(node)
        if operator not in _ASSIGNMENTS:
            return node
        end = self.current.end
        if node.is_reference and not self.is_strict_target(node):
            if node.grouped:
                self.scope.parameter_error(BAD_TARGET, start, end)
            elif node.kind == "property":
                self.scope.parameter_error("Illegal property in declaration context", start, end)
        elif node.kind == "pattern" and operator == "=":
            self.validate_pattern(node, start, end)
        else:
            self.rewrite_target(node, start, end, "Invalid left-hand side in assignment", operator in {"&&=", "||=", "??="})
        self.next()
        self.assignment()
        if operator != "=":
            self.scope.pattern_error(BAD_TARGET, start, self.current.end)
            return Node("other", start)
        return Node("assignment", start)

    def validate_pattern(self, node, start, end):
        errors = self.scope.errors
        if "pattern" in errors:
            raise errors["pattern"]
        if node.grouped:
            raise V8SyntaxError("Invalid left-hand side in assignment", start, end)
        errors.pop("expression", None)

    def rewrite_target(self, node, start, end, message, early):
        if node.kind == "identifier":
            raise V8SyntaxError("Unexpected eval or arguments in strict mode", start, end)
        if node.kind == "call" and not early:      # a run-time error, for the web's sake
            self.scope.pattern_error(BAD_TARGET, start, end)
            return
        raise V8SyntaxError(message, start, end)

    def yield_expression(self):
        token = self.next()
        if token.escaped:
            self.fail("Keyword must not contain escaped characters")
        self.scope.parameter_error("Yield expression not allowed in formal parameter", token.start, token.end)
        if not self.peek().line_break:
            delegating = self.check("*")
            if delegating or self.peek().type not in {"end", ";", "}", "]", ")", ":", ",", "in"}:
                self.assignment_cover()
        return Node("other", token.start)

    def conditional(self):
        start = self.peek().start
        node = self.logical()
        while self.peek().type == "?":        # a loop as in V8, which so accepts `a ? b : () => {} ? c : d`
            self.next()
            self.with_in(self.assignment)
            self.expect(":")
            self.assignment()
            node = Node("other", start)
        return node

    def precedence(self, token):
        return 0 if token.type == "in" and not self.accept_in else _BINARY.get(token.type, 0)

    def logical(self):
        node = self.binary(6)
        kind = self.peek().type
        if kind in {"&&", "||"}:
            return self.binary_rest(node, 4, self.precedence(self.peek()))
        while self.peek().type == "??":
            node = Node("other", self.next().start)
            self.binary(6)
        return node

    def binary(self, least):
        if self.peek().type == "private name":
            node = self.member_name()
            level = self.precedence(self.peek())
            if self.peek().type != "in" or level < least:
                self.fail(f"Unexpected identifier '#{self.current.value}'")
            return self.binary_rest(node, least, level)
        node = self.unary()
        level = self.precedence(self.peek())
        return self.binary_rest(node, least, level) if level >= least else node

    def binary_rest(self, node, least, level):
        while level >= least:
            while self.precedence(self.peek()) == level:
                operator = self.next()
                self.binary(level if operator.type == "**" else level + 1)
                node = Node("other", operator.start)
            level -= 1
        return node

    def unary(self):
        token = self.peek()
        if token.type in _UNARY:
            self.next()
            node = self.unary()
            if token.type == "delete":
                if node.kind == "identifier" and self.function.strict:
                    self.fail("Delete of an unqualified identifier in strict mode.")
                if node.name == "#":
                    self.fail("Private fields can not be deleted")
            self.check_exponent(token)
            return Node("other", token.start)
        if token.type in {"++", "--"}:
            self.next()
            start = self.peek().start
            node = self.unary()
            if not node.is_reference or self.is_strict_target(node):
                self.rewrite_target(node, start, self.current.end, "Invalid left-hand side expression in prefix operation", False)
            return Node("other", token.start)
        if token.type == "await" and self.function.is_async:
            self.next()
            self.scope.parameter_error("Illegal await-expression in formal parameters of async function", token.start, token.end)
            if token.escaped:
                self.fail("Keyword must not contain escaped characters")
            self.unary()
            self.check_exponent(token)
            return Node("other", token.start)
        node = self.left_hand_side()
        if self.peek().type in {"++", "--"} and not self.peek().line_break:
            if not node.is_reference or self.is_strict_target(node):
                self.rewrite_target(node, token.start, self.current.end, "Invalid left-hand side expression in postfix operation", False)
            self.next()
            return Node("other", self.current.start)
        return node

    def check_exponent(self, operator):
        if self.peek().type == "**":
            raise V8SyntaxError("Unary operator used immediately before exponentiation expression. Parenthesis must be used to disambiguate "
                                "operator precedence", operator.start, self.current.end)

    def left_hand_side(self):
        node = self.member()
        if self.peek().type == "(" and node.kind == "identifier" and self.is_word(self.current, "async"):
            if not self.peek().line_break and not self.current.escaped:
                scope = ExpressionScope("arrow head", is_async=True)
                self.in_scope(scope, lambda: self.arguments(maybe_arrow=True))
                if self.peek().type == "=>":
                    self.validate_arrow_head(scope)
                    node = Node("other", node.start)
                    node.grouped = True
                    return node
                if "expression" in scope.errors:
                    raise scope.errors["expression"]
                node = Node("call", node.start)
        in_chain = False
        while True:
            token = self.peek()
            if token.type == "?.":
                self.next()
                in_chain = True
                if self.peek().type == "?.":
                    self.unexpected(self.peek(), unread=True)
                if self.peek().type == ".":
                    self.unexpected(self.next())
                if self.peek().type not in {"(", "["} | _TEMPLATES:
                    self.member_name()
                    node = Node("other", token.start)
                    continue
                token = self.peek()
            if token.type == "[":
                self.index()
                node = Node("property", token.start)
            elif token.type == ".":
                self.next()
                node = self.member_name()
            elif token.type == "(":
                self.arguments()
                node = Node("call", token.start)
            elif token.type in _TEMPLATES:
                if in_chain:
                    self.fail("Invalid tagged template on optional chain", token)
                self.template_literal(tagged=True)
                node = Node("other", token.start)
            else:
                return node
            if in_chain:                 # an optional chain is not a reference, and not a call that may be assigned to
                node.kind = "other"

    def index(self):
        self.next()
        self.with_in(self.expression_cover)
        self.expect("]")

    def member_name(self):
        """The name after a dot, or a private name before `in`."""
        before = self.current.start      # where V8 places the error for an undeclared private name
        token = self.next()
        if token.type == "private name":
            if not self.classes:
                raise self.undeclared(token.value, before)
            self.classes[-1][1].append((token.value, before))
            return Node("property", token.start, "#")
        if token.type not in _NAMES:
            self.unexpected(token)
        return Node("property", token.start)

    def arguments(self, maybe_arrow=False):
        self.next()

        def items():
            while self.peek().type != ")":
                yield
                spread = self.check("...")
                start = self.peek().start
                node = self.with_in(self.assignment_cover)
                if maybe_arrow:
                    self.classify_arrow_parameter(node, start)
                    if spread and node.kind == "assignment":
                        self.scope.parameter_error("Rest parameter may not have a default initializer", start, self.current.end)
                    if spread and self.peek().type == ",":
                        self.scope.parameter_error("Rest parameter must be last formal parameter", start, self.current.end)
                if not self.check(","):
                    return
        try:
            self.accumulate(items())
        except V8SyntaxError as error:
            if error.unread and self.current.end < error.start:
                self.fail(UNTERMINATED_ARGUMENTS)
            raise
        if self.peek().type != ")":
            self.fail(UNTERMINATED_ARGUMENTS)
        self.next()

    def member(self):
        return self.member_rest(self.new_expression() if self.peek().type == "new" else self.primary())

    def member_rest(self, node):
        while True:
            token = self.peek()
            if token.type == "[":
                self.index()
                node = Node("property", token.start)
            elif token.type == ".":
                self.next()
                node = self.member_name()
            elif token.type in _TEMPLATES:
                self.template_literal(tagged=True)
                node = Node("other", token.start)
            else:
                return node

    def new_expression(self):
        token = self.next()
        following = self.peek()
        if following.type == "import" and self.peek(1).type == "(":
            self.fail("Cannot use new with import", following)
        if following.type == ".":
            self.next()
            self.contextual_name("target", "new.target")
            return Node("other", token.start)
        node = self.member()
        if node.kind == "super call":
            self.fail("'super' keyword unexpected here")
        if self.peek().type == "(":
            self.arguments()
        elif self.peek().type == "?.":
            self.fail("Invalid optional chain from new expression", self.peek(), unread=True)
        return Node("other", token.start)

    def contextual_name(self, name, whole):
        token = self.next()
        if token.type != "id" or token.value != name:
            self.unexpected(token)
        if token.escaped:
            self.fail(f"'{whole}' must not contain escaped characters")

    def primary(self):
        token = self.peek()
        kind = token.type
        if kind in _IDENTIFIERS:
            return self.primary_identifier()
        if kind in _LITERALS or kind == "this":
            self.next()
            return Node("other", token.start)
        method = self._PRIMARY.get(kind)
        if method is None:
            return self.unexpected(self.next())
        return method(self) or Node("other", token.start)

    def primary_identifier(self):
        token = self.next()
        is_async = False
        if self.is_word(token, "async") and not token.escaped and not self.peek().line_break:
            following = self.peek()
            if following.type == "function":
                self.next()
                self.function_expression(is_async=True)
                return Node("other", token.start)
            if following.type in _IDENTIFIERS and self.peek(1).type == "=>":
                token, is_async = self.next(), True
        if self.peek().type == "=>":
            scope = ExpressionScope("arrow head", is_async=is_async)
            self.in_scope(scope, lambda: self.variable(self.classify_identifier(token)))
            self.validate_arrow_head(scope)
            node = Node("identifier", token.start, token.value)
            node.name = "async =>" if is_async else node.name
            return node
        return self.variable(self.classify_identifier(token))

    def validate_arrow_head(self, scope):
        for error in (scope.declaration_error, scope.errors.get("pattern")):
            if error:
                raise error
        if len(set(scope.names)) < len(scope.names):
            self.fail("Duplicate parameter name not allowed in this context")
        self.arrow_is_async = scope.is_async

    def arrow_function(self, node):
        token = self.peek()
        if token.line_break:
            self.unexpected(token, unread=True)
        self.next()
        outer = self.function
        function = Function(is_async=self.arrow_is_async, strict=outer.strict, super_property=outer.super_property,
                            super_call=outer.super_call, initializer=outer.initializer)
        if self.peek().type == "{":
            self.next()
            self.with_in(lambda: self.in_function(function, lambda: self.statement_list("}", directives=True)))
            self.next()
        else:
            self.in_function(function, self.assignment)
        return Node("arrow", node.start)

    def group(self):
        start = self.next().start
        if self.check(")"):
            if self.peek().type != "=>":
                self.unexpected(self.current)
            self.arrow_is_async = False
            node = Node("other", start)
            node.grouped = True
            return node
        scope = ExpressionScope("arrow head")

        def read():
            node = self.expression_cover()
            self.expect(")")
            return node
        node = self.in_scope(scope, read, True)
        if self.peek().type == "=>":
            self.validate_arrow_head(scope)
        elif "expression" in scope.errors:
            raise scope.errors["expression"]
        node.grouped = True
        return node

    def regexp_literal(self):
        token = self.peek()
        self.rescan(self.regexp(token.start, token.line_break))
        if self.next().type == "illegal":
            self.unexpected(self.current)

    def template_literal(self, tagged=False):
        def pieces():
            piece = self.next()
            while True:
                if piece.error and not tagged:
                    self.fail(piece.error)
                if piece.type == "template tail":
                    return
                yield
                start = self.peek().start
                self.with_in(self.expression_cover)
                if self.peek().type != "}":
                    raise V8SyntaxError(UNTERMINATED_SUBSTITUTION, start, self.peek().start)
                self.rescan(self.template(self.peek().start))
                piece = self.next()
        for _ in pieces():
            pass

    def super_expression(self):
        self.next()
        kind = self.peek().type
        if self.function.super_property and kind in {".", "[", "?."}:
            if kind == "?." or kind == "." and self.peek(1).type == "private name":
                self.next()
                self.fail("Invalid optional chain from super property" if kind == "?." else "Unexpected private field")
            return Node("other", self.current.start)
        if self.function.super_call and kind == "(":
            return Node("super call", self.current.start)
        return self.fail("'super' keyword unexpected here")

    def import_expression(self):
        self.next()
        if self.check("."):
            if self.is_word(self.peek(), "source") and self.peek(1).type == "(":
                self.next()
            else:
                self.contextual_name("meta", "import.meta")
                self.fail(IMPORT_META_OUTSIDE)
        if self.peek().type != "(":
            self.fail(IMPORT_OUTSIDE)
        self.next()
        if self.peek().type == ")":
            self.fail("import() requires a specifier")
        self.with_in(self.import_arguments)
        return Node("other", self.current.start)

    def import_arguments(self):
        self.assignment_cover()
        if self.check(",") and self.peek().type != ")":
            self.assignment_cover()
            self.check(",")
        self.expect(")")

    def function_expression(self, is_async=False):
        if not is_async:
            self.next()
        is_generator = self.check("*")
        function = Function(is_async=is_async, is_generator=is_generator, strict=self.function.strict)
        if self.peek().type in _IDENTIFIERS:
            self.identifier(function)
        self.function_literal(function)

    def function_literal(self, function, arity=None):
        self.with_in(lambda: self.in_function(function, lambda: self.function_parts(function, arity)))

    def function_parts(self, function, arity):
        self.expect("(")
        count, rest = self.in_scope(ExpressionScope("declaration"), self.formal_parameters)
        self.expect(")")
        if arity == 0 and count:
            self.fail("Getter must not have any formal parameters.")
        if arity == 1 and (count != 1 or rest):
            self.fail("Setter function argument must not be a rest parameter" if rest else "Setter must have exactly one formal parameter.")
        self.expect("{")
        start = self.current.start
        self.statement_list("}", directives=True)
        self.next()
        if function.strict and self.octal and self.octal.start >= start:
            raise self.octal

    def formal_parameters(self):
        count, rest = 0, False
        while self.peek().type != ")":
            rest = self.check("...")
            self.binding_pattern()
            count += 1
            if self.check("="):
                if rest:
                    self.fail("Rest parameter may not have a default initializer")
                self.assignment()
            if rest:
                if self.peek().type == ",":
                    self.fail("Rest parameter must be last formal parameter", self.peek(), unread=True)
                break
            if not self.check(","):
                break
        return count, rest

    # ---- array and object literals ----
    def pattern_element(self):
        """ParsePossibleDestructuringSubPattern"""
        start = self.peek().start
        node = self.with_in(self.assignment_cover)
        scope, end = self.scope, self.current.end
        if node.is_reference and not self.is_strict_target(node):
            if node.kind == "property":
                scope.parameter_error("Illegal property in declaration context", start, end)
                if "expression" in scope.errors:
                    raise scope.errors["expression"]
                scope.errors = {}        # what is inside the brackets does not matter to the pattern around it
            elif node.grouped:
                scope.parameter_error(BAD_TARGET, start, end)
        elif node.grouped or node.kind not in {"pattern", "assignment"}:
            scope.pattern_error(BAD_TARGET, start, end)
        return node

    def array_literal(self):
        start = self.next().start

        def items():
            while not self.check("]"):
                yield
                if self.peek().type != ",":
                    spread = self.peek()
                    if self.check("..."):
                        node = self.pattern_element()
                        if node.kind == "assignment":
                            self.scope.pattern_error(BAD_TARGET, spread.start, self.current.end)
                        if self.peek().type == ",":
                            self.scope.pattern_error("Rest element must be last element", spread.start, self.current.end)
                    else:
                        self.pattern_element()
                if self.peek().type != "]":
                    self.expect(",")
        self.accumulate(items())
        return Node("pattern", start)

    def object_literal(self):
        start = self.next().start
        proto_seen = False

        def items():
            nonlocal proto_seen
            while not self.check("}"):
                yield
                proto_seen = self.object_property(proto_seen) or proto_seen
                if self.peek().type != "}":
                    self.expect(",")
        self.accumulate(items())
        return Node("pattern", start)

    def property_name(self, in_class=False):
        """ParseProperty: (kind, name token or None if computed, is_async, is_generator, whether it is computed)"""
        kind, is_async, is_generator = None, False, False
        token = self.peek()
        if self.is_word(token, "async"):
            self.next()
            following = self.peek()
            if following.type != "*" and following.type in _AFTER_PROPERTY_NAME or following.line_break:
                return _AFTER_PROPERTY_NAME.get(following.type), token, False, False, False
            if token.escaped:
                self.fail("Keyword must not contain escaped characters")
            is_async, kind = True, "method"
        if self.check("*"):
            is_generator, kind = True, "method"
        token = self.peek()
        if kind is None and token.type == "id" and token.value in {"get", "set"}:
            self.next()
            following = self.peek().type
            if following in _AFTER_PROPERTY_NAME:
                return _AFTER_PROPERTY_NAME[following], token, False, False, False
            if token.escaped:
                self.fail("Keyword must not contain escaped characters")
            kind = token.value
            token = self.peek()
        computed = False
        if token.type == "private name":
            self.next()
            if not in_class:
                self.unexpected(token)
        elif token.type == "[":
            self.next()
            self.with_in(self.assignment)
            self.expect("]")
            computed = True
        elif token.type == "..." and kind is None:
            self.next()
            start = self.peek().start
            node = self.pattern_element()
            if not node.is_reference:
                self.scope.parameter_error("`...` must be followed by an identifier in declaration contexts", start, self.current.end)
                self.scope.pattern_error("`...` must be followed by an assignable reference in assignment contexts", start, self.current.end)
            if self.peek().type != "}":
                self.scope.pattern_error("Rest element must be last element", self.current.start, self.current.end)
            return "spread", None, False, False, False
        else:
            self.next()
            if token.type not in _NAMES and token.type not in {"string", "number"}:
                self.unexpected(token)
        if kind is None:
            kind = _AFTER_PROPERTY_NAME.get(self.peek().type)
        return kind, token, is_async, is_generator, computed

    def object_property(self, proto_seen):
        """One property; True if it sets __proto__."""
        first = self.peek()
        kind, token, is_async, is_generator, computed = self.property_name()
        if kind == "spread":
            return False
        if kind == "value":
            is_proto = not computed and self.current.value == "__proto__"
            if is_proto and proto_seen:
                self.scope.expression_error("Duplicate __proto__ fields are not allowed in object literals", self.current.start, self.current.end)
            self.next()
            self.pattern_element()
            return is_proto
        if kind in {"assign", "shorthand", "shorthand or field"}:
            if first.type not in _IDENTIFIERS:
                self.unexpected(self.current if computed else first)
            self.classify_identifier(first)
            node = self.variable(first)
            if self.is_strict_target(node):
                self.scope.pattern_error("Unexpected eval or arguments in strict mode", first.start, first.end)
            if self.check("="):
                try:
                    self.with_in(self.assignment)
                finally:                 # recorded even when the value fails: V8 goes on
                    self.scope.expression_error("Invalid shorthand property initializer", first.start, self.current.end)
            return False
        if kind in {"method", "get", "set"}:
            self.scope.pattern_error(BAD_TARGET, first.start, self.current.end)
            self.function_literal(Function(is_async=is_async, is_generator=is_generator, strict=self.function.strict, super_property=True),
                                  {"get": 0, "set": 1}.get(kind))
            return False
        return self.unexpected(self.next())

    # ---- classes ----
    def class_expression(self):
        self.next()
        name = self.classify_identifier(self.next()) if self.peek().type in _IDENTIFIERS else None
        self.class_literal(name)

    def class_literal(self, name):
        start = self.current.start
        if name and (name.type in {"let", "static", "yield", "strict word", "escaped strict word"} or name.value in {"eval", "arguments"}):
            self.fail("Unexpected eval or arguments in strict mode" if name.type == "id" else "Unexpected strict mode reserved word", name)
        outer = self.function.strict
        self.function.strict = True
        self.nesting += 1
        try:
            derived = self.check("extends")
            if derived:
                self.validated(self.left_hand_side)
            self.expect("{")
            self.classes.append((set(), []))
            try:
                constructor_seen = False
                while self.peek().type != "}":
                    if self.check(";"):
                        continue
                    if self.peek().type == "static" and self.peek(1).type == "{":
                        self.next()
                        function = Function(strict=True, super_property=True, static_block=True, initializer=True)
                        self.with_in(lambda: self.in_function(function, self.block))
                    else:
                        constructor_seen = self.class_element(derived, constructor_seen) or constructor_seen
                self.next()
            except V8SyntaxError as error:
                undeclared = self.leave_class()
                if error.overridden_by(undeclared):
                    raise undeclared from None
                raise
            undeclared = self.leave_class()
            if undeclared:
                raise undeclared
            if self.octal and self.octal.start >= start:
                raise self.octal
        finally:
            self.function.strict = outer
            self.nesting -= 1

    def leave_class(self):
        """The error for a private name that no enclosing class declares."""
        declared, used = self.classes.pop()
        missing = [(name, start) for name, start in used if name not in declared]
        if self.classes:
            self.classes[-1][1].extend(missing)
        elif missing:
            return self.undeclared(*missing[0])
        return None

    @staticmethod
    def undeclared(name, start):
        return V8SyntaxError(f"Private field '#{name}' must be declared in an enclosing class", start, start + 1)

    def class_element(self, derived, constructor_seen):
        """One field or method; True if it is the constructor."""
        first = self.peek()
        is_static = False
        if first.type == "static":
            following = self.peek(1).type
            if following in {"(", "=", ";", "}"}:
                self.next()
                kind, token, is_async, is_generator, computed = _AFTER_PROPERTY_NAME[following], first, False, False, False
            else:
                self.next()
                first, is_static = self.peek(), True
                kind, token, is_async, is_generator, computed = self.property_name(in_class=True)
        else:
            kind, token, is_async, is_generator, computed = self.property_name(in_class=True)
        if kind in {"value", "shorthand", "spread"}:
            self.unexpected(first)
        name = None if computed else token.value
        if token.type == "private name" and not computed:
            if name == "constructor":
                self.fail("Classes may not have a private field named '#constructor'")
            self.classes[-1][0].add(name)
        elif is_static and name == "prototype":
            self.fail("Classes may not have a static property named 'prototype'")
        is_constructor = name == "constructor" and not is_static and token.type != "private name"
        if kind in {"method", "get", "set"}:
            if is_constructor and (kind != "method" or is_async or is_generator or constructor_seen):
                self.fail("A class may only have one constructor" if constructor_seen and kind == "method" and not is_async
                          and not is_generator else "Class constructor may not be a(n) accessor, generator or async method")
            self.function_literal(Function(is_async=is_async, is_generator=is_generator, strict=True, super_property=True,
                                           super_call=is_constructor and derived), {"get": 0, "set": 1}.get(kind))
            return is_constructor
        if name == "constructor" and token.type != "private name":
            self.fail("Classes may not have a field named 'constructor'")
        if self.check("="):
            function = Function(strict=True, super_property=True, initializer=True)
            function.static_block = is_static
            self.with_in(lambda: self.in_function(function, self.assignment))
        self.expect_semicolon()
        return False

    _STATEMENTS = {"{": block, "if": if_statement, "do": do_statement, "while": while_statement, "for": for_statement,
                   "continue": jump_statement, "break": jump_statement, "return": return_statement, "throw": throw_statement,
                   "try": try_statement, "with": with_statement, "switch": switch_statement, "debugger": debugger_statement}
    _PRIMARY = {"(": group, "[": array_literal, "{": object_literal, "/": regexp_literal, "/=": regexp_literal,
                "function": function_expression, "class": class_expression, "super": super_expression, "import": import_expression,
                "template span": template_literal, "template tail": template_literal}


_limit_lock = threading.Lock()


def first_error(source):
    """The first error V8 reports for `source` as a CommonJS file (V8SyntaxError), or None if it accepts it."""
    with _limit_lock:
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(limit, 50_000))   # calls between Python functions do not use the C stack (CPython 3.11+)
        try:
            return V8Parser(source).first_error()
        except RecursionError:                      # V8 has a limit of its own, at a similar depth
            return V8SyntaxError("Maximum call stack size exceeded", 0, 0)
        finally:
            sys.setrecursionlimit(limit)
