"""Python 3.13 grammar for PLY (LALR(1)), following CPython's Grammar/python.gram.

The PEG rules are written in the stratified form of the old LL(1) grammar
(``test`` / ``or_test`` / … / ``atom``) so that LALR(1) needs no precedence table and
has no conflicts.  Soft keywords (``match`` / ``case`` / ``type``) and the
parenthesised ``with`` items are decided before parsing (``adapter.py``).

The AST keeps the dict shapes the existing analyses read (``{"type": "FunctionDef",
"name", "params", "returns", "body", "_line"}`` …) and adds what was missing to
reproduce CPython's tree (spec §13.3): ``_paren`` on a parenthesised expression,
``posonly`` on parameters before ``/``, ``type_params``, ``simple`` on ``AnnAssign``,
``is_async`` on comprehension clauses, ``s`` (the decoded value), ``bytes`` and
``kind`` on string literals, ``parts`` on f-strings, ``Yield`` / ``YieldFrom`` as
expressions.  Comparisons and ``and`` / ``or`` stay binary (left nested): a chain is
the nesting without ``_paren``.
"""
from __future__ import annotations

import unicodedata

from orionparser.languages.python import adapter as _adapter

tokens = _adapter.TOKENS

# The text being parsed (for the raw spelling of f-strings and `=` debug texts).
STATE = {"text": ""}


def _span_text(start, end):
    return STATE["text"][start:end]


# =============================================================================================
# string literals
# =============================================================================================
_SIMPLE_ESCAPES = {"\\": "\\", "'": "'", '"': '"', "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
                   "t": "\t", "v": "\v"}


class LiteralError(ValueError):
    """A literal CPython rejects while decoding it (the message is CPython's)."""


_HEX = frozenset("0123456789abcdefABCDEF")


def _hex_digits(body, start, count, message):
    """Exactly ``count`` hex digits at ``start`` (CPython: fewer is "truncated", audit L1)."""
    digits = body[start:start + count]
    if len(digits) != count or not all(ch in _HEX for ch in digits):
        raise LiteralError(f"(unicode error) {message}")
    return int(digits, 16)


def decode_escapes(body, is_bytes=False):
    """The value of a non-raw string literal body (CPython's escape rules)."""
    if "\\" not in body:
        return body
    out = []
    i = 0
    n = len(body)
    while i < n:
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= n:
            STATE["escape_warning"] = True     # (an f-string's "\{": CPython's tokenizer warns)
            out.append("\\")
            break
        c = body[i]
        if c == "\n":
            i += 1
            continue
        if c in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[c])
            i += 1
        elif c in "01234567":
            j = i
            while j < n and j < i + 3 and body[j] in "01234567":
                j += 1
            value = int(body[i:j], 8)
            if value > 0o377:
                STATE["escape_warning"] = True     # CPython: "invalid octal escape sequence" (SyntaxWarning)
            out.append(chr(value & 0xFF) if is_bytes else chr(value))
            i = j
        elif c == "x":
            out.append(chr(_hex_digits(body, i + 1, 2, "truncated \\xXX escape")))
            i += 3
        elif c == "u" and not is_bytes:
            out.append(chr(_hex_digits(body, i + 1, 4, "truncated \\uXXXX escape")))
            i += 5
        elif c == "U" and not is_bytes:
            value = _hex_digits(body, i + 1, 8, "truncated \\UXXXXXXXX escape")
            if value > 0x10FFFF:
                raise LiteralError("illegal Unicode character")
            out.append(chr(value))
            i += 9
        elif c == "N" and not is_bytes and body.startswith("{", i + 1):
            close = body.index("}", i)
            out.append(unicodedata.lookup(body[i + 2:close]))
            i = close + 1
        else:
            STATE["escape_warning"] = True         # CPython: "invalid escape sequence" (SyntaxWarning)
            out.append("\\" + c)
            i += 1
    return "".join(out)


def _split_literal(raw):
    """(prefix, body) of one string token."""
    k = 0
    while raw[k] not in "'\"":
        k += 1
    prefix = raw[:k]
    quote = raw[k:k + 3] if raw[k:k + 3] in ("'''", '"""') else raw[k]
    return prefix, raw[k + len(quote):len(raw) - len(quote)]


def _literal_piece(raw):
    prefix, body = _split_literal(raw)
    low = prefix.lower()
    is_bytes = "b" in low
    if is_bytes and not body.isascii():
        raise LiteralError("bytes can only contain ASCII literal characters")
    value = body if "r" in low else decode_escapes(body, is_bytes)
    if is_bytes:
        value = value.encode("latin-1")
    return {"raw": raw, "prefix": prefix, "value": value, "bytes": is_bytes, "f": False}


class LitPart(str):
    """Literal text of an f-string while it is built (remembers its source span)."""

    __slots__ = ("span",)

    def __new__(cls, text, span):
        obj = super().__new__(cls, text)
        obj.span = span
        return obj


def _join(a, b):
    span = (a.span[0], b.span[1]) if getattr(a, "span", None) and getattr(b, "span", None) else None
    return LitPart(str(a) + str(b), span)


def _finish_parts(parts, owner, key):
    """Plain strings for the AST; the spans of the literal parts go to the position table."""
    recorder = STATE.get("recorder")
    out = []
    for item in parts:
        if isinstance(item, str):
            if item == "":
                continue
            if recorder is not None and getattr(item, "span", None) is not None:
                recorder.extra[(id(owner), key, len(out))] = item.span
            out.append(str(item))
        else:
            out.append(item)
    return out


def _make_str(pieces, line):
    node = {"type": "Str", "value": " ".join(piece["raw"] for piece in pieces), "_line": line}
    if any(piece["bytes"] for piece in pieces) and not all(piece["bytes"] for piece in pieces):
        # also an f-string next to a bytes literal (CPython: _PyPegen_concatenate_strings)
        _error(None, "cannot mix bytes and nonbytes literals")
    if any(piece["f"] for piece in pieces):
        parts = []
        for piece in pieces:
            items = piece["parts"] if piece["f"] else [LitPart(piece["value"] if isinstance(piece["value"], str)
                                                               else piece["value"].decode("latin-1"),
                                                               piece.get("body"))]
            _add_part(parts, items)
        node["parts"] = _finish_parts(parts, node, "parts")
        return node
    if pieces[0]["bytes"]:
        # JSON-safe: the bytes value as a str of code points 0-255 (latin-1); "bytes": true says so
        node["s"] = b"".join(piece["value"] if piece["bytes"] else piece["value"].encode()
                             for piece in pieces).decode("latin-1")
        node["bytes"] = True
    else:
        node["s"] = "".join(piece["value"] if not piece["bytes"] else piece["value"].decode("latin-1")
                            for piece in pieces)
        if any(piece["bytes"] for piece in pieces):
            node["mixed_bytes"] = True
    if pieces[0]["prefix"] == "u":           # CPython: only a lower-case u prefix gives kind 'u' (audit L4)
        node["kind"] = "u"
    return node


# =============================================================================================
# helpers
# =============================================================================================
def _paren(node):
    if isinstance(node, dict):
        node["_paren"] = True
    return node


def _seq(items, trailing, kind="Tuple"):
    """A list of expressions: one without a trailing comma is itself, otherwise a Tuple."""
    if len(items) == 1 and not trailing:
        return items[0]
    return {"type": kind, "elts": items}


def _line(p, index=1):
    return p.lineno(index)


def _span(symbol):
    span = getattr(symbol, "span", None)
    if span is None and getattr(symbol, "lexpos", None) is not None and hasattr(symbol, "endlexpos"):
        return (symbol.lexpos, symbol.endlexpos)
    return span


def _fix(node, first, last):
    """Give ``node`` the span from symbol ``first`` to symbol ``last`` (CPython's extent)."""
    recorder = STATE.get("recorder")
    if recorder is None or not isinstance(node, dict):
        return
    a = _span(first)
    b = _span(last)
    if a is not None and b is not None:
        recorder.fix(node, a[0], b[1])


# -- the checks CPython's parser makes in its invalid_* rules -----------------------------------
_DESCRIBE = {"Call": "function call", "Num": "literal", "Str": "literal", "BinOp": "expression",
             "UnaryOp": "expression", "BoolOp": "expression", "Compare": "comparison", "IfExp": "conditional expression",
             "Lambda": "lambda", "NamedExpr": "named expression", "Await": "await expression",
             "Yield": "yield expression", "YieldFrom": "yield expression", "ListComp": "list comprehension",
             "SetComp": "set comprehension", "DictComp": "dict comprehension", "GeneratorExp": "generator expression",
             "Dict": "dict literal", "Set": "set display"}


def _error(symbol, message):
    """Record a syntax error at ``symbol`` and go on (the tree is kept; the parse is not clean)."""
    span = _span(symbol) if symbol is not None else None
    STATE.setdefault("errors", []).append((span[0] if span else None, "SyntaxError", message))


def _describe(node):
    kind = node.get("type")
    if kind == "Constant":
        value = node.get("value")
        return "ellipsis" if value == "..." else str(value)
    if kind == "Str" and "parts" in node:
        return "f-string expression"
    return _DESCRIBE.get(kind, "expression")


def _error_node(node, symbol, message):
    """A syntax error at ``node`` (CPython points at the offending element), else at ``symbol``."""
    recorder = STATE.get("recorder")
    span = recorder.positions.get(id(node)) if recorder is not None and isinstance(node, dict) else None
    if span is None:
        _error(symbol, message)
    else:
        STATE.setdefault("errors", []).append((span[0], "SyntaxError", message))


def _check_target(node, context, symbol):
    """``context``: assign / del / for / with / comp / aug / ann."""
    if not isinstance(node, dict):
        return
    kind = node.get("type")
    verb = "delete" if context == "del" else "assign to"
    if kind in ("Name", "Attribute", "Subscript"):
        return
    if kind in ("Tuple", "List"):
        if context == "aug":
            _error(symbol, f"'{kind.lower()}' is an illegal expression for augmented assignment")
            return
        if context == "ann":
            _error(symbol, f"only single target (not {kind.lower()}) can be annotated")
            return
        for elt in node.get("elts") or ():
            if isinstance(elt, dict) and elt.get("type") == "Starred":
                if context == "del":
                    _error_node(elt, symbol, "cannot delete starred")
                else:
                    _check_target(elt.get("value"), context, symbol)
            else:
                _check_target(elt, context, symbol)
        return
    if kind == "Starred" and context in ("assign", "for", "with", "comp"):
        _check_target(node.get("value"), context, symbol)
        return
    if context == "aug" and kind not in ("Name", "Attribute", "Subscript"):
        _error_node(node, symbol, f"'{_describe(node)}' is an illegal expression for augmented assignment")
        return
    _error_node(node, symbol, f"cannot {verb} {_describe(node)}")


def _item_offsets(symbol):
    """Start offsets of the top-level comma-separated items in the source span of ``symbol``."""
    span = _span(symbol)
    if span is None:
        return []
    text = STATE["text"]
    triple = ("'" * 3, '"' * 3)
    offsets = []
    depth = 0
    quote = None
    k = span[0]
    item_start = k
    while k < span[1]:
        c = text[k]
        if quote:
            if c == "\\":
                k += 2
                continue
            if text.startswith(quote, k):
                k += len(quote)
                quote = None
                continue
        elif c in ("'", '"'):
            quote = text[k:k + 3] if text[k:k + 3] in triple else c
            k += len(quote)
            continue
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            offsets.append(item_start)
            item_start = k + 1
        k += 1
    offsets.append(item_start)
    out = []
    for offset in offsets:
        while offset < span[1] and text[offset] in " \t\n\\":
            offset += 1
        out.append(offset)
    return out


def _check_params(items, symbol):
    """CPython's parameter-list errors, at the offending item (its position in the source)."""
    offsets = _item_offsets(symbol)

    def error(index, message):
        if index < len(offsets):
            STATE.setdefault("errors", []).append((offsets[index], "SyntaxError", message))
        else:
            _error(symbol, message)

    seen_slash = seen_star = seen_kwarg = seen_default = False
    bare_star_last = False
    count = 0
    for index, item in enumerate(items):
        if seen_kwarg:
            error(index, "arguments cannot follow var-keyword argument")
            return
        if item == "/":
            if seen_slash:
                error(index, "/ may appear only once")
            elif seen_star:
                error(index, "/ must be ahead of *")
            elif count == 0:
                error(index, "at least one argument must precede /")
            seen_slash = True
            continue
        name = item["name"]
        count += 1
        if name.startswith("**"):
            seen_kwarg = True
            continue
        if name.startswith("*"):
            if seen_star:
                error(index, "* argument may appear only once")
            seen_star = True
            bare_star_last = name == "*"
            continue
        bare_star_last = False
        if not seen_star:
            if item.get("default") is not None:
                seen_default = True
            elif seen_default:
                error(index, "parameter without a default follows parameter with a default")
    if bare_star_last:
        _error(symbol, "named arguments must follow bare *")


def _check_call_args(args, symbol):
    seen_keyword = seen_unpack = False
    for arg in args:
        kind = arg.get("type") if isinstance(arg, dict) else None
        if kind == "GeneratorExp" and not arg.get("_paren") and len(args) > 1:
            _error_node(arg, symbol, "Generator expression must be parenthesized")
        if kind == "keyword":
            seen_keyword = True
        elif kind == "DictUnpack":
            seen_unpack = True
        elif kind == "Starred":
            if seen_unpack:
                _error_node(arg, symbol, "iterable argument unpacking follows keyword argument unpacking")
        elif seen_unpack:
            _error_node(arg, symbol, "positional argument follows keyword argument unpacking")
        elif seen_keyword:
            _error_node(arg, symbol, "positional argument follows keyword argument")


def _end_symbol(p):
    for k in range(len(p) - 1, 0, -1):
        if _span(p.slice[k]) is not None:
            return p.slice[k]
    return p.slice[1]


# =============================================================================================
# module and statements
# =============================================================================================
def p_file_input(p):
    """file_input : statements ENDMARKER
                  | ENDMARKER"""
    p[0] = {"type": "Module", "body": p[1] if len(p) == 3 else []}


def p_statements(p):
    """statements : statements statement
                  | statement"""
    if len(p) == 3:
        p[1].extend(p[2])
        p[0] = p[1]
    else:
        p[0] = list(p[1])


def p_statement(p):
    """statement : compound_stmt
                 | simple_stmts"""
    p[0] = p[1] if isinstance(p[1], list) else [p[1]]


def p_statement_error(p):
    """statement : error NEWLINE"""
    p[0] = [{"type": "ErrorNode", "_line": p.lineno(1) or p.lineno(2)}]


def p_simple_stmts(p):
    """simple_stmts : small_stmt_list NEWLINE
                    | small_stmt_list SEMI NEWLINE"""
    p[0] = p[1]


def p_small_stmt_list(p):
    """small_stmt_list : small_stmt
                       | small_stmt_list SEMI small_stmt"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_small_stmt(p):
    """small_stmt : expr_stmt
                  | del_stmt
                  | pass_stmt
                  | flow_stmt
                  | import_stmt
                  | global_stmt
                  | nonlocal_stmt
                  | assert_stmt
                  | type_stmt"""
    p[0] = p[1]


# -- expression statements and assignments ---------------------------------------------------
def p_expr_stmt_expr(p):
    """expr_stmt : star_expressions"""
    p[0] = {"type": "Expr", "value": p[1], "_line": p.lineno(1)}


def p_expr_stmt_yield(p):
    """expr_stmt : yield_expr"""
    # a statement-level yield keeps its old shape: the Yield / YieldFrom node is the statement
    node = p[1]
    if node.get("_paren"):
        p[0] = {"type": "Expr", "value": node, "_line": p.lineno(1)}
    else:
        node["_line"] = p.lineno(1)
        p[0] = node


def p_expr_stmt_assign(p):
    """expr_stmt : star_expressions assign_chain
                 | yield_expr assign_chain"""
    items = [p[1]] + p[2]
    for target in items[:-1]:
        _check_target(target, "assign", p.slice[1])
    value = items[-1]
    for target in reversed(items[1:-1]):
        value = {"type": "Assign", "target": target, "value": value}
    p[0] = {"type": "Assign", "target": items[0], "value": value, "_line": p.lineno(1)}


def p_assign_chain(p):
    """assign_chain : EQUAL rhs
                    | assign_chain EQUAL rhs"""
    if len(p) == 3:
        p[0] = [p[2]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_rhs(p):
    """rhs : yield_expr
           | star_expressions"""
    p[0] = p[1]


def p_expr_stmt_aug(p):
    """expr_stmt : star_expressions augassign rhs"""
    _check_target(p[1], "aug", p.slice[1])
    p[0] = {"type": "AugAssign", "target": p[1], "op": p[2], "value": p[3], "_line": p.lineno(1)}


def p_augassign(p):
    """augassign : PLUSEQUAL
                 | MINEQUAL
                 | STAREQUAL
                 | ATEQUAL
                 | SLASHEQUAL
                 | PERCENTEQUAL
                 | AMPEREQUAL
                 | VBAREQUAL
                 | CIRCUMFLEXEQUAL
                 | LEFTSHIFTEQUAL
                 | RIGHTSHIFTEQUAL
                 | DOUBLESTAREQUAL
                 | DOUBLESLASHEQUAL"""
    p[0] = p[1]


def p_expr_stmt_ann(p):
    """expr_stmt : star_expressions COLON test
                 | star_expressions COLON test EQUAL rhs"""
    target = p[1]
    _check_target(target, "ann", p.slice[1])
    simple = 1 if isinstance(target, dict) and target.get("type") == "Name" and not target.get("_paren") else 0
    p[0] = {"type": "AnnAssign", "target": target, "annotation": p[3], "value": p[5] if len(p) == 6 else None,
            "simple": simple, "_line": p.lineno(1)}


# -- simple statements -----------------------------------------------------------------------------
def p_del_stmt(p):
    """del_stmt : DEL exprlist"""
    target = p[2]
    if isinstance(target, dict) and target.get("type") == "Tuple" and not target.get("_paren"):
        for item in target["elts"]:
            _check_target(item, "del", p.slice[2])
    else:
        _check_target(target, "del", p.slice[2])
    p[0] = {"type": "Delete", "target": p[2], "_line": p.lineno(1)}


def p_pass_stmt(p):
    """pass_stmt : PASS"""
    p[0] = {"type": "Pass", "_line": p.lineno(1)}


def p_flow_break(p):
    """flow_stmt : BREAK"""
    p[0] = {"type": "Break", "_line": p.lineno(1)}


def p_flow_continue(p):
    """flow_stmt : CONTINUE"""
    p[0] = {"type": "Continue", "_line": p.lineno(1)}


def p_flow_return(p):
    """flow_stmt : RETURN
                 | RETURN star_expressions"""
    p[0] = {"type": "Return", "value": p[2] if len(p) == 3 else None, "_line": p.lineno(1)}


def p_flow_raise(p):
    """flow_stmt : RAISE
                 | RAISE test
                 | RAISE test FROM test"""
    if len(p) == 5:
        p[0] = {"type": "Raise", "exc": p[2], "cause": p[4], "_line": p.lineno(1)}
    else:
        p[0] = {"type": "Raise", "exc": p[2] if len(p) == 3 else None, "_line": p.lineno(1)}


def p_global_stmt(p):
    """global_stmt : GLOBAL name_list"""
    p[0] = {"type": "Global", "names": p[2], "_line": p.lineno(1)}


def p_nonlocal_stmt(p):
    """nonlocal_stmt : NONLOCAL name_list"""
    p[0] = {"type": "Nonlocal", "names": p[2], "_line": p.lineno(1)}


def p_name_list(p):
    """name_list : NAME
                 | name_list COMMA NAME"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_assert_stmt(p):
    """assert_stmt : ASSERT test
                   | ASSERT test COMMA test"""
    p[0] = {"type": "Assert", "test": p[2], "msg": p[4] if len(p) == 5 else None, "_line": p.lineno(1)}


def p_type_stmt(p):
    """type_stmt : TYPE NAME EQUAL test
                 | TYPE NAME type_params EQUAL test"""
    node = {"type": "TypeAlias", "name": p[2], "value": p[len(p) - 1], "_line": p.lineno(1)}
    # the alias name as a positioned Name node (CPython's TypeAlias.name; audit L6)
    name_node = {"type": "Name", "id": p[2], "ctx": "Store", "_line": p.lineno(2)}
    recorder = STATE.get("recorder")
    if recorder is not None:
        recorder.fix(name_node, p.slice[2].lexpos, p.slice[2].endlexpos)
    node["name_node"] = name_node
    if len(p) == 6:
        node["type_params"] = p[3]
    p[0] = node


# -- imports ---------------------------------------------------------------------------------
def p_import_name(p):
    """import_stmt : IMPORT dotted_as_names"""
    p[0] = {"type": "Import", "names": p[2], "_line": p.lineno(1)}


def p_import_from(p):
    """import_stmt : FROM import_module IMPORT import_targets"""
    p[0] = {"type": "ImportFrom", "module": p[2], "names": p[4], "_line": p.lineno(1)}


def p_import_module(p):
    """import_module : dotted_name
                     | dots
                     | dots dotted_name"""
    p[0] = p[1] if len(p) == 2 else p[1] + p[2]


def p_dots(p):
    """dots : DOT
            | ELLIPSIS
            | dots DOT
            | dots ELLIPSIS"""
    p[0] = p[1] if len(p) == 2 else p[1] + p[2]


def p_import_targets(p):
    """import_targets : STAR
                      | import_as_names
                      | LPAR import_as_names RPAR
                      | LPAR import_as_names COMMA RPAR"""
    if len(p) == 2 and p[1] == "*":
        star = {"name": "*", "alias": None}
        _fix(star, p.slice[1], p.slice[1])
        p[0] = [star]
    elif len(p) == 2:
        p[0] = p[1]
    else:
        p[0] = p[2]


def p_import_as_names(p):
    """import_as_names : import_as_name
                       | import_as_names COMMA import_as_name"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_import_as_name(p):
    """import_as_name : NAME
                      | NAME AS NAME"""
    p[0] = {"name": p[1], "alias": p[3] if len(p) == 4 else None}


def p_dotted_as_names(p):
    """dotted_as_names : dotted_as_name
                       | dotted_as_names COMMA dotted_as_name"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_dotted_as_name(p):
    """dotted_as_name : dotted_name
                      | dotted_name AS NAME"""
    p[0] = {"name": p[1], "alias": p[3] if len(p) == 4 else None}


def p_dotted_name(p):
    """dotted_name : NAME
                   | dotted_name DOT NAME"""
    p[0] = p[1] if len(p) == 2 else p[1] + "." + p[3]


# =============================================================================================
# compound statements
# =============================================================================================
def p_compound_stmt(p):
    """compound_stmt : if_stmt
                     | while_stmt
                     | for_stmt
                     | try_stmt
                     | with_stmt
                     | funcdef
                     | classdef
                     | decorated
                     | async_stmt
                     | match_stmt"""
    p[0] = p[1]


def p_block(p):
    """block : simple_stmts
             | NEWLINE INDENT statements DEDENT"""
    p[0] = p[1] if len(p) == 2 else p[3]


def p_if_stmt(p):
    """if_stmt : IF named_expression COLON block elif_else"""
    p[0] = {"type": "If", "test": p[2], "body": p[4], "orelse": p[5], "_line": p.lineno(1)}


def p_elif_else(p):
    """elif_else :
                 | ELSE COLON block
                 | ELIF named_expression COLON block elif_else"""
    if len(p) == 1:
        p[0] = []
    elif len(p) == 4:
        p[0] = p[3]
    else:
        node = {"type": "If", "test": p[2], "body": p[4], "orelse": p[5], "_line": p.lineno(1)}
        _fix(node, p.slice[1], _end_symbol(p))
        p[0] = [node]


def p_while_stmt(p):
    """while_stmt : WHILE named_expression COLON block
                  | WHILE named_expression COLON block ELSE COLON block"""
    p[0] = {"type": "While", "test": p[2], "body": p[4], "orelse": p[7] if len(p) == 8 else [],
            "_line": p.lineno(1)}


def p_for_stmt(p):
    """for_stmt : FOR exprlist IN star_expressions COLON block
                | FOR exprlist IN star_expressions COLON block ELSE COLON block"""
    _check_target(p[2], "for", p.slice[2])
    p[0] = {"type": "For", "target": p[2], "iter": p[4], "body": p[6], "orelse": p[9] if len(p) == 10 else [],
            "_line": p.lineno(1)}


def p_try_stmt(p):
    """try_stmt : TRY COLON block except_clauses
                | TRY COLON block except_clauses ELSE COLON block
                | TRY COLON block except_clauses FINALLY COLON block
                | TRY COLON block except_clauses ELSE COLON block FINALLY COLON block
                | TRY COLON block FINALLY COLON block"""
    node = {"type": "Try", "body": p[3], "handlers": [], "orelse": [], "finalbody": [], "_line": p.lineno(1)}
    if p[4] != "finally" and len({bool(h.get("star")) for h in p[4]}) > 1:
        # CPython: at the first clause of the other kind
        other = next(h for h in p[4] if bool(h.get("star")) != bool(p[4][0].get("star")))
        _error_node(other, p.slice[1], "cannot have both 'except' and 'except*' on the same 'try'")
    if p[4] == "finally":
        node["finalbody"] = p[6]
    else:
        node["handlers"] = p[4]
        if len(p) == 8 and p[5] == "else":
            node["orelse"] = p[7]
        elif len(p) == 8:
            node["finalbody"] = p[7]
        elif len(p) == 11:
            node["orelse"] = p[7]
            node["finalbody"] = p[10]
    p[0] = node


def p_except_clauses(p):
    """except_clauses : except_clause
                      | except_clauses except_clause"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[2])
        p[0] = p[1]


def p_except_clause(p):
    """except_clause : EXCEPT COLON block
                     | EXCEPT test COLON block
                     | EXCEPT test AS NAME COLON block
                     | EXCEPT STAR test COLON block
                     | EXCEPT STAR test AS NAME COLON block"""
    star = p[2] == "*"
    k = 3 if star else 2
    if len(p) == 4:
        node = {"type": "ExceptHandler", "exc_type": None, "name": None, "body": p[3]}
    elif p[k + 1] == "as":
        node = {"type": "ExceptHandler", "exc_type": p[k], "name": p[k + 2], "body": p[k + 4]}
    else:
        node = {"type": "ExceptHandler", "exc_type": p[k], "name": None, "body": p[k + 2]}
    if star:
        node["star"] = True
    node["_line"] = p.lineno(1)
    p[0] = node


def p_with_stmt(p):
    """with_stmt : WITH with_items COLON block
                 | WITH WITH_LPAR with_items WITH_RPAR COLON block
                 | WITH WITH_LPAR with_items COMMA WITH_RPAR COLON block"""
    p[0] = {"type": "With", "items": p[2] if len(p) == 5 else p[3], "body": p[len(p) - 1], "_line": p.lineno(1)}


def p_with_items(p):
    """with_items : with_item
                  | with_items COMMA with_item"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_with_item(p):
    """with_item : named_expression
                 | test AS bitor_target"""
    if len(p) == 4:
        _check_target(p[3], "with", p.slice[3])
    p[0] = {"context": p[1], "alias": p[3] if len(p) == 4 else None}


def p_bitor_target(p):
    """bitor_target : bitor_expr
                    | STAR bitor_expr"""
    p[0] = p[1] if len(p) == 2 else {"type": "Starred", "value": p[2]}


def p_async_stmt(p):
    """async_stmt : ASYNC funcdef
                  | ASYNC with_stmt
                  | ASYNC for_stmt"""
    node = p[2]
    node["type"] = {"FunctionDef": "AsyncFunctionDef", "With": "AsyncWith", "For": "AsyncFor"}[node["type"]]
    node["_line"] = p.lineno(1)
    _fix(node, p.slice[1], p.slice[2])
    p[0] = node


def p_decorated(p):
    """decorated : decorators funcdef
                 | decorators classdef
                 | decorators ASYNC funcdef"""
    node = p[len(p) - 1]
    if len(p) == 4:
        node["type"] = "AsyncFunctionDef"
        node["_line"] = p.lineno(2)
        _fix(node, p.slice[2], p.slice[3])
    node["decorators"] = p[1]
    p[0] = node


def p_decorators(p):
    """decorators : decorator
                  | decorators decorator"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[2])
        p[0] = p[1]


def p_decorator(p):
    """decorator : AT named_expression NEWLINE"""
    p[0] = p[2]


def p_funcdef(p):
    """funcdef : DEF NAME LPAR params RPAR return_annotation COLON block
               | DEF NAME type_params LPAR params RPAR return_annotation COLON block"""
    if len(p) == 9:
        node = {"type": "FunctionDef", "name": p[2], "params": p[4], "returns": p[6], "body": p[8],
                "_line": p.lineno(1)}
    else:
        node = {"type": "FunctionDef", "name": p[2], "params": p[5], "returns": p[7], "body": p[9],
                "_line": p.lineno(1), "type_params": p[3]}
    p[0] = node


def p_return_annotation(p):
    """return_annotation :
                         | RARROW test"""
    p[0] = p[2] if len(p) == 3 else None


def p_classdef(p):
    """classdef : CLASS NAME class_args COLON block
                | CLASS NAME type_params class_args COLON block"""
    if len(p) == 6:
        node = {"type": "ClassDef", "name": p[2], "bases": p[3], "body": p[5], "_line": p.lineno(1)}
    else:
        node = {"type": "ClassDef", "name": p[2], "bases": p[4], "body": p[6], "_line": p.lineno(1),
                "type_params": p[3]}
    p[0] = node


def p_class_args(p):
    """class_args :
                  | LPAR RPAR
                  | LPAR arglist RPAR"""
    if len(p) == 4:
        _check_call_args(p[2], p.slice[1])
        if any(isinstance(a, dict) and a.get("type") == "GeneratorExp" and not a.get("_paren") for a in p[2]):
            _error(p.slice[1], "invalid syntax")
    p[0] = p[2] if len(p) == 4 else []


# -- parameters ------------------------------------------------------------------------------
def p_params(p):
    """params :
              | param_items
              | param_items COMMA"""
    if len(p) > 1:
        _check_params(p[1], p.slice[1])
    p[0] = _finish_params(p[1] if len(p) > 1 else [])


def _finish_params(items):
    params = []
    for item in items:
        if item == "/":
            for param in params:
                param["posonly"] = True
            continue
        params.append(item)
    return params


def p_param_items(p):
    """param_items : param_item
                   | param_items COMMA param_item"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_param_item(p):
    """param_item : NAME
                  | NAME COLON test
                  | NAME EQUAL test
                  | NAME COLON test EQUAL test"""
    if len(p) == 2:
        p[0] = {"name": p[1], "annotation": None, "default": None}
    elif len(p) == 6:
        p[0] = {"name": p[1], "annotation": p[3], "default": p[5]}
    elif p[2] == ":":
        p[0] = {"name": p[1], "annotation": p[3], "default": None}
    else:
        p[0] = {"name": p[1], "annotation": None, "default": p[3]}
    # CPython's `arg` spans the name and its annotation, not the default
    _fix(p[0], p.slice[1], p.slice[3] if len(p) >= 4 and p[2] == ":" else p.slice[1])


def p_param_item_star(p):
    """param_item : STAR
                  | STAR NAME
                  | STAR NAME COLON test
                  | STAR NAME COLON STAR bitor_expr
                  | DOUBLESTAR NAME
                  | DOUBLESTAR NAME COLON test
                  | SLASH"""
    if p[1] == "/":
        p[0] = "/"
    elif len(p) == 2:
        p[0] = {"name": "*", "annotation": None, "default": None}
    elif len(p) == 3:
        p[0] = {"name": p[1] + p[2], "annotation": None, "default": None}
        _fix(p[0], p.slice[2], p.slice[2])
    elif len(p) == 5:
        p[0] = {"name": p[1] + p[2], "annotation": p[4], "default": None}
        _fix(p[0], p.slice[2], p.slice[4])
    else:
        starred = {"type": "Starred", "value": p[5]}
        _fix(starred, p.slice[4], p.slice[5])
        p[0] = {"name": p[1] + p[2], "annotation": starred, "default": None}
        _fix(p[0], p.slice[2], p.slice[5])


def p_lambda_params(p):
    """lambda_params : lambda_param_items
                     | lambda_param_items COMMA"""
    _check_params(p[1], p.slice[1])
    p[0] = _finish_params(p[1])


def p_lambda_param_items(p):
    """lambda_param_items : lambda_param
                          | lambda_param_items COMMA lambda_param"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_lambda_param(p):
    """lambda_param : NAME
                    | NAME EQUAL test
                    | STAR
                    | STAR NAME
                    | DOUBLESTAR NAME
                    | SLASH"""
    if p[1] == "/":
        p[0] = "/"
    elif p[1] == "*" and len(p) == 2:
        p[0] = {"name": "*", "annotation": None, "default": None}
    elif p[1] in ("*", "**"):
        p[0] = {"name": p[1] + p[2], "annotation": None, "default": None}
        _fix(p[0], p.slice[2], p.slice[2])
    else:
        p[0] = {"name": p[1], "annotation": None, "default": p[3] if len(p) == 4 else None}
        _fix(p[0], p.slice[1], p.slice[1])


# -- type parameters (PEP 695 / 696) ------------------------------------------------------------
def p_type_params(p):
    """type_params : LSQB type_param_list RSQB
                   | LSQB type_param_list COMMA RSQB"""
    p[0] = p[2]


def p_type_param_list(p):
    """type_param_list : type_param
                       | type_param_list COMMA type_param"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_type_param(p):
    """type_param : NAME
                  | NAME COLON test
                  | NAME EQUAL test
                  | NAME COLON test EQUAL test"""
    node = {"type": "TypeVar", "name": p[1], "bound": None, "default": None}
    if len(p) == 4 and p[2] == ":":
        node["bound"] = p[3]
    elif len(p) == 4:
        node["default"] = p[3]
    elif len(p) == 6:
        node["bound"] = p[3]
        node["default"] = p[5]
    p[0] = node


def p_type_param_star(p):
    """type_param : STAR NAME
                  | STAR NAME EQUAL star_expression
                  | DOUBLESTAR NAME
                  | DOUBLESTAR NAME EQUAL test"""
    kind = "TypeVarTuple" if p[1] == "*" else "ParamSpec"
    p[0] = {"type": kind, "name": p[2], "default": p[4] if len(p) == 5 else None}


# -- match (PEP 634) ------------------------------------------------------------------------------
def p_match_stmt(p):
    """match_stmt : MATCH subject COLON NEWLINE INDENT case_blocks DEDENT"""
    p[0] = {"type": "Match", "subject": p[2], "cases": p[6], "_line": p.lineno(1)}


def p_subject(p):
    """subject : star_named_list
               | star_named_list COMMA"""
    items = p[1]
    if len(p) == 2 and len(items) == 1 and items[0].get("type") == "Starred":
        # CPython's subject_expr: a lone starred subject needs a comma (`match *a:` is invalid syntax)
        _error(p.slice[1], "invalid syntax")
    p[0] = _seq(items, len(p) == 3 or (len(items) == 1 and items[0].get("type") == "Starred"))


def p_case_blocks(p):
    """case_blocks : case_block
                   | case_blocks case_block"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[2])
        p[0] = p[1]


def p_case_block(p):
    """case_block : CASE patterns COLON block
                  | CASE patterns IF named_expression COLON block"""
    if len(p) == 5:
        p[0] = {"type": "MatchCase", "pattern": p[2], "guard": None, "body": p[4], "_line": p.lineno(1)}
    else:
        p[0] = {"type": "MatchCase", "pattern": p[2], "guard": p[4], "body": p[6], "_line": p.lineno(1)}


def p_patterns(p):
    """patterns : pattern
                | maybe_star_pattern COMMA
                | maybe_star_pattern COMMA pattern_seq
                | maybe_star_pattern COMMA pattern_seq COMMA"""
    if len(p) == 2:
        p[0] = p[1]
    elif len(p) == 3:
        p[0] = {"type": "Tuple", "elts": [p[1]]}
    else:
        p[0] = {"type": "Tuple", "elts": [p[1]] + p[3]}


def p_patterns_star(p):
    """patterns : star_pattern"""
    p[0] = {"type": "Tuple", "elts": [p[1]]}


def p_pattern_seq(p):
    """pattern_seq : maybe_star_pattern
                   | pattern_seq COMMA maybe_star_pattern"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_maybe_star_pattern(p):
    """maybe_star_pattern : pattern
                          | star_pattern"""
    p[0] = p[1]


def p_star_pattern(p):
    """star_pattern : STAR NAME"""
    p[0] = {"type": "Starred", "value": {"type": "Name", "id": p[2], "_line": p.lineno(2)}}


def p_pattern(p):
    """pattern : or_pattern
               | or_pattern AS NAME"""
    if len(p) == 2:
        p[0] = p[1]
    else:
        if p[3] == "_":
            _error(p.slice[3], "cannot use '_' as a target")
        p[0] = {"type": "MatchAs", "pattern": p[1], "name": p[3]}


def p_or_pattern(p):
    """or_pattern : closed_pattern
                  | or_pattern VBAR closed_pattern"""
    if len(p) == 2:
        p[0] = p[1]
    else:
        p[0] = {"type": "BinOp", "left": p[1], "op": "|", "right": p[3]}


def p_closed_pattern(p):
    """closed_pattern : literal_pattern
                      | name_or_attr
                      | group_pattern
                      | sequence_pattern
                      | mapping_pattern
                      | class_pattern"""
    p[0] = p[1]


def p_literal_pattern(p):
    """literal_pattern : signed_number
                       | signed_number PLUS NUMBER
                       | signed_number MINUS NUMBER
                       | strings
                       | NONE
                       | TRUE
                       | FALSE"""
    if len(p) == 4:
        # a complex literal: real part +/- imaginary part (CPython, audit L1)
        left = p[1].get("operand", p[1]) if p[1].get("type") == "UnaryOp" else p[1]
        if str(left.get("value", "")).lower().endswith("j"):
            _error(p.slice[1], "real number required in complex literal")
        if not str(p[3]).lower().endswith("j"):
            _error(p.slice[3], "imaginary number required in complex literal")
        p[0] = {"type": "BinOp", "left": p[1], "op": p[2], "right": {"type": "Num", "value": p[3],
                                                                         "_line": p.lineno(3)}}
    elif p[1] is None or p[1] is True or p[1] is False:
        p[0] = {"type": "Constant", "value": p[1]}
    elif isinstance(p[1], str):
        p[0] = {"type": "Constant", "value": {"None": None, "True": True, "False": False}[p[1]]}
    else:
        p[0] = p[1]


def p_signed_number(p):
    """signed_number : NUMBER
                     | MINUS NUMBER"""
    if len(p) == 2:
        p[0] = {"type": "Num", "value": p[1], "_line": p.lineno(1)}
    else:
        p[0] = {"type": "UnaryOp", "op": "-", "operand": {"type": "Num", "value": p[2], "_line": p.lineno(2)}}


def p_name_or_attr(p):
    """name_or_attr : NAME
                    | name_or_attr DOT NAME"""
    if len(p) == 2:
        p[0] = {"type": "Name", "id": p[1], "_line": p.lineno(1)}
    else:
        p[0] = {"type": "Attribute", "value": p[1], "attr": p[3]}


def p_group_pattern(p):
    """group_pattern : LPAR pattern RPAR"""
    p[0] = _paren(p[2])


def p_sequence_pattern(p):
    """sequence_pattern : LSQB RSQB
                        | LSQB pattern_seq RSQB
                        | LSQB pattern_seq COMMA RSQB
                        | LPAR RPAR
                        | LPAR star_pattern RPAR
                        | LPAR maybe_star_pattern COMMA RPAR
                        | LPAR maybe_star_pattern COMMA pattern_seq RPAR
                        | LPAR maybe_star_pattern COMMA pattern_seq COMMA RPAR"""
    if p[1] == "[":
        p[0] = {"type": "List", "elts": p[2] if len(p) > 3 else []}
    elif len(p) == 3:
        p[0] = _paren({"type": "Tuple", "elts": []})
    elif len(p) == 4:
        p[0] = _paren({"type": "Tuple", "elts": [p[2]]})
    elif len(p) == 5:
        p[0] = _paren({"type": "Tuple", "elts": [p[2]]})
    else:
        p[0] = _paren({"type": "Tuple", "elts": [p[2]] + p[4]})


def p_mapping_pattern(p):
    """mapping_pattern : LBRACE RBRACE
                       | LBRACE mapping_items RBRACE
                       | LBRACE mapping_items COMMA RBRACE"""
    items = p[2] if len(p) > 3 else []
    for index, (key, value) in enumerate(items):
        if key is None and (index != len(items) - 1 or value.get("id") == "_"):
            _error(p.slice[1], "invalid syntax")
    p[0] = {"type": "Dict", "keys": [k for k, _ in items], "values": [v for _, v in items]}


def p_mapping_items(p):
    """mapping_items : mapping_item
                     | mapping_items COMMA mapping_item"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_mapping_item(p):
    """mapping_item : literal_pattern COLON pattern
                    | name_or_attr COLON pattern
                    | DOUBLESTAR NAME"""
    if len(p) == 3:
        p[0] = (None, {"type": "Name", "id": p[2], "_line": p.lineno(2)})
    else:
        if p[1].get("type") == "Name":      # a key is a literal or a dotted value pattern, never a capture
            _error(p.slice[1], "invalid syntax")
        p[0] = (p[1], p[3])


def p_class_pattern(p):
    """class_pattern : name_or_attr LPAR RPAR
                     | name_or_attr LPAR class_pattern_args RPAR
                     | name_or_attr LPAR class_pattern_args COMMA RPAR"""
    args = p[3] if len(p) > 4 else []
    seen_keyword = False
    for arg in args:
        if arg.get("type") == "keyword":
            seen_keyword = True
        elif seen_keyword:
            _error(p.slice[2], "positional patterns follow keyword patterns")
    p[0] = {"type": "Call", "func": p[1], "args": args}


def p_class_pattern_args(p):
    """class_pattern_args : class_pattern_arg
                          | class_pattern_args COMMA class_pattern_arg"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_class_pattern_arg(p):
    """class_pattern_arg : pattern
                         | NAME EQUAL pattern"""
    if len(p) == 2:
        p[0] = p[1]
    else:
        p[0] = {"type": "keyword", "arg": p[1], "value": p[3]}


# =============================================================================================
# expressions
# =============================================================================================
def p_star_expressions(p):
    """star_expressions : star_expr_list
                        | star_expr_list COMMA"""
    items = p[1]
    # a lone `*a` stays a Starred (CPython's AST; the compiler then says "can't use starred expression here")
    p[0] = _seq(items, len(p) == 3)


def p_star_expr_list(p):
    """star_expr_list : star_expression
                      | star_expr_list COMMA star_expression"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_star_expression(p):
    """star_expression : test
                       | STAR bitor_expr"""
    p[0] = p[1] if len(p) == 2 else {"type": "Starred", "value": p[2]}


def p_star_named_list(p):
    """star_named_list : star_named_expression
                       | star_named_list COMMA star_named_expression"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_star_named_expression(p):
    """star_named_expression : named_expression
                             | STAR bitor_expr"""
    p[0] = p[1] if len(p) == 2 else {"type": "Starred", "value": p[2]}


def p_exprlist(p):
    """exprlist : exprlist_items
                | exprlist_items COMMA"""
    items = p[1]
    # a lone starred target stays a Starred (CPython: "starred assignment target must be in a list or tuple")
    p[0] = _seq(items, len(p) == 3)


def p_exprlist_items(p):
    """exprlist_items : bitor_target
                      | exprlist_items COMMA bitor_target"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_named_expression(p):
    """named_expression : test
                        | NAME COLONEQUAL test"""
    if len(p) == 2:
        p[0] = p[1]
    else:
        p[0] = {"type": "NamedExpr", "target": {"type": "Name", "id": p[1], "_line": p.lineno(1)}, "value": p[3]}


def p_test(p):
    """test : or_test
            | or_test IF or_test ELSE test
            | lambdef"""
    if len(p) == 2:
        p[0] = p[1]
    else:
        p[0] = {"type": "IfExp", "body": p[1], "test": p[3], "orelse": p[5]}


def p_lambdef(p):
    """lambdef : LAMBDA COLON test
               | LAMBDA lambda_params COLON test"""
    if len(p) == 4:
        p[0] = {"type": "Lambda", "params": [], "body": p[3]}
    else:
        p[0] = {"type": "Lambda", "params": p[2], "body": p[4]}


def p_or_test(p):
    """or_test : and_test
               | or_test OR and_test"""
    p[0] = p[1] if len(p) == 2 else {"type": "BoolOp", "op": "or", "left": p[1], "right": p[3]}


def p_and_test(p):
    """and_test : not_test
                | and_test AND not_test"""
    p[0] = p[1] if len(p) == 2 else {"type": "BoolOp", "op": "and", "left": p[1], "right": p[3]}


def p_not_test(p):
    """not_test : comparison
                | NOT not_test"""
    p[0] = p[1] if len(p) == 2 else {"type": "UnaryOp", "op": "not", "operand": p[2]}


def p_comparison(p):
    """comparison : bitor_expr
                  | comparison comp_op bitor_expr"""
    p[0] = p[1] if len(p) == 2 else {"type": "Compare", "left": p[1], "op": p[2], "right": p[3]}


def p_comp_op(p):
    """comp_op : LESS
               | GREATER
               | EQEQUAL
               | GREATEREQUAL
               | LESSEQUAL
               | NOTEQUAL
               | IN
               | NOT IN
               | IS
               | IS NOT"""
    p[0] = p[1] if len(p) == 2 else p[1] + " " + p[2]


def _binop(p):
    return p[1] if len(p) == 2 else {"type": "BinOp", "left": p[1], "op": p[2], "right": p[3]}


def p_bitor_expr(p):
    """bitor_expr : xor_expr
                  | bitor_expr VBAR xor_expr"""
    p[0] = _binop(p)


def p_xor_expr(p):
    """xor_expr : and_expr
                | xor_expr CIRCUMFLEX and_expr"""
    p[0] = _binop(p)


def p_and_expr(p):
    """and_expr : shift_expr
                | and_expr AMPER shift_expr"""
    p[0] = _binop(p)


def p_shift_expr(p):
    """shift_expr : arith_expr
                  | shift_expr LEFTSHIFT arith_expr
                  | shift_expr RIGHTSHIFT arith_expr"""
    p[0] = _binop(p)


def p_arith_expr(p):
    """arith_expr : term
                  | arith_expr PLUS term
                  | arith_expr MINUS term"""
    p[0] = _binop(p)


def p_term(p):
    """term : factor
            | term STAR factor
            | term SLASH factor
            | term PERCENT factor
            | term DOUBLESLASH factor
            | term AT factor"""
    p[0] = _binop(p)


def p_factor(p):
    """factor : power
              | PLUS factor
              | MINUS factor
              | TILDE factor"""
    p[0] = p[1] if len(p) == 2 else {"type": "UnaryOp", "op": p[1], "operand": p[2]}


def p_power(p):
    """power : await_primary
             | await_primary DOUBLESTAR factor"""
    p[0] = _binop(p)


def p_await_primary(p):
    """await_primary : primary
                     | AWAIT primary"""
    p[0] = p[1] if len(p) == 2 else {"type": "Await", "value": p[2]}


def p_primary_atom(p):
    """primary : atom"""
    p[0] = p[1]


def p_primary_attr(p):
    """primary : primary DOT NAME"""
    p[0] = {"type": "Attribute", "value": p[1], "attr": p[3]}


def p_primary_call(p):
    """primary : primary LPAR RPAR
               | primary LPAR arglist RPAR"""
    args = p[3] if len(p) == 5 else []
    _check_call_args(args, p.slice[2])
    p[0] = {"type": "Call", "func": p[1], "args": args}
    sole = args[0] if len(args) == 1 and isinstance(args[0], dict) else None
    if sole is not None and sole.get("type") == "GeneratorExp" and not sole.get("_paren") \
            and STATE.get("recorder") is not None:
        # CPython places a sole generator argument at the call's parentheses
        STATE["recorder"].positions[id(args[0])] = (p.slice[2].lexpos, p.slice[len(p) - 1].endlexpos)


def p_primary_subscript(p):
    """primary : primary LSQB slices RSQB"""
    p[0] = {"type": "Subscript", "value": p[1], "slice": p[3]}


def p_slices(p):
    """slices : slice_list
              | slice_list COMMA"""
    p[0] = _seq(p[1], len(p) == 3 or (len(p[1]) == 1 and p[1][0].get("type") == "Starred"))


def p_slice_list(p):
    """slice_list : slice_item
                  | slice_list COMMA slice_item"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_slice_item(p):
    """slice_item : named_expression
                  | STAR bitor_expr
                  | slice"""
    p[0] = p[1] if len(p) == 2 else {"type": "Starred", "value": p[2]}


def p_slice(p):
    """slice : COLON
             | COLON test
             | test COLON
             | test COLON test
             | COLON COLON
             | COLON COLON test
             | COLON test COLON
             | COLON test COLON test
             | test COLON COLON
             | test COLON COLON test
             | test COLON test COLON
             | test COLON test COLON test"""
    parts = [None, None, None]
    index = 0
    for item in list(p)[1:]:
        if item == ":":
            index += 1
        else:
            parts[index] = item
    p[0] = {"type": "Slice", "lower": parts[0], "upper": parts[1], "step": parts[2]}


# -- arguments ------------------------------------------------------------------------------------
def p_arglist(p):
    """arglist : arg_items
               | arg_items COMMA"""
    if len(p) == 3 and any(isinstance(a, dict) and a.get("type") == "GeneratorExp" and not a.get("_paren")
                           for a in p[1]):
        _error(p.slice[2], "Generator expression must be parenthesized")
    p[0] = p[1]


def p_arg_items(p):
    """arg_items : argument
                 | arg_items COMMA argument"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_argument(p):
    """argument : named_expression
                | named_expression for_if_clauses
                | test EQUAL test
                | STAR test
                | DOUBLESTAR test"""
    if len(p) == 2:
        p[0] = p[1]
    elif p[1] == "*":
        p[0] = {"type": "Starred", "value": p[2]}
    elif p[1] == "**":
        p[0] = {"type": "DictUnpack", "value": p[2]}
    elif len(p) == 3:
        p[0] = {"type": "GeneratorExp", "elt": p[1], "generators": p[2]}
    else:
        target = p[1]
        if isinstance(target, dict) and target.get("type") == "Constant" and target.get("value") in (None, True, False):
            _error(p.slice[1], f"cannot assign to {target['value']}")
        elif not isinstance(target, dict) or target.get("type") != "Name" or target.get("_paren"):
            _error(p.slice[2], 'expression cannot contain assignment, perhaps you meant "=="?')
        p[0] = {"type": "keyword", "arg": target.get("id", "?") if isinstance(target, dict) else "?",
                "value": p[3]}


# -- comprehensions -------------------------------------------------------------------------------
def p_for_if_clauses(p):
    """for_if_clauses : for_clause
                      | for_if_clauses for_clause
                      | for_if_clauses IF or_test"""
    if len(p) == 2:
        p[0] = [p[1]]
    elif len(p) == 3:
        p[1].append(p[2])
        p[0] = p[1]
    else:
        p[1][-1]["ifs"].append(p[3])
        p[0] = p[1]


def p_for_clause(p):
    """for_clause : FOR exprlist IN or_test
                  | ASYNC FOR exprlist IN or_test"""
    if len(p) == 5:
        p[0] = {"target": p[2], "iter": p[4], "ifs": [], "is_async": False}
    else:
        p[0] = {"target": p[3], "iter": p[5], "ifs": [], "is_async": True}
    _check_target(p[0]["target"], "comp", p.slice[len(p) - 3])


# -- yield ----------------------------------------------------------------------------------
def p_yield_expr(p):
    """yield_expr : YIELD
                  | YIELD star_expressions
                  | YIELD FROM test"""
    if len(p) == 4:
        p[0] = {"type": "YieldFrom", "value": p[3]}
    else:
        p[0] = {"type": "Yield", "value": p[2] if len(p) == 3 else None}


# -- atoms --------------------------------------------------------------------------------------
def p_atom_name(p):
    """atom : NAME"""
    p[0] = {"type": "Name", "id": p[1], "_line": p.lineno(1)}


def p_atom_number(p):
    """atom : NUMBER"""
    p[0] = {"type": "Num", "value": p[1], "_line": p.lineno(1)}


def p_atom_constant(p):
    """atom : TRUE
            | FALSE
            | NONE
            | ELLIPSIS"""
    p[0] = {"type": "Constant", "value": {"True": True, "False": False, "None": None, "...": "..."}[p[1]]}


def p_atom_strings(p):
    """atom : strings"""
    p[0] = p[1]


def p_strings(p):
    """strings : string_pieces"""
    p[0] = _make_str(p[1], p.lineno(1))


def p_string_pieces(p):
    """string_pieces : string_piece
                     | string_pieces string_piece"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[2])
        p[0] = p[1]


def p_string_piece(p):
    """string_piece : STRING"""
    try:
        piece = _literal_piece(p[1])
    except LiteralError as error:                    # a truncated \x / \u escape, non-ASCII bytes
        _error(p.slice[1], str(error))
        piece = {"raw": p[1], "prefix": "", "value": p[1], "bytes": False, "f": False}
    except (ValueError, KeyError) as error:          # a malformed \N{...} escape
        _error(p.slice[1], f"(unicode error) {error}")
        piece = {"raw": p[1], "prefix": "", "value": p[1], "bytes": False, "f": False}
    piece["body"] = (p.slice[1].lexpos, p.slice[1].endlexpos)   # CPython: the whole token inside an f-string
    p[0] = piece


def p_string_piece_f(p):
    """string_piece : FSTRING_START fstring_parts FSTRING_END"""
    start = p.slice[1].lexpos
    end = p.slice[3].endlexpos
    prefix = p[1].rstrip("'\"").lower()
    p[0] = {"raw": _span_text(start, end), "prefix": prefix, "f": True, "bytes": False,
            "parts": p[2]}


def p_fstring_parts(p):
    """fstring_parts :
                     | fstring_parts fstring_middle
                     | fstring_parts fstring_field"""
    if len(p) == 1:
        p[0] = []
    else:
        _add_part(p[1], p[2])
        p[0] = p[1]


def _add_part(parts, part):
    for item in (part if isinstance(part, list) else [part]):
        if isinstance(item, str) and item == "" and not (parts and isinstance(parts[-1], str)):
            continue
        if isinstance(item, str) and parts and isinstance(parts[-1], str):
            parts[-1] = _join(parts[-1], item)
        else:
            parts.append(item)


def p_fstring_middle(p):
    """fstring_middle : FSTRING_MIDDLE"""
    token = p.slice[1]
    text = token.value
    end = token.endlexpos
    source = STATE["text"]
    if text[-1:] in ("{", "}") and source[end:end + 1] == text[-1]:
        end += 1          # the second brace of "{{" / "}}" belongs to the literal, tokenize skips it
    try:
        value = text if getattr(token, "fraw", False) else decode_escapes(text)
    except LiteralError as error:
        _error(token, str(error))
        value = text
    except (ValueError, KeyError) as error:          # a malformed \N{...} escape
        _error(token, f"(unicode error) {error}")
        value = text
    p[0] = LitPart(value, (token.lexpos, end))


def p_fstring_field(p):
    """fstring_field : LBRACE fstring_expr fstring_debug fstring_conversion fstring_spec RBRACE"""
    debug = None
    if p[3]:
        # the text from "{" to the conversion / format spec / "}", "=" and spaces included
        begin = p.slice[1].lexpos + 1
        end = None
        for symbol in (p.slice[4], p.slice[5]):
            span = getattr(symbol, "span", None)
            if span is not None:
                end = span[0]
                break
        if end is None:
            end = p.slice[6].lexpos
        debug = LitPart(_without_comments(_span_text(begin, end)), (begin, end))
    conversion = p[4]
    spec = p[5]
    if debug is not None and conversion is None and spec is None:
        conversion = "r"
    node = {"type": "FormattedValue", "value": p[2], "conversion": conversion, "format_spec": None}
    if spec is not None:
        node["format_spec"] = _finish_parts(spec, node, "format_spec")
        recorder = STATE.get("recorder")
        if recorder is not None:
            recorder.extra[(id(node), "format_spec")] = (p.slice[5].span[0] if getattr(p.slice[5], "span", None)
                                                         else p.slice[6].lexpos, p.slice[6].lexpos)
    _fix(node, p.slice[1], p.slice[6])
    if debug is not None:
        p[0] = [debug, node]
    else:
        p[0] = node


def _without_comments(text):
    """The `=` debug text as CPython keeps it: comments inside the field are dropped."""
    if "#" not in text:
        return text
    out = []
    i = 0
    n = len(text)
    quote = None
    while i < n:
        c = text[i]
        if quote is None and c == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if quote is None and c in "'\"":
            quote = text[i:i + 3] if text[i:i + 3] in ("'''", '"""') else c
            out.append(quote)
            i += len(quote)
            continue
        if quote is not None and text.startswith(quote, i):
            out.append(quote)
            i += len(quote)
            quote = None
            continue
        out.append(c)
        i += 1
    return "".join(out)


def p_fstring_expr(p):
    """fstring_expr : star_expressions
                    | yield_expr"""
    p[0] = p[1]


def p_fstring_debug(p):
    """fstring_debug :
                     | EQUAL"""
    p[0] = len(p) == 2


def p_fstring_conversion(p):
    """fstring_conversion :
                          | EXCLAMATION NAME"""
    p[0] = p[2] if len(p) == 3 else None
    if p[0] is not None and p[0] not in ("s", "r", "a"):        # CPython (audit L1)
        _error(p.slice[2], f"f-string: invalid conversion character '{p[0]}': expected 's', 'r', or 'a'")


def p_fstring_spec(p):
    """fstring_spec :
                    | COLON fstring_spec_parts"""
    p[0] = p[2] if len(p) == 3 else None


def p_fstring_spec_parts(p):
    """fstring_spec_parts :
                          | fstring_spec_parts fstring_middle
                          | fstring_spec_parts fstring_field"""
    if len(p) == 1:
        p[0] = []
    else:
        _add_part(p[1], p[2])
        p[0] = p[1]


def p_atom_paren(p):
    """atom : LPAR RPAR
            | LPAR yield_expr RPAR
            | LPAR star_named_list RPAR
            | LPAR star_named_list COMMA RPAR"""
    if len(p) == 3:
        p[0] = _paren({"type": "Tuple", "elts": []})
    elif isinstance(p[2], dict):
        p[0] = _paren(p[2])
    elif len(p) == 4 and len(p[2]) == 1 and p[2][0].get("type") != "Starred":
        p[0] = _paren(p[2][0])
    elif len(p) == 4 and len(p[2]) == 1:
        _error(p.slice[2], "cannot use starred expression here")
        p[0] = _paren({"type": "Tuple", "elts": p[2]})
    else:
        p[0] = _paren({"type": "Tuple", "elts": p[2]})


def p_atom_genexp(p):
    """atom : LPAR named_expression for_if_clauses RPAR"""
    p[0] = _paren({"type": "GeneratorExp", "elt": p[2], "generators": p[3]})


def p_atom_list(p):
    """atom : LSQB RSQB
            | LSQB star_named_list RSQB
            | LSQB star_named_list COMMA RSQB"""
    p[0] = {"type": "List", "elts": p[2] if len(p) > 3 else []}


def p_atom_listcomp(p):
    """atom : LSQB named_expression for_if_clauses RSQB"""
    p[0] = {"type": "ListComp", "elt": p[2], "generators": p[3]}


def p_atom_dict(p):
    """atom : LBRACE RBRACE
            | LBRACE dict_items RBRACE
            | LBRACE dict_items COMMA RBRACE"""
    items = p[2] if len(p) > 3 else []
    p[0] = {"type": "Dict", "keys": [k for k, _ in items], "values": [v for _, v in items]}


def p_dict_items(p):
    """dict_items : dict_item
                  | dict_items COMMA dict_item"""
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[1].append(p[3])
        p[0] = p[1]


def p_dict_item(p):
    """dict_item : test COLON test
                 | DOUBLESTAR bitor_expr"""
    p[0] = (None, p[2]) if len(p) == 3 else (p[1], p[3])


def p_atom_set(p):
    """atom : LBRACE star_named_list RBRACE
            | LBRACE star_named_list COMMA RBRACE"""
    p[0] = {"type": "Set", "elts": p[2]}


def p_atom_setcomp(p):
    """atom : LBRACE named_expression for_if_clauses RBRACE"""
    p[0] = {"type": "SetComp", "elt": p[2], "generators": p[3]}


def p_atom_dictcomp(p):
    """atom : LBRACE test COLON test for_if_clauses RBRACE"""
    p[0] = {"type": "DictComp", "key": p[2], "value": p[4], "generators": p[5]}


def p_error(p):
    errors = STATE.setdefault("errors", [])
    if p is None:
        errors.append((None, "EOF", ""))
    else:
        errors.append((getattr(p, "lexpos", None), p.type, p.value))
