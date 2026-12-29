"""Tokens for the parts that a statement lacks although the file is accepted.

A file with ``await`` is read twice.  A diagnostic that stands behind the end of a statement does not count when the
next one is read again, so the first statement can end before its closing brace or its declaration.  The reader knows what
is missing and where, and which tokens a list has skipped.  This makes the same statement complete for the grammar.
"""
import re

from ply.lex import LexToken

from orionparser.languages.javascript.pipeline import SourceSyntaxError
from orionparser.languages.javascript.strings import read_string

_NUMBER = re.compile(r"(?:(?<![\w$.])(?:0[xXbBoO]|\d[\d_]*(?:\.[\d_]*)?[eE][+-]?)|\.\d[\d_]*[eE][+-]?)\Z")
_NAME = re.compile(r"(?<![\w$\\])\\u\{[0-9a-fA-F]+\Z")
_KINDS = {"(": "LPAREN", ")": "RPAREN", "[": "LBRACKET", "]": "RBRACKET", "{": "LBRACE", "}": "RBRACE", ",": "COMMA", ";": "SEMICOLON", ":": "COLON",
          "=>": "ARROW", "=": "ASSIGN", "?": "QUESTION", ".": "DOT", "...": "ELLIPSIS", "<": "RELATION", ">": "RELATION", "@": "AT", "tail": "TEMPLATE_TAIL",
          "jsx >": "JSX_GT", "jsx </": "JSX_CLOSE_LT", "jsx name": "JSX_NAME", "jsx }": "JSX_EXPR_END"}
_PARTS = {"{}": ("{", "}"), "()": ("(", ")"), "[]": ("[", "]"), "<>": ("<", ">"), "declaration": ("class", "{", "}")}


class MissingPartRules:
    absent = None    # (offset, what, line break, end of the token behind it), see reader.py; None for a source that is complete
    ignored = ()     # (start, end)

    def completed(self, scan):
        """The raw tokens with those that are missing, and without those that were skipped."""
        waiting, ignored = list(self.absent), {start for start, _ in self.ignored}
        line = self.lexer.lineno
        while True:
            try:
                token = next(scan, None)
            except SourceSyntaxError as error:
                token, scan = self.unfinished_token(error), iter(())
            if token is not None and token.type == "JSX_EOF":
                token = None
            at = len(self.source) if token is None else token.lexpos
            while waiting and waiting[0][0] <= at:
                offset, what, line_break, behind = waiting.pop(0)
                line += line_break    # as if the part stood where the next token does
                if what == ";" and token is None and not waiting:
                    break    # the end of the source ends the statement as well
                for part in _PARTS.get(what, (what,)):
                    yield self.missing_token(part, offset, line, behind)
            if token is None:
                return
            line = getattr(token, "end_line", token.lineno)
            if token.lexpos not in ignored:
                yield token

    def missing_token(self, part, offset, line, behind):
        token = LexToken()
        token.type = "IDENTIFIER" if part == "name" else _KINDS.get(part) or self.keywords.get(part, "IDENTIFIER")
        token.value = "" if part in {"name", "tail", "jsx name"} else part.removeprefix("jsx ")
        token.lexpos = token.end_pos = offset
        token.lexer, token.lineno, token.escaped, token.missing_identifier = self.lexer, line, False, True
        token.end_behind = behind
        if part == "tail":
            self.template_braces.pop()    # the scanner goes on outside of the template
            token.quasi = {"type": "TemplateElement", "value": {"raw": "", "cooked": ""}, "tail": True, "range": [offset, offset]}
        return token

    def unfinished_token(self, error):
        """The token at the end of the statement that the scanner has not accepted."""
        word = _NUMBER.search(self.source) or _NAME.search(self.source)
        start = word.start() if word and error.code != 1002 else self.lexer.lexpos - 1
        token = LexToken()
        if word and start <= error.offset and error.code != 1002:
            token.type, token.value = "IDENTIFIER" if word[0][0] == "\\" else "NUMBER", word[0]
        elif error.offset == len(self.source) and self.source[start:start + 1] in {"'", '"'}:
            token.type, token.value = "STRING", self.source[start:]
            _, token.cooked = read_string(token.value + token.value[0], 0, False, SourceSyntaxError)
        else:
            raise error
        token.lexer, token.lineno, token.lexpos, token.end_pos, token.escaped = self.lexer, self.lexer.lineno, start, len(self.source), False
        return token
