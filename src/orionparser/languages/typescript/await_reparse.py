"""The compiler's two passes over a module that uses ``await`` at the top level.

TypeScript parses every file with ``await`` as an identifier first.  When the file
turns out to be a module, ``reparseTopLevelAwait`` parses the statements holding that
identifier again in the await context and keeps the others, together with their
diagnostics.  Both readings can end a statement at different places (``await /x/g``
is a division in the first one), so the statements of the result follow from the
boundaries of both.

This module holds the parts of that algorithm that do not depend on the grammar:
``holds_await`` is the flag that selects the statements to parse again, and ``Assembly`` is
the loop of ``reparseTopLevelAwait`` over the statement boundaries.  Both need a first pass
that is known exactly; see ``first_pass`` for what is reproduced of the compiler's recovery.
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import re

from orionparser.languages.javascript.pipeline import SourceSyntaxError    # noqa: F401 - for early_answer

LINE_BREAK = re.compile(r"\r\n|[\r\n\u2028\u2029]")
_COMMENT_BREAK = re.compile(r"[\r\n]")
_TRIVIA = re.compile(r"(?:\s|/\*.*?\*/|//[^\r\n\u2028\u2029]*)*", re.S)

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)


class Parentheses(set):
    """Where the first pass has read a parenthesis, up to ``end``."""

    end = 0


def first_token(source, start):
    """Where the first token from an offset on starts."""
    return _TRIVIA.match(source, start).end()


def same_line(source, start, end):
    """Whether only blanks and comments without a line break stand between two offsets."""
    between = _BLOCK_COMMENT.sub(lambda comment: "\n" if LINE_BREAK.search(comment[0]) else "", source[start:end])
    return not between.strip(" \t\v\f\xa0\ufeff")


class RegionEnd(Exception):
    """The statements parsed again have met a boundary of the first pass."""


class Statements(list):
    """The statement list of a parse, which asks after each one whether to stop."""

    def __init__(self, ended):
        super().__init__()
        self.ended = ended

    def append(self, statement):
        super().append(statement)
        if self.ended(statement["range"][1]):
            raise RegionEnd


# --- names that the await context refuses -------------------------------------------------------------------------

_REFUSED_AFTER = {"NEW": 1109, "TS_ENUM": 1003, "PARAM_LT": 1139, "TYPE_PARAM_MODIFIER": 1003, "NS": 2819, "TS_MODULE": 2819,
                  "DECL_AT": 1109, "AT": 1109, "DEFAULT_AT": 1109, "EXPR_AT": 1109}
_OUTSIDE = frozenset("ARROW ASYNC_ARROW FN_OPEN GEN_OPEN FN_PARAMS GEN_PARAMS FIELD_ASSIGN ENUM_OPEN".split())


def refused_name(stack, scope, previous, peek):
    """The diagnostic for ``await`` where a statement parsed again declares or binds that name.

    Returns the code and the token it is reported at (None for ``await`` itself), or None.
    ``stack`` holds the kinds of the parser's symbols, ``scope`` the context of the token.
    """
    kind = previous.type
    if kind == "ARROW_PARAMS" or (kind == "ASYNC_PARAMS" and "ASYNC_ARROW_HEAD" in stack[-3:-1]):
        # The parameter list is read as an expression that awaits nothing.
        following = peek()
        if following is None or following.value not in {")", ":", ",", "="} or _OUTSIDE.intersection(stack[:-1]):
            return None
        return 1109, following
    if scope != "module":
        return None
    imported = "IMPORT" in stack[-6:]
    if kind in _REFUSED_AFTER:
        if kind == "NEW" and stack[-2] in {"class_elements", "CLASS_STATIC", "CLASS_MODIFIER"}:
            return None    # the name of a member
        return None if "EXPORT" in stack[-3:] and kind in {"NS", "TS_MODULE"} else (_REFUSED_AFTER[kind], None)
    if kind == "COMMA" and stack[-2] == "ts_param_list":
        return 1139, None
    if imported and (kind in {"AS", "SPEC_TYPE"} or (kind == "ASSIGN" and stack[-3] == "IMPORT")):
        return 1003, None
    if imported and kind == "LBRACE":
        following = peek()
        return None if following is None or following.value == "as" else (1003, None)
    if kind == "IMPORT" and stack[-2] in {"module_items", "body", "EXPORT", "RPAREN", "ELSE", "DO", "COLON"}:
        following = peek()
        if following is not None and following.value in {"=", ","}:
            return 1109, following
        if following is not None and following.value == "from" and peek(2) is not None:
            return 1005, peek(2)
    return None


# --- the flag of the statements to parse again -------------------------------------------------------------------

_TYPE_FIELDS = frozenset({"typeAnnotation", "returnType", "typeParameters", "typeArguments", "superTypeArguments",
                          "superTypeParameters", "diagnostics", "range", "loc"})
# These never carry the flag to the node around them.
_OPAQUE = frozenset({"FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression", "TSDeclareFunction",
                     "TSModuleDeclaration", "TSEnumDeclaration", "TSInterfaceDeclaration", "TSTypeAliasDeclaration",
                     "TSImportEqualsDeclaration", "TSIndexSignature", "ImportDeclaration", "ExportAllDeclaration",
                     "TSExportAssignment", "TSNamespaceExportDeclaration", "TSMissingDeclaration"})


def _binding(node, pending):
    """Collect the expressions inside a binding: a bound name itself may be spelled await."""
    names = [node]
    while names:
        node = names.pop()
        if not node or node["type"] == "Identifier":
            if node:
                pending.append(node.get("decorators"))
            continue
        kind = node["type"]
        if kind == "TSParameterProperty":
            pending.append(node.get("decorators"))
            names.append(node["parameter"])
        elif kind == "AssignmentPattern":
            names.append(node["left"])
            pending.extend((node["right"], node.get("decorators")))
        elif kind == "RestElement":
            names.append(node["argument"])
            pending.append(node.get("decorators"))
        elif kind == "ArrayPattern":
            names.extend(node["elements"])
            pending.append(node.get("decorators"))
        elif kind == "ObjectPattern":
            pending.append(node.get("decorators"))
            for item in node["properties"]:
                if item["type"] == "Property":
                    if item["computed"]:
                        pending.append(item["key"])
                    names.append(item["value"])
                else:
                    names.append(item)
        else:
            pending.append(node)


def _function(function, pending):
    if function.get("body") is not None:
        for param in function["params"]:
            _binding(param, pending)


def seen_from_outside(statement):
    """Whether the flag of a statement reaches the file.  Without any that does, the compiler parses nothing again."""
    if statement["type"] in {"ExportNamedDeclaration", "ExportDefaultDeclaration"}:
        statement = statement.get("declaration") or statement
    return statement["type"] != "FunctionDeclaration"


def holds_await(statement):
    """The compiler's ContainsPossibleTopLevelAwait for a statement of the first pass."""
    if statement["type"] in {"ExportNamedDeclaration", "ExportDefaultDeclaration"}:
        statement = statement.get("declaration") or {"type": "TSExportAssignment"}
        if statement["type"] not in {"VariableDeclaration", "FunctionDeclaration", "ClassDeclaration"}:
            return False
    if statement.get("declare") or statement["type"] in {"TSMissingDeclaration", "ImportDeclaration", "ExportAllDeclaration", "TSExportAssignment"}:
        return False
    pending = [statement]
    if statement["type"] == "FunctionDeclaration":
        # Its own flags include the decorators and the parameters, although a node around it would not see them.
        pending = [statement.get("decorators")]
        _function(statement, pending)
    while pending:
        item = pending.pop()
        if item.__class__ is list:
            pending.extend(item)
            continue
        if item.__class__ is not dict:
            continue
        kind = item.get("type")
        if kind in {"Identifier", "JSXIdentifier"}:
            if item["name"] == "await":
                return True
            pending.append(item.get("decorators"))
        elif kind in _OPAQUE:
            continue
        elif kind in {"ExportNamedDeclaration", "ExportDefaultDeclaration"}:
            # Only reached inside a block, where the declaration is an error of a later stage.
            declaration = item.get("declaration") or {}
            if declaration.get("type") in {"VariableDeclaration", "ClassDeclaration"}:
                pending.append(declaration)
        elif kind in {"MemberExpression", "JSXMemberExpression"}:
            pending.append(item["object"])
            if item.get("computed"):
                pending.append(item["property"])
        elif kind == "MethodDefinition" or (kind == "Property" and (item.get("method") or item["kind"] in {"get", "set"})):
            if item["value"].get("body") is None or item["kind"] == "constructor":
                continue
            pending.append(item.get("decorators"))
            if item["computed"]:
                pending.append(item["key"])
            _function(item["value"], pending)
        elif kind == "Property":
            if item["computed"]:
                pending.append(item["key"])
            value = item["value"]
            if item.get("shorthand"):
                value = value.get("right")
            pending.append(value)
        elif kind == "PropertyDefinition":
            if item.get("declare"):
                continue
            pending.extend((item.get("decorators"), item["key"] if item["computed"] else None, item.get("value")))
        elif kind == "VariableDeclarator":
            _binding(item["id"], pending)
            pending.append(item.get("init"))
        elif kind == "CatchClause":
            if item.get("param"):
                _binding(item["param"], pending)
            pending.append(item["body"])
        elif kind in {"ClassDeclaration", "ClassExpression"}:
            if not item.get("declare"):
                pending.extend(value for key, value in item.items() if key != "id" and key not in _TYPE_FIELDS)
        else:
            pending.extend(value for key, value in item.items() if key not in _TYPE_FIELDS)
    return False


_OUTSIDE_AWAITS = frozenset({"NS", "TS_MODULE", "GLOBAL", "ENUM_OPEN", "INTERFACE", "DECL_AT", "DEFAULT_AT", "EXPR_AT", "AT", "TYPE_ALIAS", "STATIC_OPEN", "DECLARE", "EXPORT", "IMPORT",
                             "ARROW", "ASYNC_ARROW", "DECL_FUNCTION", "FUNCTION", "ASYNC_HEAD", "TS_ENUM", "DECL_CLASS", "CLASS"})
# A name behind these is perhaps only declared, or the name of a property.
_NAMES_AFTER = frozenset("CONST VAR LET USING using_keyword COMMA DOT OPTIONAL OBJECT_OPEN BIND_OBJECT BIND_ARRAY".split())


def unfinished_awaits(symbols):
    """Whether an unfinished statement holds the identifier in what is on the stack of the parser: True, or None when it is not known."""
    before = None
    if len(symbols) > 3 and symbols[0].type == "DECL_CLASS" and all(symbol.type != "LBRACE" for symbol in symbols):
        symbols = symbols[3:]    # in the head of a class, behind its name
    for symbol in symbols:
        if symbol.type in _OUTSIDE_AWAITS or symbol.type.endswith(("_OPEN", "_PARAMS")) and symbol.type != "OBJECT_OPEN":
            return None
        value, before, behind = symbol.value, symbol.type, before
        name = value == "await" or isinstance(value, dict) and value.get("type") == "Identifier"
        if name and (behind in _NAMES_AFTER or symbol.type.endswith("_key")):
            continue
        if symbol.type == "IDENTIFIER" and symbol.value == "await" or isinstance(symbol.value, (dict, list)) and holds_await(
                {"type": "ExpressionStatement", "expression": symbol.value}):
            return True
    return None


# --- reparseTopLevelAwait ----------------------------------------------------------------------------------------

@dataclass
class Row:
    """A statement of the first pass: where its leading trivia starts, its end, the flag, and its first token."""
    start: int
    end: int
    awaits: bool
    first: int = -1


@dataclass
class Segment:
    """Consecutive statements of the result that come from one parse of the source."""
    start: int
    end: int
    first: int | None    # index of the first kept statement; None for statements parsed again
    last: int = 0
    parsed: object = None


def rows_of(statements, awaits, skipped=(), before=()):
    """``skipped`` holds the ends of the tokens that belong to no statement, ``before`` the rows of the earlier statements."""
    rows, start = [], before[-1].end if before else 0
    for statement, flag in zip(statements, awaits):
        first, end = statement["range"]
        index = bisect_right(skipped, first)
        if index:
            start = max(start, skipped[index - 1])
        rows.append(Row(start, end, flag, first))
        start = end
    return rows


def kept_region(rows, offset):
    """Where the kept statements around an offset start and end; None in an awaiting statement or at the first token after it."""
    index = bisect_right(rows, offset, key=lambda row: row.start) - 1
    if index < 0 or rows[index].awaits or index and rows[index - 1].awaits and offset <= rows[index].first:
        return None
    first = index
    while first and not rows[first - 1].awaits:
        first -= 1
    if offset >= rows[index].end and index + 1 < len(rows) and not rows[index + 1].awaits:
        index += 1    # a token that belongs to no statement: what follows it shows that it starts none
    return rows[first].start, max(rows[index].end, offset + 1)


def in_region(rows, ends, offset):
    """Whether the statement at an offset is one of those that the compiler parses again.

    ``rows`` are the statements of the first pass up to the offset at least, ``ends`` the ends of the statements before it
    in the final reading.  The result is None when a statement counts of which the flag is None, that is, not known.
    """
    index = 0
    while True:
        start = next((i for i in range(index, len(rows)) if rows[i].awaits is not False), None)
        if start is None or rows[start].start >= offset:
            return False
        if any(row.awaits is None for row in rows[start:]):
            return None
        index = next((i for i in range(start, len(rows)) if not rows[i].awaits), len(rows))
        for end in ends[bisect_right(ends, rows[start].start):]:
            if index < len(rows) and end == rows[index].start:
                break
            if index < len(rows) and end > rows[index].start:
                index = next((i for i in range(index + 1, len(rows)) if not rows[i].awaits), len(rows))
        else:
            return True


_BLOCKS = frozenset({"BlockStatement", "FunctionDeclaration", "ClassDeclaration", "SwitchStatement", "TryStatement", "TSInterfaceDeclaration",
                     "TSEnumDeclaration", "EmptyStatement", "DoWhileStatement", "TSMissingDeclaration"})


def needs_semicolon(statement, last):
    """Whether a statement that ends with the character ``last`` still lacks its semicolon."""
    while True:
        kind = statement["type"]
        if kind in _BLOCKS or last == ";" or kind == "TSModuleDeclaration" and statement.get("body"):
            return False
        inner = (statement.get("alternate") or statement["consequent"] if kind == "IfStatement" else
                 statement["body"] if kind in {"ForStatement", "ForInStatement", "ForOfStatement", "WhileStatement", "WithStatement",
                                               "LabeledStatement"} else
                 statement.get("declaration") if kind == "ExportNamedDeclaration" or kind == "ExportDefaultDeclaration" else None)
        if inner is None or not inner["type"].endswith(("Statement", "Declaration")):
            # The first pass reports a missing semicolon behind the brace of a type at the same place.
            return last != "}" or kind in {"ExpressionStatement", "VariableDeclaration", "ReturnStatement", "ThrowStatement"}
        statement = inner


class MoreStatements(Exception):
    """How the statements to parse again go on depends on the first pass behind an offset, which it has not reached yet."""


class Assembly:
    """The segments of the final file.  ``fail`` is called for the first diagnostic that survives, and raises.

    ``rows`` and ``errors`` can still grow while ``complete`` is false: ``advance`` then goes as far as the statements known
    so far decide.  What it has done holds whatever follows, so nothing is parsed again twice.

    ``parse_again(start, ended, boundary)`` parses statements in the await context from an offset.
    It calls ``ended(end)`` after each statement and stops when that returns true, or at the end of
    the file.  ``boundary(offset)`` is the offset being waited for, if any, when an error stands at ``offset``.
    It returns the parse and the end of its last statement.
    """

    def __init__(self, rows, errors, parse_again, fail, *, complete=True):
        self.rows, self.errors, self.parse_again, self.fail = rows, errors, parse_again, fail
        self.complete = complete
        self.segments = []
        self.position = 0         # the first row that is not in the segments yet, unless it is parsed again; -1 at the end
        self.at = None            # where the statements to parse again go on; None in statements that are kept
        self.unsettled = False    # whether a statement ends there of which the end was not compared with the position
        self.unknown_from = 0     # an error stands there, and only more rows tell whether it counts
        self.seen = 0             # no awaiting row stands between the position and this one
        self.reached = []
        self.lexical = {}

    def finish(self):
        self.complete = True
        self.advance()
        return self.segments

    def state(self):
        return len(self.segments), self.position, self.at, self.unsettled, self.unknown_from, self.seen

    def restore(self, state):
        size, self.position, self.at, self.unsettled, self.unknown_from, self.seen = state
        del self.segments[size:]

    def advance(self, stop=None):
        """Go on as far as possible.  With ``stop``, end at that row, which can be kept or parsed again."""
        for error in self.errors[len(self.reached):]:
            # The compiler takes the first diagnostic that starts at or after an offset, in the order of reporting.
            # A name before a missing semicolon is reported behind its position, hence the running maximum.
            self.reached.append(max(self.reached[-1], error.offset) if self.reached else error.offset)
            if hasattr(error, "token_start"):
                self.lexical.setdefault(error.token_start, error)
        while self.at is not None or 0 <= self.position < len(self.rows) and self.position != stop:
            if self.at is not None:
                if not self.again():
                    return
                continue
            start = self.following(max(self.seen, self.position), True)
            self.seen = len(self.rows) if start < 0 else start
            if stop is not None and self.seen > stop:
                self.seen = start = stop
            self.copied(self.position, start)
            if start < 0:
                if self.complete:
                    self.keep(self.position, len(self.rows))
                    self.position = -1
                return
            self.keep(self.position, start)
            self.position = start
            if start != stop:
                self.at, self.unsettled = self.rows[start].start, False

    def following(self, index, awaiting):
        rows = self.rows
        for i in range(index, len(rows)):
            if rows[i].awaits is awaiting:
                return i
        return -1

    def keep(self, first, last):
        if first < last:
            self.segments.append(Segment(self.rows[first].start, self.rows[last - 1].end, first, last))

    def copied(self, first, last):
        low = bisect_left(self.reached, self.rows[first].start)
        if low == len(self.errors):
            return
        high = len(self.errors)
        if last >= 0 or not self.complete:
            # The statement that is not known yet can be parsed again.
            high = max(low, bisect_left(self.reached, self.rows[last].start if last >= 0 else self.rows[-1].end))
        if low < high:
            self.fail(self.errors[low])

    def again(self):
        """Parse on until a statement ends where a kept one starts.  False when more statements have to be known first."""
        rows, known = self.rows, self.complete
        limit = rows[-1].end    # every statement that is not known yet starts there or behind it
        # The first kept row that has not been passed.  While it is not known, ``searched`` tells where it can be.
        position, searched = self.following(self.position, False), len(rows)
        unsettled = False

        def ended(end):
            nonlocal position, searched, unsettled
            if position < 0:
                unsettled = not known and end >= limit
                return unsettled
            if end > rows[position].start:
                # The statement ate into the next one, which must be parsed again too.
                searched = position + 1
                position = self.following(searched, False)
                if position < 0:
                    searched = len(rows)
                return False
            return end == rows[position].start

        def boundary(offset):
            if position < 0 and not known and offset >= limit:
                raise MoreStatements(offset)
            return rows[position].start if position >= 0 else None

        start = self.at
        if self.unsettled:
            if ended(start):
                if unsettled:
                    return False
                return self.settle(position)
            self.unsettled = False
            self.position = position if position >= 0 else searched
        if position < 0 and not known and (start >= limit or self.unknown_from >= limit):
            return False
        try:
            parsed, end = self.parse_again(start, ended, boundary)
        except MoreStatements as more:
            self.unknown_from = more.args[0]
            return False
        self.segments.append(Segment(start, end, None, parsed=parsed))
        if unsettled or position < 0 and not known:
            self.position, self.at, self.unsettled = searched, end, unsettled
            return False
        if position >= 0 and end == rows[position].start:
            return self.settle(position)
        self.position, self.at, self.seen = position, None, position
        return True

    def settle(self, position):
        """The statements parsed again end where the kept one at the position starts."""
        self.position, self.at, self.unsettled, self.seen = position, None, False, position
        # The compiler has scanned the first token of the statement that follows, with its lexical error.
        if self.rows[position].first in self.lexical:
            self.fail(self.lexical[self.rows[position].first])
        return True


def join(source, segments, kept_body, kept_tokens, kept_comments):
    """Body, tokens and comments of the segments, and the order of the comments when statements repeat.

    A statement of the first pass can follow its own reparse, because the compiler moves on by
    one statement only when a reparsed one ends beyond the next boundary.  The file then holds both.
    """
    body, tokens, comments, order = [], [], {}, []
    offsets = [token["offset"] for token in kept_tokens]
    reached = finished = 0
    repeats = any(after.start < before.end for before, after in zip(segments, segments[1:]))
    for index, segment in enumerate(segments):
        if segment.first is None:
            statements, own_tokens, own_comments = segment.parsed
        else:
            statements, own_comments = kept_body[segment.first:segment.last], kept_comments
            own_tokens = kept_tokens[bisect_left(offsets, segment.start):bisect_left(offsets, segment.end)]
        # The tokens that the first pass has skipped before the segment belong to no statement.
        tokens.extend(kept_tokens[bisect_left(offsets, reached):bisect_left(offsets, segment.start)])
        comments.update((start, text) for start, text in kept_comments.items() if reached <= start < segment.start)
        body.extend(statements)
        tokens.extend(own_tokens)
        limit = segments[index + 1].start if index + 1 < len(segments) else len(source)
        limit = max(limit, segment.end)
        comments.update((start, text) for start, text in own_comments.items() if max(reached, segment.start) <= start < limit)
        reached = max(reached, segment.end)
        if own_tokens:
            finished = segment.end
        if repeats and own_tokens:
            owned = _owned_comments(source, own_comments, segment.start, own_tokens[0]["offset"], own_tokens[-1]["end"])
            for start in owned:
                comments.setdefault(start, own_comments[start])    # what one pass takes for a comment can be a part of a token in the other
            order.extend(owned)
    if repeats:
        # The end-of-file token owns the comments on the lines after the last statement.
        order.extend(_leading(source, comments, finished, len(source)))
    return body, tokens, comments, order


def _gap(source, comments, start, end):
    """The comments between two tokens, each with whether a line break precedes it."""
    broken, position = start == 0, start
    for offset in sorted(offset for offset in comments if start <= offset < end):
        # The compiler starts a new line for its comments only at these two characters.
        broken = broken or _COMMENT_BREAK.search(source, position, offset) is not None
        yield offset, broken
        position = offset + len(comments[offset])


def _leading(source, comments, start, end):
    return [offset for offset, broken in _gap(source, comments, start, end) if broken]


def _owned_comments(source, comments, start, first, last):
    """A token owns the comments before it on earlier lines and those after it on its own line."""
    inside = sorted(offset for offset in comments if first <= offset < last)
    trailing = [offset for offset, broken in _gap(source, comments, last, first_token(source, last)) if not broken]
    return _leading(source, comments, start, first) + inside + trailing
