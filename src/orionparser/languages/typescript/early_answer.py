"""Ending the first pass as soon as what it has read decides about the file.

The compiler reads a file to its end before it parses the statements with ``await`` again, and only then its first diagnostic
is known.  Most often a few statements around that diagnostic settle it, so ``EarlyAnswer`` parses the awaiting statements
again while the first pass is still running (``Assembly``).  It gives no answer that the whole file would not give:
a diagnostic counts only when the statements around it are known, and whether the file is a module.
"""
from . import await_reparse
from .first_pass import BETWEEN, open_lists


class Decided(Exception):
    """The error that is the answer for the file, whatever follows."""


class EarlyAnswer:
    """Follows a first pass.  ``pipeline`` parses the statements again with a grammar of its own."""

    def __init__(self, pipeline, source, breaks, first, tokens):
        self.pipeline, self.source, self.breaks, self.first, self.tokens = pipeline, source, breaks, first, tokens
        self.rows = []
        self.active = True
        self.held = None         # the error that is the answer if the file is a module with a statement to parse again
        self.awaits = False      # whether there is one
        self.attempted = -1      # the start of the last statement of which an error was examined before its end
        self.parentheses, self.token_count = await_reparse.Parentheses(), 0
        self.checked = 0         # statements examined for what makes the file a module
        self.module = pipeline.syntax_options.forces_module(pipeline.path, pipeline.declaration_file)
        self.never_module = not self.module and not pipeline.may_be_module(source)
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
        # The strict diagnostics of a module have their own code, so the first pass is repeated then.
        self.active = self.active and not self.first.grammar.has_strict_diagnostics
        return self.active

    def update(self):
        """The rows of the statements that have been completed."""
        statements = self.first.statements
        new = statements[len(self.rows):]
        if new:
            awaits = [not self.pipeline.declaration_file and await_reparse.holds_await(statement) for statement in new]
            self.rows.extend(await_reparse.rows_of(new, awaits, self.first.skipped, self.rows))
            self.awaits = self.awaits or any(awaits)
        if not self.module and not self.never_module:
            self.module = self.pipeline.is_module_so_far(self.first, statements[self.checked:], self.source)
            self.checked = len(statements)

    def appended(self):
        """A statement of the first pass has ended."""
        errors = self.first.errors
        if not errors or not self.usable():
            return
        if self.held is None and not self.never_module:
            done = self.assembly.at
            if done is not None and self.first.statements[-1]["range"][1] - done < done // 4:
                return    # parse more at once
        self.update()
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
            if self.module and self.awaits or self.never_module or getattr(error, "found", None) is errors[0]:
                raise Decided(error) from None
            self.held = error
            if not self.awaits and errors and "await" not in self.source[self.rows[-1].end:]:
                try:
                    self.fail(errors[0])    # nothing is parsed again
                except await_reparse.SourceSyntaxError as first:
                    raise Decided(first) from None

    def reported(self, error, certain, start):
        """The first pass reports an error in the statement from ``start`` on, which has not ended yet."""
        if start == self.attempted or certain == BETWEEN or self.held is not None or not self.usable():
            return
        errors = self.first.errors
        around = open_lists([symbol.type for symbol in self.first.grammar.parser.symstack])
        if around[-1:] not in (["block"], ["class"]) or error.code in {1068, 1130, 1472}:
            return
        self.attempted = start
        self.update()
        if not (self.module or not errors) or any(earlier.offset >= start for earlier in errors):
            return
        with self.pipeline.nested():
            assembly = self.assembly
            if self.rows:
                self.decide(assembly.advance)
            if self.held is not None or assembly.unknown_from > start:
                return
            stop, state = len(self.rows), assembly.state()
            self.rows.append(await_reparse.Row(start, len(self.source), False, await_reparse.first_token(self.source, start)))
            try:
                self.decide(lambda: assembly.advance(stop))
            finally:
                self.rows.pop()
            last = assembly.segments[-1] if assembly.segments else None
            if assembly.position != stop or assembly.at is not None or last is not None and last.first is None and last.end != start:
                assembly.restore(state)
                return
            assembly.seen = stop
            # The statement goes on after the error, which belongs to it whatever follows.
            if self.held is None and self.pipeline._same_again(self.source, self.breaks, start, error):
                raise Decided(self.pipeline._placed(self.source, error))
