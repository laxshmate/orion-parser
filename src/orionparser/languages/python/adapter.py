"""Tokenizer tokens → PLY tokens (keywords, soft keywords, parenthesised ``with`` items).

CPython decides the soft keywords with PEG backtracking.  Here the decision is made
on the token list before parsing:

* ``match`` at the start of a logical line is the keyword when the line ends with a
  ``:`` outside brackets that is followed by NEWLINE, INDENT and a ``case`` line
  (``match = 1``, ``match(x)``, ``match[0]: int = 1`` stay names);
* ``case`` at the start of a line directly inside such a block is the keyword;
* ``type`` at the start of a line followed by a name, optional ``[...]`` and ``=``;
* ``with (`` … ``)`` ``:`` are the parenthesised with-items of PEP 617 (not when the
  parentheses hold a generator expression or a ``yield``).
"""
from __future__ import annotations

from orionparser.languages.python.tokenizer import KEYWORDS, normalize_name

OPERATOR_NAMES = {
    "(": "LPAR", ")": "RPAR", "[": "LSQB", "]": "RSQB", "{": "LBRACE", "}": "RBRACE", ":": "COLON", ",": "COMMA",
    ";": "SEMI", "+": "PLUS", "-": "MINUS", "*": "STAR", "/": "SLASH", "|": "VBAR", "&": "AMPER", "<": "LESS",
    ">": "GREATER", "=": "EQUAL", ".": "DOT", "%": "PERCENT", "==": "EQEQUAL", "!=": "NOTEQUAL", "<=": "LESSEQUAL",
    ">=": "GREATEREQUAL", "~": "TILDE", "^": "CIRCUMFLEX", "<<": "LEFTSHIFT", ">>": "RIGHTSHIFT",
    "**": "DOUBLESTAR", "+=": "PLUSEQUAL", "-=": "MINEQUAL", "*=": "STAREQUAL", "/=": "SLASHEQUAL",
    "%=": "PERCENTEQUAL", "&=": "AMPEREQUAL", "|=": "VBAREQUAL", "^=": "CIRCUMFLEXEQUAL", "<<=": "LEFTSHIFTEQUAL",
    ">>=": "RIGHTSHIFTEQUAL", "**=": "DOUBLESTAREQUAL", "//": "DOUBLESLASH", "//=": "DOUBLESLASHEQUAL", "@": "AT",
    "@=": "ATEQUAL", "->": "RARROW", "...": "ELLIPSIS", ":=": "COLONEQUAL", "!": "EXCLAMATION"}
KEYWORD_NAMES = {word: word.upper() for word in KEYWORDS}
TOKENS = tuple(sorted(set(OPERATOR_NAMES.values()) | set(KEYWORD_NAMES.values()) | {
    "NAME", "NUMBER", "STRING", "FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END", "NEWLINE", "INDENT", "DEDENT",
    "ENDMARKER", "MATCH", "CASE", "TYPE", "WITH_LPAR", "WITH_RPAR"}))
_NO_SPAN = frozenset(("NEWLINE", "INDENT", "DEDENT", "ENDMARKER"))
_LINE_START = frozenset(("NEWLINE", "INDENT", "DEDENT"))
_OPEN = frozenset(("LPAR", "LSQB", "LBRACE", "WITH_LPAR"))
_CLOSE = frozenset(("RPAR", "RSQB", "RBRACE", "WITH_RPAR"))


class PlyToken:
    __slots__ = ("type", "value", "lineno", "lexpos", "endlexpos", "span", "fraw", "col", "lexer")

    def __init__(self, kind, value, line, col, start, end):
        self.type = kind
        self.value = value
        self.lineno = line
        self.col = col
        self.lexpos = start
        self.endlexpos = end
        self.span = None if kind in _NO_SPAN else (start, end)
        self.fraw = False

    def __repr__(self):
        return f"PlyToken({self.type}, {self.value!r}, {self.lineno})"


def convert(raw_tokens):
    """Tokenizer tokens → PLY tokens (comments and NL dropped)."""
    out = []
    fraw = []
    for tok in raw_tokens:
        kind = tok.type
        if kind in ("NL", "COMMENT"):
            continue
        value = tok.string
        if kind == "NAME":
            kind = KEYWORD_NAMES.get(value, "NAME")
            if kind == "NAME":
                value = normalize_name(value)
        elif kind == "OP":
            kind = OPERATOR_NAMES.get(value, "ERRORTOKEN")
        plytok = PlyToken(kind, value, tok.start[0], tok.start[1], tok.offset, tok.end_offset)
        if kind == "FSTRING_START":
            fraw.append("r" in value.lower().rstrip("'\""))
        elif kind == "FSTRING_MIDDLE":
            plytok.fraw = bool(fraw and fraw[-1])
        elif kind == "FSTRING_END":
            if fraw:
                fraw.pop()
        out.append(plytok)
    _soft_keywords(out)
    _with_parentheses(out)
    return out


def _closing(tokens, index):
    """Index of the bracket closing ``tokens[index]``."""
    depth = 0
    for k in range(index, len(tokens)):
        kind = tokens[k].type
        if kind in _OPEN:
            depth += 1
        elif kind in _CLOSE:
            depth -= 1
            if depth == 0:
                return k
        elif kind == "ENDMARKER":
            return None
    return None


def _line_colon(tokens, index):
    """Index of the first ``:`` outside brackets on the logical line starting at ``index``."""
    depth = 0
    for k in range(index, len(tokens)):
        kind = tokens[k].type
        if kind in _OPEN:
            depth += 1
        elif kind in _CLOSE:
            depth -= 1
        elif depth == 0 and kind in ("NEWLINE", "ENDMARKER"):
            return None
        elif depth == 0 and kind == "LAMBDA":
            return None
        elif depth == 0 and kind == "COLON":
            return k
    return None


def _soft_keywords(tokens):
    depth = 0
    case_depths = []          # indentation depths of the open match blocks
    pending_match = None
    n = len(tokens)
    for index, tok in enumerate(tokens):
        kind = tok.type
        if kind == "INDENT":
            depth += 1
            if pending_match is not None and pending_match == depth - 1:
                case_depths.append(depth)
                pending_match = None
            continue
        if kind == "DEDENT":
            depth -= 1
            while case_depths and case_depths[-1] > depth:
                case_depths.pop()
            continue
        if kind != "NAME":
            continue
        at_start = index == 0 or tokens[index - 1].type in _LINE_START
        if not at_start or index + 1 >= n:
            continue
        following = tokens[index + 1].type
        if tok.value == "match" and following not in ("COLON", "EQUAL", "DOT", "NEWLINE", "COMMA", "RPAR",
                                                         "SEMI") and not following.endswith("EQUAL"):
            colon = _line_colon(tokens, index + 1)
            if (colon is not None and colon + 3 < n and tokens[colon + 1].type == "NEWLINE"
                    and tokens[colon + 2].type == "INDENT" and tokens[colon + 3].type == "NAME"
                    and tokens[colon + 3].value == "case"):
                tok.type = "MATCH"
                pending_match = depth
            continue
        if tok.value == "case" and case_depths and case_depths[-1] == depth:
            tok.type = "CASE"
            continue
        if tok.value == "type" and following == "NAME":
            k = index + 2
            if k < n and tokens[k].type == "LSQB":
                close = _closing(tokens, k)
                k = close + 1 if close is not None else n
            if k < n and tokens[k].type == "EQUAL":
                tok.type = "TYPE"


def _with_parentheses(tokens):
    n = len(tokens)
    for index in range(n - 1):
        if tokens[index].type != "WITH" or tokens[index + 1].type != "LPAR":
            continue
        close = _closing(tokens, index + 1)
        if close is None or close + 1 >= n or tokens[close + 1].type != "COLON" or close == index + 2:
            continue
        inner = tokens[index + 2:close]
        if inner and inner[0].type == "YIELD":
            continue
        depth = 0
        genexp = False
        for tok in inner:
            if tok.type in _OPEN:
                depth += 1
            elif tok.type in _CLOSE:
                depth -= 1
            elif depth == 0 and tok.type in ("FOR", "ASYNC"):
                genexp = True
                break
        if genexp:
            continue
        tokens[index + 1].type = "WITH_LPAR"
        tokens[close].type = "WITH_RPAR"
