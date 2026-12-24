"""The compiler's two passes over a module that uses ``await`` at the top level.

TypeScript parses every file with ``await`` as an identifier first.  When the file
turns out to be a module, ``reparseTopLevelAwait`` parses the statements holding that
identifier again in the await context and keeps the others, together with their
diagnostics.  Both readings can end a statement at different places (``await /x/g``
is a division in the first one), so the statements of the result follow from the
boundaries of both.

This module holds the parts of that algorithm that do not depend on the grammar:

* ``FirstPass`` collects the first pass.  It accepts a pass without diagnostics, and
  the few recoveries of the compiler that consume no token and are therefore known
  exactly: the missing operand (TS1109) and the missing ``:`` of a conditional
  (TS1005).  Any other error raises ``InexactFirstPass``: the compiler would skip
  tokens or leave a list there, and the caller must not guess the boundaries.
* ``holds_await`` is the flag that selects the statements to parse again.
* ``assemble`` is the loop of ``reparseTopLevelAwait`` over the statement boundaries.
"""
from bisect import bisect_left
from dataclasses import dataclass
import re

LINE_BREAK = re.compile(r"\r\n|[\r\n\u2028\u2029]")

# Raw token kinds that can neither start nor be an operand.
_ENDS_OPERAND = frozenset(
    "SEMICOLON RPAREN RBRACKET RBRACE COMMA COLON QUESTION DOT OPTIONAL ASSIGN COMPOUND_ASSIGN EXTENDS IF ELSE FOR "
    "WHILE DO RETURN BREAK CONTINUE THROW TRY CATCH FINALLY SWITCH CASE DEFAULT WITH DEBUGGER VAR CONST EXPORT "
    "TEMPLATE_MIDDLE TEMPLATE_TAIL UNTAGGED_TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_TAIL END".split())
_BINARY = frozenset("MULTIPLY POWER REMAINDER BIT_AND BIT_OR BIT_XOR AND OR COALESCE EQUALITY INSTANCEOF IN".split())
# After these an operand is mandatory, and its absence is reported without consuming anything.
NEEDS_OPERAND = _BINARY | frozenset(
    "RELATION SHIFT PLUS MINUS DIVIDE NOT BIT_NOT TYPEOF VOID DELETE INCREMENT DECREMENT AWAIT ASSIGN COMPOUND_ASSIGN "
    "TEMPLATE_HEAD TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_HEAD UNTAGGED_TEMPLATE_MIDDLE".split())
# A conditional whose second operand is complete cannot go on with these.
_ENDS_CONDITIONAL_ARM = (_ENDS_OPERAND - {"COLON", "QUESTION", "DOT", "OPTIONAL", "ASSIGN", "COMPOUND_ASSIGN"}) | {
    "NUMBER", "STRING"}


class InexactFirstPass(Exception):
    """The first pass needs an error recovery that is not reproduced here."""


class RegionEnd(Exception):
    """The statements parsed again have met a boundary of the first pass."""


def ends_operand(kind, value, source, end):
    """Whether the compiler cannot start an operand with this raw token."""
    if kind in _ENDS_OPERAND:
        return value != "/="
    if kind in _BINARY:
        return True
    if kind in {"RELATION", "SHIFT"}:
        return not value.startswith("<") or value == "<="
    if kind == "RESERVED":
        return value == "enum"
    # import starts one only as a call or a meta property.
    return kind == "IMPORT" and re.match(r"\s*[\w$\"'{*]", source[end:end + 100]) is not None


def ends_conditional_arm(kind, value):
    return kind in _ENDS_CONDITIONAL_ARM or (kind == "RESERVED" and value == "enum")


def is_binary_operator(kind, value):
    return kind in _BINARY or (kind in {"RELATION", "SHIFT"} and value[:1] != "<")


class Statements(list):
    """The statement list of a parse, which asks after each one whether to stop."""

    def __init__(self, ended):
        super().__init__()
        self.ended = ended

    def append(self, statement):
        super().append(statement)
        if self.ended(statement["range"][1]):
            raise RegionEnd


class FirstPass:
    """Statements and diagnostics of a pass that the grammar follows exactly.

    It takes the place of the grammar's ``script_pass``.  The grammar's own recoveries
    record their error, which ends the attempt.
    """

    first_error = None

    def __init__(self):
        self.statements = []
        self.errors = []
        self.incomplete_module_indicator = False
        self.has_jsx = False

    def record(self, error):
        raise InexactFirstPass(str(error))

    def missing(self, error):
        # The compiler reports one diagnostic at most for each position.
        if not self.errors or self.errors[-1].offset != error.offset:
            self.errors.append(error)


# --- the flag of the statements to parse again -------------------------------------------------------------------

_TYPE_FIELDS = frozenset({"typeAnnotation", "returnType", "typeParameters", "typeArguments", "superTypeArguments",
                          "superTypeParameters", "diagnostics", "range", "loc"})
# These never carry the flag to the node around them.
_OPAQUE = frozenset({"FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression", "TSDeclareFunction",
                     "TSModuleDeclaration", "TSEnumDeclaration", "TSInterfaceDeclaration", "TSTypeAliasDeclaration",
                     "TSImportEqualsDeclaration", "TSIndexSignature"})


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


def holds_await(statement):
    """The compiler's ContainsPossibleTopLevelAwait for a statement of the first pass."""
    if statement["type"] in {"ExportNamedDeclaration", "ExportDefaultDeclaration"}:
        statement = statement.get("declaration") or {"type": "TSExportAssignment"}
        if statement["type"] not in {"VariableDeclaration", "FunctionDeclaration", "ClassDeclaration"}:
            return False
    if statement.get("declare") or statement["type"] in {"ImportDeclaration", "ExportAllDeclaration", "TSExportAssignment"}:
        return False
    pending = [statement]
    if statement["type"] == "FunctionDeclaration":
        # Its own flags include the parameters, although a node around it would not see them.
        pending = []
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


# --- reparseTopLevelAwait ----------------------------------------------------------------------------------------

@dataclass
class Row:
    """A statement of the first pass: where its leading trivia starts, its end, and the flag."""
    start: int
    end: int
    awaits: bool


@dataclass
class Segment:
    """Consecutive statements of the result that come from one parse of the source."""
    start: int
    end: int
    first: int | None    # index of the first kept statement; None for statements parsed again
    last: int = 0
    parsed: object = None


def rows_of(statements, awaits):
    rows, start = [], 0
    for statement, flag in zip(statements, awaits):
        end = statement["range"][1]
        rows.append(Row(start, end, flag))
        start = end
    return rows


def assemble(rows, errors, parse_again):
    """The segments of the final file, or the first diagnostic that survives.

    ``parse_again(start, ended, boundary)`` parses statements in the await context from an offset.
    It calls ``ended(end)`` after each statement and stops when that returns true, or at the end of
    the file.  ``boundary()`` is the offset being waited for, if any.  It returns the parse and the
    end of its last statement.
    """
    def following(index, awaiting):
        return next((i for i in range(index, len(rows)) if rows[i].awaits is awaiting), -1)

    def keep(first, last):
        if first < last:
            segments.append(Segment(rows[first].start, rows[last - 1].end, first, last))

    # Every diagnostic kept by FirstPass lies at the token being read, so they are in source order.
    offsets = [error.offset for error in errors]

    def copied(first, last):
        low = bisect_left(offsets, rows[first].start)
        high = len(errors) if last is None else bisect_left(offsets, rows[last].start, low)
        if low < high:
            raise errors[low]

    segments = []
    position, start = 0, following(0, True)
    while start != -1:
        keep(position, start)
        copied(position, start)
        position = following(start, False)

        def ended(end):
            nonlocal position
            if position < 0:
                return False
            if end == rows[position].start:
                return True
            if end > rows[position].start:
                # The statement ate into the next one, which must be parsed again too.
                position = following(position + 1, False)
            return False

        def boundary():
            return rows[position].start if position >= 0 else None

        parsed, end = parse_again(rows[start].start, ended, boundary)
        segments.append(Segment(rows[start].start, end, None, parsed=parsed))
        start = following(position, True) if position >= 0 else -1
    if position >= 0 and rows:
        keep(position, len(rows))
        copied(position, None)
    return segments


def join(source, segments, kept_body, kept_tokens, kept_comments):
    """Body, tokens and comments of the segments, and the order of the comments when statements repeat.

    A statement of the first pass can follow its own reparse, because the compiler moves on by
    one statement only when a reparsed one ends beyond the next boundary.  The file then holds both.
    """
    body, tokens, comments, order = [], [], {}, []
    offsets = [token["offset"] for token in kept_tokens]
    reached = 0
    repeats = any(after.start < before.end for before, after in zip(segments, segments[1:]))
    for index, segment in enumerate(segments):
        if segment.first is None:
            statements, own_tokens, own_comments = segment.parsed
        else:
            statements, own_comments = kept_body[segment.first:segment.last], kept_comments
            own_tokens = kept_tokens[bisect_left(offsets, segment.start):bisect_left(offsets, segment.end)]
        body.extend(statements)
        tokens.extend(own_tokens)
        limit = segments[index + 1].start if index + 1 < len(segments) else len(source)
        limit = max(limit, segment.end)
        comments.update((start, text) for start, text in own_comments.items() if max(reached, segment.start) <= start < limit)
        reached = max(reached, segment.end)
        if repeats and own_tokens:
            order.extend(_owned_comments(source, own_comments, segment.start, own_tokens[0]["offset"], own_tokens[-1]["end"]))
    if repeats:
        # The end-of-file token owns the comments on the lines after the last statement.
        order.extend(_leading(source, comments, segments[-1].end, len(source)))
    return body, tokens, comments, order


def _gap(source, comments, start, end):
    """The comments between two tokens, each with whether a line break precedes it."""
    broken, position = start == 0, start
    for offset in sorted(offset for offset in comments if start <= offset < end):
        broken = broken or LINE_BREAK.search(source, position, offset) is not None
        yield offset, broken
        position = offset + len(comments[offset])


def _leading(source, comments, start, end):
    return [offset for offset, broken in _gap(source, comments, start, end) if broken]


def _owned_comments(source, comments, start, first, last):
    """A token owns the comments before it on earlier lines and those after it on its own line."""
    inside = sorted(offset for offset in comments if first <= offset < last)
    trailing = [offset for offset, broken in _gap(source, comments, last, len(source)) if not broken]
    return _leading(source, comments, start, first) + inside + trailing
