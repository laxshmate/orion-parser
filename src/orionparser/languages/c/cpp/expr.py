"""``#if`` expressions: intmax_t / uintmax_t arithmetic as GNU cpp evaluates it.

The caller (the preprocessor) has already macro-expanded the line and replaced ``defined X`` and the
``__has_*`` operators by numbers; any identifier left is 0 (``true``/``false`` too: C, not C++).
Values are ``(int, unsigned)`` pairs; signed values live in [-2**63, 2**63), unsigned ones in
[0, 2**64).  Errors that GNU cpp reports only for evaluated operands (division by zero, signed
overflow) are not reported inside the unevaluated side of ``&&``, ``||`` and ``?:``.
"""
from __future__ import annotations

import re

from .tokens import CHAR, IDENT, NUMBER, OTHER, PUNCT, STRING

BITS = 64
MASK = (1 << BITS) - 1
SIGN = 1 << (BITS - 1)


class ExprError(Exception):
    def __init__(self, message, token=None, clang_at=None):
        super().__init__(message)
        self.message = message
        self.token = token
        self.clang_at = clang_at        # the token where Clang reports it, when that differs (spec §3)


def _wrap(value, unsigned):
    value &= MASK
    if not unsigned and value & SIGN:
        value -= 1 << BITS
    return value


_HEX = re.compile(r"0[xX]([0-9a-fA-F]*)(\.[0-9a-fA-F]*)?([pP][+-]?[0-9]*)?(.*)$", re.S)
_BIN = re.compile(r"0[bB]([0-9]*)()()(.*)$", re.S)
_DEC = re.compile(r"([0-9]*)(\.[0-9]*)?([eE][+-]?[0-9]*)?(.*)$", re.S)
_SUFFIX = re.compile(r"(?:[uU](?:ll|LL|l|L)?|(?:ll|LL|l|L)[uU]?)?$")


def parse_number(text, warn, skip, types=None):
    """Value of an integer pp-number in #if, as (value, unsigned).  ``types`` may ask for the pedantic
    warnings of C90 (long long) and before C2X (binary constants)."""
    low = text[:2].lower()
    base = 16 if low == "0x" else 2 if low == "0b" else 10
    if base == 2 and types and types.get("pedantic_binary"):
        warn("binary constants are a C2X feature or GCC extension")
    m = (_HEX if base == 16 else _BIN if base == 2 else _DEC).match(text)
    digits, frac, exp, suffix = m.group(1), m.group(2), m.group(3), m.group(4)
    if frac or exp:
        if re.fullmatch(r"[fFlLdD]?|[fF](?:16|32|64|128)x?|[iIjJ]", suffix or "") or True:
            raise ExprError("floating constant in preprocessor expression")
    if not _SUFFIX.fullmatch(suffix):
        if re.fullmatch(r"(?:[uUlL]*[iIjJ][uUlL]*)", suffix):
            raise ExprError("imaginary number in preprocessor expression")
        raise ExprError('invalid suffix "%s" on integer constant' % (suffix if digits or base == 10 else text[1:]))
    if base != 10 and not digits:
        raise ExprError('invalid suffix "%s" on integer constant' % text[1:])
    if types and types.get("pedantic_long_long") and "ll" in suffix.lower():
        warn("use of C99 long long integer constant")
    if base == 2 and re.search(r"[2-9]", digits):
        raise ExprError('invalid digit "%s" in binary constant' % re.search(r"[2-9]", digits).group())
    unsigned = "u" in suffix.lower()
    if base == 10 and digits.startswith("0") and len(digits) > 1:
        bad = re.search(r"[89]", digits)
        if bad:
            raise ExprError('invalid digit "%s" in octal constant' % bad.group())
        base = 8
    value = int(digits, base)
    if value > MASK:
        warn("integer constant is too large for its type")
        value &= MASK
    elif not unsigned and value & SIGN:
        if base == 10:
            warn("integer constant is so large that it is unsigned")
        unsigned = True
    return _wrap(value, unsigned), unsigned


_SIMPLE = {"n": 10, "t": 9, "v": 11, "b": 8, "r": 13, "f": 12, "a": 7, "\\": 92, "?": 63, "'": 39, '"': 34,
           "e": 27, "E": 27}


def _units(body, width, warn, start=0):
    """Code units of the contents of a character constant (escapes interpreted).  ``start``: where ``body`` begins
    in the token's text (an escape's diagnostic names the place of its backslash: Clang)."""
    out = []
    i, n = 0, len(body)
    limit = (1 << width) - 1
    narrow = width == 8
    copied = 0                  # (the end of a run of characters taken as bytes)
    while i < n:
        c = body[i]
        if c != "\\":
            cp = ord(c)
            if i >= copied:
                stop = body.find("\\", i)
                stop = n if stop < 0 else stop
                if any("\udc80" <= ch <= "\udcff" for ch in body[i:stop]):
                    # bytes that are not UTF-8 (a Latin-1 file, spec §12.21.3).  A plain constant: GCC and Clang take
                    # the run's bytes, Clang -pedantic-errors rejects it (ExtWarn); with a prefix both reject it
                    if start != 1:
                        raise ExprError("illegal character encoding in character literal" if getattr(warn, "clang", False) else
                                        "converting to execution character set: Invalid argument")
                    warn("illegal character encoding in character literal", "clang-pedantic")
                    for ch in body[i:stop]:
                        out.extend(bytes((ord(ch) - 0xDC00,)) if "\udc80" <= ch <= "\udcff" else ch.encode("utf-8"))
                    i = copied = stop
                    continue
                copied = stop
            if 0xDC80 <= cp <= 0xDCFF:          # undecodable byte (surrogate escape)
                out.append(cp - 0xDC00)
            elif narrow and cp > 0x7F:
                out.extend(c.encode("utf-8"))
                if start == 1:
                    # (a plain character constant: GCC packs the bytes, a multi-character constant; Clang rejects a
                    # character its type cannot hold)
                    warn("character too large for enclosing character literal type", "clang-only-error")
            elif width == 16 and cp > 0xFFFF:
                cp -= 0x10000
                out += [0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF)]
            else:
                out.append(cp)
            i += 1
            continue
        at = start + i                  # (the backslash)
        i += 1
        if i >= n:
            out.append(92)
            break
        c = body[i]
        if c in "01234567":
            j = i
            while j < n and j < i + 3 and body[j] in "01234567":
                j += 1
            v = int(body[i:j], 8)
            if v > limit:
                warn("octal escape sequence out of range", "pedwarn", at)
                v &= limit
            out.append(v)
            i = j
        elif c == "x":
            j = i + 1
            while j < n and body[j] in "0123456789abcdefABCDEF":
                j += 1
            if j == i + 1:
                raise ExprError("\\x used with no following hex digits")
            v = int(body[i + 1:j], 16)
            if v > limit:
                warn("hex escape sequence out of range", "pedwarn", at)
                v &= limit
            out.append(v)
            i = j
        elif c in "uU":
            k = 4 if c == "u" else 8
            hexs = body[i + 1:i + 1 + k]
            if len(hexs) != k or not re.fullmatch(r"[0-9a-fA-F]+", hexs):
                raise ExprError("incomplete universal character name \\%s%s" % (c, hexs))
            cp = int(hexs, 16)
            ch = chr(cp)
            if narrow:
                out.extend(ch.encode("utf-8", "surrogatepass"))
            elif width == 16 and cp > 0xFFFF:
                cp -= 0x10000
                out += [0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF)]
            else:
                out.append(cp)
            i += 1 + k
        else:
            if c not in _SIMPLE:
                warn("unknown escape sequence: '\\%s'" % c, "pedwarn", at)
                out.append(ord(c))
            else:
                if c in "eE":
                    pass       # GNU extension (pedantic only)
                out.append(_SIMPLE[c])
            i += 1
    return out


def char_value(text, types, warn):
    """Value of a character constant in #if, as (value, unsigned)."""
    prefix = text[:text.index("'")]
    body = text[len(prefix) + 1:-1]
    char_bits = types.get("char_bits", 8)
    int_bits = types.get("int_bits", 32)
    if prefix == "":
        width, unsigned_p = char_bits, not types.get("char_signed", True)
    elif prefix == "L":
        width, unsigned_p = types.get("wchar_bits", 32), not types.get("wchar_signed", True)
    elif prefix == "u":
        width, unsigned_p = types.get("char16_bits", 16), True
    else:
        width, unsigned_p = types.get("char32_bits", 32), True
    units = _units(body, width, warn, len(prefix) + 1)
    if not units:
        raise ExprError("empty character constant")
    if prefix == "":
        max_chars = int_bits // width
        result = 0
        mask = (1 << width) - 1
        for u in units:
            result = ((result << width) | (u & mask)) & 0xFFFFFFFF
        i = len(units)
        # (warnings in GCC and Clang alike, not pedantic: no error under -pedantic-errors)
        if i > max_chars:
            warn("character constant too long for its type", "warning")
        elif i > 1:
            warn("multi-character character constant", "warning")
        if i > 1:
            unsigned_p = False
            width = int_bits
        if width < 32:
            mask = (1 << width) - 1
            if unsigned_p or not result & (1 << (width - 1)):
                result &= mask
            else:
                result |= ~mask & 0xFFFFFFFF
    else:
        if len(units) > 1:
            # (GCC: a warning; Clang: an error, "wide / Unicode character literals may not contain multiple
            # characters")
            warn("character constant too long for its type", "clang-error")
        result = units[-1] & ((1 << width) - 1)
        if width < 32 and not unsigned_p and result & (1 << (width - 1)):
            result |= ~((1 << width) - 1) & 0xFFFFFFFF
    # cppchar_t is 32 bits; sign-extend into intmax_t unless the constant is unsigned.
    if not unsigned_p and result & 0x80000000:
        result -= 1 << 32
    return _wrap(result, unsigned_p), unsigned_p


_BINARY = {
    "*": 10, "/": 10, "%": 10, "+": 9, "-": 9, "<<": 8, ">>": 8, "<": 7, ">": 7, "<=": 7, ">=": 7,
    "==": 6, "!=": 6, "&": 5, "^": 4, "|": 3, "&&": 2, "||": 1,
}


_VALID_OPS = frozenset(("+", "-", "*", "/", "%", "<<", ">>", "<", ">", "<=", ">=", "==", "!=", "&", "^", "|",
                        "&&", "||", "!", "~", "?", ":", ",", "(", ")"))


class Evaluator:
    """Recursive-descent evaluation over a list of already expanded tokens.

    ``warn(message, token, severity, at)`` receives the warnings ("pedwarn": GCC's pedantic warning; "warning";
    "gcc-pedwarn": a pedwarn in GCC, a warning in Clang; "clang-error": a warning in GCC, an error in Clang; ``at``:
    the place inside the token's text, a backslash); ``soft(message, token)`` the errors after which
    GNU cpp keeps evaluating (an invalid number or character constant counts as 0); other errors raise
    :class:`ExprError`.  Positions follow GNU cpp: the token it was looking at, or ``eof`` (the end of
    the line) when there is none.
    """

    def __init__(self, tokens, types, warn, directive="#if", eof=None, soft=None):
        self.pending = []            # operators waiting for their right operand (cpplib's operator stack)
        self.toks = tokens
        self.eof = eof
        self.i = 0
        self.types = types
        self.warn = warn
        self.soft = soft
        self.skip = 0
        self.directive = directive

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def here(self):
        """The token GNU cpp is looking at (the end of the directive when none is left)."""
        return self.toks[self.i] if self.i < len(self.toks) else self.eof

    def op(self, tok):
        if tok is None or tok.kind != PUNCT:
            return None
        return tok.canon

    def unexpected(self, tok):
        """The error for a token where an operator was expected."""
        if tok.kind == STRING or tok.kind == OTHER or (tok.kind == PUNCT and tok.canon not in _VALID_OPS):
            return ExprError('token "%s" is not valid in preprocessor expressions' % tok.text, tok)
        if self.op(tok) == ")":
            return ExprError("missing '(' in expression", tok)
        if self.op(tok) == ":":
            return ExprError("':' without preceding '?'", tok)
        before = self.toks[self.i - 1] if 0 < self.i <= len(self.toks) else None
        clang_at = before if self.op(tok) == "(" and before is not None and before.kind == IDENT else None
        # (an identifier followed by `(`: Clang's "function-like macro 'x' is not defined", at the identifier)
        return ExprError('missing binary operator before token "%s"' % tok.text, tok, clang_at)

    def overflow(self):
        if not self.skip:
            # (a pedwarn in GCC, a plain warning in Clang: "gcc-pedwarn")
            self.warn("integer overflow in preprocessor expression", self.here(), "gcc-pedwarn")

    def run(self):
        if not self.toks:
            raise ExprError("%s with no expression" % self.directive, self.eof)
        value = self.comma(top=True)
        tok = self.peek()
        if tok is not None:
            raise self.unexpected(tok)
        return value

    def comma(self, top=False):
        value = self.cond()
        while self.op(self.peek()) == ",":
            tok = self.peek()
            if self.types.get("clang"):
                # Clang (-pedantic-errors: the strict analysis) reads the condition of #if as a conditional
                # expression: a comma at the top is not taken; inside parentheses it is an extension when evaluated
                if top:
                    raise ExprError("expected end of line in preprocessor expression", tok)
                if not self.skip:
                    self.warn("comma operator in operand of #if", tok, "clang-pedantic")
            self.i += 1
            value = self.cond()
        return value

    def cond(self):
        value = self.binary(1)
        if self.op(self.peek()) != "?":
            return value
        qtok = self.peek()
        self.i += 1
        test = value[0] != 0
        if not test:
            self.skip += 1
        if self.peek() is None or self.op(self.peek()) == ":":
            raise ExprError("operator '?' has no right operand", self.here())
        self.pending.append(qtok)
        a = self.comma()
        self.pending.pop()
        if not test:
            self.skip -= 1
        if self.op(self.peek()) != ":":
            tok = self.peek()
            if tok is not None and self.op(tok) != ")":
                raise self.unexpected(tok)
            raise ExprError("'?' without following ':'", self.here())
        ctok = self.peek()
        self.i += 1
        if test:
            self.skip += 1
        if self.peek() is None:
            raise ExprError("operator ':' has no right operand", self.here())
        self.pending.append(ctok)
        b = self.cond()
        self.pending.pop()
        if test:
            self.skip -= 1
        unsigned = a[1] or b[1]
        chosen = a if test else b
        return _wrap(chosen[0], unsigned), unsigned

    def binary(self, level):
        if level > 10:
            return self.unary()
        left = self.binary(level + 1)
        while True:
            tok = self.peek()
            o = self.op(tok)
            if o not in _BINARY or _BINARY[o] != level:
                return left
            self.i += 1
            if self.peek() is None:
                raise ExprError("operator '%s' has no right operand" % tok.text, self.here())
            if o == "&&" or o == "||":
                short = (left[0] == 0) if o == "&&" else (left[0] != 0)
                if short:
                    self.skip += 1
                self.pending.append(tok)
                right = self.binary(level + 1)
                self.pending.pop()
                if short:
                    self.skip -= 1
                if o == "&&":
                    left = (1 if left[0] and right[0] else 0, False)
                else:
                    left = (1 if left[0] or right[0] else 0, False)
                continue
            self.pending.append(tok)
            right = self.binary(level + 1)
            self.pending.pop()
            left = self.apply(o, left, right, tok)

    def apply(self, o, left, right, tok):
        a, au = left
        b, bu = right
        if o in ("<<", ">>"):
            unsigned = au
            n = b
            if not bu and n < 0:
                o = "<<" if o == ">>" else ">>"
                n = -n
            if o == "<<":
                if n >= BITS:
                    r = 0
                    if not unsigned and a != 0:
                        self.overflow()
                else:
                    r = _wrap(a << n, unsigned)
                    if not unsigned and (r >> n) != a:
                        self.overflow()
                return r, unsigned
            if n >= BITS:
                r = -1 if (not unsigned and a < 0) else 0
            else:
                r = a >> n if not unsigned else (a & MASK) >> n
            return _wrap(r, unsigned), unsigned
        unsigned = au or bu
        if unsigned:
            a &= MASK
            b &= MASK
        if o in ("<", ">", "<=", ">=", "==", "!="):
            r = {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "==": a == b, "!=": a != b}[o]
            return int(r), False
        if o in ("/", "%"):
            if b == 0:
                # cpplib (num_div_op) reports it and goes on with the left operand as the value
                if not self.skip:
                    if self.soft is None:
                        raise ExprError("division by zero in #if", tok)
                    self.soft("division by zero in #if", tok)
                return _wrap(a, unsigned), unsigned
            if unsigned:
                r = a // b if o == "/" else a % b
            else:
                q = abs(a) // abs(b)
                if (a < 0) != (b < 0):
                    q = -q
                r = q if o == "/" else a - q * b
                if o == "/" and _wrap(r, False) != r:
                    self.overflow()
            return _wrap(r, unsigned), unsigned
        r = {"*": lambda: a * b, "+": lambda: a + b, "-": lambda: a - b,
             "&": lambda: a & b, "^": lambda: a ^ b, "|": lambda: a | b}[o]()
        if not unsigned and o in "*+-" and _wrap(r, False) != r:
            self.overflow()
        return _wrap(r, unsigned), unsigned

    def unary(self):
        tok = self.peek()
        if tok is None:
            raise ExprError("#if with no expression" if self.i == 0 else "operator has no right operand", self.eof)
        o = self.op(tok)
        if o in ("+", "-", "~", "!"):
            self.i += 1
            if self.peek() is None:
                raise ExprError("operator '%s' has no right operand" % tok.text, self.here())
            self.pending.append(tok)
            v, u = self.unary()
            self.pending.pop()
            if o == "+":
                return v, u
            if o == "-":
                r = -v
                if not u and _wrap(r, False) != r:
                    self.overflow()
                return _wrap(r, u), u
            if o == "~":
                return _wrap(~v, u), u
            return (0 if v else 1), False
        return self.primary()

    def primary(self):
        tok = self.peek()
        self.i += 1
        k = tok.kind
        if k == NUMBER or k == CHAR:
            def warn(message, severity="pedwarn", at=None):
                self.warn(message, tok, severity, at)
            warn.clang = bool(self.types.get("clang"))
            try:
                if k == NUMBER:
                    return parse_number(tok.text, warn, self.skip, self.types)
                return char_value(tok.text, self.types, warn)
            except ExprError as error:
                if self.soft is None:
                    if error.token is None:
                        error.token = tok
                    raise
                self.soft(error.message, tok)
                return 0, False
        if k == IDENT:
            return 0, False
        o = self.op(tok)
        if o == "(":
            if self.op(self.peek()) == ")":
                raise ExprError("missing expression between '(' and ')'", self.peek())
            self.pending.append(tok)
            v = self.comma()
            self.pending.pop()
            if self.op(self.peek()) != ")":
                nxt = self.peek()
                if nxt is None:
                    raise ExprError("missing ')' in expression", tok)
                raise self.unexpected(nxt)
            self.i += 1
            return v
        if k == PUNCT and o not in _VALID_OPS or k == STRING or k == OTHER:
            raise ExprError('token "%s" is not valid in preprocessor expressions' % tok.text, tok)
        top = self.pending[-1] if self.pending else None
        if top is not None and self.op(top) != "(":
            raise ExprError("operator '%s' has no right operand" % top.text, tok)
        if o == ")":
            raise ExprError("missing expression between '(' and ')'", tok)
        raise ExprError("operator '%s' has no left operand" % tok.text, tok)


def evaluate(tokens, types, warn, directive="#if", eof=None, soft=None):
    """Evaluate; returns (value, unsigned). Raises ExprError (``eof``: position of the end of the line)."""
    return Evaluator(tokens, types, warn, directive, eof, soft).run()
