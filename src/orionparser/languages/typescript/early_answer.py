"""Ending the first pass as soon as what it has read decides about the file.

The compiler reads a file to its end before it parses the statements with ``await`` again, and only then its first diagnostic
is known.  Most often a few statements around that diagnostic settle it, so ``EarlyAnswer`` parses the awaiting statements
again while the first pass is still running (``Assembly``).  It gives no answer that the whole file would not give:
a diagnostic counts only when the statements around it are known, and whether the file is a module.
"""
from . import await_reparse
from .first_pass import BETWEEN


class Decided(Exception):
    """The error that is the answer for the file, whatever follows."""


class StrictModule(Exception):
    """The file is a module, whose strict diagnostics have their own numbers: the first pass is repeated with these."""


class EarlyAnswer:
    """Follows a first pass.  ``pipeline`` parses the statements again with a grammar of its own."""

    def __init__(self, pipeline, source, breaks, first, tokens, strict):
        self.pipeline, self.source, self.breaks, self.first, self.tokens = pipeline, source, breaks, first, tokens
        self.rows = []
        self.strict = strict     # whether the first pass reads the file as a module
        self.held = None         # the error that is the answer if the file is a module with a statement to parse again
        self.awaits = False      # whether there is one
        self.doubt = None        # the first error in a statement that has not ended, and the start of that statement
        self.examined = -1       # the start of the last statement of which such an error was examined
        self.deadline = pipeline.NEVER    # where that is done, if the statement has not ended there
        self.parentheses, self.token_count = await_reparse.Parentheses(), 0
        self.checked = 0         # statements examined for what makes the file a module
        self.module = pipeline.syntax_options.forces_module(pipeline.path, pipeline.declaration_file)
        # Behind the last mark nothing can make the file a module any more.
        self.last_mark = pipeline.last_module_mark(source)
        self.never_module = not self.module and self.last_mark < 0
        self.assembly = await_reparse.Assembly(self.rows, first.errors, self.parse_again, self.fail, complete=False)

    def parse_again(self, *region):
        new = self.tokens[self.token_count:]
        self.parentheses.update(token["offset"] for token in new if token["type"] in {"LPAREN", "ARROW_PARAMS"})
        if new:
            self.parentheses.end = max(self.parentheses.end, new[-1]["end"])
        self.token_count = len(self.tokens)
        self.pipeline.first_parentheses = self.parentheses
        return self.pipeline._parse_again(self.source, self.breaks, *region)

    def fail(self, error):
        self.pipeline._fail(self.source, self.breaks, self.rows, error)

    def usable(self):
        if self.strict or self.never_module or not self.first.grammar.has_strict_diagnostics:
            return True
        if self.module:
            raise StrictModule
        return False

    def update(self):
        """The rows of the statements that have been completed."""
        statements = self.first.statements
        new = statements[len(self.rows):]
        if new:
            awaits = [not self.pipeline.declaration_file and await_reparse.holds_await(statement) for statement in new]
            self.rows.extend(await_reparse.rows_of(new, awaits, self.first.skipped, self.rows))
            self.awaits = self.awaits or any(flag and await_reparse.seen_from_outside(statement) for statement, flag in zip(new, awaits))
        if not self.module and not self.never_module:
            self.module = self.pipeline.is_module_so_far(self.first, statements[self.checked:], self.source)
            self.checked = len(statements)
            self.never_module = not self.module and self.rows[-1].end > self.last_mark if self.rows else False

    def appended(self):
        """A statement of the first pass has ended."""
        errors = self.first.errors
        self.doubt, self.deadline = None, self.pipeline.NEVER
        if not errors:
            return
        done = self.assembly.at
        if self.held is None and not self.never_module and done is not None and self.first.statements[-1]["range"][1] - done < done // 4:
            return    # parse more at once
        self.update()
        if not self.usable():
            return
        with self.pipeline.nested():
            if self.never_module:
                if self.rows[-1].start > errors[0].offset:
                    self.decide(lambda: self.fail(errors[0]))
                return
            if self.held is None:
                self.decide(self.assembly.advance)
            if self.held is not None and self.module and self.awaits:
                raise Decided(self.held)

    def decide(self, step):
        try:
            step()
        except await_reparse.SourceSyntaxError as error:
            errors = self.first.errors
            if self.module and self.awaits or self.never_module or errors and getattr(error, "found", None) is errors[0]:
                raise Decided(error) from None
            self.held = error
            if not self.awaits and errors and "await" not in self.source[self.rows[-1].end:]:
                try:
                    self.fail(errors[0])    # nothing is parsed again
                except await_reparse.SourceSyntaxError as first:
                    raise Decided(first) from None

    def reported(self, error, certain, start):
        """The first pass reports an error in the statement from ``start`` on, which has not ended yet."""
        if self.doubt is not None or certain == BETWEEN or self.held is not None:
            return
        if any(earlier.offset >= start for earlier in self.first.errors[-3:]):
            return
        around = self.first.grammar.lists_now()
        if around[-1:] not in (["block"], ["class"]) or error.code in {1068, 1130, 1472}:
            return
        # Most statements end soon, and their errors are then settled with them.
        self.doubt, self.deadline = (error, start), error.offset + max(400, error.offset // 4)

    def overdue(self, reached):
        """The statement with an error goes on for long, at least up to an offset.  Do the statements up to there decide?"""
        error, start = self.doubt
        self.deadline = reached + max(400, reached - start)
        self.update()
        if not self.usable() or self.never_module:
            return
        errors, assembly = self.first.errors, self.assembly
        with self.pipeline.nested():
            if self.rows:
                self.decide(assembly.advance)
            if self.held is not None:
                return
            stop, state = len(self.rows), assembly.state()
            awaits = await_reparse.unfinished_awaits(self.first.grammar.parser.symstack[3:]) is True
            first = await_reparse.first_token(self.source, start)
            if awaits:
                # It is parsed again: an error of that reading that stands before this place counts.
                self.awaits, before = True, self.awaits
                self.rows.append(await_reparse.Row(start, reached, True, first))
                try:
                    self.decide(assembly.advance)
                finally:
                    self.rows.pop()
                self.awaits = before
                assembly.restore(state)
                if self.held is not None and not self.module:
                    self.deadline = self.pipeline.NEVER
                return
            if start == self.examined or assembly.unknown_from > start or not self.module and errors[0] is not error:
                return
            # The error belongs to the statement whatever follows.  It counts when it is there in both readings.
            self.examined = start
            self.rows.append(await_reparse.Row(start, len(self.source), False, first))
            try:
                self.decide(lambda: assembly.advance(stop))
            finally:
                self.rows.pop()
            last = assembly.segments[-1] if assembly.segments else None
            if assembly.position != stop or assembly.at is not None or last is not None and last.first is None and last.end != start:
                assembly.restore(state)
                return
            assembly.seen = stop
            if self.held is None and self.pipeline._same_again(self.source, self.breaks, start, error):
                raise Decided(self.pipeline._placed(self.source, error))
