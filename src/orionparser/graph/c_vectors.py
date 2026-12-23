"""Expression checks of vector types (GNU ``vector_size``, ``ext_vector_type``, neon) in C — Clang 18's Sema rules
(audit9 Maker T; docs/specs/c-property-graph-spec.md §12.22.8).

The full types of vectors are ``("b", name)`` with the name Clang spells (``c_types.vector_name``); this mixin of
CGraphBuilder (after TypeChecks) reads them back and judges the expressions that use them:

* ``CheckVectorOperands`` — a binary operator with a vector operand (the sizes of two vectors alike, a scalar splat
  into an ext vector, ``tryGCCVectorConvertAndSplat`` into a GNU vector, the shifts, the comparisons, the logical
  operators), the compound assignments;
* the unary operators, the casts (``CheckVectorCast``), the conditions and the conditional operator, the conversions
  of an assignment, an initializer, an argument and a return, the subscripts, and the component access
  (``CheckExtVectorComponent``: ``.x .xy .rgba .s0 .hi .lo .even .odd``) of an ext vector.

Every error is at the place Clang reports it.  The messages are Clang's (a vector is spelled by its attribute: the
typedef name Clang adds in front of it is not kept).
"""
from __future__ import annotations

from fractions import Fraction

from .c_types import (B, _FLOATS, _INT_RANK, _SIGNED_OF, unqual, vector_name, vector_shape)

_FLOAT_DIGITS = {"_Float16": 11, "__fp16": 11, "__bf16": 8, "float": 24, "double": 53, "__float128": 113}
_FLOAT_RANGE = {"_Float16": (-24, Fraction(65504)), "__fp16": (-24, Fraction(65504)),
                "__bf16": (-133, (2 - Fraction(1, 2 ** 7)) * 2 ** 127),
                "float": (-149, (2 - Fraction(1, 2 ** 23)) * 2 ** 127),
                "double": (-1074, (2 - Fraction(1, 2 ** 52)) * 2 ** 1023),
                "__float128": (-16494, Fraction(2) ** 16384)}
_EXT_POINT = {"x": 0, "y": 1, "z": 2, "w": 3}
_EXT_COLOR = {"r": 0, "g": 1, "b": 2, "a": 3}


def _unqual(t):
    return unqual(t) if t is not None else None


class VectorChecks:
    """Mixin of CGraphBuilder: the expression checks of vector types."""

    vquiet = False

    def vrej(self, offset, message, level="error", flag=None):
        """type_reject, unless the type of an expression is being asked for (no report)."""
        if not self.vquiet:
            self.type_reject(offset, message, level, flag=flag)

    def vector_quiet(self, call, *args):
        """``call(*args)`` without a report."""
        saved, self.vquiet = self.vquiet, True
        try:
            return call(*args)
        finally:
            self.vquiet = saved

    # -- the types ---------------------------------------------------------------------------------------------
    def vinfo(self, t):
        """(kind, element name, count) of the vector type ``t`` — kind "gcc", "ext", "neon" or "neonpoly" — else
        None."""
        if t is None or t[0] != "b" or not t[1].startswith("__attribute__"):
            return None
        shape = vector_shape(t[1])
        if shape is None:
            return None
        name = t[1]
        kind = "gcc" if "__vector_size__" in name else "ext" if "(ext_vector_type(" in name else \
            "neon" if "(neon_vector_type(" in name else "neonpoly"
        return kind, shape[0], shape[1]

    def is_vector(self, t):
        return self.vinfo(t) is not None

    _SVE_ELEMENT = {"__SVInt8_t": "signed char", "__SVInt16_t": "short", "__SVInt32_t": "int",
                    "__SVInt64_t": "long", "__SVUint8_t": "unsigned char", "__SVUint16_t": "unsigned short",
                    "__SVUint32_t": "unsigned int", "__SVUint64_t": "unsigned long", "__SVFloat16_t": "__fp16",
                    "__SVFloat32_t": "float", "__SVFloat64_t": "double", "__SVBfloat16_t": "__bf16"}

    def sve_info(self, t):
        """("vec", element) / ("bool", ..) / ("count", None) / ("tuple", None) of an AArch64 SVE sizeless type
        (ACLE: svint32_t, svbool_t, svcount_t, svint32x2_t …), else None."""
        t = unqual(t) if t is not None else None
        if t is None or t[0] != "b" or not t[1].startswith(("__SV", "__clang_sv")):
            return None
        name = t[1]
        if name in self._SVE_ELEMENT:
            return "vec", self._SVE_ELEMENT[name]
        from orionparser.languages.c.clang_builtins import AARCH64_TYPES
        if name not in AARCH64_TYPES:
            return None
        return ("bool", "unsigned char") if name == "__SVBool_t" else ("count", None) if name == "__SVCount_t" \
            else ("tuple", None)

    def vecish(self, t):
        """``t`` is a vector type or an SVE sizeless type."""
        return t is not None and (self.vinfo(t) is not None or self.sve_info(t) is not None)

    def vk(self, t):
        """``t`` is a type the checks may judge: known_kind, a vector or an SVE type."""
        return t is not None and (self.known_kind(t) or self.vinfo(t) is not None or self.sve_info(t) is not None)

    def vector_element_type(self, t):
        """The element type of the vector (or SVE vector) ``t``, else None."""
        info = self.vinfo(unqual(t))
        if info is not None:
            return B(info[1])
        sve = self.sve_info(t)
        return B(sve[1]) if sve is not None and sve[0] == "vec" else None

    def vector_unary_ft(self, op, t):
        """The type of the unary `+ - ~ !` of the vector (or SVE) type ``t``, else None."""
        info = self.vinfo(unqual(t))
        if info is not None:
            if op == "!":
                return self.signed_vector_ft(unqual(t)) if info[0] == "ext" else None
            return None if op == "~" and not self.vec_int_element(info) else unqual(t)
        sve = self.sve_info(t)
        if sve is None or op == "!" or sve[0] in ("count", "tuple"):
            return None
        if op == "~" and sve[0] == "vec" and sve[1] not in _INT_RANK:
            return None
        return unqual(t)

    def vec_type(self, kind, element, count):
        return B(vector_name(element, count, kind))

    def elem_bytes(self, element):
        found = self.evaluator.scalar_layout(element)
        return found[0] if found else None

    def vec_bytes(self, info):
        """The raw size of the vector (the element size times the count: Clang's areLaxCompatibleVectorTypes does
        not round up a length that is not a power of two); None for a sizeless one."""
        if not info[2]:
            return None
        if info[1] == "_Bool":
            return (info[2] + 7) // 8       # (ExtVectorBoolType: a bit for each element)
        size = self.elem_bytes(info[1])
        return None if size is None else size * info[2]

    @staticmethod
    def vec_int_element(info):
        return info[1] in _INT_RANK

    def has_integer_rep(self, t):
        """Clang's hasIntegerRepresentation: an integer (enum, _Bool) type or a vector of integers."""
        info = self.vinfo(t)
        if info is not None:
            return self.vec_int_element(info)
        return self.is_integer(t)

    def type_bytes(self, t):
        t = unqual(t)
        info = self.vinfo(t)
        if info is not None:
            return self.vec_bytes(info)
        if t is not None and t[0] == "b" and (t[1] in _INT_RANK or t[1] in _FLOATS):
            return self.elem_bytes(t[1])
        if t is not None and t[0] == "e":
            return self.elem_bytes(self.underlying(t[1]) or "int")
        return None

    def scalar_name(self, t):
        """The builtin name of an integer / enum / floating scalar type, else None."""
        t = unqual(t)
        if t is None:
            return None
        if t[0] == "e":
            return self.underlying(t[1])
        if t[0] == "b" and (t[1] in _INT_RANK or t[1] in _FLOATS):
            return t[1]
        return None

    # -- the scalar -> GNU vector element splat (Clang's tryGCCVectorConvertAndSplat) ----------------------------
    def int_traits(self, name):
        """(rank, unsigned) of an integer type name (Clang's getIntegerRank)."""
        found = self.evaluator.int_type(name) if name != "_Bool" else (8, False)
        if found is None:
            return None
        bits, signed = found
        base = {"_Bool": 1, "char": 1, "signed char": 1, "unsigned char": 1, "short": 2, "unsigned short": 2,
                "int": 3, "unsigned int": 3, "long": 4, "unsigned long": 4, "long long": 5,
                "unsigned long long": 5, "__int128": 6, "unsigned __int128": 6}.get(name)
        if base is None:
            return None
        return base + (bits << 3), not signed

    def int_order(self, a, b, enum=False):
        """ASTContext::getIntegerTypeOrder(a, b): 1, 0, -1; None when a type is not known.  ``enum``: ``b`` is the
        underlying type of an enumeration (Clang's order puts it above its underlying type, as a signed one)."""
        if a == b and not enum:
            return 0
        ta, tb = self.int_traits(a), self.int_traits(b)
        if enum and tb is not None:
            tb = (tb[0] + 1, False)
        if ta is None or tb is None:
            return None
        (ra, ua), (rb, ub) = ta, tb
        if ua == ub:
            return 0 if ra == rb else 1 if ra > rb else -1
        if ua:
            return 1 if ra >= rb else -1
        return -1 if rb >= ra else 1

    def float_digits(self, name):
        if name == "long double":
            from orionparser.languages.c.targets import clang_target
            target = clang_target().lower()
            return 113 if target.startswith(("aarch64", "arm64")) else 53 if target.startswith(("arm", "thumb")) \
                else 64
        return _FLOAT_DIGITS.get(name)

    def round_to(self, value, name):
        """``value`` (a Fraction) rounded to the floating type ``name`` (None on overflow)."""
        import struct
        try:
            if name == "float":
                return Fraction(struct.unpack("f", struct.pack("f", float(value)))[0])
            if name in ("_Float16", "__fp16"):
                return Fraction(struct.unpack("e", struct.pack("e", float(value)))[0])
            if name == "double":
                return Fraction(float(value))
        except (OverflowError, struct.error):
            return None
        return value

    def const_value(self, e, depth=0):
        """(value as a Fraction, type name) of a constant arithmetic expression (a float one, or an integer one
        folded), else None."""
        found = self.float_literal(e, depth)
        if found is not None:
            return found
        typed = self.scalar_name(self.expr_ft(e))
        if typed is None or typed in _FLOATS:
            return None
        try:
            folded = self.evaluator.fold_int(e)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
            return None
        return None if folded is None else (Fraction(folded), typed)

    def float_literal(self, e, depth=0):
        """(exact value as a Fraction, type name) of a constant expression with a floating operand (literals, a
        sign, parentheses, casts to arithmetic types, + - * /), else None."""
        if not isinstance(e, dict) or depth > 12:
            return None
        kind = e.get("type")
        if kind == "UnaryExpression" and e.get("operator") in ("-", "+", "__extension__"):
            inner = self.float_literal(e["operand"], depth + 1)
            return inner if inner is None or e["operator"] != "-" else (-inner[0], inner[1])
        if kind == "CastExpression":
            target = self.scalar_name(self.type_name_ft(e["target"]))
            inner = self.const_value(e["operand"], depth + 1)
            if target is None or inner is None:
                return None
            if target in _FLOATS:
                value = self.round_to(inner[0], target)
                return None if value is None else (value, target)
            return None
        if kind == "BinaryExpression" and e.get("operator") in ("+", "-", "*", "/"):
            sides = []
            for side in (e["left"], e["right"]):
                found = self.const_value(side, depth + 1)
                if found is None:
                    return None
                sides.append(found)
            (a, an), (b, bn) = sides
            if an not in _FLOATS and bn not in _FLOATS:
                return None
            name = an if _FLOATS.get(an, -2) >= _FLOATS.get(bn, -2) else bn
            try:
                value = {"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else None}[e["operator"]]
            except ZeroDivisionError:
                return None
            if value is None:
                return None
            value = self.round_to(value, name)
            return None if value is None else (value, name)
        if kind != "NumericLiteral":
            return None
        raw = e["raw"].lower().replace("'", "")
        if self.evaluator.integer_literal(e["raw"]) is not None:
            return None
        text, name = raw, "double"
        if raw.endswith("f") and not raw.startswith("0x"):
            text, name = raw[:-1], "float"
        elif raw.endswith("l"):
            text, name = raw[:-1], "long double"
        elif raw.endswith("f16"):
            text, name = raw[:-3], "_Float16"
        try:
            value = Fraction(float.fromhex(text)) if text.startswith("0x") else Fraction(text)
        except (ValueError, ZeroDivisionError):
            return None
        value = self.round_to(value, name)
        return None if value is None else (value, name)

    def exact_in(self, value, element):
        """``value`` (a Fraction) is exactly representable in the floating type ``element``."""
        digits = self.float_digits(element)
        if digits is None:
            return False
        if value == 0:
            return True
        low, high = _FLOAT_RANGE.get(element, (-16445, Fraction(2) ** 16384))
        if abs(value) > high and element != "long double":
            return False
        num, den = value.numerator, value.denominator
        if den & (den - 1):
            return False
        shift = den.bit_length() - 1
        while num % 2 == 0:
            num //= 2
            shift -= 1
        if abs(num).bit_length() > digits:
            return False
        return -shift >= low

    def scalar_constant(self, e):
        """("int", value) / ("float", value, type name) of a scalar operand Clang folds, else None."""
        if not isinstance(e, dict):
            return None
        literal = self.float_literal(e)
        if literal is not None:
            return ("float", literal[0], literal[1])
        typed = self.scalar_name(self.expr_ft(e))
        if typed is None or typed in _FLOATS:
            return None
        try:
            found = self.evaluator.fold_int(e)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
            found = None
        return None if found is None else ("int", found)

    def gcc_splat_ok(self, scalar, scalar_e, info):
        """Clang's tryGCCVectorConvertAndSplat (with the lax bitcast of an operand as large as the vector): True /
        False; None when a type is not known well enough."""
        element = info[1]
        s = self.scalar_name(scalar)
        if s is None:
            return None
        vector_size = self.vec_bytes(info)
        scalar_size = self.elem_bytes(s) if s != "_Bool" else 1
        if vector_size is not None and scalar_size == vector_size:
            return True                                  # (areLaxCompatibleVectorTypes: one element, the same size)
        e_int, s_int = element in _INT_RANK, s in _INT_RANK
        const = self.scalar_constant(scalar_e)
        if e_int and s_int:
            if const is not None and const[0] == "int":
                bits = self.int_bits(element) or 32
                value = const[1]
                if value >= 0:
                    return value.bit_length() <= bits
                return (-value - 1).bit_length() + 1 <= bits
            if s == "_Bool":
                return True
            order = self.int_order(element, s, enum=unqual(scalar)[0] == "e")
            return None if order is None else order >= 0
        if not e_int and not s_int:                       # float element, float scalar
            if const is not None and const[0] == "float":
                return self.exact_in(const[1], element)
            return _FLOATS.get(element, 0) >= _FLOATS.get(s, 0)
        if not e_int and s_int:                           # float element, integer scalar
            if const is not None and const[0] == "int":
                return self.exact_in(Fraction(const[1]), element)
            if s == "_Bool":
                return True
            digits = self.float_digits(element)
            width = self.int_bits(s)
            return None if digits is None or width is None else width <= digits
        return self.elem_bytes(element) == scalar_size   # integer element, floating scalar

    # -- CheckVectorOperands -------------------------------------------------------------------------------------
    def vec_operands(self, left, right, left_e, right_e, at, compound=False, report=True):
        """Clang's Sema::CheckVectorOperands for the operand types ``left`` and ``right`` (at least one a vector):
        the type both become, or None after reporting an error (``False``: not known).  The error is at ``at``."""
        l, r = unqual(left), unqual(right)
        vl, vr = self.vinfo(l), self.vinfo(r)
        shown = f"({self.show(left)} and {self.show(right)})"
        if vl is not None and vr is not None:
            if l == r:
                return l
            compat = (vl[1], vl[2]) == (vr[1], vr[2]) and vl[0] != vr[0]
            if compat:
                if vl[0] == "ext" or compound:
                    return l
                return r if vr[0] == "ext" else l
            bl, br = self.vec_bytes(vl), self.vec_bytes(vr)
            if bl is None or br is None:
                return False
            if bl == br:
                return l
            if report:
                if vl[0] != "ext" or vr[0] != "ext":
                    self.vrej(at, f"cannot convert between vector type {self.show(left)} and vector type "
                                         f"{self.show(right)} as implicit conversion would cause truncation")
                else:
                    self.vrej(at, f"cannot convert between vector values of different size {shown}")
            return None
        vector, scalar, scalar_e = (l, r, right_e) if vl is not None else (r, l, left_e)
        info = vl or vr
        if vl is None and compound:
            return r                                     # (a scalar left operand of `op=`: the result is assigned)
        s = self.scalar_name(scalar)
        if s is None:
            if scalar is not None and (self.is_pointer(scalar) or self.is_record(scalar) or self.is_complex(scalar)
                                       or self.void_t(scalar)):
                if report:
                    self.vrej(at, f"cannot convert between vector and non-scalar values {shown}")
                return None
            return False
        ok = None
        if info[0] == "ext":
            if info[1] in _INT_RANK and s in _FLOATS:
                ok = False
            else:
                ok = True
        else:
            ok = self.gcc_splat_ok(scalar, scalar_e, info)
        if ok is None:
            return False
        if ok:
            return vector
        if report:
            if info[0] != "ext":
                self.vrej(at, f"cannot convert between scalar type {self.show(scalar)} and vector type "
                                     f"{self.show(vector)} as implicit conversion would cause truncation")
            else:
                self.vrej(at, f"cannot convert between vector values of different size {shown}")
        return None

    def vector_binary(self, op, left, right, left_e, right_e, at, compound=False):
        """The binary operator ``op`` with a vector operand: reports Clang's error.  Returns the result type (None
        for an error or when not known) and whether the operator was a vector case at all."""
        vl, vr = self.vinfo(unqual(left)), self.vinfo(unqual(right))
        if self.sve_info(left) is not None or self.sve_info(right) is not None:
            return self.sve_binary(op, left, right, left_e, right_e, at, compound), True
        if vl is None and vr is None:
            return None, False
        if left is None or right is None:
            return None, True
        bad = f"invalid operands to binary expression ({self.show(left)} and {self.show(right)})"
        if op in ("+", "-", "*", "/", "%", "<<", ">>", "&&", "||") and self.bool_vectors(vl, vr):
            self.vrej(at, bad)
            return None, True
        if op == "%" or op in ("&", "|", "^"):
            if not (self.has_integer_rep(left) and self.has_integer_rep(right)):
                if self.vk(left) and self.vk(right) and self.void_t(left) is False:
                    self.vrej(at, bad)
                return None, True
            return self.vec_operands(left, right, left_e, right_e, at, compound) or None, True
        if op in ("<<", ">>"):
            return self.vector_shift(left, right, at, compound), True
        if op in ("*", "/", "+", "-"):
            return self.vec_operands(left, right, left_e, right_e, at, compound) or None, True
        if op in ("<", ">", "<=", ">=", "==", "!="):
            common = self.vec_operands(left, right, left_e, right_e, at, compound)
            if not common:
                return None, True
            return self.signed_vector_ft(unqual(common)), True
        if op in ("&&", "||"):
            common = self.vec_operands(left, right, left_e, right_e, at, compound)
            if not common:
                return None, True
            info = self.vinfo(unqual(common))
            if info is None:
                return None, True
            if info[0] != "ext":
                lone = self.vinfo(unqual(left)) is None or self.vinfo(unqual(right)) is None
                if lone:
                    self.vrej(at, "logical expression with vector type and non-vector type is only "
                                         "supported in C++")
                else:
                    self.vrej(at, f"logical expression with vector types {self.show(left)} and "
                                         f"{self.show(right)} is only supported in C++")
                return None, True
            return self.signed_vector_ft(unqual(common)), True
        return None, True

    @staticmethod
    def bool_vectors(vl, vr):
        """The operands are vectors of `_Bool` (one of them, the other a scalar): only comparisons, `&` `|` `^`, `~`
        and `!` take them (CheckVectorOperands: AllowBoolOperation)."""
        return any(v is not None for v in (vl, vr)) and all(v is None or v[1] == "_Bool" for v in (vl, vr))

    def vector_shift(self, left, right, at, compound):
        """Clang's checkVectorShift."""
        l, r = unqual(left), unqual(right)
        vl, vr = self.vinfo(l), self.vinfo(r)
        for side, info in ((l, vl), (r, vr)):
            element = B(info[1]) if info is not None else side
            if not self.is_integer(element):
                if self.vk(side):
                    self.vrej(at, f"used type {self.show(side)} where integer is required")
                return None
        if vl is None:
            return r if not compound else r
        if vr is not None:
            if vl[2] != vr[2]:
                self.vrej(at, f"vector operands do not have the same number of elements "
                                     f"({self.show(left)} and {self.show(right)})")
                return None
            sl, sr = self.elem_bytes(vl[1]), self.elem_bytes(vr[1])
            if sl is not None and sr is not None and sl != sr:
                self.vrej(at, f"vector operands do not have the same elements sizes ({self.show(left)} and "
                                     f"{self.show(right)})", "default")
                return None
        return l

    # -- unary operators -----------------------------------------------------------------------------------------
    def vector_unary(self, op, t, at):
        """A unary operator on the vector type ``t``; True when ``t`` is a vector (the operator was judged)."""
        info = self.vinfo(unqual(t))
        sve = self.sve_info(t)
        if info is None and sve is None:
            return False
        bad = f"invalid argument type {self.show(t)} to unary expression"
        if sve is not None:
            if op in ("+", "-") and sve[0] in ("count", "tuple"):
                self.vrej(at, bad)
            elif op == "~" and (sve[0] in ("count", "tuple") or (sve[0] == "vec" and sve[1] not in _INT_RANK)):
                self.vrej(at, bad)
            elif op == "!":
                self.vrej(at, bad)
            elif op in ("++", "--"):
                self.vrej(at, f"cannot {'increment' if op == '++' else 'decrement'} value of type {self.show(t)}")
            elif op == "*":
                self.vrej(at, f"indirection requires pointer operand ({self.show(t)} invalid)")
            return True
        if op == "~" and not self.vec_int_element(info):
            self.vrej(at, bad)
        elif op == "!" and info[0] != "ext":
            self.vrej(at, bad)
        elif op in ("++", "--"):
            self.vrej(at, f"cannot {'increment' if op == '++' else 'decrement'} value of type {self.show(t)}")
        elif op == "*":
            self.vrej(at, f"indirection requires pointer operand ({self.show(t)} invalid)")
        return True

    # -- casts (Clang's CheckVectorCast / CheckExtVectorCast) ----------------------------------------------------
    def vector_cast(self, e, target, source):
        """The cast of ``source`` to ``target`` with a vector on one side; True when judged."""
        vt, vs = self.vinfo(unqual(target)), self.vinfo(unqual(source))
        if self.sve_info(target) is not None or self.sve_info(source) is not None:
            return self.sve_cast(e, target, source)
        if vt is None and vs is None:
            return False
        if self.void_t(target) or self.void_t(source):
            return True
        at = self.start_of(e)
        if self.is_record(target):
            return False                                  # (the scalar / record cast checks)
        if self.is_record(source):
            if self.is_record(source):
                self.vrej(self.written_start(e["operand"]), f"operand of type {self.show(source)} where "
                                                                    f"arithmetic or pointer type is required")
            return True

        def describe(vec, other):
            if self.vinfo(other) is not None:
                return f"invalid conversion between vector type {self.show(vec)} and {self.show(other)}"
            name = self.scalar_name(other)
            if name is not None and name in _INT_RANK:
                return f"invalid conversion between vector type {self.show(vec)} and integer type " \
                       f"{self.show(other)} of different size"
            return f"invalid conversion between vector type {self.show(vec)} and scalar type {self.show(other)}"

        if vt is not None and vs is not None:
            a, b = self.vec_bytes(vt), self.vec_bytes(vs)
            if a is not None and b is not None and a != b:
                self.vrej(at, describe(target, source))
            return True
        if vt is not None:                               # a vector from a scalar
            name = self.scalar_name(source)
            if vt[0] == "ext":
                if name is not None or self.is_complex(source):
                    return True
                if self.vk(source):
                    self.vrej(at, describe(target, source))
                return True
            if name is not None and name in _INT_RANK and self.vec_bytes(vt) == self.type_bytes(source):
                return True
            if self.vk(source) or name is not None or self.is_complex(source):
                self.vrej(at, describe(target, source))
            return True
        # a scalar from a vector
        name = self.scalar_name(target)
        if vs[0] != "ext" and name is not None and name in _INT_RANK and self.vec_bytes(vs) == self.type_bytes(target):
            return True
        if self.vk(target) or self.is_complex(target):
            self.vrej(at, describe(source, target))
        return True

    # -- conversions as by assignment ----------------------------------------------------------------------------
    def vector_conversion(self, dst, src, value, offset, action, warn=True):
        """Clang's CheckAssignmentConstraints with a vector on one side (``dst`` and ``src`` the unqualified value
        types); True when judged (an error reported or the conversion fine)."""
        vd, vs = self.vinfo(dst), self.vinfo(src)
        if vd is None and vs is None and self.sve_info(dst) is None and self.sve_info(src) is None:
            return False
        incompatible = self._ACTIONS[action][1].format(d=self.show(dst), s=self.show(src))
        if vd is None and vs is None:
            if dst != src and not self.void_t(dst) and not self.void_t(src):
                self.vrej(offset, incompatible)
            return True
        if vd is not None and vs is not None:
            if dst == src:
                return True
            if (vd[1], vd[2]) == (vs[1], vs[2]):
                return True
            if vd[0] == "ext" and vs[0] == "ext":
                self.vrej(offset, incompatible)
                return True
            a, b = self.vec_bytes(vd), self.vec_bytes(vs)
            if a is not None and b is not None and a != b:
                self.vrej(offset, incompatible)
            elif a is not None and a == b and warn and self.diag_pragmas:
                # (Sema::IncompatibleVectors: a lax conversion between vectors of the same size —
                # -Wvector-conversion, off by default; DiagnoseAssignmentResult only: an element of a brace list
                # is not diagnosed; audit9 X VW)
                self.vrej(offset, "incompatible vector types " + self._ACTIONS[action][0].format(
                    d=self.show(dst), s=self.show(src)), "warning", flag="vector-conversion")
            return True
        if vd is not None:
            name = self.scalar_name(src)
            if vd[0] == "ext" and (name is not None or self.is_complex(src)):
                return True
            if self.void_t(src):
                return True
            self.vrej(offset, incompatible)
            return True
        if self.void_t(dst):
            return True
        self.vrej(offset, incompatible)
        return True

    # -- subscripts and component access -------------------------------------------------------------------------
    def vector_element_ft(self, info):
        return B(info[1])

    def swizzle(self, info, name):
        """Clang's CheckExtVectorComponent for the component ``name`` of an ext vector ``info``: (error, type,
        repeated) — an error is "name:<c>" (illegal vector component name) or "exceeds"."""
        count = info[2]
        element = info[1]
        if element == "_Bool":
            return f"name:'{name}'", None, False        # (Clang quotes the whole name once more)
        if name in ("lo", "hi", "even", "odd"):
            size = (count + 1) // 2
            return None, (B(element) if size == 1 else self.vec_type("ext", element, size)), False
        hexa = name[:1] in ("s", "S") and len(name) > 1
        seen, repeated = set(), False
        group = None
        position = 1 if hexa else 0
        if not hexa and name[:1] in _EXT_POINT:
            group = _EXT_POINT
        elif not hexa and name[:1] in _EXT_COLOR:
            group = _EXT_COLOR
        if group is not None:
            while position < len(name) and name[position] in group:
                idx = group[name[position]]
                repeated |= idx in seen
                seen.add(idx)
                position += 1
        else:
            while position < len(name) and name[position].lower() in "0123456789abcdef":
                idx = int(name[position], 16)
                repeated |= idx in seen
                seen.add(idx)
                position += 1
        if position < len(name):
            return f"name:{name[position]}", None, False
        for ch in (name[1:] if hexa else name):
            idx = int(ch, 16) if hexa else group[ch]
            if idx >= count:
                return "exceeds", None, False
        size = len(name) - (1 if hexa else 0)
        if size == 1:
            return None, B(element), False
        return None, self.vec_type("ext", element, size), repeated

    def swizzle_of(self, e):
        """(info, error, type, repeated) of a member expression on an ext vector (through ``->`` of a pointer too),
        else None."""
        if e.get("type") != "MemberExpression":
            return None
        if e["operator"] == "->":
            base = self.value_ft(e["base"])
            base = base[1] if self.is_pointer(base) else None
        else:
            base = self.expr_ft(e["base"])
        info = self.vinfo(unqual(base)) if base is not None else None
        if info is None or info[0] != "ext":
            return None
        error, typed, repeated = self.swizzle(info, e["member"])
        return info, error, typed, repeated

    def vector_lvalue(self, e):
        """The vector expression ``e`` is an lvalue: an object, a compound literal, an element, a member, `*p`; also
        through `__extension__`, the selected `_Generic` association and the chosen arm of `__builtin_choose_expr`."""
        for _ in range(200):
            inner = self.selected_operand(e)
            if inner is None:
                break
            e = inner
        kind = e.get("type") if isinstance(e, dict) else None
        if kind == "MemberExpression":
            return e["operator"] == "->" or self.vector_lvalue(e["base"])
        return kind in ("Identifier", "CompoundLiteral", "SubscriptExpression") or (
            kind == "UnaryExpression" and e.get("operator") == "*")

    def selected_operand(self, e):
        """The expression ``e`` stands for as an lvalue or rvalue alike: what `__extension__` extends, the selected
        `_Generic` association, the chosen arm of `__builtin_choose_expr`; None for any other expression."""
        if not isinstance(e, dict):
            return None
        kind = e.get("type")
        if kind == "UnaryExpression" and e.get("operator") == "__extension__":
            return e["operand"]
        if kind == "GenericSelection":
            selected = self.generic_selected(e)
            return None if selected is None else e["associations"][selected]["expression"]
        if kind == "CallExpression" and isinstance(e.get("callee"), dict) and len(e.get("arguments") or ()) == 3 \
                and e["callee"].get("name") == "__builtin_choose_expr" \
                and self.lookup("__builtin_choose_expr") is None:
            chosen = self.constant(e["arguments"][0])
            return e["arguments"][1 if chosen else 2] if isinstance(chosen, int) else None
        return None

    def swizzle_indices(self, e):
        """The elements a (valid) component access of an ext vector names (getEncodedElementAccess), or None."""
        found = self.swizzle_of(e)
        if found is None or found[1] is not None:
            return None
        name, count = e["member"], found[0][2]
        size = (count + 1) // 2
        if name in ("lo", "hi", "even", "odd"):
            return list({"lo": range(size), "hi": range(size, 2 * size), "even": range(0, 2 * size, 2),
                         "odd": range(1, 2 * size, 2)}[name])
        if name[:1] in ("s", "S") and len(name) > 1:
            return [int(c, 16) for c in name[1:]]
        group = _EXT_POINT if name[0] in _EXT_POINT else _EXT_COLOR
        return [group[c] for c in name]

    def vector_member(self, e, base, at):
        """`.` / `->` whose (pointee) base is a vector; True when judged."""
        info = self.vinfo(unqual(base))
        if info is None:
            if self.sve_info(base) is not None:
                self.vrej(at, f"member reference base type {self.show(base)} is not a structure or union")
                return True
            return False
        if info[0] != "ext":
            self.vrej(at, f"member reference base type {self.show(base)} is not a structure or union")
            return True
        error, _, _ = self.swizzle(info, e["member"])
        if error is not None and info[1] == "_Bool" and at is not None:
            at += len(e["operator"])        # (at the name, not at the operator)
            while self.source[at:at + 1].isspace():
                at += 1
        if error is not None:
            if error == "exceeds":
                self.vrej(at, f"vector component access exceeds type {self.show(base)}")
            else:
                self.vrej(at, f"illegal vector component name '{error[5:]}'")
        return True

    def vector_element(self, e):
        """``e`` is an element of a vector: a subscript of one, or a component of an ext vector (not a repeated
        one, which is an rvalue)."""
        if e.get("type") == "SubscriptExpression":
            return self.vinfo(unqual(self.value_ft(e["base"]))) is not None
        swizzled = self.swizzle_of(e)
        return swizzled is not None and swizzled[1] is None and not swizzled[3]

    def vector_duplicates(self, e):
        """``e`` is a component list of an ext vector that names an element twice (not assignable)."""
        while isinstance(e, dict) and e.get("type") == "UnaryExpression" and e.get("operator") == "__extension__":
            e = e["operand"]
        swizzled = self.swizzle_of(e) if isinstance(e, dict) else None
        return swizzled is not None and swizzled[1] is None and swizzled[3]

    def vector_subscript(self, base, index, at):
        """`base[index]` with a vector ``base``; True when judged."""
        sve = self.sve_info(base)
        if sve is not None:
            if sve[0] == "bool":
                self.vrej(at, "subscript of svbool_t is not allowed")
                return True
            if sve[0] != "vec":
                return False
        elif self.vinfo(unqual(base)) is None:
            return False
        if not self.is_integer(index):
            self.vrej(at, "array subscript is not an integer")
        return True

    # -- the conditional operator --------------------------------------------------------------------------------
    def vector_conditional(self, e, test, a, b, at):
        """The operands of `?:` with a vector among test / arms: True when judged (an error reported)."""
        vt = self.vinfo(unqual(test))
        va, vb = self.vinfo(unqual(a)), self.vinfo(unqual(b))
        if self.sve_info(test) is not None:
            self.vrej(at, f"used type {self.show(test)} where arithmetic or pointer type is required")
            return True
        if (self.sve_info(a) is not None or self.sve_info(b) is not None) and a is not None and b is not None \
                and vt is None:
            if unqual(a) != unqual(b) and not (self.void_t(a) and self.void_t(b)):
                self.vrej(at, f"incompatible operand types ({self.show(a)} and {self.show(b)})")
            return True
        if vt is None and va is None and vb is None:
            return False
        if vt is not None:
            if vt[0] != "ext":
                self.vrej(at, f"used type {self.show(test)} where arithmetic or pointer type is required")
                return True
            if vt[1] not in _INT_RANK:
                self.vrej(at, f"used type {self.show(test)} where floating point type is not allowed")
                return True
        if va is None and vb is None or a is None or b is None:
            return True
        if vt is None and self.bool_vectors(va, vb):
            self.vrej(at, f"invalid operands to binary expression ({self.show(a)} and {self.show(b)})")
            return True
        common = self.vec_operands(a, b, e.get("consequent"), e["alternate"], at)
        if not common:
            return True
        info = self.vinfo(unqual(common))
        if vt is not None and info is not None and vt[2] != info[2]:
            self.vrej(at, f"vector condition type {self.show(test)} and result type {self.show(common)} do "
                                 f"not have the same number of elements")
        return True

    def vector_conditional_ft(self, test, a, b, e):
        """The type of a `?:` with a vector operand, else None."""
        va, vb = self.vinfo(unqual(a)), self.vinfo(unqual(b))
        if self.sve_info(a) is not None or self.sve_info(b) is not None:
            return unqual(a) if a is not None and unqual(a) == unqual(b) else None
        if va is None and vb is None:
            return None
        if a is None or b is None:
            return None
        return self.vec_operands(a, b, e.get("consequent"), e["alternate"], None, report=False) or None

    # -- __builtin_elementwise_* and __builtin_reduce_* (Clang's SemaChecking: BuiltinElementwiseMath & co.) ----
    _ELEMENTWISE_1 = {"abs": "signed", "bitreverse": "int", "ceil": "float", "cos": "float", "exp": "float",
                      "exp2": "float", "floor": "float", "log": "float", "log2": "float", "log10": "float",
                      "round": "float", "rint": "float", "nearbyint": "float", "roundeven": "float",
                      "sin": "float", "sqrt": "float", "trunc": "float", "canonicalize": "float"}
    _ELEMENTWISE_2 = {"max": "any", "min": "any", "add_sat": "int", "sub_sat": "int", "pow": "float",
                      "copysign": "float"}
    _REDUCE = {"max": "any", "min": "any", "add": "int", "mul": "int", "and": "int", "or": "int", "xor": "int"}

    def check_vector_builtin(self, e, name):
        """The arguments of a vector builtin; True when the call was judged (an error reported or fine)."""
        short = name[len("__builtin_reduce_"):] if name.startswith("__builtin_reduce_") else \
            name[len("__builtin_elementwise_"):]
        elementwise = name.startswith("__builtin_elementwise_")
        arity = 1 if (not elementwise or short in self._ELEMENTWISE_1) else 2 if short in self._ELEMENTWISE_2 else None
        if arity is None or (elementwise and short in ("fma",)) or short not in (
                self._ELEMENTWISE_1 if elementwise and arity == 1 else self._ELEMENTWISE_2 if elementwise
                else self._REDUCE):
            return False
        arguments = e["arguments"]
        open_at = self.op_after(e["callee"], "(")
        if not self.check_argument_count(e, arguments, arity, False, open_at):
            return True
        types = [self.promoted_value_ft(a) for a in arguments]
        if any(t is None for t in types):
            return True
        for t in types:
            if not self.vk(t) and not self.is_complex(t) and t[0] not in ("s", "p") and not self.void_t(t):
                return True
        at = self.argument_start(arguments[0], open_at)
        shown = lambda t: self.show(t)
        if not elementwise:
            info = self.vinfo(types[0])
            if short in ("max", "min"):
                if info is None:
                    self.type_reject(at, f"1st argument must be a vector type (was {shown(types[0])})")
                elif not (info[1] in _INT_RANK or info[1] in _FLOATS):
                    self.type_reject(at, f"1st argument must be a vector of integers or floating point types "
                                         f"(was {shown(types[0])})")
            elif info is None or info[1] not in _INT_RANK:
                self.type_reject(at, f"1st argument must be a vector of integers (was {shown(types[0])})")
            return True
        kind = self._ELEMENTWISE_1[short] if arity == 1 else self._ELEMENTWISE_2[short]
        result = types[0]
        if arity == 2 and short == "copysign":
            a, b = types
            for index, typed in enumerate((a, b)):
                info = self.vinfo(typed)
                element = B(info[1]) if info is not None else unqual(typed)
                if not self.is_real_floating(element):
                    self.type_reject(self.argument_start(arguments[index], open_at),
                                     f"{'1st' if index == 0 else '2nd'} argument must be a floating point type "
                                     f"(was {shown(typed)})")
                    return True
            if unqual(a) != unqual(b):
                self.type_reject(self.argument_start(arguments[1], open_at),
                                 f"arguments are of different types ({shown(a)} vs {shown(b)})")
            return True
        if arity == 2:
            a, b = types
            if self.vinfo(a) is not None or self.vinfo(b) is not None:
                if unqual(a) != unqual(b):
                    self.type_reject(at, f"arguments are of different types ({shown(a)} vs {shown(b)})")
                    return True
            elif short == "copysign":
                pass
            else:
                if not (self.is_arithmetic(a) and self.is_arithmetic(b)):
                    self.type_reject(at, f"arguments are of different types ({shown(a)} vs {shown(b)})")
                    return True
                result = self.arithmetic_result(a, b)
                if result is None:
                    return True
        info = self.vinfo(result)
        element = B(info[1]) if info is not None else unqual(result)
        ok = self.is_integer(element) or self.is_real_floating(element)
        if kind == "float":
            ok = self.is_real_floating(element)
            what = "a floating point type" if info is None else "a floating point type"
        elif kind == "int":
            ok = self.is_integer(element)
            what = "a vector of integers" if info is not None else "an integer type"
        else:
            what = "a vector, integer or floating point type"
        if ok and kind == "signed" and self.is_integer(element) and self.integer_name(element) in _SIGNED_OF:
            ok = False
            what = "a signed integer or floating point type"
        if not ok:
            if kind == "int" and info is None:
                what = "a vector of integers"
            self.type_reject(at, f"1st argument must be {what} (was {shown(result)})")
        return True

    def promoted_value_ft(self, e):
        """The value type after the usual unary conversions (a bit-field aside), None when not known."""
        t = self.value_ft(e)
        if t is None or self.vinfo(t) is not None:
            return t
        if self.is_integer(t):
            return self.promote(t)
        if self.is_floating(t):
            return self.unary_conversion(t)
        return t

    # -- AArch64 SVE sizeless types (ACLE): the operators Clang allows on them without +sve ---------------------
    def sve_binary(self, op, left, right, left_e, right_e, at, compound):
        """A binary operator with an SVE operand (Clang's CheckSizelessVectorOperands and its callers); returns the
        result type or None."""
        l, r = unqual(left), unqual(right)
        sl, sr = self.sve_info(l), self.sve_info(r)
        if l is None or r is None:
            return None
        bad = f"invalid operands to binary expression ({self.show(left)} and {self.show(right)})"
        if op in ("&&", "||"):
            self.vrej(at, bad)
            return None
        if (sl is not None and self.vinfo(r) is not None) or (sr is not None and self.vinfo(l) is not None):
            self.vrej(at, f"cannot combine GNU and SVE vectors in expression, result is ambiguous "
                          f"({self.show(left)} and {self.show(right)})")
            return None
        kinds = [x[0] for x in (sl, sr) if x is not None]
        if "count" in kinds or "tuple" in kinds:
            self.vrej(at, bad)
            return None
        shift = op in ("<<", ">>")
        if "bool" in kinds and (shift or op in ("+", "-", "*", "/", "%")):
            self.vrej(at, bad)
            return None
        integer_only = shift or op in ("%", "&", "|", "^")
        for side, info in ((l, sl), (r, sr)):
            if integer_only and (info is not None and info[1] not in _INT_RANK):
                self.vrej(at, f"used type {self.show(side)} where integer is required" if shift else bad)
                return None
            if integer_only and info is None and self.vk(side) and not self.is_integer(side):
                if shift:
                    self.vrej(at, f"used type {self.show(side)} where integer is required")
                else:
                    self.vrej(at, bad if self.scalar_name(side) is not None else
                              f"cannot convert between vector and non-scalar values "
                              f"({self.show(left)} and {self.show(right)})")
                return None
        vector, scalar, scalar_e = (l, r, right_e) if sl is not None else (r, l, left_e)
        info = sl or sr
        if sl is not None and sr is not None:
            if l != r and not shift:
                self.vrej(at, f"cannot convert between vector type {self.show(right)} and vector type "
                              f"{self.show(left)} as implicit conversion would cause truncation")
                return None
            return l
        if shift:
            return vector
        name = self.scalar_name(scalar)
        if name is None:
            if self.is_pointer(scalar) or self.is_record(scalar) or self.is_complex(scalar) or self.void_t(scalar):
                self.vrej(at, f"cannot convert between vector and non-scalar values "
                              f"({self.show(left)} and {self.show(right)})")
                return None
            return None
        if sl is None and compound:
            return vector
        ok = self.gcc_splat_ok(scalar, scalar_e, ("sve", info[1], 0))
        if ok is None:
            return None
        if not ok:
            self.vrej(at, f"cannot convert between scalar type {self.show(scalar)} and vector type "
                          f"{self.show(vector)} as implicit conversion would cause truncation")
            return None
        return vector

    def sve_cast(self, e, target, source):
        """The cast of / to an SVE type; True (judged)."""
        if self.void_t(target):
            return True
        if self.sve_info(target) is not None:
            if unqual(target) != unqual(source):
                self.vrej(self.start_of(e), f"used type {self.show(target)} where arithmetic or pointer type is "
                                            f"required")
            return True
        if self.is_record(target):
            return False
        self.vrej(self.written_start(e["operand"]), f"operand of type {self.show(source)} where arithmetic or "
                                                    f"pointer type is required")
        return True
