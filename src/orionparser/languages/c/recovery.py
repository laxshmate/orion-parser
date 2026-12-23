"""Tolerant parsing of a preprocessed C translation unit (docs/specs/c-property-graph-spec.md §13).

The grammar and its LALR tables are not touched.  ``TolerantParse`` lexes the whole unit once, parses it with
the ordinary grammar and, when that stops at an error, cuts out the smallest piece of the token list around
the error and parses again *from the start of the failing top-level declaration* (the parser's stacks and the
file scope are checkpointed at every external declaration, so nothing before it is read twice):

1. an identifier at a type position that no declaration explains is assumed to be a typedef name;
2. inside a function body the statement (then the enclosing block, then the whole body) becomes an empty
   statement ``;`` (the signature stays);
3. anything else, and the head of a function, is removed with its whole declaration;
4. unbalanced braces are cut at the next line that starts like a top-level declaration.

Every cut is reported as a :class:`RangeError`; the cut tokens keep their offsets, so everything that was not
cut keeps its position in the preprocessed text.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
import copy
from dataclasses import dataclass
import os
from pathlib import Path
import re
import time

from ply.yacc import YaccProduction, YaccSymbol

from orionparser.languages.c_family import CParseError
from .system_headers import header_tokens

MAX_RETRIES = 1000            # a retry resumes at the failing declaration, so it is cheap
TIME_FACTOR = 20
TIME_FLOOR = 30.0
FUNCTION_ATTEMPTS = 12        # statement-level cuts in one function before its whole body goes
STALLED = 3                   # recoveries without progress before the whole rest of the declaration goes

_DECL_START = frozenset({"TYPE", "STORAGE", "STATIC", "QUALIFIER", "FUNCTION_SPEC", "STRUCT", "UNION", "ENUM",
                         "_ALIGNAS", "_ATOMIC", "_STATIC_ASSERT", "GNU_TYPEOF"})
_CONTROL = frozenset({"IF", "WHILE", "FOR", "SWITCH"})
_STATEMENT_KEYWORDS = frozenset({"IF", "WHILE", "FOR", "SWITCH", "DO", "RETURN", "GOTO", "BREAK", "CONTINUE"})


@dataclass
class RangeError:
    """One piece of the unit that could not be parsed (offsets into the preprocessed text)."""
    start: int
    end: int
    message: str
    stage: str                    # "preprocess" | "lex" | "parse"
    granularity: str              # "statement" | "block" | "body" | "declaration" | "token"
    function: int | None = None   # offset of the first token of the function definition it lies in
    token: object | None = None   # the placeholder token that stands for it (statement, block, body)
    file: str | None = None       # preprocess errors: the location the preprocessor gave
    line: int | None = None
    col: int | None = None
    end_line: int | None = None
    assumed_type: bool = False
    closer: int | None = None     # a body closed by the analysis: where its closing brace stands


class _TrialDone(Exception):
    pass


_NEWLINES = re.compile(r"\r\n|[\r\n]")
_MARKER = re.compile(r'#[ \t]*(\d+)[ \t]+"((?:[^"\\\r\n]|\\.)*)"')
_MOUNT = re.compile(r"/mnt/([A-Za-z])/(.*)$", re.S)


class _Origins:
    """Which line of which original file each line of the preprocessed text came from (from its line markers),
    to tell whether a token starts in column 1 of the *original* source."""

    def __init__(self, source):
        from orionparser.core.encoding import read_file
        from .preprocess import unescape_marker_path
        self.read_file = read_file
        self.source = source
        self.starts = [0] + [m.end() for m in _NEWLINES.finditer(source)]
        self.where = []                       # per preprocessed line: (file name, line number) or None
        self.files = {}
        file, line = None, 0
        for number in range(len(self.starts)):
            end = self.starts[number + 1] if number + 1 < len(self.starts) else len(source)
            text = source[self.starts[number]:end]
            marker = _MARKER.match(text) if text.startswith("#") else None
            if marker:
                file, line = unescape_marker_path(marker[2]), int(marker[1])
                self.where.append(None)
                continue
            self.where.append((file, line) if file is not None else None)
            line += 1

    def original_line(self, number):
        place = self.where[number] if number < len(self.where) else None
        if place is None or place[0].startswith("<"):
            return None
        name = place[0]
        if name not in self.files:
            mount = _MOUNT.match(name)
            path = Path(f"{mount[1].upper()}:/{mount[2]}") if mount and os.name == "nt" else Path(name)
            try:
                self.files[name] = _NEWLINES.split(self.read_file(path, prefer_utf8=True))
            except (OSError, ValueError):
                self.files[name] = None
        lines = self.files[name]
        return lines[place[1] - 1] if lines is not None and 0 < place[1] <= len(lines) else None


class _Checkpoint:
    __slots__ = ("idx", "offset", "states", "symbols", "ndecl", "marks")


class TolerantParse:
    def __init__(self, state, source, collected=None, token_record=None, lex_errors=None):
        self.state = state
        self.grammar = state.grammar
        self.parser = state.parser
        self.source = source
        self.collected = collected
        self.token_record = token_record
        self.errors: list[RangeError] = list(lex_errors or [])
        self.assumed: dict[str, int] = {}
        self.extensions: list = []
        self.norm: list = []
        self.offsets: list = []
        self.cps: list[_Checkpoint] = []
        self.retries = 0
        self.coarse = False
        self.function_attempts: dict[int, int] = {}
        self.removed = 0            # tokens of the source cut out so far (see _progress)
        self.stalled = 0            # recoveries in a row that neither cut a token of the source nor assumed a type
        self.started = time.monotonic()
        self.deadline = None
        self.internal_error = None
        self.origins = None

    # -- lexing --------------------------------------------------------------------------------------
    def _lex_error(self, error, lexer):
        offset = error.offset
        message = error.message
        end = max(offset + 1, lexer.lexpos if lexer.lexpos > offset else 0)
        if message.startswith("unexpected character"):
            end = offset + 1                  # the one character (the lexer may have read on past blanks)
        if message.startswith("unterminated block comment"):
            lexer.lexpos = len(self.source)
            end = len(self.source)
        elif lexer.lexpos <= offset:
            lexer.lexpos = offset + 1
        self.errors.append(RangeError(offset, min(end, len(self.source)), message, "lex", "token"))

    def lex(self):
        lexer = self.state.lexer
        grammar = self.grammar
        collected, record = self.collected, self.token_record

        def raw():
            while True:
                try:
                    token = lexer.token()
                except CParseError as error:
                    self._lex_error(error, lexer)
                    continue
                if token is None:
                    return
                if collected is not None:
                    collected.append(record(token))
                yield token

        source = raw()
        norm = self.norm
        grammar.lex_notes = []
        while True:
            try:
                for token in header_tokens(source, grammar, self.extensions):
                    norm.append(token)
                break
            except CParseError as error:
                self._lex_error(error, lexer)
        for offset, message in grammar.lex_notes:      # an attribute that was not closed / had no parentheses
            word = re.match(r"\w+", self.source[offset:offset + 64])        # the whole word (`__attribute__`)
            self.errors.append(RangeError(offset, offset + (len(word[0]) if word else 1), message, "lex", "token"))
        self._reindex()

    def _reindex(self):
        self.offsets = [t.lexpos for t in self.norm]

    # -- token helpers --------------------------------------------------------------------------------
    @staticmethod
    def _end(token):
        return token.lexpos + len(getattr(token, "spelling", None) or token.value)

    def _col1(self, i):
        """The token is the first of its line and the line of the original source starts in column 1."""
        pos = self.norm[i].lexpos
        if self.origins is None:
            self.origins = _Origins(self.source)
        number = bisect_right(self.origins.starts, pos) - 1
        if self.source[self.origins.starts[number]:pos].strip():
            return False
        origin = self.origins.original_line(number)
        if origin is None:
            return pos == self.origins.starts[number]
        return bool(origin) and not origin[0].isspace()

    def _first_on_line(self, i):
        pos = self.norm[i].lexpos
        start = max(self.source.rfind("\n", 0, pos), self.source.rfind("\r", 0, pos)) + 1
        return not self.source[start:pos].strip()

    def _types_at(self, i):
        norm = self.norm
        return norm[i].type if 0 <= i < len(norm) else None

    def _file_at(self, i):
        """The original file the token at ``i`` was written in (None: unknown)."""
        if self.origins is None:
            self.origins = _Origins(self.source)
        number = bisect_right(self.origins.starts, self.norm[i].lexpos) - 1
        place = self.origins.where[number] if number < len(self.origins.where) else None
        return place[0] if place is not None else None

    def _starts_declaration(self, i, file=None):
        """A line-initial token that starts a top-level declaration (the resynchronisation points); with ``file``,
        only one written in that file (an #include inside a function body is not a place to start again)."""
        norm = self.norm
        if not self._col1(i) or (file is not None and self._file_at(i) != file):
            return False
        token = norm[i]
        kind = token.type
        if kind in _DECL_START:
            return True
        if kind != "NAME":
            return False
        scope = self.grammar.file_scope
        if scope.get(token.value) or token.value in self.assumed:
            return True
        j = i + 1
        while self._types_at(j) in ("*", "QUALIFIER"):
            j += 1
        return self._types_at(j) == "NAME" and self._types_at(j + 1) in ("(", ";", "=", "[", ",")

    # -- checkpoints ----------------------------------------------------------------------------------
    def _hook(self, token):
        idx = token.idx
        if self.cps and self.cps[-1].idx >= idx:
            return
        parser = self.parser
        cp = _Checkpoint()
        cp.idx = idx
        cp.offset = token.lexpos
        cp.states = list(parser.statestack)
        cp.symbols = list(parser.symstack)
        cp.ndecl = self._ndecl(cp.symbols)
        cp.marks = tuple(j.mark() for j in self.grammar.journals())
        self.cps.append(cp)

    @staticmethod
    def _ndecl(symbols):
        for symbol in symbols:
            if symbol.type == "translation_unit":
                return len(symbol.value["declarations"])
        return 0

    def _initial_checkpoint(self):
        cp = _Checkpoint()
        cp.idx = 0
        cp.offset = 0
        cp.states = [0]
        symbol = YaccSymbol()
        symbol.type = "$end"
        cp.symbols = [symbol]
        cp.ndecl = 0
        cp.marks = tuple(j.mark() for j in self.grammar.journals())
        return cp

    def _restore(self, cp):
        for journal, mark in zip(self.grammar.journals(), cp.marks):
            journal.rollback(mark)
        for symbol in cp.symbols:
            if symbol.type == "translation_unit":
                del symbol.value["declarations"][cp.ndecl:]

    # -- one parse run --------------------------------------------------------------------------------
    def _feed(self, start, stop):
        norm = self.norm
        i = start
        while i < len(norm):
            if stop is not None and i > stop:
                raise _TrialDone
            token = copy.copy(norm[i])
            token.idx = i
            yield token
            i += 1
        if stop is not None:
            raise _TrialDone

    def _run(self, cp, stop=None):
        grammar = self.grammar
        parser = self.parser
        self._restore(cp)
        statestack = list(cp.states)
        symstack = list(cp.symbols)
        parser.statestack = statestack
        parser.symstack = symstack
        grammar.labels = {}
        tokens = grammar.tokens_for_parse(self._feed(cp.idx, stop), parser, resume=True)
        try:
            tree = self._lr(statestack, symstack, lambda: next(tokens, None))
        except _TrialDone:
            return None
        if grammar.parameter_arrays:
            raise grammar.error(min(grammar.parameter_arrays.values()),
                                "array qualifiers and static require an outermost parameter array")
        if grammar.identifier_lists:
            raise grammar.error(min(grammar.identifier_lists.values()),
                                "a parameter list without types is only allowed in a function definition")
        return tree

    def _lr(self, statestack, symstack, get_token):
        """PLY's parse loop (parseopt_notrack) over given stacks; ``p_error`` raises, so no recovery states."""
        parser = self.parser
        actions, goto, prod, defaulted = parser.action, parser.goto, parser.productions, parser.defaulted_states
        pslice = YaccProduction(None)
        pslice.lexer = self.state.lexer
        pslice.parser = parser
        pslice.stack = symstack
        lookahead = None
        state = statestack[-1]
        while True:
            if state not in defaulted:
                if not lookahead:
                    lookahead = get_token()
                    if not lookahead:
                        lookahead = YaccSymbol()
                        lookahead.type = "$end"
                t = actions[state].get(lookahead.type)
            else:
                t = defaulted[state]
            if t is not None:
                if t > 0:
                    statestack.append(t)
                    state = t
                    symstack.append(lookahead)
                    lookahead = None
                    continue
                if t < 0:
                    production = prod[-t]
                    name = production.name
                    length = production.len
                    symbol = YaccSymbol()
                    symbol.type = name
                    symbol.value = None
                    if length:
                        targ = symstack[-length - 1:]
                        targ[0] = symbol
                        pslice.slice = targ
                        del symstack[-length:]
                        parser.state = state
                        production.callable(pslice)
                        del statestack[-length:]
                    else:
                        pslice.slice = [symbol]
                        parser.state = state
                        production.callable(pslice)
                    symstack.append(symbol)
                    state = goto[statestack[-1]][name]
                    statestack.append(state)
                    continue
                return getattr(symstack[-1], "value", None)
            token = lookahead if lookahead.type != "$end" else None
            self.grammar.p_error(token)
            raise CParseError(self.source, len(self.source), "parse error")

    # -- driver ---------------------------------------------------------------------------------------
    def run(self):
        grammar = self.grammar
        grammar.tolerant = True
        grammar.checkpoint_hook = self._hook
        grammar.reset_scopes()
        grammar.assumed_types = self.assumed
        self.lex()
        cp = self._initial_checkpoint()
        self.cps = [cp]
        failed_at = None
        while True:
            if not self.norm:
                tree = {"type": "TranslationUnit", "declarations": []}
                break
            try:
                tree = self._run(cp)
                break
            except CParseError as error:
                if failed_at is None:
                    failed_at = time.monotonic() - self.started
                    self.deadline = self.started + max(TIME_FLOOR, TIME_FACTOR * failed_at)
                cp = self._progress(error, cp)
        if self.extensions:
            tree["systemHeaderExtensions"] = self.extensions
        grammar.checkpoint_hook = None
        self._finish(tree)
        return tree

    # -- recovery -------------------------------------------------------------------------------------
    def _progress(self, error, current):
        """One recovery step, with the proof that the loop of :meth:`run` ends: a step cuts out at least one token
        of the source or assumes one more type name, both of which run out; a step that does neither (a cut of
        placeholders only, a body closed) may happen ``STALLED`` times in a row, then the declaration goes as a
        whole, which makes the token list shorter."""
        before = self.removed, len(self.assumed)
        cp = self._recover(error, current)
        self.stalled = 0 if (self.removed, len(self.assumed)) != before else self.stalled + 1
        if self.stalled > STALLED and cp.idx < len(self.norm):
            self._cut(cp.idx, max(self._extent(cp.idx)[0], cp.idx + 1), "declaration", error.message)
        return cp

    def _written(self, a, b):
        """The number of tokens of the source (no placeholder, no closing brace of the analysis) in norm[a:b]."""
        return sum(not getattr(token, "placeholder", False) for token in self.norm[a:b])

    def _recover(self, error, current):
        norm = self.norm
        n = len(norm)
        self.retries += 1
        if not self.coarse and (self.retries > MAX_RETRIES or time.monotonic() > self.deadline):
            self.coarse = True
        offset = min(error.offset, len(self.source))
        e = bisect_left(self.offsets, offset)
        if e > n:
            e = n
        starts = [cp.idx for cp in self.cps]
        cp = self.cps[max(0, bisect_right(starts, e) - 1)]
        del self.cps[self.cps.index(cp) + 1:]
        s = cp.idx
        while True:
            end, body, balanced = self._extent(s, error_at=e)
            if end > e or end >= n or not balanced or self._stray:
                break          # (braces still open, or a stray `}`: the parser is inside this declaration)
            s = end
        if s >= n:
            s = cp.idx
            end, body, balanced = self._extent(s, error_at=e)
        message = error.message
        if self._stray and e < n and norm[e].type == "}" and e > s:
            # a `}` that closes nothing inside a declaration (`typedef } signed char t;`): only it is dropped
            self._cut(e, e + 1, "token", message)
            return cp
        if not self.coarse and self._assume_type(cp, s, end, e, offset):
            return cp
        junk = s == e or (e < n and s > e)
        if junk:
            # the error is at the first token of a declaration: skip to the next line that starts one
            # (no such line: what is left is all junk, and cut whole; otherwise each of its statements would be read
            # as an implicit-int declaration of its own, which redeclares the variables written before)
            file = self._file_at(min(e, n - 1))
            stop = next((j for j in range(e + 1, n) if self._starts_declaration(j, file) or (
                norm[j - 1].type in (";", "}") and norm[j].type in _DECL_START)), n)
            self._cut(s, stop, "declaration", message)
            return cp
        if body is not None:
            ob, cb = body
            if not balanced:
                # an unclosed body: keep the signature, close the body where the unit resumes
                self._cut_body(s, ob, end, message, close=True)
                return cp
            if ob < e <= cb:
                if self.coarse:
                    self._cut_body(s, ob, cb, message, close=False)     # over the limit: the whole body at once
                else:
                    self._fix_function(s, ob, cb, e, message)
                return cp
        self._cut(s, end, "declaration", message)
        return cp

    def _extent(self, s, error_at=None):
        """-> (end index, (open, close) of a function body or None, balanced).  ``end`` is exclusive.

        Braces inside parentheses or brackets are a compound literal or a statement expression, not a body
        (`int a[sizeof((int[4]){ 1 })];`) — where the parentheses close after them: a head whose `)` is missing
        (`int f(int (*a)(int) { … }`) keeps its body."""
        norm = self.norm
        n = len(norm)
        depth = 0
        seen_eq = False
        opener = None
        groups = 0                  # open parentheses and brackets outside any brace
        self._stray = False
        i = s
        while i < n:
            kind = norm[i].type
            if kind == "{":
                if depth == 0:
                    previous = norm[i - 1].type if i > s else None
                    is_body = not seen_eq and previous in (")", ";") and not (groups and self._closes_group(i))
                    opener = i if is_body else None
                depth += 1
            elif kind == "}":
                if depth == 0:
                    self._stray = i > s       # a `}` that closes nothing: the declaration before it is unfinished
                    return (i + 1 if i == s else i), None, True
                depth -= 1
                if depth == 0 and opener is not None:
                    return i + 1, (opener, i), True
            elif kind == ";" and depth == 0:
                return i + 1, None, True
            elif kind == "=" and depth == 0:
                seen_eq = True
            elif depth == 0 and kind in ("(", "["):
                groups += 1
            elif depth == 0 and kind in (")", "]"):
                groups = max(0, groups - 1)
            i += 1
        # braces never closed: cut where a new top-level declaration starts
        first = (opener if opener is not None else s) + 1
        file = self._file_at(s)
        stop = next((j for j in range(first, n) if self._starts_declaration(j, file)), n)
        return stop, ((opener, stop) if opener is not None else None), False

    def _closes_group(self, i):
        """The `{` at ``i`` stands in open parentheses or brackets, and one of them closes after its `}` before
        the declaration ends (a `;` or another `{` … `}` does)."""
        norm = self.norm
        close = self._match(i, len(norm))
        depth = 0
        for j in range(close + 1 if close is not None else len(norm), len(norm)):
            kind = norm[j].type
            if kind in ("(", "["):
                depth += 1
            elif kind in (")", "]"):
                if depth == 0:
                    return True
                depth -= 1
            elif kind == ";" or kind in _DECL_START and depth == 0:
                return False
        return False

    # -- cuts -----------------------------------------------------------------------------------------
    def _span(self, a, b):
        tokens = self.norm[a:b]
        return tokens[0].lexpos, self._end(tokens[-1])

    def _drop_inside(self, start, end):
        self.errors = [e for e in self.errors if not (start <= e.start and e.end <= end and e is not None
                                                     and (e.token is not None or e.stage == "lex"))]

    def _placeholder(self, at, position):
        token = copy.copy(self.norm[at])
        token.type = ";"
        token.value = ";"
        token.lexpos = position
        token.placeholder = True
        token.__dict__.pop("spelling", None)
        return token

    def _function_of(self, s):
        return self.norm[s].lexpos

    def _cut(self, a, b, granularity, message, function=None):
        """Replace norm[a:b]: a statement / block by ``;``, a declaration or body by nothing."""
        if a >= b:
            b = a + 1
        start, end = self._span(a, b)
        self._drop_inside(start, end)
        self.removed += self._written(a, b)
        token = None
        if granularity in ("statement", "block"):
            token = self._placeholder(a, start)
            self.norm[a:b] = [token]
        else:
            del self.norm[a:b]
        self.errors.append(RangeError(start, end, message, "parse", granularity, function, token))
        self._reindex()

    def _cut_body(self, s, ob, end, message, close):
        """The body of the function starting at ``s`` becomes ``{}`` (a placeholder keeps it in the cfg)."""
        norm = self.norm
        function = norm[s].lexpos
        if end - ob - 1 <= 0 and not close:
            self._cut(s, end + 1, "declaration", message)
            return
        interior = (ob + 1, end if close else end)
        if close:
            start = norm[ob].lexpos + 1 if end - 1 <= ob else norm[ob + 1].lexpos
            stop = self._end(norm[end - 1]) if end - 1 > ob else start
            self._drop_inside(start, stop)
            token = self._placeholder(ob, start)
            closer = copy.copy(norm[end - 1])
            closer.type = "}"
            closer.value = "}"
            closer.lexpos = max(stop - 1, start)
            closer.__dict__.pop("spelling", None)
            closer.placeholder = True
            self.removed += self._written(ob + 1, end)
            norm[ob + 1:end] = [token, closer]
            if self.collected is not None:        # the closing brace is a token of the unit like any other
                self.collected.append(self.token_record(closer))
            self.errors.append(RangeError(start, max(stop, start + 1), message, "parse", "body", function, token,
                                          closer=closer.lexpos))
            self._reindex()
            return
        a, b = interior
        start, stop = self._span(a, b)
        self._drop_inside(start, stop)
        token = self._placeholder(a, start)
        self.removed += self._written(a, b)
        norm[a:b] = [token]
        self.errors.append(RangeError(start, stop, message, "parse", "body", function, token))
        self._reindex()

    # -- inside one function --------------------------------------------------------------------------
    def _match(self, i, limit):
        norm = self.norm
        depth = 0
        for j in range(i, limit):
            kind = norm[j].type
            if kind == "{":
                depth += 1
            elif kind == "}":
                depth -= 1
                if depth == 0:
                    return j
        return None

    def _block_brace(self, i, control_close):
        previous = self.norm[i - 1].type
        if previous == ")":
            return control_close
        return previous in ("ELSE", "DO", ";", "{", "}", ":")

    def _stmt_end(self, a, limit):
        norm = self.norm
        first = norm[a].type
        i = a
        parens = []
        control_close = False
        ifs = 0                     # `if`s of this statement that have no `else` yet
        while i < limit:
            kind = norm[i].type
            if kind == "IF" and not parens:
                ifs += 1
            elif kind == "ELSE" and not parens:
                ifs -= 1
            if kind == "(":
                parens.append(i > 0 and norm[i - 1].type in _CONTROL)
            elif kind == ")":
                control_close = parens.pop() if parens else False
            elif kind == "{":
                close = self._match(i, limit)
                if close is None:
                    return limit
                if parens and parens[-1] and norm[i - 1].type not in ("=", ",", "(", "?", ":") and len(parens) == 1:
                    parens.pop()               # `if (x > 1 {`: the missing `)` is taken to be here
                    control_close = True
                if not parens and self._block_brace(i, control_close):
                    i = close + 1
                    following = norm[i].type if i < limit else None
                    if (following == "ELSE" and ifs > 0) or first == "DO":
                        continue
                    return i
                i = close
            elif kind == ";" and not parens:
                i += 1
                if i < limit and norm[i].type == "ELSE" and ifs > 0:
                    continue
                return i
            i += 1
        return limit

    def _chain(self, ob, cb, e):
        """(innermost statement (a, b) or None, [(open, close) of the enclosing blocks, outermost first])."""
        norm = self.norm
        levels = [(ob, cb)]
        lo, hi = ob + 1, cb
        while True:
            a = lo
            statement = None
            last = None
            while a < hi:
                b = max(min(self._stmt_end(a, hi), hi), a + 1)
                if a <= e < b:
                    statement = (a, b)
                    break
                if a > e:
                    break
                last = (a, b)
                a = b
            if statement is None and last is not None and e >= hi and norm[last[1] - 1].type not in (";", "}"):
                statement = last           # the last statement of the block has no terminator: `return x }`
            if statement is None:
                return None, levels
            # a block inside the statement that holds e: descend; else the body statement of an if / for / while /
            # switch / do / label that holds e is the smallest statement (and is searched for blocks in turn)
            while True:
                a, b = statement
                parens = []
                control_close = False
                descended = False
                i = a
                while i < b:
                    kind = norm[i].type
                    if kind == "(":
                        parens.append(i > 0 and norm[i - 1].type in _CONTROL)
                    elif kind == ")":
                        control_close = parens.pop() if parens else False
                    elif kind == "{":
                        close = self._match(i, b)
                        if close is None:
                            break
                        if parens and parens[-1] and norm[i - 1].type not in ("=", ",", "(", "?", ":") \
                                and len(parens) == 1:
                            parens.pop()
                            control_close = True
                        if not parens and self._block_brace(i, control_close):
                            if i < e <= close:
                                levels.append((i, close))
                                lo, hi = i + 1, close
                                descended = True
                                break
                            i = close
                        else:
                            i = close
                    i += 1
                if descended:
                    break
                inner = self._inner_statement(a, b, e)
                if inner is None:
                    return statement, levels
                statement = inner

    def _inner_statement(self, a, b, e):
        """The body statement (not a block) of the control statement ``[a, b)`` that holds ``e``, or None: ``if`` /
        ``else`` / ``while`` / ``for`` / ``switch`` bodies, the body of ``do``, of a label and of ``case``."""
        norm = self.norm
        kind = norm[a].type
        parts = []
        if kind in _CONTROL and a + 1 < b and norm[a + 1].type == "(":
            depth = 0
            close = None
            for j in range(a + 1, b):
                depth += 1 if norm[j].type == "(" else -1 if norm[j].type == ")" else 0
                if depth == 0:
                    close = j
                    break
            if close is None or close + 1 >= b:
                return None
            end = max(min(self._stmt_end(close + 1, b), b), close + 2)
            parts.append((close + 1, end))
            if kind == "IF" and end < b and norm[end].type == "ELSE" and end + 1 < b:
                parts.append((end + 1, b))
        elif kind == "DO" and a + 1 < b:
            parts.append((a + 1, max(min(self._stmt_end(a + 1, b), b), a + 2)))
        elif kind == "ELSE" and a + 1 < b:
            parts.append((a + 1, b))
        elif (kind == "LABEL_NAME" or kind == "DEFAULT") and a + 2 < b and norm[a + 1].type == ":":
            parts.append((a + 2, b))
        elif kind == "CASE":
            ternary = 0
            for j in range(a + 1, b):
                t = norm[j].type
                if t == "?":
                    ternary += 1
                elif t == ":":
                    if ternary == 0:
                        if j + 1 < b:
                            parts.append((j + 1, b))
                        break
                    ternary -= 1
        for x, y in parts:
            if x <= e < y and norm[x].type != "{":
                return (x, y)
        return None

    def _fix_function(self, s, ob, cb, e, message):
        norm = self.norm
        function = norm[s].lexpos
        count = self.function_attempts[function] = self.function_attempts.get(function, 0) + 1
        if count > FUNCTION_ATTEMPTS:
            self._cut_body(s, ob, cb, message, close=False)
            return
        statement, levels = self._chain(ob, cb, e)
        candidates = []
        if statement is not None and norm[statement[0]].type == "DO":
            a, b = statement
            body_end = max(min(self._stmt_end(a + 1, b), b), a + 2) if a + 1 < b else b
            if e >= body_end and body_end < b and norm[body_end].type == "WHILE":
                # the error is in the `while (…);` that ends a do statement: the tail and the `do` go, the body stays
                self._cut(body_end, b, "statement", message, function)
                self._cut(a, a + 1, "statement", message, function)
                return
        if statement is not None:
            a, b = statement
            header = self._header_end(a, b, e)
            if header is not None:
                candidates.append((a, header, "statement"))
            stray = self._stray_prefix(a, e)
            if stray is not None:
                candidates.append((a, stray, "statement"))
            if e > a and self._first_on_line(e) and norm[e - 1].type not in (";", "{", "}") \
                    and not self._body_starts_at(a, e):
                b = e
            candidates.append((a, b, "statement"))
        for open_, close in reversed(levels[1:]):
            candidates.append((open_, close + 1, "block"))
        for a, b, granularity in candidates:
            if b - a == 1 and getattr(norm[a], "placeholder", False):
                continue
            self._cut(a, b, granularity, message, function)
            return
        self._cut_body(s, ob, cb, message, close=False)

    def _body_starts_at(self, a, e):
        """The token at ``e`` is the body of the statement that starts at ``a`` (after ``if (…)`` / ``while (…)`` /
        ``for (…)`` / ``switch (…)``, ``else``, ``do`` or a label): not the start of a statement after a missing ``;``."""
        norm = self.norm
        before = norm[e - 1].type
        if before in ("ELSE", "DO", ":"):
            return True
        if before == ")" and norm[a].type in _CONTROL and a + 1 < e and norm[a + 1].type == "(":
            depth = 0
            for j in range(a + 1, e):
                depth += 1 if norm[j].type == "(" else -1 if norm[j].type == ")" else 0
                if depth == 0:
                    return j == e - 1
        return False

    def _stray_prefix(self, a, e):
        """The index up to which the statement that starts at ``a`` is junk in front of a statement of its own at
        ``e``: a stray ``else`` (just the keyword), a control keyword that is followed by anything but ``(``, or the
        unfinished tokens (no brackets among them) before a statement keyword (``int if (…) …``, ``x = while (…) …``).
        None if the error is not of that kind."""
        norm = self.norm
        if e == a:
            if norm[a].type == "ELSE":
                return a + 1
            if norm[a].type in ("CASE", "DEFAULT"):          # a label outside a switch: the label alone goes
                ternary = 0
                for j in range(a + 1, len(norm)):
                    kind = norm[j].type
                    if kind == "?":
                        ternary += 1
                    elif kind == ":":
                        if ternary == 0:
                            return j + 1
                        ternary -= 1
                    elif kind in (";", "{", "}"):
                        break
            return None
        if e == a + 1 and norm[a].type in _CONTROL | {"DO"} and norm[e].type != "(" and norm[a].type != "DO":
            return e
        if norm[e].type in _STATEMENT_KEYWORDS and not any(
                t.type in ("(", ")", "{", "}", "[", "]", ";") for t in norm[a:e]):
            return e
        return None

    def _header_end(self, a, b, e):
        """``if (…) …`` / ``while`` / ``for`` / ``switch`` with the error inside the parentheses: the index just
        after the ``)``, if a body follows (the header alone is cut, the body stays as a plain statement)."""
        norm = self.norm
        if norm[a].type not in _CONTROL or a + 1 >= b or norm[a + 1].type != "(":
            return None
        depth = 0
        for j in range(a + 1, b):
            kind = norm[j].type
            if kind == "(":
                depth += 1
            elif kind == ")":
                depth -= 1
                if depth == 0:
                    if e <= j and j + 1 < b and (norm[j + 1].type != "{" or self._match(j + 1, b) is not None):
                        return j + 1
                    return None
            elif kind in ("{", "}", ";") and depth == 1 and norm[a].type != "FOR":
                return None
        return None

    # -- unknown type names ---------------------------------------------------------------------------
    def _assume_type(self, cp, s, end, e, offset):
        norm = self.norm
        n = len(norm)
        names = []
        for j in range(min(e, n - 1), max(s, e - 8) - 1, -1):
            token = norm[j]
            if token.type != "NAME" or token.value in self.assumed or any(token.value == x[0] for x in names):
                continue
            if token.value in self.grammar.file_scope and self.grammar.file_scope[token.value] is not None:
                continue
            before = norm[j - 1] if j > s else None
            if before is not None and (before.type in ("TYPE", "STRUCT", "UNION", "ENUM", ".", "ARROW", "GOTO")
                                       or (before.type == "NAME" and self.grammar.file_scope.get(before.value))):
                continue              # a declarator or a member name, not a type
            names.append((token.value, token.lexpos))
            if len(names) == 4:
                break
        for name, where in names:
            self.assumed[name] = where
            start_cps = len(self.cps)
            try:
                stop = max(end, e + 1)
                self._run(cp, stop=stop if stop < len(self.norm) else None)
                accepted = True
            except CParseError as error:
                accepted = error.offset > offset
            except _TrialDone:
                accepted = True
            del self.cps[start_cps:]
            if accepted:
                return True
            del self.assumed[name]
        return False

    # -- result ---------------------------------------------------------------------------------------
    def _drop_implicit_redeclarations(self, tree):
        """After an early end of a function, what is left of its body reads as implicit-int declarations
        (``b = g;``); one that declares a name already declared in the file is a statement, not a declaration."""
        grammar = self.grammar
        positions = grammar.positions
        declared = set()
        kept = []
        for declaration in tree["declarations"]:
            kind = declaration["type"]
            if kind == "Declaration":
                names = [grammar.declarator_name(item["declarator"]) for item in declaration["declarators"]]
                names = [name for name in names if name]
                span = positions.get(id(declaration))
                if not declaration["specifiers"] and names and span is not None \
                        and any(name in declared for name in names):
                    self.errors.append(RangeError(span[0], span[1], "statement outside a function", "parse",
                                                  "declaration"))
                    continue
                declared.update(names)
            elif kind == "FunctionDefinition":
                name = grammar.declarator_name(declaration["declarator"])
                if name:
                    declared.add(name)
            kept.append(declaration)
        tree["declarations"][:] = kept

    def _finish(self, tree):
        """Mark the placeholder statements of the tree and number the errors."""
        grammar = self.grammar
        positions = grammar.positions
        if self.errors:
            self._drop_implicit_redeclarations(tree)
        marked = {}
        for error in self.errors:
            if error.token is not None:
                marked[error.token.lexpos] = error
        # token-level lexical errors lying inside a cut are part of it
        # a name taken for a type is a note too: at its first use (assumed_type), unless a cut covers that use
        cuts = [o for o in self.errors if o.token is not None or o.granularity in ("declaration", "body")]
        for name, where in self.assumed.items():
            if not any(o.start <= where < o.end for o in cuts):
                self.errors.append(RangeError(where, where + len(name), f"assumed type name '{name}'", "parse",
                                              "token", assumed_type=True))
        self.errors = [e for e in self.errors if not (e.stage == "lex" and any(
            o.token is not None and o.start <= e.start and e.end <= o.end for o in self.errors))]
        self.errors.sort(key=lambda e: (e.start, e.end))
        for index, error in enumerate(self.errors):
            error.index = index
        starts = {}
        for declaration in tree["declarations"]:
            span = positions.get(id(declaration))
            if span is not None and declaration["type"] == "FunctionDefinition":
                starts[span[0]] = declaration
        for node in list(grammar.alive):
            if not isinstance(node, dict) or node.get("type") != "ExpressionStatement" \
                    or node.get("expression") is not None:
                continue
            span = positions.get(id(node))
            error = marked.get(span[0]) if span else None
            if error is None or getattr(error, "index", None) is None:
                continue
            node["error"] = error.index
            positions[id(node)] = (error.start, max(error.end, error.start + 1))
        for error in self.errors:
            if error.function is not None:
                function = starts.get(error.function)
                if function is not None:
                    function.setdefault("errors", []).append(error.index)
        self.assumed_types = [{"name": name, "offset": offset} for name, offset in self.assumed.items()]
