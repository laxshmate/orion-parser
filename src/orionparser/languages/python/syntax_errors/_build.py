"""Generate ``generated_parser.py`` from CPython's ``Grammar/python.gram`` (build time only).

    python -m orionparser.languages.python.syntax_errors._build C:/path/to/cpython-3.13.1

It uses CPython's own grammar tool (``Tools/peg_generator/pegen``) to read the grammar and to make
the same auxiliary rules (``_loop0_N`` / ``_gather_N`` / ``_tmp_N``) and the same per-alternative
decisions (memoisation, left recursion, ``invalid_`` guards, ``*_without_invalid``) as the C code
generator that builds CPython's ``Parser/parser.c``.  Instead of C it emits Python that follows the
generated C line by line: the same order of token fetches, the same memo table, the same
``call_invalid_rules`` switch.  The C actions are translated to Python expressions
(:func:`translate`); the helpers they call live in ``runtime.py``.

Derived from CPython (Copyright (c) 2001 Python Software Foundation; All Rights Reserved),
licensed under the PSF License Agreement — see LICENSE-PSF.txt in this directory.
"""
from __future__ import annotations

import ast as _ast
import io
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

ENUMS = {
    # operator, boolop, unaryop, cmpop, expr_context
    "Add", "Sub", "Mult", "MatMult", "Div", "Mod", "Pow", "LShift", "RShift", "BitOr", "BitXor", "BitAnd",
    "FloorDiv", "And", "Or", "Invert", "Not", "UAdd", "USub", "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "Is",
    "IsNot", "In", "NotIn", "Load", "Store", "Del",
}
TARGET_TYPES = {"STAR_TARGETS", "DEL_TARGETS", "FOR_TARGETS"}
CONSTANTS = {"NULL": "None", "Py_None": "None", "Py_True": "True", "Py_False": "False", "Py_Ellipsis": "...",
             "EXTRA": "_sl, _sc, _el, _ec, None"}
TYPE_WORDS = re.compile(r"^(?:\w+_ty|asdl_\w+|void|Token|AugOperator|StarEtc|SlashWithDefault|NameDefaultPair|"
                        r"KeyValuePair|KeyPatternPair|CmpopExprPair|KeywordOrStarred|ResultTokenWithMetadata|"
                        r"expr_ty|PyObject|int|char)$")


# ---------------------------------------------------------------------------------------------
# C action -> Python expression
# ---------------------------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:\\.|[^"\\])*")
  | (?P<chr>'(?:\\.|[^'\\])')
  | (?P<num>\d+)
  | (?P<id>[A-Za-z_]\w*)
  | (?P<op>->|==|!=|&&|\|\||<=|>=|[-+*/%<>!?:,.()\[\]&])
""", re.VERBOSE)


def _c_tokens(text):
    out = []
    pos = 0
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise ValueError(f"cannot tokenize C action at {text[pos:pos + 20]!r}: {text!r}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "ws":
            continue
        out.append((kind, m.group()))
    return out


class _CExpr:
    """A recursive-descent reader of the C expressions used in python.gram's actions."""

    def __init__(self, text, varmap):
        self.toks = _c_tokens(text)
        self.i = 0
        self.varmap = varmap
        self.text = text

    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else (None, None)

    def take(self, value=None):
        tok = self.peek()
        if value is not None and tok[1] != value:
            raise ValueError(f"expected {value!r}, got {tok!r} in {self.text!r}")
        self.i += 1
        return tok

    def parse(self):
        out = self.ternary()
        if self.i != len(self.toks):
            raise ValueError(f"trailing tokens {self.toks[self.i:]} in {self.text!r}")
        return out

    def ternary(self):
        cond = self.oror()
        if self.peek()[1] == "?":
            self.take("?")
            yes = self.ternary()
            self.take(":")
            no = self.ternary()
            return f"({yes} if A.truth({cond}) else {no})"
        return cond

    def oror(self):
        left = self.andand()
        while self.peek()[1] == "||":
            self.take()
            right = self.andand()
            left = f"(A.truth({left}) or A.truth({right}))"
        return left

    def andand(self):
        left = self.equality()
        while self.peek()[1] == "&&":
            self.take()
            right = self.equality()
            left = f"(A.truth({left}) and A.truth({right}))"
        return left

    def equality(self):
        left = self.additive()
        while self.peek()[1] in ("==", "!=", "<", ">", "<=", ">="):
            op = self.take()[1]
            right = self.additive()
            left = f"({left} {op} {right})"
        return left

    def additive(self):
        left = self.unary()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            right = self.unary()
            left = f"({left} {op} {right})"
        return left

    def _is_cast(self):
        if self.peek()[1] != "(":
            return False
        k = 1
        kind, word = self.peek(k)
        if kind != "id" or not TYPE_WORDS.match(word):
            return False
        k += 1
        while self.peek(k)[1] == "*":
            k += 1
        return self.peek(k)[1] == ")"

    def unary(self):
        tok = self.peek()
        if tok[1] == "!":
            self.take()
            return f"(not A.truth({self.unary()}))"
        if tok[1] == "-":
            self.take()
            return f"(-{self.unary()})"
        if self._is_cast():
            self.take("(")
            while self.peek()[1] != ")":
                self.take()
            self.take(")")
            return self.unary()
        return self.postfix()

    def postfix(self):
        tok = self.peek()
        head_is_p = tok == ("id", "p")
        expr = self.primary()
        while True:
            tok = self.peek()
            if tok[1] == "->" or tok[1] == ".":
                self.take()
                name = self.take()[1]
                if name == "v" and self.peek()[1] == ".":
                    self.take(".")
                    self.take()            # the kind
                    self.take(".")
                    name = self.take()[1]
                if head_is_p and name == "arena":
                    expr = "None"
                else:
                    expr = f"{expr}.{name}"
                head_is_p = False
            elif tok[1] == "[":
                self.take("[")
                index = self.ternary()
                self.take("]")
                expr = f"{expr}[{index}]"
                head_is_p = False
            else:
                return expr

    def args(self):
        self.take("(")
        out = []
        if self.peek()[1] != ")":
            out.append(self.ternary())
            while self.peek()[1] == ",":
                self.take()
                out.append(self.ternary())
        self.take(")")
        return out

    def primary(self):
        kind, word = self.peek()
        if word == "(":
            self.take()
            inner = self.ternary()
            self.take(")")
            return f"({inner})"
        if kind == "num":
            self.take()
            return word
        if kind == "str":
            parts = []
            while self.peek()[0] == "str":
                parts.append(_ast.literal_eval(self.take()[1]))
            return repr("".join(parts))
        if kind == "chr":
            self.take()
            return repr(_ast.literal_eval(word))
        if kind != "id":
            raise ValueError(f"unexpected {word!r} in {self.text!r}")
        self.take()
        if self.peek()[1] == "(":
            # a call: macros first
            if word in ("CHECK", "CHECK_NULL_ALLOWED"):
                self.take("(")
                self._skip_type()
                self.take(",")
                inner = self.ternary()
                self.take(")")
                return inner
            if word == "CHECK_VERSION":
                self.take("(")
                self._skip_type()
                self.take(",")
                self.ternary()                 # version
                self.take(",")
                self.ternary()                 # message
                self.take(",")
                inner = self.ternary()
                self.take(")")
                return f"A.CHECK_VERSION(p, {inner})"
            if word in ("PyPegen_last_item", "PyPegen_first_item"):
                self.take("(")
                seq = self.ternary()
                self.take(",")
                self._skip_type()
                self.take(")")
                return f"{seq}[-1]" if word == "PyPegen_last_item" else f"{seq}[0]"
            args = self.args()
            if word == "asdl_seq_LEN":
                return f"len({args[0]})"
            if word == "asdl_seq_GET":
                return f"{args[0]}[{args[1]}]"
            if word == "PyErr_Occurred":
                return "A.PyErr_Occurred(p)"
            if word == "NEW_TYPE_COMMENT":
                return "None"
            if word == "PyBytes_AS_STRING":
                return f"A.bytes_as_string({args[0]})"
            if word.startswith("RAISE_"):
                if word == "RAISE_ERROR_KNOWN_LOCATION":
                    return f"A.{word}({', '.join(args)})"
                return f"A.{word}(p, {', '.join(args)})"
            if word.startswith("_PyAST_"):
                return f"A.{word}({', '.join(args)})"
            if word.startswith("_PyPegen_"):
                return f"A.{word}({', '.join(args)})"
            raise ValueError(f"unknown function {word} in {self.text!r}")
        if word in CONSTANTS:
            return CONSTANTS[word]
        if word == "p":
            return "p"
        if word in ENUMS or word in TARGET_TYPES:
            return repr(word)
        if word.endswith("_kind"):
            return repr(word[:-5])
        if word.startswith("PyExc_"):
            return repr(word[6:])
        if word in self.varmap:
            return self.varmap[word]
        raise ValueError(f"unknown name {word} in {self.text!r}")

    def _skip_type(self):
        while self.peek()[1] not in (",", ")"):
            self.take()


# actions that may raise (their alternative is recorded as the error's site: list_cpython_syntax_errors.py)
_RAISING = re.compile(r"RAISE|_PyPegen_(?:arguments_parsing_error|nonparen_genexp_in_call|check_fstring_conversion|"
                      r"formatted_value|concatenate_strings|ensure_real|ensure_imaginary|constant_from_string|"
                      r"decoded_constant_from_token|constant_from_token|joined_str|setup_full_format_spec|"
                      r"check_barry_as_flufl)")


def translate(action, varmap):
    return _CExpr(action, varmap).parse()


# ---------------------------------------------------------------------------------------------
# the emitter
# ---------------------------------------------------------------------------------------------
def build(cpython):
    cpython = Path(cpython)
    sys.path.insert(0, str(cpython / "Tools" / "peg_generator"))
    from pegen.build import build_parser, generate_token_definitions
    from pegen.c_generator import CParserGenerator, NodeTypes
    from pegen.grammar import (Cut, Forced, Gather, Group, Leaf, NameLeaf, NegativeLookahead, Opt,
                               PositiveLookahead, Repeat0, Repeat1, Rhs, StringLeaf)

    grammar_file = cpython / "Grammar" / "python.gram"
    grammar, _, _ = build_parser(str(grammar_file))
    with open(cpython / "Grammar" / "Tokens") as handle:
        all_tokens, exact_tokens, non_exact_tokens = generate_token_definitions(handle)

    class Emitter(CParserGenerator):
        def emit(self):
            self.collect_rules()
            out = self.file
            w = out.write
            w('"""Generated by _build.py from CPython 3.13 Grammar/python.gram -- do not edit.\n\n'
              'Derived from CPython (Copyright (c) 2001 Python Software Foundation; All Rights Reserved),\n'
              'licensed under the PSF License Agreement -- see LICENSE-PSF.txt in this directory.\n"""\n')
            w("# fmt: off\n# flake8: noqa\nfrom token import *\n"
              "from orionparser.languages.python.syntax_errors import runtime as A\n\n")
            w(f"KEYWORDS = {dict(sorted(self.keywords.items()))!r}\n")
            w(f"SOFT_KEYWORDS = {sorted(self.soft_keywords)!r}\n\n\n")
            w("class GeneratedParser(A.ParserBase):\n")
            w("    KEYWORDS = KEYWORDS\n    SOFT_KEYWORDS = SOFT_KEYWORDS\n\n")
            for name, rule in list(self.all_rules.items()):
                self.emit_rule(name, rule)
            w("\n\nRULE_NAMES = %r\n" % sorted(self.all_rules))
            w("MEMO_RULES = %r\n" % sorted(n for n, r in self.all_rules.items() if r.memo and not r.left_recursive))
            w("LEFT_RECURSIVE = %r\n" % sorted(n for n, r in self.all_rules.items() if r.left_recursive))

        # -- helpers ---------------------------------------------------------------------
        def line(self, depth, text):
            self.file.write("    " * depth + text + "\n")

        def py_name(self, cname):
            return "v_" + cname

        def call_expr(self, call):
            """Python for a FunctionCall of the C generator (no assignment)."""
            fn = call.function
            args = [str(a) for a in call.arguments]
            if fn.endswith("_rule") and args == ["p"]:
                return f"p.r_{fn[:-5]}()"
            if fn == "_PyPegen_expect_token":
                return f"p.expect_token({args[1]})"
            if fn == "_PyPegen_expect_soft_keyword":
                return f"p.expect_soft_keyword({args[1]})"
            if fn in ("_PyPegen_name_token", "_PyPegen_number_token", "_PyPegen_string_token",
                      "_PyPegen_soft_keyword_token"):
                return f"p.{fn[9:]}()"
            raise ValueError(f"call {call}")

        def call_ref(self, call):
            """(function, extra args) for a lookahead."""
            fn = call.function
            args = [str(a) for a in call.arguments]
            if fn.endswith("_rule"):
                return f"p.r_{fn[:-5]}", []
            if fn == "_PyPegen_expect_token":
                return "p.expect_token", [args[1]]
            if fn == "_PyPegen_expect_soft_keyword":
                return "p.expect_soft_keyword", [args[1]]
            if fn in ("_PyPegen_name_token", "_PyPegen_number_token", "_PyPegen_string_token",
                      "_PyPegen_soft_keyword_token"):
                return f"p.{fn[9:]}", []
            raise ValueError(f"lookahead call {call}")

        def item_condition(self, item):
            """(python condition, variable or None) for one NamedItem of an alternative."""
            node = item.item
            if isinstance(node, (PositiveLookahead, NegativeLookahead)):
                inner = self.callmakervisitor.generate_call(node.node)
                fn, extra = self.call_ref(inner)
                positive = 1 if isinstance(node, PositiveLookahead) else 0
                return f"p.lookahead({positive}, {', '.join([fn] + extra)})", None
            call = self.callmakervisitor.generate_call(node)
            var = item.name if item.name else call.assigned_variable
            if var is not None:
                var = self.dedupe(var)
            pv = self.py_name(var) if var else None
            if isinstance(node, Cut):
                return f"({pv} := True)", var
            if isinstance(node, Forced):
                inner_node = node.node
                if isinstance(inner_node, Leaf):
                    val = _ast.literal_eval(inner_node.value)
                    site = f"python.gram:{self.cur_site}:&&'{val}'"
                    return (f"({pv} := p.expect_forced_token({exact_tokens[val]}, {val!r}, {site!r})) is not None",
                            var)
                inner = self.callmakervisitor.visit(inner_node.rhs)
                site = f"python.gram:{self.cur_site}:&&({inner_node.rhs})"
                return (f"({pv} := p.expect_forced_result({self.call_expr(inner)}, "
                        f"{str(inner_node.rhs)!r}, {site!r})) is not None", var)
            if isinstance(node, Opt):
                inner = self.callmakervisitor.generate_call(node.node)
                return f"(({pv} := {self.call_expr(inner)}) is not None or True)", var
            return f"({pv} := {self.call_expr(call)}) is not None", var

        def emit_rule(self, name, rule):
            is_loop = rule.is_loop()
            is_gather = rule.is_gather()
            rhs = rule.flatten()
            leader = rule.left_recursive and rule.leader
            memoize = rule.memo and not rule.left_recursive
            without_invalid = name.endswith("without_invalid")
            has_extra = any(alt.action and "EXTRA" in alt.action for alt in rhs.alts)
            body = f"r_{name}_raw" if leader else f"r_{name}"
            line = self.line
            line(1, f"# {str(rule).splitlines()[0][:150]}")
            if leader:
                line(1, f"def r_{name}(p):")
                line(2, "p.enter()")
                line(2, f"hit, res = p.is_memoized({name!r})")
                line(2, "if hit:")
                line(3, "p.level -= 1")
                line(3, "return res")
                line(2, "mark = p.mark")
                line(2, "resmark = p.mark")
                line(2, "while True:")
                line(3, f"p.update_memo(mark, {name!r}, res)")
                line(3, "p.mark = mark")
                line(3, f"raw = p.{body}()")
                line(3, "if raw is None or p.mark <= resmark:")
                line(4, "break")
                line(3, "resmark = p.mark")
                line(3, "res = raw")
                line(2, "p.mark = resmark")
                line(2, "p.level -= 1")
                line(2, "return res")
                line(0, "")
            line(1, f"def {body}(p):")
            line(2, "p.enter()")
            if without_invalid:
                line(2, "prev_invalid = p.call_invalid_rules")
                line(2, "p.call_invalid_rules = 0")
            ret_prefix = "p.call_invalid_rules = prev_invalid; " if without_invalid else ""
            if is_loop:
                if memoize:
                    line(2, f"hit, res = p.is_memoized({name!r})")
                    line(2, "if hit:")
                    line(3, f"{ret_prefix}p.level -= 1; return res")
                line(2, "mark = p.mark")
                line(2, "start_mark = p.mark")
                line(2, "children = []")
                if has_extra:
                    self.emit_extra_start(2)
                assert len(rhs.alts) == 1
                alt = rhs.alts[0]
                self.cur_site = f"{name}:1"
                with self.local_variable_context():
                    conds = [self.item_condition(it) for it in alt.items]
                    names = list(self.local_variable_names)
                line(2, "while " + " and ".join(c for c, _ in conds) + ":")
                if alt.action and "EXTRA" in alt.action:
                    self.emit_extra_end(3, ret_prefix)
                line(3, "res = " + self.action_expr(alt, names, is_gather))
                line(3, "children.append(res)")
                line(3, "mark = p.mark")
                line(2, "p.mark = mark")
                if name.startswith("_loop1"):
                    line(2, "if not children:")
                    line(3, f"{ret_prefix}p.level -= 1; return None")
                if memoize:
                    line(2, f"p.insert_memo(start_mark, {name!r}, children)")
                line(2, f"{ret_prefix}p.level -= 1")
                line(2, "return children")
                line(0, "")
                return
            if memoize:
                line(2, f"hit, res = p.is_memoized({name!r})")
                line(2, "if hit:")
                line(3, f"{ret_prefix}p.level -= 1; return res")
            line(2, "mark = p.mark")
            if has_extra:
                self.emit_extra_start(2, ret_prefix)
            done = (f"p.insert_memo(mark, {name!r}, res); " if memoize else "") + ret_prefix + "p.level -= 1; return res"
            for altno, alt in enumerate(rhs.alts, 1):
                self.cur_site = f"{name}:{altno}"
                guarded = len(alt.items) == 1 and str(alt.items[0]).startswith("invalid_")
                depth = 2
                if guarded:
                    line(2, "if p.call_invalid_rules:")
                    depth = 3
                line(depth, f"# {str(alt)[:140]}")
                with self.local_variable_context():
                    conds = [self.item_condition(it) for it in alt.items]
                    names = list(self.local_variable_names)
                has_cut = any(isinstance(it.item, Cut) for it in alt.items)
                if has_cut:
                    line(depth, "v__cut_var = False")
                line(depth, "if " + " and ".join(c for c, _ in conds) + ":")
                if alt.action and "EXTRA" in alt.action:
                    self.emit_extra_end(depth + 1, ret_prefix)
                if alt.action and _RAISING.search(alt.action):
                    line(depth + 1, f"p.action_site = {('python.gram:' + self.cur_site)!r}")
                line(depth + 1, "res = " + self.action_expr(alt, names, is_gather))
                line(depth + 1, done)
                line(depth, "p.mark = mark")
                if has_cut:
                    line(depth, "if v__cut_var:")
                    line(depth + 1, f"{ret_prefix}p.level -= 1; return None")
            line(2, "res = None")
            line(2, done)
            line(0, "")

        def emit_extra_start(self, depth, ret_prefix=""):
            self.line(depth, "if p.mark == p.fill:")
            self.line(depth + 1, "p.fill_token()")
            self.line(depth, "_t0 = p.tokens[mark]")
            self.line(depth, "_sl = _t0.lineno; _sc = _t0.col_offset")

        def emit_extra_end(self, depth, ret_prefix=""):
            self.line(depth, "_t1 = p.get_last_nonwhitespace_token()")
            self.line(depth, "if _t1 is None:")
            self.line(depth + 1, f"{ret_prefix}p.level -= 1; return None")
            self.line(depth, "_el = _t1.end_lineno; _ec = _t1.end_col_offset")

        def action_expr(self, alt, names, is_gather):
            if alt.action:
                varmap = {}
                for n in names:
                    varmap.setdefault(n, self.py_name(n))
                # names a C action may use that dedupe renamed keep pointing to the first one
                return translate(alt.action, varmap)
            if len(names) > 1:
                if is_gather:
                    assert len(names) == 2
                    return f"A._PyPegen_seq_insert_in_front(p, {self.py_name(names[0])}, {self.py_name(names[1])})"
                return "A._PyPegen_dummy_name(p)"
            return self.py_name(names[0])

    # the AST node table (Parser/Python.asdl as the ast module of the running 3.13 exposes it)
    table = {}
    for cname in dir(_ast):
        cls = getattr(_ast, cname)
        if (isinstance(cls, type) and issubclass(cls, _ast.AST) and cls is not _ast.AST and cls.__module__ == "ast"
                and (cls._fields or not cls.__subclasses__()) and cname not in ("Num", "Str", "Bytes", "NameConstant", "Ellipsis",
                                                               "Index", "ExtSlice", "Suite", "Param", "AugLoad",
                                                               "AugStore", "slice")):
            table[cname] = (tuple(cls._fields), "lineno" in getattr(cls, "_attributes", ()))
    (HERE / "asdl.py").write_text(
        '"""AST node fields (CPython 3.13 Parser/Python.asdl), generated by _build.py."""\n\n'
        f"NODES = {dict(sorted(table.items()))!r}\n", encoding="utf-8", newline="\n")

    buffer = io.StringIO()
    emitter = Emitter(grammar, all_tokens, exact_tokens, non_exact_tokens, buffer)
    emitter.emit()
    code = buffer.getvalue()
    compile(code, "generated_parser.py", "exec")
    (HERE / "generated_parser.py").write_text(code, encoding="utf-8", newline="\n")
    print(f"generated_parser.py: {code.count(chr(10))} lines, {len(emitter.all_rules)} rules")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "C:/tmp/orion-py/dl/cpython-3.13.1")
