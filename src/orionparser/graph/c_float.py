"""Floating-point values of the constant evaluator as Clang's APFloat computes them (spec §12.15, §12.20).

Every operation rounds to the format of its type, to nearest with ties to even, with subnormals, signed zeros,
infinities and NaNs: ``float`` is IEEE binary32 (each operation of float operands is a float operation:
FLT_EVAL_METHOD 0), ``double`` binary64, ``long double`` the target's (x86-64: the x87 80-bit extended format,
64-bit significand; AArch64: IEEE binary128; 32-bit ARM: double), ``_Float128`` / ``__float128`` binary128 and
``_Float16`` binary16.  Values are exact rationals (fractions.Fraction) rounded once per operation, so nothing
depends on Python's double arithmetic but the double format itself (which is the same rounding).

A value of the evaluator is a Python ``float`` for a double, an ``FP`` (a float subclass: its ``float`` value is
the nearest double, for the code that only needs an approximation) for the other formats, and a ``Cx`` for a
complex value (C11 Annex G multiplication and division as ExprConstant.cpp's ComplexExprEvaluator).
"""
from __future__ import annotations

from fractions import Fraction
import math
import re

# format -> (significand bits including the leading one, minimum normal exponent, maximum exponent)
FORMATS = {"bfloat": (8, -126, 127), "half": (11, -14, 15), "fp16": (11, -14, 15), "single": (24, -126, 127), "double": (53, -1022, 1023),
           "x87": (64, -16382, 16383), "quad": (113, -16382, 16383)}
RANK = {"bfloat": -1, "half": 0, "fp16": 1, "single": 1, "double": 2, "x87": 3, "quad": 3}


class R:
    """An exact floating value: ``kind`` "num" / "inf" / "nan" / "snan", ``neg`` its sign, ``q`` its magnitude
    (a Fraction, for "num")."""
    __slots__ = ("kind", "neg", "q")

    def __init__(self, kind, neg=False, q=Fraction(0)):
        self.kind, self.neg, self.q = kind, neg, q

    def is_nan(self):
        return self.kind in ("nan", "snan")

    def is_zero(self):
        return self.kind == "num" and self.q == 0

    def value(self):
        """The signed Fraction of a finite value."""
        return -self.q if self.neg else self.q


def _ilog2(q):
    """floor(log2(q)) of a positive Fraction."""
    e = q.numerator.bit_length() - q.denominator.bit_length()
    if Fraction(2) ** e > q:
        e -= 1
    elif Fraction(2) ** (e + 1) <= q:
        e += 1
    return e


def round_to(r, fmt):
    """``r`` rounded to the format ``fmt`` (to nearest, ties to even; overflow to infinity)."""
    if r.kind != "num" or r.q == 0:
        return R(r.kind, r.neg, r.q if r.kind == "num" else Fraction(0))
    p, emin, emax = FORMATS[fmt]
    e = max(_ilog2(r.q), emin)
    quantum = Fraction(2) ** (e - p + 1)
    m = r.q / quantum
    n = m.numerator // m.denominator
    rest = m - n
    if rest > Fraction(1, 2) or (rest == Fraction(1, 2) and n % 2):
        n += 1
    q = n * quantum
    if q >= Fraction(2) ** (emax + 1):
        return R("inf", r.neg)
    return R("num", r.neg, q)


def long_double(target):
    """The format of `long double` on the target ("x86", "arm", "aarch64")."""
    return {"x86": "x87", "aarch64": "quad"}.get(target, "double")


def fmt_of_words(words, target):
    """The format of a floating type named by its words, or None."""
    names = words.split() if isinstance(words, str) else []
    if "_Complex" in names:
        names = [w for w in names if w != "_Complex"]
    if "_Float128" in names or "__float128" in names:
        return "quad"
    if "_Float16" in names:
        return "half"
    if "__fp16" in names:
        return "fp16"           # (binary16 storage: every operation promotes it to float, `fmt_of` says single)
    if "__bf16" in names:
        return "bfloat"
    if "double" in names:
        return long_double(target) if "long" in names else "double"
    if "float" in names or "_Float32" in names:
        return "single"
    if "_Float64" in names or "_Float32x" in names:
        return "double"
    return None


class FP(float):
    """A floating value of a format other than double: ``r`` exact, the float value the nearest double."""

    def __new__(cls, r, fmt):
        self = float.__new__(cls, _approx(r))
        self.r, self.fmt = r, fmt
        return self

    def __repr__(self):
        return f"FP({float(self)!r}, {self.fmt})"


class Cx:
    """A complex value: ``re`` / ``im`` floating values of one format (or Int for a GNU integer complex)."""
    __slots__ = ("re", "im")

    def __init__(self, re_, im):
        self.re, self.im = re_, im


def _approx(r):
    if r.kind == "inf":
        return -math.inf if r.neg else math.inf
    if r.is_nan():
        return -math.nan if r.neg else math.nan
    try:
        x = float(r.q)
    except OverflowError:
        x = math.inf
    return -x if r.neg else x


def exact(x):
    """The R of a floating value of the evaluator (float, FP, int)."""
    if isinstance(x, FP):
        return x.r
    if isinstance(x, float):
        if x != x:
            return R("snan" if type(x).__name__ == "SNaN" else "nan", math.copysign(1.0, x) < 0)
        if x in (math.inf, -math.inf):
            return R("inf", x < 0)
        return R("num", math.copysign(1.0, x) < 0, abs(Fraction(x)))
    if isinstance(x, int):
        return R("num", x < 0, Fraction(abs(x)))
    raise TypeError(x)


def fmt_of(x):
    if isinstance(x, FP):
        return "single" if x.fmt == "fp16" else x.fmt
    return "double" if isinstance(x, float) else None


def make(r, fmt):
    """The evaluator's value of an R already in the format ``fmt``."""
    if fmt == "double":
        if r.kind == "snan":
            from .c_constant_builtins import SNaN
            return SNaN("nan")
        return _approx(r) if not (r.kind == "num" and r.q == 0) else (-0.0 if r.neg else 0.0)
    return FP(r, fmt)


def value(r, fmt):
    """``r`` rounded to ``fmt`` as the evaluator's value."""
    return make(round_to(r, fmt), fmt)


def convert(x, fmt):
    """A floating or integer value converted to the format ``fmt`` (the int's value, rounded)."""
    if isinstance(x, int):
        return value(R("num", x < 0, Fraction(abs(x))), fmt)
    r = exact(x)
    if r.kind == "snan" and fmt != fmt_of(x):
        r = R("nan", r.neg)              # (a conversion quiets a signaling NaN)
    return value(r, fmt)


def common(a, b):
    """The format of the usual arithmetic conversions of two values (an int takes the other's)."""
    fa, fb = fmt_of(a), fmt_of(b)
    if fa is None:
        return fb
    if fb is None:
        return fa
    return fa if RANK[fa] >= RANK[fb] else fb


# -- arithmetic on R (exact, then one rounding) -----------------------------------------------------------------
def add(a, b, fmt, negate_b=False):
    if a.is_nan() or b.is_nan():
        return _nan_of(a, b)             # (APFloat: the NaN operand, quieted; a subtrahend's sign not flipped)
    if negate_b:
        b = R(b.kind, not b.neg, b.q)
    if a.kind == "inf" or b.kind == "inf":
        if a.kind == "inf" and b.kind == "inf" and a.neg != b.neg:
            return R("nan")
        return R("inf", a.neg if a.kind == "inf" else b.neg)
    total = a.value() + b.value()
    if total == 0:
        # (an exact zero sum is +0 with ties to even, -0 only when both are -0)
        return R("num", a.neg and b.neg and a.q == 0 and b.q == 0)
    return round_to(R("num", total < 0, abs(total)), fmt)


def _nan_of(a, b):
    nan = a if a.is_nan() else b
    return R("nan", nan.neg)


def mul(a, b, fmt):
    if a.is_nan() or b.is_nan():
        return _nan_of(a, b)
    neg = a.neg != b.neg
    if a.kind == "inf" or b.kind == "inf":
        if a.is_zero() or b.is_zero():
            return R("nan")
        return R("inf", neg)
    return round_to(R("num", neg, a.q * b.q), fmt)


def div(a, b, fmt):
    if a.is_nan() or b.is_nan():
        return _nan_of(a, b)
    neg = a.neg != b.neg
    if a.kind == "inf":
        return R("nan") if b.kind == "inf" else R("inf", neg)
    if b.kind == "inf":
        return R("num", neg)
    if b.q == 0:
        return R("nan") if a.q == 0 else R("inf", neg)
    return round_to(R("num", neg, a.q / b.q), fmt)


def compare(a, b):
    """-1 / 0 / 1, or None (unordered)."""
    if a.is_nan() or b.is_nan():
        return None
    def key(r):
        if r.kind == "inf":
            return (1 if not r.neg else -1, Fraction(0))
        return (0, r.value())
    ka, kb = key(a), key(b)
    if ka[0] != kb[0]:
        return -1 if ka[0] < kb[0] else 1
    return (ka[1] > kb[1]) - (ka[1] < kb[1])


def binary(op, left, right):
    """A binary operator on floating values (and an int operand converted): the value, an int truth for the
    comparisons (as 0 / 1), or None."""
    fmt = common(left, right)
    a, b = exact(convert(left, fmt)), exact(convert(right, fmt))
    if op == "+":
        return make(add(a, b, fmt), fmt)
    if op == "-":
        return make(add(a, b, fmt, negate_b=True), fmt)
    if op == "*":
        return make(mul(a, b, fmt), fmt)
    if op == "/":
        return make(div(a, b, fmt), fmt)
    if op in ("<", ">", "<=", ">=", "==", "!="):
        c = compare(a, b)
        if c is None:
            return int(op == "!=")
        return int({"<": c < 0, ">": c > 0, "<=": c <= 0, ">=": c >= 0, "==": c == 0, "!=": c != 0}[op])
    return None


def negate(x):
    r = exact(x)
    return make(R(r.kind, not r.neg, r.q), fmt_of(x) or "double")


def truth(x):
    r = exact(x)
    return not (r.kind == "num" and r.q == 0)


def to_int(x, bits, signed):
    """APFloat::convertToInteger toward zero, saturated to the type's range (NaN: 0); an int."""
    r = exact(x)
    low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
    if r.is_nan():
        return 0
    if r.kind == "inf":
        return low if r.neg else high
    n = int(r.value())
    return max(low, min(high, n))


def fits(x, bits, signed):
    """The conversion to the integer type is exact enough to be valid (opInvalidOp not raised)."""
    r = exact(x)
    if r.kind != "num":
        return False
    low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
    return low <= int(r.value()) <= high


def classify(x):
    """("nan" | "snan" | "inf" | "normal" | "subnormal" | "zero", negative?) in the value's format."""
    r = exact(x)
    fmt = fmt_of(x) or "double"
    if r.kind != "num":
        return r.kind, r.neg
    if r.q == 0:
        return "zero", r.neg
    return ("subnormal" if r.q < Fraction(2) ** FORMATS[fmt][1] else "normal"), r.neg


# -- literals ---------------------------------------------------------------------------------------------------
_DEC = re.compile(r"(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?")
_HEX = re.compile(r"0[xX]([0-9a-fA-F]*)(?:\.([0-9a-fA-F]*))?[pP]([+-]?\d+)")


def literal(text, fmt):
    """The value of a floating literal (without its suffix) in the format ``fmt``, correctly rounded
    (APFloat::convertFromString), or None."""
    m = _HEX.fullmatch(text)
    if m:
        digits = (m[1] or "") + (m[2] or "")
        if not digits:
            return None
        if int(digits, 16) == 0:
            return value(R("num"), fmt)
        scale = int(m[3]) + 4 * len((m[1] or "").lstrip("0"))
        if scale > 20000:
            return value(R("inf"), fmt)
        if scale < -20000 - 4 * len(digits):
            return value(R("num"), fmt)
        q = Fraction(int(digits, 16)) / Fraction(16) ** len(m[2] or "") * Fraction(2) ** int(m[3])
        return value(R("num", False, q), fmt)
    m = _DEC.fullmatch(text)
    if not m or not (m[1] or m[2]):
        return None
    digits = (m[1] or "") + (m[2] or "")
    exponent = int(m[3] or 0) - len(m[2] or "")
    if int(digits) == 0:
        return value(R("num"), fmt)
    magnitude = len(digits.lstrip("0")) + exponent          # (about log10 of the value)
    if magnitude > 6000:
        return value(R("inf"), fmt)                           # (past every format: infinity)
    if magnitude < -6000:
        return value(R("num"), fmt)                           # (below every format's smallest: zero)
    q = Fraction(int(digits)) * (Fraction(10) ** exponent)
    return value(R("num", False, q), fmt)


def scalbn(r, n, fmt):
    if r.kind != "num" or r.q == 0:
        return r
    return round_to(R("num", r.neg, r.q * Fraction(2) ** n), fmt)


def ilogb(r):
    if r.is_nan():
        return -(1 << 31)
    if r.kind == "inf":
        return (1 << 31) - 1
    if r.q == 0:
        return -(1 << 31) + 1
    return _ilog2(r.q)


def maxnum(a, b):
    if a.is_nan():
        return b
    if b.is_nan():
        return a
    c = compare(a, b)
    if c == 0 and a.is_zero() and b.is_zero():
        return a if not a.neg else b
    return a if c >= 0 else b


def _abs(r):
    return R(r.kind, False, r.q)


def _copysign_one(r, of):
    """APFloat::copySign(APFloat(sem, r is inf ? 1 : 0), of)."""
    return R("num", of.neg, Fraction(1 if r.kind == "inf" else 0))


def complex_binary(op, left, right, left_real, right_real, fmt):
    """ComplexExprEvaluator::VisitBinaryOperator for floating complex values (C11 Annex G): (re, im) Rs."""
    a, b = left
    c, d = right
    if op == "+":
        re_ = add(a, c, fmt)
        im = d if left_real else (b if right_real else add(b, d, fmt))
        return re_, im
    if op == "-":
        re_ = add(a, c, fmt, negate_b=True)
        im = R(d.kind, not d.neg, d.q) if left_real else (b if right_real else add(b, d, fmt, negate_b=True))
        return re_, im
    if op == "*":
        if left_real:
            return mul(a, c, fmt), mul(a, d, fmt)
        if right_real:
            return mul(c, a, fmt), mul(c, b, fmt)
        ac, bd, ad, bc = mul(a, c, fmt), mul(b, d, fmt), mul(a, d, fmt), mul(b, c, fmt)
        re_, im = add(ac, bd, fmt, negate_b=True), add(ad, bc, fmt)
        if re_.is_nan() and im.is_nan():
            recalc = False
            if a.kind == "inf" or b.kind == "inf":
                a, b = _copysign_one(a, a), _copysign_one(b, b)
                if c.is_nan():
                    c = R("num", c.neg)
                if d.is_nan():
                    d = R("num", d.neg)
                recalc = True
            if c.kind == "inf" or d.kind == "inf":
                c, d = _copysign_one(c, c), _copysign_one(d, d)
                if a.is_nan():
                    a = R("num", a.neg)
                if b.is_nan():
                    b = R("num", b.neg)
                recalc = True
            if not recalc and any(x.kind == "inf" for x in (ac, bd, ad, bc)):
                a, b, c, d = [R("num", x.neg) if x.is_nan() else x for x in (a, b, c, d)]
                recalc = True
            if recalc:
                inf = R("inf")
                re_ = mul(inf, add(mul(a, c, fmt), mul(b, d, fmt), fmt, negate_b=True), fmt)
                im = mul(inf, add(mul(a, d, fmt), mul(b, c, fmt), fmt), fmt)
        return re_, im
    if op == "/":
        if right_real:
            return div(a, c, fmt), div(b, c, fmt)
        if left_real:
            b = R("num")
        logb = 0
        maxcd = maxnum(_abs(c), _abs(d))
        if maxcd.kind == "num":
            logb = ilogb(maxcd)
            c, d = scalbn(c, -logb, fmt), scalbn(d, -logb, fmt)
        denom = add(mul(c, c, fmt), mul(d, d, fmt), fmt)
        re_ = scalbn(div(add(mul(a, c, fmt), mul(b, d, fmt), fmt), denom, fmt), -logb, fmt)
        im = scalbn(div(add(mul(b, c, fmt), mul(a, d, fmt), fmt, negate_b=True), denom, fmt), -logb, fmt)
        if re_.is_nan() and im.is_nan():
            if denom.kind == "num" and denom.q == 0 and not denom.neg and (not a.is_nan() or not b.is_nan()):
                inf = R("inf", c.neg)
                re_, im = mul(inf, a, fmt), mul(inf, b, fmt)
            elif (a.kind == "inf" or b.kind == "inf") and c.kind == "num" and d.kind == "num":
                a, b = _copysign_one(a, a), _copysign_one(b, b)
                inf = R("inf")
                re_ = mul(inf, add(mul(a, c, fmt), mul(b, d, fmt), fmt), fmt)
                im = mul(inf, add(mul(b, c, fmt), mul(a, d, fmt), fmt, negate_b=True), fmt)
            elif maxcd.kind == "inf" and a.kind == "num" and b.kind == "num":
                c, d = _copysign_one(c, c), _copysign_one(d, d)
                zero = R("num")
                re_ = mul(zero, add(mul(a, c, fmt), mul(b, d, fmt), fmt), fmt)
                im = mul(zero, add(mul(b, c, fmt), mul(a, d, fmt), fmt, negate_b=True), fmt)
        return re_, im
    return None
