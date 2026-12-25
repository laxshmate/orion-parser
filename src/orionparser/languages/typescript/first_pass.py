"""An exact reading of the compiler's first pass where an awaited regular expression is a division.

In the first pass ``await /a\\.b/;`` is ``await / a``, an invalid character and ``.b / ;``.  Its
diagnostics are usually thrown away when the module is parsed again, but the places where the
statements end decide what the file consists of.  ``FirstPassRules`` lets the grammar go on after
an error in the way the compiler does, for these situations only:

* an operand, the ``:`` of a conditional, or the ``)`` or ``]`` of an expression is missing.  The compiler
  reports it at the current token and consumes nothing.
* a statement ends without its semicolon.
* a token at the start of a statement cannot start one.  The compiler skips it.
* the type or the ``>`` of an angle assertion, the ``}`` of a template or the value of a property is missing.
* a character that no token starts with, in a list of statements, declarators, arguments or array elements.
* a regular expression, a string or a template is not terminated (see ``unterminated_regexp`` and ``unterminated_string``).

Every other error raises ``InexactFirstPass`` or is raised by the grammar.  The attempt is given
up then: the boundaries of the statements are not known, and the caller must not guess them.

A situation that is taken for one of these by mistake gives a diagnostic that does not exist.  The caller therefore
reads the statement around a diagnostic once more with the grammar alone (``_ordinary_reading`` in ``pipeline.py``).
"""
from copy import copy
import re

from ply.lex import LexToken

from orionparser.languages.javascript.pipeline import SourceSyntaxError

from .spelling import keyword_suggestion

# Raw token kinds that can neither start nor be an operand.
_ENDS_OPERAND = frozenset(
    "SEMICOLON RPAREN RBRACKET RBRACE COMMA COLON QUESTION DOT OPTIONAL ASSIGN COMPOUND_ASSIGN EXTENDS IF ELSE FOR "
    "WHILE DO RETURN BREAK CONTINUE THROW TRY CATCH FINALLY SWITCH CASE DEFAULT WITH DEBUGGER VAR CONST EXPORT "
    "TEMPLATE_MIDDLE TEMPLATE_TAIL UNTAGGED_TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_TAIL ARROW ELLIPSIS END".split())
_BINARY = frozenset("MULTIPLY POWER REMAINDER BIT_AND BIT_OR BIT_XOR AND OR COALESCE EQUALITY INSTANCEOF IN".split())
# After these an operand is mandatory.
NEEDS_OPERAND = _BINARY | frozenset(
    "RELATION SHIFT PLUS MINUS DIVIDE NOT BIT_NOT TYPEOF VOID DELETE INCREMENT DECREMENT AWAIT ASSIGN COMPOUND_ASSIGN "
    "TEMPLATE_HEAD TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_HEAD UNTAGGED_TEMPLATE_MIDDLE".split())
_OPERATORS = NEEDS_OPERAND - {"ASSIGN", "COMPOUND_ASSIGN", "TEMPLATE_HEAD", "TEMPLATE_MIDDLE", "UNTAGGED_TEMPLATE_HEAD",
                              "UNTAGGED_TEMPLATE_MIDDLE"}
# A complete expression cannot go on with these on the same line.
_ENDS_EXPRESSION = frozenset(
    "PRIVATE_NAME RPAREN RBRACKET COLON ASSIGN COMPOUND_ASSIGN ARROW ELLIPSIS COMMA BIT_NOT NUMBER STRING LBRACE "
    "FUNCTION CLASS THIS SUPER NULL TRUE FALSE TYPEOF VOID DELETE NEW IF ELSE FOR WHILE DO RETURN "
    "BREAK CONTINUE THROW TRY SWITCH CASE DEFAULT WITH DEBUGGER VAR CONST EXPORT IMPORT".split())
# No type starts or goes on with these.
_ENDS_TYPE = frozenset("DIVIDE RPAREN RBRACKET RBRACE SEMICOLON COLON COMMA BIT_XOR REMAINDER ASSIGN".split())
_NO_STATEMENT = frozenset("DOT OPTIONAL RPAREN RBRACKET COMMA COLON QUESTION ASSIGN ARROW ELLIPSIS ELSE CASE DEFAULT EXTENDS".split())
_BINDING_START = frozenset("IDENTIFIER LET LBRACE LBRACKET PRIVATE_NAME".split())
_CALLEES = frozenset("member call optional_base optional_chain ts_arguments SUPER IMPORT DEFER_CALL decorator_member decorator_call "
                     "decorator_optional decorator_optional_base".split())
_DECLARATORS = frozenset("CONST VAR LET FOR_LET USING using_keyword".split())
_LIST_ERRORS = {"arguments": 1135, "array": 1137, "object": 1136}
_LIST_ENDS = {"arguments": "RPAREN", "array": "RBRACKET", "object": "RBRACE"}
# The recovery of the grammar's own scanner is exact after these.
_EXACT_CODES = frozenset({1161, 1002, 1160, 1351, 1125, 1124})
# Each step looks at the whole stack of the parser, so the time grows with the square of the depth.
_DEPTH = 1500
_CONTEXTUAL_NAMES = frozenset({"const", "let", "var", "declare", "interface", "is", "module", "namespace", "type"})


class InexactFirstPass(Exception):
    """The first pass needs an error recovery that is not reproduced here."""


class FirstPass:
    """Statements and diagnostics of the first pass.  It takes the place of the grammar's ``script_pass``."""

    first_error = None

    def __init__(self):
        self.statements = []
        self.errors = []
        self.skipped = []    # ends of the tokens that belong to no statement
        self.incomplete_module_indicator = False
        self.has_jsx = False

    def record(self, error):
        """An error of the grammar's own recoveries, which are not known to be exact."""
        if error.code not in _EXACT_CODES:
            raise InexactFirstPass(str(error))
        self.report(error)

    def report(self, error):
        # The compiler reports nothing at the position of its last diagnostic.
        if not self.errors or self.errors[-1].offset != error.offset:
            self.errors.append(error)


def diagnostic(offset, reason, *, code, length):
    """An error without its line, which is counted only for the one diagnostic that is finally raised."""
    return SourceSyntaxError(offset, reason, code=code, length=length)


def ends_operand(kind, value, source, end):
    """Whether the compiler cannot start an operand with this raw token."""
    if kind in _ENDS_OPERAND:
        return value != "/="
    if is_binary_operator(kind, value):
        return True
    if kind == "RESERVED":
        return value == "enum"
    # import starts one only as a call or a meta property.
    return kind == "IMPORT" and re.match(r"\s*[\w$\"'{*]", source[end:end + 100]) is not None


def is_binary_operator(kind, value):
    return kind in _BINARY or (kind in {"RELATION", "SHIFT"} and (value[0] != "<" or value == "<="))


def ends_expression(kind, value, previous):
    """Whether a complete expression cannot go on with this raw token, if the grammar does not accept it either."""
    return (kind in _ENDS_EXPRESSION or (kind == "IDENTIFIER" and value not in {"as", "satisfies", "of"})
            or (kind == "RESERVED" and value == "enum")
            # Elsewhere the grammar has further kinds for these two.
            or (kind in {"LPAREN", "LBRACKET"} and previous is not None and (
                previous.type.startswith("POST_") or getattr(previous, "missing_identifier", False))))


def starts_statement(kind, value):
    return kind not in _NO_STATEMENT and kind not in {"RBRACE", "END"} and (kind != "COMPOUND_ASSIGN" or value == "/=")


def open_lists(stack):
    """The compiler's parsing contexts around a point, from the innermost: the lists that a token may belong to."""
    found = []
    for index, kind in enumerate(stack):
        if kind in {"LPAREN", "ARROW_PARAMS", "FN_PARAMS", "ASYNC_PARAMS", "GEN_PARAMS", "ASYNC_GEN_PARAMS"}:
            found.append("parenthesis" if kind == "LPAREN" and stack[index - 1] not in _CALLEES else "arguments")
        elif kind == "LBRACKET":
            found.append("index" if stack[index - 1] in _CALLEES else "array")
        elif kind in {"OBJECT_OPEN", "LBRACE", "FN_OPEN", "ASYNC_OPEN", "GEN_OPEN", "ASYNC_GEN_OPEN"}:
            following = stack[index + 1] if index + 1 < len(stack) else "body"
            found.append("object" if kind == "OBJECT_OPEN" else
                         "block" if following in {"body", "module_items", "function_scope"} else "other")
        elif kind in {"RPAREN", "RBRACKET", "RBRACE"}:
            while found and found.pop() in {"declarators", "clause"}:
                pass
        elif kind in {"ARROW", "ASYNC_ARROW"}:
            # The parenthesis after the parameters has been reduced with them.
            if stack[index - 1] in {"formal_list", "return_annotation"} and found[-1:] == ["arguments"]:
                found.pop()
        elif kind in _DECLARATORS:
            found.append("declarators")
        elif kind in {"CASE", "DEFAULT"}:
            found.append("clause")
        elif kind.endswith("_OPEN") or kind in {"BIND_OBJECT", "BIND_ARRAY", "TS_OBJECT", "TYPE_LT", "CALL_TYPE_LT", "EXTENDS", "IMPLEMENTS"}:
            found.append("other")
    return found[::-1]


def closes_substitution(token):
    """Whether the scanner has read a brace together with the rest of a template."""
    return token.type.startswith(("TEMPLATE_", "UNTAGGED_")) and token.value[:1] == "}"


def token_end(token):
    return getattr(token, "end_pos", token.lexpos + len(token.value))


class FirstPassRules:
    exact_first_pass = False

    def reset(self, source, source_type):
        super().reset(source, source_type)
        self.exact_first_pass = False
        self.first_pass_previous = None      # the last token given to yacc
        self.broken_declarators = False      # a declarator list whose comma is missing
        self.first_pass_ended = False
        self.first_pass_queue = []
        self.semicolon_as_comma = False
        self.supplied_at, self.supplied_left = None, 0
        self.missing_arm = None              # the offset of the token before which a conditional lacks its last arm

    def raw_tokens(self):
        scan = super().raw_tokens
        return self.marked_tokens(scan) if self.exact_first_pass else scan()

    def marked_tokens(self, scan):
        """The raw tokens, each marked so that follow_first_pass is asked about it."""
        tokens = scan()
        while True:
            try:
                token = next(tokens, None)
            except SourceSyntaxError as error:
                token = self.unterminated_string(error)
                if token is None:
                    raise
                tokens = scan()
            if token is None:
                return
            if not hasattr(token, "invalid_character"):
                token.invalid_character = None
            yield token

    def unterminated_string(self, error):
        """The string token that the compiler ends at the line break (or an unterminated template at the end of the file)."""
        start = self.lexer.lexpos - 1
        kind = {(1002, "'"): "STRING", (1002, '"'): "STRING", (1160, "`"): "TEMPLATE"}.get((error.code, self.source[start]))
        if kind is None or error.offset <= start or (kind == "TEMPLATE" and re.search(r"\\|\$\{", self.source[start:])):
            return None
        token = LexToken()
        token.type, token.value, token.cooked = kind, self.source[start:error.offset], ""
        token.lexer, token.lexpos, token.end_pos, token.lineno = self.lexer, start, error.offset, self.lexer.lineno
        token.escaped, token.provisional_lexical_error = False, error
        token.quasi = {"type": "TemplateElement", "value": {"raw": "", "cooked": ""}, "tail": True, "range": [start, error.offset]}
        self.lexer.lexpos = error.offset
        error.token_start = start
        return token

    def follow_first_pass(self, parser, token, peek, upcoming):
        """Called for each token before the grammar sees it.  False skips the token."""
        if not getattr(token, "missing_identifier", False):
            error = token.invalid_character
            if error is not None and not getattr(token, "reported", False):
                self.script_pass.report(error)
                token.reported = True
            if len(parser.symstack) > _DEPTH:
                raise InexactFirstPass("too deep")
            supplied = self.first_pass_step(parser, token, peek)
            if supplied != [] and token.type == "TEMPLATE" and hasattr(token, "provisional_lexical_error"):
                raise InexactFirstPass("an unterminated template that is scanned again")
            if supplied is None:
                if closes_substitution(token):
                    raise InexactFirstPass("a brace that the scanner has taken for the end of a substitution")
                if not self.skipped_in_statement:
                    self.script_pass.skipped.append(token_end(token))
                if self.first_pass_previous is None:
                    raise InexactFirstPass("nothing precedes the skipped token")
                # A node that ends without another token ends here.
                self.first_pass_previous.end_pos = token_end(token)
                return False
            if supplied:
                if supplied[0].endswith("TEMPLATE_TAIL"):
                    if upcoming or not self.template_braces:
                        raise InexactFirstPass("tokens read as a part of the template")
                    self.template_braces.pop()    # the scanner goes on outside the template
                    if token.type == "LBRACE" and self.template_braces:
                        self.template_braces[-1] += 1
                if supplied[0] == "RBRACE" and self.template_braces and self.template_braces[-1]:
                    self.template_braces[-1] -= 1    # the scanner counts the braces inside a substitution
                self.guard_progress(token.lexpos)
                again = copy(token)
                again.__dict__.pop("provisional_lexical_error", None)    # already recorded
                upcoming.appendleft(again)
                for kind in reversed(supplied[1:]):
                    upcoming.appendleft(self.empty_token(kind))
                empty = self.empty_token(supplied[0])
                token.type, token.value, token.lexpos = empty.type, empty.value, empty.lexpos
                token.end_pos, token.lineno, token.missing_identifier = empty.end_pos, empty.lineno, True
                token.escaped, token.quasi = False, empty.quasi
            elif error is not None:
                raise InexactFirstPass("invalid character after " + " ".join(s.type for s in parser.symstack[-3:]))
            elif token.type == "QUESTION":
                self.missing_first_arm(parser, token, peek, upcoming)
        self.first_pass_previous = token    # a slash becomes a whole regular expression later
        return True

    def guard_progress(self, offset):
        """Every empty token completes a part of the stack, so their number before one token is bounded."""
        if offset != self.supplied_at:
            self.supplied_at, self.supplied_left = offset, 4 * len(self.parser.symstack) + 20
        self.supplied_left -= 1
        if self.supplied_left < 0:
            raise InexactFirstPass("no progress")

    def missing_first_arm(self, parser, token, peek, upcoming):
        """Supply the first arm of a conditional before the grammar compares "?:" with an optional parameter."""
        if self.stack_before(parser, "QUESTION")[-1:] != ["short_circuit"]:
            return
        following = peek()
        if following is None or following.invalid_character is not None or not ends_operand(
                following.type, following.value, self.source, token_end(following)):
            return
        if (self.first_pass_previous.type == "IDENTIFIER" and parser.symstack[-2].type in {"LPAREN", "COMMA", "ARROW_PARAMS"}
                and following.type in {"COLON", "COMMA", "ASSIGN", "RPAREN"}):
            return    # an arrow function for the compiler
        if following.type == "ARROW":
            raise InexactFirstPass("an arrow function without its parameter")
        self.report_token(following, 1109, "expression expected")
        empty = self.empty_token("IDENTIFIER")
        empty.lexpos = empty.end_pos = token_end(token)
        empty.lineno = token.lineno
        upcoming.appendleft(empty)

    def empty_token(self, kind):
        """A node the compiler makes without a token: it ends where the last token did."""
        previous = self.first_pass_previous
        token = LexToken()
        token.type, token.value, token.lexer = kind, {"SEMICOLON": ";", "NULL": "null"}.get(kind, ""), self.lexer
        token.lexpos = token.end_pos = token_end(previous) if previous else 0
        token.lineno = getattr(previous, "end_line", previous.lineno) if previous else 1
        token.escaped, token.missing_identifier, token.invalid_character = False, True, None
        token.quasi = {"type": "TemplateElement", "value": {"raw": "", "cooked": ""}, "tail": True,
                       "range": [token.lexpos, token.lexpos]}
        return token

    def end_of_first_pass(self):
        """The next empty token at the end of the file, where yacc asks for one after another."""
        previous = self.first_pass_previous
        if previous is None:
            return None
        end = copy(previous)
        end.type, end.value, end.lexpos, end.invalid_character = "END", "", len(self.source), None
        end.end_pos = end.lexpos
        if self.first_pass_queue:
            supplied = [self.first_pass_queue.pop(0)]
        elif self.broken_declarators:
            self.broken_declarators = False
            supplied = ["SEMICOLON"]
        else:
            supplied = self.missing_part(self.parser, end)
            self.first_pass_queue.extend(supplied[1:])
        if not supplied:
            around = open_lists([symbol.type for symbol in self.parser.symstack])[:1]
            closing = {**_LIST_ENDS, "block": "RBRACE"}.get(around[0]) if around else None
            if closing and self.first_pass_accepts(closing):
                self.report_token(end, 1005, "expected a closing bracket")
                supplied = [closing]
        if supplied:
            self.first_pass_ended = True
        elif self.first_pass_ended and self.first_pass_accepts("SEMICOLON"):
            supplied = ["SEMICOLON"]
        else:
            return None
        self.guard_progress(end.lexpos)
        if previous.value in {"(", ",", "["} and not hasattr(previous, "item_start"):
            previous.item_start = previous.item_end = end.lexpos    # what adjust_token records before a real token
        token = self.first_pass_previous = self.empty_token(supplied[0])
        token.span_start = token.span_end = token.lexpos
        self.parser.errok()
        return token

    def first_pass_accepts(self, kind):
        return bool(self.stack_before(self.parser, kind))

    def first_pass_continues(self, kind, offset):
        """Whether the expression goes on with this token.  Nothing attaches to the missing arm of a conditional."""
        if (offset == self.missing_arm and getattr(self.first_pass_previous, "missing_identifier", False)
                and self.first_pass_previous.type == "IDENTIFIER" and kind in {"ASSIGN", "COMPOUND_ASSIGN", "LPAREN", "LBRACKET"}):
            return False
        return self.first_pass_accepts(kind)

    def report_token(self, token, code, reason):
        length = 1 if token.value[:1] in {"}", ">"} else token_end(token) - token.lexpos
        self.script_pass.report(diagnostic(token.lexpos, reason, code=code, length=length))

    def missing_part(self, parser, token):
        """The kinds of the empty tokens for a part of an expression that is missing before this token."""
        kind, value, previous = token.type, token.value, self.first_pass_previous
        unknown = token.invalid_character is not None
        if ((unknown or ends_operand(kind, value, self.source, token_end(token)))
                and self.first_pass_accepts("REGEXP") and self.operand_is_mandatory(parser, previous, kind, value, unknown)):
            if kind == "ARROW" and previous.type not in _OPERATORS:
                raise InexactFirstPass("an arrow function without its parameter")
            if kind == "RBRACKET" and previous.type == "LBRACKET":
                self.script_pass.report(diagnostic(token_end(previous), "element access requires an argument", code=1011, length=0))
                return ["IDENTIFIER"]
            if kind == "END":
                # The end of the file is reported before its trivia.
                at = token_end(previous)
                self.script_pass.report(diagnostic(at, "expression expected", code=1109, length=0))
            else:
                self.report_token(token, 1109, "expression expected")
            # The grammar must not take "(name ?" for a parameter.
            return ["NULL" if kind == "QUESTION" else "IDENTIFIER"]
        if unknown or kind in _ENDS_TYPE:
            if parser.symstack[-1].type == "ASSERT_LT":
                self.report_token(token, 1110, "type expected")
                return ["IDENTIFIER"]
            if self.stack_before(parser, "TYPE_GT")[-2:] == ["ASSERT_LT", "ts_type"] and (unknown or not self.first_pass_accepts(kind)):
                self.report_token(token, 1005, "expected '>'")
                return ["TYPE_GT"]
        closing = closes_substitution(token)
        if not (unknown or closing or kind in {"END", "SEMICOLON", "COMMA", "RBRACE"} or ends_expression(kind, value, previous)):
            return []
        if closing and (self.first_pass_accepts(kind.removeprefix("UNTAGGED_"))
                        or self.first_pass_accepts("UNTAGGED_" + kind.removeprefix("UNTAGGED_"))):
            return []
        if not unknown and kind != "END" and self.first_pass_continues(kind, token.lexpos):
            return []
        if self.stack_before(parser, "COLON")[-2:] == ["QUESTION", "assignment"]:
            self.report_token(token, 1005, "expected ':'")
            self.missing_arm = token.lexpos
            return ["COLON", "IDENTIFIER"]
        stack = self.stack_before(parser, "RPAREN")
        if stack[-2:] in (["LPAREN", "cover_items"], ["LPAREN", "expression"]):
            self.report_token(token, 1005, "expected ')'")
            return ["RPAREN"]
        stack = self.stack_before(parser, "RBRACKET")
        if stack[-2:] == ["LBRACKET", "expression"] and stack[-3] in {"member", "call", "optional_base", "optional_chain"}:
            self.report_token(token, 1005, "expected ']'")
            return ["RBRACKET"]
        for tail in ("TEMPLATE_TAIL", "UNTAGGED_TEMPLATE_TAIL"):
            if self.stack_before(parser, tail)[-1:] in (["template_span"], ["untagged_template_span"]):
                self.report_token(token, 1005, "expected '}'")
                return [tail]
        return []

    def operand_is_mandatory(self, parser, previous, kind, value, unknown):
        stack = parser.symstack
        if previous is None:
            return False
        binary = not unknown and is_binary_operator(kind, value)
        if self.first_pass_accepts("EMPTY_SEMI"):
            # The body of an if, a loop or a label is an expression statement without its expression.
            return not self.at_statement(parser) and (
                unknown or binary or (kind != "RBRACE" and kind != "END" and not starts_statement(kind, value)))
        # The word before can also be the name of a parameter ("async function f(await) {}").
        if previous.type in NEEDS_OPERAND and (previous.type != "AWAIT" or stack[-1].type == "AWAIT"):
            return True
        if stack[-1].type == "LPAREN":
            if stack[-2].type in _CALLEES:
                # An argument list skips other tokens, but takes a binary operator as an element.
                return binary
            # "(..." starts an arrow function whatever follows.
            return kind != "ELLIPSIS" and "FOR" not in {stack[-2].type, stack[-3].type}
        if stack[-1].type in {"LBRACKET", "COMMA"}:
            if stack[-1].type == "LBRACKET" and not self.first_pass_accepts("RBRACKET"):
                return True
            if stack[-1].type == "COMMA" and (stack[-2].type in {"assignment", "sequence", "expression"}
                                              or (stack[-2].type == "cover_items" and kind != "RPAREN")):
                return kind != "ELLIPSIS"
            return binary
        if stack[-1].type == "TYPE_GT":
            return True    # after the type of an angle assertion
        if stack[-1].type == "QUESTION":
            # "(name ?" and one of these tokens start an arrow function whatever follows.
            return not (kind in {"COLON", "COMMA", "ASSIGN", "RPAREN"} and stack[-3].type in {"LPAREN", "COMMA", "ARROW_PARAMS"})
        return stack[-1].type == "COLON" and len(stack) > 3 and (stack[-3].type == "QUESTION" or stack[-2].type == "object_key")

    skipped_in_statement = False

    def first_pass_step(self, parser, token, peek):
        """What the compiler does at this token: the kinds of empty tokens to supply first ([] for none), None to skip it."""
        kind, value, previous = token.type, token.value, self.first_pass_previous
        if kind.startswith("JSX"):
            return []
        unknown = token.invalid_character is not None
        if kind == "NUMBER" and value[0] == "." and self.source[token.lexpos - 1:token.lexpos] == "_":
            raise InexactFirstPass("a separator before a fraction")
        if unknown and value == "#":
            raise InexactFirstPass("a private name without its name")
        if previous is not None and previous.value == "await" and (
                unknown and previous.type == "AWAIT" or kind == "PRIVATE_NAME"):
            raise InexactFirstPass("await before a token that decides what it is")
        self.skipped_in_statement = True
        if self.semicolon_as_comma:
            self.semicolon_as_comma = False
            return None
        if self.broken_declarators:
            return self.next_declarator(token, unknown)
        if self.stack_before(parser, "EMPTY_SEMI")[-1:] == ["class_elements"]:
            if unknown:
                raise InexactFirstPass("invalid character in a class body")
            return []    # the grammar accepts the start of a member or gives up
        if self.at_statement(parser):
            self.skipped_in_statement = False
            return self.statement_start(parser, token, unknown)
        if previous is None:
            return []
        supplied = (self.missing_part(parser, token) or self.missing_name(parser, token, unknown, peek)
                    or self.missing_value(parser, token, unknown))
        if supplied:
            return supplied
        if (self.first_pass_accepts("REGEXP") or parser.symstack[-1].type == "OBJECT_OPEN"
                or [symbol.type for symbol in parser.symstack[-2:]] == ["properties", "COMMA"]):
            return self.list_element(parser, token, unknown)
        if parser.symstack[-1].type == "COMMA" or parser.symstack[-1].type in _DECLARATORS:
            if unknown:
                raise InexactFirstPass("invalid character")
            return []
        # A bare binding goes on with fewer tokens than an expression.
        bare = self.stack_before(parser, "ASSIGN")[-1:] == ["binding"]
        ending = self.stack_before(parser, "SEMICOLON")[-2:] or [None, None]
        declaration = ending[1] in {"lexical_declaration", "variable_declaration"}
        if not unknown:
            if self.first_pass_continues(kind, token.lexpos):
                return []
            name_only = kind != "NOT" and self.stack_before(parser, "COLON")[-1:] == ["object_key"]
            if not (kind in {"SEMICOLON", "RBRACE"} or ends_expression(kind, value, previous)
                    or (name_only and (is_binary_operator(kind, value) or kind in {"DIVIDE", "PLUS", "MINUS", "DOT"}))
                    or (declaration and bare and kind not in {"NOT", "OPTIONAL"})):
                return []
        if kind == "LPAREN" and self.stack_before(parser, "COLON")[-1:] == ["object_key"]:
            return []    # a method
        before_comma = self.stack_before(parser, "COMMA")[-1:]
        if before_comma and before_comma[0] in {"arguments", "array_element", "properties"}:
            self.report_token(token, 1005, "expected ','")
            self.semicolon_as_comma = kind == "SEMICOLON" and before_comma[0] == "properties" and not self.new_line(token)
            return ["COMMA"]
        if kind == "RBRACE" and ending[1] in {"expression", "lexical_declaration", "variable_declaration"}:
            around = open_lists(self.stack_before(parser, "SEMICOLON"))
            return [] if set(around) & {"block", "object", "other"} else ["SEMICOLON"]
        if kind in {"SEMICOLON", "RBRACE"} or ending[1] is None or self.new_line(token) and not unknown:
            return []    # a line break is handled by the grammar
        if declaration:
            if self.new_line(token):
                return ["SEMICOLON"]
            self.report_token(token, 1005, "expected ','")
            self.broken_declarators = True
            return self.next_declarator(token, unknown)
        if ending[1] == "optional_expression" and ending[0] == "RETURN_STMT":
            if not self.new_line(token):
                self.report_token(token, 1005, "expected ';'")
            return ["SEMICOLON"]
        if ending[1] != "expression" or ending[0] not in {"module_items", "body", "RPAREN", "ELSE", "DO", "COLON", "THROW"}:
            return []
        if ending[0] == "THROW" and previous.type == "IDENTIFIER" and parser.symstack[-2].type == "THROW":
            raise InexactFirstPass("a name after throw")
        if not self.new_line(token):
            self.report_missing_semicolon(token, previous, unknown, ending[0])
        return ["SEMICOLON"]

    def statement_start(self, parser, token, unknown):
        kind, value = token.type, token.value
        if not unknown and is_binary_operator(kind, value):
            self.report_token(token, 1109, "expression expected")
            return ["IDENTIFIER"]
        around = open_lists(self.stack_before(parser, "EMPTY_SEMI")) if self.first_pass_previous else []
        if unknown:
            if "declarators" in around and self.new_line(token):
                raise InexactFirstPass("a declarator list around the statement")
        elif starts_statement(kind, value) or self.first_pass_accepts(kind) or (kind == "RBRACE" and around):
            return []
        elif set(around) - {"block"}:
            raise InexactFirstPass("a list around the statement")
        code = 2809 if kind == "ASSIGN" and not unknown and self.follows_block(parser) else 1128
        self.report_token(token, code, "declaration or statement expected")
        return None

    @staticmethod
    def follows_block(parser):
        stack = parser.symstack
        return len(stack) > 3 and [symbol.type for symbol in stack[-3:]] == ["LBRACE", "body", "RBRACE"]

    def missing_value(self, parser, token, unknown):
        """What follows a number or a string that names a property of a literal or a pattern."""
        stack, kind = parser.symstack, token.type
        if stack[-1].type == "COLON" and stack[-2].type == "property_key" and self.first_pass_accepts("BIND_ARRAY"):
            if unknown or kind not in _BINDING_START:
                self.report_token(token, 1003, "identifier expected")
                return ["IDENTIFIER"]
        elif (self.first_pass_previous.type in {"NUMBER", "STRING"} or (
                re.match(r"[a-z]", self.first_pass_previous.value) and self.first_pass_previous.type not in {"IDENTIFIER", "LET"})):
            if kind in {"NOT", "QUESTION"} and self.stack_before(parser, "COLON")[-1:] == ["object_key"]:
                raise InexactFirstPass("a mark after a property name")
            if (self.first_pass_previous.value in {"await", "yield"}
                    and self.stack_before(parser, "COLON")[-1:] == ["property_key"]):
                return []    # the name of a binding whatever the context is
            if (kind not in {"COLON", "LPAREN"} and token.value != "<"
                    and self.stack_before(parser, "COLON")[-1:] in (["object_key"], ["property_key"])):
                self.report_token(token, 1005, "expected ':'")
                return ["COLON"]
        return []

    def missing_name(self, parser, token, unknown, peek):
        """The name of a property access."""
        if parser.symstack[-1].type not in {"DOT", "OPTIONAL"} or not self.first_pass_accepts("IDENTIFIER"):
            return []
        word = not unknown and re.match(r"[\w$\\]", token.value) and token.type not in {"NUMBER"} or token.type == "PRIVATE_NAME"
        if parser.symstack[-1].type == "OPTIONAL" and (token.value in {"(", "[", "<", "<<"} or token.type.startswith("TEMPLATE")):
            return []
        if word:
            if self.new_line(token) and token.type != "PRIVATE_NAME":
                following = peek()
                if following and following.lineno == token.lineno and re.match(r"[\w$\\]", following.value) and following.type != "NUMBER":
                    # The word starts the next statement.
                    at = token_end(self.first_pass_previous)
                    self.script_pass.report(diagnostic(at, "identifier expected", code=1003, length=0))
                    return ["IDENTIFIER"]
            return []
        if parser.symstack[-1].type == "OPTIONAL" and token.type in {"DOT", "OPTIONAL", "NOT"}:
            raise InexactFirstPass("an access after an optional access without its name")    # it ends the expression
        self.report_token(token, 1003, "identifier expected")
        return ["IDENTIFIER"]

    def list_element(self, parser, token, unknown):
        """A token where an argument, an array element or a property is expected and none starts."""
        kind, value, stack = token.type, token.value, parser.symstack
        if closes_substitution(token):
            raise InexactFirstPass("a brace that the scanner has taken for the end of a substitution")
        around = open_lists([symbol.type for symbol in stack])
        if not around or around[0] not in _LIST_ERRORS or stack[-1].type not in {"LPAREN", "LBRACKET", "COMMA", "OBJECT_OPEN"}:
            if unknown:
                raise InexactFirstPass("invalid character")
            return []
        context = around[0]
        # A declarator list ends wherever a semicolon could stand.
        ends_declarators = "declarators" in around and (self.new_line(token) or kind in {"SEMICOLON", "RBRACE", "IN", "ARROW"})
        if unknown:
            return [_LIST_ENDS[context]] if ends_declarators else None
        if kind == _LIST_ENDS[context] or kind == "ELLIPSIS":
            return []
        if context == "object":
            if kind == "DOT":
                raise InexactFirstPass("a dot in an object literal")
            if kind in {"LBRACKET", "MULTIPLY", "NUMBER", "STRING"} or re.match(r"[\w$\\#]", value):
                return []
        elif not ends_operand(kind, value, self.source, token_end(token)):
            return []
        elif context == "array" and kind == "COMMA":
            return []
        if "other" in around:
            raise InexactFirstPass("a list around the list")
        if context == "array" and kind == "DOT":
            raise InexactFirstPass("a dot in an array literal")
        ends_arguments = kind == "SEMICOLON" and context == "arguments"
        self.report_token(token, 1005 if ends_arguments else _LIST_ERRORS[context], "list element expected")
        outer = around[1:]
        closes = {"RPAREN": "arguments", "RBRACKET": "array", "RBRACE": "block", "COMMA": "array"}.get(kind)
        # A semicolon does not count as the start of a statement here, but it ends an argument list.
        if (kind != "SEMICOLON" and starts_statement(kind, value) or closes in outer or (kind == "RBRACE" and "object" in outer)
                or (kind == "SEMICOLON" and "arguments" in around) or ends_declarators):
            return [_LIST_ENDS[context]]
        if set(outer) & {"object", "other", "clause"}:
            raise InexactFirstPass("a list around the list")
        return None

    def next_declarator(self, token, unknown):
        """Go on after a declarator without a comma: the list takes a binding and skips what cannot start a statement."""
        if unknown:
            if self.new_line(token):
                self.broken_declarators = False
                return ["SEMICOLON"]
            return None
        kind = token.type
        self.broken_declarators = False
        if kind in _BINDING_START and (kind != "IDENTIFIER" or token.value not in {"of"}):
            return ["COMMA"]
        if kind == "SEMICOLON":
            return []
        if kind in {"IN", "ARROW", "IDENTIFIER"}:    # the identifier is "of"
            self.report_token(token, 1005, "expected ';'")
            return ["SEMICOLON"]
        if self.new_line(token) or kind == "RBRACE":
            return ["SEMICOLON"]
        word = re.match(r"[a-z]", token.value) is not None
        self.report_token(token, 1389 if word else 1134, "variable declaration expected")
        if not starts_statement(kind, token.value):
            self.broken_declarators = True
            return None
        return ["SEMICOLON"]

    def report_missing_semicolon(self, token, previous, unknown, before):
        if previous.type in {"TEMPLATE", "TEMPLATE_TAIL"}:
            raise InexactFirstPass("a tagged template before the missing semicolon")
        # The statement so far is one name: it is still on the stack, behind the statements before it.
        stack = self.parser.symstack
        name_only = stack[-1] is previous and stack[-2].type == before
        if not name_only or previous.type != "IDENTIFIER" or not previous.value:
            self.report_token(token, 1005, "expected ';'")
            return
        if previous.value in _CONTEXTUAL_NAMES:
            raise InexactFirstPass("a keyword before the missing semicolon")
        suggestion = keyword_suggestion(previous.value)
        if suggestion or not unknown:
            self.script_pass.report(diagnostic(previous.lexpos, "keyword or identifier", code=1435 if suggestion else 1434,
                                               length=token_end(previous) - previous.lexpos))

    def new_line(self, token):
        previous = self.first_pass_previous
        return token.lineno > getattr(previous, "end_line", previous.lineno)

    def at_statement(self, parser):
        """Whether a list of statements goes on here (not the body of an if, a loop or a label)."""
        if self.first_pass_previous is None:
            return True
        if not self.first_pass_accepts("EMPTY_SEMI") or self.stack_before(parser, "WHILE")[-2:] == ["DO", "statement"]:
            return False
        stack = parser.symstack
        if stack[-1].type == "COLON":
            return stack[-2].type == "DEFAULT" or stack[-3].type == "CASE"
        return stack[-1].type not in {"RPAREN", "ELSE", "DO"}
