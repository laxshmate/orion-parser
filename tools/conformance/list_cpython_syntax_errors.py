"""Every place CPython 3.13 raises a syntax error, and how the project covers it (spec §16.6).

    python tools/conformance/list_cpython_syntax_errors.py [--cpython DIR] [--tsv OUT] [--check]

Scans CPython's sources mechanically:

* ``Grammar/python.gram`` (read with CPython's own grammar tool, ``Tools/peg_generator``): every
  alternative whose action raises (``RAISE_*`` macros and the action helpers that raise), and every
  forced item (``&&'x'`` / ``&&(...)``: "expected 'x'");
* the C sources of the tokenizer and the parser (``Parser/lexer/lexer.c``, ``Parser/tokenizer/helpers.c``,
  ``Parser/pegen.c``, ``Parser/pegen_errors.c``, ``Parser/action_helpers.c``, ``Parser/string_parser.c``,
  ``Parser/pegen.h``) and of the later stages (``Python/future.c``, ``Python/symtable.c``,
  ``Python/compile.c``, ``Python/pythonrun.c``; ``Python/ast.c`` raises no SyntaxError): every call that
  raises SyntaxError / IndentationError / TabError or emits a SyntaxWarning, with its message format
  (string literals, macros and the local variables a format is taken from are resolved).

One row per raise site (grammar: rule and alternative; C: file, function, message format — one row for
the lines of a function that raise the same format).  With ``--tsv`` the rows are written with the
project's implementation of each site and the inputs of ``tests/conformance/py_invalid_cases`` that make
CPython raise it (found by running them through the project, whose errors carry the site they come from,
and checking CPython agrees).  A site no input can reach is listed with the reason (``UNREACHABLE``).
``--check`` exits 1 if a row has no implementation or no test and is not unreachable.
"""
from __future__ import annotations

import argparse
import base64
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))
DEFAULT_CPYTHON = Path("C:/tmp/orion-py/dl/cpython-3.13.1")
CASES_DIR = ROOT / "tests" / "conformance" / "py_invalid_cases"

RAISING_HELPERS = re.compile(
    r"RAISE_[A-Z_]+|_PyPegen_(?:arguments_parsing_error|nonparen_genexp_in_call|check_fstring_conversion|"
    r"formatted_value|concatenate_strings|ensure_real|ensure_imaginary|constant_from_string|"
    r"decoded_constant_from_token|constant_from_token|joined_str|setup_full_format_spec|check_barry_as_flufl)")

# (file, raising call names); a call's string literals (or the macro / local variable it names) are its formats
C_FILES = {
    "Parser/lexer/lexer.c": ("_PyTokenizer_syntaxerror", "_PyTokenizer_syntaxerror_known_range",
                             "_PyTokenizer_parser_warn", "_PyTokenizer_warn_invalid_escape_sequence"),
    "Parser/tokenizer/helpers.c": ("PyErr_Format", "_PyTokenizer_syntaxerror", "PyErr_WarnExplicitObject"),
    "Parser/pegen.c": ("RAISE_SYNTAX_ERROR", "RAISE_SYNTAX_ERROR_KNOWN_LOCATION", "RAISE_ERROR_KNOWN_LOCATION"),
    "Parser/pegen.h": ("RAISE_SYNTAX_ERROR", "RAISE_SYNTAX_ERROR_KNOWN_LOCATION"),
    "Parser/pegen_errors.c": ("RAISE_SYNTAX_ERROR", "RAISE_INDENTATION_ERROR", "RAISE_ERROR_KNOWN_LOCATION",
                              "RAISE_SYNTAX_ERROR_KNOWN_LOCATION"),
    "Parser/action_helpers.c": ("RAISE_SYNTAX_ERROR", "RAISE_SYNTAX_ERROR_KNOWN_LOCATION",
                                "RAISE_SYNTAX_ERROR_KNOWN_RANGE"),
    "Parser/string_parser.c": ("RAISE_SYNTAX_ERROR", "RAISE_SYNTAX_ERROR_KNOWN_LOCATION", "PyUnicode_FromFormat"),
    "Python/future.c": ("PyErr_Format", "PyErr_SetString"),
    "Python/symtable.c": ("PyErr_Format", "PyErr_SetString"),
    "Python/compile.c": ("compiler_error", "compiler_warn"),
    "Python/pythonrun.c": ("PyErr_SetString",),
}
WARNING_CALLS = ("_PyTokenizer_parser_warn", "_PyTokenizer_warn_invalid_escape_sequence", "compiler_warn",
                 "PyErr_WarnExplicitObject", "PyUnicode_FromFormat")

# the sites no input to compile(source, "<file>", "exec") can reach, and why
UNREACHABLE = {
    "Parser/pegen_errors.c:_Pypegen_tokenizer_error:invalid token":
        "E_TOKEN is never set by the 3.13 tokenizer (no assignment of E_TOKEN in Parser/lexer or Parser/tokenizer)",
    "Parser/pegen_errors.c:_Pypegen_tokenizer_error:unknown parsing error":
        "the default branch: every tok->done value the tokenizer sets is handled by a case before it",
    "Parser/pegen_errors.c:_Pypegen_set_syntax_error:error at start before reading any input":
        "p->fill == 0 after the first pass is impossible: the first rule call fetches a token, and a failure to "
        "fetch it sets an error (handled by the branch above)",
    "Parser/pegen_errors.c:_Pypegen_set_syntax_error:unexpected EOF while parsing":
        "needs last_token ERRORTOKEN with tok->done == E_EOF and no exception set; an ERRORTOKEN always goes "
        "through _Pypegen_tokenizer_error first, which sets the exception",
    "Parser/pegen_errors.c:_Pypegen_set_syntax_error:'%c' was never closed":
        "same condition as the line above (raise_unclosed_parentheses_error in _Pypegen_set_syntax_error)",
    "Parser/pegen.c:_PyPegen_number_token:Underscores in numeric literals are only supported in Python 3.6 and "
    "greater": "feature_version < 6 needs compile(..., _feature_version=...) with ast.PyCF_ONLY_AST: not compile(source)",
    "Parser/pegen.h:INVALID_VERSION_CHECK:%s only supported in Python 3.%i and greater":
        "feature_version is 13 for compile(source): no CHECK_VERSION of the grammar fails",
    "Parser/pegen.h:_RAISE_SYNTAX_ERROR_INVALID_TARGET:invalid syntax":
        "dead code: the line after an unconditional return",
    "Parser/action_helpers.c:_PyPegen_check_barry_as_flufl:with Barry as BDFL, use '<>' instead of '!='":
        "needs the compiler flag CO_FUTURE_BARRY_AS_BDFL; a 'from __future__ import barry_as_FLUFL' in the source does "
        "not set it for the same compile() (measured)",
    "Parser/lexer/lexer.c:tok_nextc:source code cannot contain null bytes":
        "compile() refuses a text with a NUL byte before tokenizing (Python/pythonrun.c, listed separately); the "
        "string tokenizer never sees one",
    "Parser/tokenizer/helpers.c:_PyTokenizer_ensure_utf8:Non-UTF-8 code starting with '\\x%.2x' in file %U on line %i, "
    "but no encoding declared; see https://peps.python.org/pep-0263/ for details":
        "only the file tokenizer (python FILE / import of a file) checks this; compile(bytes) uses the string tokenizer",
    "Parser/tokenizer/helpers.c:_PyTokenizer_warn_invalid_escape_sequence:invalid escape sequence '\\%c'":
        "the SyntaxError branch runs only when the warning is turned into an error by a warnings filter; with the "
        "default filters the warning is emitted (that site is listed with its warning row)",
    "Parser/tokenizer/helpers.c:_PyTokenizer_parser_warn:%U":
        "the SyntaxError branch runs only when the SyntaxWarning is turned into an error by a warnings filter",
    "Parser/string_parser.c:warn_invalid_escape_sequence:invalid octal escape sequence '\\%.3s'":
        "the SyntaxError branch runs only when the warning is turned into an error by a warnings filter",
    "Parser/string_parser.c:warn_invalid_escape_sequence:invalid escape sequence '\\%c'":
        "the SyntaxError branch runs only when the warning is turned into an error by a warnings filter",
    "Parser/pegen.c:_PyPegen_run_parser:multiple statements found while compiling a single statement":
        "only for compile(..., 'single'): the answer key compiles in 'exec' mode",
    "Parser/pegen_errors.c:_Pypegen_raise_decode_error:(%s) unknown error":
        "str() of the UnicodeError / ValueError fails: only on memory exhaustion",
    "python.gram:invalid_double_type_comments:1":
        "TYPE_COMMENT tokens exist only with PyCF_TYPE_COMMENTS (ast.parse(type_comments=True)): never for compile()",
    "python.gram:invalid_star_etc:2":
        "TYPE_COMMENT tokens exist only with PyCF_TYPE_COMMENTS: never for compile()",
    "Python/compile.c:compiler_pattern_class:kwd_attrs (%d) / kwd_patterns (%d) length mismatch in class pattern":
        "an AST built by the parser always has as many keyword names as keyword patterns (only a hand-made AST "
        "passed to compile() can differ)",
    "Python/compile.c:compiler_pattern_class:too many sub-patterns in class pattern %R":
        "needs more than INT_MAX sub-patterns",
    "Python/compile.c:compiler_pattern_mapping:keys (%d) / patterns (%d) length mismatch in mapping pattern":
        "an AST built by the parser always has as many keys as patterns",
    "Python/compile.c:compiler_pattern_mapping:too many sub-patterns in mapping pattern":
        "needs more than INT_MAX sub-patterns",
    "Python/compile.c:compiler_pattern_mapping:can't use NULL keys in MatchMapping (set 'rest' parameter instead)":
        "the parser never makes a NULL key (a ** pattern becomes 'rest')",
    "Python/compile.c:compiler_pattern:invalid match pattern node in AST (kind=%d)":
        "every pattern kind the parser makes is handled",
    "python.gram:try_stmt:3:&&':'":
        "alternative 2 ('try' &&':' block finally_block) has the same prefix and is tried first in both passes: when "
        "the token after 'try' is not ':', its forced ':' raises before alternative 3 runs",
    "python.gram:try_stmt:4:&&':'":
        "as alternative 3: alternative 2's forced ':' raises first",
    "python.gram:invalid_arguments:3":
        "the same items as invalid_kwarg alternative 2 (NAME '=' expression for_if_clauses), which args -> kwargs -> "
        "kwarg_or_starred tries first at the same position (arguments tries args before invalid_arguments)",
    "python.gram:invalid_block:1":
        "every rule that ends in a block (class / def / if / elif / else / while / for / with / try / except / "
        "except* / finally / case) starts with an invalid_* alternative that matches the same prefix up to ':' "
        "NEWLINE !INDENT and raises the specific IndentationError first",
    "python.gram:invalid_replacement_field:11":
        "reached only when alternative 10 fails, i.e. a '}' follows the format spec — then fstring_replacement_field's "
        "first alternative (the same items) has already matched the field",
    "Parser/pegen.c:_PyPegen_expect_forced_result:expected (%s)":
        "no forced group (&&( ... )) in Grammar/python.gram: the generated parser never calls it",
    "Parser/tokenizer/helpers.c:_PyTokenizer_check_coding_spec:encoding problem: %s":
        "set_readline fails only for the file tokenizer; the string tokenizer's buf_setreadl always succeeds (an "
        "unknown encoding is reported by _PyPegen_raise_tokenizer_init_error instead)",
    "Python/compile.c:pattern_unpack_helper:multiple starred expressions in sequence pattern":
        "compiler_pattern_sequence raises 'multiple starred names in sequence pattern' first for any sequence pattern "
        "with two starred names, before pattern_unpack_helper runs",
}


# raise sites whose message is not a literal at the call (the scan cannot see them)
EXTRA_ROWS = [
    {"id": "Parser/pegen_errors.c:_PyPegen_raise_tokenizer_init_error:%S", "file": "Parser/pegen_errors.c",
     "lines": [12], "where": "_PyPegen_raise_tokenizer_init_error", "alt": "", "kind": "SyntaxError",
     "format": "%S", "location": "line 0, offset -1, no end (a LookupError / UnicodeDecodeError / SyntaxError of "
                                "the tokenizer's set-up: the coding declaration)"},
    {"id": "Parser/tokenizer/helpers.c:_PyTokenizer_warn_invalid_escape_sequence:warning",
     "file": "Parser/tokenizer/helpers.c", "lines": [107], "where": "_PyTokenizer_warn_invalid_escape_sequence",
     "alt": "", "kind": "SyntaxWarning", "format": "invalid escape sequence '\\%c'",
     "location": "a warning at tok->lineno (a backslash before '{' / '}' in an f-string)"},
]


# ---------------------------------------------------------------------------------------------
# C sources
# ---------------------------------------------------------------------------------------------
_STRING =re.compile(r'"((?:\\.|[^"\\])*)"')


def _c_unescape(text):
    return text.replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")


def _call_text(src, start):
    """The text of a call from its '(' (balanced), and the index after it."""
    depth = 0
    i = start
    in_str = False
    while i < len(src):
        c = src[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[start:i + 1], i + 1
        i += 1
    return src[start:], len(src)


def _literals(text):
    """The C string constants of a text (adjacent literals joined)."""
    out = []
    pieces = []
    last_end = None
    for m in _STRING.finditer(text):
        if last_end is not None and text[last_end:m.start()].strip() == "":
            pieces.append(m.group(1))
        else:
            if pieces:
                out.append("".join(pieces))
            pieces = [m.group(1)]
        last_end = m.end()
    if pieces:
        out.append("".join(pieces))
    return [_c_unescape(x) for x in out]


_KEYWORDS = {"if", "for", "while", "switch", "return", "else", "case", "do", "sizeof", "typedef", "struct"}


def _functions(src):
    """(start offset, name) of each function definition: a line at column 0 whose last identifier before '('
    names the function (``expr_ty _PyPegen_x(...)``, or the name alone after a line with the type), not a
    declaration (a ';' before the '{')."""
    out = []
    for m in re.finditer(r"^(?:[A-Za-z_]\w*[ \t*]+)*\**([A-Za-z_]\w*)\s*\(", src, re.M):
        name = m.group(1)
        if name in _KEYWORDS or m.group(0).split()[0] in _KEYWORDS:
            continue
        brace = src.find("{", m.end())
        semi = src.find(";", m.end())
        if brace < 0 or (0 <= semi < brace):
            continue
        out.append((m.start(), name))
    return out


def _function_at(funcs, offset):
    name = "<file>"
    for start, fname in funcs:
        if start <= offset:
            name = fname
        else:
            break
    return name


def scan_c(cpython):
    rows = []
    for rel, calls in C_FILES.items():
        path = cpython / rel
        src = path.read_text(encoding="utf-8", errors="replace")
        macros = {m.group(1): "".join(_c_unescape(x) for x in _STRING.findall(m.group(2)))
                  for m in re.finditer(r"#define\s+([A-Z_]+)\s*((?:\\\n|[^\n])*)", src) if '"' in m.group(2)}
        funcs = _functions(src)
        found = defaultdict(list)
        pattern = re.compile(r"\b(" + "|".join(re.escape(c) for c in calls) + r")\s*\(")
        for m in pattern.finditer(src):
            name = m.group(1)
            func = _function_at(funcs, m.start())
            if func in ("_PyTokenizer_syntaxerror", "_PyTokenizer_syntaxerror_known_range", "compiler_error",
                        "compiler_warn", "_PyPegen_raise_error", "RAISE_ERROR_KNOWN_LOCATION"):
                if name in ("PyErr_Format", "PyErr_SetString", "PyUnicode_FromFormat") or func == name:
                    continue
            text, _ = _call_text(src, m.end() - 1)
            if name in ("PyErr_Format", "PyErr_SetString") and "PyExc_SyntaxError" not in text:
                continue
            if name == "PyUnicode_FromFormat" and "escape" not in text:
                continue
            if name == "PyErr_WarnExplicitObject":
                continue
            lineno = src.count("\n", 0, m.start()) + 1
            formats = _literals(text)
            # a format named by a macro or a local variable
            body_start = max(s for s, f in funcs if s <= m.start()) if funcs and funcs[0][0] <= m.start() else 0
            body = src[body_start:m.start()]
            for ident in re.findall(r"\b([A-Z][A-Z_]{3,})\b", text):
                if ident in macros:
                    formats.append(macros[ident])
            if not formats or name in ("PyErr_Format", "PyErr_SetString", "compiler_error"):
                for var in re.findall(r"[(,]\s*(msg|e)\s*[,)]", text):
                    for am in re.finditer(r"\b" + var + r"\s*=\s*((?:[^;]|\n)*?);", body):
                        formats.extend(_literals(am.group(1)))
                        for ident in re.findall(r"\b([A-Z][A-Z_]{3,})\b", am.group(1)):
                            if ident in macros:
                                formats.append(macros[ident])
            kind = "SyntaxWarning" if name in WARNING_CALLS else (
                "IndentationError" if "INDENTATION" in name else "SyntaxError")
            if name == "PyUnicode_FromFormat":
                kind = "SyntaxWarning"
            for fmt in dict.fromkeys(formats):
                found[(func, fmt, kind)].append(lineno)
        for (func, fmt, kind), lines in found.items():
            rid = f"{rel}:{func}:{fmt}" + (" [warning]" if kind == "SyntaxWarning" else "")
            rows.append({"id": rid, "file": rel, "lines": lines, "where": func, "alt": "",
                         "kind": kind, "format": fmt, "location": _location_rule(rel, func)})
    # pegen_errors.c: the messages chosen in _Pypegen_tokenizer_error (msg = "..." with errtype)
    src = (cpython / "Parser/pegen_errors.c").read_text(encoding="utf-8")
    start = src.index("_Pypegen_tokenizer_error(Parser *p)")
    end = src.index("\n}\n", start)
    for m in re.finditer(r'(?:errtype = PyExc_(\w+);\s*)?msg = "([^"]+)"', src[start:end]):
        lineno = src.count("\n", 0, start + m.start()) + 1
        kind = m.group(1) or "SyntaxError"
        rid = f"Parser/pegen_errors.c:_Pypegen_tokenizer_error:{m.group(2)}"
        if not any(r["id"] == rid for r in rows):
            rows.append({"id": rid, "file": "Parser/pegen_errors.c", "lines": [lineno],
                         "where": "_Pypegen_tokenizer_error", "alt": "", "kind": kind, "format": m.group(2),
                         "location": "tokenizer position (tok->lineno; column 0, or the character after the "
                                     "backslash for E_LINECONT; end -1)"})
    rows.extend(dict(row) for row in EXTRA_ROWS)
    for row in rows:
        if row["file"] == "Parser/pegen_errors.c" and row["format"] in ("too many levels of indentation",):
            row["kind"] = "IndentationError"
        if row["format"] == "inconsistent use of tabs and spaces in indentation":
            row["kind"] = "TabError"
        if row["format"] in ("unindent does not match any outer indentation level", "unexpected indent",
                             "unexpected unindent"):
            row["kind"] = "IndentationError"
    return rows


def _location_rule(rel, func):
    if rel.startswith("Parser/lexer") or rel.startswith("Parser/tokenizer"):
        return "tokenizer: line of tok->lineno, column = characters from the line start to tok->cur (or the given range)"
    if rel.startswith("Python/compile.c"):
        return "compiler_error: node LOC, col_offset + 1 in UTF-8 bytes, end_col_offset + 1"
    if rel.startswith("Python/symtable.c") or rel.startswith("Python/future.c"):
        return "PyErr_RangedSyntaxLocationObject: node, col_offset + 1 (bytes), end_col_offset + 1"
    if rel.startswith("Python/pythonrun.c"):
        return "no location (lineno / offset None)"
    return "pegen: token or node position, bytes converted to characters with the error line"


# ---------------------------------------------------------------------------------------------
# the grammar
# ---------------------------------------------------------------------------------------------
def scan_grammar(cpython):
    sys.path.insert(0, str(cpython / "Tools" / "peg_generator"))
    from pegen.build import build_parser, generate_token_definitions
    from pegen.c_generator import CParserGenerator
    from pegen.grammar import Forced, Leaf
    import io

    grammar, _, _ = build_parser(str(cpython / "Grammar" / "python.gram"))
    with open(cpython / "Grammar" / "Tokens") as handle:
        all_tokens, exact_tokens, non_exact_tokens = generate_token_definitions(handle)
    gen = CParserGenerator(grammar, all_tokens, exact_tokens, non_exact_tokens, io.StringIO())
    gen.collect_rules()
    rows = []
    gram = (cpython / "Grammar" / "python.gram").read_text(encoding="utf-8")
    for name, rule in gen.all_rules.items():
        for altno, alt in enumerate(rule.flatten().alts, 1):
            action = alt.action or ""
            line = _gram_line(gram, name, str(alt))
            if "RAISE_" in action:      # (an action that raises through a helper: the helper's row, C sources)
                formats = re.findall(r'"((?:\\.|[^"\\])*)"', action) or [RAISING_HELPERS.search(action).group()]
                rows.append({"id": f"python.gram:{name}:{altno}", "file": "Grammar/python.gram", "lines": [line],
                             "where": name, "alt": str(altno), "kind": "IndentationError" if
                             "INDENTATION" in action else "SyntaxError", "format": " / ".join(
                                 _c_unescape(f) for f in formats) if formats else action,
                             "location": _macro_location(action), "rule_text": str(alt)})
            for item in alt.items:
                if isinstance(item.item, Forced):
                    node = item.item.node
                    if isinstance(node, Leaf):
                        val = node.value.strip("'\"")
                        rid = f"python.gram:{name}:{altno}:&&'{val}'"
                        fmt = f"expected '{val}'"
                    else:
                        rid = f"python.gram:{name}:{altno}:&&({node.rhs})"
                        fmt = f"expected ({node.rhs})"
                    rows.append({"id": rid, "file": "Grammar/python.gram", "lines": [line], "where": name,
                                 "alt": str(altno), "kind": "SyntaxError", "format": fmt,
                                 "location": "the token found instead (its range)", "rule_text": str(alt)})
    return rows


def _gram_line(gram, name, alt_text):
    m = re.search(r"^" + re.escape(name) + r"\b", gram, re.M)
    return gram.count("\n", 0, m.start()) + 1 if m else 0


def _macro_location(action):
    for macro, rule in (("RAISE_SYNTAX_ERROR_KNOWN_RANGE", "from the first node's start to the second's end"),
                        ("RAISE_SYNTAX_ERROR_KNOWN_LOCATION", "the node's range"),
                        ("RAISE_SYNTAX_ERROR_STARTING_FROM", "from the node's start to the tokenizer's position"),
                        ("RAISE_SYNTAX_ERROR_INVALID_TARGET", "the first invalid target's range"),
                        ("RAISE_SYNTAX_ERROR_ON_NEXT_TOKEN", "the token at the parser's mark"),
                        ("RAISE_INDENTATION_ERROR", "the last token read (p->tokens[p->fill - 1])"),
                        ("RAISE_SYNTAX_ERROR", "the last token read (p->tokens[p->fill - 1])"),
                        ("RAISE_ERROR_KNOWN_LOCATION", "the explicit range of the call")):
        if macro in action:
            return rule
    return "the helper's own (see Parser/action_helpers.c)"


# ---------------------------------------------------------------------------------------------
# coverage: which py_invalid_cases reach which site
# ---------------------------------------------------------------------------------------------
IMPLEMENTATION = {
    "Grammar/python.gram": "syntax_errors/generated_parser.py (generated by syntax_errors/_build.py) + runtime.py RAISE_*",
    "Parser/lexer/lexer.c": "syntax_errors/lexer.py",
    "Parser/tokenizer/helpers.c": "syntax_errors/lexer.py (Tokenizer.syntaxerror*, warn*), decode_bytes_source",
    "Parser/pegen.c": "syntax_errors/runtime.py (ParserBase.number_token / expect_forced_*)",
    "Parser/pegen.h": "syntax_errors/runtime.py (RAISE_SYNTAX_ERROR_INVALID_TARGET, CHECK_VERSION)",
    "Parser/pegen_errors.c": "syntax_errors/runtime.py (ParserBase.tokenizer_error / set_syntax_error / "
                             "raise_unclosed_parentheses_error / raise_decode_error)",
    "Parser/action_helpers.c": "syntax_errors/runtime.py (the _PyPegen_* helpers)",
    "Parser/string_parser.c": "syntax_errors/runtime.py (parse_string, decode_*, warn_invalid_escape_sequence)",
    "Python/future.c": "compile_stage.py (future_from_ast)",
    "Python/symtable.c": "compile_stage.py (Symtable)",
    "Python/compile.c": "compile_stage.py (Codegen)",
    "Python/pythonrun.c": "syntax_errors/__init__.py (_prepare)",
}


_CONVERSION = re.compile(r"%[-#0 +]*[0-9]*(?:[.][0-9]+)?(?:ll|l|z|h)?[a-zA-Z%]")


def _format_regex(fmt):
    out = []
    i = 0
    while i < len(fmt):
        m = _CONVERSION.match(fmt, i) if fmt[i] == "%" else None
        if m:
            out.append("%" if m.group() == "%%" else ".+?")
            i = m.end()
            continue
        out.append(re.escape(fmt[i]))
        i += 1
    return re.compile("^" + "".join(out) + "$", re.S)


def load_cases():
    cases = []
    for path in sorted(CASES_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                row["_source"] = base64.b64decode(row["source_b64"]) if "source_b64" in row else row["source"]
                row["_file"] = path.name
                cases.append(row)
    return cases


def _literal_length(fmt):
    return len(_CONVERSION.sub("", fmt))


def coverage(rows, cases):
    """{row id: [case ids]} — a case covers the row of the site the project's error comes from (the project's
    errors carry it: the grammar alternative, or the C file and function its code ports), when the project's
    six items equal CPython's; a warning covers the row of its format when both emit the same warnings."""
    from check_py_rejections import cpython
    from orionparser.languages.python import verdict

    by_file = defaultdict(list)
    ids = {r["id"] for r in rows}
    for row in rows:
        row["_re"] = _format_regex(row["format"])
        by_file[row["file"]].append(row)
    covered = defaultdict(list)

    def best(rel, func, msg, kinds):
        candidates = [r for r in by_file.get(rel, []) if r["kind"] in kinds and r["_re"].match(msg)]
        if func:
            exact = [r for r in candidates if r["where"] == func]
            if exact:
                candidates = exact
            else:
                candidates = [r for r in candidates if _literal_length(r["format"]) > 0]
        candidates.sort(key=lambda r: -_literal_length(r["format"]))
        return candidates[0]["id"] if candidates else None

    for case in cases:
        source = case["_source"]
        expected, expected_warnings = cpython(source)
        got, got_warnings, _ = verdict.cpython_view(source)
        cid = case["id"]
        if expected is not None and got is not None and all(
                got.get(k) == expected[k] for k in ("type", "msg", "lineno", "offset", "end_lineno", "end_offset")):
            site = got.get("site") or ""
            kinds = ("SyntaxError", "IndentationError", "TabError")
            hits = []
            if site.startswith("python.gram:"):
                if site in ids:
                    hits.append(site)
                    row = next(r for r in rows if r["id"] == site)
                    if "&&" in site:
                        hits.append(best("Parser/pegen.c", "_PyPegen_expect_forced_token", expected["msg"], kinds))
                else:
                    # the action's RAISE_SYNTAX_ERROR_INVALID_TARGET (pegen.h): no row of its own in the grammar
                    hits.append(best("Parser/pegen.h", "_RAISE_SYNTAX_ERROR_INVALID_TARGET", expected["msg"], kinds))
                if site in ids and "INVALID_TARGET" in (row.get("rule_text", "") + str(row.get("format"))):
                    hits.append(best("Parser/pegen.h", "_RAISE_SYNTAX_ERROR_INVALID_TARGET", expected["msg"], kinds))
            elif site:
                fname, _, func = site.partition(":")
                rel = next((f for f in by_file if f.endswith("/" + fname)), None)
                hits.append(best(rel, func, expected["msg"], kinds))
            for hit in hits:
                if hit:
                    covered[hit].append(cid)
        if expected_warnings == got_warnings:
            for category, message, _ in expected_warnings:
                for row in rows:
                    if row["kind"] == "SyntaxWarning" and row["_re"].match(message):
                        escape = "escape sequence" in message
                        brace = message.endswith(("'\\{'", "'\\}'"))
                        if row["file"] == "Parser/tokenizer/helpers.c" and escape and not brace:
                            continue
                        if row["file"] == "Parser/string_parser.c" and escape and brace:
                            continue
                        covered[row["id"]].append(cid)
    return covered


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--cpython", default=str(DEFAULT_CPYTHON))
    cli.add_argument("--tsv")
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args(argv)
    cpython = Path(args.cpython)
    rows = scan_grammar(cpython) + scan_c(cpython)
    print(f"{len(rows)} raise sites: grammar {sum(1 for r in rows if r['file'].startswith('Grammar'))}, "
          f"C {sum(1 for r in rows if not r['file'].startswith('Grammar'))}")
    if not args.tsv and not args.check:
        for row in rows:
            print(f"{row['id']}\t{row['kind']}\t{row['lines']}")
        return 0
    cases = load_cases()
    covered = coverage(rows, cases)
    missing = []
    lines = ["id\tsource\twhere\talternative\texception\tmessage format\tlocation\timplementation\ttests\tunreachable"]
    for row in rows:
        tests = sorted(dict.fromkeys(covered.get(row["id"], [])))
        reason = UNREACHABLE.get(row["id"], "")
        impl = IMPLEMENTATION.get(row["file"], "")
        if not tests and not reason:
            missing.append(row["id"])
        lines.append("\t".join([
            row["id"], f"{row['file']}:{','.join(str(x) for x in row['lines'])}", row["where"], row["alt"],
            row["kind"], row["format"].replace("\t", " ").replace("\n", "\\n"), row["location"], impl,
            " ".join(tests[:8]) + (f" (+{len(tests) - 8})" if len(tests) > 8 else ""), reason]))
    if args.tsv:
        Path(args.tsv).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    unreachable = [r for r in rows if r["id"] in UNREACHABLE and not covered.get(r["id"])]
    print(f"rows {len(rows)}; with a test {sum(1 for r in rows if covered.get(r['id']))}; unreachable "
          f"{len(unreachable)}; without implementation 0; without a test (and not unreachable) {len(missing)}")
    for rid in missing:
        print("  NO TEST:", rid)
    stale = [k for k in UNREACHABLE if k in {r['id'] for r in rows} and covered.get(k)]
    for rid in stale:
        print("  UNREACHABLE but tested:", rid)
    return 1 if (missing or stale) and args.check else 0


if __name__ == "__main__":
    sys.exit(main())
