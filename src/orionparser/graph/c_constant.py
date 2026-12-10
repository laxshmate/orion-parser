"""Integer constant expressions of C17 6.6, evaluated as the target does (spec §12.14).

Values carry their type (width in bits, signed?) and follow the usual arithmetic conversions, so ``-1U``,
``1 << 31``, ``(unsigned char)300`` or ``sizeof(int) / 2`` come out as the compiler computes them.  ``sizeof``,
``_Alignof`` / ``__alignof__`` and ``__builtin_offsetof`` use the target's type layout (``TypeLayout``: sizes and
alignments of the scalar types, from the target profile; structures laid out by the System V rules, bit-fields
included).  Like Clang (GNU folding), a cast of a floating constant and arithmetic on it are folded.

Anything else — a variable, a call, a pointer value, an unknown type — is "not a constant" (None).
"""
from __future__ import annotations

import re

PTR, ARR, FUN = "ptr", "array", "func"
_STRUCTS = ("struct", "union")

# x86_64-linux-gnu (System V AMD64 ABI): (size, alignment) in bytes
DEFAULT_LAYOUT = {
    "char": (1, 1), "short": (2, 2), "int": (4, 4), "long": (8, 8), "long long": (8, 8),
    "pointer": (8, 8), "float": (4, 4), "double": (8, 8), "long double": (16, 16), "_Bool": (1, 1),
    "__int128": (16, 16), "_Float128": (16, 16), "__builtin_va_list": (24, 8), "void": (1, 1), "function": (1, 1),
    "enum": (4, 4), "wchar_t": (4, 4),
}


class Int:
    """An integer value with its type."""
    __slots__ = ("value", "bits", "signed")

    def __init__(self, value, bits=32, signed=True):
        self.bits, self.signed = bits, signed
        self.value = _wrap(value, bits, signed)


def _wrap(value, bits, signed):
    value &= (1 << bits) - 1
    if signed and value >> (bits - 1):
        value -= 1 << bits
    return value


def _promote(x):
    return Int(x.value, 32, True) if x.bits < 32 else x


def _common(a, b):
    """The type of the usual arithmetic conversions of two promoted integers."""
    a, b = _promote(a), _promote(b)
    if a.signed == b.signed:
        return max(a.bits, b.bits), a.signed
    unsigned, signed = (a, b) if not a.signed else (b, a)
    if unsigned.bits >= signed.bits:
        return unsigned.bits, False
    return signed.bits, True       # the signed type can hold every value of the unsigned one


class Evaluator:
    """Constant expressions of a CGraphBuilder's AST (its scopes, typedefs, struct fields and ctypes)."""

    def __init__(self, builder, layout=None, char_signed=True):
        self.b = builder
        self.char_signed = char_signed       # plain char of the target (profile "types": char_signed)
        self.layout = {k: tuple(v) for k, v in (layout or DEFAULT_LAYOUT).items()}
        self._structs = {}

    # -- types ---------------------------------------------------------------------------------------------------
    def int_type(self, name):
        """(bits, signed) of an integer type named by its specifier words, or None."""
        words = name.split()
        if not words:
            return None
        unsigned = "unsigned" in words
        if "_Bool" in words:
            return 8, False
        if "char" in words:
            # plain char is signed on the target (profile "types": char_signed); signed / unsigned char as written
            return self.layout["char"][0] * 8, (not unsigned) if ("signed" in words or self.char_signed) else False
        if "__int128" in words:
            return 128, not unsigned
        if "short" in words:
            return self.layout["short"][0] * 8, not unsigned
        longs = words.count("long")
        if longs >= 2:
            return self.layout["long long"][0] * 8, not unsigned
        if longs == 1 and "double" not in words:
            return self.layout["long"][0] * 8, not unsigned
        if any(w in words for w in ("float", "double", "void", "_Float128", "__builtin_va_list", "_Complex")):
            return None
        if any(w in ("int", "signed", "unsigned") for w in words):
            return self.layout["int"][0] * 8, not unsigned
        return None

    def scalar_layout(self, name):
        words = name.split()
        if "_Complex" in words:
            inner = self.scalar_layout(" ".join(w for w in words if w != "_Complex") or "double")
            return None if inner is None else (2 * inner[0], inner[1])
        if "__builtin_va_list" in words:
            return self.layout["__builtin_va_list"]
        if "_Float128" in words or "__float128" in words:
            return self.layout["_Float128"]
        if "double" in words:
            return self.layout["long double" if "long" in words else "double"]
        if "float" in words or "_Float32" in words:
            return self.layout["float"]
        if "_Float64" in words or "_Float32x" in words:
            return self.layout["double"]
        if "void" in words:
            return self.layout["void"]
        typed = self.int_type(name)
        if typed is not None:
            size = typed[0] // 8
            if "_Bool" in words:
                return self.layout["_Bool"]
            return size, self.layout["__int128" if size == 16 else "long long" if size == 8 else
                                     "int" if size == 4 else "short" if size == 2 else "char"][1]
        return None

    def size_align(self, ct, dims=(), depth=0):
        """(size, alignment) in bytes of the type ``ct`` with the array lengths ``dims``, or None."""
        if ct is None or depth > 64:
            return None
        base, derivs = ct
        dims = list(dims or [])
        if derivs:
            first = derivs[0]
            if first == PTR:
                return self.layout["pointer"]
            if first == FUN:
                return self.layout["function"]
            length = dims[0] if dims else None
            element = self.size_align((base, derivs[1:]), dims[1:], depth + 1)
            if element is None or not isinstance(length, int) and length is not None:
                return None
            return (0 if length is None else length * element[0]), element[1]
        if isinstance(base, tuple):
            spec = base[2] if len(base) > 2 else None
            if isinstance(spec, dict) and spec.get("type") == "GNUTypeof":
                typed = self.type_of(spec["operand"])
                return None if typed is None else self.size_align(typed[0], typed[1], depth + 1)
            return None
        if isinstance(base, int):
            b = self.b
            if base in b.typedef_ct:
                return self.size_align(b.typedef_ct[base], b.typedef_dims.get(base, []), depth + 1)
            category = b.nodes[base].get("category")
            if category in _STRUCTS:
                found = self.record(base, depth)
                return None if found is None else (found[0], found[1])
            if category == "enum":
                return self.enum_layout(base)
            return None
        return self.scalar_layout(base)

    def enum_layout(self, node):
        size = self.layout["enum"]
        found = [self.b.nodes[v].get("value") for v in self.b.enum_members.get(node, ())]
        if any(v is None for v in found):
            return size
        if found and (min(found) < -(1 << 31) or max(found) > (1 << 32) - 1):
            return self.layout["long"]
        return size

    def record(self, node, depth=0):
        """(size, alignment, {field Var: (byte offset, bit offset)}) of a complete struct / union (System V)."""
        found = self._structs.get(node)
        if found is not None:
            return found
        b = self.b
        data = b.nodes[node]
        if not data.get("is_complete", True) or (node not in b.fields and node not in b.layout_items):
            return None
        union = data.get("category") == "union"
        offsets = {}
        bit = 0                 # struct: next free bit; union: largest member, in bits
        align = 1
        for var in b.layout_items.get(node, ()):
            field_ct = b.ctype.get(var)
            sa = self.size_align(field_ct, b.var_dims.get(var, []), depth + 1)
            if sa is None:
                return None
            size, falign = sa
            explicit = self.field_alignment(var)
            if explicit:
                falign = max(falign, explicit)
            width = b.nodes[var].get("bit_width")
            if b.nodes[var].get("bit_width") is not None or self._is_bitfield(var):
                if width is None:
                    return None
                unit = size * 8
                if union:
                    offsets[var] = (0, 0)
                    bit = max(bit, width)
                    if b.nodes[var].get("name"):
                        align = max(align, falign)
                    continue
                if width == 0:
                    bit = -(-bit // (falign * 8)) * (falign * 8)
                    offsets[var] = (bit // 8, 0)
                    continue
                if bit % (falign * 8) + width > unit:
                    bit = -(-bit // (falign * 8)) * (falign * 8)
                offsets[var] = (bit // 8, bit % 8)
                bit += width
                if b.nodes[var].get("name"):
                    align = max(align, falign)
                continue
            align = max(align, falign)
            if union:
                offsets[var] = (0, 0)
                bit = max(bit, size * 8)
                continue
            bit = -(-bit // (falign * 8)) * (falign * 8)
            offsets[var] = (bit // 8, 0)
            bit += size * 8
        size = -(-bit // 8)
        size = -(-size // align) * align
        found = (size, align, offsets)
        self._structs[node] = found
        return found

    def _is_bitfield(self, var):
        return var in self.b.bitfield_vars

    def field_alignment(self, var):
        return self.b.field_aligns.get(var)

    # -- the type of an expression (for sizeof expr) ----------------------------------------------------------------
    def type_of(self, e, depth=0):
        """(ctype, dims) of an expression, or None."""
        if depth > 64:
            return None
        b = self.b
        kind = e["type"]
        if kind == "Identifier":
            target = b.lookup(e["name"])
            if target is None:
                return None
            ct = b.ctype.get(target)
            if ct is None:
                return None
            return ct, list(b.var_dims.get(target, [])) + list(getattr(b, "extra_dims", {}).get(target, ()))
        if kind == "StringLiteral":
            text = "".join(e["parts"])
            length = _string_length(e["parts"])
            prefix = e["parts"][0][:e["parts"][0].index('"')]
            base = {"": "char", "u8": "char", "u": "unsigned short", "U": "unsigned int", "L": "int"}.get(prefix, "char")
            return (base, (ARR,)), [None if length is None else length]
        if kind == "NumericLiteral":
            value = self.number(e["raw"])
            if isinstance(value, Int):
                return (_int_name(value), ()), []
            raw = e["raw"].lower()
            return ("float" if raw.endswith("f") else "long double" if raw.endswith("l") else "double", ()), []
        if kind == "CharacterLiteral":
            return ("int", ()), []
        if kind == "MemberExpression":
            inner = self.type_of(e["base"], depth + 1)
            if inner is None:
                return None
            ct = inner[0]
            if e["operator"] == "->":
                ct = b.deref(ct)
            struct = b.struct_of(ct)
            field = b.find_field(struct, e["member"]) if struct is not None else None
            if field is None:
                return None
            return b.ctype.get(field), b.var_dims.get(field, [])
        if kind == "SubscriptExpression":
            for part, other in ((e["base"], e["index"]), (e["index"], e["base"])):
                inner = self.type_of(part, depth + 1)
                if inner is not None:
                    resolved = self.resolve(inner)
                    if resolved is not None and resolved[0][1][:1] in ((PTR,), (ARR,)):
                        ct, dims = resolved
                        return (ct[0], ct[1][1:]), (dims[1:] if ct[1][:1] == (ARR,) else dims)
            return None
        if kind == "UnaryExpression":
            op = e["operator"]
            if op in ("sizeof", "_Alignof", "__alignof__"):
                return ("unsigned long", ()), []
            inner = self.type_of(e["operand"], depth + 1)
            if inner is None:
                return None
            if op == "*":
                resolved = self.resolve(inner)
                if resolved is None or resolved[0][1][:1] not in ((PTR,), (ARR,)):
                    return None
                ct, dims = resolved
                return (ct[0], ct[1][1:]), (dims[1:] if ct[1][:1] == (ARR,) else dims)
            if op == "&":
                return (inner[0][0], (PTR,) + inner[0][1]), inner[1] if inner[0][1][:1] == (ARR,) else []
            if op == "!":
                return ("int", ()), []
            if op in ("++", "--"):
                return inner
            return self.promoted(inner)
        if kind == "CastExpression":
            return b.type_name(e["target"]), b.array_dims(b.chain(e["target"]["declarator"])[1])
        if kind == "CompoundLiteral":
            return b.type_name(e["target"]), b.array_dims(b.chain(e["target"]["declarator"])[1])
        if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression", "ConditionalExpression"):
            if kind == "CommaExpression":
                return self.type_of(e["right"], depth + 1)
            if kind == "AssignmentExpression":
                return self.type_of(e["left"], depth + 1)
            if kind == "ConditionalExpression":
                parts = [e["consequent"] or e["test"], e["alternate"]]
            else:
                op = e["operator"]
                if op in ("<", ">", "<=", ">=", "==", "!=", "&&", "||"):
                    return ("int", ()), []
                parts = [e["left"], e["right"]]
                if op in ("<<", ">>"):
                    left = self.type_of(parts[0], depth + 1)
                    return None if left is None else self.promoted(left)
            types = [self.type_of(p, depth + 1) for p in parts]
            if any(t is None for t in types):
                return None
            resolved = [self.resolve(t) for t in types]
            for t, r in zip(types, resolved):
                if r is not None and r[0][1][:1] in ((PTR,), (ARR,)):
                    if kind == "BinaryExpression" and e["operator"] == "-" and all(
                            x is not None and x[0][1][:1] in ((PTR,), (ARR,)) for x in resolved):
                        return ("long", ()), []
                    return (r[0][0], (PTR,) + r[0][1][1:]), []
            ints = [self.int_type(r[0][0]) if r is not None and not r[0][1] and isinstance(r[0][0], str) else None
                    for r in resolved]
            if all(i is not None for i in ints):
                bits, signed = _common(Int(0, *ints[0]), Int(0, *ints[1]))
                return (_int_name(Int(0, bits, signed)), ()), []
            floats = [r[0][0] for r in resolved if r is not None and isinstance(r[0][0], str)]
            for name in ("long double", "double", "float"):
                if any(name == f or (name == "double" and f.endswith("double") and "long" not in f) for f in floats):
                    return (name, ()), []
            return types[0]
        if kind == "CallExpression":
            callee = self.type_of(e["callee"], depth + 1)
            if callee is None:
                return None
            ct = b.returned(callee[0])
            return None if ct is None else (ct, [])
        if kind == "GNUStatementExpression":
            return None
        return None

    def resolve(self, typed):
        """(ctype, dims) with a typedef at the top replaced by what it names."""
        ct, dims = typed
        b = self.b
        seen = 0
        while ct is not None and not ct[1] and isinstance(ct[0], int) and ct[0] in b.typedef_ct and seen < 64:
            inner = b.typedef_ct[ct[0]]
            dims = list(b.typedef_dims.get(ct[0], []))
            ct = (inner[0], inner[1])
            seen += 1
        if ct is not None and ct[1] and isinstance(ct[0], int) and ct[0] in self.b.typedef_ct:
            pass
        return (ct, dims) if ct is not None else None

    def promoted(self, typed):
        resolved = self.resolve(typed)
        if resolved is None:
            return None
        ct, _ = resolved
        if not ct[1] and isinstance(ct[0], str):
            found = self.int_type(ct[0])
            if found is not None:
                return (_int_name(_promote(Int(0, *found))), ()), []
        if not ct[1] and isinstance(ct[0], int) and self.b.nodes[ct[0]].get("category") == "enum":
            return ("int", ()), []
        return ct, []

    # -- values ---------------------------------------------------------------------------------------------------------
    def number(self, raw):
        """An integer literal with its C type (C17 6.4.4.1), or a float, or None."""
        text = raw.lower()
        m = re.fullmatch(r"(0x[0-9a-f]+|0b[01]+|0[0-7]*|[1-9][0-9]*)(u?)(l{0,2})(u?)", text)
        if m is None:
            try:
                return float.fromhex(raw.rstrip("fFlL")) if text.startswith("0x") else float(raw.rstrip("fFlL"))
            except ValueError:
                return None
        digits = m.group(1)
        value = int(digits, 16 if digits.startswith("0x") else 2 if digits.startswith("0b") else
                    8 if digits.startswith("0") and len(digits) > 1 else 10)
        unsigned = bool(m.group(2) or m.group(4))
        longs = len(m.group(3))
        decimal = not digits.startswith("0") or digits == "0"
        int_bits, long_bits = self.layout["int"][0] * 8, self.layout["long"][0] * 8
        ll_bits = self.layout["long long"][0] * 8
        candidates = []
        for bits, rank in ((int_bits, 0), (long_bits, 1), (ll_bits, 2)):
            if rank < longs:
                continue
            if not unsigned:
                candidates.append((bits, True))
            if unsigned or not decimal:
                candidates.append((bits, False))
        for bits, signed in candidates:
            if value < (1 << (bits - 1 if signed else bits)):
                return Int(value, bits, signed)
        return Int(value, 128 if not unsigned else 128, False)      # GCC: __int128 extension; wrapped

    def value(self, e):
        """The int value of a constant expression, or None."""
        found = self.evaluate(e)
        return found.value if isinstance(found, Int) else None

    def evaluate(self, e, depth=0):
        """Int, float, or None."""
        if depth > 200:
            return None
        b = self.b
        kind = e["type"]
        if kind == "NumericLiteral":
            return self.number(e["raw"])
        if kind == "CharacterLiteral":
            raw = e["raw"]
            value = _character(raw)
            if value is None:
                return None
            if raw.startswith("'"):                 # plain char constant: int with the value of a char
                bits, signed = self.layout["char"][0] * 8, self.char_signed
                return Int(_wrap(value, bits, signed), 32, True)
            return Int(value, 32, raw[0] == "L")
        if kind == "Identifier":
            found = b.lookup(e["name"])
            if found is not None and b.nodes[found].get("role") == "enumerator":
                value = b.nodes[found].get("value")
                return None if value is None else Int(value, 32 if -(1 << 31) <= value < (1 << 31) else 64,
                                                      value < (1 << 31) or value < 0)
            return None
        if kind == "UnaryExpression":
            op = e["operator"]
            operand = e["operand"]
            if op in ("sizeof", "_Alignof", "__alignof__", "__alignof"):
                if operand["type"] == "TypeName":
                    typed = (b.type_name(operand), b.array_dims(b.chain(operand["declarator"])[1]))
                else:
                    typed = self.type_of(operand)
                if typed is None:
                    return None
                sa = self.size_align(typed[0], typed[1])
                if sa is None:
                    return None
                return Int(sa[0] if op == "sizeof" else sa[1], self.layout["long"][0] * 8, False)
            if op == "__extension__":
                return self.evaluate(operand, depth + 1)
            inner = self.evaluate(operand, depth + 1)
            if inner is None:
                return None
            if isinstance(inner, float):
                return {"-": -inner, "+": inner}.get(op, None) if op != "!" else Int(int(not inner))
            if op == "!":
                return Int(int(not inner.value))
            inner = _promote(inner)
            if op == "-":
                return Int(-inner.value, inner.bits, inner.signed)
            if op == "+":
                return inner
            if op == "~":
                return Int(~inner.value, inner.bits, inner.signed)
            return None
        if kind == "CastExpression":
            target = b.type_name(e["target"])
            inner = self.evaluate(e["operand"], depth + 1)
            if inner is None or target is None:
                return None
            resolved = self.resolve((target, []))
            if resolved is None:
                return None
            ct = resolved[0]
            if ct[1] or not isinstance(ct[0], (str, int)):
                return None
            if isinstance(ct[0], int):
                if b.nodes[ct[0]].get("category") != "enum":
                    return None
                bits, signed = 32, True
            else:
                found = self.int_type(ct[0])
                if found is None:
                    words = ct[0].split()
                    if any(w in words for w in ("float", "double")):
                        return float(inner.value if isinstance(inner, Int) else inner)
                    return None
                bits, signed = found
            if isinstance(inner, float):
                inner = Int(int(inner), 128, True)
            if "_Bool" in str(ct[0]):
                return Int(int(inner.value != 0), 8, False)
            return Int(inner.value, bits, signed)
        if kind == "ConditionalExpression":
            test = self.evaluate(e["test"], depth + 1)
            if test is None:
                return None
            truth = test != 0 if isinstance(test, float) else test.value != 0
            if e["consequent"] is None:              # GNU `a ?: b`
                other = self.evaluate(e["alternate"], depth + 1)
                return test if truth else other
            chosen = self.evaluate(e["consequent"] if truth else e["alternate"], depth + 1)
            other = self.evaluate(e["alternate"] if truth else e["consequent"], depth + 1)
            if isinstance(chosen, Int) and isinstance(other, Int):
                bits, signed = _common(chosen, other)
                return Int(chosen.value, bits, signed)
            return chosen
        if kind == "BinaryExpression":
            op = e["operator"]
            left = self.evaluate(e["left"], depth + 1)
            if op in ("&&", "||") and isinstance(left, Int):
                if op == "&&" and not left.value:
                    return Int(0)
                if op == "||" and left.value:
                    return Int(1)
                right = self.evaluate(e["right"], depth + 1)
                if right is None:
                    return None
                return Int(int(bool(right.value if isinstance(right, Int) else right)))
            right = self.evaluate(e["right"], depth + 1)
            if left is None or right is None:
                return None
            if isinstance(left, float) or isinstance(right, float):
                lv = left if isinstance(left, float) else left.value
                rv = right if isinstance(right, float) else right.value
                try:
                    found = {"+": lambda: lv + rv, "-": lambda: lv - rv, "*": lambda: lv * rv,
                             "/": lambda: lv / rv, "<": lambda: Int(int(lv < rv)), ">": lambda: Int(int(lv > rv)),
                             "<=": lambda: Int(int(lv <= rv)), ">=": lambda: Int(int(lv >= rv)),
                             "==": lambda: Int(int(lv == rv)), "!=": lambda: Int(int(lv != rv)),
                             "&&": lambda: Int(int(bool(lv) and bool(rv))),
                             "||": lambda: Int(int(bool(lv) or bool(rv)))}.get(op)
                    return found() if found else None
                except ZeroDivisionError:
                    return None
            if op in ("<<", ">>"):
                lp = _promote(left)
                count = right.value
                if count < 0 or count >= lp.bits:
                    return None
                return Int(lp.value << count if op == "<<" else lp.value >> count, lp.bits, lp.signed)
            bits, signed = _common(left, right)
            lv, rv = _wrap(left.value, bits, signed), _wrap(right.value, bits, signed)
            if op in ("<", ">", "<=", ">=", "==", "!="):
                return Int(int({"<": lv < rv, ">": lv > rv, "<=": lv <= rv, ">=": lv >= rv, "==": lv == rv,
                                "!=": lv != rv}[op]))
            if op in ("/", "%"):
                if rv == 0:
                    return None
                quotient = abs(lv) // abs(rv) * (1 if (lv >= 0) == (rv >= 0) else -1)
                return Int(quotient if op == "/" else lv - quotient * rv, bits, signed)
            found = {"+": lv + rv, "-": lv - rv, "*": lv * rv, "&": lv & rv, "|": lv | rv, "^": lv ^ rv}.get(op)
            return None if found is None else Int(found, bits, signed)
        if kind == "CommaExpression":
            return None
        if kind == "BuiltinExpression" and e["name"] == "__builtin_offsetof":
            return self.offsetof(e["arguments"][0], e["arguments"][1])
        if kind == "BuiltinExpression" and e["name"] == "__builtin_types_compatible_p":
            return None
        if kind == "CallExpression" and e["callee"]["type"] == "Identifier":
            name = e["callee"]["name"]
            args = e["arguments"]
            if name == "__builtin_constant_p" and len(args) == 1:
                return Int(int(self.evaluate(args[0], depth + 1) is not None))
            if name == "__builtin_expect" and len(args) == 2:
                return self.evaluate(args[0], depth + 1)
        if kind == "GenericSelection":
            return None
        return None

    def offsetof(self, type_name, member):
        """__builtin_offsetof(T, a.b[2]) in bytes, or None."""
        b = self.b
        ct = b.type_name(type_name)
        path = []
        node = member
        while node["type"] != "Identifier":
            path.append(node)
            node = node["base"]
        path.append(node)
        path.reverse()
        offset = 0
        current = (ct, b.array_dims(b.chain(type_name["declarator"])[1]))
        for part in path:
            resolved = self.resolve(current)
            if resolved is None:
                return None
            if part["type"] == "SubscriptExpression":
                index = self.value(part["index"])
                rct, dims = resolved
                if index is None or rct[1][:1] != (ARR,):
                    return None
                element = ((rct[0], rct[1][1:]), dims[1:])
                sa = self.size_align(*element)
                if sa is None:
                    return None
                offset += index * sa[0]
                current = element
                continue
            name = part["name"] if part["type"] == "Identifier" else part["member"]
            struct = b.struct_of(resolved[0])
            if struct is None:
                return None
            found = self.member_offset(struct, name)
            if found is None:
                return None
            extra, field = found
            offset += extra
            current = (b.ctype.get(field), b.var_dims.get(field, []))
        return Int(offset, self.layout["long"][0] * 8, False)

    def member_offset(self, struct, name, depth=0):
        """(byte offset, field Var) of a member, through anonymous members."""
        laid = self.record(struct)
        if laid is None:
            return None
        for field_name, var in self.b.fields.get(struct, ()):
            if field_name == name:
                return laid[2][var][0], var
            if field_name is None and depth < 16:
                inner = self.b.struct_of(self.b.ctype.get(var))
                if inner is not None:
                    found = self.member_offset(inner, name, depth + 1)
                    if found is not None:
                        return laid[2][var][0] + found[0], found[1]
        return None


def _int_name(value):
    bits, signed = value.bits, value.signed
    name = {8: "char", 16: "short", 32: "int", 64: "long", 128: "__int128"}.get(bits, "int")
    return name if signed else "unsigned " + name


def _string_length(parts):
    """Number of elements of the array a (concatenated) string literal makes, the terminating 0 included."""
    total = 0
    for part in parts:
        body = part[part.index('"') + 1:-1]
        i = 0
        while i < len(body):
            if body[i] == "\\" and i + 1 < len(body):
                c = body[i + 1]
                if c in "01234567":
                    j = i + 1
                    while j < len(body) and j < i + 4 and body[j] in "01234567":
                        j += 1
                    i = j
                elif c == "x":
                    j = i + 2
                    while j < len(body) and body[j] in "0123456789abcdefABCDEF":
                        j += 1
                    i = j
                elif c in "uU":
                    i += 6 if c == "u" else 10
                else:
                    i += 2
            else:
                ch = body[i]
                code = ord(ch)
                prefix = part[:part.index('"')]
                # UTF-8 in a plain / u8 literal takes one element per byte
                total += len(ch.encode("utf-8")) - 1 if prefix in ("", "u8") and code > 127 else 0
                i += 1
            total += 1
    return total + 1


def _character(raw):
    body = raw[raw.index("'") + 1:-1]
    escapes = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39, '"': 34, "a": 7, "b": 8, "f": 12, "v": 11,
               "?": 63, "e": 27}
    if len(body) == 1:
        return ord(body)
    if body.startswith("\\"):
        rest = body[1:]
        if re.fullmatch(r"[0-7]{1,3}", rest):
            return int(rest, 8)
        if rest[:1] == "x" and re.fullmatch(r"x[0-9a-fA-F]+", rest):
            return int(rest[1:], 16)
        if len(rest) == 1 and rest in escapes:
            return escapes[rest]
        return None
    if len(body.encode("utf-8")) > 1 and len(body) == 1:
        return ord(body)
    if len(body) > 1 and "\\" not in body:          # multi-character constant (GCC: big-endian packing)
        value = 0
        for ch in body.encode("utf-8"):
            value = (value << 8) | ch
        return value
    return None
