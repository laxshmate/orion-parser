"""Constant expressions of Java (JLS SE 21 §15.29): the values, with Java's types and arithmetic.

A value is a pair ``(type, value)``: type one of the primitive types or ``String``; int for the integral types and
``char`` (the code unit), bool, float (``float`` values rounded to binary32), str (code units joined to characters).
``None``: not a constant expression.  ``UNKNOWN``: it depends on a name that is not decided inside the file.

The evaluator is a generator run by ``run``: operator chains nest deeper than Python's recursion limit.
"""
from __future__ import annotations

from fractions import Fraction
import math
import re

UNKNOWN = "unknown"
_BITS = {"byte": 8, "short": 16, "int": 32, "long": 64}
INTEGRAL = frozenset(("byte", "short", "char", "int", "long"))
NUMERIC = INTEGRAL | {"float", "double"}
PRIMITIVE = NUMERIC | {"boolean"}
_ESCAPE = re.compile(r"\\([0-3]?[0-7]?[0-7]|.)", re.S)
_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", "s": " "}


def run(generator):
    """The return value of a generator that yields the generators it needs the values of."""
    stack, value = [generator], None
    while True:
        try:
            called = stack[-1].send(value)
        except StopIteration as done:
            stack.pop()
            value = done.value
            if not stack:
                return value
        else:
            stack.append(called)
            value = None


def round_to(fraction, precision, emin, emax):
    """The nearest binary floating-point number (ties to even) as a Python float; inf when it overflows."""
    if not fraction:
        return 0.0
    n, d = abs(fraction.numerator), fraction.denominator
    exponent = n.bit_length() - d.bit_length()
    if (n << -exponent if exponent < 0 else n) < (d << exponent if exponent > 0 else d):
        exponent -= 1
    shift = precision - 1 - max(exponent, emin)
    scaled = Fraction(n, d) * (Fraction(2) ** shift)
    units = scaled.numerator // scaled.denominator
    rest = scaled - units
    if rest > Fraction(1, 2) or rest == Fraction(1, 2) and units & 1:
        units += 1
    if units.bit_length() - shift - 1 > emax:
        value = math.inf
    else:
        value = math.ldexp(units, -shift)
    return -value if fraction < 0 else value


def to_float(value, kind):
    """An int, Fraction or Python float as a Java ``float`` / ``double``."""
    if value.__class__ is float:
        if kind == "double" or value != value or value in (math.inf, -math.inf):
            return value
        if not value:
            return value                        # keeps -0.0
        rounded = round_to(Fraction(value), 24, -126, 127)
        return math.copysign(rounded, value)
    return round_to(Fraction(value), 24, -126, 127) if kind == "float" else round_to(Fraction(value), 53, -1022, 1023)


def wrap(value, kind):
    if kind == "char":
        return value & 0xFFFF
    bits = _BITS[kind]
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def convert(value, kind):
    """Assignment or cast of a constant to a primitive type (JLS §5.1.2, §5.1.3) or to String; None when impossible."""
    own, v = value
    if own == kind:
        return value
    if kind not in NUMERIC or own not in NUMERIC:
        return None
    if kind in ("float", "double"):
        return kind, to_float(v, kind)
    if v.__class__ is float:
        if v != v:
            v = 0
        else:
            wide = "long" if kind == "long" else "int"
            limit = 1 << (_BITS[wide] - 1)
            v = -limit if v <= -limit else limit - 1 if v >= limit - 1 else int(v)
    return kind, wrap(v, kind)


_WIDER = {"int": 1, "long": 2, "float": 3, "double": 4}


def assignable(value, kind, exact=True):
    """Is a constant a value of a variable of the type (JLS §5.2)?  ``exact`` False: only its type is known."""
    own, v = value
    if own == kind:
        return True
    if own not in NUMERIC or kind not in NUMERIC:
        return False
    if kind in _WIDER:
        return _WIDER.get(own, 0) < _WIDER[kind]
    return own not in ("long", "float", "double") and (not exact or wrap(v, kind) == v)


def _decimal(value, single):
    """The digits and the exponent (0.d1d2… × 10^e) of Double.toString / Float.toString (JDK 19 and later)."""
    if single:
        for precision in range(1, 10):
            text = f"{value:.{precision - 1}e}"
            if to_float(Fraction(text), "float") == value:
                break
    else:
        text = repr(value)
    significand, _, power = text.partition("e")
    whole, _, fraction = significand.partition(".")
    digits, exponent = whole + fraction, int(power or 0) + len(whole)
    stripped = digits.lstrip("0")
    exponent -= len(digits) - len(stripped)
    stripped = stripped.rstrip("0")
    if len(stripped) == 1:                      # with two digits a number may be closer (4.9E-324)
        text = f"{value:.1e}"
        if (to_float(Fraction(text), "float") if single else float(text)) == value:
            significand, _, power = text.partition("e")
            stripped, exponent = significand.replace(".", "").rstrip("0"), int(power) + 1
    return stripped, exponent


def float_text(value, kind):
    if value != value:
        return "NaN"
    if value in (math.inf, -math.inf):
        return "Infinity" if value > 0 else "-Infinity"
    sign = "-" if math.copysign(1, value) < 0 else ""
    if not value:
        return sign + "0.0"
    digits, exponent = _decimal(abs(value), kind == "float")
    if -3 < exponent <= 7:
        if exponent <= 0:
            return f"{sign}0.{'0' * -exponent}{digits}"
        return f"{sign}{digits[:exponent].ljust(exponent, '0')}.{digits[exponent:] or '0'}"
    return f"{sign}{digits[0]}.{digits[1:] or '0'}E{exponent - 1}"


def join_units(text):
    """Surrogate pairs written as two escapes are one character."""
    if any("\ud800" <= c <= "\udfff" for c in text):
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")
    return text


def text_of(value):
    """String conversion (JLS §5.1.11)."""
    kind, v = value
    if kind == "String":
        return v
    if kind == "boolean":
        return "true" if v else "false"
    if kind == "char":
        return chr(v)
    return float_text(v, kind) if kind in ("float", "double") else str(v)


def attribute(value):
    """What ``Var.constant`` holds: int, bool or str; the floating-point types as the text Java prints."""
    kind, v = value
    return v if kind in ("byte", "short", "int", "long", "boolean", "String") else text_of(value)


def _unescape(body):
    def one(match):
        what = match[1]
        return chr(int(what, 8)) if what[0] in "01234567" else _ESCAPES.get(what, what)
    return join_units(_ESCAPE.sub(one, body)) if "\\" in body else body


def literal(node, negative=False):
    raw = node["raw"]
    if raw in ("true", "false"):
        return "boolean", raw == "true"
    if raw == "null":
        return None
    if "value" in node:                         # a text block
        return "String", join_units(node["value"])
    if raw[0] == '"':
        return "String", _unescape(raw[1:-1])
    if raw[0] == "'":
        return "char", ord(_unescape(raw[1:-1]))
    text = raw.lower().replace("_", "")
    hexadecimal = text.startswith("0x")
    if "." in text or ("p" in text if hexadecimal else "e" in text or text[-1] in "fd"):
        kind = "float" if text.endswith("f") else "double"
        text = text.rstrip("fd") if not hexadecimal else text.removesuffix("f").removesuffix("d")
        if hexadecimal:
            digits, _, power = text[2:].partition("p")
            whole, _, fraction = digits.partition(".")
            exact = Fraction(int(whole + fraction or "0", 16)) * Fraction(2) ** (int(power) - 4 * len(fraction))
        elif kind == "double":
            return kind, float(text)
        else:
            exact = Fraction(text if text[0] != "." else "0" + text)
        return kind, to_float(exact, kind)
    kind = "long" if text.endswith("l") else "int"
    text = text.removesuffix("l")
    if hexadecimal:
        number = int(text[2:], 16)
    elif text.startswith("0b"):
        number = int(text[2:], 2)
    elif len(text) > 1 and text[0] == "0":
        number = int(text, 8)
    else:
        number = int(text)
    return kind, wrap(number, kind)             # 2147483648 is only written behind a minus


def promote(kind):
    return "int" if kind in ("byte", "short", "char") else kind


def _binary_type(a, b):
    for kind in ("double", "float", "long"):
        if kind in (a, b):
            return kind
    return "int"


def unary(operator, value):
    kind, v = value
    if operator == "!":
        return ("boolean", not v) if kind == "boolean" else None
    if kind not in NUMERIC:
        return None
    kind = promote(kind)
    if operator == "+":
        return kind, v
    if operator == "-":
        return kind, -v if v.__class__ is float else wrap(-v, kind)
    return (kind, wrap(~v, kind)) if operator == "~" and kind in INTEGRAL else None


def _divide(operator, a, b):
    if a.__class__ is not float:
        if not b:
            return None                         # throws: not a constant expression
        q = abs(a) // abs(b)
        q = -q if (a < 0) != (b < 0) else q
        return q if operator == "/" else a - q * b
    if a != a or b != b:
        return math.nan
    if operator == "%":
        return math.nan if not b or math.isinf(a) else math.fmod(a, b)
    if not b:
        return math.nan if not a else math.copysign(math.inf, a) * math.copysign(1, b)
    return a / b


_COMPARE = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b,
            "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def binary(operator, left, right, loose=None):
    (lk, a), (rk, b) = left, right
    if operator == "+" and "String" in (lk, rk):
        return "String", join_units(text_of(left) + text_of(right))
    if operator in ("==", "!=") and lk == rk and lk in ("String", "boolean"):
        return "boolean", (a == b) == (operator == "==")
    if lk == rk == "boolean":
        if operator in ("&", "&&"):
            return lk, a and b
        if operator in ("|", "||"):
            return lk, a or b
        return (lk, a != b) if operator == "^" else None
    if lk not in NUMERIC or rk not in NUMERIC:
        return None
    if operator in ("<<", ">>", ">>>"):
        kind = promote(lk)
        if kind not in INTEGRAL or rk not in INTEGRAL:
            return None
        count = b & (_BITS[kind] - 1)
        if operator == "<<":
            return kind, wrap(a << count, kind)
        if operator == ">>>":
            if kind == "long" == rk:
                return None                     # JLS §15.29 calls it constant; javac 21 does not fold it
            a &= (1 << _BITS[kind]) - 1
        return kind, wrap(a >> count, kind)
    kind = _binary_type(lk, rk)
    a, b = convert(left, kind)[1], convert(right, kind)[1]
    if operator in _COMPARE:
        return "boolean", _COMPARE[operator](a, b)
    floating = kind in ("float", "double")
    if operator in ("&", "|", "^"):
        return None if floating else (kind, a & b if operator == "&" else a | b if operator == "|" else a ^ b)
    if operator in ("/", "%"):
        v = _divide(operator, a, b)
        if v is None:
            return (kind, 1) if loose is not None and loose.zero else None
    elif operator in ("+", "-", "*"):
        v = a + b if operator == "+" else a - b if operator == "-" else a * b
    else:
        return None
    return kind, to_float(v, kind) if floating else wrap(v, kind)


def conditional(test, then, other):
    """JLS §15.25: the type of the result is found from both operands."""
    chosen = then if test[1] else other
    a, b = then[0], other[0]
    if a == b:
        return chosen
    if a not in NUMERIC or b not in NUMERIC:
        return None                             # boxed: not a primitive or String result
    small = ("byte", "short", "char")
    if {a, b} == {"byte", "short"}:
        return convert(chosen, "short")
    for kind, (other_kind, number) in ((a, other), (b, then)):
        if kind in small and other_kind == "int" and wrap(number, kind) == number:
            return convert(chosen, kind)
    return convert(chosen, _binary_type(a, b))


class Loose:
    """For ``evaluate``: a value may be one that only has the right type.  ``zero``: a division by zero has a value too."""
    __slots__ = ("used", "zero")

    def __init__(self, zero=False):
        self.used = False
        self.zero = zero


def evaluate(node, name, loose=None):
    """Generator: the value of an expression.  ``name(node)`` is a generator for a NameExpression.  ``loose``: a ``Loose``."""
    kind = node["type"]
    if kind == "Literal":
        return literal(node)
    if kind == "NameExpression":
        return (yield name(node))
    if kind == "ParenthesizedExpression":
        return (yield evaluate(node["expression"], name, loose))
    if kind == "UnaryExpression":
        if node["operator"] in ("++", "--"):
            return None
        value = yield evaluate(node["operand"], name, loose)
        return value if value is None or value is UNKNOWN else unary(node["operator"], value)
    if kind == "BinaryExpression":
        left = yield evaluate(node["left"], name, loose)
        if left is None:
            return None
        right = yield evaluate(node["right"], name, loose)
        if right is None or left is UNKNOWN or right is UNKNOWN:
            return None if right is None else UNKNOWN
        return binary(node["operator"], left, right, loose)
    if kind == "ConditionalExpression":
        values = []
        for key in ("condition", "then", "else"):
            values.append((yield evaluate(node[key], name, loose)))
            if values[-1] is None:
                return None
        if values[0] is UNKNOWN and loose is not None:
            loose.used = True
            values[0] = "boolean", True
        if UNKNOWN in values:
            return UNKNOWN
        return conditional(*values) if values[0][0] == "boolean" else None
    if kind == "CastExpression":
        target = node["target"]
        wanted = target.get("name")
        if target.get("dimensions") or not (wanted in PRIMITIVE or wanted in ("String", "java.lang.String")):
            return None
        value = yield evaluate(node["operand"], name, loose)
        if value is None or value is UNKNOWN:
            return value
        return convert(value, "String" if wanted == "java.lang.String" else wanted)
    return None
