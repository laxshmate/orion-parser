"""C17 tokens for a preprocessed translation unit."""
import re

from orionparser.languages.c_family import CParseError, valid_identifier_scalar


_NEWLINE = re.compile(r"\r\n|[\r\n]")


_UCN = re.compile(r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}")
_ESCAPE = re.compile(r"""\\(?:['"?\\abfnrtv]|[0-7]{1,3}|x[0-9a-fA-F]+|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})""")
_STRING_AT = re.compile(r'(u8|[LuU]?)"(?:[^"\\\r\n]|\\[^\r\n])*"')
_GAP = re.compile(r"[ \t\r\n\f\v]*")
_MARKER_LINE = re.compile(r'#[ \t]*[0-9]+[ \t]+"(?:[^"\\\r\n]|\\[^\r\n])*"(?:[ \t]+[0-9]+)*[ \t]*(?=[\r\n]|$)')
_HEX = frozenset("0123456789abcdefABCDEF")


def _skip(text, i, chars):
    while i < len(text) and text[i] in chars:
        i += 1
    return i


def numeric_literal(text):
    """Clang 18's NumericLiteralParser on one pp-number (x86_64 target, C17): ``(error, info)``.

    ``error`` is ``(offset in the spelling, message)`` of the first error Clang reports for the literal, or None.
    ``info`` has ``float`` / ``imaginary`` / ``binary`` / ``bitint`` / ``size_t`` / ``radix`` / ``digits`` (the
    digits of an integer literal) / ``unsigned`` / ``longs``.  ``q`` / ``Q`` (``__float128``) and ``f16`` / ``F16``
    (``_Float16``) are float suffixes on x86_64; ``i`` / ``j`` (GNU imaginary) and ``wb`` (C23 ``_BitInt``) are
    extensions; ``z`` (C++23 ``size_t``) is an error in C (Sema, at the literal)."""
    end = len(text)
    info = {"float": False, "imaginary": False, "binary": False, "bitint": False, "size_t": False,
            "radix": 10, "unsigned": False, "longs": 0, "saw_period": False, "saw_exponent": False}
    s = 0
    digits_begin = 0

    def at(i):
        return text[i] if i < end else ""

    def common(s, radix):
        # ParseDecimalOrOctalCommon
        c = at(s)
        if c and c in _HEX and c not in "eE":
            return s, radix, (s, f"invalid digit '{c}' in {'octal' if radix == 8 else 'decimal'} constant")
        if c == ".":
            s += 1
            radix = 10
            info["saw_period"] = True
            s = _skip(text, s, "0123456789")
        if at(s) in ("e", "E") and at(s):
            exponent = s
            s += 1
            radix = 10
            info["saw_exponent"] = True
            if at(s) in ("+", "-") and at(s):
                s += 1
            first = _skip(text, s, "0123456789")
            if first == s:
                return s, radix, (exponent, "exponent has no digits")
            s = first
        return s, radix, None

    radix = 10
    if text[0] == "0":
        c1 = at(1)
        if c1 in ("x", "X") and c1 and (at(2) in _HEX and at(2) or at(2) == "."):
            s = 2
            radix = 16
            digits_begin = s
            s = _skip(text, s, _HEX)
            has_digits = s > digits_begin
            if at(s) == ".":
                s += 1
                info["saw_period"] = True
                start = s
                s = _skip(text, s, _HEX)
                has_digits = has_digits or s > start
            if not has_digits:
                return (s, "hexadecimal floating constant requires a significand"), info
            if at(s) in ("p", "P") and at(s):
                exponent = s
                s += 1
                info["saw_exponent"] = True
                if at(s) in ("+", "-") and at(s):
                    s += 1
                first = _skip(text, s, "0123456789")
                if first == s:
                    return (exponent, "exponent has no digits"), info
                s = first
            elif info["saw_period"]:
                return (s, "hexadecimal floating constant requires an exponent"), info
        elif c1 in ("b", "B") and c1 and at(2) in ("0", "1") and at(2):
            s = 2
            radix = 2
            info["binary"] = True
            digits_begin = s
            s = _skip(text, s, "01")
            if s < end and text[s] in _HEX:
                return (s, f"invalid digit '{text[s]}' in binary constant"), info
        else:
            radix = 8
            s = 1
            start = s
            s = _skip(text, s, "01234567")
            if s != start:
                digits_begin = start
            if s < end:
                if at(s).isdigit():
                    after = _skip(text, s, "0123456789")
                    if at(after) in (".", "e", "E") and at(after):
                        s = after
                        radix = 10
                s, radix, error = common(s, radix)
                if error:
                    return error, info
    else:
        s = _skip(text, 0, "0123456789")
        if s < end:
            s, radix, error = common(s, radix)
            if error:
                return error, info
    info["radix"] = radix
    is_float = info["saw_period"] or info["saw_exponent"]
    info["float"] = is_float
    info["digits"] = text[digits_begin:s] if not is_float else None
    suffix_begin = s
    has_size = False
    while s < end:
        c = text[s]
        if c in "fF":
            if not is_float or has_size:
                break
            has_size = True
            if s + 2 < end and text[s + 1] == "1" and text[s + 2] == "6":
                s += 3
                continue
            s += 1
            continue
        if c in "qQ":
            if not is_float or has_size:
                break
            has_size = True
            s += 1
            continue
        if c in "uU":
            if is_float or info["unsigned"]:
                break
            info["unsigned"] = True
            s += 1
            continue
        if c in "lL":
            if has_size:
                break
            has_size = True
            if s + 1 < end and text[s + 1] == c:
                if is_float:
                    break
                info["longs"] = 2
                s += 2
                continue
            info["longs"] = 1
            s += 1
            continue
        if c in "zZ":
            if is_float or has_size:
                break
            has_size = True
            info["size_t"] = True
            s += 1
            continue
        if c in "iIjJ":
            if info["imaginary"]:
                break
            info["imaginary"] = True
            s += 1
            continue
        if c in "wW":
            if is_float or has_size:
                break
            if s + 1 < end and text[s:s + 2] in ("wb", "WB"):
                info["bitint"] = True
                has_size = True
                s += 2
                continue
        break
    if s != end:
        return (suffix_begin, f"invalid suffix '{text[suffix_begin:]}' on "
                              f"{'floating' if is_float else 'integer'} constant"), info
    if info["size_t"]:
        return (0, "'size_t' suffix for literals is a C++23 feature"), info
    if not is_float and not info["bitint"]:
        value = int(info["digits"] or "0", radix)
        if value >= 1 << 64:
            return (0, "integer literal is too large to be represented in any integer type"), info
    return None, info


_WIDTH = {"": 8, "u8": 8, "u": 16, "U": 32, "L": 32}
_LARGEST = {"": 0x7F, "u8": 0x7F, "u": 0xFFFF, "U": 0x10FFFF, "L": 0xFFFFFFFF}
_SIMPLE_ESCAPES = {"\\": 92, "'": 39, '"': 34, "?": 63, "a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11}


def _ucn_problem(value, offset):
    """Clang's ProcessUCNEscape checks of a UCN value in a C17 literal (``(offset, message)`` or None)."""
    if 0xD800 <= value <= 0xDFFF or value > 0x10FFFF:
        return offset, "invalid universal character"
    if value < 0xA0 and value not in (0x24, 0x40, 0x60):
        if 0x20 <= value < 0x7F:
            return offset, f"character '{chr(value)}' cannot be specified by a universal character name"
        return offset, "universal character name refers to a control character"
    return None


def _undecodable(ch):
    """A byte of the source that is not UTF-8 (read as a surrogate escape, U+DC80..U+DCFF)."""
    return "\udc80" <= ch <= "\udcff"


def literal_problems(spelling, kind=None):
    """Clang 18's Char/StringLiteralParser on one character or string literal token (C17, x86_64):
    ``[(offset, message, pedantic), ...]`` in the order Clang emits them.  ``pedantic`` marks extensions that
    Clang accepts and reports only under -pedantic(-errors) (``\\e``, ``\\(``, unknown escapes, delimited and
    named escapes, an ordinary literal's bytes that are not UTF-8); the others are errors in every mode.  Offsets
    are within the spelling.  ``kind``: the encoding prefix of the whole string literal this token is concatenated
    into (C17 6.4.5p5: a wide or Unicode one makes them all so; StringLiteralParser decides it before it reads them).

    A run of characters without a backslash that is not valid UTF-8 (a byte of a Latin-1 file: spec §12.21.3)
    is "illegal character encoding" (ConvertUTF8toUTF32 / CopyStringFragment): in a character literal at the
    literal, in a string literal at the first such byte of the run; an extension for an ordinary literal (its
    bytes are copied: the value), an error with a prefix."""
    single, double = spelling.find("'"), spelling.find('"')
    quote = single if single >= 0 and (double < 0 or single < double) else double
    prefix, char = spelling[:quote], spelling[quote] == "'"
    if kind is not None and not char:
        prefix = kind
    width, largest = _WIDTH.get(prefix, 8), _LARGEST.get(prefix, 0x7F)
    problems = []
    count = 0
    i, end = quote + 1, len(spelling) - 1

    def error(offset, message, pedantic=False):
        problems.append((offset, message, pedantic))

    while i < end:
        c = spelling[i]
        if c != "\\":
            stop = spelling.find("\\", i, end)
            stop = end if stop < 0 else stop
            bad = next((k for k in range(i, stop) if _undecodable(spelling[k])), None)
            if bad is not None:
                ordinary = prefix == ""
                if char:
                    error(0, "illegal character encoding in character literal", ordinary)
                    # (an ordinary literal takes the run's bytes; a prefixed one what was converted before the byte)
                    count += sum(1 if _undecodable(ch) else len(ch.encode("utf-8", "surrogatepass"))
                                 for ch in spelling[i:stop]) if ordinary else bad - i
                else:
                    error(bad, "illegal character encoding in string literal", ordinary)
                i = stop
                continue
            if char and ord(c) > largest:
                error(0, "character too large for enclosing character literal type")
            count += 1
            i += 1
            continue
        start = i
        e = spelling[i + 1] if i + 1 < end else ""
        i += 2
        count += 1
        if e in _SIMPLE_ESCAPES:
            continue
        if e in "01234567" and e:
            j = _skip(spelling, i - 1, "01234567")
            j = min(j, i + 2)
            value = int(spelling[i - 1:j], 8)
            i = j
            if width != 32 and value >> width:
                error(start, "octal escape sequence out of range")
            continue
        if e in ("x", "o"):
            digits = _HEX if e == "x" else "01234567"
            if i < end and spelling[i] == "{":
                close = spelling.find("}", i)
                if close < 0 or close > end:
                    error(start, "expected '}'")
                    i = end
                    continue
                body = spelling[i + 1:close]
                if not body:
                    error(start, "delimited escape sequence cannot be empty")
                    i = close + 1
                    continue
                if any(d not in digits for d in body):
                    error(start, f"invalid digit in escape sequence")
                    i = close + 1
                    continue
                error(start, "delimited escape sequences are a Clang extension", True)
                value = int(body, 16 if e == "x" else 8)
                i = close + 1
            elif e == "o":
                error(start, "expected '{' after '\\o' escape sequence")
                continue
            else:
                j = _skip(spelling, i, _HEX)
                j = min(j, end)
                if j == i:
                    error(start, "\\x used with no following hex digits")
                    continue
                value = int(spelling[i:j], 16)
                i = j
            if value >= 1 << 32 or (width != 32 and value >> width):
                error(start, f"{'hex' if e == 'x' else 'octal'} escape sequence out of range")
            continue
        if e in ("u", "U", "N"):
            if e == "N" or (i < end and spelling[i] == "{"):
                if i >= end or spelling[i] != "{":
                    error(start, "expected '{' after '\\N' escape sequence")
                    continue
                close = spelling.find("}", i)
                if close < 0 or close > end:
                    error(start, "expected '}'")
                    i = end
                    continue
                body = spelling[i + 1:close]
                if not body:
                    error(start, "delimited escape sequence cannot be empty")
                    i = close + 1
                    continue
                if e == "N":
                    import unicodedata
                    try:
                        # Clang matches names exactly (case and spaces); Python's lookup ignores case
                        value = ord(unicodedata.lookup(body)) if body == body.upper() else None
                    except KeyError:
                        value = None
                    if value is None:
                        error(i + 1, f"'{body}' is not a valid Unicode character name")
                        i = close + 1
                        continue
                else:
                    if any(d not in _HEX for d in body):
                        error(start, "invalid digit in escape sequence")
                        i = close + 1
                        continue
                    error(start, "delimited escape sequences are a Clang extension", True)
                    value = int(body, 16)
                i = close + 1
            else:
                n = 4 if e == "u" else 8
                j = _skip(spelling, i, _HEX)
                if min(j, end) - i < n:
                    error(start, "incomplete universal character name")
                    i = min(j, end)
                    continue
                value = int(spelling[i:i + n], 16)
                i += n
            found = _ucn_problem(value, start)
            if found is not None:
                error(*found)
                continue
            if e == "N":                # (Clang reports the extension once the name is found and valid)
                error(start, "named escape sequences are a Clang extension", True)
            if char and value > largest:
                error(0, "character too large for enclosing character literal type")
            continue
        if e in ("e", "E", "(", "{", "[", "%"):
            error(start, f"use of non-standard escape character '\\{e}'", True)
            continue
        error(start, "unknown escape sequence", True)
    if char:
        if count == 0:
            error(0, "empty character constant")
        elif count > 1 and prefix:
            kind = "wide" if prefix == "L" else "Unicode"
            error(0, f"{kind} character literals may not contain multiple characters")
    return problems


class LexicalRules:
    keywords = {
        **dict.fromkeys("void char short int long float double signed unsigned _Bool _Complex _Imaginary".split(), "TYPE"),
        **dict.fromkeys("const volatile restrict".split(), "QUALIFIER"),
        **dict.fromkeys("typedef extern auto register _Thread_local".split(), "STORAGE"),
        **dict.fromkeys("inline _Noreturn".split(), "FUNCTION_SPEC"),
        **{word: word.upper() for word in "if else while for return break continue do switch case default goto _Generic static sizeof _Alignof _Alignas _Atomic struct union enum _Static_assert".split()},
    }
    tokens = tuple(sorted(set(keywords.values()) | {
        "BUILTIN_VA_ARG", "BUILTIN_OFFSETOF", "BUILTIN_TYPES_COMPATIBLE", "BUILTIN_CONVERTVECTOR", "BUILTIN_VECTORELEMENTS", "BUILTIN_BIT_CAST", "GNU_ASM", "GNU_BLOCK_OPEN", "GNU_EXTENSION", "GNU_LABEL", "GNU_REAL", "GNU_TYPEOF", "NAME", "DECL_NAME", "MEMBER_NAME", "LABEL_NAME", "TAG_NAME", "ENUM_NAME", "TYPEDEF_NAME", "BLOCK_OPEN", "FUNCTION_OPEN", "PARAM_OPEN", "NUMBER", "CHARACTER", "STRING", "INC", "DEC", "ARROW", "SHIFT", "COMPARE",
        "EQUAL", "AND", "OR", "ASSIGN_OP", "ELLIPSIS", "ENUM_COLON",
    }))
    literals = "{}[]();,:?~!%^&*+-=/<>|."
    t_ignore = " \t\v\f"
    # (`enum E : T`: the specifier-qualifier list of the fixed underlying type takes every specifier that
    # follows, and a `{` starts the body — Clang's ParseSpecifierQualifierList / ParseEnumSpecifier; audit7 R7)
    precedence = (("nonassoc", "IF"), ("nonassoc", "ELSE"), ("nonassoc", "ENUM_BASE"),
                  ("nonassoc", "TYPE", "QUALIFIER", "STORAGE", "STATIC", "FUNCTION_SPEC", "STRUCT", "UNION", "ENUM",
                   "_ALIGNAS", "_ATOMIC", "GNU_TYPEOF", "{"))

    def t_newline(self, token):
        r"\r\n|[\r\n]"
        token.lexer.lineno += 1

    def t_line_marker(self, token):
        r'\#[ \t]*[0-9]+[ \t]+"(?:[^"\\\r\n]|\\[^\r\n])*"(?:[ \t]+[0-9]+)*[ \t]*(?=[\r\n]|$)'
        start = max(self.source.rfind(c, 0, token.lexpos) for c in "\r\n") + 1
        if self.source[start:token.lexpos].strip():
            raise self.error(token.lexpos, "line marker inside a source line")
        self.in_system_header = "3" in token.value.rsplit('"', 1)[1].split()
        flags = getattr(self, "marker_flags", None)
        if flags is not None:          # (offset, in a system header from here on): pedantic checks (pipeline)
            flags.append((token.lexpos, self.in_system_header))

    def has_diagnostic_pragmas(self):
        """Is there a `#pragma GCC|clang diagnostic` in the text?  Then the GNU parse keeps the extensions it would
        pass silently (``token.pedantic``) for the parser to ask the pragmas about (spec 12.22.5)."""
        cached = getattr(self, "_diag_pragma_text", None)
        if cached is None or cached[0] is not self.source:
            found = re.search(r"^[ \t]*#[ \t]*pragma[ \t]+(?:GCC|clang)[ \t]+diagnostic\b", self.source, re.M) is not None
            cached = self._diag_pragma_text = (self.source, found)
        return cached[1]

    def t_pragma(self, token):
        r'\#[ \t]*(?:pragma|ident|sccs)\b[^\r\n]*'
        # (`#ident "x"` / `#sccs "x"`: GNU cpp passes them on like a pragma; Clang accepts them, as GNU extensions)
        start = max(self.source.rfind(c, 0, token.lexpos) for c in "\r\n") + 1
        if self.source[start:token.lexpos].strip():
            raise self.error(token.lexpos, "pragma inside a source line")

    def t_comment(self, token):
        r"//[^\r\n]*|/\*"
        if token.value == "/*":
            end = self.source.find("*/", token.lexer.lexpos)
            if end < 0:
                raise self.error(token.lexpos, "unterminated block comment")
            token.lexer.lineno += sum(1 for _ in _NEWLINE.finditer(self.source, token.lexpos, end + 2))
            token.lexer.lexpos = end + 2

    def universal_character(self, spelling, pos):
        value = int(spelling[2:], 16)
        if (value < 0xA0 and value not in {0x24, 0x40, 0x60}) or 0xD800 <= value <= 0xDFFF or value > 0x10FFFF:
            raise self.error(pos, "invalid universal character name")
        return chr(value)

    def check_literal(self, token):
        """Clang 18's literal checks (``literal_problems``): the first error is raised; an extension before it
        (``\\e`` …) is reported when the parser takes the token, in the strict parse, as for numbers."""
        gnu = self.in_system_header or (getattr(self, "gnu_extensions", False) and not self.has_diagnostic_pragmas())
        kind = None
        if token.type == "STRING":
            kind = self.string_kind(token)
            if kind is False:
                return token        # (incompatible prefixes: Clang reports that first; p_string_literal does)
        for offset, message, pedantic in literal_problems(token.value, kind):
            if pedantic:
                if not gnu and getattr(token, "pedantic", None) is None:
                    token.pedantic = (token.lexpos + offset, message)
                continue
            if getattr(token, "pedantic", None) is not None:
                token.lex_error = (token.lexpos + offset, message)
                return token
            raise self.error(token.lexpos + offset, message)
        return token

    def string_kind(self, token):
        """The encoding prefix of the string literal ``token`` is part of (it and the string literals after it,
        across white space and line markers: the first prefix of them), or False if two of them differ.  Found at
        the first literal of the run (the lexer reads forward) and kept for the others."""
        source = self.source
        cached = getattr(self, "_string_runs", None)
        if cached is None or cached[0] is not source:
            cached = self._string_runs = (source, {})
        runs = cached[1]
        kind = runs.get(token.lexpos)
        if kind is not None:
            return kind
        starts, prefixes = [], []
        pos = token.lexpos
        while True:
            m = _STRING_AT.match(source, pos)
            if m is None:
                break
            starts.append(pos)
            prefixes.append(m.group(1))
            pos = m.end()
            while True:
                pos = _GAP.match(source, pos).end()
                marker = _MARKER_LINE.match(source, pos) if pos == 0 or source[pos - 1] in "\r\n" else None
                if marker is None:
                    break
                pos = marker.end()
        kinds = {p for p in prefixes if p}
        kind = False if len(kinds) > 1 else (kinds.pop() if kinds else "")
        for start in starts:
            runs[start] = kind
        return kind

    def t_STRING(self, token):
        r'(?:u8|[LuU])?"(?:[^"\\\r\n]|\\[^\r\n])*"'
        return self.check_literal(token)

    def t_CHARACTER(self, token):
        r"(?:[LuU])?'(?:[^'\\\r\n]|\\[^\r\n])+'"
        return self.check_literal(token)

    def t_NAME(self, token):
        r"(?:[A-Za-z_$]|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|[^\x00-\x7f])(?:[A-Za-z_0-9$]|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|[^\x00-\x7f])*"
        # ``$`` in an identifier is the GNU extension -fdollars-in-identifiers, on by default in GCC and
        # Clang.  Clang 18 reports it only under -pedantic ("'$' in identifier"
        # [-Wdollar-in-identifier-extension], an error with -pedantic-errors) and never inside a
        # system header: the strict C17 parse rejects it; GNU mode and system headers accept it.
        # The UCN ``\u0024`` stays outside identifiers in every mode, as in Clang 18 ("character '$'
        # cannot be specified by a universal character name"); it is not in Annex D.
        dollar_ok = (getattr(self, "gnu_extensions", False) and not self.has_diagnostic_pragmas()) \
            or self.in_system_header
        if "$" in token.value and not dollar_ok:
            # reported when the parser takes the token (``__extension__`` silences it, as in Clang)
            token.pedantic = (token.lexpos + token.value.index("$"), "'$' in identifier (GNU extension) outside GNU mode")
        if "\\" in token.value and token.lexpos in getattr(self, "raw_ucn_offsets", ()):
            token.spelling = token.value        # (made by ## in the strict analysis: Clang keeps the UCN, R10)
        elif "\\" in token.value or not token.value.isascii():
            chars = []
            pos = 0
            while pos < len(token.value):
                start = pos
                char = token.value[pos]
                if char == "\\":
                    match = _UCN.match(token.value, pos)
                    char = self.universal_character(match[0], token.lexpos + pos)
                    pos = match.end()
                else:
                    pos += 1
                cp = ord(char)
                if cp >= 128 or token.value[start] == "\\":
                    if not valid_identifier_scalar(cp, initial=not chars):
                        raise self.error(token.lexpos + start, "character not allowed in C identifier")
                chars.append(char)
            token.spelling = token.value
            token.value = "".join(chars)
        token.type = self.keywords.get(token.value, "NAME")
        return token

    def t_NUMBER(self, token):
        r"(?:[0-9]|\.[0-9])(?:[eEpP][+-]|[a-zA-Z0-9_.]|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|[^\x00-\x7f])*"
        # Clang 18 (NumericLiteralParser + Sema) on the x86_64 target: errors at the character Clang points at.
        # GNU imaginary constants `2i`, binary constants `0b101` and C23 `_BitInt` literals `1wb` are accepted in
        # C17 and reported only under -pedantic: accepted in GNU mode and system headers; the strict parse reports
        # them when the parser takes the token (``__extension__`` silences it, as in Clang -pedantic-errors).  A
        # binary constant with an error reports the extension first (Clang does, at the literal).
        error, info = numeric_literal(token.value)
        gnu = self.in_system_header or (getattr(self, "gnu_extensions", False) and not self.has_diagnostic_pragmas())
        if info["binary"] and not gnu:
            token.pedantic = (token.lexpos, "GNU extension (binary integer literal) outside GNU mode")
        if error is not None:
            if getattr(token, "pedantic", None) is not None:
                token.lex_error = (token.lexpos + error[0], error[1])
                return token
            raise self.error(token.lexpos + error[0], error[1])
        if info["imaginary"]:
            token.gnu_imaginary = True
            if not gnu and getattr(token, "pedantic", None) is None:
                token.pedantic = (token.lexpos, "GNU extension (imaginary constant) outside GNU mode")
        if info["bitint"] and not gnu and getattr(token, "pedantic", None) is None:
            token.pedantic = (token.lexpos, "'_BitInt' suffix for literals is a C23 extension")
        return token

    def t_digraph(self, token):
        r"<:|:>|<%|%>"
        token.spelling = token.value
        token.type = token.value = {"<:": "[", ":>": "]", "<%": "{", "%>": "}"}[token.value]
        return token

    def t_ASSIGN_OP(self, token):
        r"<<=|>>=|[+*/%&^|\-]="
        return token

    t_ELLIPSIS = r"\.\.\."
    t_INC = r"\+\+"
    t_DEC = r"--"
    t_ARROW = r"->"
    t_SHIFT = r"<<|>>"
    t_COMPARE = r"<=|>="
    t_EQUAL = r"==|!="
    t_AND = r"&&"
    t_OR = r"\|\|"

    def error(self, pos, message):
        return CParseError(self.source, pos, message)

    def t_error(self, token):
        if ord(token.value[0]) < 128 and not getattr(self, "tolerant", False):
            # a stray ASCII character (a backslash, a backquote, `@`, a control character): Clang lexes it as a
            # token of its own (tok::unknown / tok::at) and the parser stops there, so the error is the parser's at
            # that token (audit6 R24: `int a = 1 <backslash> + 2;` is "expected ';'" after the `1`)
            token.type = "UNKNOWN"
            token.value = token.value[0]
            token.lexer.lexpos = token.lexpos + 1
            return token
        raise self.error(token.lexpos, f"unexpected character {token.value[0]!r}")
