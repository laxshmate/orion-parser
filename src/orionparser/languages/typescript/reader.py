"""How the parser of TypeScript 5.9.3 reads a file, with its recoveries from errors, for the diagnostics.

The PLY grammar builds the trees.  It stops at the first error, but which diagnostic of TypeScript is the first one can
depend on what its parser does after an error: a file with ``await`` is read as a script first, where ``await /x/`` is a
division, and only the statements that hold the name ``await`` are read again when the file turns out to be a module.
Where a statement ends in the first reading therefore decides which diagnostics count.

``Reader`` follows the same rules: which tokens start and end each list, which token is skipped, what is read ahead and
taken back, and where each diagnostic stands.  It builds no tree.  A node is its kind, its range and what the rules ask
about it.  ``TwoReadings`` is the order of the two readings; it goes on only as far as the first diagnostic needs.
"""
from bisect import bisect_left
from contextlib import contextmanager
import sys
import threading

from .reader_scanner import (BAD_ESCAPE, BIGINT, BRACED_ESCAPE, CONTEXTUAL, END, ESCAPED, HEAD, JSX_TEXT, KEYWORDS, MARKER, MIDDLE, NAME, NEW_LINE,
                             NUMBER, PRIVATE, RESERVED, STAR, STRING, Scanner, TEMPLATE, UNKNOWN)
from .spelling import keyword_suggestion

# What is asked about a node.
AWAITS = 1      # it holds the name "await", where the nodes around it take notice
OWN_AWAITS = 2  # the same for a function declaration, of which only its own statement takes notice
CHAIN = 4       # it is a part of an optional chain
BLOCKS = 8      # a type that no arrow function returns, because a part of it is missing
NOTATION = 16   # a function type in the notation of JSDoc, perhaps in parentheses
EXPORTS = 32    # a statement that makes the file a module

# The context of an expression or a statement.
NO_IN, YIELD, DECORATOR, AWAIT, NO_CONDITIONAL = 1, 2, 4, 8, 16
# What a function is; the last one is for the body of an arrow function whose brace is missing.
GENERATOR, ASYNC, TYPE, NO_BRACE = 1, 2, 4, 8

(STATEMENTS, BLOCK, CLAUSES, CLAUSE_STATEMENTS, TYPE_MEMBERS, CLASS_MEMBERS, ENUM_MEMBERS, HERITAGE_TYPES, DECLARATORS, OBJECT_PATTERN, ARRAY_PATTERN,
 ARGUMENTS, OBJECT, JSX_ATTRIBUTES, JSX_CHILDREN, ARRAY, PARAMETERS, NOTATION_PARAMETERS, TYPE_PARAMETERS, TYPE_ARGUMENTS, TUPLE, HERITAGE, SPECIFIERS,
 ATTRIBUTES) = range(24)

_WORDS = frozenset(KEYWORDS) | {NAME, PRIVATE}
_CONTEXTUAL = frozenset(CONTEXTUAL)
_NOT_RESERVED = _CONTEXTUAL | {NAME}
_RESERVED = frozenset(RESERVED)
_LITERALS = frozenset({STRING, NUMBER, BIGINT})
_PROPERTY_NAMES = _WORDS | _LITERALS
_MODIFIERS = frozenset("abstract accessor async const declare default export in public private protected readonly static out override".split())
_MEMBER_MODIFIERS = frozenset("public private protected readonly override static accessor".split())
_AFTER_MODIFIER = _PROPERTY_NAMES | {"[", "{", "*", "..."}
_PATTERN_START = _NOT_RESERVED | {"[", "{", PRIVATE}
_TEMPLATES = frozenset({TEMPLATE, HEAD})
_ASSIGNMENTS = frozenset("= += -= *= **= /= %= <<= >>= >>>= &= |= ||= &&= ??= ^=".split())
_PRECEDENCE = {operator: level for level, operators in enumerate(
    ("|| ??", "&&", "|", "^", "&", "== != === !==", "< > <= >= instanceof in as satisfies", "<< >> >>>", "+ -", "* / %", "**"), 5)
    for operator in operators.split()}
_LEFT_HAND_START = frozenset("this super null true false ( [ { function class new / /=".split()) | {NUMBER, BIGINT, STRING, TEMPLATE, HEAD, NAME}
_EXPRESSION_START = frozenset("+ - ~ ! delete typeof void ++ -- < await yield @".split()) | {PRIVATE} | _LEFT_HAND_START
_TYPE_START = frozenset("""
any unknown string number bigint boolean readonly symbol unique void undefined null this typeof never { [ < | & new true false object * ? ! ...
infer import asserts""".split()) | _LITERALS | {TEMPLATE, HEAD}
_KEYWORD_TYPES = frozenset("any unknown string number bigint symbol boolean undefined never object".split())
_LEFT_HAND_SIDES = frozenset("Identifier Private Literal Property Element New Call Jsx Tagged Array Parenthesized Object ClassExpression FunctionExpression "
                             "Template Keyword NonNull WithTypes MetaProperty Missing Import".split())
_ENDS = {
    STATEMENTS: frozenset({END}), CLAUSE_STATEMENTS: frozenset({END, "}", "case", "default"}), HERITAGE_TYPES: frozenset({END, "{", "extends", "implements"}),
    TYPE_PARAMETERS: frozenset({END, ">", "(", "{", "extends", "implements"}), ARGUMENTS: frozenset({END, ")", ";"}),
    HERITAGE: frozenset({END, "{", "}"}), JSX_ATTRIBUTES: frozenset({END, ">", "/"}),
    **dict.fromkeys((BLOCK, CLAUSES, TYPE_MEMBERS, CLASS_MEMBERS, ENUM_MEMBERS, OBJECT, OBJECT_PATTERN, SPECIFIERS, ATTRIBUTES), frozenset({END, "}"})),
    **dict.fromkeys((ARRAY, TUPLE, ARRAY_PATTERN), frozenset({END, "]"})), **dict.fromkeys((PARAMETERS, NOTATION_PARAMETERS), frozenset({END, ")", "]"}))}
_SIMPLE_STARTS = {
    CLAUSES: frozenset({"case", "default"}), ENUM_MEMBERS: _PROPERTY_NAMES | {"["}, OBJECT: _PROPERTY_NAMES | {"[", "*", "...", "."},
    OBJECT_PATTERN: _PROPERTY_NAMES | {"[", "..."}, ATTRIBUTES: _WORDS | {STRING}, DECLARATORS: _PATTERN_START, ARRAY_PATTERN: _PATTERN_START | {",", "..."},
    HERITAGE: frozenset({"extends", "implements"}), JSX_ATTRIBUTES: _WORDS | {"{"}}
_LIST_ERRORS = {
    BLOCK: 1128, CLAUSES: 1130, CLAUSE_STATEMENTS: 1129, TYPE_MEMBERS: 1131, CLASS_MEMBERS: 1068, ENUM_MEMBERS: 1132, HERITAGE_TYPES: 1109,
    OBJECT_PATTERN: 1180, ARRAY_PATTERN: 1181, ARGUMENTS: 1135, OBJECT: 1136, ARRAY: 1137, NOTATION_PARAMETERS: 1138, TYPE_PARAMETERS: 1139,
    TYPE_ARGUMENTS: 1140, TUPLE: 1110, HERITAGE: 1179, SPECIFIERS: 1003, JSX_ATTRIBUTES: 1003, JSX_CHILDREN: 1003, ATTRIBUTES: 1478}
# These start a statement whatever follows.
_STATEMENT_START = frozenset("@ ; { var let using function class enum if do while for continue break return with switch throw try debugger catch finally "
                             "async declare interface module namespace type global defer".split())
_DECLARED = frozenset("async interface type module namespace declare const enum export import private protected public abstract accessor static "
                      "readonly global".split())


_MESSAGES = {
    1002: "unterminated string", 1003: "identifier expected", 1010: "expected '*/'", 1011: "element access requires an argument",
    1034: "expected an argument list or member access after super", 1068: "class member expected", 1109: "expression expected", 1110: "type expected",
    1121: "legacy octal literal", 1124: "digit expected", 1125: "hexadecimal digit expected", 1126: "end of the text", 1127: "invalid character",
    1128: "declaration or statement expected", 1129: "statement expected", 1130: "'case' or 'default' expected", 1131: "property or signature expected",
    1132: "enum member expected", 1134: "variable declaration expected", 1135: "argument expected", 1136: "property expected",
    1137: "expression or comma expected", 1138: "parameter expected", 1139: "type parameter expected", 1140: "type argument expected",
    1142: "line break", 1144: "expected '{' or ';'", 1145: "expected '{' or an element", 1146: "declaration expected", 1160: "unterminated template",
    1161: "unterminated regular expression", 1177: "binary digit expected", 1178: "octal digit expected", 1179: "expected '{'",
    1180: "property of a pattern expected", 1181: "element of a pattern expected", 1185: "merge conflict marker", 1198: "code point out of range",
    1199: "unterminated Unicode escape", 1209: "optional chain after new", 1228: "type predicate outside of a return type",
    1260: "escaped keyword", 1351: "identifier after a number", 1352: "exponent in a bigint", 1353: "fraction in a bigint",
    1357: "expected ',', '=' or '}' after an enum member", 1359: "reserved word as an identifier", 1381: "'}' in the text of an element",
    1382: "'>' in the text of an element", 1385: "function type in a union without parentheses", 1386: "constructor type in a union without parentheses",
    1387: "function type in an intersection without parentheses", 1388: "constructor type in an intersection without parentheses",
    1389: "reserved word as a variable", 1390: "reserved word as a parameter", 1433: "modifier or decorator of a this parameter",
    1434: "unexpected keyword or identifier", 1435: "unknown keyword or identifier", 1436: "decorator after the name of a property",
    1437: "a namespace needs a name", 1438: "an interface needs a name", 1439: "a type alias needs a name", 1440: "variable declaration not allowed here",
    1441: "call in property type annotation", 1442: "expected '=' before the initializer", 1443: "template as the name of a module",
    1472: "'catch' or 'finally' expected", 1477: "instantiation expression before a property access", 1478: "identifier or string expected",
    1487: "octal escape", 1488: "escaped digit", 1489: "decimal with a leading zero", 1490: "binary file",
    2427: "invalid name of an interface", 2457: "invalid name of a type alias", 2657: "elements need one parent element",
    2754: "type arguments of super", 2809: "'=' after a block", 2819: "invalid name of a namespace", 6188: "misplaced numeric separator",
    6189: "consecutive numeric separators", 17002: "closing tag does not match", 17006: "unary operator before '**'", 17007: "type assertion before '**'",
    17008: "element without its closing tag", 17014: "fragment without its closing tag", 17015: "expected the closing tag of a fragment",
    17021: "escape in the name of an element", 18009: "private name as a parameter", 18016: "private name outside of a class",
    18026: "'#!' behind the start of the file", 18029: "private name in a variable declaration", 18030: "private name in an optional chain",
}


def message(code, argument):
    if code == 1005:
        return f"expected '{argument}'"
    if code == 1435:
        return f"{_MESSAGES[code]}, perhaps '{argument}'"
    return "unexpected " + _MESSAGES[code] if code in {1127, 1142, 1185, 1260} else _MESSAGES[code]


_deep = threading.Lock()
_readings = []    # the limit before each of the readings that are going on


@contextmanager
def deep_calls(depth):
    """Let functions call each other as deep as a source is nested.  They take no space on the stack of C.

    The limit is the same for all threads, so it is put back when the last reading has ended.
    """
    with _deep:
        _readings.append(sys.getrecursionlimit())
        sys.setrecursionlimit(max(_readings[-1], depth))
    try:
        yield
    finally:
        with _deep:
            if len(_readings) == 1:
                sys.setrecursionlimit(_readings.pop())
            else:
                _readings.pop()    # the first one stays: the limit that was set by the user


class ReadingFailed(Exception):
    """TypeScript itself stops with an internal error here."""


NO_DECISIONS = dict.fromkeys(("arrow", "type arguments", "base arguments", "index", "map", "modifier", "name", "bound", "signature", "declaration", "asserts", "predicate", "as", "parameter",
                              "nested parameter", "await"), frozenset())


class Node:
    __slots__ = ("kind", "pos", "end", "flags", "more")

    def __init__(self, kind, pos, end, flags=0, more=None):
        self.kind, self.pos, self.end, self.flags, self.more = kind, pos, end, flags, more


class Modifiers:
    __slots__ = ("kinds", "flags", "pos", "end")

    def __init__(self):
        self.kinds, self.flags, self.pos, self.end = [], 0, -1, -1

    def add(self, kind, flags, pos, end):
        if not self.kinds:
            self.pos, self.end = pos, end    # the range of the first one
        self.kinds.append(kind)
        self.flags |= flags


def of(node):
    """AWAITS of a node that can be missing."""
    return node.flags & AWAITS if node is not None else 0


def of_name(node):
    """AWAITS of what stands in the place of a name: the name itself can be "await"."""
    return node.flags & AWAITS if node is not None and node.kind != "Identifier" else 0


class Reader(Scanner):
    def __init__(self, text, **options):
        super().__init__(text, **options)
        self.context = 0
        self.lists = 0               # the lists around the current token
        self.absent = []             # what was missing: (offset, what, whether a line break follows, the end of the token there)
        self.imports_meta = []       # where "import.meta" stands
        self.elements = []           # where elements of JSX stand
        self.decisions = []          # (which question, where the token stands): see decided
        self.at_signs = []           # where decorators start
        self.records = self.errors, self.absent, self.imports_meta, self.elements, self.decisions, self.at_signs
        self.attempts = 0            # how many attempts at an arrow function are going on
        self.known = {}              # see once
        self.far = 0                 # how far a reading that was taken back has come: before that something can be known
        self.recoveries = 0          # how often a list has met a token that starts none of its elements
        self.no_arrows = {}          # where a parenthesis was found to start no arrow function
        self.known_no_arrows = ()    # the same from another reading
        self.nested = False          # inside of a parameter or of the body of a function: see parameter
        self.taken_over = self.taken_over_nested = ()    # the parameters of another reading that this one does not read again: see parameter

    def decided(self):
        """Where the reader has taken a parenthesis or an angle bracket for something that only what stands behind it tells.

        ``arrow``: the parameters of an arrow function; ``type arguments``: those of an expression; ``base arguments``: those behind
        the expression of a base class or an interface; ``index``: the brackets of an index signature; ``map``: those
        of a mapped type; ``modifier``: a word that is one; ``name``: a word with a meaning in some places that is only a name here;
        ``bound``: the word "extends" before the bound of an inferred type; ``signature``: the parameters of a type;
        ``declaration``: the word that tells what a declaration declares; ``asserts``: the word at the start of a type predicate;
        ``predicate``: the name before its "is"; ``as``: the word between two names in braces;
        ``parameter``: a parameter with decorators that another reading takes over, ``nested parameter``: one that it takes over only
        inside of a function; ``await``: the decorators of a parameter in which "await" is an operator.
        """
        found = {question: set() for question in NO_DECISIONS}
        for question, offset in self.decisions:
            found[question].add(offset)
        return found

    # --- helpers -------------------------------------------------------------------------------------------------

    def error(self, code, argument=None):
        self.report(code, self.start, self.end - self.start, argument)

    def ahead(self, question):
        """The answer to a question that reads on; the reader goes back."""
        state = self.tok, self.full, self.start, self.end, self.value, self.bits
        lengths = [len(record) for record in self.records]
        answer = question()
        self.tok, self.full, self.start, self.end, self.value, self.bits = state
        for record, length in zip(self.records, lengths):
            del record[length:]
        return answer

    def attempt(self, read):
        """What ``read`` gives; the reader goes back when that is nothing."""
        state = self.tok, self.full, self.start, self.end, self.value, self.bits
        lengths = [len(record) for record in self.records]
        answer = read()
        if not answer:
            self.tok, self.full, self.start, self.end, self.value, self.bits = state
            for record, length in zip(self.records, lengths):
                del record[length:]
        return answer

    def once(self, read, argument=None):
        """What ``read`` gives here, which the attempts around it ask for again and again when they are nested.

        It depends on the place, on the context, and after an error on the lists around it.
        """
        place = read.__name__, self.full, self.start, self.context, self.nested, argument
        known = self.known.get(place)
        if known is None:
            known = self.known.get((*place, self.lists))
            if known is not None:
                self.recoveries += 1    # what is read around it depends on the lists as well
        if known is not None:
            node, state, found, nested = known
            if nested:
                self.nested = True
            self.tok, self.full, self.start, self.end, self.value, self.bits = state
            for record, added in zip(self.records, found):
                record.extend(added)
            return node
        recoveries, lengths, nested = self.recoveries, [len(record) for record in self.records], self.nested
        node = read() if argument is None else read(argument)
        found = [record[length:] for record, length in zip(self.records, lengths)]
        self.known[place if self.recoveries == recoveries else (*place, self.lists)] = (
            node, (self.tok, self.full, self.start, self.end, self.value, self.bits), found, self.nested and not nested)
        return node

    def within(self, added, removed, read):
        """Read with some contexts added and others removed."""
        kept = self.context
        self.context = kept & ~removed | added
        result = read()
        self.context = kept
        return result

    def within_with(self, added, removed, read, argument):
        """The same with an argument.  ``read(*arguments)`` would take space on the stack of C, see deep_calls."""
        kept = self.context
        self.context = kept & ~removed | added
        result = read(argument)
        self.context = kept
        return result

    def list_within(self, added, removed, kind, element):
        """separated_items with some contexts added and others removed."""
        kept = self.context
        self.context = kept & ~removed | added
        result = self.separated_items(kind, element)
        self.context = kept
        return result

    def finish(self, kind, pos, flags=0, more=None):
        return Node(kind, pos, self.full, flags, more)

    def optional(self, kind):
        if self.tok == kind:
            self.next()
            return True
        return False

    def expect(self, kind, code=1005, absent=None):
        """``absent`` is what is missing when more than this token is not read then."""
        if self.tok == kind:
            self.next()
            return True
        self.error(code, kind)
        self.lacks(absent or kind)
        return False

    def expect_here(self, kind, code=1005, absent=None):
        """expect without going on: the scanner has to be told first in which mode the text behind is."""
        if self.tok == kind:
            return True
        self.error(code, kind)
        self.lacks(absent or "jsx " + kind)
        return False

    def lacks(self, what):
        self.absent.append((self.full, what, self.tok == END or bool(self.bits & NEW_LINE), self.end))

    def is_name(self):
        tok = self.tok
        return tok in _NOT_RESERVED and not (tok == "await" and self.context & AWAIT or tok == "yield" and self.context & YIELD)

    def semicolon_possible(self):
        return self.tok in {";", "}", END} or bool(self.bits & NEW_LINE)

    def optional_semicolon(self):
        if self.tok == ";":
            self.next()
            return True
        return self.tok in {"}", END} or bool(self.bits & NEW_LINE)

    def semicolon(self):
        return self.optional_semicolon() or self.expect(";")

    def missing(self, code, here=False, argument=None, absent="name"):
        """A node without a token.  With ``here`` it is reported before the trivia of the current token."""
        if here:
            self.report(code, self.full, 0, argument)
        elif code:
            self.error(code, argument)
        self.lacks(absent)
        return Node("Identifier", self.full, self.full, 0, "")

    # --- questions about the next tokens ------------------------------------------------------------------------------

    def next_is(self, kind):
        return self.next() == kind

    def next_is_word_on_line(self):
        self.next()
        return self.tok in _WORDS and not self.bits & NEW_LINE

    def next_is_word_or_literal_on_line(self):
        self.next()
        return self.tok in _PROPERTY_NAMES and not self.bits & NEW_LINE

    def next_is_name(self):
        self.next()
        return self.is_name()

    def next_is_name_on_line(self):
        self.next()
        return not self.bits & NEW_LINE and self.is_name()

    def next_on_line_is(self, kind):
        return self.next() == kind and not self.bits & NEW_LINE

    def next_in(self, kinds):
        return self.next() in kinds

    def can_follow_modifier(self):
        kind = self.tok
        self.next()
        if kind == "const":
            return self.tok == "enum"
        if kind == "export":
            if self.tok == "default":
                return self.ahead(self.can_follow_default)
            if self.tok == "type":
                return self.ahead(lambda: (self.next(), self.can_follow_export())[1])
            return self.can_follow_export()
        if kind == "default":
            return self.follows_default()
        if kind in {"get", "set"}:
            return self.tok == "[" or self.tok in _PROPERTY_NAMES
        return (kind == "static" or not self.bits & NEW_LINE) and self.tok in _AFTER_MODIFIER

    def can_follow_export(self):
        return self.tok == "@" or self.tok not in {"*", "as", "{"} and self.tok in _AFTER_MODIFIER

    def can_follow_default(self):
        self.next()
        return self.follows_default()

    def follows_default(self):
        tok = self.tok
        return (tok in {"class", "function", "interface", "@"} or tok == "abstract" and self.ahead(lambda: self.next_on_line_is("class"))
                or tok == "async" and self.ahead(lambda: self.next_on_line_is("function")))

    # --- lists ----------------------------------------------------------------------------------------------------

    def starts_element(self, kind, recovering):
        tok = self.tok
        simple = _SIMPLE_STARTS.get(kind)
        if simple is not None:
            return tok in simple
        if kind in {STATEMENTS, BLOCK, CLAUSE_STATEMENTS}:
            return not (tok == ";" and recovering) and self.starts_statement()
        if kind == ARGUMENTS or kind == ARRAY:
            return tok == "..." or kind == ARRAY and tok in {",", "."} or self.starts_expression()
        if kind == PARAMETERS or kind == NOTATION_PARAMETERS:
            return self.starts_parameter(kind == NOTATION_PARAMETERS)
        if kind == CLASS_MEMBERS:
            return self.ahead(self.starts_class_member) or tok == ";" and not recovering
        if kind == TYPE_MEMBERS:
            return self.ahead(self.starts_type_member)
        if kind == TYPE_ARGUMENTS or kind == TUPLE:
            return tok == "," or self.starts_type()
        if kind == TYPE_PARAMETERS:
            return tok in {"in", "const"} or self.is_name()
        if kind == SPECIFIERS:
            if tok == "from" and self.ahead(lambda: self.next_is(STRING)):
                return False
            return tok == STRING or tok in _WORDS
        if kind == HERITAGE_TYPES:
            if tok == "{":
                return self.ahead(self.starts_object_as_base)
            return (self.is_name() if recovering else self.starts_left_hand_side()) and not (
                tok in {"extends", "implements"} and self.ahead(lambda: (self.next(), self.starts_expression())[1]))
        return True    # the children of an element

    def starts_object_as_base(self):
        if self.next() == "}":
            return self.next() in {",", "{", "extends", "implements"}
        return True

    def ends_list(self, kind):
        ends = _ENDS.get(kind)
        if ends is not None:
            return self.tok in ends
        if self.tok == END:
            return True
        if kind == DECLARATORS:
            return self.tok in {"in", "of", "=>"} or self.semicolon_possible()
        if kind == TYPE_ARGUMENTS:
            return self.tok != ","
        return self.tok == "<" and self.ahead(lambda: self.next_is("/"))

    def leaves_list(self, kind):
        """A token that is no element: report it, and end the list if one around it can take the token.  Otherwise skip it."""
        tok = self.tok
        self.recoveries += 1
        if kind == STATEMENTS:
            self.error(1005 if tok == "default" else 1128, "export")
        elif kind == DECLARATORS:
            self.error(1389 if tok in KEYWORDS else 1134)
        elif kind == PARAMETERS:
            self.error(1390 if tok in KEYWORDS else 1138)
        elif kind == SPECIFIERS and tok == "from":
            self.error(1005, "}")
        else:
            self.error(_LIST_ERRORS[kind])
        lists, other = self.lists, 0
        while lists:
            if lists & 1 and (self.starts_element(other, True) or self.ends_list(other)):
                return True
            lists >>= 1
            other += 1
        self.next()
        return False

    def items(self, kind, element):
        """A list without separators.  AWAITS of its elements."""
        kept, flags, ends = self.lists, 0, _ENDS[kind]
        self.lists |= 1 << kind
        while self.tok not in ends:
            if self.starts_element(kind, False):
                flags |= element().flags
            elif self.leaves_list(kind):
                break
        self.lists = kept
        return flags & AWAITS

    def separated_items(self, kind, element, semicolons=False):
        """A list with commas.  AWAITS of its elements, or None when an element is None: the attempt has failed."""
        kept, flags, commas = self.lists, 0, 0
        self.lists |= 1 << kind
        while True:
            if self.starts_element(kind, False):
                at, commas = self.full, 0
                item = element()
                if item is None:
                    self.lists = kept
                    return None
                flags |= item.flags
                if self.tok == ",":
                    self.next()
                    continue
                if self.ends_list(kind):
                    break
                self.error(1357 if kind == ENUM_MEMBERS else 1005, ",")
                self.lacks(",")
                commas = len(self.absent)
                if semicolons and self.tok == ";" and not self.bits & NEW_LINE:
                    self.next()
                if at == self.full:
                    self.next()
                continue
            if self.ends_list(kind) or self.leaves_list(kind):
                break
        if commas:
            del self.absent[commas - 1]    # nothing has come behind it
        self.lists = kept
        return flags & AWAITS

    def bracketed(self, kind, element, opening, closing):
        """(AWAITS, whether the list is missing)"""
        if not self.expect(opening, absent=opening + closing):
            return 0, True
        flags = self.separated_items(kind, element)
        self.expect(closing)
        return flags, False

    # --- names -----------------------------------------------------------------------------------------------------

    def identifier(self, possible, code=None, private_code=18016):
        if possible:
            pos = self.start if self.bits & STAR else self.full
            value = self.value if self.tok in _WORDS else ""
            if self.tok in _CONTEXTUAL:
                self.decisions.append(("name", self.start))
            self.scan()
            return Node("Identifier", pos, self.full, AWAITS if value == "await" else 0, value)
        if self.tok == PRIVATE:
            self.error(private_code)
            return self.identifier(True)
        if self.tok == UNKNOWN and self.attempt(self.rescan_invalid_identifier):
            return self.identifier(True)
        return self.missing(code or (1359 if self.tok in _RESERVED else 1003), self.tok == END, argument=self.value)

    def binding_name(self, private_code=18016):
        return self.identifier(self.tok in _NOT_RESERVED, None, private_code)

    def optional_binding_name(self):
        return self.binding_name() if self.tok in _NOT_RESERVED else None

    def name(self, code=None):
        return self.identifier(self.is_name(), code)

    def word(self, code=None):
        return self.identifier(self.tok in _WORDS, code)

    def keyword(self):
        """A word that can be read as a name, but is not one."""
        known = len(self.decisions)
        word = self.word()
        del self.decisions[known:]
        return word

    def unescaped_word(self):
        if self.bits & (ESCAPED | BRACED_ESCAPE):
            self.error(17021)
        return self.identifier(self.tok in _WORDS)

    def token(self, kind="Token"):
        pos = self.full
        self.next()
        return Node(kind, pos, self.full)

    def literal(self):
        pos, value = self.full, self.value
        self.next()
        return Node("Literal", pos, self.full, 0, value)

    def private_name(self):
        pos = self.full
        self.next()
        return Node("Private", pos, self.full)

    def property_name(self):
        tok = self.tok
        if tok in _LITERALS:
            return self.literal()
        if tok == "[":
            pos = self.full
            self.next()
            expression = self.within(0, NO_IN, self.expression)
            self.expect("]")
            return self.finish("Computed", pos, expression.flags & AWAITS)
        if tok == PRIVATE:
            return self.private_name()
        return self.word()

    def entity(self, reserved, code=None):
        pos = self.full
        name = self.word(code) if reserved else self.name(code)
        while self.optional("."):
            if self.tok == "<":
                break
            self.right_of_dot(reserved, False)
            name = self.finish("Qualified", pos)
        return name

    def right_of_dot(self, reserved, private, escapes=True):
        if self.bits & NEW_LINE and self.tok in _WORDS and self.ahead(self.next_is_word_on_line):
            return self.missing(1003, True)    # the word starts the next statement
        if self.tok == PRIVATE:
            name = self.private_name()
            return name if private else self.missing(1003, True)
        if reserved:
            return self.word() if escapes else self.unescaped_word()
        return self.name()

    # --- missing semicolons -------------------------------------------------------------------------------------------

    def missing_semicolon_after(self, node):
        self.lacks(";")
        if node.kind == "Tagged":
            start, end = node.more
            self.report(1443, self.after_trivia(start), end - self.after_trivia(start))
            return
        text = node.more if node.kind == "Identifier" else None
        if not text or not self.is_identifier_text(text):
            self.error(1005, ";")
            return
        at = self.after_trivia(node.pos)
        length = node.end - at
        if text in {"const", "let", "var"}:
            self.report(1440, at, length)
        elif text == "declare":
            pass
        elif text == "interface":
            self.error(*((1438,) if self.tok == "{" else (2427, self.value)))
        elif text == "is":
            self.report(1228, at, self.start - at)
        elif text in {"module", "namespace"}:
            self.error(*((1437,) if self.tok == "{" else (2819, self.value)))
        elif text == "type":
            self.error(*((1439,) if self.tok == "=" else (2457, self.value)))
        else:
            suggestion = keyword_suggestion(text)
            if suggestion:
                self.report(1435, at, length, suggestion)
            elif self.tok != UNKNOWN:
                self.report(1434, at, length)

    def is_identifier_text(self, text):
        return self.identifier_char(text[0], True) and all(self.identifier_char(char, False) for char in text[1:])

    def semicolon_after_property(self, name, typed, initializer):
        if self.tok == "@" and not self.bits & NEW_LINE:
            self.error(1436)
        elif self.tok == "(":
            self.error(1441)
            self.next()
        elif typed and not self.semicolon_possible():
            self.error(*((1005, ";") if initializer is not None else (1442,)))
        elif not self.optional_semicolon():
            if initializer is not None:
                self.error(1005, ";")
            else:
                self.missing_semicolon_after(name)

    # --- types ------------------------------------------------------------------------------------------------------

    def starts_type(self, in_parameter=False):
        tok = self.tok
        if tok in _TYPE_START:
            return True
        if tok == "function":
            return not in_parameter
        if tok == "-":
            return not in_parameter and self.ahead(lambda: self.next_in({NUMBER, BIGINT}))
        if tok == "(":
            return not in_parameter and self.ahead(self.starts_parenthesized_type)
        return self.is_name()

    def starts_parenthesized_type(self):
        self.next()
        return self.tok == ")" or self.starts_parameter(False) or self.starts_type()

    def type(self):
        if self.context & (YIELD | AWAIT):
            return self.within(0, YIELD | AWAIT, self.type)
        return self.once(self.whole_type) if (self.attempts or self.start < self.far) and not self.stars else self.whole_type()

    def whole_type(self):
        if self.starts_function_type():
            return self.function_type()
        pos = self.full
        result = self.union()
        if not self.context & NO_CONDITIONAL and not self.bits & NEW_LINE and self.optional("extends"):
            self.within(NO_CONDITIONAL, 0, self.type)
            self.expect("?")
            self.within(0, NO_CONDITIONAL, self.type)
            self.expect(":")
            self.within(0, NO_CONDITIONAL, self.type)
            return self.finish("ConditionalType", pos)
        return result

    def optional_type(self):
        return self.type() if self.optional(":") else None

    def union(self):
        return self.joined_types("|", self.intersection)

    def intersection(self):
        return self.joined_types("&", self.operator_type)

    def joined_types(self, operator, part):
        pos = self.full
        leading = self.optional(operator)
        result = leading and self.misplaced_function_type(operator) or part()
        if leading or self.tok == operator:
            while self.optional(operator):
                self.misplaced_function_type(operator) or part()
            return self.finish("Union", pos)
        return result

    def misplaced_function_type(self, operator):
        if not self.starts_function_type():
            return None
        result = self.function_type()
        code = (1385 if operator == "|" else 1387) + (result.kind == "ConstructorType")
        self.report(code, result.pos, result.end - result.pos)
        return result

    def operator_type(self):
        tok = self.tok
        if tok in {"keyof", "unique", "readonly"}:
            pos = self.full
            self.next()
            self.operator_type()
            return self.finish("TypeOperator", pos)
        if tok == "infer":
            pos = self.full
            self.next()
            self.name()
            self.attempt(self.infer_bound)
            return self.finish("Infer", pos)
        return self.within(0, NO_CONDITIONAL, self.postfix_type)

    def infer_bound(self):
        at = self.start
        if self.optional("extends"):
            bound = self.within(NO_CONDITIONAL, 0, self.type)
            if self.context & NO_CONDITIONAL or self.tok != "?":
                self.decisions.append(("bound", at))
                return bound
        return None

    def postfix_type(self):
        pos = self.full
        result = self.primary_type()
        while not self.bits & NEW_LINE:
            tok = self.tok
            if tok == "!":
                self.next()
            elif tok == "?":
                if self.ahead(lambda: (self.next(), self.starts_type())[1]):
                    return result
                self.next()
            elif tok == "[":
                self.next()
                if self.starts_type():
                    self.type()
                self.expect("]")
            else:
                return result
            result = self.finish("PostfixType", pos)
        return result

    def primary_type(self):
        tok, pos = self.tok, self.full
        if tok in _KEYWORD_TYPES:
            return self.attempt(self.keyword_without_dot) or self.type_reference()
        if tok == NAME:
            return self.type_reference()
        if tok == "*=" or tok == "*":
            self.end = self.start + 1
            return self.token("AllType")
        if tok == "??" or tok == "?":
            self.end = self.start + 1
            self.next()
            if self.tok not in {",", "}", ")", ">", "=", "|"}:
                self.type()
            return self.finish("NullableType", pos)
        if tok == "function":
            if self.attempt(lambda: self.next_is("(")):
                self.parameters(TYPE, notation=True)
                self.return_type(":", False)
                return self.finish("NotationType", pos, NOTATION)
            self.word()
            return self.finish("TypeReference", pos)
        if tok == "!":
            self.next()
            self.primary_type()
            return self.finish("NonNullableType", pos)
        if tok in _LITERALS or tok == TEMPLATE or tok in {"true", "false", "null"}:
            return self.token("LiteralType")
        if tok == "-":
            if not self.ahead(lambda: self.next_in({NUMBER, BIGINT})):
                return self.type_reference()
            self.next()
            self.next()
            return self.finish("LiteralType", pos)
        if tok == "void":
            return self.token("Void")
        if tok == "this":
            self.next()
            if self.tok == "is" and not self.bits & NEW_LINE:
                self.next()
                self.type()
            return self.finish("ThisType", pos)
        if tok == "typeof":
            if self.ahead(lambda: self.next_is("import")):
                return self.import_type()
            self.next()
            self.entity(True)
            if not self.bits & NEW_LINE:
                self.optional_type_arguments()
            return self.finish("TypeQuery", pos)
        if tok == "{":
            if self.ahead(self.starts_mapped_type):
                return self.mapped_type()
            self.type_members()
            return self.finish("TypeLiteral", pos)
        if tok == "[":
            self.next()
            self.separated_items(TUPLE, self.tuple_element)
            self.expect("]")
            return self.finish("Tuple", pos)
        if tok == "(":
            self.next()
            inner = self.type()
            self.expect(")")
            return self.finish("ParenthesizedType", pos, inner.flags)
        if tok == "import":
            return self.import_type()
        if tok == "asserts" and self.ahead(self.next_is_word_on_line):
            self.decisions.append(("asserts", self.start))
            self.next()
            if self.tok == "this":
                self.next()
            else:
                self.name()
            if self.optional("is"):
                self.type()
            return self.finish("Asserts", pos)
        if tok == HEAD:
            self.template_head(False)
            while True:
                self.type()
                if not self.template_literal(False):
                    break
            return self.finish("TemplateType", pos)
        return self.type_reference()

    def keyword_without_dot(self):
        node = self.token("KeywordType")
        return None if self.tok == "." else node

    def type_reference(self):
        pos = self.full
        name = self.entity(True, 1110)
        self.reference_arguments()
        return self.finish("TypeReference", pos, BLOCKS if name.pos == name.end else 0)

    def reference_arguments(self):
        if not self.bits & NEW_LINE and self.rescan_less() == "<":
            self.bracketed(TYPE_ARGUMENTS, self.type, "<", ">")

    def optional_type_arguments(self):
        if self.tok == "<":
            self.bracketed(TYPE_ARGUMENTS, self.type, "<", ">")
            return True
        return False

    def tuple_element(self):
        if self.ahead(self.starts_tuple_name):
            self.optional("...")
            self.keyword()    # the grammar knows it as a label
            self.optional("?")
            self.expect(":")
        self.optional("...")
        return self.type()

    def starts_tuple_name(self):
        if self.tok == "...":
            self.next()
        return self.tok in _WORDS and (self.next() == ":" or self.tok == "?" and self.next() == ":")

    def import_type(self):
        pos = self.full
        self.optional("typeof")
        self.expect("import")
        self.expect("(")
        self.type()
        if self.optional(","):
            self.expect("{")
            if self.tok in {"with", "assert"}:
                self.next()
            else:
                self.error(1005, "with")
            self.expect(":")
            self.import_attributes()
            self.optional(",")
            self.expect("}")
        self.expect(")")
        if self.optional("."):
            self.entity(True, 1110)
        self.reference_arguments()
        return self.finish("ImportType", pos)

    def starts_mapped_type(self):
        self.next()
        if self.tok in {"+", "-"}:
            return self.next() == "readonly"
        if self.tok == "readonly":
            self.next()
        return self.tok == "[" and self.next_is_name() and self.next() == "in"

    def mapped_type(self):
        pos = self.full
        self.next()
        if self.tok in {"readonly", "+", "-"}:
            sign = self.tok != "readonly"
            self.next()
            if sign:
                self.expect("readonly")
        self.decisions.append(("map", self.start))
        self.expect("[")
        if self.tok in _RESERVED:
            self.decisions.append(("name", self.start))
        self.word()
        self.expect("in")
        self.type()
        if self.optional("as"):
            self.type()
        self.expect("]")
        if self.tok in {"?", "+", "-"}:
            sign = self.tok != "?"
            self.next()
            if sign:
                self.expect("?")
        self.optional_type()
        self.semicolon()
        self.items(TYPE_MEMBERS, self.type_member)
        self.expect("}")
        return self.finish("MappedType", pos)

    def starts_function_type(self):
        tok = self.tok
        return (tok == "<" or tok == "new" or tok == "(" and self.starts_parameters_of_type()
                or tok == "abstract" and self.ahead(lambda: self.next_is("new")))

    def starts_parameters_of_type(self):
        """The answer of certainly_function_type, for which a pattern with expressions in it can have to be read."""
        if self.stars:
            return self.ahead(self.certainly_function_type)
        errors = self.errors
        place = "(", self.start, self.context, self.lists, bool(errors) and errors[-1][1] >= self.start and errors[-1][1]
        known = self.known.get(place)
        if known is None:
            nested = self.nested
            self.attempts += 1
            answer = self.ahead(self.certainly_function_type)
            self.attempts -= 1
            known = self.known[place] = answer, self.nested and not nested
        elif known[1]:
            self.nested = True
        return known[0]

    def certainly_function_type(self):
        self.next()
        if self.tok in {")", "..."}:
            return True
        if self.skips_parameter_start():
            if self.tok in {":", ",", "?", "="}:
                return True
            if self.tok == ")":
                return self.next() == "=>"
        return False

    def skips_parameter_start(self):
        if self.tok in _MODIFIERS:
            self.modifiers(False)
        if self.is_name() or self.tok == "this":
            self.next()
            return True
        if self.tok in {"[", "{"}:
            errors = self.errors
            known, place = len(errors), errors[-1][1] if errors else -1
            self.pattern()
            self.far = max(self.far, self.start)
            return all(error[1] == place for error in errors[known:])    # the compiler does not see a second one at a place
        return False

    def function_type(self):
        pos = self.full
        self.optional("abstract")
        constructs = self.optional("new")
        self.type_parameters()
        _, missing = self.parameters(TYPE)
        result = self.return_type("=>", False)
        return self.finish("ConstructorType" if constructs else "FunctionType", pos, BLOCKS if missing else result.flags & BLOCKS)

    def return_type(self, before, in_signature):
        if before == "=>":
            self.expect("=>")
        elif not self.optional(":"):
            if not in_signature or self.tok != "=>":
                return None
            self.error(1005, ":")
            self.next()
        return self.within(0, NO_CONDITIONAL, self.type_or_predicate)

    def type_or_predicate(self):
        pos = self.full
        at = self.start
        predicate = self.is_name() and self.attempt(self.predicate_start)
        if predicate:
            self.decisions.append(("predicate", at))
        result = self.type()
        return self.finish("Predicate", pos) if predicate else result

    def predicate_start(self):
        self.name()
        if self.tok == "is" and not self.bits & NEW_LINE:
            self.next()
            return True
        return False

    def type_parameters(self):
        if self.tok == "<":
            self.bracketed(TYPE_PARAMETERS, self.type_parameter, "<", ">")

    def type_parameter(self):
        pos = self.full
        self.modifiers(False, constants=True)
        self.name()
        if self.optional("extends"):
            if self.starts_type() or not self.starts_expression():
                self.type()
            else:
                self.unary()
        if self.optional("="):
            self.type()
        return self.finish("TypeParameter", pos)

    def type_members(self):
        if self.expect("{", absent="{}"):
            self.items(TYPE_MEMBERS, self.type_member)
            self.expect("}")

    def starts_type_member(self):
        if self.tok in {"(", "<", "get", "set"}:
            return True
        named = False
        while self.tok in _MODIFIERS:
            named = True
            self.next()
        if self.tok == "[":
            return True
        if self.tok in _PROPERTY_NAMES:
            named = True
            self.next()
        return named and (self.tok in {"(", "<", "?", ":", ","} or self.semicolon_possible())

    def type_member(self):
        pos = self.full
        if self.tok in {"(", "<"} or self.tok == "new" and self.ahead(lambda: self.next_in({"(", "<"})):
            self.optional("new")
            self.signature()
            self.member_end()
            return self.finish("Signature", pos)
        modifiers = self.modifiers(False)
        for word in ("get", "set"):
            if self.contextual_modifier(word):
                return self.accessor(pos, modifiers, TYPE)
        if self.starts_index_signature():
            return self.index_signature(pos)
        self.property_name()
        self.optional("?")
        if self.tok in {"(", "<"}:
            self.signature()
        else:
            self.optional_type()
            if self.tok == "=":
                self.initializer()
        self.member_end()
        return self.finish("Signature", pos)

    def signature(self):
        self.type_parameters()
        self.parameters(TYPE)
        self.return_type(":", True)

    def member_end(self):
        if not self.optional(","):
            self.semicolon()

    def starts_index_signature(self):
        return self.tok == "[" and self.ahead(self.certainly_index_signature)

    def certainly_index_signature(self):
        self.next()
        if self.tok in {"...", "]"}:
            return True
        if self.tok in _MODIFIERS:
            self.next()
            if self.is_name():
                return True
        elif not self.is_name():
            return False
        else:
            self.next()
        if self.tok in {":", ","}:
            return True
        return self.tok == "?" and self.next() in {":", ",", "]"}

    def index_signature(self, pos):
        self.decisions.append(("index", self.start))
        self.bracketed(PARAMETERS, lambda: self.parameter(False), "[", "]")
        self.optional_type()
        self.member_end()
        return self.finish("IndexSignature", pos)

    # --- parameters and patterns -----------------------------------------------------------------------------------

    def starts_parameter(self, notation):
        tok = self.tok
        return tok in _PATTERN_START or tok in {"...", "@"} or tok in _MODIFIERS or self.starts_type(not notation)

    def parameters(self, function, *, notation=False):
        """(AWAITS, whether the list is missing)"""
        at = self.start
        if not self.expect("(", absent="()"):
            return 0, True
        if function & TYPE:
            self.decisions.append(("signature", at))
        flags = self.parameter_list(function, True, notation)
        self.expect(")")
        return flags, False

    def parameter_list(self, function, certain, notation=False):
        kept = self.context
        outer = bool(kept & AWAIT)
        self.context = kept & ~(YIELD | AWAIT) | (YIELD if function & GENERATOR else 0) | (AWAIT if function & ASYNC else 0)
        if notation:
            flags = self.separated_items(NOTATION_PARAMETERS, self.notation_parameter)
        else:
            flags = self.separated_items(PARAMETERS, lambda: self.parameter(outer, certain, function & ASYNC))
        self.context = kept
        return flags

    def parameter(self, outer_await, certain=True, in_async=0):
        """A parameter.  "await" in its decorators has the meaning that it has around the function.

        When the compiler reads a file again, it takes over what has been read before without an error in the same context, unless this
        holds an "await" outside of an await context and does not stand in a function.  Only the decorators can then have another meaning.
        An attempt at an arrow function that ends before the name of a parameter leaves the compiler in the state "inside of a function".
        """
        pos, errors, at_signs = self.full, len(self.errors), len(self.at_signs)
        taken_over = outer_await and (pos in self.taken_over or pos in self.taken_over_nested and self.is_nested())
        if taken_over:
            outer_await = False
        modifiers = self.within_with(AWAIT if outer_await else 0, 0 if outer_await else AWAIT, self.modifiers, True)
        if outer_await:
            self.decisions.extend(("await", start) for start in self.at_signs[at_signs:])
        if self.tok == "this":
            self.identifier(True)
            self.optional_type()
            if modifiers is not None:
                self.report(1433, modifiers.pos, modifiers.end - modifiers.pos)
            return self.finish("Parameter", pos)
        nested, self.nested = self.nested, True
        self.optional("...")
        if not certain and self.tok not in _NOT_RESERVED and self.tok not in {"[", "{"}:
            return None
        name = self.pattern(18009)
        if name.pos == name.end and modifiers is None and self.tok in _MODIFIERS:
            self.next()    # a word that is no name, such as "enum" with the modifier "const" before it
        self.optional("?")
        self.optional_type()
        initializer = self.initializer()
        self.nested = nested
        node = self.finish("Parameter", pos, (modifiers.flags if modifiers is not None else 0) | of_name(name) | of(initializer))
        if not outer_await and len(self.at_signs) > at_signs and (taken_over or initializer is None and len(self.errors) == errors):
            self.decisions.append(("parameter" if in_async or not node.flags & AWAITS else "nested parameter", pos))
        return node

    def is_nested(self):
        return self.nested

    def notation_parameter(self):
        pos = self.full
        if self.tok in {"this", "new"}:
            self.word()
            self.expect(":")
        self.stars += 1
        if self.optional("module"):
            while self.tok not in {"}", END, ","}:
                if not self.skip_in_path():
                    break
            self.stars -= 1
            return self.finish("Parameter", pos)
        self.optional("...")
        self.type_or_predicate()
        self.stars -= 1
        self.optional("=")
        return self.finish("Parameter", pos)

    def skip_in_path(self):
        """The next token of a path behind "module:" in JSDoc, where a blank is one.  False for a blank."""
        text, at = self.text, self.end
        self.full = self.start = at
        self.bits, self.value = 0, ""
        if at >= self.size:
            self.tok = END
            return True
        char = text[at]
        self.end = at + 1
        if char in " \t\v\f":
            while text[self.end:self.end + 1] and text[self.end] in " \t\v\f\xa0\ufeff":
                self.end += 1
            self.tok = "<blank>"
            return False
        if self.identifier_char(char, True):
            while self.end < self.size and (text[self.end] == "-" or self.identifier_char(text[self.end], False)):
                self.end += 1
            self.value = text[at:self.end]
            self.tok = KEYWORDS.get(self.value, NAME)
            return True
        self.tok = char if char in "@*{}[]()<>=,." else UNKNOWN
        return True

    def pattern(self, private_code=18016):
        pos = self.full
        if self.tok == "[":
            self.next()
            flags = self.list_within(0, NO_IN, ARRAY_PATTERN, self.array_pattern_element)
            self.expect("]")
            return self.finish("Pattern", pos, flags)
        if self.tok == "{":
            self.next()
            flags = self.list_within(0, NO_IN, OBJECT_PATTERN, self.object_pattern_element)
            self.expect("}")
            return self.finish("Pattern", pos, flags)
        return self.binding_name(private_code)

    def array_pattern_element(self):
        pos = self.full
        if self.tok == ",":
            return self.finish("Omitted", pos)
        self.optional("...")
        name = self.pattern()
        return self.finish("BindingElement", pos, of_name(name) | of(self.initializer()))

    def object_pattern_element(self):
        pos = self.full
        self.optional("...")
        named = self.tok in _NOT_RESERVED
        name = self.property_name()
        flags = of_name(name)
        if not named or self.tok == ":":
            self.expect(":")
            flags |= of_name(self.pattern())
        return self.finish("BindingElement", pos, flags | of(self.initializer()))

    def initializer(self):
        return self.assignment(True) if self.optional("=") else None

    # --- expressions ------------------------------------------------------------------------------------------------

    def starts_left_hand_side(self):
        if self.tok == "import":
            return self.ahead(lambda: self.next_in({"(", "<", "."}))
        return self.tok in _LEFT_HAND_START or self.is_name()

    def starts_expression(self):
        tok = self.tok
        if tok in _EXPRESSION_START:
            return True
        if tok == "import":
            return self.ahead(lambda: self.next_in({"(", "<", "."}))
        return self.is_operator() or self.is_name()

    def is_operator(self):
        return self.tok in _PRECEDENCE and not (self.tok == "in" and self.context & NO_IN)

    def expression(self):
        kept = self.context
        self.context = kept & ~DECORATOR
        pos = self.full
        result = self.assignment(True)
        while self.tok == ",":
            self.next()
            right = self.assignment(True)
            result = Node("Binary", pos, self.full, (result.flags | right.flags) & AWAITS)
        self.context = kept
        return result

    def expression_with_in(self):
        return self.within(0, NO_IN, self.expression)

    def assignment(self, typed_arrows):
        """An assignment expression.  Without ``typed_arrows`` an arrow function has a return type only before another colon."""
        tok = self.tok
        if tok == "yield" and (self.context & YIELD or self.ahead(self.next_is_word_or_literal_on_line)):
            return self.yield_expression()
        if tok in {"(", "<", "async", "=>"}:
            if tok in {"<", "async"} and (self.attempts or self.start < self.far) and not self.stars:
                return self.once(self.assignment_with_arrow, typed_arrows)
            arrow = self.arrow_function(typed_arrows)
            if arrow is not None:
                return arrow
        return self.assignment_without_arrow(typed_arrows)

    def assignment_with_arrow(self, typed_arrows):
        arrow = self.arrow_function(typed_arrows)
        return arrow if arrow is not None else self.assignment_without_arrow(typed_arrows)

    def assignment_without_arrow(self, typed_arrows):
        pos = self.full
        result = self.binary(0)
        tok = self.tok
        if result.kind == "Identifier" and tok == "=>":
            return self.simple_arrow(pos, False, typed_arrows)
        if result.kind in _LEFT_HAND_SIDES and self.rescan_greater() in _ASSIGNMENTS:
            self.next()
            right = self.assignment(typed_arrows)
            return Node("Binary", pos, self.full, (result.flags | right.flags) & AWAITS)
        if self.tok != "?":
            return result
        self.next()
        flags = result.flags | self.within_with(0, NO_IN | DECORATOR, self.assignment, False).flags
        if self.expect(":"):
            flags |= self.assignment(typed_arrows).flags
        else:
            self.missing(1005, argument=":")
        return self.finish("Conditional", pos, flags & AWAITS)

    def yield_expression(self):
        pos = self.full
        self.next()
        flags = 0
        if not self.bits & NEW_LINE and (self.tok == "*" or self.starts_expression()):
            self.optional("*")
            flags = self.assignment(True).flags & AWAITS
        return self.finish("Yield", pos, flags)

    # --- arrow functions

    def arrow_function(self, typed_arrows):
        if self.tok == "=>":
            certain = True
        else:
            certain = self.ahead(self.starts_parenthesized_arrow)
        if certain:
            return self.parenthesized_arrow(True, True)
        if certain is None:
            arrow = self.attempt(lambda: self.possible_arrow(typed_arrows))
            if arrow:
                return arrow
        if self.tok == "async" and self.ahead(self.starts_async_arrow):
            pos = self.full
            self.next()
            self.binary(0)
            return self.simple_arrow(pos, True, typed_arrows)
        return None

    def starts_parenthesized_arrow(self):
        """True, False, or None when only an attempt can tell."""
        if self.tok == "async":
            self.next()
            if self.bits & NEW_LINE or self.tok not in {"(", "<"}:
                return False
        first, second = self.tok, self.next()
        if first == "(":
            if second == ")":
                return self.next() in {"=>", ":", "{"}
            if second in {"[", "{"}:
                return None
            if second == "...":
                return True
            if second in _MODIFIERS and second != "async" and self.ahead(self.next_is_name):
                return self.next() != "as"
            if not self.is_name() and second != "this":
                return False
            third = self.next()
            if third == ":":
                return True
            if third == "?":
                return self.next() in {":", ",", "=", ")"}
            return None if third in {",", "=", ")"} else False
        if not self.is_name() and self.tok != "const":
            return False
        if self.jsx:
            return self.ahead(self.starts_type_parameters_in_jsx)
        return None

    def starts_type_parameters_in_jsx(self):
        self.optional("const")
        third = self.next()
        if third == "extends":
            return self.next() not in {"=", ">", "/"}
        return third in {",", "="}

    def possible_arrow(self, typed_arrows):
        at = self.start
        if at in self.no_arrows or at in self.known_no_arrows:
            return None
        self.attempts += 1
        arrow = self.parenthesized_arrow(False, typed_arrows)
        self.attempts -= 1
        if arrow is None:
            self.far = max(self.far, self.start)
            self.no_arrows[at] = None
        return arrow

    def starts_async_arrow(self):
        """Whether one name and an arrow follow on the line.  The compiler reads the whole expression to find that out."""
        self.next()
        return not self.bits & NEW_LINE and self.is_name() and self.next() == "=>" and not self.bits & NEW_LINE

    def simple_arrow(self, pos, is_async, typed_arrows):
        self.expect("=>")
        self.arrow_body(is_async, typed_arrows)
        return self.finish("Arrow", pos)

    def parenthesized_arrow(self, certain, typed_arrows):
        pos = self.full
        is_async = self.optional("async")
        self.decisions.append(("arrow", self.start))    # the parenthesis, or the angle bracket before it
        self.type_parameters()
        if self.tok == "(":
            self.decisions.append(("arrow", self.start))
        if not self.expect("(", absent="()"):
            if not certain:
                return None
        else:
            if self.parameter_list(ASYNC if is_async else 0, certain) is None:
                return None
            if not self.expect(")") and not certain:
                return None
        colon = self.tok == ":"
        returned = self.return_type(":", False)
        if not certain and (returned is not None and returned.flags & BLOCKS
                            or self.tok != "=>" and (self.tok != "{" or returned is not None and returned.flags & NOTATION)):
            return None
        last = self.tok
        self.expect("=>")
        if last in {"=>", "{"}:
            # What follows the body can show that this is no arrow function.  Then the body is read again.
            self.arrow_body(is_async, typed_arrows, not certain and not typed_arrows and colon)
        else:
            self.name()
        if not typed_arrows and colon and self.tok != ":":
            return None
        return self.finish("Arrow", pos)

    def arrow_body(self, is_async, typed_arrows, uncertain=False):
        uncertain = (uncertain or self.start < self.far) and not self.stars
        function = ASYNC if is_async else 0
        tok = self.tok
        if tok == "{":
            self.function_block(function, uncertain=uncertain)
        elif tok not in {";", "function", "class"} and self.starts_statement() and (tok == "@" or not self.starts_expression()):
            self.function_block(function | NO_BRACE)
        else:
            nested, self.nested = self.nested, True
            kept = self.context
            self.context = kept & ~(YIELD | AWAIT) | (AWAIT if is_async else 0)
            self.once(self.assignment, typed_arrows) if uncertain else self.assignment(typed_arrows)
            self.context = kept
            self.nested = nested

    # --- operators

    def binary(self, lowest):
        pos = self.full
        return self.binary_rest(lowest, self.unary(), pos)

    def binary_rest(self, lowest, left, pos):
        while True:
            tok = self.tok if self.tok != ">" else self.rescan_greater()
            level = _PRECEDENCE.get(tok, -1)
            if level < lowest or level == lowest and tok != "**" or tok == "in" and self.context & NO_IN:
                return left
            if tok in {"as", "satisfies"}:
                if self.bits & NEW_LINE:
                    return left
                self.next()
                self.type()
                left = self.finish("As", left.pos, left.flags & AWAITS)
            else:
                self.next()
                right = self.binary(level)
                left = Node("Binary", pos, self.full, (left.flags | right.flags) & AWAITS)

    def unary(self):
        tok = self.tok
        if tok not in {"+", "-", "~", "!", "delete", "typeof", "void", "await"} and (tok != "<" or self.jsx):
            pos = self.full
            result = self.update()
            return self.binary_rest(_PRECEDENCE["**"], result, pos) if self.tok == "**" else result
        result = self.simple_unary()
        if self.tok == "**":
            at = self.after_trivia(result.pos)
            self.report(17007 if result.kind == "Assertion" else 17006, at, result.end - at, tok)
        return result

    def simple_unary(self):
        tok, pos = self.tok, self.full
        if tok in {"+", "-", "~", "!", "delete", "typeof", "void"}:
            self.next()
            return self.finish("Unary", pos, self.simple_unary().flags & AWAITS)
        if tok == "<":
            if self.jsx:
                return self.jsx_element(True, unary=True)
            self.next()
            self.type()
            self.expect(">")
            return self.finish("Assertion", pos, self.simple_unary().flags & AWAITS)
        if tok == "await" and (self.context & AWAIT or self.ahead(self.next_is_word_or_literal_on_line)):
            self.next()
            return self.finish("Await", pos, self.simple_unary().flags & AWAITS)
        return self.update()

    def update(self):
        tok, pos = self.tok, self.full
        if tok in {"++", "--"}:
            self.next()
            return self.finish("Unary", pos, self.left_hand_side().flags & AWAITS)
        if tok == "<" and self.jsx and self.ahead(lambda: self.next() == ">" or self.tok in _WORDS):
            return self.jsx_element(True)
        result = self.left_hand_side()
        if self.tok in {"++", "--"} and not self.bits & NEW_LINE:
            self.next()
            return self.finish("Postfix", result.pos, result.flags & AWAITS)
        return result

    # --- calls and members

    def left_hand_side(self):
        pos, tok = self.full, self.tok
        if tok == "import" and self.ahead(lambda: self.next_in({"(", "<"})):
            result = self.token("Import")
        elif tok == "import" and self.ahead(lambda: self.next_is(".")):
            at = self.start
            self.next()
            self.next()
            name = self.keyword()
            result = self.finish("MetaProperty", pos, name.flags)
            if name.more == "meta":
                self.imports_meta.append(at)
        elif tok == "super":
            result = self.super_expression()
        else:
            result = self.member_rest(pos, self.primary())
        return self.call_rest(pos, result)

    def super_expression(self):
        pos = self.full
        result = self.token("Keyword")
        if self.tok == "<":
            at = self.full
            arguments = self.attempt(self.type_arguments_in_expression)
            if arguments:
                self.report(2754, at, self.full - at)
                if self.tok not in _TEMPLATES:
                    result = Node("WithTypes", -1, -1, 0, (result, arguments))
        if self.tok in {"(", ".", "["}:
            return result
        self.expect(".", 1034)
        self.right_of_dot(True, True)
        return self.finish("Property", pos)

    def in_chain(self, node):
        if node.flags & CHAIN:
            return True
        inner = node
        while inner.kind == "NonNull" and not inner.flags & CHAIN:
            inner = inner.more
        if inner is node or not inner.flags & CHAIN:
            return False
        while node.kind == "NonNull":
            node.flags |= CHAIN
            node = node.more
        return True

    def member_rest(self, pos, result, chains=True):
        while True:
            tok = self.tok
            if tok not in _GOES_ON:
                return result
            question = tok == "?." and chains and self.ahead(self.starts_chain)
            if question:
                self.next()
                access = self.tok in _WORDS
            else:
                access = self.optional(".")
            if access:
                name = self.right_of_dot(True, True)
                chain = question or self.in_chain(result)
                if chain and name.kind == "Private":
                    self.report(18030, name.pos, name.end - name.pos)
                if result.kind == "WithTypes" and result.more[1] is not None:
                    start, end = result.more[1]
                    end = self.after_trivia(end) + 1
                    self.report(1477, start - 1, end - start + 1)
                result = self.finish("Property", pos, result.flags & AWAITS | of_name(name) | (CHAIN if chain else 0))
            elif self.tok == "[" and (question or not self.context & DECORATOR):
                self.next()
                if self.tok == "]":
                    index = self.missing(1011, True)
                else:
                    index = self.expression_with_in()
                self.expect("]")
                chain = question or self.in_chain(result)
                result = self.finish("Element", pos, (result.flags | index.flags) & AWAITS | (CHAIN if chain else 0))
            elif self.tok in _TEMPLATES:
                if not question and result.kind == "WithTypes":
                    result = result.more[0]
                result = self.tagged_template(pos, result, question)
            elif question:
                return result
            elif self.tok == "!" and not self.bits & NEW_LINE:
                self.next()
                result = self.finish("NonNull", pos, result.flags & AWAITS, result)
            else:
                arguments = self.tok in {"<", "<<"} and self.attempt(self.type_arguments_in_expression)
                if not arguments:
                    return result
                result = self.finish("WithTypes", pos, result.flags & AWAITS, (result, arguments))

    def starts_chain(self):
        self.next()
        return self.tok in _WORDS or self.tok == "[" or self.tok in _TEMPLATES

    def tagged_template(self, pos, tag, question):
        start = self.full
        if self.tok == TEMPLATE:
            self.rescan_template(True)
            template = self.literal()
        else:
            template = self.template(True)
        return self.finish("Tagged", pos, (tag.flags | template.flags) & AWAITS | (CHAIN if question else tag.flags & CHAIN), (start, template.end))

    def call_rest(self, pos, result):
        while True:
            result = self.member_rest(pos, result)
            arguments = None
            question = self.optional("?.")
            if question:
                arguments = self.tok in {"<", "<<"} and self.attempt(self.type_arguments_in_expression)
                if self.tok in _TEMPLATES:
                    result = self.tagged_template(pos, result, True)
                    continue
            if arguments or self.tok == "(":
                if not question and result.kind == "WithTypes":
                    result = result.more[0]
                flags = self.arguments()
                chain = question or self.in_chain(result)
                result = self.finish("Call", pos, result.flags & AWAITS | flags | (CHAIN if chain else 0))
                continue
            if question:
                self.missing(1003)
                result = self.finish("Property", pos, result.flags & AWAITS | CHAIN)
            return result

    def arguments(self):
        self.expect("(")
        flags = self.separated_items(ARGUMENTS, self.argument)
        self.expect(")")
        return flags

    def argument(self):
        return self.within(0, NO_IN | DECORATOR, self.element)

    def element(self):
        pos = self.full
        if self.tok == "...":
            self.next()
            return self.finish("Spread", pos, self.assignment(True).flags & AWAITS)
        if self.tok == ",":
            return self.finish("Omitted", pos)
        return self.assignment(True)

    def type_arguments_in_expression(self):
        """The range of the list, or None when these are no type arguments."""
        at = self.start
        if self.rescan_less() != "<":
            return None
        self.next()
        start = self.full
        self.attempts += 1
        self.separated_items(TYPE_ARGUMENTS, self.type)
        self.attempts -= 1
        end = self.full
        if self.rescan_greater() != ">":
            return None
        self.next()
        tok = self.tok
        if tok not in {"(", TEMPLATE, HEAD} and (
                tok in {"<", ">", "+", "-"} or not (self.bits & NEW_LINE or self.is_operator() or not self.starts_expression())):
            return None
        self.decisions.append(("type arguments", at))
        return start, end

    # --- primary expressions

    def primary(self):
        tok, pos = self.tok, self.full
        if tok == NAME:
            return self.identifier(True)
        if tok == TEMPLATE:
            if self.bits & BAD_ESCAPE:
                self.rescan_template(False)
            return self.literal()
        if tok in _LITERALS:
            return self.literal()
        if tok in {"this", "super", "null", "true", "false"}:
            return self.token("Keyword")
        if tok == "(":
            return self.once(self.parenthesized) if self.attempts else self.parenthesized()
        if tok == "[":
            self.next()
            flags = self.separated_items(ARRAY, self.element)
            self.expect("]")
            return self.finish("Array", pos, flags)
        if tok == "{":
            self.next()
            flags = self.separated_items(OBJECT, self.property, True)
            self.expect("}")
            return self.finish("Object", pos, flags)
        if tok == "function" or tok == "async" and self.ahead(lambda: self.next_on_line_is("function")):
            return self.function_expression()
        if tok == "@":
            modifiers = self.modifiers(True)
            if self.tok == "class":
                return self.class_like(pos, modifiers, "ClassExpression")
            self.missing(1109, True, absent="declaration")
            return self.finish("Missing", pos)
        if tok == "class":
            return self.class_like(pos, None, "ClassExpression")
        if tok == "new":
            return self.new_expression()
        if tok == "/" or tok == "/=":
            self.rescan_slash()
            return self.literal()
        if tok == HEAD:
            return self.template(False)
        if tok == PRIVATE:
            return self.private_name()
        return self.name(1109)

    def parenthesized(self):
        pos = self.full
        self.next()
        inner = self.expression_with_in()
        self.expect(")")
        return self.finish("Parenthesized", pos, inner.flags & AWAITS)

    def template(self, tagged):
        pos = self.full
        self.template_head(tagged)
        flags = 0
        while True:
            flags |= self.expression_with_in().flags
            if not self.template_literal(tagged):
                return self.finish("Template", pos, flags & AWAITS)

    def template_head(self, tagged):
        if not tagged and self.bits & BAD_ESCAPE:
            self.rescan_template(False)
        if self.tok != HEAD:
            raise ReadingFailed("a template that does not start again")
        self.next()

    def template_literal(self, tagged):
        """The part of a template behind an expression.  Whether another expression follows."""
        if self.tok != "}":
            self.error(1005, "}")
            self.lacks("tail")
            return False
        middle = self.rescan_template(tagged) == MIDDLE
        self.next()
        return middle

    def property(self):
        pos = self.full
        if self.optional("..."):
            return self.finish("SpreadProperty", pos, self.assignment(True).flags & AWAITS)
        modifiers = self.modifiers(True)
        for word in ("get", "set"):
            if self.contextual_modifier(word):
                return self.accessor(pos, modifiers, 0)
        generator = self.optional("*")
        named = self.is_name()
        name = self.property_name()
        self.optional("?")
        self.optional("!")
        if generator or self.tok in {"(", "<"}:
            return self.method(pos, modifiers, generator, name)
        flags = of_name(name)
        if not named or self.tok == ":":
            self.expect(":")
            flags |= self.within_with(0, NO_IN, self.assignment, True).flags
        elif self.optional("="):
            flags |= self.within_with(0, NO_IN, self.assignment, True).flags
        return self.finish("PropertyAssignment", pos, flags & AWAITS)

    def new_expression(self):
        pos = self.full
        self.next()
        if self.optional("."):
            return self.finish("MetaProperty", pos, self.keyword().flags)
        at = self.full
        callee = self.member_rest(at, self.primary(), False)
        if callee.kind == "WithTypes":
            callee = callee.more[0]
        if self.tok == "?.":
            self.error(1209)
        flags = self.arguments() if self.tok == "(" else 0
        return self.finish("New", pos, callee.flags & AWAITS | flags)

    # --- functions --------------------------------------------------------------------------------------------------

    def function_expression(self):
        kept = self.context
        self.context = kept & ~DECORATOR
        pos = self.full
        modifiers = self.modifiers(False)
        self.expect("function")
        function = GENERATOR if self.optional("*") else 0
        if modifiers is not None and "async" in modifiers.kinds:
            function |= ASYNC
        # The context makes no difference for the name.
        self.optional_binding_name()
        self.type_parameters()
        self.parameters(function)
        self.return_type(":", False)
        self.function_block(function)
        self.context = kept
        return self.finish("FunctionExpression", pos)

    def function_block(self, function, code=1005, uncertain=False):
        kept = self.context
        self.context = kept & ~(YIELD | AWAIT | DECORATOR) | (YIELD if function & GENERATOR else 0) | (AWAIT if function & ASYNC else 0)
        nested, self.nested = self.nested, True
        self.once(self.block, False) if uncertain else self.block(bool(function & NO_BRACE), code)
        self.nested = nested
        self.context = kept

    def function_block_or_end(self, function, code=1005):
        """The body of a function.  Whether there is one."""
        if self.tok != "{":
            if function & TYPE:
                self.member_end()
                return False
            if self.semicolon_possible():
                self.semicolon()
                return False
        self.function_block(function, code)
        return True

    def method(self, pos, modifiers, generator, name, code=1005):
        function = (GENERATOR if generator else 0) | (ASYNC if modifiers is not None and "async" in modifiers.kinds else 0)
        self.type_parameters()
        flags, _ = self.parameters(function)
        self.return_type(":", False)
        body = self.function_block_or_end(function, code)
        return self.finish("Method", pos, (modifiers.flags if modifiers is not None else 0) | of_name(name) | flags if body else 0)

    def accessor(self, pos, modifiers, function):
        name = self.property_name()
        self.type_parameters()
        flags, _ = self.parameters(0)
        self.return_type(":", False)
        body = self.function_block_or_end(function)
        return self.finish("Method", pos, (modifiers.flags if modifiers is not None else 0) | of_name(name) | flags if body else 0)

    # --- modifiers and classes ----------------------------------------------------------------------------------------

    def contextual_modifier(self, word):
        start = self.start
        if self.tok == word and self.attempt(self.can_follow_modifier):
            self.decisions.append(("modifier", start))
            return True
        return False

    def decorator(self, modifiers):
        pos = self.full
        start = self.start
        if not self.optional("@"):
            return False
        self.at_signs.append(start)
        known = len(self.at_signs)
        kept = self.context
        self.context = kept | DECORATOR
        if kept & AWAIT and self.tok == "await":
            at = self.full
            expression = self.name(1109)
            self.next()
            expression = self.call_rest(at, self.member_rest(at, expression))
        else:
            expression = self.left_hand_side()
        self.context = kept
        del self.at_signs[known:]    # those in its expression belong to other nodes
        modifiers.add("@", expression.flags & AWAITS, pos, self.full)
        return True

    def modifiers(self, decorators, constants=False, static_blocks=False):
        """The modifiers and decorators before a declaration, None without any."""
        if self.tok != "@" and self.tok not in _MODIFIERS:
            return None
        found = Modifiers()
        if decorators:
            while self.decorator(found):
                pass
        count = len(found.kinds)
        self.words(found, constants, static_blocks)
        if decorators and len(found.kinds) > count and self.tok == "@":
            while self.decorator(found):
                pass
            self.words(found, constants, static_blocks)
        return found if found.kinds else None

    def words(self, found, constants, static_blocks):
        while self.tok in _MODIFIERS:
            pos, tok, start = self.full, self.tok, self.start
            if tok == "const" and constants:
                if not self.attempt(self.next_follows_modifier_on_line):
                    return
            elif tok == "static" and ("static" in found.kinds or static_blocks and self.ahead(lambda: self.next_is("{"))):
                return
            elif not self.attempt(self.can_follow_modifier):
                return
            self.decisions.append(("modifier", start))
            found.add(tok, 0, pos, self.full)

    def next_follows_modifier_on_line(self):
        self.next()
        return not self.bits & NEW_LINE and self.tok in _AFTER_MODIFIER

    def class_like(self, pos, modifiers, kind):
        kept = self.context
        kinds, flags = (modifiers.kinds, modifiers.flags) if modifiers is not None else ((), 0)
        self.expect("class")
        if self.tok in _NOT_RESERVED and not (self.tok == "implements" and self.ahead(lambda: (self.next(), self.tok in _WORDS)[1])):
            self.identifier(True)
        self.type_parameters()
        if "export" in kinds:
            self.context |= AWAIT
        if self.tok in {"extends", "implements"}:
            flags |= self.items(HERITAGE, self.heritage_clause)
        if self.expect("{", absent="{}"):
            flags |= self.items(CLASS_MEMBERS, self.class_member)
            self.expect("}")
        self.context = kept
        if kind == "Class" and "declare" in kinds:
            flags = 0
        return self.finish(kind, pos, flags)

    def heritage_clause(self):
        pos = self.full
        self.next()
        return self.finish("HeritageClause", pos, self.separated_items(HERITAGE_TYPES, self.heritage_type))

    def heritage_type(self):
        pos = self.full
        result = self.left_hand_side()
        if result.kind == "WithTypes":
            return result
        if self.tok == "<":
            self.decisions.append(("base arguments", self.start))
        self.optional_type_arguments()
        return self.finish("WithTypes", pos, result.flags & AWAITS)

    def starts_class_member(self):
        if self.tok == "@":
            return True
        name = None
        while self.tok in _MODIFIERS:
            name = self.tok
            if name in _MEMBER_MODIFIERS:
                return True
            self.next()
        if self.tok == "*":
            return True
        if self.tok in _PROPERTY_NAMES:
            name = self.tok
            self.next()
        if self.tok == "[":
            return True
        if name is None:
            return False
        return name not in KEYWORDS or name in {"get", "set"} or self.tok in {"(", "<", "!", ":", "=", "?"} or self.semicolon_possible()

    def class_member(self):
        pos = self.full
        if self.tok == ";":
            return self.token("Semicolon")
        modifiers = self.modifiers(True, True, True)
        tok = self.tok
        if tok == "static" and self.ahead(lambda: self.next_is("{")):
            self.next()
            kept = self.context
            self.context = kept & ~YIELD | AWAIT
            body = self.block(False)
            self.context = kept
            return self.finish("StaticBlock", pos, body.flags & AWAITS)
        for word in ("get", "set"):
            if self.contextual_modifier(word):
                return self.accessor(pos, modifiers, 0)
        if tok == "constructor" or tok == STRING:
            constructor = self.attempt(lambda: self.constructor(pos))
            if constructor:
                return constructor
        if self.starts_index_signature():
            return self.index_signature(pos)
        if self.tok in _PROPERTY_NAMES and self.tok != PRIVATE or self.tok in {PRIVATE, "*", "["}:
            generator = self.optional("*")
            name = self.property_name()
            question = self.optional("?")
            if generator or self.tok in {"(", "<"}:
                return self.method(pos, modifiers, generator, name, 1144)
            return self.field(pos, modifiers, name, question)
        if modifiers is not None:
            return self.field(pos, modifiers, self.missing(1146, True), False)
        raise ReadingFailed("a class member that is none")

    def constructor(self, pos):
        if self.tok == STRING and (self.ahead(self.next) != "(" or self.value != "constructor"):
            return None
        self.next()
        self.type_parameters()
        self.parameters(0)
        self.return_type(":", False)
        self.function_block_or_end(0, 1144)
        return self.finish("Constructor", pos)

    def field(self, pos, modifiers, name, question):
        if not question and not self.bits & NEW_LINE:
            self.optional("!")
        typed = self.optional_type() is not None
        initializer = self.within(0, YIELD | AWAIT | NO_IN, self.initializer)
        self.semicolon_after_property(name, typed, initializer)
        return self.finish("Field", pos, (modifiers.flags if modifiers is not None else 0) | of_name(name) | of(initializer))

    # --- statements -------------------------------------------------------------------------------------------------

    def starts_statement(self):
        tok = self.tok
        if tok in _STATEMENT_START:
            return True
        if tok == "import":
            return self.ahead(self.declares) or self.ahead(lambda: self.next_in({"(", "<", "."}))
        if tok in {"const", "export"}:
            return self.ahead(self.declares)
        if tok in {"accessor", "public", "private", "protected", "static", "readonly"}:
            return self.ahead(self.declares) or not self.ahead(self.next_is_word_on_line)
        return self.starts_expression()

    def declares(self):
        """Whether a declaration starts here, after its modifiers."""
        while True:
            tok = self.tok
            if tok in {"var", "let", "const", "function", "class", "enum"}:
                return True
            if tok == "using":
                return self.ahead(self.next_is_binding_on_line)
            if tok == "await":
                return self.ahead(self.starts_await_using)
            if tok in {"interface", "type", "defer"}:
                return self.next_is_name_on_line()
            if tok in {"module", "namespace"}:
                self.next()
                return not self.bits & NEW_LINE and (self.is_name() or self.tok == STRING)
            if tok in {"abstract", "accessor", "async", "declare", "private", "protected", "public", "readonly"}:
                self.next()
                if self.bits & NEW_LINE:
                    return False
                if tok == "declare" and self.tok == "type":
                    return True
            elif tok == "global":
                return self.next() in {"{", NAME, "export"}
            elif tok == "import":
                return self.next() in {STRING, "*", "{"} or self.tok in _WORDS
            elif tok == "export":
                following = self.next()
                if following == "type":
                    following = self.ahead(self.next)
                if following in {"=", "*", "{", "default", "as", "@"}:
                    return True
            elif tok == "static":
                self.next()
            else:
                return False

    def next_is_binding_on_line(self, in_loop=False):
        self.next()
        if in_loop and self.tok == "of":
            return self.ahead(lambda: self.next_in({"=", ";", ":"}))
        return (self.tok in _NOT_RESERVED or self.tok == "{") and not self.bits & NEW_LINE

    def starts_await_using(self):
        return self.next() == "using" and self.next_is_binding_on_line()

    def statement(self):
        tok = self.tok
        read = _STATEMENTS.get(tok)
        if read is not None:
            return read(self)
        if tok == "@" or tok in _DECLARED and self.ahead(self.declares):
            return self.declaration()
        if (tok == "let" and self.ahead(lambda: self.next() in _NOT_RESERVED or self.tok in {"{", "["})
                or tok == "await" and self.ahead(self.starts_await_using) or tok == "using" and self.ahead(self.next_is_binding_on_line)):
            return self.variables(self.full, None)
        return self.expression_statement()

    def empty_statement(self):
        return self.token("Empty")

    def block_statement(self):
        return self.once(self.block, False) if self.start < self.far and self.nested and not self.stars else self.block(False)

    def variable_statement(self):
        return self.variables(self.full, None)

    def function_statement(self):
        return self.function_declaration(self.full, None)

    def class_statement(self):
        return self.class_like(self.full, None, "Class")

    def block(self, without_brace, code=1005):
        pos = self.full
        opened = self.expect("{", code, None if without_brace else "{}")
        if not opened and not without_brace:
            return self.finish("Block", pos)
        flags = self.items(BLOCK, self.statement)
        self.expect("}")
        result = self.finish("Block", pos, flags)
        if self.tok == "=":
            self.error(2809)
            self.next()
        return result

    def condition(self):
        """An expression in the parentheses behind the word that is the current token."""
        self.next()
        self.expect("(")
        flags = self.expression_with_in().flags & AWAITS
        self.expect(")")
        return flags

    def if_statement(self):
        pos = self.full
        flags = self.condition() | self.statement().flags
        if self.optional("else"):
            flags |= self.statement().flags
        return self.finish("If", pos, flags & AWAITS)

    def do_statement(self):
        pos = self.full
        self.next()
        flags = self.statement().flags & AWAITS
        self.expect("while")
        self.expect("(")
        flags |= self.expression_with_in().flags & AWAITS
        self.expect(")")
        self.optional(";")
        return self.finish("Do", pos, flags)

    def while_statement(self):
        pos = self.full
        flags = self.condition() | self.statement().flags
        return self.finish("While", pos, flags & AWAITS)

    def for_statement(self):
        pos, flags = self.full, 0
        self.next()
        awaited = self.optional("await")
        self.expect("(")
        tok = self.tok
        if tok != ";":
            if (tok in {"var", "let", "const"} or tok == "using" and self.ahead(lambda: self.next_is_binding_on_line(True))
                    or tok == "await" and self.ahead(self.starts_await_using)):
                flags = self.declarators(True)
            else:
                flags = self.within(NO_IN, 0, self.expression).flags
        if self.expect("of") if awaited else self.optional("of"):
            flags |= self.within_with(0, NO_IN, self.assignment, True).flags
        elif self.optional("in"):
            flags |= self.expression_with_in().flags
        else:
            self.expect(";")
            if self.tok not in {";", ")"}:
                flags |= self.expression_with_in().flags
            self.expect(";")
            if self.tok != ")":
                flags |= self.expression_with_in().flags
        self.expect(")")
        flags |= self.statement().flags
        return self.finish("For", pos, flags & AWAITS)

    def jump_statement(self):
        pos = self.full
        self.next()
        label = None if self.semicolon_possible() else self.name()
        self.semicolon()
        return self.finish("Jump", pos, of(label))

    def return_statement(self):
        pos = self.full
        self.next()
        value = None if self.semicolon_possible() else self.expression_with_in()
        self.semicolon()
        return self.finish("Return", pos, of(value))

    def with_statement(self):
        pos = self.full
        flags = self.condition() | self.statement().flags
        return self.finish("With", pos, flags & AWAITS)

    def switch_statement(self):
        pos = self.full
        flags = self.condition()
        self.expect("{")
        flags |= self.items(CLAUSES, self.clause)
        self.expect("}")
        return self.finish("Switch", pos, flags)

    def clause(self):
        pos, flags = self.full, 0
        if self.tok == "case":
            self.next()
            flags = self.expression_with_in().flags & AWAITS
        else:
            self.next()
        self.expect(":")
        flags |= self.items(CLAUSE_STATEMENTS, self.statement)
        return self.finish("Clause", pos, flags)

    def throw_statement(self):
        pos = self.full
        self.next()
        value = Node("Identifier", self.full, self.full, 0, "") if self.bits & NEW_LINE else self.expression_with_in()
        if not self.optional_semicolon():
            self.missing_semicolon_after(value)
        return self.finish("Throw", pos, value.flags & AWAITS)

    def try_statement(self):
        pos = self.full
        self.expect("try")
        flags = self.block(False).flags
        caught = self.tok == "catch"
        if caught:
            self.next()
            if self.optional("("):
                flags |= self.declarator(False).flags
                self.expect(")")
            flags |= self.block(False).flags
        if not caught or self.tok == "finally":
            self.expect("finally", 1472)
            flags |= self.block(False).flags
        return self.finish("Try", pos, flags & AWAITS)

    def debugger_statement(self):
        pos = self.full
        self.next()
        self.semicolon()
        return self.finish("Debugger", pos)

    def expression_statement(self):
        pos = self.full
        value = self.expression_with_in()
        flags = value.flags & AWAITS
        if value.kind == "Identifier" and self.tok == ":":
            self.next()
            return self.finish("Labeled", pos, (flags | self.statement().flags) & AWAITS)
        if not self.optional_semicolon():
            self.missing_semicolon_after(value)
        return self.finish("ExpressionStatement", pos, flags)

    # --- declarations

    def declaration(self):
        pos = self.full
        modifiers = self.modifiers(True)
        tok = self.tok
        exports = EXPORTS if modifiers is not None and "export" in modifiers.kinds else 0
        if tok in {"var", "let", "const", "using", "await"}:
            if tok == "await" and not self.ahead(self.starts_await_using):
                raise ReadingFailed("a declaration that starts with await")
            result = self.variables(pos, modifiers)
        elif tok == "function":
            result = self.function_declaration(pos, modifiers)
        elif tok == "class":
            result = self.class_like(pos, modifiers, "Class")
        elif tok == "interface":
            result = self.interface(pos)
        elif tok == "type":
            result = self.type_alias(pos)
        elif tok == "enum":
            result = self.enum(pos)
        elif tok in {"global", "module", "namespace"}:
            result = self.module(pos)
        elif tok == "import":
            result = self.import_declaration(pos)
        elif tok == "export":
            self.next()
            if self.tok == "as":
                self.next()
                if self.tok == "namespace":
                    self.decisions.append(("declaration", self.start))
                self.expect("namespace")
                self.name()
                self.semicolon()
                return self.finish("NamespaceExport", pos)
            result = self.export_assignment(pos) if self.tok in {"default", "="} else self.export_declaration(pos)
        elif modifiers is not None:
            self.missing(1146, True, absent="declaration")
            return self.finish("Missing", pos)
        else:
            raise ReadingFailed("a declaration that is none")
        result.flags |= exports
        return result

    def variables(self, pos, modifiers):
        flags = self.declarators(False)
        self.semicolon()
        if modifiers is not None:
            flags = 0 if "declare" in modifiers.kinds else flags | modifiers.flags
        return self.finish("Variables", pos, flags)

    def declarators(self, in_loop):
        self.decisions.append(("declaration", self.start))
        if self.tok == "await":
            self.next()
        self.next()
        if self.tok == "of" and self.ahead(lambda: self.next_is_name() and self.next() == ")"):
            return 0
        return self.list_within(NO_IN if in_loop else 0, 0 if in_loop else NO_IN, DECLARATORS, lambda: self.declarator(not in_loop))

    def declarator(self, exclamation):
        pos = self.full
        name = self.pattern(18029)
        if exclamation and name.kind == "Identifier" and self.tok == "!" and not self.bits & NEW_LINE:
            self.next()
        self.optional_type()
        initializer = None if self.tok in {"in", "of"} else self.initializer()
        return self.finish("Declarator", pos, of_name(name) | of(initializer))

    def function_declaration(self, pos, modifiers):
        kept = self.context
        kinds = modifiers.kinds if modifiers is not None else ()
        self.expect("function")
        function = GENERATOR if self.optional("*") else 0
        if "default" in kinds:
            self.optional_binding_name()
        else:
            self.binding_name()
        if "async" in kinds:
            function |= ASYNC
        self.type_parameters()
        if "export" in kinds:
            self.context |= AWAIT
        flags, _ = self.parameters(function)
        self.return_type(":", False)
        body = self.function_block_or_end(function, 1144)
        self.context = kept
        if modifiers is not None:
            flags |= modifiers.flags
        return self.finish("Function", pos, OWN_AWAITS if flags & AWAITS and body and "declare" not in kinds else 0)

    def interface(self, pos):
        self.decisions.append(("declaration", self.start))
        self.next()
        self.name()
        self.type_parameters()
        if self.tok in {"extends", "implements"}:
            self.items(HERITAGE, self.heritage_clause)
        self.type_members()
        return self.finish("Interface", pos)

    def type_alias(self, pos):
        self.decisions.append(("declaration", self.start))
        self.next()
        if self.bits & NEW_LINE:
            self.error(1142)
        self.name()
        self.type_parameters()
        self.expect("=")
        if self.tok != "intrinsic" or not self.attempt(self.keyword_without_dot):
            self.type()
        self.semicolon()
        return self.finish("TypeAlias", pos)

    def enum(self, pos):
        self.decisions.append(("declaration", self.start))
        self.next()
        self.name()
        if self.expect("{", absent="{}"):
            self.list_within(0, YIELD | AWAIT, ENUM_MEMBERS, self.enum_member)
            self.expect("}")
        return self.finish("Enum", pos)

    def enum_member(self):
        pos = self.full
        self.property_name()
        self.within(0, NO_IN, self.initializer)
        return self.finish("EnumMember", pos)

    def module(self, pos):
        tok = self.tok
        self.decisions.append(("declaration", self.start))
        if tok == "global":
            self.scan()    # the name of the declaration, which can have escapes
        else:
            self.next()
        if tok == "global" or tok == "module" and self.tok == STRING:
            if tok != "global":
                self.next()
            if self.tok == "{":
                self.module_block()
            else:
                self.semicolon()
            return self.finish("Module", pos)
        self.name()
        while self.optional("."):
            self.word()
        self.module_block()
        return self.finish("Module", pos)

    def module_block(self):
        if self.expect("{", absent="{}"):
            self.items(BLOCK, self.statement)
            self.expect("}")

    # --- imports and exports

    def import_declaration(self, pos):
        self.next()
        start, known = self.start, len(self.decisions)
        name = self.name() if self.is_name() else None
        phase = None
        if (name is not None and name.more == "type" and (self.tok != "from" or self.is_name() and self.ahead(lambda: self.next_in({"from", "="})))
                and (self.is_name() or self.tok in {"*", "{"})):
            phase = "type"
            del self.decisions[known:]
            self.decisions.append(("modifier", start))
            name = self.name() if self.is_name() else None
        elif name is not None and name.more == "defer" and (
                not self.ahead(lambda: self.next_is(STRING)) if self.tok == "from" else self.tok not in {",", "="}):
            phase = "defer"
            del self.decisions[known:]
            self.decisions.append(("modifier", start))
            name = self.name() if self.is_name() else None
        if name is not None and self.tok not in {",", "from"} and phase != "defer":
            self.expect("=")
            external = self.tok == "require" and self.ahead(lambda: self.next_is("("))
            if external:
                self.next()
                self.next()
                self.module_specifier()
                self.expect(")")
            else:
                self.entity(False)
            self.semicolon()
            return self.finish("ImportEquals", pos, EXPORTS if external else 0)
        if name is not None or self.tok in {"*", "{"}:
            if name is None or self.optional(","):
                if self.optional("*"):
                    self.expect("as")
                    self.name()
                else:
                    self.bracketed(SPECIFIERS, lambda: self.specifier(True), "{", "}")
            self.expect("from")
        self.module_specifier()
        self.optional_attributes()
        self.semicolon()
        return self.finish("Import", pos, EXPORTS)

    def module_specifier(self):
        if self.tok == STRING:
            self.next()
        else:
            self.expression()

    def optional_attributes(self):
        if self.tok in {"with", "assert"} and not self.bits & NEW_LINE:
            self.next()
            self.import_attributes()

    def import_attributes(self):
        if self.expect("{", absent="{}"):
            self.separated_items(ATTRIBUTES, self.import_attribute, True)
            self.expect("}")

    def import_attribute(self):
        pos = self.full
        if self.tok in _WORDS:
            self.word()
        else:
            self.next()
        self.expect(":")
        self.assignment(True)
        return self.finish("Attribute", pos)

    def export_name(self):
        """A name in braces, and its range when it is a word that no import can bind."""
        keyword = (self.start, self.end) if self.tok in KEYWORDS and not self.is_name() else None
        return (self.literal() if self.tok == STRING else self.word()), keyword

    def specifier(self, imported):
        pos, start, known = self.full, self.start, len(self.decisions)
        can_export = _WORDS | {STRING}
        name, keyword = self.export_name()
        renamed = type_only = False
        if name.kind == "Identifier" and name.more == "type":
            if self.tok == "as":
                at = self.start
                first = self.keyword()
                if self.tok == "as":
                    second_at = self.start
                    second = self.keyword()
                    renamed = True
                    if self.tok in can_export:
                        type_only = True
                        self.decisions.extend((("name", at), ("as", second_at)))
                        name, keyword = self.export_name()
                    else:
                        self.decisions.extend((("as", at), ("name", second_at)))
                        name = second
                elif self.tok in can_export:
                    renamed = True
                    self.decisions.append(("as", at))
                    name, keyword = self.export_name()
                else:
                    type_only = True
                    self.decisions.append(("name", at))
                    name = first
            elif self.tok in can_export:
                type_only = True
                name, keyword = self.export_name()
            if type_only:
                del self.decisions[known]
                self.decisions.append(("modifier", start))
        if not renamed and self.tok == "as":
            self.decisions.append(("as", self.start))
            self.next()
            name, keyword = self.export_name()
        if imported:
            if name.kind != "Identifier":
                at = self.after_trivia(name.pos)
                self.report(1003, at, name.end - at)
            elif keyword is not None:
                self.report(1003, keyword[0], keyword[1] - keyword[0])
        return self.finish("Specifier", pos)

    def export_declaration(self, pos):
        kept = self.context
        self.context |= AWAIT
        self.optional("type")
        source = True
        if self.optional("*"):
            if self.optional("as"):
                self.export_name()
            self.expect("from")
        else:
            self.bracketed(SPECIFIERS, lambda: self.specifier(False), "{", "}")
            source = self.tok == "from" or self.tok == STRING and not self.bits & NEW_LINE
            if source:
                self.expect("from")
        if source:
            self.module_specifier()
            self.optional_attributes()
        self.semicolon()
        self.context = kept
        return self.finish("Export", pos, EXPORTS)

    def export_assignment(self, pos):
        kept = self.context
        self.context |= AWAIT
        self.next()
        self.assignment(True)
        self.semicolon()
        self.context = kept
        return self.finish("ExportAssignment", pos, EXPORTS)

    # --- JSX ------------------------------------------------------------------------------------------------------

    def jsx_element(self, in_expression, *, outer=None, first=None, unary=False):
        """An element or a fragment.  ``outer`` is the tag around it, ``first`` the start of the elements in a row before it."""
        pos = self.full
        self.elements.append(self.start)
        opening = self.jsx_opening(in_expression)
        flags = opening.flags & AWAITS
        if opening.kind == "Opening":
            tag = opening.more
            last, inner = self.jsx_children(opening)
            flags |= inner
            if last is not None and self.closes_other(last, tag):
                closing = last.more[1]    # the end of this element, which the last child has taken
            else:
                closing = self.jsx_closing(tag, in_expression)
                flags |= closing.flags & AWAITS
                if tag.more != closing.more:
                    if outer is not None and outer.kind == "Opening" and outer.more.more == closing.more:
                        self.report(17008, tag.pos, tag.end - tag.pos)
                    else:
                        self.report(17002, closing.pos, closing.end - closing.pos)
            result = self.finish("Jsx", pos, flags, (tag, closing))
        elif opening.kind == "OpeningFragment":
            _, inner = self.jsx_children(opening)
            self.expect("</", absent="jsx </")
            if self.expect_here(">", 17015):
                self.next() if in_expression else self.scan_jsx()
            result = self.finish("Jsx", pos, flags | inner)
        else:
            result = Node("Jsx", opening.pos, opening.end, flags)
        if in_expression and not unary and self.tok == "<":
            first = result.pos if first is None else first
            following = self.attempt(lambda: self.jsx_element(True, first=first))
            if following:
                at = self.after_trivia(first)
                self.report(2657, at, following.end - at)
                return self.finish("Binary", pos, (result.flags | following.flags) & AWAITS)
        return result

    @staticmethod
    def closes_other(child, tag):
        """Whether the closing tag of a child belongs to the element around it."""
        return child.more is not None and child.more[0].more != child.more[1].more and tag.more == child.more[1].more

    def jsx_opening(self, in_expression):
        pos = self.full
        self.expect("<")
        if self.tok == ">":
            self.scan_jsx()
            return self.finish("OpeningFragment", pos)
        tag = self.jsx_tag()
        self.optional_type_arguments()
        flags = tag.flags & AWAITS | self.items(JSX_ATTRIBUTES, self.jsx_attribute)
        if self.tok == ">":
            self.scan_jsx()
            return self.finish("Opening", pos, flags, tag)
        self.expect("/")
        if self.expect_here(">"):
            self.next() if in_expression else self.scan_jsx()
        return self.finish("SelfClosing", pos, flags, tag)

    def jsx_name(self):
        """The name of a tag or an attribute: its text, or a pair of texts with a colon between them."""
        pos = self.full
        self.scan_jsx_name()
        this = self.tok == "this"
        name = self.unescaped_word()
        if name.pos == name.end:
            self.absent[-1] = (self.absent[-1][0], "jsx name", *self.absent[-1][2:])
        if self.optional(":"):
            self.scan_jsx_name()
            second = self.unescaped_word()
            return self.finish("Namespaced", pos, (name.flags | second.flags) & AWAITS, ("namespaced", name.more, second.more))
        return Node("This", pos, self.full, 0, ("this",)) if this else Node("Name", name.pos, name.end, name.flags, ("name", name.more))

    def jsx_tag(self):
        pos = self.full
        result = self.jsx_name()
        if result.kind != "Namespaced":
            while self.optional("."):
                name = self.right_of_dot(True, False, False)
                result = self.finish("Property", pos, result.flags & AWAITS, ("member", result.more, name.more))
        return result

    def jsx_attribute(self):
        pos = self.full
        if self.tok == "{":
            self.next()
            self.expect("...")
            flags = self.expression().flags & AWAITS
            self.expect("}")
            return self.finish("SpreadAttribute", pos, flags)
        name = self.jsx_name()
        if name.kind == "This":
            name.flags = 0
        flags = name.flags & AWAITS
        if self.tok == "=":
            if self.scan_jsx_value() == STRING:
                self.next()
            elif self.tok == "{":
                flags |= self.jsx_expression(True).flags
            elif self.tok == "<":
                flags |= self.jsx_element(True).flags & AWAITS
            else:
                self.error(1145)
        return self.finish("Attribute", pos, flags)

    def jsx_expression(self, in_attribute):
        pos, flags = self.full, 0
        self.next()
        if self.tok != "}":
            if not in_attribute:
                self.optional("...")
            flags = self.expression().flags & AWAITS
        if in_attribute:
            self.expect("}")
        elif self.expect_here("}"):
            self.scan_jsx()
        return self.finish("JsxExpression", pos, flags)

    def jsx_children(self, opening):
        """The last child, and AWAITS of all."""
        kept, last, flags = self.lists, None, 0
        self.lists |= 1 << JSX_CHILDREN
        while True:
            tok = self.rescan_jsx()
            if tok == END:
                if opening.kind == "OpeningFragment":
                    self.report(17014, opening.pos, opening.end - opening.pos)
                else:
                    tag = opening.more
                    at = min(self.after_trivia(tag.pos), tag.end)
                    self.report(17008, at, tag.end - at)
                break
            if tok in {"</", MARKER}:
                break
            if tok == JSX_TEXT:
                pos = self.full
                self.scan_jsx()
                child = self.finish("Text", pos)
            elif tok == "{":
                child = self.jsx_expression(False)
            else:
                child = self.jsx_element(False, outer=opening)
            last = child
            flags |= child.flags
            if opening.kind == "Opening" and child.kind == "Jsx" and self.closes_other(child, opening.more):
                break
        self.lists = kept
        return last if last is not None and last.kind == "Jsx" else None, flags & AWAITS

    def jsx_closing(self, tag, in_expression):
        self.expect("</", absent="jsx </")
        name = self.jsx_tag()
        if self.expect_here(">"):
            self.next() if in_expression or tag.more != name.more else self.scan_jsx()
        return name


_GOES_ON = frozenset({"?.", ".", "[", "!", "<", "<<", TEMPLATE, HEAD})
_STATEMENTS = {
    ";": Reader.empty_statement, "{": Reader.block_statement, "var": Reader.variable_statement, "function": Reader.function_statement,
    "class": Reader.class_statement, "if": Reader.if_statement, "do": Reader.do_statement, "while": Reader.while_statement, "for": Reader.for_statement,
    "continue": Reader.jump_statement, "break": Reader.jump_statement, "return": Reader.return_statement, "with": Reader.with_statement,
    "switch": Reader.switch_statement, "throw": Reader.throw_statement, "try": Reader.try_statement, "catch": Reader.try_statement,
    "finally": Reader.try_statement, "debugger": Reader.debugger_statement}


# --- the two readings ------------------------------------------------------------------------------------------------


class TwoReadings:
    """The first diagnostic of a file, or the parts of which it consists when it has none.

    ``forced``: the file is a module whatever it holds.  ``jsx_module``: an element of JSX makes it one.
    ``ambient``: a declaration file, of which nothing is read again.
    """

    def __init__(self, text, *, forced=False, jsx_module=False, ambient=False, **options):
        self.text, self.forced, self.jsx_module, self.ambient = text, forced, jsx_module, ambient
        self.first = Reader(text, **options)
        self.again = Reader(text, **options)
        self.again.seen = self.first.seen    # the tokens do not depend on the reading
        self.again.known_no_arrows = self.first.no_arrows
        self.taken_over, self.taken_over_nested = self.again.taken_over, self.again.taken_over_nested = set(), set()
        self.again.nested = None
        self.again.is_nested = self.is_nested
        self.decisions = 0     # how many decisions of the first reading have been looked at for this
        self.rows = []         # the statements of the first reading
        self.gaps = {}         # by the index of a statement: what is missing in it
        self.skipped = []      # the tokens that belong to none: (start, end)
        self.reached = []      # how far the diagnostics of the first reading have come, in the order in which they were reported
        self.ended = False
        self.flags = 0
        escapes = "\\u" in text    # a keyword can be spelled with one
        size = len(text)
        self.last_mark = size if escapes or jsx_module else max(text.rfind("export"), text.rfind("import"))
        self.last_await = size if escapes else text.rfind("await")
        self.first.next()
        self.first.lists = 1 << STATEMENTS

    def more(self):
        """Read one more statement.  False at the end of the file."""
        reader = self.first
        while reader.tok != END:
            if reader.starts_element(STATEMENTS, False):
                absent = len(reader.absent)
                row = reader.statement()
                if absent < len(reader.absent):
                    self.gaps[len(self.rows)] = reader.absent[absent:]
                self.rows.append(row)
                self.flags |= row.flags
                return True
            self.skipped.append((reader.start, reader.end))
            reader.leaves_list(STATEMENTS)
        self.ended = True
        return False

    def row(self, index):
        while index >= len(self.rows):
            if self.ended or not self.more():
                return None
        return self.rows[index]

    def next_row(self, index, awaiting):
        """The index of the next statement that is to be read again, or not; -1 without any."""
        while (row := self.row(index)) is not None:
            if bool(row.flags & (AWAITS | OWN_AWAITS)) is awaiting:
                return index
            index += 1
        return -1

    def is_module(self):
        """Whether the statements so far make the file a module; None when more of them can."""
        if self.forced or self.flags & EXPORTS or self.first.imports_meta or self.jsx_module and self.first.elements:
            return True
        return False if self.ended or self.first.full > self.last_mark else None

    def some_awaits(self):
        """Whether a statement holds an await that is seen from outside; without any the compiler reads nothing again."""
        while not self.flags & AWAITS:
            if self.first.full > self.last_await or self.ended or not self.more():
                return bool(self.flags & AWAITS)
        return True

    def run(self):
        """(the first diagnostic or None, the parts of the file)

        A part is ``("kept", first, last)`` with the indexes of statements of the first reading, or ``("again", start, end)``.
        """
        errors = self.first.errors
        module = self.is_module()
        while module is None:
            # A diagnostic between the start of the first statement and the first one to read again counts in any case.
            if errors and self.rows and self.rows[0].pos <= errors[0][1] < self.rows[-1].end and not self.flags & (AWAITS | OWN_AWAITS):
                return errors[0], None
            self.more()
            module = self.is_module()
        if self.ambient or not module or not self.some_awaits():
            while not errors and self.more():
                pass
            return errors[0] if errors else None, [("kept", 0, len(self.rows))]
        return self.read_again()

    def diagnostic_from(self, offset, before):
        """The first diagnostic of the first reading that is reported from an offset on, if it stands before the other one."""
        errors, reached = self.first.errors, self.reached
        for error in errors[len(reached):]:
            reached.append(max(reached[-1], error[1]) if reached else error[1])
        index = bisect_left(reached, offset)
        return errors[index] if index < len(errors) and (before is None or errors[index][1] < before) else None

    def read_again(self):
        parts, position = [], 0
        while position >= 0:
            offset, index = self.rows[position].pos, position
            while True:
                row = self.row(index)
                awaiting = row is not None and bool(row.flags & (AWAITS | OWN_AWAITS))
                # Without a row the first reading has ended, and all of its diagnostics from here on count.
                error = self.diagnostic_from(offset, None if row is None else row.pos if awaiting else row.end)
                if error is not None:
                    return error, None
                if row is None or awaiting:
                    break
                index += 1
            if index > position:
                parts.append(("kept", position, index))
            if row is None:
                break
            position = self.next_row(index, False)
            error, position, end = self.read_region(row.pos, position)
            if error is not None:
                return error, None
            parts.append(("again", row.pos, end))
            if position < 0:
                break
        return None, parts

    def take_over(self):
        """Look for parameters that the first reading has read and the second one takes over.  Whether there are new ones."""
        known, decisions = len(self.taken_over) + len(self.taken_over_nested), self.first.decisions
        for question, offset in decisions[self.decisions:]:
            if question == "parameter":
                self.taken_over.add(offset)
            elif question == "nested parameter":
                self.taken_over_nested.add(offset)
        self.decisions = len(decisions)
        return len(self.taken_over) + len(self.taken_over_nested) > known

    def is_nested(self):
        """The state of the second reading, which starts with the one that the first has at the end of the file."""
        if self.again.nested is None:
            while self.more():
                pass
            self.again.nested = self.first.nested
        return self.again.nested

    def read_region(self, start, position):
        """Read statements from an offset until one ends where the kept statement at an index starts."""
        reader = self.again
        reader.reset_to(start)
        reader.context, reader.lists = AWAIT, 0
        del reader.errors[:]
        reader.next()
        end = start
        while reader.tok != END:
            state = reader.tok, reader.full, reader.start, reader.end, reader.value, reader.bits
            self.take_over()
            while True:
                known, own, lengths = len(self.first.no_arrows), len(reader.no_arrows), [len(record) for record in reader.records]
                statement = reader.statement()
                # The first reading has found out before where no arrow function starts.
                while not self.ended and self.first.full <= reader.end:
                    self.more()
                if not self.take_over() and len(self.first.no_arrows) == known:
                    break
                reader.tok, reader.full, reader.start, reader.end, reader.value, reader.bits = state
                for record, length in zip(reader.records, lengths):
                    del record[length:]
                while len(reader.no_arrows) > own:
                    reader.no_arrows.popitem()
                reader.known.clear()
            if reader.full == state[1]:
                reader.next()
            if reader.errors:
                return reader.errors[0], position, end
            end = statement.end
            if position >= 0:
                kept = self.rows[position].pos
                if end == kept:
                    break
                if end > kept:
                    position = self.next_row(position + 1, False)
        return (reader.errors[0] if reader.errors else None), position, end
