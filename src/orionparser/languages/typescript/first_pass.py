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
* the class or the member behind a decorator is missing (``@b /``).  The compiler makes an empty declaration.
* the ``{`` or the cases of a ``switch``, the ``while (`` of a ``do``, the ``finally`` of a ``try``, the ``try`` before a ``catch``,
  or the ``)`` of a ``for`` head is missing.
* a token that starts no element of a binding pattern or no member of a class: the list ends when a list around it
  can take the token (``belongs_outside``), otherwise the token is skipped.
* a character that no token starts with, in a list of statements, declarators, arguments or array elements.
* a regular expression, a string or a template is not terminated (see ``unterminated_regexp`` and ``unterminated_string``).

Every other error raises ``InexactFirstPass`` or is raised by the grammar.  The attempt is given
up then: the boundaries of the statements are not known, and the caller must not guess them.

A situation that is taken for one of these by mistake gives a diagnostic that does not exist.  The caller therefore
reads the statement around a diagnostic once more with the grammar alone (``_ordinary_reading`` in ``pipeline.py``).
"""
from bisect import bisect_right
from copy import copy
import re

from ply.lex import LexToken

from orionparser.languages.javascript.pipeline import SourceSyntaxError, accepts_lookahead
from orionparser.languages.javascript.strings import read_string

from .await_reparse import first_token
from .spelling import KEYWORDS, keyword_suggestion

# Raw token kinds that can neither start nor be an operand.
_ENDS_OPERAND = frozenset(
    "SEMICOLON RPAREN RBRACKET RBRACE COMMA COLON QUESTION DOT OPTIONAL ASSIGN COMPOUND_ASSIGN EXTENDS IF ELSE FOR "
    "WHILE DO RETURN BREAK CONTINUE THROW TRY CATCH FINALLY SWITCH CASE DEFAULT WITH DEBUGGER VAR CONST EXPORT "
    "TEMPLATE_MIDDLE TEMPLATE_TAIL UNTAGGED_TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_TAIL ARROW ELLIPSIS END".split())
_BINARY = frozenset("MULTIPLY POWER REMAINDER BIT_AND BIT_OR BIT_XOR AND OR COALESCE EQUALITY INSTANCEOF IN".split())
# After these an operand is mandatory.
NEEDS_OPERAND = _BINARY | frozenset(
    "RELATION SHIFT PLUS MINUS DIVIDE NOT BIT_NOT TYPEOF VOID DELETE INCREMENT DECREMENT AWAIT ASSIGN COMPOUND_ASSIGN "
    "TEMPLATE_HEAD TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_HEAD UNTAGGED_TEMPLATE_MIDDLE DECL_AT DEFAULT_AT EXPR_AT".split())
_OPERATORS = NEEDS_OPERAND - {"ASSIGN", "COMPOUND_ASSIGN", "TEMPLATE_HEAD", "TEMPLATE_MIDDLE", "UNTAGGED_TEMPLATE_HEAD",
                              "UNTAGGED_TEMPLATE_MIDDLE"}
# A complete expression cannot go on with these on the same line.
_ENDS_EXPRESSION = frozenset(
    "PRIVATE_NAME RPAREN RBRACKET COLON ASSIGN COMPOUND_ASSIGN ARROW ELLIPSIS COMMA BIT_NOT NUMBER STRING LBRACE "
    "AT FUNCTION CLASS THIS SUPER NULL TRUE FALSE TYPEOF VOID DELETE NEW IF ELSE FOR WHILE DO RETURN "
    "BREAK CONTINUE THROW TRY SWITCH CASE DEFAULT WITH DEBUGGER VAR CONST EXPORT IMPORT CATCH FINALLY EXTENDS".split())
# Words that can go on with a decorated class expression, and with a decorated declaration.
_MODIFIER_WORDS = frozenset("abstract accessor async const declare default export in out override private protected public readonly static".split())
_DECLARATION_WORDS = _MODIFIER_WORDS | frozenset("await class enum function global import interface let module namespace type using var".split())
# No type starts or goes on with these.
_ENDS_TYPE = frozenset("DIVIDE RPAREN RBRACKET RBRACE SEMICOLON COLON COMMA BIT_XOR REMAINDER ASSIGN".split())
_NO_STATEMENT = frozenset("DOT OPTIONAL RPAREN RBRACKET COMMA COLON QUESTION ASSIGN ARROW ELLIPSIS ELSE CASE DEFAULT EXTENDS".split())
_NO_MEMBER = _NO_STATEMENT - {"ELSE", "CASE", "DEFAULT", "EXTENDS"} | frozenset("DIVIDE PLUS MINUS REMAINDER BIT_AND BIT_OR BIT_XOR LBRACE".split())
# What has to be on the stack for the rules missing_class, missing_header and pattern_element.
_DECORATORS = frozenset("DECL_AT DEFAULT_AT EXPR_AT AT declaration_decorator default_decorator expression_decorator element_decorator".split())
_FUNCTION_BODIES = frozenset({"FN_OPEN", "ASYNC_OPEN", "GEN_OPEN", "ASYNC_GEN_OPEN"})
_HEADERS = frozenset({"FUNCTION", "SWITCH", "DO", "TRY", "IF", "WHILE", "WITH"})
_PATTERNS = frozenset({"BIND_OBJECT", "BIND_ARRAY"})
_BINDING_START = frozenset("IDENTIFIER LET LBRACE LBRACKET PRIVATE_NAME".split())
CALLEES = frozenset("member call optional_base optional_chain ts_arguments SUPER IMPORT DEFER_CALL decorator_member decorator_call "
                     "decorator_optional decorator_optional_base".split())
_DECLARATORS = frozenset("CONST VAR LET FOR_LET USING using_keyword".split())
_PARAMETERS = frozenset("ARROW_PARAMS FN_PARAMS ASYNC_PARAMS GEN_PARAMS ASYNC_GEN_PARAMS".split())
# A parameter can start with these, although no name of one does: a modifier, or what starts a type in JSDoc.
_PARAMETER_LIKE = frozenset("STRING NUMBER BIT_OR BIT_AND MULTIPLY QUESTION NOT CONST DEFAULT EXPORT IN NEW TRUE FALSE NULL VOID TYPEOF "
                            "IMPORT TEMPLATE TEMPLATE_HEAD UNTAGGED_TEMPLATE_HEAD".split())
_ARROW_HEADS = frozenset({"formal_list", "formals", "return_annotation", "async_formals", "typed_arrow_head", "typed_async_head"})
_HEADS = frozenset("IF WHILE SWITCH WITH FOR async_for".split())
_FUNCTION_HEADS = frozenset("DECL_FUNCTION DECL_ASYNC DEFAULT_FUNCTION DEFAULT_ASYNC".split())
_LIST_ERRORS = {"arguments": 1135, "array": 1137, "object": 1136}
_LIST_ENDS = {"arguments": "RPAREN", "array": "RBRACKET", "object": "RBRACE"}
_DECORATORS_KEPT = 8
_REST_OF_PARAMETERS = re.compile(r"[\w$\s,]*\)(?:\s|(?>/\*.*?\*/)|//[^\n]*\n)*(?:=>|\{|:[^=;{}()]*(?:=>|\{))", re.S)
_TYPED_ARROW = re.compile(r"\(\s*[\w$]+\s*=\s*\[\s*await\s*/[^/\n]*/\w*\s*\]\s*\)\s*:[^=;{}()\n]*=>")
_NO_UPDATE_OPERAND = frozenset("PLUS MINUS NOT BIT_NOT DELETE TYPEOF VOID INCREMENT DECREMENT".split())
_LOW_STACK, _STACKS_KEPT = 24, 2000    # see FirstPassRules.moved
_MEMBER_STARTS = frozenset("class_elements CLASS_STATIC CLASS_MODIFIER CLASS_ACCESSOR ASYNC_METHOD element_decorator OBJECT_OPEN object_async_prefix COMMA".split())
_BEFORE_NAMES = _OPERATORS | frozenset("COMMA LBRACKET LPAREN ASSIGN COMPOUND_ASSIGN RETURN_STMT THROW QUESTION ARROW ASYNC_ARROW".split())
_NOTHING = []    # what no token can be shifted on
_CLOSING = {**_LIST_ENDS, "block": "RBRACE", "clause": "RBRACE", "class": "RBRACE"}
# The recovery of the grammar's own scanner is exact after these.
EXACT_CODES = frozenset({1161, 1002, 1160, 1351, 1125, 1124, 6188, 6189})
# Words that start a statement only before a declaration or as an expression of their own.
# Empty tokens of these kinds need none of the rules of the grammar that classify a token.
SUPPLIED_AS_IS = frozenset({"ARROW_PARAMS", "RPAREN", "DECL_CLASS", "CLASS", "SEMICOLON", "RBRACE", "ARROW", "ASYNC_ARROW"})
# An expression that can be an arrow function starts behind these.
ASSIGNMENT_STARTS = frozenset("module_items body ASSIGN COMPOUND_ASSIGN LPAREN LBRACKET array_prefix COMMA COLON QUESTION ARROW ASYNC_ARROW RETURN_STMT THROW "
                              "RPAREN ELSE DO DEFAULT ELLIPSIS FIELD_ASSIGN TEMPLATE_HEAD TEMPLATE_MIDDLE UNTAGGED_TEMPLATE_HEAD UNTAGGED_TEMPLATE_MIDDLE".split())
MODIFIERS_ONLY = frozenset({"accessor", "public", "private", "protected", "static", "readonly"})
# The name that is declared or used comes after these.
_BINDINGS = frozenset("DECL_FUNCTION FUNCTION MULTIPLY AS BREAK_STMT CONTINUE_STMT CONST VAR LET".split())
_BEFORE_REGEXP = re.compile(r"(?:[(,=:\[!&|?{};]|\b(?:await|return|typeof|void|delete|in|of|instanceof|new|yield|case))\s*\Z")
_LITERAL = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/\w*")
_BRACKETS = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`[^`$\\]*`|[()'"`/]""", re.S)
# Why a diagnostic is certain: it stands between two statements.
BETWEEN = "between"
_CONTEXTUAL_NAMES = frozenset({"const", "let", "var", "declare", "interface", "is", "module", "namespace", "type"})


class InexactFirstPass(Exception):
    """The first pass needs an error recovery that is not reproduced here."""


class FirstReported(Exception):
    """The first diagnostic of a reading, which needs no more of it."""


class OneStatement:
    """A follower that ends the reading after the first statement."""

    deadline = float("inf")

    def appended(self):
        raise FirstReported(None, False)

    def reported(self, error, certain, start):
        pass


class FirstStatements(list):
    """The statements of the first pass.  ``follower`` (see ``early_answer``) can end the reading after each of them."""

    follower = None

    def __init__(self):
        super().__init__()
        self.nameless = set()    # where "namespace" stands before a string on the same line

    def append(self, statement):
        if self.nameless and statement["type"] == "ExpressionStatement" and statement["range"][0] in self.nameless:
            end = statement["range"][1]
            statement = {"type": "TSModuleDeclaration", "kind": "namespace", "id": {"type": "Identifier", "name": "", "range": [end, end]},
                         "body": {"type": "TSModuleBlock", "body": [], "range": [end, end]}, "range": statement["range"]}
        super().append(statement)
        if self.follower is not None:
            self.follower.appended()


class FirstPass:
    """Statements and diagnostics of the first pass.  It takes the place of the grammar's ``script_pass``."""

    first_error = None
    grammar = None
    arrow_head = None    # where the parameters start of an arrow function that is not read
    named = None    # the diagnostic at a token of which the rules for going on do not know the number

    def __init__(self):
        self.statements = FirstStatements()
        self.errors = []
        self.skipped_tokens = []
        self.skipped = []    # ends of the tokens that belong to no statement
        self.refused_arrows = set()    # see parenthesized_arrow_head
        self.incomplete_module_indicator = False
        self.has_jsx = False

    def record(self, error):
        """An error of the grammar's own recoveries, which are not known to be exact."""
        if error.code not in EXACT_CODES and error.code != 18029:    # a private name in a declaration, which is read as a name
            raise InexactFirstPass(str(error), error)
        self.report(error)

    def name(self, error):
        if self.named is None or self.named.offset != error.offset:
            self.named = error

    def report(self, error, certain=False):
        if self.named is not None and self.named.offset == error.offset:
            error = self.named
        # The compiler reports nothing at the position of its last diagnostic.
        if self.errors and self.errors[-1].offset == error.offset:
            return
        if self.statements.follower is not None:
            self.statements.follower.reported(error, certain, self.statement_start())
        self.errors.append(error)

    def statement_start(self):
        """Where the statement of the file that is being read starts, with what is before its first token."""
        stack = self.grammar.parser.symstack
        first = getattr(stack[3], "span_start", None) if len(stack) > 3 else None
        before = bisect_right(self.skipped, first) if first is not None else len(self.skipped)
        return max([statement["range"][1] for statement in self.statements[-1:]] + self.skipped[max(before - 1, 0):before], default=0)


class FirstDiagnostic(FirstPass):
    """``region`` tells whether the statement after an offset is parsed on its own, as reparseTopLevelAwait does."""

    def __init__(self, region=None):
        super().__init__()
        self.region = region

    target = None    # the place of the error that has no number yet

    def name(self, error):
        if self.target is not None and error.offset != self.target and error.length:
            super().name(error)    # it counts if this token is refused
        else:
            raise FirstReported(error, True)

    def report(self, error, certain=False):
        raise FirstReported(error, certain)


def diagnostic(offset, reason, *, code, length):
    """An error without its line, which is counted only for the one diagnostic that is finally raised."""
    return SourceSyntaxError(offset, reason, code=code, length=length)


def single_statement_code(code, word):
    """The number where a statement that belongs to no list cannot start: the compiler reads an expression there."""
    if code != 1128:
        return code
    return 1005 if word == "=>" else 1434 if word in MODIFIERS_ONLY else 1109


def ends_operand(kind, value, source, end):
    """Whether the compiler cannot start an operand with this raw token."""
    if kind in _ENDS_OPERAND:
        return value != "/="
    if is_binary_operator(kind, value):
        return True
    if kind == "RESERVED":
        return value == "enum"
    # import starts one only as a call or a meta property.
    return kind == "IMPORT" and source[first_token(source, end):][:1] not in {"(", "<", "."}


def is_binary_operator(kind, value):
    return kind in _BINARY or (kind in {"RELATION", "SHIFT"} and (value[0] != "<" or value == "<="))


def ends_expression(kind, value, previous):
    """Whether a complete expression cannot go on with this raw token, if the grammar does not accept it either."""
    return (kind in _ENDS_EXPRESSION or (kind == "DIVIDE" and previous is not None and previous.type == "RBRACE") or kind == "LET" or (kind == "IDENTIFIER" and value not in {"as", "satisfies"})
            or kind == "RESERVED"    # in the module goal the words that are only reserved in strict code too
            # Elsewhere the grammar has further kinds for these two.
            or (kind in {"LPAREN", "LBRACKET"} and previous is not None and (
                previous.type.startswith("POST_") or getattr(previous, "missing_identifier", False))))


def starts_statement(kind, value):
    return kind not in _NO_STATEMENT and kind not in {"RBRACE", "END"} and (kind != "COMPOUND_ASSIGN" or value == "/=")


def _brackets():
    """What a kind of symbol means for open_lists."""
    found = {}
    found.update(dict.fromkeys(("LPAREN", *_PARAMETERS), "parenthesis"))
    found["LBRACKET"] = "bracket"
    found.update(dict.fromkeys(("OBJECT_OPEN", "LBRACE", *_FUNCTION_BODIES), "brace"))
    found.update(dict.fromkeys(("RPAREN", "RBRACKET", "RBRACE"), "close"))
    found.update(dict.fromkeys(("ARROW", "ASYNC_ARROW"), "arrow"))
    found.update(dict.fromkeys(_DECLARATORS, "declarators"))
    found.update(dict.fromkeys(("CASE", "DEFAULT"), "clause"))
    found.update(dict.fromkeys(("BIND_OBJECT", "BIND_ARRAY", "TS_OBJECT", "TYPE_LT", "CALL_TYPE_LT"), "other"))
    found.update(dict.fromkeys(("EXTENDS", "IMPLEMENTS"), "heritage"))
    return found


class _Openers(dict):
    def __missing__(self, kind):
        meaning = self[kind] = "other" if kind.endswith("_OPEN") else None
        return meaning


_OPENERS = _Openers(_brackets())


def open_lists(stack):
    """The compiler's parsing contexts around a point, from the innermost: the lists that a token may belong to."""
    found = []
    openers = _OPENERS
    if stack.__class__ is not list:
        stack = list(stack)
    for index, kind in enumerate(stack):
        meaning = openers[kind]
        if meaning is None:
            continue
        if meaning == "parenthesis":
            found.append("parenthesis" if kind == "LPAREN" and stack[index - 1] not in CALLEES else "arguments")
        elif meaning == "bracket":
            before = stack[index - 1] if stack[index - 1] != "MULTIPLY" or stack[index - 2] not in _MEMBER_STARTS else "class_elements"
            # A computed name is no list.
            computed = before in _MEMBER_STARTS and (before != "COMMA" or stack[index - 2] == "properties")
            found.append("index" if before in CALLEES or computed else "array")
        elif meaning == "brace":
            following = stack[index + 1] if index + 1 < len(stack) else "body"
            found.append("object" if kind == "OBJECT_OPEN" else
                         "block" if following in {"body", "module_items", "function_scope"} else
                         "class" if following == "class_elements" else "other")
        elif meaning == "close":
            while found and found.pop() in {"declarators", "clause", "heritage"}:
                pass
        elif meaning == "arrow":
            # The parenthesis after the parameters has been reduced with them.
            if stack[index - 1] in {"formal_list", "return_annotation"} and found[-1:] == ["arguments"]:
                found.pop()
        else:
            found.append(meaning)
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
        self.arrow_ends = {}
        self.shifts, self.low_stacks, self.kinds_known = {}, {}, False
        self.class_count = self.arrow_openings = None
        self.known_stack, self.known_kinds, self.kind_counts = [], [], {}    # see stack_kinds
        self.upcoming_token = lambda: None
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
        cooked = ""
        if kind == "STRING":
            try:
                _, cooked = read_string(self.source[start:error.offset] + self.source[start], 0, False, SourceSyntaxError)
            except SourceSyntaxError:
                pass    # an escape at the end; the string has an error in every reading
        token = LexToken()
        token.type, token.value, token.cooked = kind, self.source[start:error.offset], cooked
        token.lexer, token.lexpos, token.end_pos, token.lineno = self.lexer, start, error.offset, self.lexer.lineno
        token.escaped, token.provisional_lexical_error = False, error
        token.quasi = {"type": "TemplateElement", "value": {"raw": "", "cooked": ""}, "tail": True, "range": [start, error.offset]}
        self.lexer.lexpos = error.offset
        error.token_start = start
        return token

    def follow_first_pass(self, parser, token, peek, upcoming):
        """Called for each token before the grammar sees it.  False skips the token."""
        self.moved(parser)
        if not getattr(token, "missing_identifier", False):
            follower = self.script_pass.statements.follower
            if follower is not None and token.lexpos > follower.deadline:
                follower.overdue(token.lexpos)
            error = token.invalid_character
            if error is not None and not getattr(token, "reported", False):
                self.script_pass.report(error)
                token.reported = True
            kind = token.type
            supplied = self.first_pass_step(parser, token, peek)
            if supplied != [] and token.type == "TEMPLATE" and hasattr(token, "provisional_lexical_error"):
                raise InexactFirstPass("an unterminated template that is scanned again")
            if supplied is None:
                if closes_substitution(token):
                    raise InexactFirstPass("a brace that the scanner has taken for the end of a substitution")
                self.script_pass.skipped_tokens.append({"type": kind, "value": token.value, "line": token.lineno, "offset": token.lexpos,
                                                        "end": token_end(token)})
                if not self.skipped_in_statement:
                    self.script_pass.skipped.append(token_end(token))
                if self.first_pass_previous is not None:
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
            elif token.invalid_character is not None:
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
                and following.type in {"COLON", "COMMA", "ASSIGN", "RPAREN"} and self.first_pass_accepts("OPTIONAL_PARAM")
                and not self.in_plain_list(parser, self.stack_before(parser, "OPTIONAL_PARAM"))):
            return    # an arrow function for the compiler
        if following.type == "ARROW":
            self.report_token(following, 1005, "expected '('")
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
        token.lexpos = token.end_pos = token_end(previous) if previous else self.script_pass.skipped[-1] if self.script_pass.skipped else 0
        token.lineno = getattr(previous, "end_line", previous.lineno) if previous else 1
        token.escaped, token.missing_identifier, token.invalid_character = False, True, None
        token.quasi = {"type": "TemplateElement", "value": {"raw": "", "cooked": ""}, "tail": True,
                       "range": [token.lexpos, token.lexpos]}
        return token

    def end_of_first_pass(self):
        """The next empty token at the end of the file, where yacc asks for one after another."""
        previous = self.first_pass_previous
        self.moved(self.parser)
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
            self.exact_end(self.parser, end)
            self.stack_kinds(self.parser)
            decorated = not _DECORATORS.isdisjoint(self.kind_counts)
            supplied = decorated and self.missing_class(self.parser, end, False) or self.missing_part(self.parser, end)
            self.first_pass_queue.extend(supplied[1:])
        last = self.parser.symstack[-1]
        if not supplied and last.type in {"DOT", "OPTIONAL"} and self.first_pass_accepts("IDENTIFIER"):
            self.script_pass.report(self.missing_property_name(last, None))
            supplied = ["IDENTIFIER"]
        closing = None
        if not supplied:
            around = open_lists([symbol.type for symbol in self.parser.symstack])
            around = around[:1] if around[:1] != ["declarators"] else around[1:2]
            closing = next((_CLOSING[context] for context in around if context in _CLOSING), None)
            if closing and self.first_pass_accepts(closing):
                self.report_token(end, 1005, "expected a closing bracket")
                supplied = [closing]
        if supplied:
            self.first_pass_ended = True
        elif (self.first_pass_ended or closing) and self.first_pass_accepts("SEMICOLON"):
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

    def moved(self, parser):
        """The stack has changed.  Its states decide what stands on it before a token, so that is kept for low stacks."""
        self.kinds_known = False
        states = parser.statestack
        if len(states) > _LOW_STACK:
            self.shifts = {}
            return
        states = tuple(states)
        shifts = self.low_stacks.get(states)
        if shifts is None:
            if len(self.low_stacks) >= _STACKS_KEPT:
                self.low_stacks.clear()
            shifts = self.low_stacks[states] = {}
        self.shifts = shifts

    def stack_before(self, parser, terminal):
        """stack_before_shift, computed once for each terminal between two tokens."""
        shifts = self.shifts
        found = shifts.get(terminal)
        if found is None:
            if parser.action[parser.statestack[-1]].get(terminal) is None:
                found = shifts[terminal] = _NOTHING
            else:
                found = shifts[terminal] = self.simulate_shift(parser, terminal, kinds=self.stack_kinds(parser))
        return found

    def stack_kinds(self, parser):
        """The kinds of the symbols on the stack.  Only what has changed at its top since the last call is read again."""
        if self.kinds_known:
            return self.known_kinds
        stack, known, kinds = parser.symstack, self.known_stack, self.known_kinds
        same = min(len(stack), len(known))
        while same and known[same - 1] is not stack[same - 1]:
            same -= 1
        counts = self.kind_counts
        if same < len(known):
            for kind in kinds[same:]:
                if counts[kind] == 1:
                    del counts[kind]
                else:
                    counts[kind] -= 1
            del known[same:]
            del kinds[same:]
        if same < len(stack):
            known.extend(stack[same:])
            for symbol in stack[same:]:
                kinds.append(symbol.type)
                counts[symbol.type] = counts.get(symbol.type, 0) + 1
        self.kinds_known = True
        return kinds

    def lists_now(self):
        """open_lists of the stack at any moment."""
        self.kinds_known = False
        kinds = self.stack_kinds(self.parser)
        return open_lists(kinds) if any(_OPENERS[kind] for kind in self.kind_counts) else []

    def lists_before(self, parser, terminal):
        """open_lists of stack_before, without looking at a long stack that opens none."""
        self.stack_kinds(parser)
        return open_lists(self.stack_before(parser, terminal)) if any(_OPENERS[kind] for kind in self.kind_counts) else []

    def first_pass_accepts(self, kind):
        if self.shifts.get(kind) is None and len(self.parser.statestack) > _LOW_STACK:
            return accepts_lookahead(self.parser, kind)    # without a copy of the stack
        return bool(self.stack_before(self.parser, kind))

    def first_pass_continues(self, kind, offset):
        """Whether the expression goes on with this token.  Nothing attaches to the missing arm of a conditional or to "a?."."""
        return self.first_pass_accepts(kind) and not self.detached(kind, offset)

    def detached(self, kind, offset):
        return (offset == self.missing_arm and getattr(self.first_pass_previous, "missing_identifier", False)
                and self.first_pass_previous.type == "IDENTIFIER"
                and kind in {"ASSIGN", "COMPOUND_ASSIGN", "LPAREN", "LBRACKET", "DOT", "OPTIONAL"})

    def report_token(self, token, code, reason, certain=False):
        length = 1 if token.value[:1] in {"}", ">"} else token_end(token) - token.lexpos
        self.script_pass.report(diagnostic(token.lexpos, reason, code=code, length=length), certain)

    def before_arrow(self, parser, token):
        """Whether an arrow function can stand where the last open parenthesis does; ``token`` stands inside of it."""
        stack = parser.symstack
        index = next(index for index in range(len(stack) - 1, 0, -1) if stack[index].type == "LPAREN")
        before = stack[index - 1].type
        if before == "QUESTION":
            # In the first arm of a conditional an arrow function has no return type.
            return self.source[first_token(self.source, self.source.index(")", token.lexpos) + 1)] != ":"
        return before in ASSIGNMENT_STARTS or before in CALLEES and re.search(r"(?<![\w$.])async\s*\Z", self.source[max(0, stack[index].lexpos - 60):stack[index].lexpos]) is not None

    def missing_part(self, parser, token, peek=lambda: None):
        """The kinds of the empty tokens for a part of an expression that is missing before this token."""
        kind, value, previous = token.type, token.value, self.first_pass_previous
        unknown = token.invalid_character is not None
        if ((unknown or ends_operand(kind, value, self.source, token_end(token)))
                and self.first_pass_accepts("REGEXP") and self.operand_is_mandatory(parser, previous, token, unknown)):
            if kind == "CONST" and parser.symstack[-1].type == "LPAREN" and _HEADS.isdisjoint(
                    symbol.type for symbol in parser.symstack[-3:-1]) and parser.symstack[-2].type not in _OPERATORS:
                following = peek()
                if following is not None and following.type in {"IDENTIFIER", "LET"} and following.value != "as":
                    self.report_token(token, 1359, "a reserved word as the name of a parameter")
                    raise InexactFirstPass("an arrow function without its arrow")
            if kind == "COMMA" and self.type_argument(token):
                self.refuse(token, 1110)
            if kind != "ARROW" and parser.symstack[-1].type in {"LPAREN", "COMMA"} or [
                    symbol.type for symbol in parser.symstack[-2:]] == ["object_key", "COLON"]:
                pattern = self.pattern_context(parser.symstack, token)
                if pattern and parser.symstack[-1].type == "COLON":
                    self.refuse(token, 1359 if self.reserved_word(token) else 1003)
                if pattern and not (kind == "COMMA" and "LBRACKET" in [symbol.type for symbol in parser.symstack[-3:]]) and not self.starts_parameter(token):
                    self.refuse_parameter(token)
            if kind == "ARROW" and previous.type not in _OPERATORS:
                self.report_token(token, 1005, "expected '('")
                if not self.first_pass_accepts("ARROW_PARAMS"):
                    raise InexactFirstPass("an arrow function without its parameter")
                return ["ARROW_PARAMS", "RPAREN"]
            if kind == "RBRACKET" and previous.type == "LBRACKET":
                if parser.symstack[-2].type in CALLEES:
                    self.script_pass.report(diagnostic(token_end(previous), "element access requires an argument", code=1011, length=0))
                    return ["IDENTIFIER"]
                if "class" in open_lists(self.stack_kinds(parser))[1:2]:
                    raise InexactFirstPass("an index signature without its parameter")
            if kind == "END":
                # The end of the file is reported before its trivia.
                at = token_end(previous)
                self.script_pass.report(diagnostic(at, "expression expected", code=1109, length=0))
            else:
                self.report_token(token, 1109, "expression expected")
            # The grammar must not take "(name ?" for a parameter.
            return ["NULL" if kind == "QUESTION" else "IDENTIFIER"]
        if previous.type in {"INCREMENT", "DECREMENT"} and parser.symstack[-1] is previous and not unknown and (
                kind in _NO_UPDATE_OPERAND or value == "<" or value == "await" and not getattr(token, "escaped", False) and self.in_default_export(parser)):
            self.report_token(token, 1109, "expression expected")
            return ["IDENTIFIER"]
        if (unknown or kind in _ENDS_TYPE) and [symbol.type for symbol in parser.symstack[-2:]] == ["binding", "COLON"] and self.first_pass_accepts("IDENTIFIER"):
            self.report_token(token, 1110, "type expected")
            return ["IDENTIFIER"]
        if (unknown or kind in _ENDS_TYPE) and parser.symstack[-1].type in {"TS_AS", "SATISFIES"} and self.first_pass_accepts("IDENTIFIER"):
            self.report_token(token, 1110, "type expected")
            return ["IDENTIFIER"]
        if unknown or kind in _ENDS_TYPE or kind in {"NUMBER", "STRING"} or kind == "IDENTIFIER" and value != "is":
            if parser.symstack[-1].type == "ASSERT_LT" and (unknown or kind in _ENDS_TYPE):
                self.report_token(token, 1110, "type expected")
                return ["IDENTIFIER"]
            if self.stack_before(parser, "TYPE_GT")[-2:] == ["ASSERT_LT", "ts_type"] and (unknown or not self.first_pass_accepts(kind)):
                self.report_token(token, 1005, "expected '>'")
                return ["TYPE_GT"]
        closing = closes_substitution(token)
        if not (unknown or closing or kind in {"END", "SEMICOLON", "COMMA", "RBRACE"} or self.ends_expression(parser, kind, value, previous)
                or self.detached(kind, token.lexpos)):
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
        if self.stack_before(parser, "COLON")[-2:] == ["CASE", "expression"]:
            self.report_token(token, 1005, "expected ':'")
            return ["COLON"]
        stack = self.stack_before(parser, "RPAREN")
        if stack[-2:] in (["LPAREN", "cover_items"], ["LPAREN", "expression"]) or (
                stack[-2:-1] in (["IN"], ["OF"]) and stack[-1] in {"expression", "assignment"} and "LPAREN" in stack[-4:-2]):
            self.report_token(token, 1005, "expected ')'")
            opening = next(symbol.lexpos for symbol in reversed(parser.symstack) if symbol.type == "LPAREN")
            if kind == "IDENTIFIER" and _REST_OF_PARAMETERS.match(self.source, token.lexpos) and (
                    parser.symstack[-1].type != "expression" and self.starts_parameters(opening)
                    and self.before_arrow(parser, token)):
                self.script_pass.arrow_head = opening
                raise InexactFirstPass("an arrow function with a missing comma")
            return ["RPAREN"]
        stack = self.stack_before(parser, "RBRACKET")
        if stack[-2:-1] == ["LBRACKET"] and stack[-1] in {"expression", "assignment"}:
            self.report_token(token, 1005, "expected ']'")
            return ["RBRACKET"]
        for tail in ("TEMPLATE_TAIL", "UNTAGGED_TEMPLATE_TAIL"):
            if self.stack_before(parser, tail)[-1:] in (["template_span"], ["untagged_template_span"]):
                self.report_token(token, 1005, "expected '}'")
                return [tail]
        return []

    def operand_is_mandatory(self, parser, previous, token, unknown):
        stack, kind, value = parser.symstack, token.type, token.value
        if previous is None:
            return False
        binary = not unknown and is_binary_operator(kind, value)
        if self.first_pass_accepts("EMPTY_SEMI"):
            # The body of an if, a loop or a label is an expression statement without its expression.
            return not self.at_statement(parser) and (
                unknown or binary or not starts_statement(kind, value))
        # The word before can also be the name of a parameter ("async function f(await) {}").
        if previous.type in NEEDS_OPERAND and (previous.type != "AWAIT" or stack[-1].type == "AWAIT"):
            return True
        if stack[-1] is previous and previous.type in {"RETURN_STMT", "THROW"}:
            return not self.new_line(token) and kind not in {"SEMICOLON", "RBRACE", "END"}
        if stack[-1].type == "LPAREN":
            if stack[-2].type in CALLEES:
                # An argument list skips other tokens, but takes a binary operator as an element.
                return binary
            # "(..." starts an arrow function whatever follows.
            in_loop = not {"FOR", "async_for"}.isdisjoint({stack[-2].type, stack[-3].type})
            return kind not in ({"ELLIPSIS", "VAR", "CONST", "SEMICOLON"} if in_loop else {"ELLIPSIS"}) or kind == "ELLIPSIS" and self.no_parameters(stack[-2], stack[-1])
        if stack[-1].type in {"LBRACKET", "COMMA"}:
            if stack[-1].type == "LBRACKET" and not self.first_pass_accepts("RBRACKET"):
                return True
            if stack[-1].type == "COMMA" and (stack[-2].type in {"assignment", "sequence", "expression"}
                                              or (stack[-2].type == "cover_items" and (kind != "RPAREN" or self.no_parameters(stack[-4], stack[-3], token)))):
                return kind != "ELLIPSIS" or stack[-2].type == "cover_items" and self.no_parameters(stack[-4], stack[-3])
            return binary
        if stack[-1].type == "TYPE_GT":
            return True    # after the type of an angle assertion
        if stack[-1].type == "QUESTION":
            # "(name ?" and one of these tokens start an arrow function whatever follows.
            return not (kind in {"COLON", "COMMA", "ASSIGN", "RPAREN"} and stack[-3].type in {"LPAREN", "COMMA", "ARROW_PARAMS"})
        return stack[-1].type == "COLON" and len(stack) > 3 and (stack[-3].type == "QUESTION" or stack[-2].type == "object_key")

    def no_parameters(self, before, opening, closing=None):
        """Whether the parenthesis at a symbol cannot start an arrow function because of what stands before it or behind its end."""
        if before.type not in ASSIGNMENT_STARTS or before.type in _OPERATORS:
            return True
        if closing is None:
            return not self.brace_follows(opening.lexpos) and not self.arrow_follows(opening.lexpos)
        behind = first_token(self.source, token_end(closing))
        if self.source[behind:behind + 1] != ":":
            return self.source[behind:behind + 1] != "{" and self.source[behind:behind + 2] != "=>"
        colon = copy(closing)
        colon.type, colon.value, colon.lexpos, colon.end_pos = "COLON", ":", behind, behind + 1
        return self.type_end(colon) not in {"ARROW", "LBRACE", "OBJECT_OPEN"}

    skipped_in_statement = False

    def first_pass_step(self, parser, token, peek):
        """What the compiler does at this token: the kinds of empty tokens to supply first ([] for none), None to skip it."""
        self.upcoming_token = peek
        kind, value, previous = token.type, token.value, self.first_pass_previous
        if kind.startswith("JSX"):
            return []
        unknown = token.invalid_character is not None
        if kind == "NUMBER" and value[0] == "." and self.source[token.lexpos - 1:token.lexpos] == "_":
            raise InexactFirstPass("a separator before a fraction")
        if value == "#":
            if previous is not None and previous.type == "AWAIT":
                raise InexactFirstPass("a private name without its name")
            # The scanner gives a private name without a name, which is an operand for the parser.
            token.type, token.invalid_character, unknown = "IDENTIFIER" if self.first_pass_accepts("REGEXP") else "PRIVATE_NAME", None, False
            kind = token.type
        if previous is not None and previous.value == "await" and (
                unknown and previous.type == "AWAIT" or kind == "PRIVATE_NAME"):
            raise InexactFirstPass("await before a token that decides what it is")
        self.skipped_in_statement = True
        if value == "@" and parser.symstack[-1].type in {"ARROW", "ASYNC_ARROW"}:
            raise InexactFirstPass("a body without its brace")    # a decorator starts a statement there
        if value == "@" and self.repeated_decorator(parser, peek):
            return None
        if kind == "COLON" and not unknown and self.stack_before(parser, "COLON")[-1:] == ["chain"] and self.in_plain_list(
                parser, self.stack_before(parser, "COLON")):
            self.report_token(token, 1005, "expected ','")
            return ["COMMA"]
        if self.semicolon_as_comma:
            self.semicolon_as_comma = False
            return None
        if self.broken_declarators:
            return self.next_declarator(token, unknown)
        if kind == "LBRACE" and previous is not None and not self.first_pass_accepts(kind):
            for arrow in ("ARROW", "ASYNC_ARROW"):
                if self.stack_before(parser, arrow)[-1:] and self.stack_before(parser, arrow)[-1] in _ARROW_HEADS:
                    self.report_token(token, 1005, "expected '=>'")
                    return [arrow]
        if value == "of" and kind == "IDENTIFIER" and self.first_pass_accepts("OF") and not self.first_pass_accepts(kind):
            return []    # the head of a loop
        if kind == "EXTENDS" and self.first_pass_accepts("CONDITIONAL_EXTENDS"):
            return []    # a conditional type
        if kind == "EXTENDS" and parser.symstack[-1].type not in _OPERATORS and any(symbol.type == "RELATION" for symbol in parser.symstack[-6:]):
            raise InexactFirstPass("perhaps type arguments")
        if previous is not None and kind != "END":
            self.exact_number(parser, token, unknown)
        if self.stack_before(parser, "EMPTY_SEMI")[-1:] == ["class_elements"]:
            if not unknown and kind not in _NO_MEMBER:
                return []    # the grammar accepts the start of a member or gives up
            if kind == "ASSIGN" and not unknown and self.follows_block(parser):
                self.report_token(token, 2809, "an assignment to a block", certain=True)
                return None
            self.report_token(token, 1068, "class member expected")
            return ["RBRACE"] if self.belongs_outside(parser, "RBRACE", token, unknown) else None
        if (parser.symstack[-1] is previous and parser.symstack[-2].type == "class_elements" and previous.type == "IDENTIFIER"
                and (unknown or kind in _NO_MEMBER - {"COLON", "QUESTION", "ASSIGN", "SEMICOLON", "END"}) and not self.new_line(token)
                and previous.value not in KEYWORDS):
            self.report_missing_semicolon(token, previous, unknown, "class_elements")
            return ["SEMICOLON"]
        if (previous is not None and previous.type in {"RBRACKET", "STRING", "NUMBER"} and self.stack_before(parser, "SEMICOLON")[-1:] == ["class_element_key"]
                and (unknown or kind not in {"SEMICOLON", "RBRACE", "LPAREN", "NOT", "QUESTION", "COLON", "ASSIGN", "END"} and value != "<" and not self.first_pass_accepts(kind))):
            self.report_end_of_property(token)
            return ["SEMICOLON"]
        if kind == "ASSIGN" and not unknown and parser.symstack[-1].type == "RBRACE" and not self.at_statement(parser) and self.follows_block(parser):
            self.report_token(token, 2809, "an assignment to a block", certain=True)
            raise InexactFirstPass("an assignment to the body of a function")
        if previous is not None and not unknown and kind != "END" and not self.first_pass_accepts(kind):
            for opening, before in (("ENUM_OPEN", "identifier"), ("LBRACE", "heritage")):
                # Not behind the class that is extended: that is a list, which goes on in its own way.
                if self.stack_before(parser, opening)[-1:] == [before] and kind != "LBRACE" and value not in {"extends", "implements", "<"} and (
                        parser.symstack[-1] is previous and parser.symstack[-2].type in {"TS_ENUM", "DECL_CLASS", "CLASS"}
                        or parser.symstack[-1].type in {"DECL_CLASS", "CLASS"} and value != "await"):
                    self.report_token(token, 1005, "expected '{'")
                    return [opening, "RBRACE"]
            if self.stack_before(parser, "COMMA")[-1:] in (["export_names"], ["import_names"]) and re.match(r"[\w$\\]", value) and (
                    kind != "NUMBER" and value not in {"as", "from"}):
                self.report_token(token, 1005, "expected ','")
                return ["COMMA"]
        self.stack_kinds(parser)
        around = self.kind_counts
        for words, rule in ((_DECORATORS, self.missing_class), (_HEADERS, self.missing_header), (_PATTERNS, self.pattern_element)):
            supplied = [] if words.isdisjoint(around) else rule(parser, token, unknown)
            if supplied != []:
                return supplied
        if self.at_statement(parser):
            self.skipped_in_statement = False
            return self.statement_start(parser, token, unknown, peek)
        if previous is None:
            return []
        supplied = (self.missing_part(parser, token, peek) or self.missing_name(parser, token, unknown, peek)
                    or self.missing_value(parser, token, unknown))
        if supplied:
            return supplied
        if (self.first_pass_accepts("REGEXP") or parser.symstack[-1].type == "OBJECT_OPEN"
                or [symbol.type for symbol in parser.symstack[-2:]] == ["properties", "COMMA"]):
            return self.list_element(parser, token, unknown)
        if parser.symstack[-1].type == "COMMA" or parser.symstack[-1].type in _DECLARATORS and (
                parser.symstack[-1].type != "LET" or parser.symstack[-2].type not in _BEFORE_NAMES):
            if unknown:
                raise InexactFirstPass("invalid character")
            return []
        # A bare binding goes on with fewer tokens than an expression.
        bare = self.stack_before(parser, "ASSIGN")[-1:] == ["binding"] or kind in _ENDS_TYPE and self.stack_before(parser, "ASSIGN")[-1:] == ["annotated_binding"]
        ending = self.stack_before(parser, "SEMICOLON")[-2:] or [None, None]
        declaration = ending[1] in {"lexical_declaration", "variable_declaration"}
        if not unknown:
            if self.first_pass_continues(kind, token.lexpos):
                return []
            name_only = kind != "NOT" and self.stack_before(parser, "COLON")[-1:] == ["object_key"]
            if not (kind in {"SEMICOLON", "RBRACE"} or self.ends_expression(parser, kind, value, previous) or self.detached(kind, token.lexpos)
                    or (name_only and (is_binary_operator(kind, value) or kind in {"DIVIDE", "PLUS", "MINUS", "DOT"}))
                    or (declaration and bare and kind not in {"NOT", "OPTIONAL"})
                    or kind in {"LPAREN", "LBRACKET", "DOT", "OPTIONAL"} and self.stack_before(parser, "COMMA")[-1:] == ["parameters"] and not self.in_type(parser)):
                return []
        if kind == "LPAREN" and self.stack_before(parser, "COLON")[-1:] == ["object_key"]:
            return []    # a method
        before_comma = self.stack_before(parser, "COMMA")[-1:]
        if before_comma and before_comma[0] in {"arguments", "array_element", "properties", "binding_props", "binding_element"}:
            self.report_token(token, 1005, "expected ','")
            if value == "await" and before_comma[0].startswith("binding"):
                raise InexactFirstPass("a name that the statement only declares")
            self.semicolon_as_comma = kind == "SEMICOLON" and before_comma[0] == "properties" and not self.new_line(token)
            return ["COMMA"]
        if before_comma == ["parameters"] and (kind not in {"IDENTIFIER", "EXTENDS"} or not self.in_type(parser)):
            self.report_token(token, 1005, "expected ','")
            raise InexactFirstPass("a parameter list without its comma")
        if kind == "RBRACE" and ending[1] in {"expression", "lexical_declaration", "variable_declaration"}:
            around = open_lists(self.stack_before(parser, "SEMICOLON"))
            return [] if set(around) & {"block", "object", "other"} else ["SEMICOLON"]
        if ending[1] is None or kind in {"SEMICOLON", "RBRACE"}:
            return []
        if ending[0] == "FIELD_ASSIGN":
            self.report_end_of_property(token)
            return ["SEMICOLON"]
        if self.new_line(token) and not unknown:
            # Another line break is handled by the grammar.
            starts_none = kind in _NO_STATEMENT or kind in {"CATCH", "FINALLY"} or is_binary_operator(kind, value) or value in MODIFIERS_ONLY and not getattr(token, "escaped", False) and self.modifies_nothing(token, peek)
            return ["SEMICOLON"] if starts_none and (ending[1] == "expression" or declaration) else []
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
        if [symbol.type for symbol in parser.symstack[-2:-1]] in (["BREAK_STMT"], ["CONTINUE_STMT"]) and self.first_pass_accepts("SEMICOLON"):
            if not self.new_line(token):
                self.report_token(token, 1005, "expected ';'")
            return ["SEMICOLON"]
        if ending[1] == "from_source" and value in {"with", "assert"}:
            return []
        if ending[1] == "from_source" or ending[1] == "assignment" and "EXPORT" in self.stack_before(parser, "SEMICOLON")[-3:-1]:
            if not self.new_line(token):
                self.report_token(token, 1005, "expected ';'")
            return ["SEMICOLON"]
        if ending[1] != "expression" or ending[0] not in {"module_items", "body", "RPAREN", "ELSE", "DO", "COLON", "THROW"}:
            return []
        if kind == "LBRACE" and self.missing_arrow_error(parser, token, previous):
            raise InexactFirstPass("an arrow function without its arrow")
        if ending[0] == "THROW" and previous.type == "IDENTIFIER" and parser.symstack[-2].type == "THROW":
            raise InexactFirstPass("a name after throw")
        if not self.new_line(token):
            self.report_missing_semicolon(token, previous, unknown, ending[0])
        return ["SEMICOLON"]

    @staticmethod
    def ends_expression(parser, kind, value, previous):
        """ends_expression, or whatever stands behind the body of an arrow function."""
        if previous is not None and previous.type == "RBRACE" and parser.symstack[-1] is previous:
            kinds = [symbol.type for symbol in parser.symstack[-5:]]
            opening = next((index for index in range(len(kinds) - 2, 0, -1) if kinds[index] in {"FN_OPEN", "ASYNC_OPEN"}), 0)
            if opening and kinds[opening - 1] in {"ARROW", "ASYNC_ARROW"}:
                return True
        if kind in {"INCREMENT", "DECREMENT"}:
            return not accepts_lookahead(parser, kind) and not accepts_lookahead(parser, "POST_" + kind)
        if kind in {"DOT", "NOT", "OPTIONAL"} and previous is not None and (
                previous.type.startswith("POST_") or kind != "NOT" and parser.symstack[-1] is previous and parser.symstack[-2].type in {"INCREMENT", "DECREMENT"}):
            return True    # an update has no members
        return ends_expression(kind, value, previous)

    @staticmethod
    def in_default_export(parser):
        """Whether the token stands in the expression of "export default", where await is an operator."""
        stack = parser.symstack
        for index in range(len(stack) - 1, 1, -1):
            kind = stack[index].type
            if kind in _FUNCTION_BODIES or kind in _PARAMETERS or kind in {"ARROW", "FIELD_ASSIGN", "body"}:
                return False
            if kind == "DEFAULT":
                return stack[index - 1].type == "EXPORT"
        return False

    def repeated_decorator(self, parser, peek):
        """Whether an "@" in a row of many changes nothing: "@@@ /" is a decorator in a decorator in a decorator, all without their class.

        A regular expression such as /@{3}@@@.../ can hold hundreds of them, and each step looks at the whole stack.
        """
        if [symbol.type for symbol in parser.symstack[-_DECORATORS_KEPT:]] != ["EXPR_AT"] * _DECORATORS_KEPT:
            return False
        following = peek()
        if self.class_count is None:
            self.class_count = self.source.count("class")
        # Each class ends one of the decorators.
        return following is not None and following.value == "@" and self.class_count < _DECORATORS_KEPT

    def in_plain_list(self, parser, kinds):
        """Whether an element of an array or an argument stands at the top of the stack, which is no parameter of an arrow function."""
        stack = parser.symstack
        index = len(kinds) - 2
        while index and kinds[index] in {"COMMA", "arguments"}:
            index -= 1
        if kinds[index] == "LBRACKET" or index > 1 and kinds[index] == "array_items":
            return True
        if kinds[index] != "LPAREN" or stack[index - 1].type not in CALLEES:
            return False
        before = self.source[max(0, stack[index].lexpos - 100):stack[index].lexpos]
        generic = re.search(r"(?<![\w$.])async[ \t]*(<.*)?\Z", before, re.S)
        # In JSX one plain type parameter starts no arrow function.
        return generic is None or generic[1] is not None and not self.allow_angle_assertions and re.fullmatch(r"<\s*[\w$]+\s*>\s*", generic[1]) is not None

    def report_end_of_property(self, token):
        if not self.new_line(token):
            self.report_token(token, 1436 if token.type == "AT" else 1005, "expected ';'")

    def refuse(self, token, code):
        """Give the number of the diagnostic at this token.  The rules that go on after it follow, if there are any."""
        length = 1 if token.value[:1] in {"}", ">"} else token_end(token) - token.lexpos
        self.script_pass.name(diagnostic(token.lexpos, "unexpected token", code=code, length=length))

    def reserved_word(self, token):
        return token.type != "STRING" and not getattr(token, "escaped", False) and (token.value in self.keywords or token.value == "enum")

    def exact_number(self, parser, token, unknown):
        """Places where one kind of token is mandatory, or where a list has its own diagnostic for a wrong element."""
        stack, kind, previous = parser.symstack, token.type, self.first_pass_previous
        last = stack[-1].type
        if unknown:
            return
        name = 1359 if self.reserved_word(token) else 1003
        if last == "MULTIPLY" and stack[-2].type in {"EXPORT", "EXPORT_TYPE", "IMPORT"} and not self.first_pass_accepts(kind) and token.value not in {"as", "from"}:
            self.refuse(token, 1005)
        if last == "FUNCTION" and stack[-2].type != "DECL_ASYNC" and not self.first_pass_accepts(kind) and kind != "LPAREN" and token.value not in {"*", "<"}:
            self.refuse(token, 1005)
        if last in _BINDINGS and not self.first_pass_accepts(kind) and kind not in _BINDING_START and (
                name == 1359 or kind == "NUMBER" or not re.match(r"[\w$\\]", token.value)):
            if last == "AS" and [symbol.type for symbol in stack[-3:-1]] != ["IMPORT", "MULTIPLY"]:
                return
            if last == "MULTIPLY" and stack[-2].type not in _FUNCTION_HEADS and stack[-3].type not in _FUNCTION_HEADS:
                return
            if last == "FUNCTION" and stack[-2].type != "DECL_ASYNC":
                return
            if last in {"BREAK_STMT", "CONTINUE_STMT"} and (self.new_line(token) or kind in {"SEMICOLON", "RBRACE"}):
                return
            if last in {"CONST", "VAR", "LET"}:
                if self.stack_before(parser, "COLON")[-1:] == ["object_key"]:
                    return    # the name of a property
                if last == "LET" and stack[-2].type != "EXPORT" or token.value == "enum":
                    return
                if self.new_line(token) or kind in {"SEMICOLON", "RBRACE"}:
                    return
                if is_binary_operator(kind, token.value) and kind != "IN" or kind == "DIVIDE":
                    return    # for the compiler it starts the next statement, which can be parsed again
                name = 1005 if kind in {"IN", "ARROW"} else 1389 if name == 1359 else 1134
            self.refuse(token, name)
        if last == "ELLIPSIS" and (stack[-2].type in _PARAMETERS or stack[-2].type == "COMMA" and self.parameter_list(stack[:-1])) and (
                name == 1359 or not self.first_pass_accepts(kind)) and kind not in _BINDING_START:
            self.refuse(token, name)
        if last == "async_for" and kind != "LPAREN" or last == "GLOBAL" and kind != "LBRACE" and not self.new_line(token):
            self.refuse(token, 1005)
        if last == "LBRACE" and stack[-2].type in {"EXPORT", "EXPORT_TYPE"} and kind not in {"RBRACE", "STRING"} and not re.match(r"[\w$\\]", token.value) and (
                not is_binary_operator(kind, token.value)):
            self.refuse(token, 1003)
        if last == "DECL_CLASS" and self.reserved_word(token) and not self.first_pass_accepts(kind):
            self.refuse(token, 1005)
        if last in {"IMPORT", "SOURCE_IMPORT"} and self.reserved_word(token) and not self.first_pass_accepts(kind) and kind != "IMPORT":
            self.refuse(token, 1109)
        self.stack_kinds(parser)
        kinds = self.kind_counts.keys()
        if not kinds.isdisjoint({"PARAM_AT", "parameter_decorator"}) and self.stack_before(parser, "IDENTIFIER")[-1:] == ["parameter_decorator"] and (
                kind in {"COLON", "RPAREN", "ASSIGN", "COMMA", "SEMICOLON"} or self.reserved_word(token)):
            self.refuse(token, name)
        if (previous.value in _MODIFIER_WORDS and stack[-1] is previous and self.reserved_word(token) and not self.new_line(token)
                and (stack[-2].type in _PARAMETERS or stack[-2].type == "parameter_decorator" or stack[-2].type == "COMMA" and self.parameter_list(stack[:-1]))):
            self.refuse(token, 1359)
        if (not kinds.isdisjoint(_PARAMETERS | {"formals", "async_formals"}) and kind not in {"LBRACE", "COLON", "SEMICOLON", "RBRACE", "COMMA"}
                and not self.new_line(token)):
            head = self.stack_before(parser, "FN_OPEN") or self.stack_before(parser, "ASYNC_OPEN")
            if head[-1:] and not self.first_pass_accepts(kind) and head[-1] in {"formals", "return_annotation", "async_formals"}:
                typed = head[-1] == "return_annotation"
                if typed and kind not in {"NUMBER", "STRING", "ARROW", "ASSIGN", "INCREMENT", "DECREMENT", "PLUS", "MINUS"}:
                    return    # it can go on with the type
                named = [symbol for symbol in head[-6:-1] if symbol not in {"formals", "async_formals", "ts_required_params"}]
                if (named[-1:] == ["class_element_key"] and named[-2:-1] != ["CLASS_ACCESSOR"]
                        or not _FUNCTION_HEADS.isdisjoint(named[-3:]) and named[-1] in _FUNCTION_HEADS | {"identifier", "FUNCTION"}):
                    self.refuse(token, 1144)
        if (last in _PARAMETERS or last == "COMMA" and self.parameter_list(stack)) and not self.starts_parameter(token):
            self.refuse_parameter(token)
        if not kinds.isdisjoint({"EXPORT", "IMPORT"}) and self.stack_before(parser, "COMMA")[-1:] in (["export_names"], ["import_names"]) and token.value != "as" and not self.first_pass_accepts(kind):
            self.refuse(token, 1005)
        for index in range(len(stack) - 1, 0, -1) if "ENUM_OPEN" in kinds else ():
            if stack[index].type in {"RBRACE", "LBRACE", "FN_OPEN"}:
                break
            if stack[index].type == "ENUM_OPEN":
                if (last not in {"ENUM_OPEN", "COMMA"} and kind not in {"RBRACE", "COMMA"} and not open_lists([symbol.type for symbol in stack[index + 1:]])
                        and not any("TEMPLATE_" in symbol.type or symbol.type.endswith("template_span") for symbol in stack[index + 1:])
                        and self.first_pass_accepts("COMMA") and not self.first_pass_accepts(kind)
                        and (kind == "SEMICOLON" or ends_expression(kind, token.value, previous)
                             or kind != "ASSIGN" and self.first_pass_accepts("ASSIGN") and self.stack_before(parser, "ASSIGN")[-1:] == ["property_key"])):
                    self.refuse(token, 1357)
                break

    def exact_end(self, parser, end):
        """exact_number at the end of the file: a head without its parenthesis, brace or name."""
        last = parser.symstack[-1].type
        accepts = self.first_pass_accepts
        if last in _HEADS and accepts("LPAREN") or self.stack_before(parser, "LBRACE")[-1:] == ["heritage"] or accepts("ENUM_OPEN"):
            code = 1005
        elif last in {"DECL_FUNCTION", "TS_ENUM"}:
            code = 1003
        elif last in {"TS_AS", "SATISFIES", "ARROW", "ASYNC_ARROW"} or last == "DEFAULT" and parser.symstack[-2].type == "EXPORT":
            code = 1110 if last in {"TS_AS", "SATISFIES"} else 1109
            self.script_pass.name(diagnostic(token_end(self.first_pass_previous), "type or expression expected", code=code, length=0))
            return
        else:
            return
        self.script_pass.name(diagnostic(end.lexpos, "unexpected end of the file", code=code, length=0))

    @staticmethod
    def parameter_list(stack):
        """Whether a comma at the end of the stack separates parameters."""
        inside = next((symbol.type for symbol in reversed(stack[:-1]) if symbol.type not in {"parameters", "ts_parameters", "formal_items"}), None)
        return inside in _PARAMETERS

    def starts_parameter(self, token):
        kind = token.type
        if kind in {"IN", "EXPORT"}:
            following = self.upcoming_token()
            if following is not None and following.type in {"IDENTIFIER", "LET"}:
                return True    # a modifier
        return (kind in _BINDING_START or kind in {"RPAREN", "ELLIPSIS", "THIS", "AT", "ASYNC_HEAD"} or kind.startswith("CLASS_")
                or self.first_pass_accepts(kind) or kind == "RESERVED" and token.value != "enum")

    def refuse_parameter(self, token):
        if token.type == "RBRACKET":
            self.refuse(token, 1005)    # it ends the list
        if token.type in _PARAMETER_LIKE:
            self.refuse(token, 1359 if self.reserved_word(token) else 1003)
        self.refuse(token, 1390 if self.reserved_word(token) else 1138)

    def pattern_context(self, stack, token):
        """Whether the innermost list is a pattern in the parameters of an arrow function, or these parameters themselves.

        The grammar finds this out by reading the whole parenthesis, which it cannot do after an error.  The compiler tries to
        read parameters, and gives up when a list around them can take the token.
        """
        index = len(stack) - 1
        while True:
            while index and stack[index].type not in {"OBJECT_OPEN", "LBRACKET", "LPAREN"}:
                if stack[index].type not in {"COMMA", "properties", "array_items", "elisions", "arguments", "cover_items", "object_key", "COLON",
                                             "ELLIPSIS", "array_element", "property_key"}:
                    return False
                index -= 1
            if not index:
                return False
            if stack[index].type != "LPAREN":
                if stack[index].type == "LBRACKET" and stack[index - 1].type in CALLEES:
                    return False
                index -= 1
                continue
            opening = stack[index]
            if stack[index - 1].type in _HEADS or stack[index - 1].type in _OPERATORS:
                return False
            before = self.source[max(0, opening.lexpos - 100):opening.lexpos]
            generic = re.search(r"(?<![\w$.])async\s*<[^()]*>\s*$", before) is not None
            if stack[index - 1].type in CALLEES and not generic and not re.search(r"(?<![\w$.])async\s*$", before):
                return False
            if index == len(stack) - 1 and not generic:
                return False    # no parameter list starts with a token that starts no parameter
            around = open_lists([symbol.type for symbol in stack[:index]])
            end = self.arrow_follows(opening.lexpos)
            rest = self.source[token_end(token):end] if end else "("
            if not re.fullmatch(r"[\w$\s,:=.{}\[\]'\"]*", rest) or stack[-1].type != "OBJECT_OPEN" and re.match(r"\s*\d|.*[,\[]\s*\d", rest, re.S):
                return False    # the attempt can fail at a later token
            # The attempt to read a parameter fails at a token that starts one but is no name.
            own = index == len(stack) - 1 or index == len(stack) - 3 and stack[-1].type == "COMMA" and stack[-2].type in {"cover_items", "arguments"}
            return not (own and token.type in _PARAMETER_LIKE) and not self.list_takes(around, token, False)

    def arrow_follows(self, opening):
        """The end of the parenthesis that starts here if "=>" or a brace follows it for certain, otherwise 0."""
        if opening not in self.arrow_ends:
            # Only the parentheses count: the brackets inside can be the error.
            depth, found = 0, 0
            for match in _BRACKETS.finditer(self.source, opening, opening + 2000):
                text = match[0]
                if text in "'\"`/":
                    break
                depth += (text == "(") - (text == ")")
                if depth == 0:
                    found = re.compile(r"\s*(?:=>|\{|:[^=;{}()]*=>)").match(self.source, match.end())
                    found = match.start() if found else 0
                    break
            self.arrow_ends[opening] = found
        return self.arrow_ends[opening]

    def starts_parameters(self, opening):
        """Whether the parenthesis here can start the parameters of an arrow function, by its first tokens."""
        return re.compile(r"\(\s*(?:[{\[]|[\w$]+\s*[,=)])").match(self.source, opening) is not None

    def brace_follows(self, opening, *, generic=False):
        """Whether the parenthesis here (behind type parameters) can be the parameters of an arrow function that lacks its arrow."""
        if generic:
            types = re.compile(r"<[^(){};]*>\s*(?=\()").match(self.source, opening)
            if types is None:
                return False
            opening = types.end()
        depth, position = 0, opening
        while (match := _BRACKETS.search(self.source, position, opening + 2000)) is not None:
            text, position = match[0], match.end()
            if text in "'\"`/":
                # Not certain.  Behind an await only the division counts, which the ordinary grammar does not read there.
                if text != "/" or self.exact_first_pass:
                    return True
                if _BEFORE_REGEXP.search(self.source, 0 if match.start() < 60 else match.start() - 60, match.start()):
                    literal = _LITERAL.match(self.source, match.start())
                    if literal is None:
                        return True
                    position = literal.end()
                continue
            depth += (text == "(") - (text == ")")
            if depth == 0:
                following = first_token(self.source, match.end())
                return self.source[following:following + 1] in {"{", ":"}
        return True

    def type_argument(self, token):
        """Whether a comma stands in type arguments of a call: the text up to the "<" and from the ">" on decides."""
        before = re.search(r"[\w$]\s*<[\w\s,.$|&\[\]]*$", self.source[max(0, token.lexpos - 200):token.lexpos])
        if before is None:
            return False
        depth = 1
        for match in re.compile(r"[<>]|=>|[^\w\s,.$|&\[\]<>]").finditer(self.source, token.lexpos, token.lexpos + 1000):
            depth += {"<": 1, ">": -1}.get(match[0], 0)
            if not depth:
                return re.compile(r"\s*(?:[(`;,)\]:]|$)").match(self.source, match.end()) is not None
            if match[0] not in "<>":
                return False
        return False

    def statement_start(self, parser, token, unknown, peek):
        kind, value = token.type, token.value
        if not unknown and is_binary_operator(kind, value):
            self.report_token(token, 1109, "expression expected")
            return ["IDENTIFIER"]
        if not unknown and kind in {"CATCH", "FINALLY"} and not self.first_pass_accepts(kind):
            self.report_token(token, 1005, "expected 'try'")
            return ["TRY", "LBRACE", "RBRACE"]
        declares_nothing = not unknown and not getattr(token, "escaped", False) and (
            value in MODIFIERS_ONLY and self.modifies_nothing(token, peek) or kind == "EXPORT" and not self.exports_something(token, peek))
        if not unknown and not declares_nothing and (starts_statement(kind, value) or self.first_pass_accepts(kind)):
            return []
        around = self.lists_before(parser, "EMPTY_SEMI") if self.first_pass_previous else []
        if unknown:
            if "declarators" in around and self.new_line(token):
                raise InexactFirstPass("a declarator list around the statement")
        elif declares_nothing:
            pass
        elif kind == "RBRACE" and around:
            return []
        elif set(around) - {"block"}:
            raise InexactFirstPass("a list around the statement")
        code = 2809 if kind == "ASSIGN" and not unknown and self.follows_block(parser) else 1128
        if not around:
            single = self.in_region(parser)
            code = single_statement_code(code, value) if single else 1005 if kind == "DEFAULT" and code == 1128 else code
        elif around[0] == "clause" and code == 1128:
            code = 1129
        self.report_token(token, code, "declaration or statement expected", certain=not around and BETWEEN)
        return None

    def exports_something(self, token, peek):
        """Whether a declaration or a list follows the word "export"."""
        following = peek()
        if following is None or following.value[:1] == "/":
            return False    # a regular expression, which has to be scanned before the tokens behind it
        if following.value == "type" and peek(2) is not None and peek(2).value in {"=", "*", "{", "default", "as", "@"}:
            return True
        return self.starts_modified_declaration(token, peek)

    def modifies_nothing(self, token, peek):
        """Whether a word such as "public" stands before another word that starts no declaration."""
        following = peek()
        return (following is not None and following.lineno == token.lineno and self.is_property_name_token(following)
                and following.type != "PRIVATE_NAME" and not self.starts_modified_declaration(token, peek))

    def in_region(self, parser):
        """Whether the statement that starts here is parsed on its own (see FirstDiagnostic); it belongs to no list then."""
        region = getattr(self.script_pass, "region", None)
        if region is None:
            return False
        return region(self, token_end(self.first_pass_previous) if self.first_pass_previous else 0)

    @staticmethod
    def follows_block(parser):
        stack = parser.symstack
        if len(stack) < 4 or stack[-1].type != "RBRACE":
            return False
        return ([symbol.type for symbol in stack[-3:-1]] == ["LBRACE", "body"]
                or any(symbol.type in _FUNCTION_BODIES for symbol in stack[-4:-1]))

    @staticmethod
    def in_type(parser):
        """Whether the last part of a parameter list is a type, which a word can go on with."""
        nearest = next((symbol.type for symbol in reversed(parser.symstack)
                        if symbol.type in {"ASSIGN", "COLON", "COMMA", "TYPE_ARROW", "TS_AS", "SATISFIES"} or symbol.type.endswith("_PARAMS")), None)
        return nearest in {"COLON", "TYPE_ARROW", "TS_AS", "SATISFIES"}

    def missing_header(self, parser, token, unknown):
        """The punctuation and the words of a statement that are missing between its parts."""
        kind = "unknown" if unknown else token.type
        stack = [symbol.type for symbol in parser.symstack[-4:]]
        if stack[-1] == "TRY" and kind != "LBRACE" and self.first_pass_accepts("LBRACE") and not self.first_pass_accepts("COLON"):
            self.report_token(token, 1005, "expected '{'")
            return ["LBRACE", "RBRACE", "FINALLY", "LBRACE", "RBRACE"]
        if stack[-1] == "FUNCTION" and stack[-2] in _OPERATORS and re.match(r"[\w$\\(*<]", token.value) is None and self.first_pass_accepts("FN_PARAMS"):
            self.report_token(token, 1005, "expected '('")
            return ["FN_PARAMS", "RPAREN", "FN_OPEN", "RBRACE"]
        if stack[-1] in _HEADS - {"FOR"} and stack[-2] not in {"DOT", "OPTIONAL"} and not stack[-2].endswith("_base") and kind != "LPAREN" and self.first_pass_accepts("LPAREN") and not (
                any(map(self.first_pass_accepts, ("SEMICOLON", "COLON", "COMMA")))):    # there it is the name of a property
            self.report_token(token, 1005, "expected '('")
            return ["LPAREN"]
        if stack[0] == "SWITCH" and stack[1] == "LPAREN" and stack[3] == "RPAREN" and kind != "LBRACE":
            self.report_token(token, 1005, "expected '{'")
            return ["LBRACE"]
        if stack[1:] == ["LPAREN", "expression", "RPAREN"] and self.first_pass_accepts("DO_SEMI") and kind != "SEMICOLON":
            return ["SEMICOLON"]
        if stack == ["LPAREN", "expression", "RPAREN", "LBRACE"] and parser.symstack[-5].type == "SWITCH" and kind not in {"CASE", "DEFAULT", "RBRACE", "END"}:
            self.report_token(token, 1130, "'case' or 'default' expected")
            return ["RBRACE"] if self.belongs_outside(parser, "RBRACE", token, unknown) else None
        if kind != "WHILE" and self.stack_before(parser, "WHILE")[-2:] == ["DO", "statement"]:
            if stack[-1] == "RBRACE" and kind == "ASSIGN":
                raise InexactFirstPass("an assignment to a block")
            self.report_token(token, 1005, "expected 'while'")
            return ["WHILE", "LPAREN"][:1 if kind == "LPAREN" else 2]
        if kind not in {"CATCH", "FINALLY"} and self.stack_before(parser, "FINALLY")[-2:] == ["TRY", "block"]:
            self.report_token(token, 1472, "'catch' or 'finally' expected")
            return ["FINALLY", "LBRACE", "RBRACE"][:1 if kind == "LBRACE" else 3]
        return []

    def pattern_element(self, parser, token, unknown):
        """A token where an element of a binding pattern is expected and none starts."""
        kind, last = token.type, parser.symstack[-1].type
        if last == "BIND_OBJECT" or last == "COMMA" and parser.symstack[-2].type == "binding_props":
            if not unknown and (kind in {"LBRACKET", "ELLIPSIS", "NUMBER", "STRING", "RBRACE", "END", "PRIVATE_NAME"}
                                or re.match(r"[\w$\\]", token.value)):
                return []
            code, closing = 1180, "RBRACE"
        elif last == "BIND_ARRAY" or last == "COMMA" and self.stack_before(parser, "RBRACKET")[-2:-1] == ["BIND_ARRAY"]:
            if not unknown and (kind in _BINDING_START or kind in {"COMMA", "ELLIPSIS", "RBRACKET", "END"} or re.match(r"[\w$\\]", token.value)):
                return []
            code, closing = 1181, "RBRACKET"
        else:
            return []
        self.report_token(token, code, "pattern element expected")
        return [closing] if self.belongs_outside(parser, closing, token, unknown) else None

    def belongs_outside(self, parser, closing, token, unknown):
        """The compiler's isInSomeParsingContext for a token that does not belong to the innermost list."""
        return self.list_takes(open_lists(self.stack_before(parser, closing))[1:], token, unknown)

    def list_takes(self, around, token, unknown):
        kind = token.type
        if "declarators" in around and (self.new_line(token) or not unknown and kind in {"SEMICOLON", "RBRACE", "IN", "ARROW", "END"}
                                        or token.value == "of"):
            return True
        if not unknown:
            if kind == "END" or kind != "SEMICOLON" and starts_statement(kind, token.value) and (
                    kind != "EXPORT" or self.exports_something(token, self.upcoming_token)):
                return True
            ends = {"block": {"RBRACE"}, "clause": {"RBRACE", "CASE", "DEFAULT"}, "arguments": {"RPAREN", "SEMICOLON", "ELLIPSIS"},
                    "array": {"RBRACKET", "COMMA", "DOT", "ELLIPSIS"}, "object": {"RBRACE", "DOT", "ELLIPSIS"}, "class": {"RBRACE"}, "heritage": {"RBRACE", "EXTENDS", "IMPLEMENTS"}}
            if any(kind in ends.get(context, ()) for context in around):
                return True
            if "object" in around and re.match(r"[\w$\\]", token.value):
                return True
            if "other" in around:
                raise InexactFirstPass("a list around the list")
        return False

    @property
    def typed_arrows(self):
        """Where the parameters of an arrow function with a return type start, which hold a list with an await of a regular expression."""
        if self.arrow_openings is None:
            self.arrow_openings = {match.start() for match in _TYPED_ARROW.finditer(self.source)}
        return self.arrow_openings

    def missing_class(self, parser, token, unknown):
        """The class or the member behind decorators.  The compiler makes an empty declaration there and reports it where the last token ends."""
        if self.stack_before(parser, "IDENTIFIER")[-1:] == ["element_decorator"]:
            if not unknown and (token.type not in _NO_MEMBER | {"SEMICOLON", "RBRACE"} or self.first_pass_accepts(token.type)):
                return []
            self.script_pass.report(diagnostic(token_end(self.first_pass_previous), "declaration expected", code=1146, length=0), certain=True)
            return ["IDENTIFIER"]
        head = self.stack_before(parser, "DECL_CLASS")
        if head[-1:] in (["EXPORT"], ["DECLARE"], ["ambient_scope"], ["DECL_MODIFIER"]) and not _DECORATORS.isdisjoint(head[-4:-1]):
            named = not unknown and re.match(r"[\w$\\'\"\[]|\.\.\.", token.value) is not None
            if not unknown and (token.value in _DECLARATION_WORDS | {"as"} or self.first_pass_accepts(token.type)) or token.type in {"AT", "END"}:
                return []
            if head[-1] == "EXPORT" and not named:
                self.report_token(token, 1005, "expected '{'")    # the word is no modifier before such a token
                return ["LBRACE", "RBRACE", "SEMICOLON"]
            self.script_pass.report(diagnostic(token_end(self.first_pass_previous), "declaration expected", code=1146, length=0), certain=True)
            return ["DECL_CLASS", "LBRACE", "RBRACE"]
        for word, decorator, code in (("DECL_CLASS", "declaration_decorator", 1146), ("DECL_CLASS", "default_decorator", 1146), ("CLASS", "expression_decorator", 1109)):
            if self.stack_before(parser, word)[-1:] == [decorator]:
                break
        else:
            return []
        opening = None
        if word == "CLASS" and self.typed_arrows:
            opening = next((symbol for symbol in reversed(parser.symstack) if symbol.type == "LPAREN"), None)
        if opening is not None and opening.lexpos in self.typed_arrows:
            self.script_pass.report(diagnostic(token_end(self.first_pass_previous), "declaration expected", code=code, length=0), certain=True)
            self.script_pass.arrow_head = opening.lexpos
            raise InexactFirstPass("an error in the parameters of an arrow function")
        words = _DECLARATION_WORDS if word == "DECL_CLASS" else _MODIFIER_WORDS | {"class"}
        if word == "DECL_CLASS" and not unknown and token.value == "using" and self.upcoming_token() is not None:
            token.type = "USING"    # the start of a declaration here, whatever the line of the name is
            return []
        if not unknown and token.value in MODIFIERS_ONLY | {"abstract", "declare", "override"}:
            following = self.upcoming_token()
            if (following is None or following.lineno != token.lineno and token.value != "static"
                    or re.match(r"[\w$\\'\"\[{*]|\.\.\.", following.value) is None):
                words = ()    # an ordinary name, not a modifier
            elif word == "DECL_CLASS" and following.value[0] in "{[*." and not self.starts_modified_declaration(token, self.upcoming_token):
                return None    # a modifier of the declaration that is missing behind it
        if not unknown and words and (token.type in {"AT", "NOT", "OPTIONAL"} or token.value in words or token.value in {"<", "<<"}
                            or self.first_pass_accepts(token.type)):
            return []
        self.script_pass.report(diagnostic(token_end(self.first_pass_previous), "declaration expected", code=code, length=0), certain=True)
        return [word, "LBRACE", "RBRACE"]

    def missing_value(self, parser, token, unknown):
        """What follows a number or a string that names a property of a literal or a pattern, or the name of a generator method."""
        stack, kind = parser.symstack, token.type
        if kind != "LPAREN" and token.value != "<" and self.stack_before(parser, "GEN_PARAMS")[-2:-1] == ["MULTIPLY"] and "OBJECT_OPEN" in self.stack_before(
                parser, "GEN_PARAMS")[-6:]:
            self.report_token(token, 1005, "expected '('")
            return ["GEN_PARAMS", "RPAREN", "GEN_OPEN", "RBRACE"]
        if stack[-1].type == "COLON" and stack[-2].type == "property_key" and self.first_pass_accepts("BIND_ARRAY"):
            if unknown or kind not in _BINDING_START:
                self.report_token(token, 1359 if not unknown and self.reserved_word(token) else 1003, "identifier expected")
                return ["IDENTIFIER"]
        elif (self.first_pass_previous.type in {"NUMBER", "STRING"} or self.first_pass_previous.type == "RBRACKET"
              and self.stack_before(parser, "COLON")[-1:] == ["object_key"] or (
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
            if self.new_line(token) and token.type != "PRIVATE_NAME" and parser.symstack[-2].type not in {"IMPORT", "NEW"}:
                following = peek()
                if following and following.lineno == token.lineno and re.match(r"[\w$\\]", following.value) and following.type != "NUMBER":
                    # The word starts the next statement.
                    at = token_end(self.first_pass_previous)
                    self.script_pass.report(diagnostic(at, "identifier expected", code=1003, length=0))
                    return ["IDENTIFIER"]
            return []
        if parser.symstack[-1].type == "OPTIONAL" and token.type in {"DOT", "OPTIONAL", "NOT"}:
            if token.type == "NOT":
                raise InexactFirstPass("an assertion after an optional access without its name")
            self.missing_arm = token.lexpos    # the access ends the expression
        self.report_token(token, 1003, "identifier expected")
        return ["IDENTIFIER"]

    def list_element(self, parser, token, unknown):
        """A token where an argument, an array element or a property is expected and none starts."""
        kind, value, stack = token.type, token.value, parser.symstack
        around = self.lists_now()
        if not around or around[0] not in _LIST_ERRORS or stack[-1].type not in {"LPAREN", "LBRACKET", "COMMA", "OBJECT_OPEN"}:
            if unknown:
                raise InexactFirstPass("invalid character")
            return []
        context = around[0]
        if closes_substitution(token):
            if context != "object":
                self.refuse(token, _LIST_ERRORS[context])
            raise InexactFirstPass("a brace that the scanner has taken for the end of a substitution")
        if unknown:
            return [_LIST_ENDS[context]] if self.belongs_outside(parser, _LIST_ENDS[context], token, True) else None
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
        if context == "array" and kind == "DOT":
            raise InexactFirstPass("a dot in an array literal")
        ends_arguments = kind == "SEMICOLON" and context == "arguments"
        if kind == "AT" and self.arrow_follows(next((symbol.lexpos for symbol in reversed(stack) if symbol.type == "LPAREN"), 0)):
            raise InexactFirstPass("a decorator in what can be a pattern")
        if not ends_arguments and self.pattern_context(stack, token):
            if context == "arguments":
                self.refuse_parameter(token)
            else:
                self.refuse(token, 1180 if context == "object" else 1181)
        self.report_token(token, 1005 if ends_arguments else _LIST_ERRORS[context], "list element expected")
        return [_LIST_ENDS[context]] if ends_arguments or self.belongs_outside(parser, _LIST_ENDS[context], token, False) else None

    def next_declarator(self, token, unknown):
        """Go on after a declarator without a comma: the list takes a binding and skips what cannot start a statement."""
        if unknown:
            if self.new_line(token):
                self.broken_declarators = False
                return ["SEMICOLON"]
            self.broken_declarators = "skipped"
            return None
        kind = token.type
        # "of" ends the list behind a declarator, but not behind a token that the list has skipped.
        named = kind != "IDENTIFIER" or token.value != "of" or self.broken_declarators == "skipped"
        self.broken_declarators = False
        if kind in _BINDING_START and named:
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
        if not starts_statement(kind, token.value) or kind == "EXPORT" and not self.exports_something(token, self.upcoming_token):
            self.broken_declarators = "skipped"
            return None
        return ["SEMICOLON"]

    def report_missing_semicolon(self, token, previous, unknown, before):
        # The statement so far is one name: it is still on the stack, behind the statements before it.
        stack = self.parser.symstack
        if previous.type in {"TEMPLATE", "TEMPLATE_TAIL"}:
            template = stack[-1 if previous.type == "TEMPLATE" else -2]
            tag, outside = stack[stack.index(template) - 1], stack[stack.index(template) - 2]
            if tag.type in {"ts_arguments", "applied_arguments"}:
                raise InexactFirstPass("a tagged template before the missing semicolon")
            if tag.type in CALLEES and outside.type == before:
                start = template.lexpos if previous.type == "TEMPLATE" else template.value["quasis"][0]["range"][0]
                self.script_pass.report(diagnostic(start, "expected ';'", code=1443, length=token_end(previous) - start))
                return
        name_only = (stack[-1] is previous and stack[-2].type == before
                     and not (before == "COLON" and [symbol.type for symbol in stack[-4:-2]] == ["QUESTION", "assignment"]))
        if not name_only or previous.type != "IDENTIFIER" or previous.value in {"", "#"}:
            self.report_token(token, 1005, "expected ';'")
            return
        if previous.value == "namespace" and token.type == "STRING" and not getattr(previous, "escaped", False):
            self.report_token(token, 1003, "identifier expected")
            self.script_pass.statements.nameless.add(previous.lexpos)
            return
        if previous.value in _CONTEXTUAL_NAMES:
            if previous.value != "declare":
                self.script_pass.report(self.missing_semicolon_after_name(previous.value, previous.lexpos, token_end(previous), token))
            return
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
