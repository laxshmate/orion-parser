"""The compiler's two passes over a module that uses ``await`` at the top level.

TypeScript parses every file with ``await`` as an identifier first.  When the file
turns out to be a module, ``reparseTopLevelAwait`` parses the statements holding that
identifier again in the await context and keeps the others, together with their
diagnostics.  Both readings can end a statement at different places (``await /x/g``
is a division in the first one), so the statements of the result follow from the
boundaries of both.

This module holds the parts of that algorithm that do not depend on the grammar:
``holds_await`` is the flag that selects the statements to parse again, and ``assemble`` is
the loop of ``reparseTopLevelAwait`` over the statement boundaries.  Both need a first pass
that is known exactly; see ``first_pass`` for what is reproduced of the compiler's recovery.
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from itertools import accumulate
import re

LINE_BREAK = re.compile(r"\r\n|[\r\n\u2028\u2029]")

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)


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

_REFUSED_AFTER = {"TS_ENUM": 1003, "PARAM_LT": 1139, "TYPE_PARAM_MODIFIER": 1003, "NS": 2819, "TS_MODULE": 2819,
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


def rows_of(statements, awaits, skipped=()):
    """``skipped`` holds the ends of the tokens that belong to no statement."""
    rows, start = [], 0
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
    # A token that belongs to no statement can follow the row.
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


def assemble(rows, errors, parse_again, fail):
    """The segments of the final file.  ``fail`` is called for the first diagnostic that survives, and raises.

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

    # The compiler takes the first diagnostic that starts at or after an offset, in the order of reporting.
    # A name before a missing semicolon is reported behind its position, hence the running maximum.
    reached = list(accumulate((error.offset for error in errors), max))

    def copied(first, last):
        low = bisect_left(reached, rows[first].start)
        if low == len(errors):
            return
        high = len(errors)
        if last is not None:
            high = max(low, bisect_left(reached, rows[last].start))
        if low < high:
            fail(errors[low])

    lexical = {error.token_start: error for error in reversed(errors) if hasattr(error, "token_start")}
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
        if position >= 0 and end == rows[position].start:
            # The compiler has scanned the first token of the statement that follows, with its lexical error.
            if rows[position].first in lexical:
                fail(lexical[rows[position].first])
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
        # The tokens that the first pass has skipped before the segment belong to no statement.
        tokens.extend(kept_tokens[bisect_left(offsets, reached):bisect_left(offsets, segment.start)])
        comments.update((start, text) for start, text in kept_comments.items() if reached <= start < segment.start)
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
