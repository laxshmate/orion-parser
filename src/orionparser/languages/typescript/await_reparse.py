"""Where TypeScript's first pass ends a statement that awaits a regular expression.

TypeScript parses a source file with ``await`` as an identifier first.  A module is
then repaired by ``reparseTopLevelAwait``, which keeps the statements of the first
pass wherever the reparsed statements end on one of their boundaries.  In the first
pass ``await /a\\.b/`` is a division followed by arbitrary text, so the boundary may
move and every following statement is then reparsed in the await context.

Only the extent of the first statement matters, so this module follows the token
consumption (and error recovery) of TypeScript's expression parser and builds no tree.
"""
import re

_PUNCTUATORS = (
    ">>>=", "...", "===", "!==", ">>>", "<<=", ">>=", "**=", "&&=", "||=", "??=", "=>", "==", "!=", "<=", ">=",
    "++", "--", "&&", "||", "??", "?.", "<<", ">>", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**",
    "{", "}", "(", ")", "[", "]", ";", ",", "<", ">", "+", "-", "*", "/", "%", "&", "|", "^", "!", "~", "?",
    ":", "=", ".", "@")
_ASSIGNMENTS = {"=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??="}
_BINARY = {"===", "!==", "==", "!=", "<=", ">=", "&&", "||", "??", "<<", ">>", ">>>", "**", "<", ">", "+", "-",
           "*", "/", "%", "&", "|", "^", "in", "instanceof"}
_PREFIX = {"+", "-", "~", "!", "++", "--", "typeof", "void", "delete"}
_RESERVED = {"break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else",
             "enum", "export", "extends", "false", "finally", "for", "function", "if", "import", "in", "instanceof",
             "new", "null", "return", "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void",
             "while", "with"}
_EXPRESSION_KEYWORDS = {"false", "null", "this", "true", "super", "function", "class", "new", "delete", "typeof",
                        "void", "import"}
_STATEMENT_KEYWORDS = {"break", "const", "continue", "debugger", "do", "enum", "export", "for", "if", "import",
                       "return", "switch", "throw", "try", "var", "while", "with"}
_CLOSING = {"arguments": (")", ";"), "array": ("]",), "object": ("}",)}
_EXPECTED_ELEMENT = {"arguments": 1135, "array": 1137, "object": 1136}
_SPACE = re.compile(r"(?:[^\S\r\n\u2028\u2029]|\ufeff)+|[\r\n\u2028\u2029]|//[^\r\n\u2028\u2029]*|/\*.*?(?:\*/|\Z)", re.S)
_NUMBER = re.compile(r"0[xX][\da-fA-F_]*n?|0[oO][0-7_]*n?|0[bB][01_]*n?|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d*)?n?")
_ESCAPE = re.compile(r"\\u(?:[\da-fA-F]{4}|\{[\da-fA-F]+\})")
_STRING = re.compile(r"'(?:\\\r\n|\\.|[^'\\\r\n])*'?|\"(?:\\\r\n|\\.|[^\"\\\r\n])*\"?", re.S)
_LINE_BREAKS = "\r\n\u2028\u2029"
_AWAIT_REGEXP = re.compile(r"\bawait\s*/")


def _identifier_end(source, pos):
    start = pos
    while pos < len(source):
        char = source[pos]
        if char == "\\":
            escape = _ESCAPE.match(source, pos)
            if not escape:
                break
            pos = escape.end()
            continue
        if not (char == "$" or (char if pos == start else "_" + char).isidentifier()
                or (pos > start and char in "\u200c\u200d")):
            break
        pos += 1
    return pos


def regexp_end(source, start):
    """End of the body (past the closing slash) and flags, or None when unterminated."""
    pos, escaped, in_class = start + 1, False, False
    while pos < len(source) and source[pos] not in _LINE_BREAKS:
        char = source[pos]
        if escaped:
            escaped = False
        elif char == "/" and not in_class:
            flags = pos + 1
            while flags < len(source) and (source[flags] == "$" or ("_" + source[flags]).isidentifier()):
                flags += 1
            return pos + 1, flags
        elif char == "[":
            in_class = True
        elif char == "\\":
            escaped = True
        elif char == "]":
            in_class = False
        pos += 1
    return None


class Token:
    __slots__ = ("kind", "value", "start", "end", "newline")

    def __init__(self, kind, value, start, end, newline):
        self.kind, self.value, self.start, self.end, self.newline = kind, value, start, end, newline


def scan(source, pos):
    newline = False
    while True:
        space = _SPACE.match(source, pos)
        if not space:
            break
        newline = newline or any(char in space[0] for char in _LINE_BREAKS)
        pos = space.end()
    if pos >= len(source):
        return Token("end", "", pos, pos, newline)
    char, kind = source[pos], "punctuator"
    number = _NUMBER.match(source, pos)
    end = _identifier_end(source, pos)
    if number:
        kind, end = "literal", number.end()
    elif end > pos:
        kind = "name"
    elif char in "'\"":
        kind, end = "literal", _STRING.match(source, pos).end()
    elif char == "`":
        kind, end = "template", _template_end(source, pos)
    elif char == "#" and _identifier_end(source, pos + 1) > pos + 1:
        kind, end = "private", _identifier_end(source, pos + 1)
    elif char == "#":
        # A lone hash is scanned as a private name with an invalid character.
        kind, end = "private", pos + 1
    else:
        for punctuator in _PUNCTUATORS:
            if source.startswith(punctuator, pos) and not (
                    punctuator == "?." and source[pos + 2:pos + 3].isdigit()):
                end = pos + len(punctuator)
                break
        else:
            kind, end = "unknown", pos + 1
    return Token(kind, source[pos:end], pos, end, newline)


def _template_end(source, pos):
    pos, depth = pos + 1, 0
    while pos < len(source):
        char = source[pos]
        if char == "\\":
            pos += 2
            continue
        if not depth and char == "`":
            return pos + 1
        if not depth and source.startswith("${", pos):
            depth, pos = 1, pos + 2
            continue
        if depth and char in "{}":
            depth += 1 if char == "{" else -1
        pos += 1
    return len(source)


class FirstPass:
    """Consume one expression or variable statement as the first pass does."""

    def __init__(self, source, pos):
        self.source = source
        self.previous_end = pos
        self.diagnostics = []
        self.lists = []
        self.awaits = False
        self.token = scan(source, pos)
        self.check_token()

    def next(self):
        self.previous_end = self.token.end
        self.token = scan(self.source, self.token.end)
        self.check_token()

    def check_token(self):
        """Diagnostics of the scanner itself."""
        token = self.token
        if token.kind == "unknown" or token.value == "#":
            self.record(1127, token.start, 0)
        elif token.kind == "literal" and token.value[0] in "'\"" and (len(token.value) < 2 or token.value[-1] != token.value[0]):
            self.record(1002, token.end, 0)
        elif token.kind == "template" and (len(token.value) < 2 or token.value[-1] != "`"):
            self.record(1160, token.end, 0)

    def record(self, code, offset, length):
        # The compiler keeps one diagnostic per position.
        if not self.diagnostics or self.diagnostics[-1][1] != offset:
            self.diagnostics.append((code, offset, length))

    def report(self, code=1005):
        self.record(code, self.token.start, self.token.end - self.token.start)

    def expect(self, value):
        if not self.take(value):
            self.report()

    def peek(self):
        return scan(self.source, self.token.end)

    def at(self, *values):
        return self.token.kind in {"punctuator", "name"} and self.token.value in values

    def take(self, value):
        if self.at(value):
            self.next()
            return True
        return False

    def statement(self):
        """Consume one statement and return its end; None when a stray token was only skipped."""
        if self.take(";"):
            return self.previous_end
        if self.take("{"):
            while not self.at("}") and self.token.kind != "end":
                self.statement()
            self.expect("}")
            return self.previous_end
        if self.token.kind == "unknown" or (self.token.kind == "punctuator" and not self.starts_expression()
                                            and not self.at("@")):
            self.report(1128)
            self.next()
            return None
        if self.take("@"):
            # A decorator without a declaration leaves a missing declaration behind.
            self.postfix()
            if not self.at("class", "export", "abstract", "declare", "@"):
                self.record(1146, self.previous_end, 0)
                return self.previous_end
            return self.statement()
        identifier = False
        begin = self.token.start
        while self.at("export", "default", "const", "let", "var", "declare"):
            declaration = self.token.value in {"const", "let", "var"}
            self.next()
            if declaration:
                while True:
                    if self.at("{", "["):
                        self.primary()
                    elif self.token.kind == "name":
                        self.next()
                    if self.take(":"):
                        self.type()
                    if self.take("="):
                        self.assignment()
                    if not self.take(","):
                        break
                break
        else:
            first = self.token
            self.expression()
            identifier = first.kind == "name" and self.previous_end == first.end
        if not (self.take(";") or self.at("}") or self.token.kind == "end" or self.token.newline):
            self.report(1434 if identifier else 1005)
        if self.token.start == begin and self.token.kind != "end":
            # Nothing here can start a statement; the list parser skips the token.
            self.report(1128)
            self.next()
            return None
        return self.previous_end

    def expression(self):
        self.assignment()
        while self.take(","):
            self.assignment()

    def assignment(self):
        simple = self.conditional()
        if simple and self.at(*_ASSIGNMENTS):
            self.next()
            self.assignment()
        elif self.at("=>") and not self.token.newline:
            self.next()
            if self.at("{"):
                self.body()
            else:
                self.assignment()

    def conditional(self):
        simple = self.binary()
        if not self.take("?"):
            return simple
        self.assignment()
        if self.take(":"):
            self.assignment()
        return False

    def binary(self):
        simple = self.unary()
        while True:
            if self.at(*_BINARY):
                self.next()
                self.unary()
            elif self.at("as", "satisfies") and not self.token.newline:
                self.next()
                self.type()
            else:
                return simple
            simple = False

    def type(self):
        while self.token.kind in {"name", "literal", "template"}:
            self.next()
            if not self.take("."):
                break
        while self.take("["):
            self.expect("]")

    def unary(self):
        if self.at(*_PREFIX):
            self.next()
            self.unary()
            return False
        if self.at("await"):
            following = self.peek()
            if following.kind in {"name", "literal"} and not following.newline:
                self.next()
                self.unary()
                return False
        if self.take("<"):
            self.type()
            self.take(">")
            self.unary()
            return False
        simple = self.postfix()
        if self.at("++", "--") and not self.token.newline:
            self.next()
            return False
        return simple

    def postfix(self):
        self.primary()
        while True:
            if self.at(".", "?."):
                optional = self.token.value == "?."
                self.next()
                if self.token.kind == "private":
                    self.next()
                elif self.token.kind == "name":
                    # A reserved word on a new line starts the next statement.
                    following = self.peek()
                    if not (self.token.newline and following.kind == "name" and not following.newline):
                        self.next()
                elif not optional:
                    return True
            elif self.at("["):
                self.next()
                if not self.at("]"):
                    self.expression()
                self.expect("]")
            elif self.at("("):
                self.next()
                self.delimited("arguments")
                self.expect(")")
            elif self.at("<") and self.type_arguments():
                pass
            elif self.at("!") and not self.token.newline:
                self.next()
            elif self.token.kind == "template":
                self.next()
            else:
                return True

    def type_arguments(self):
        saved = self.token, self.previous_end
        self.next()
        while self.token.kind in {"name", "literal"}:
            self.next()
            if not (self.take(".") or self.take(",") or self.take("|") or self.take("&")):
                break
        if self.take(">") and (self.token.newline or self.at("(", *_BINARY - {"<", ">", "+", "-"})
                              or self.token.kind == "template" or not self.starts_expression()):
            return True
        self.token, self.previous_end = saved
        return False

    def primary(self):
        token = self.token
        if self.at("/", "/="):
            found = regexp_end(self.source, token.start)
            end = found[1] if found else self.unterminated_end(token.start)
            if not found:
                self.record(1161, token.start, end - token.start)
            self.token = Token("literal", self.source[token.start:end], token.start, end, token.newline)
            self.next()
        elif token.kind in {"literal", "template", "private"}:
            self.next()
        elif self.take("("):
            if not self.at(")"):
                self.expression()
            self.expect(")")
        elif self.take("["):
            self.delimited("array")
            self.expect("]")
        elif self.take("{"):
            self.delimited("object")
            self.expect("}")
        elif self.at("function", "class"):
            while not (self.at("{") or self.token.kind == "end"):
                self.next()
            self.body()
        elif self.take("new"):
            self.postfix()
        elif token.kind == "name" and (token.value not in _RESERVED or token.value in {"false", "null", "this", "true", "super"}):
            # Only an identifier marks the statement; an await expression does not.
            self.awaits = self.awaits or token.value == "await"
            self.next()
        else:
            self.report(1109)

    def unterminated_end(self, start):
        pos = end = start + 1
        classes = groups = 0
        quantifier = escaped = False
        while pos < len(self.source) and self.source[pos] not in _LINE_BREAKS:
            char = self.source[pos]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == "[":
                classes += 1
            elif char == "]" and classes:
                classes -= 1
            elif not classes:
                if char == "{":
                    quantifier = True
                elif char == "}" and quantifier:
                    quantifier = False
                elif not quantifier:
                    if char == "(":
                        groups += 1
                    elif char == ")" and groups:
                        groups -= 1
                    elif char in ")]}":
                        break
            pos += 1
        end = pos
        while end > start + 1 and (self.source[end - 1].isspace() or self.source[end - 1] == ";"):
            end -= 1
        return end

    def body(self):
        """Skip a braced function or class body, which is parsed alike in both passes."""
        depth = 0
        while self.token.kind != "end":
            depth += 1 if self.at("{") else -1 if self.at("}") else 0
            self.next()
            if not depth:
                return

    def starts_expression(self):
        if self.token.kind in {"literal", "template", "private"}:
            return True
        if self.token.kind == "name":
            return self.token.value not in _RESERVED or self.token.value in _EXPRESSION_KEYWORDS
        # A binary operator also starts one: its left operand is reported as missing.
        return self.at("(", "[", "{", *_PREFIX, *_BINARY, "/=")

    def delimited(self, context):
        closing = _CLOSING[context]
        self.lists.append(context)
        while self.token.kind != "end":
            if self.list_element(context):
                start = self.token.start
                self.element(context)
                if self.take(","):
                    continue
                if self.at(*closing):
                    break
                self.report()
                if context == "object" and self.at(";") and not self.token.newline:
                    self.next()
                if self.token.start == start:
                    self.next()
                continue
            if self.at(*closing):
                break
            self.report(_EXPECTED_ELEMENT[context])
            # A token that an enclosing list or a statement understands ends this one.
            if (any(self.at(*_CLOSING[outer]) or self.list_element(outer) for outer in self.lists[:-1])
                    or (self.starts_expression() and not self.list_element(context))
                    or (self.token.kind == "name" and self.token.value in _STATEMENT_KEYWORDS) or self.at("@")):
                break
            self.next()
        self.lists.pop()

    def list_element(self, context):
        if context == "object":
            return self.token.kind in {"name", "literal", "private"} or self.at("[", "*", "...", ".")
        return self.starts_expression() or self.at("...") or (context == "array" and self.at(",", "."))

    def element(self, context):
        if context == "object":
            if self.take("..."):
                self.assignment()
                return
            self.take("*")
            if self.take("["):
                self.assignment()
                self.expect("]")
            elif self.token.kind in {"name", "literal", "private"}:
                self.next()
            if self.take("="):
                self.assignment()
            elif self.take(":"):
                self.assignment()
            elif self.at("(", "<"):
                self.primary()
                if self.at("{"):
                    self.primary()
            return
        self.take("...")
        if not self.at(","):
            self.assignment()


def awaited_regexps(source):
    """Offsets of the regular expressions that directly follow an await keyword."""
    found, pos, previous = [], 0, ""
    if not _AWAIT_REGEXP.search(source):
        return found
    while True:
        token = scan(source, pos)
        if token.kind == "end":
            return found
        pos = token.end
        if token.value == "await" and previous not in {".", "?."}:
            slash = scan(source, pos)
            if slash.value in {"/", "/="}:
                bounds = regexp_end(source, slash.start)
                if bounds:
                    found.append((token.start, slash.start, bounds[0]))
                    pos = bounds[1]
        elif token.value in {"/", "/="} and previous in {"", "(", ",", "=", ":", "[", "!", "&&", "||", "?", "{",
                                                          "}", ";", "return"}:
            bounds = regexp_end(source, token.start)
            if bounds:
                pos = bounds[1]
        previous = token.value
