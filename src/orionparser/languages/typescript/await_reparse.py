"""The tree of a module that uses ``await`` at the top level, from the parts of its two readings.

TypeScript parses every file with ``await`` as an identifier first.  When the file turns out to be a module,
``reparseTopLevelAwait`` parses the statements holding that identifier again in the await context and keeps the others.
Both readings can end a statement at different places (``await /x/g`` is a division in the first one).  ``reader``
tells of which statements of which reading the file consists; here their trees, tokens and comments are put together.
"""
from bisect import bisect_left
from dataclasses import dataclass
import re

LINE_BREAK = re.compile(r"\r\n|[\r\n\u2028\u2029]")
_COMMENT_BREAK = re.compile(r"[\r\n]")
_TRIVIA = re.compile(r"(?:\s|/\*.*?\*/|//[^\r\n\u2028\u2029]*)*", re.S)
_COMMENT_START = re.compile(r"/[*/]")
_COMMENT = re.compile(r"/\*.*?\*/|//[^\r\n\u2028\u2029]*", re.S)


def first_token(source, start):
    """Where the first token from an offset on starts."""
    return _TRIVIA.match(source, start).end()


@dataclass
class Segment:
    """Consecutive statements of the file that come from one parse of a part of the source."""
    start: int
    end: int
    statements: list
    tokens: list
    comments: dict


def trivia_comments(source, start, end):
    """The comments that start between two offsets, where nothing else stands but blanks and the tokens that belong to no statement.

    The last one can go on behind the second offset, when one pass takes a part of it for a statement.
    """
    comments = {}
    while start < end and (opening := _COMMENT_START.search(source, start, end)):
        comment = _COMMENT.match(source, opening.start())
        if comment:
            comments[comment.start()] = comment[0]
        start = comment.end() if comment else opening.end()
    return comments


def skipped_tokens(source, spans):
    return [{"type": "SKIPPED", "value": source[start:end], "line": len(LINE_BREAK.findall(source, 0, start)) + 1, "offset": start, "end": end}
            for start, end in spans]


def join(source, segments, skipped):
    """Body, tokens and comments of the segments, and the order of the comments when statements repeat.

    A statement of the first pass can follow its own reparse, because the compiler moves on by
    one statement only when a reparsed one ends beyond the next boundary.  The file then holds both.
    ``skipped`` are the tokens of the first pass that belong to no statement: (start, end).
    """
    body, tokens, comments, order = [], [], {}, []
    reached = finished = 0
    # What one pass takes for a comment can hold a statement of the other.  Then comments are owned twice as well.
    repeats = any(after.start < before.end or first_token(source, before.end) > first_token(source, after.start)
                  for before, after in zip(segments, segments[1:]))
    for segment in segments:
        own_tokens, own_comments = segment.tokens, segment.comments
        # The tokens that the first pass has skipped before the segment.
        between = trivia_comments(source, reached, segment.start)
        behind_comments = max((start + len(text) for start, text in between.items()), default=0)
        tokens.extend(skipped_tokens(source, [
            span for span in skipped[bisect_left(skipped, (reached,)):bisect_left(skipped, (segment.start,))]
            if span[0] >= behind_comments or not any(start <= span[0] < start + len(text) for start, text in between.items())]))
        comments.update(between)
        body.extend(segment.statements)
        tokens.extend(own_tokens)
        comments.update((start, text) for start, text in own_comments.items() if start >= max(reached, segment.start))
        reached = max(reached, segment.end)
        if own_tokens:
            finished = segment.end
        if repeats and own_tokens:
            behind = trivia_comments(source, segment.end, first_token(source, segment.end))
            owned = _owned_comments(source, {**own_comments, **behind}, segment.start, own_tokens[0]["offset"], own_tokens[-1]["end"])
            for start in owned:
                comments.setdefault(start, own_comments.get(start) or behind[start])    # what one pass takes for a comment can be a part of a token in the other
            order.extend(owned)
    comments.update(trivia_comments(source, reached, len(source)))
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
