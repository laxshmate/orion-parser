"""Integer constant expressions of C17 6.6, evaluated as the target does (spec §12.14).

Values carry their type (width in bits, signed?) and follow the usual arithmetic conversions, so ``-1U``,
``1 << 31``, ``(unsigned char)300`` or ``sizeof(int) / 2`` come out as the compiler computes them.  ``sizeof``,
``_Alignof`` / ``__alignof__`` and ``__builtin_offsetof`` use the target's type layout (``TypeLayout``: sizes and
alignments of the scalar types, from the target profile; structures laid out by the System V rules, bit-fields
included).  Like Clang (GNU folding), a cast of a floating constant and arithmetic on it are folded.

Anything else — a variable, a call, a pointer value, an unknown type — is "not a constant" (None).

Folding (``Evaluator.fold`` / ``fold_value`` / ``fold_truth``, spec §12.5): what Clang's evaluator computes outside an
integer constant expression (``Expr::EvaluateAsRValue`` / ``EvaluateAsBooleanCondition`` / ``EvaluateKnownConstInt`` of
a GNU-folded case value): it also reads const-qualified, non-volatile objects with a constant initializer (scalars,
and the elements / members of const arrays and structures), gives addresses (``Ptr``) of string literals, functions and
objects of static storage, and the right operand of a comma whatever the left one is.  ``Evaluator.try_bool`` is the
truth value Clang's CFG builder gives a condition (``CFGBuilder::tryEvaluateBool``).
"""
from __future__ import annotations

import re

from . import model as M
from . import c_float as F
from .c_float import Cx

PTR, ARR, FUN = "ptr", "array", "func"
_STRUCTS = ("struct", "union")

# x86_64-linux-gnu (System V AMD64 ABI): (size, alignment) in bytes
DEFAULT_LAYOUT = {
    "char": (1, 1), "short": (2, 2), "int": (4, 4), "long": (8, 8), "long long": (8, 8),
    "pointer": (8, 8), "float": (4, 4), "double": (8, 8), "long double": (16, 16), "_Bool": (1, 1),
    "__int128": (16, 16), "_Float128": (16, 16), "__builtin_va_list": (24, 8), "void": (1, 1),
    "enum": (4, 4), "wchar_t": (4, 4),
}


class Int:
    """An integer value with its type."""
    __slots__ = ("value", "bits", "signed")

    def __init__(self, value, bits=32, signed=True):
        self.bits, self.signed = bits, signed
        self.value = _wrap(value, bits, signed)


ONE_PAST = "\x00past"       # (a designator entry: one past the end of an object that is not an array element)


class Ptr:
    """A pointer (an LValue of Clang's evaluator, ExprConstant.cpp): ``base`` is ("str", code units, literal) for a
    string literal, ("func", node), ("var", node, static storage?) for an object, ("cl", literal, file scope?) for a
    compound literal, or None for an integer made a pointer (``(void *)0`` is the null pointer).  ``path`` is the
    designator (SubobjectDesignator): the array indexes (int) and member names (str) from the base object to the
    object pointed at, None when it is invalid (after a cast to another pointee type, or an index out of the
    array); ``nbytes`` is the offset in bytes (LValue::Offset; None when a size on the way is not known; the value
    for an integer made a pointer).  ``as_int``: the pointer cast to an integer type (Clang keeps the LValue in the
    integer: `(long)&x`)."""
    __slots__ = ("base", "path", "nbytes", "as_int")

    def __init__(self, base, path=(), nbytes=0, as_int=False):
        self.base, self.path, self.nbytes, self.as_int = base, path, nbytes, as_int

    @staticmethod
    def integer(value):
        """An integer cast to a pointer (CK_IntegralToPointer): no base, the value as its offset."""
        return Ptr(None, None, value)

    def truth(self):
        return self.base is not None or bool(self.nbytes)

    def is_global(self):
        """Clang's IsGlobalLValue: a pointer that may be the value of a constant expression."""
        if self.base is None:
            return True
        if self.base[0] in ("var", "cl"):
            return self.base[2]
        return True


def _truth(value):
    """The truth of a folded value (HandleConversionToBool), or None."""
    if isinstance(value, Int):
        return value.value != 0
    if isinstance(value, float):
        return F.truth(value)
    if isinstance(value, Cx):
        return any(part.value != 0 if isinstance(part, Int) else F.truth(part) for part in (value.re, value.im))
    if isinstance(value, Ptr):
        return value.truth()
    return None


def _has_side_effects(e):
    """Expr::HasSideEffects, roughly: a call, an assignment, `++` / `--` or a statement expression in ``e``."""
    stack = [e]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(x)
            continue
        if not isinstance(x, dict):
            continue
        kind = x.get("type")
        if kind in ("CallExpression", "AssignmentExpression", "GNUStatementExpression") or (
                kind == "UnaryExpression" and x.get("operator") in ("++", "--")):
            return True
        if kind in ("TypeName",) or (kind == "UnaryExpression" and x.get("operator") in ("sizeof", "_Alignof",
                                                                                         "__alignof__")):
            continue
        stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
    return False


_LONGEST = 1 << 22          # (elements of a const array whose value is kept: `const int x[99999999999] = "abc";` is not)


def has_statement_expression(e):
    """A GNU statement expression in ``e`` (its names are known to the evaluator once the builder built it)."""
    stack = [e]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(x)
        elif isinstance(x, dict):
            if x.get("type") == "GNUStatementExpression":
                return True
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
    return False


def _declares_function(declarator):
    """The declarator names a function (the derivation next to the name is a function's): no object."""
    node, last = declarator, None
    while isinstance(node, dict) and node.get("type") != "Identifier":
        if node.get("type") in ("InitDeclarator",):
            node = node.get("declarator")
            continue
        last, node = node, node.get("declarator")
    return last is not None and last.get("type") == "FunctionDeclarator"


def _static_storage(data):
    """A Var of static storage duration (its address is a constant)."""
    return data.get("role") == "global" or (data.get("role") == "local" and data.get("storage") in ("static", "extern"))


class _NoScope:
    def __enter__(self):
        return True

    def __exit__(self, *exc):
        return False


def _same_base(a, b):
    """Clang's HasSameBase (a string literal or compound literal is its own object: compared by identity)."""
    if a.base is None or b.base is None:
        return a.base is None and b.base is None
    if a.base[0] != b.base[0]:
        return False
    if a.base[0] == "str":
        return a.base[2] is b.base[2]
    if a.base[0] == "cl":
        return a.base[1] is b.base[1]
    return a.base[1] == b.base[1]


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


def _zero_length_bitfield_alignment():
    """Clang's TargetInfo::useZeroLengthBitfieldAlignment: true for 32-bit ARM (AAPCS) and AArch64, false for
    x86-64."""
    from orionparser.languages.c.targets import target_arch
    return target_arch() in ("arm", "aarch64")


_CONDITION_STATEMENTS = frozenset({"IfStatement", "SwitchStatement", "WhileStatement", "DoWhileStatement"})


class Evaluator:
    """Constant expressions of a CGraphBuilder's AST (its scopes, typedefs, struct fields and ctypes)."""

    def __init__(self, builder, layout=None, char_signed=True, wchar_signed=True):
        self.b = builder
        self.char_signed = char_signed       # plain char of the target (profile "types": char_signed)
        self.wchar_signed = wchar_signed     # wchar_t is int (else unsigned int: profile "types": wchar_signed)
        self.layout = {k: tuple(v) for k, v in (layout or DEFAULT_LAYOUT).items()}
        self._structs = {}
        self.folding = False                 # Clang's folding evaluator (fold()), not the ICE rules
        self.side_effect = False             # (folding) an operand was evaluated only for its side effects
        self.temps = 0                       # (folding) GNU `?:` temporaries made inside a statement expression
        self._entered = set()                # (ids of the control statements whose own scope _run has pushed)
        self.autos = 0                       # (folding) automatic objects declared in a statement expression
        self.cleanups_ignored = 0            # (folding) in the right operand of `&&` / `||` whose left did not fold
        self.fold_root = None                # (folding) the expression fold() was asked for
        self.constant_context = False        # EvalInfo::InConstantContext (an integer constant expression's fold)
        self.notes = []                      # (folding) Clang's EvalStatus.Diag: [(kind, expression)], see _ff
        self.hard = False                    # HasFoldFailureDiagnostic
        self.last_notes = []                 # the notes of the last fold()
        self.ub = False                      # (folding) EvalStatus::HasUndefinedBehavior (signed overflow …)
        self.last_ub = False
        self.arg_bounds = []                 # (the parentheses of the call whose arguments are evaluated)
        self._signatures = {}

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
        if any(w in words for w in ("float", "double", "void", "_Float128", "__builtin_va_list", "_Complex", "_Float16",
                                    "__fp16", "__bf16")):
            return None
        if any(w in ("int", "signed", "unsigned") for w in words):
            return self.layout["int"][0] * 8, not unsigned
        return None

    def scalar_layout(self, name):
        vector = getattr(self.b, "vector_types", {}).get(name)
        if vector is not None:
            # (an ext vector of `_Bool` keeps a bit for each element, ExtVectorBoolType; its number of elements is
            # kept as if they were bytes: vector_type; spec 12.22.17)
            return self.b.vector_layout((vector[1] + 7) // 8 if vector[0] == "_Bool" else vector[1])
        words = name.split()
        if "_Complex" in words:
            inner = self.scalar_layout(" ".join(w for w in words if w != "_Complex") or "double")
            return None if inner is None else (2 * inner[0], inner[1])
        if "__builtin_va_list" in words:
            return self.layout["__builtin_va_list"]
        if "_Float128" in words or "__float128" in words:
            return self.layout["_Float128"]
        if "_Float16" in words or "__fp16" in words or "__bf16" in words:
            return (2, 2)
        if "__NSConstantString" in words:
            pointer = self.layout["pointer"][0]         # (isa, flags, str, length: the struct of ASTContext)
            return 4 * pointer, pointer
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
                return 1, 4         # (ASTContext::getTypeInfo of a FunctionType: 4 on every target)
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
                found = self.size_align(b.typedef_ct[base], b.typedef_dims.get(base, []), depth + 1)
                aligns = getattr(b, "typedef_aligns", {})
                if found is not None and base in aligns:      # (`aligned` on a typedef: may lower it too)
                    return None if aligns[base] is None else (found[0], aligns[base])
                return found
            category = b.nodes[base].get("category")
            if category in _STRUCTS:
                found = self.record(base, depth)
                return None if found is None else (found[0], found[1])
            if category == "enum":
                return self.enum_layout(base)
            return None
        return self.scalar_layout(base)

    def atomic_size_align(self, ct, dims, ft, found):
        """``found`` (the size and alignment of ``ct`` with ``dims``) for a type whose full type ``ft`` is _Atomic
        (or an array of an _Atomic element): the ctype drops `_Atomic`, Clang's AtomicType has its own layout
        (ASTContext::getTypeInfo — c_decls.atomic_layout; audit8 R10)."""
        if ft is None or found is None or not hasattr(self.b, "atomic_layout"):
            return found
        t, count, k = ft, 1, 0
        while t is not None and t[0] == "a":
            length = dims[k] if k < len(dims) else None
            if not isinstance(length, int):
                return found
            count *= length
            t = t[1]
            k += 1
        if t is None or t[0] in ("a", "f", "p") or "_Atomic" not in t[2]:
            return found
        if all(d == ARR for d in ct[1][:k]) and len(ct[1]) >= k:
            element = self.size_align((ct[0], ct[1][k:]), list(dims[k:]))
        else:
            element = None
        if element is None:
            resolved = self.resolve((ct, list(dims)))
            if resolved is None or not all(d == ARR for d in resolved[0][1][:k]):
                return None
            element = self.size_align((resolved[0][0], resolved[0][1][k:]), list(resolved[1][k:]))
        if element is None:
            return None
        size, align = self.b.atomic_layout((element[0], element[1]))[:2]
        return size * count, align

    def enum_int(self, node):
        """(bits, signed) of an enumeration's integer type (Clang: the fixed underlying type, else the one its
        values give — c_types.underlying); 32-bit int when it is not known.  With the underlying type _Bool: one
        unsigned bit (ASTContext::getIntWidth — a conversion to it is IntegralCast / FloatingToIntegral, not to
        bool: `(enum B)2` is 0, `(enum B)5` 1, `(enum B)0.5` 0, `(enum B)2.0` 1, saturated)."""
        if getattr(self.b, "enum_fixed", {}).get(node) == "_Bool":
            return 1, False
        name = self.b.underlying(node) if hasattr(self.b, "underlying") else None
        found = self.int_type(name) if name else None
        return found if found is not None else (32, True)

    def enum_layout(self, node):
        """(size, alignment) of an enumeration: that of its integer type, the alignment replaced by its `aligned`
        (ASTContext::getTypeInfoImpl; it may lower it)."""
        found = self.enum_integer_layout(node)
        attrs = getattr(self.b, "record_attrs", {}).get(node) or {}
        if found is None or attrs.get("aligned_unknown"):
            return None
        return (found[0], attrs["aligned"]) if attrs.get("aligned") else found

    def enum_integer_layout(self, node):
        fixed = getattr(self.b, "enum_fixed", {})
        if node in fixed:
            # (`enum E : T`: the layout of T, `packed` or not — audit7 R7)
            return self.scalar_layout(fixed[node]) if fixed[node] is not None else self.layout["enum"]
        size = self.layout["enum"]
        found = [self.b.nodes[v].get("value") for v in self.b.enum_members.get(node, ())]
        if any(v is None for v in found):
            return None if (getattr(self.b, "record_attrs", {}).get(node) or {}).get("packed") else size
        if (getattr(self.b, "record_attrs", {}).get(node) or {}).get("packed"):
            # (a packed enum: the smallest of char, short, int that holds its values — Clang's ActOnEnumBody)
            low, high = min(found, default=0), max(found, default=0)
            for bytes_ in (1, 2, 4):
                bits = bytes_ * 8
                if (low >= 0 and high < (1 << bits)) or (-(1 << (bits - 1)) <= low and high < (1 << (bits - 1))):
                    return bytes_, bytes_
        if found and (min(found) < -(1 << 31) or max(found) > (1 << 32) - 1):
            return self.layout["long"]
        return size

    def record(self, node, depth=0):
        """(size, alignment, {field Var: (byte offset, bit offset)}) of a complete struct / union: Clang's
        ItaniumRecordLayoutBuilder (System V), with `packed` / `aligned` and `#pragma pack` (c_layout.py)."""
        found = self._structs.get(node)
        if found is not None:
            return found
        b = self.b
        data = b.nodes[node]
        if not data.get("is_complete", True):       # (a complete one without members: GNU, size 0)
            return None
        attrs = getattr(b, "record_attrs", {}).get(node) or {}
        if attrs.get("aligned_unknown"):
            return None
        packed = attrs.get("packed", False)
        max_field = (attrs.get("pack") or 0) * 8            # (#pragma pack, in bits; 0: none)
        field_packed = getattr(b, "field_packed", ())
        union = data.get("category") == "union"
        offsets = {}
        bit = 0                 # struct: data size in bits; union: largest member, in bits
        align = 8               # (bits)
        if attrs.get("aligned"):
            align = max(align, attrs["aligned"] * 8)
        ms = bool(attrs.get("ms_struct"))   # (Microsoft's bit-fields: a storage unit of the type for each run)
        ms_unit = ms_left = 0               # (of the last bit-field: its storage unit, the bits left in it)
        for var in b.layout_items.get(node, ()):
            field_ct = b.ctype.get(var)
            sa = self.size_align(field_ct, b.var_dims.get(var, []), depth + 1)
            sa = self.atomic_size_align(field_ct, list(b.var_dims.get(var, [])), getattr(b, "var_ft", {}).get(var),
                                        sa)
            if sa is None:
                return None
            size, falign = sa
            explicit = self.field_alignment(var)
            if explicit == "?":
                return None
            explicit = (explicit or 0) * 8
            is_packed = packed or var in field_packed
            width = b.nodes[var].get("bit_width")
            if width is not None or self._is_bitfield(var):
                if width is None:
                    return None
                unit = size * 8
                if ms:
                    # (ItaniumRecordLayoutBuilder::LayoutBitField with IsMsStruct; spec 12.22.21)
                    field_align = unit
                    if ms_unit != unit or ms_left < width:
                        if not ms_unit and not width:
                            field_align = 1
                        ms_unit = ms_left = 0
                    field_align = max(field_align, explicit)
                    if max_field and width:
                        field_align = min(field_align, max_field)
                    if union:
                        offsets[var] = (0, 0)
                        bit = max(bit, unit if width else 8)
                        continue
                    at = bit - ms_left
                    if width == 0 or width > ms_left:
                        at = -(-at // field_align) * field_align
                        ms_left = 0
                    offsets[var] = (at // 8, at % 8)
                    if width:
                        if not ms_left:
                            bit, ms_left = at + unit, unit
                        ms_left -= width
                        ms_unit = unit
                    else:
                        bit, ms_unit, ms_left = -(-at // 8) * 8, 0, 0
                    align = max(align, field_align)
                    continue
                field_align = falign * 8
                unpacked = field_align
                if is_packed and width:
                    field_align = 1
                if explicit:
                    field_align, unpacked = max(field_align, explicit), max(unpacked, explicit)
                if max_field and width:
                    unpacked = min(unpacked, max_field)
                    field_align = unpacked if is_packed else min(field_align, max_field)
                if union:
                    offsets[var] = (0, 0)
                    bit = max(bit, -(-width // 8) * 8)
                else:
                    if width == 0 or (not max_field and bit % field_align + width > unit):
                        bit = -(-bit // field_align) * field_align
                    elif explicit and (not max_field or explicit <= max_field):
                        bit = -(-bit // explicit) * explicit
                    offsets[var] = (bit // 8, bit % 8)
                    bit += width
                if b.nodes[var].get("name") or _zero_length_bitfield_alignment():
                    # (an unnamed bit-field does not change the record's alignment, but on the ARM targets it
                    # does — TargetInfo::useZeroLengthBitfieldAlignment, AAPCS: audit8 R22)
                    align = max(align, field_align)
                continue
            if ms:
                ms_unit = ms_left = 0
                scalar = self.scalar_base(field_ct)
                if scalar is not None and scalar > falign and scalar & (scalar - 1) == 0:
                    falign = scalar         # (a builtin type is aligned to its size)
            field_align = 8 if is_packed else falign * 8
            field_align = max(field_align, explicit)
            if max_field:
                field_align = min(field_align, max_field)
            align = max(align, field_align)
            if union:
                offsets[var] = (0, 0)
                bit = max(bit, size * 8)
                continue
            bit = -(-bit // 8) * 8                          # (a field starts at a byte: getDataSize)
            bit = -(-bit // field_align) * field_align
            offsets[var] = (bit // 8, 0)
            bit += size * 8
        size = -(-bit // 8)
        align //= 8
        size = -(-size // align) * align
        found = (size, align, offsets)
        self._structs[node] = found
        return found

    def scalar_base(self, ct):
        """The size of the builtin type ``ct`` is, or is an array of; None for another type."""
        for _ in range(32):
            while ct is not None and ct[1][:1] == (ARR,):
                ct = (ct[0], tuple(ct[1][1:]))
            if ct is None or ct[1] or not isinstance(ct[0], int) or ct[0] not in self.b.typedef_ct:
                break
            ct = self.b.typedef_ct[ct[0]]
        if ct is None or ct[1]:
            return None
        base = ct[0]
        # (`__builtin_va_list` is a structure or an array of one)
        if not isinstance(base, str) or "_Complex" in base.split() or "va_list" in base \
                or base in getattr(self.b, "vector_types", {}):
            return None
        layout = self.scalar_layout(base)
        return layout[0] if layout is not None else None

    def object_alignment(self, e, align):
        """GNU `__alignof__(expression)`: Clang's ASTContext::getDeclAlign of the object an identifier or a member
        names (its `_Alignas` / `aligned`; a member's alignment within its record: the record's alignment and the
        low bit of its offset), else the type's alignment ``align``."""
        b = self.b
        if e["type"] == "Identifier":
            target = b.lookup(e["name"])
            aligns = getattr(b, "var_aligns", {})
            if target is not None and target in aligns:
                # (getDeclAlign: an object with an alignment attribute has that alignment only — `aligned` may
                # lower it below its type's; a member is below)
                return aligns[target]
            return align
        if e["type"] == "MemberExpression":
            inner = self.type_of(e["base"])
            if inner is None:
                return align
            ct = inner[0]
            if e["operator"] == "->":
                ct = b.deref(ct)
            struct = b.struct_of(ct)
            if struct is None and hasattr(b, "vector_of") and b.vector_of(b.expr_ft(e["base"])) is not None:
                return align            # (an ext vector's component, Clang's ExtVectorElementExpr: its type's)
            field = b.find_field(struct, e["member"]) if struct is not None else None
            layout = self.record(struct) if field is not None else None
            if layout is None or field not in layout[2]:
                return align if field is not None else None
            explicit = self.field_alignment(field)
            if explicit == "?":
                return None
            align = max(align, explicit or 0)
            byte, bit = layout[2][field]
            offset = byte * 8 + bit
            field_align = layout[1] * 8
            if offset:
                field_align = min(field_align, offset & -offset)
            return max(1, min(align * 8, field_align) // 8)
        return align

    def _is_bitfield(self, var):
        return var in self.b.bitfield_vars

    def field_alignment(self, var):
        return self.b.field_aligns.get(var)

    # -- the type of an expression (for sizeof expr) ----------------------------------------------------------------
    def type_of(self, e, depth=0):
        """(ctype, dims) of an expression, or None."""
        b = self.b
        b.in_evaluator = getattr(b, "in_evaluator", 0) + 1
        try:
            typed = self._type_of(e, depth)
            if isinstance(e, dict) and hasattr(b, "expr_ft") and (
                    typed is None or typed[0] is None or e.get("type") in ("BinaryExpression", "UnaryExpression")
                    and hasattr(b, "vector_of") and b.vector_of(b.expr_ft(e)) is not None):
                # (what the full types know: audit9 U F1 - an operation on vectors has a vector type, a comparison
                # of them too)
                found = self.ct_of_ft(b.expr_ft(e))
                typed = found if found is not None else typed
            return self._array_lengths(e, typed)
        finally:
            b.in_evaluator -= 1

    def ct_of_ft(self, t, depth=0):
        """(ctype, dims) of a full type (c_types), or None: a vector is the ctype of its size and element type
        (c_layout's key), a struct, union or enum its Type node."""
        if t is None or depth > 64:
            return None
        kind = t[0]
        if kind == "b":
            from .c_types import vector_shape
            if t[1].startswith("__attribute__"):
                shape = vector_shape(t[1])
                vectors = getattr(self.b, "vector_types", None)
                element = self.scalar_layout(shape[0]) if shape is not None and vectors is not None else None
                if element is None or not element[0]:
                    return None
                size = element[0] * shape[1]
                key = f"__vector_size_{size}_{shape[0].replace(' ', '_')}"
                vectors.setdefault(key, (shape[0], size))
                return (key, ()), []
            return (t[1], ()), []
        if kind in ("s", "e"):
            return (t[1], ()), []
        if kind in ("p", "a", "f"):
            inner = self.ct_of_ft(t[1], depth + 1)
            if inner is None:
                return None
            (base, derivs), dims = inner
            if kind == "p":
                return (base, (PTR,) + derivs), []
            if kind == "f":
                return (base, (FUN,) + derivs), []
            return (base, (ARR,) + derivs), [t[2]] + list(dims)
        return None

    def _array_lengths(self, e, typed):
        """``typed`` with the lengths of its leading array derivations completed from the full type of ``e``
        (audit9 D1): the lengths kept with a declaration are those of its leading arrays only, so an array reached
        through a pointer, a function's result or a member (`*pa` of `int (*pa)[10]`, `*f()`, `**ppa`, `pa[1]`,
        `*s.m`) has its own length only in the full type — Clang's `sizeof *pa` is 40, not 0."""
        if typed is None or typed[0] is None:
            return typed
        ct, dims = typed
        derivs = ct[1] if isinstance(ct, tuple) and len(ct) > 1 and isinstance(ct[1], tuple) else ()
        leading = 0
        while leading < len(derivs) and derivs[leading] == ARR:
            leading += 1
        if leading <= len(dims) or not hasattr(self.b, "expr_ft"):
            return typed
        return self._lengths_from_ft(typed, leading, self.b.expr_ft(e))

    @staticmethod
    def _lengths_from_ft(typed, leading, t):
        """``typed`` with the lengths of its ``leading`` arrays read from the full type ``t`` (unchanged when ``t``
        does not have them)."""
        ct, dims = typed
        found = []
        while t is not None and t[0] == "a" and len(found) < leading:
            found.append(t[2])
            t = t[1]
        if len(found) < leading:
            return typed
        return ct, found + list(dims[leading:]) if len(dims) > leading else found

    def _type_of(self, e, depth=0):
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
            length = _string_length(e["parts"])
            base = {"u": "unsigned short", "U": "unsigned int", "L": self.wchar_type()}.get(string_prefix(e["parts"]),
                                                                                         "char")
            return (base, (ARR,)), [length]
        if kind == "NumericLiteral":
            found = self.integer_literal(e["raw"])
            if found is not None:
                return (found[1], ()), []
            raw = e["raw"].lower()
            if any(c in raw for c in "ij"):     # (i / j is a suffix, also after hexadecimal ones)
                # (a GNU imaginary constant: the complex type of its value without the suffix)
                inner = self._type_of({"type": "NumericLiteral", "raw": raw.replace("i", "").replace("j", "")},
                                      depth + 1)
                return None if inner is None else (("_Complex " + inner[0][0], ()), [])
            return ("float" if raw.endswith("f") else "long double" if raw.endswith("l") else
                    "__float128" if raw.endswith("q") else "_Float16" if raw.endswith("f16") else "double", ()), []
        if kind == "CharacterLiteral":
            prefix = e["raw"][:e["raw"].index("'")] if "'" in e["raw"] else ""
            return ({"L": self.wchar_type(), "u": "unsigned short", "U": "unsigned int"}.get(prefix, "int"), ()), []
        if kind == "BuiltinExpression" and e.get("name") == "__builtin_vectorelements":
            return (self.size_type(), ()), []
        if kind == "BuiltinExpression" and e.get("name") == "__builtin_bit_cast":
            return self.type_name_typed(e["arguments"][0])
        if kind == "BuiltinExpression" and e.get("name") == "__builtin_convertvector":
            return self.type_name_typed(e["arguments"][1])          # (its vector type: audit8 R11)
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
                    vector = getattr(self.b, "vector_types", {}).get(resolved[0][0]) \
                        if resolved is not None and not resolved[0][1] and part is e["base"] else None
                    if vector is not None:
                        return (vector[0], ()), []      # (an element of a GNU vector: audit8 R11)
            return None
        if kind == "UnaryExpression":
            op = e["operator"]
            if op in ("sizeof", "_Alignof", "__alignof__"):
                return (self.size_type(), ()), []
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
            if op in ("__real__", "__imag__"):
                # (GNU: the element type of a complex operand, else the operand's own type, not promoted)
                resolved = self.resolve(inner)
                if resolved is not None and not resolved[0][1] and isinstance(resolved[0][0], str):
                    words = resolved[0][0].split()
                    if "_Complex" in words:
                        return (" ".join(w for w in words if w != "_Complex") or "double", ()), []
                    return resolved
                return None
            return self.promoted(inner)
        if kind == "CastExpression":
            return b.type_name(e["target"]), b.array_dims(b.chain(e["target"]["declarator"])[1])
        if kind == "CompoundLiteral":
            return self.literal_type(e)
        if kind in ("BinaryExpression", "AssignmentExpression", "CommaExpression", "ConditionalExpression"):
            if kind == "CommaExpression":
                # (C: the right operand after lvalue conversion - an array or a function as a pointer: Clang's
                # `sizeof (0, *pa)` is a pointer's size; audit9 D1)
                return self._decayed(self.type_of(e["right"], depth + 1))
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
                        return (self.ptrdiff_type(), ()), []
                    return (r[0][0], (PTR,) + r[0][1][1:]), []
            names = [r[0][0] if r is not None and not r[0][1] and isinstance(r[0][0], str) else None
                     for r in resolved]
            complex_ = any(n is not None and "_Complex" in n.split() for n in names)
            if complex_:
                # (a complex operand: the complex type of the usual conversions of the element types)
                names = [None if n is None else " ".join(w for w in n.split() if w != "_Complex") or "double"
                         for n in names]
            ints = [self.int_type(n) if n is not None else None for n in names]
            if all(i is not None for i in ints):
                bits, signed = _common(Int(0, *ints[0]), Int(0, *ints[1]))
                name = self.int_name(bits, signed)
                return (("_Complex " if complex_ else "") + name, ()), []
            floats = [n for n in names if n is not None]
            for name in ("__float128", "long double", "double", "float", "_Float16", "__bf16"):
                if any(name == f or (name == "double" and f.endswith("double") and "long" not in f) or
                       (name == "__float128" and f in ("_Float128", "__float128")) or
                       (name == "float" and f == "__fp16") for f in floats):
                    return (("_Complex " if complex_ else "") + name, ()), []
            return types[0]
        if kind == "CallExpression":
            if e["callee"]["type"] == "Identifier":
                from .c_constant_builtins import builtin_name, result_type
                name = builtin_name(self, e["callee"]["name"])
                if name == "__arithmetic_fence":
                    # (the type of its argument: BuiltinArithmeticFence)
                    if len(e["arguments"]) != 1:
                        return None
                    return self.type_of(e["arguments"][0], depth + 1)
                if name is not None and name != "__builtin_choose_expr":
                    found = result_type(self, name)
                    if found is not None:
                        return found
                if e["callee"]["name"] == "__builtin_shufflevector" and len(e["arguments"]) >= 2:
                    return self._shuffled_type(e["arguments"], depth)
                if name == "__builtin_choose_expr" and len(e["arguments"]) == 3:
                    cond = self.ice_value(e["arguments"][0])
                    if cond is None:
                        return None
                    return self.type_of(e["arguments"][1 if cond else 2], depth + 1)
            callee = self.type_of(e["callee"], depth + 1)
            if callee is None:
                return None
            ct = b.returned(callee[0])
            return None if ct is None else (ct, [])
        if kind == "GenericSelection" and hasattr(b, "generic_selected"):
            # (the selected association, as it is - an array stays one: Clang's `sizeof _Generic(0, int: *pa)`)
            selected = b.generic_selected(e)
            return None if selected is None else self.type_of(e["associations"][selected]["expression"], depth + 1)
        if kind == "GNUStatementExpression":
            # (GNU: the value of its last expression statement, after lvalue conversion - Clang's StmtExpr has the
            # decayed type: `sizeof ({ *pa; })` is a pointer's size; audit9 D1)
            items = (e.get("body") or {}).get("items") or []
            last = items[-1] if items else None
            while last is not None and last.get("type") == "LabeledStatement":     # (ValueStmt::getExprStmt)
                last = last.get("body")
            if last is None or last.get("type") != "ExpressionStatement" or last.get("expression") is None:
                return ("void", ()), []
            # (audit9 N: with the names declared in it - its locals, typedefs and tags)
            with self._scope_of(e.get("body") or {}) as ok:
                return self._decayed(self.type_of(last["expression"], depth + 1)) if ok else None
        return None

    def _shuffled_type(self, arguments, depth):
        """The type of `__builtin_shufflevector(a, b, i...)` (Sema::SemaBuiltinShuffleVector): a vector of the
        element type of ``a`` with as many elements as indices (with two arguments, as many as the mask ``b``) -
        audit9 N: `sizeof` of it is a constant."""
        vectors = getattr(self.b, "vector_types", None)
        if vectors is None:
            return None
        shapes = []
        for argument in arguments[:2]:
            typed = self.type_of(argument, depth + 1)
            resolved = self.resolve(typed) if typed is not None and typed[0] is not None else None
            if resolved is None or resolved[0][1] or resolved[0][0] not in vectors:
                return None
            shapes.append(vectors[resolved[0][0]])
        words, size = shapes[0]
        element = self.scalar_layout(words)
        if element is None or not element[0]:
            return None
        if len(arguments) == 2:
            mask = self.scalar_layout(shapes[1][0])
            if mask is None or not mask[0]:
                return None
            count = shapes[1][1] // mask[0]
        else:
            count = len(arguments) - 2
        key = f"__vector_size_{element[0] * count}_{words.replace(' ', '_')}"
        vectors.setdefault(key, (words, element[0] * count))
        return (key, ()), []

    def _decayed(self, typed):
        """(ctype, dims) after lvalue conversion: an array as a pointer to its element, a function as a pointer."""
        if typed is None or typed[0] is None:
            return typed
        resolved = self.resolve(typed)
        if resolved is None:
            return typed
        ct, dims = resolved
        if ct[1][:1] == (ARR,):
            return (ct[0], (PTR,) + ct[1][1:]), []
        if ct[1][:1] == (FUN,):
            return (ct[0], (PTR,) + ct[1]), []
        return typed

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
                promoted = _promote(Int(0, *found))
                return (self.int_name(promoted.bits, promoted.signed), ()), []
        if not ct[1] and isinstance(ct[0], int) and self.b.nodes[ct[0]].get("category") == "enum":
            fixed = getattr(self.b, "enum_fixed", {}).get(ct[0])
            found = self.int_type(fixed) if fixed else None
            if found is not None:           # (a fixed enumeration promotes as its underlying type)
                promoted = _promote(Int(0, *found))
                return (self.int_name(promoted.bits, promoted.signed), ()), []
            return ("int", ()), []
        if not ct[1] and ct[0] == "__fp16":
            return ("float", ()), []        # (UsualUnaryConversions: __fp16 is promoted to float)
        return ct, []

    # -- values ---------------------------------------------------------------------------------------------------------
    def number(self, raw):
        """An integer literal with its C type (C17 6.4.4.1), or a float, or None."""
        found = self.integer_literal(raw)
        return self.floating_literal(raw) if found is None else found[0]

    def integer_literal(self, raw):
        """(Int, the name of its type) of an integer literal (C17 6.4.4.1, the target's widths: `1LL` is long
        long, `2147483648` long on LP64 and long long on ILP32), or None for a floating literal.  A decimal
        literal no signed type holds is unsigned long long (Clang: "interpreting as unsigned")."""
        text = raw.lower()
        m = re.fullmatch(r"(0x[0-9a-f]+|0b[01]+|0[0-7]*|[1-9][0-9]*)(u?)(l{0,2})(u?)", text)
        if m is None:
            return None
        digits = m.group(1)
        value = int(digits, 16 if digits.startswith("0x") else 2 if digits.startswith("0b") else
                    8 if digits.startswith("0") and len(digits) > 1 else 10)
        unsigned = bool(m.group(2) or m.group(4))
        longs = len(m.group(3))
        decimal = not digits.startswith("0") or digits == "0"
        candidates = []
        for name, rank in (("int", 0), ("long", 1), ("long long", 2)):
            if rank < longs:
                continue
            bits = self.layout[name][0] * 8
            if not unsigned:
                candidates.append((bits, True, name))
            if unsigned or not decimal:
                candidates.append((bits, False, "unsigned " + name))
        for bits, signed, name in candidates:
            if value < (1 << (bits - 1 if signed else bits)):
                return Int(value, bits, signed), name
        ll_bits = self.layout["long long"][0] * 8
        if value < (1 << ll_bits):
            return Int(value, ll_bits, False), "unsigned long long"
        return Int(value, 128, False), "unsigned __int128"      # (too large: an error of the lexer, wrapped)

    def int_name(self, bits, signed):
        """The name of the integer type of ``bits`` / ``signed`` on the target (the lowest rank of that width:
        64 bits is long on LP64, long long on ILP32)."""
        for name in ("int", "long", "long long"):
            if self.layout[name][0] * 8 == bits:
                return name if signed else "unsigned " + name
        name = {8: "char", 16: "short", 128: "__int128"}.get(bits, "int")
        return name if signed else "unsigned " + name

    def size_type(self):
        """size_t of the target (Clang's SizeType on Linux): unsigned int where int is as wide as a pointer (ILP32:
        32-bit ARM), else unsigned long (LP64)."""
        return "unsigned int" if self.layout["int"][0] == self.layout["pointer"][0] else "unsigned long"

    def ptrdiff_type(self):
        """ptrdiff_t of the target: int on ILP32, else long."""
        return "int" if self.layout["int"][0] == self.layout["pointer"][0] else "long"

    def wchar_type(self):
        """wchar_t of the target (profile "types": wchar_signed): int, or unsigned int (ARM, AArch64)."""
        return "int" if self.wchar_signed else "unsigned int"

    def float_format(self, words):
        """The format (c_float) of a floating type named by its words on the target, or None."""
        target = self.b.builtin_target() if hasattr(self.b, "builtin_target") else "x86"
        return F.fmt_of_words(words, target)

    def floating_literal(self, raw):
        """A floating constant (C17 6.4.4.2) rounded to its type, correctly (APFloat::convertFromString): no
        suffix double, f float, l long double (the target's format), q (GNU) __float128 (binary128 on every target:
        Clang types `1.0q` __float128 even where the type name is not supported); a GNU imaginary constant (`i` / `j`
        suffix) is a complex value with a zero real part.  None if it does not read."""
        text, suffix, imaginary = raw, "", False
        hexadecimal = raw[:2].lower() == "0x"
        half = raw[-3:].lower() == "f16" and (not hexadecimal or "p" in raw.lower())
        if half:                # (the f16 suffix: _Float16)
            text = raw[:-3]
        while text and (text[-1] in "iIjJ" or (text[-1] in "fFlLqQ" and (not hexadecimal or "p" in text.lower()))):
            if text[-1] in "iIjJ":
                imaginary = True
            else:
                suffix += text[-1].lower()
            text = text[:-1]
        if imaginary and re.fullmatch(r"(0x[0-9a-fA-F]+|0b[01]+|0[0-7]*|[1-9][0-9]*)", text) and not suffix:
            found = self.number(text)
            return Cx(Int(0, found.bits, found.signed), found) if isinstance(found, Int) else None
        fmt = "half" if half else "single" if "f" in suffix else self.float_format("long double") if "l" in suffix else \
            "quad" if "q" in suffix else "double"
        found = F.literal(text, fmt)
        if found is None:
            return None
        return Cx(F.convert(0, fmt), found) if imaginary else found

    def value(self, e):
        """The int value of a constant expression, or None."""
        found = self.evaluate(e)
        return found.value if isinstance(found, Int) else None

    def ice_value(self, e):
        """The value of an integer constant expression, whatever is being folded (the condition of
        `__builtin_choose_expr`), or None."""
        saved = self.folding, self.notes, self.hard, self.side_effect
        self.folding = False
        try:
            found = self.evaluate(e)
        finally:
            self.folding, self.notes, self.hard, self.side_effect = saved
        return found.value if isinstance(found, Int) else None

    def type_name_typed(self, type_name):
        """(ctype, dims) of a type name, the lengths of a `typeof` base type included (`typeof(int[3])`,
        `typeof((int[]){1, 2})`)."""
        b = self.b
        info = b.specs(type_name["specifiers"])
        _, chain = b.chain(type_name["declarator"])
        base = info["base"]
        found = b.type_name_attributes(type_name) if hasattr(b, "type_name_attributes") else []
        if found:
            typed = []                  # (its errors are those of the type name, where it is built)
            b.hold(lambda: typed.append(b.typed_by_attributes(base, found, [], 0, info.get("words", ""))))
            base = typed[0] or base
        ct = (base[0], b.derivs(chain) + base[1])
        dims = b.full_dims(chain, info) if hasattr(b, "full_dims") else b.array_dims(chain)
        return ct, dims

    # -- compound literals ---------------------------------------------------------------------------------------
    def literal_type(self, e):
        """(ctype, dims) of a compound literal: an array of unknown size gets its length from the initializer
        (C17 6.7.9p22, as for a declared array: `(char[]){"abc"}` is char[4], `(int[]){[9] = 1}` int[10])."""
        b = self.b
        if hasattr(b, "plain_initializer"):
            b.plain_initializer(e)
        ct = b.type_name(e["target"])
        dims = list(b.array_dims(b.chain(e["target"]["declarator"])[1]))
        if ct is None:
            return None
        resolved = self.resolve((ct, dims))
        if resolved is None or resolved[0] is None or resolved[0][1][:1] != (ARR,):
            return ct, dims
        rct, rdims = resolved
        if rdims and rdims[0] is None:
            length = self.list_length(e.get("elements") or [], rct, rdims)
            if length is None:
                return ct, dims
            if dims and dims[0] is None:
                return ct, [length] + dims[1:]
            return rct, [length] + list(rdims[1:])
        return ct, dims

    def list_length(self, elements, ct, dims):
        """The length an array of unknown size gets from a brace-enclosed initializer: one past the largest index
        its items (designators and brace elision followed, as the builder's walk_list) initialize; None when a
        type on the way is not known."""
        b = self.b
        if not hasattr(b, "shape"):
            return None
        shape = b.shape(ct, dims)
        if shape is None or shape[0] != "array":
            return None
        if elements and elements[0]["type"] == "StringLiteral" and b.is_char_array(shape, elements[0]):
            return _string_length(elements[0]["parts"])
        top = -1
        stack = [[shape, 0]]
        try:
            for element in elements:
                if element["type"] == "DesignatedInitializer":
                    stacks = b.designate(shape, element["designators"])
                    if not stacks:
                        return None
                    for designated in stacks:
                        top = max(top, designated[0][1])
                    stack = stacks[-1]
                    if not self._place_length(stack, b.member(stack[-1]), element["value"]):
                        return None
                    continue
                if not b.advance(stack):
                    break                   # (an excess item)
                top = max(top, stack[0][1])
                if not self._place_length(stack, b.member(stack[-1]), element):
                    return None
        except Exception as error:          # (_UnknownShape of the builder: a type not known)
            if type(error).__name__ == "_UnknownShape":
                return None
            raise
        return top + 1

    def _place_length(self, stack, target, element):
        """The builder's place() without its graph: ``element`` initializes ``target`` (brace elision goes into
        a subaggregate the item does not have the type of); False when a type is not known."""
        b = self.b
        if target is None:
            return False
        kind = element["type"]
        if kind == "InitializerList" or (kind == "StringLiteral" and b.is_char_array(target, element)):
            b.consumed(stack)
            return True
        if target[0] != "scalar":
            typed = self.type_of(element)
            if typed is not None and typed[0] is not None and b.same_aggregate(typed[0], target):
                b.consumed(stack)
                return True
            while target[0] != "scalar" and not (kind == "StringLiteral" and b.is_char_array(target, element)):
                if b.frame_length(target) <= 0:
                    return False            # (an error of the builder's place: no elements to go on to)
                stack.append([target, 0])
                if not b.advance(stack):
                    return False
                target = b.member(stack[-1])
                if target is None:
                    return False
        b.consumed(stack)
        return True

    # -- folding: Clang's evaluator outside an integer constant expression ----------------------------------------
    def fold(self, e, constant=False, opaque=False):
        """(value, side effects?): the value Clang's evaluator folds ``e`` to (Int, float, Ptr, or a const
        aggregate's list / dict; None when it cannot), and whether an operand was evaluated only for its side
        effects (a comma's left operand it cannot fold: Expr::EvalStatus::HasSideEffects).  ``constant``: in a
        constant context (EvalInfo::InConstantContext: the fold of an integer constant expression, Sema's
        VerifyIntegerConstantExpression; not the CFG's conditions).  ``self.last_notes`` are then Clang's notes
        (see _ff)."""
        if e is None:
            return None, False
        saved = self.folding, self.side_effect, self.constant_context, self.notes, self.hard, self.ub, self.fold_root
        self.folding, self.side_effect, self.constant_context, self.notes, self.hard = True, False, constant, [], False
        self.ub = False
        self.fold_root = None if opaque else e     # (``opaque``: under an OpaqueValueExpr, audit9 N)
        try:
            found = self.evaluate(e)
            self.last_notes, self.last_ub = self.notes, self.ub
            return found, self.side_effect
        finally:
            self.folding, self.side_effect, self.constant_context, self.notes, self.hard, self.ub, self.fold_root = saved

    def fold_value(self, e):
        """Expr::EvaluateKnownConstInt of an expression Clang accepts as a folded constant (a case value, an
        enumerator, a bit-field width, a static assertion: GNU folding): an int, or None."""
        found, _ = self.fold(e, constant=True)
        return found.value if isinstance(found, Int) else None

    def fold_condition(self, e):
        """The value of a static assertion's condition (folded in a constant context, without side effects): an
        integer's value, the truth (0 / 1) of a floating or pointer one — Clang converts it to bool — or None."""
        found, effects = self.fold(e, constant=True)
        if effects:
            return None
        if isinstance(found, Int):
            return found.value
        if isinstance(found, (float, Ptr)):
            return int(bool(found.truth() if isinstance(found, Ptr) else found))
        return None

    def fold_int(self, e, constant=False):
        """Expr::EvaluateAsInt: an int folded without side effects, or None."""
        found, effects = self.fold(e, constant)
        return found.value if isinstance(found, Int) and not effects else None

    # -- Clang's notes (EvalInfo::FFDiag / CCEDiag): where VerifyIntegerConstantExpression reports ----------------
    def _ff(self, kind, e):
        """A failure note (FFDiag) at ``e``: "sub" (note_invalid_subexpr_in_const_expr, at e's getExprLoc), "read"
        (the same note for the read of the lvalue ``e``: at its start, parentheses included — the lvalue-to-rvalue
        conversion's place) or "other" (another note: Clang then reports at the start of the expression).  It replaces a CCEDiag note and
        is kept against later ones."""
        if not self.folding or (self.notes and self.hard):
            return
        bounds = self.arg_bounds[-1] if self.arg_bounds and kind == "read" else None
        self.notes, self.hard = [(kind, e, bounds) if bounds else (kind, e)], True

    def _cce(self, kind, e):
        """A note that the expression is not a core constant expression (CCEDiag): kept only as the first note."""
        if self.folding and not self.notes:
            self.notes = [(kind, e)]

    def decided_by_right(self, e, op, depth):
        """`X && Y` / `X || Y` whose left operand does not fold (audit9): outside a constant context — the CFG's
        EvaluateAsBooleanCondition, EvaluateAsInt — ExprConstant's VisitBinOpLHSOnly notes a side effect of X
        (noteSideEffect) and goes on, and VisitBinOp lets the right one decide `X && 0` -> 0, `X || 1` -> 1;
        else None."""
        if self.constant_context:
            return None
        # (audit9 N, checked against clang's DumpCFG: there the end of a scope of a statement expression in the right
        # operand does not fail after a side effect - `(p || ({ c(); 1 ?: 0; })) + 0` is true; `({ c(); 1 ?: 0; })`
        # alone, the right of `0 || …`, or `if ((p || ({ c(); 1 ?: 0; })))` (the `||` is the whole condition) is
        # not folded; see _full)
        lenient = e is not self.fold_root     # (not when the `&&` / `||` is the whole expression folded)
        self.cleanups_ignored += lenient
        try:
            truth = _truth(self.evaluate(e["right"], depth + 1))
        finally:
            self.cleanups_ignored -= lenient
        if truth is None or truth != (op == "||"):
            return None
        self.side_effect = True
        return Int(int(truth))

    def fold_truth(self, e, opaque=False):
        """Expr::EvaluateAsBooleanCondition: True / False, or None.  (The address of an automatic object is not a
        constant: CheckConstantExpression.)  ``opaque``: ``e`` is the source of an OpaqueValueExpr (the condition of
        GNU `a ?: b`)."""
        found, _ = self.fold(e, opaque=opaque)
        if isinstance(found, Ptr) and not found.is_global():
            return None
        return _truth(found)

    def fold_object_value(self, node):
        """An identifier's folded value: a function's address, an array's address, the value of a const object."""
        b = self.b
        data = b.nodes[node]
        if data["kind"] == M.FUNC:
            return Ptr(("func", node))
        if data["kind"] != M.VAR or data.get("role") not in ("global", "local", "param"):
            return None
        typed = self.resolve((b.ctype.get(node), list(b.var_dims.get(node) or [])))
        if typed is not None and typed[0] is not None and typed[0][1][:1] == (ARR,):
            return Ptr(("var", node, _static_storage(data)), (0,))          # (the array decays)
        return b.const_fold.get(node)

    def address(self, e, depth=0):
        """The folded address of the lvalue ``e`` (operand of `&`; Clang's LValueExprEvaluator), or None."""
        if depth > 200:
            return None
        b = self.b
        kind = e["type"]
        if kind == "Identifier":
            found = b.lookup(e["name"])
            if found is None:
                return None
            data = b.nodes[found]
            if data["kind"] == M.FUNC:
                return Ptr(("func", found))
            if data["kind"] == M.VAR and data.get("role") in ("global", "local", "param"):
                return Ptr(("var", found, _static_storage(data)))
            return None
        if kind == "StringLiteral":
            return Ptr(("str", self.string_units(e["parts"]), e))
        if kind == "CompoundLiteral":
            # (Clang's LValueExprEvaluator::VisitCompoundLiteralExpr: the literal is the base; one at file scope
            # has static storage)
            return Ptr(("cl", e, b.fn is None))
        if kind == "SubscriptExpression":
            base = self.evaluate(e["base"], depth + 1)
            if base is None:
                return None
            index = self.evaluate(e["index"], depth + 1)
            if isinstance(index, Ptr):
                base, index = index, base
            if not isinstance(base, Ptr) or not isinstance(index, Int):
                return None
            return self.adjust(base, index.value, self.type_of(e))
        if kind == "MemberExpression":
            base = self.address(e["base"], depth + 1) if e["operator"] == "." else self.evaluate(e["base"], depth + 1)
            if not isinstance(base, Ptr):
                return None
            found = None
            inner = self.type_of(e["base"])
            if inner is not None:
                ct = inner[0] if e["operator"] == "." else b.deref(inner[0])
                struct = b.struct_of(ct) if ct is not None else None
                found = self.member_offset(struct, e["member"]) if struct is not None else None
            nbytes = base.nbytes + found[0] if found is not None and base.nbytes is not None else None
            path = base.path + (e["member"],) if base.path is not None else None
            return Ptr(base.base, path, nbytes)
        if kind == "UnaryExpression" and e["operator"] == "*":
            found = self.evaluate(e["operand"], depth + 1)
            return found if isinstance(found, Ptr) and not found.as_int else None
        if kind == "UnaryExpression" and e["operator"] == "__extension__":
            return self.address(e["operand"], depth + 1)
        return None

    # -- pointers: Clang's LValue arithmetic ------------------------------------------------------------------
    def object_size(self, typed):
        """The size in bytes of a type (ct, dims) for pointer arithmetic (HandleSizeof: void and functions are
        1), or None."""
        if typed is None:
            return None
        resolved = self.resolve(typed)
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if ct[1][:1] == (FUN,):
            return 1
        found = self.size_align(ct, dims)
        return None if found is None else found[0]

    def pointee(self, e):
        """(ct, dims) of what the pointer value of expression ``e`` points at (an array decays to its first
        element, a function designator to the function), or None."""
        typed = self.type_of(e)
        resolved = self.resolve(typed) if typed is not None else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if ct[1][:1] == (PTR,):
            # (the lengths of a pointed-to array are in the full type only: `(int (*)[10])0 + 2` steps 40 bytes;
            # audit9 D1)
            found = (ct[0], ct[1][1:]), []
            leading = next((i for i, d in enumerate(ct[1][1:]) if d != ARR), len(ct[1]) - 1)
            t = self.b.value_ft(e) if leading and hasattr(self.b, "value_ft") else None
            return self._lengths_from_ft(found, leading, t[1]) if t is not None and t[0] == "p" else found
        if ct[1][:1] == (ARR,):
            return (ct[0], ct[1][1:]), list(dims[1:])
        if ct[1][:1] == (FUN,):
            return ct, []
        return None

    def base_type(self, base):
        """(ct, dims) of the object a pointer's base is (getType(LValueBase)), or None."""
        b = self.b
        if base is None:
            return None
        if base[0] == "var":
            return b.ctype.get(base[1]), list(b.var_dims.get(base[1], [])) + list(
                getattr(b, "extra_dims", {}).get(base[1], ()))
        if base[0] == "str":
            bits = base[1][0].bits if base[1] else 8
            name = {8: "char", 16: "unsigned short", 32: "int"}.get(bits, "char")
            return (name, (ARR,)), [len(base[1])]
        if base[0] == "cl":
            return self.type_of(base[1])
        if base[0] == "func":
            return b.ctype.get(base[1]), []
        return None

    def complete_size(self, base):
        """The size of a pointer's base object: an int, "incomplete" (an array without a length, a struct not
        defined), or None when Orion does not know it."""
        typed = self.base_type(base)
        resolved = self.resolve(typed) if typed is not None and typed[0] is not None else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if ct[1][:1] == (FUN,):
            return 0                    # (getTypeInfo of a function type: width 0)
        if ct[1][:1] == (ARR,) and (not dims or dims[0] is None):
            return "incomplete"
        if not ct[1]:
            struct = self.b.struct_of(ct)
            if struct is not None and not self.b.nodes[struct].get("is_complete", True):
                return "incomplete"
        found = self.size_align(ct, dims)
        return None if found is None else found[0]

    def path_bound(self, pointer):
        """The length of the array whose element the last entry of a pointer's designator indexes, or None."""
        path = pointer.path
        if pointer.base is None or not path:
            return None
        if pointer.base[0] == "str":
            return len(pointer.base[1]) if len(path) == 1 else None
        typed = self.base_type(pointer.base)
        b = self.b
        for entry in path[:-1]:
            resolved = self.resolve(typed) if typed is not None and typed[0] is not None else None
            if resolved is None or resolved[0] is None:
                return None
            ct, dims = resolved
            if isinstance(entry, int):
                if ct[1][:1] != (ARR,):
                    return None
                typed = (ct[0], ct[1][1:]), list(dims[1:])
            else:
                struct = b.struct_of(ct)
                field = b.find_field(struct, entry) if struct is not None else None
                if field is None:
                    return None
                typed = b.ctype.get(field), list(b.var_dims.get(field, []))
        resolved = self.resolve(typed) if typed is not None and typed[0] is not None else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if ct[1][:1] != (ARR,):
            return None
        return dims[0] if dims and isinstance(dims[0], int) else None

    def adjust(self, pointer, count, element):
        """``pointer + count`` elements of the type ``element`` (HandleLValueArrayAdjustment: the offset grows by
        count * sizeof element; an index out of the array, past one-past-the-end, makes the designator invalid)."""
        size = self.object_size(element)
        nbytes = pointer.nbytes + count * size if pointer.nbytes is not None and size is not None else None
        path = pointer.path
        if path is not None and count:
            if path and isinstance(path[-1], int):
                index = path[-1] + count
                bound = self.path_bound(pointer)
                path = path[:-1] + (index,) if index >= 0 and (bound is None or index <= bound) else None
            elif path and path[-1] == ONE_PAST:
                path = path[:-1] if count == -1 else None
            else:
                path = path + (ONE_PAST,) if count == 1 else None
        return Ptr(pointer.base, path, nbytes, pointer.as_int)

    @staticmethod
    def decay(pointer):
        """An array lvalue converted to a pointer to its first element (CK_ArrayToPointerDecay)."""
        if not isinstance(pointer, Ptr):
            return None
        return Ptr(pointer.base, None if pointer.path is None else pointer.path + (0,), pointer.nbytes,
                   pointer.as_int)

    def one_past_end(self, pointer):
        """isOnePastTheEndOfCompleteObject; None when not known."""
        if pointer.base is None:
            return False
        path = pointer.path
        if path is not None:
            past = bool(path) and (path[-1] == ONE_PAST or (isinstance(path[-1], int)
                                                           and path[-1] == self.path_bound(pointer)))
            if not past:
                return False
        size = self.complete_size(pointer.base)
        if size == "incomplete":
            return True
        if size is None or pointer.nbytes is None:
            return None
        return pointer.nbytes == size

    def zero_sized(self, pointer):
        """isZeroSized: an object of array type without a length or of length 0."""
        if pointer.base is None or pointer.base[0] != "var":
            return False
        typed = self.base_type(pointer.base)
        resolved = self.resolve(typed) if typed is not None and typed[0] is not None else None
        if resolved is None or resolved[0] is None or resolved[0][1][:1] != (ARR,):
            return False
        size = self.complete_size(pointer.base)
        return size == "incomplete" or size == 0

    def weak(self, pointer):
        """IsWeakLValue: the base is a declaration marked weak."""
        if pointer.base is None or pointer.base[0] not in ("var", "func"):
            return False
        data = self.b.nodes[pointer.base[1]]
        names = set(data.get("attributes") or ())
        return bool(data.get("weak")) or bool(names & {"weak", "weakref", "weak_import"})

    def pointer_operation(self, e, op, left, right):
        """A binary operator with a pointer operand (ExprConstant.cpp: PointerExprEvaluator::VisitBinaryOperator,
        pointer subtraction and EvaluateComparisonBinaryOperator; for a pointer cast to an integer,
        DataRecursiveIntBinOpEvaluator::VisitBinOp), or None (with Clang's note)."""
        if (isinstance(left, Ptr) and left.as_int) or (isinstance(right, Ptr) and right.as_int):
            if op in ("+", "-") and isinstance(left, Ptr) and isinstance(right, Int):
                nbytes = None if left.nbytes is None else left.nbytes + (right.value if op == "+" else -right.value)
                return Ptr(left.base, None, nbytes, True)
            if op == "+" and isinstance(left, Int) and isinstance(right, Ptr):
                return Ptr(right.base, None, None if right.nbytes is None else right.nbytes + left.value, True)
            if op == "-" and isinstance(left, Ptr) and isinstance(right, Ptr):
                self._ff("other", e)            # (only `&&a - &&b` of labels: Clang fails without a note)
                return None
            self._ff("sub", e)
            return None
        if op in ("+", "-") and isinstance(left, Ptr) and isinstance(right, Int):
            return self.adjust(left, -right.value if op == "-" else right.value, self.pointee(e["left"]))
        if op == "+" and isinstance(left, Int) and isinstance(right, Ptr):
            return self.adjust(right, left.value, self.pointee(e["right"]))
        left = Ptr.integer(left.value) if isinstance(left, Int) else left        # (a null pointer constant)
        right = Ptr.integer(right.value) if isinstance(right, Int) else right
        if not isinstance(left, Ptr) or not isinstance(right, Ptr):
            return None
        pbits = self.layout["pointer"][0] * 8
        if op == "-":
            if not _same_base(left, right):
                self._ff("sub", e)
                return None
            size = self.object_size(self.pointee(e["left"]))
            if left.nbytes is None or right.nbytes is None or size is None:
                return None
            if size == 0:
                self._ff("other", e)
                return None
            diff = left.nbytes - right.nbytes
            return Int((abs(diff) // size) * (1 if diff >= 0 else -1), pbits, True)
        if op not in ("==", "!=", "<", ">", "<=", ">="):
            return None
        equality = op in ("==", "!=")
        if not _same_base(left, right):
            if not equality:
                self._ff("other", e)            # (note_constexpr_pointer_comparison_unspecified)
                return None
            if (left.base is None and left.nbytes) or (right.base is None and right.nbytes):
                self._ff("other", e)            # (an integer made a pointer against an object)
                return None
            literal = ("str", "cl")
            if left.base is not None and right.base is not None and (left.base[0] in literal
                                                                       or right.base[0] in literal):
                self._ff("other", e)            # (two literals: may share their storage)
                return None
            if self.weak(left) or self.weak(right):
                self._ff("other", e)
                return None
            for one, other in ((left, right), (right, left)):
                if one.base is not None and one.nbytes == 0:
                    past = self.one_past_end(other)
                    if past is None:
                        return None
                    if past:
                        self._ff("other", e)    # (the start of one object, one past the end of another)
                        return None
            if (right.base is not None and self.zero_sized(left)) or (left.base is not None
                                                                       and self.zero_sized(right)):
                self._ff("other", e)
                return None
            return Int(int(op == "!="))
        if left.nbytes is None or right.nbytes is None:
            return None
        mask = (1 << pbits) - 1
        lv, rv = left.nbytes & mask, right.nbytes & mask
        if left.base is not None and not equality:
            # (a relational comparison is only within the object: its size bounds the offsets)
            size = self.complete_size(left.base)
            if size is None:
                return None
            if size == "incomplete" or lv > size or rv > size:
                self._ff("sub", e)
                return None
        return Int(int({"==": lv == rv, "!=": lv != rv, "<": lv < rv, ">": lv > rv, "<=": lv <= rv,
                        ">=": lv >= rv}[op]))

    def cast_pointer(self, e, ct, inner):
        """A cast to a pointer type or of a pointer (folding: PointerExprEvaluator::VisitCastExpr,
        IntExprEvaluator's CK_PointerToIntegral / CK_IntegralCast of an address)."""
        if ct[1][:1] == (PTR,):
            if isinstance(inner, Int):
                return Ptr.integer(inner.value & ((1 << self.layout["pointer"][0] * 8) - 1))
            if not isinstance(inner, Ptr):
                return None
            if inner.as_int:
                return Ptr(inner.base, None, inner.nbytes)      # (an integer holding an address, made a pointer)
            if inner.path is None:
                return inner
            target = self.resolve(((ct[0], ct[1][1:]), []))
            if target is not None and target[0] is not None and not target[0][1] and isinstance(target[0][0], str) \
                    and target[0][0].split() == ["void"]:
                return inner                    # (to void *: the designator stays)
            source = self.pointee(e["operand"])
            b = self.b
            if source is None or target is None or target[0] is None:
                return inner
            same = b.canonical_type(source[0], source[1]) if source[0] is not None else None
            other = b.canonical_type(target[0], [])
            if same is not None and other is not None and same[:2] == other[:2]:
                return inner                    # (the same pointee: CK_NoOp)
            return Ptr(inner.base, None, inner.nbytes)          # (CK_BitCast: the designator is invalid)
        if not isinstance(inner, Ptr):
            return None
        base = ct[0]
        if isinstance(base, str) and "_Bool" in base.split() and not ct[1]:
            truth = _truth(inner)
            return None if truth is None else Int(int(truth), 8, False)
        found = self.int_type(base) if isinstance(base, str) and not ct[1] else None
        if found is None and not ct[1] and isinstance(base, int) and self.b.nodes[base].get("category") == "enum":
            found = (32, True)
        if found is None:
            if inner.as_int and isinstance(base, str) and not ct[1] and self.float_format(base) is not None:
                self._ff("sub", e["operand"])   # (EvaluateInteger: an address in an integer, converted to floating)
            return None
        bits, signed = found
        pbits = self.layout["pointer"][0] * 8
        if inner.as_int:
            if bits == pbits:
                return inner
            self._ff("other", e)                # (CK_IntegralCast of an address: lossless only; no note of its own)
            return None
        if inner.base is None:
            return Int(inner.nbytes, bits, signed) if inner.nbytes is not None else None
        if bits != pbits:
            self._ff("sub", e)                  # (an address in a narrower integer)
            return None
        return Ptr(inner.base, None, inner.nbytes, True)

    def read(self, pointer, at=None):
        """The value at a folded pointer (handleLValueToRValueConversion): an element of a string literal, of a
        const object or of a compound literal, or None.  ``at``: the expression read, for Clang's note."""
        if not isinstance(pointer, Ptr) or pointer.as_int or pointer.path is None or pointer.base is None:
            return None
        path = pointer.path
        base = pointer.base
        if base[0] == "str":
            if len(path) != 1 or not isinstance(path[0], int):
                return None
            units = base[1]
            return units[path[0]] if 0 <= path[0] < len(units) else None
        if base[0] == "var":
            value = self.b.const_fold.get(base[1])
            if value is None:
                self._ff("read", at)            # (a read of an object that is not a constant)
                return None
        elif base[0] == "cl":
            value = self.literal_value(base[1], whole=not path)
            if value is None:
                return None
        else:
            return None
        for entry in path:
            if isinstance(entry, int) and isinstance(value, list):
                if not 0 <= entry < len(value):
                    return None
                value = value[entry]
            elif isinstance(entry, str) and entry != ONE_PAST and isinstance(value, dict) and entry in value:
                value = value[entry]
            else:
                return None
        return value

    def literal_value(self, literal, whole=True):
        """The value of a compound literal (its initializer, evaluated when it is read): Clang reads an element of
        an array compound literal only when its type is const (GCC's rule for their lifetime)."""
        b = self.b
        t = b.type_name_ft(literal["target"]) if hasattr(b, "type_name_ft") else None
        if t is not None and t[0] == "a" and not whole:
            from .c_types import quals_of
            if "const" not in quals_of(t) or "volatile" in quals_of(t):
                self._ff("other", literal)
                return None
        typed = self.type_of(literal)
        if typed is None:
            return None
        elements = literal.get("elements") or []
        init = {"type": "InitializerList", "elements": elements}
        resolved = self.resolve(typed) if typed[0] is not None else None
        if resolved is not None and resolved[0] is not None and resolved[0][1][:1] == (ARR,) and len(elements) == 1 \
                and elements[0].get("type") == "StringLiteral":
            init = elements[0]              # (`(char[]){"ab"}`: the braces around a string)
        return self.initial_value(init, typed[0], typed[1])

    def convert(self, value, ct):
        """A folded value converted to the type ``ct`` (a cast, an initializer to its object's type), or None."""
        resolved = self.resolve((ct, [])) if ct is not None else None
        if resolved is None or resolved[0] is None or value is None:
            return None
        ct = resolved[0]
        if ct[1][:1] == (PTR,):
            if isinstance(value, Int):
                return Ptr.integer(value.value & ((1 << self.layout["pointer"][0] * 8) - 1))
            if isinstance(value, Ptr) and value.as_int:
                return Ptr(value.base, None, value.nbytes)
            return value if isinstance(value, Ptr) else None
        if ct[1]:
            return None
        base = ct[0]
        if isinstance(base, int):
            if self.b.nodes[base].get("category") != "enum":
                return None
            bits, signed = self.enum_int(base)
        elif isinstance(base, str):
            words = base.split()
            if "_Bool" in words:
                truth = _truth(value)
                return None if truth is None else Int(int(truth), 8, False)
            found = self.int_type(base)
            if found is None:
                fmt = self.float_format(base)
                if fmt is None:
                    return None
                if isinstance(value, Cx) and "_Complex" not in words:
                    value = value.re
                if "_Complex" in words:
                    return self.to_complex(value, fmt)
                if isinstance(value, Int):
                    return F.convert(value.value, fmt)
                return F.convert(value, fmt) if isinstance(value, float) else None
            bits, signed = found
            if isinstance(value, Cx):
                value = value.re
        else:
            return None
        if isinstance(value, Ptr):
            # (a pointer cast to an integer, CK_PointerToIntegral: Clang keeps an object's address only in an
            # integer as wide as a pointer; an integer made a pointer gives its value back)
            if value.base is None and value.nbytes is not None:
                value = Int(value.nbytes, 64, False)
            elif bits == self.layout["pointer"][0] * 8:
                return value if value.as_int else Ptr(value.base, None, value.nbytes, True)
            else:
                return None
        if isinstance(value, float):
            if not F.fits(value, bits, signed):
                self.ub = True
            return Int(F.to_int(value, bits, signed), bits, signed)
        return Int(value.value, bits, signed) if isinstance(value, Int) else None

    def to_complex(self, value, fmt):
        """A value converted to the complex type of the format ``fmt`` (None: an integer complex)."""
        if isinstance(value, Cx):
            re_, im = value.re, value.im
        else:
            re_, im = value, Int(0)
        parts = []
        for part in (re_, im):
            if isinstance(part, Int):
                part = part.value
            if not isinstance(part, (int, float)):
                return None
            parts.append(F.convert(part, fmt))
        return Cx(*parts)

    def complex_operation(self, op, left, right):
        """A binary operator with a complex operand (ComplexExprEvaluator::VisitBinaryOperator: C11 Annex G
        multiplication and division; `==` / `!=` compare both parts), or None."""
        parts = []
        for x in (left, right):
            if isinstance(x, Cx):
                parts.append((x.re, x.im, False))
            elif isinstance(x, (Int, float)):
                parts.append((x, None, True))
            else:
                return None
        (a, b, lreal), (c, d, rreal) = parts
        floating = [v for v in (a, b, c, d) if isinstance(v, float)]
        if not floating:                    # (a GNU integer complex)
            def iv(v):
                return 0 if v is None else v.value
            a_, b_, c_, d_ = iv(a), iv(b), iv(c), iv(d)
            bits, signed = 32, True
            for v in (a, b, c, d):
                if isinstance(v, Int):
                    bits, signed = _common(Int(0, bits, signed), v)
            if op in ("==", "!="):
                return Int(int((a_ == c_ and b_ == d_) == (op == "==")))
            if op == "+":
                re_, im = a_ + c_, b_ + d_
            elif op == "-":
                re_, im = a_ - c_, b_ - d_
            elif op == "*":
                re_, im = a_ * c_ - b_ * d_, a_ * d_ + b_ * c_
            elif op == "/":
                if c_ == 0 and d_ == 0:
                    return None
                den = c_ * c_ + d_ * d_
                tq = lambda n: abs(n) // abs(den) * (1 if (n >= 0) == (den >= 0) else -1)
                re_, im = tq(a_ * c_ + b_ * d_), tq(b_ * c_ - a_ * d_)
            else:
                return None
            return Cx(Int(re_, bits, signed), Int(im, bits, signed))
        fmt = None
        for v in floating:
            fmt = F.fmt_of(v) if fmt is None or F.RANK[F.fmt_of(v)] > F.RANK[fmt] else fmt
        def ex(v):
            if v is None:
                return F.R("num")
            return F.exact(F.convert(v.value if isinstance(v, Int) else v, fmt))
        a, b, c, d = ex(a), ex(b), ex(c), ex(d)
        if op in ("==", "!="):
            equal = F.compare(a, c) == 0 and F.compare(b, d) == 0
            return Int(int(equal == (op == "==")))
        found = F.complex_binary(op, (a, b), (c, d), lreal, rreal, fmt)
        if found is None:
            return None
        return Cx(F.make(found[0], fmt), F.make(found[1], fmt))

    def vector_shape_of(self, ct):
        """(element ctype, count) of a GNU / ext vector ctype, or None."""
        if not isinstance(ct, tuple) or ct[1] or not isinstance(ct[0], str):
            return None
        found = getattr(self.b, "vector_types", {}).get(ct[0])
        if found is None:
            return None
        element = self.scalar_layout(found[0])
        if element is None or not element[0]:
            return None
        return (found[0], ()), found[1] // element[0]

    def zero_value(self, ct, dims, depth=0):
        """The value of an object of type ``ct`` that its initializer does not mention (C17 6.7.9p21: a union's
        first named member; the members of an anonymous structure or union are among those of the enclosing one,
        as Clang reads them by name)."""
        resolved = self.resolve((ct, list(dims or []))) if ct is not None and depth < 32 else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        vector = self.vector_shape_of(ct)
        if vector is not None:
            element = self.zero_value(vector[0], [], depth + 1)
            return None if element is None else [element] * vector[1]
        if ct[1][:1] == (ARR,):
            if not dims or not isinstance(dims[0], int) or dims[0] > _LONGEST:
                return None
            element = self.zero_value((ct[0], ct[1][1:]), dims[1:], depth + 1)
            return None if element is None else [element] * dims[0]
        struct = self.b.struct_of(ct)
        if struct is not None:
            fields = list(self.b.fields.get(struct, ()))
            if self.b.nodes[struct].get("category") == "union":
                fields = fields[:1]
            out = {}
            for name, field in fields:
                value = self.zero_value(self.b.ctype.get(field), self.b.var_dims.get(field, []), depth + 1)
                if value is None or (name is None and not isinstance(value, dict)):
                    return None
                if name is None:
                    out.update(value)
                else:
                    out[name] = value
            return out
        return self.convert(Int(0), ct)

    def initial_value(self, init, ct, dims, depth=0):
        """The value Clang's evaluator gives an object of type ``ct`` (array lengths ``dims``) from its initializer
        (VarDecl::evaluateValue): Int / float / Ptr, a list (array) or a dict (structure, union: its active member)
        of them; None when any part is not a constant.  A brace-enclosed list is placed as Clang's InitListChecker
        places it (audit9 D2): brace elision, designators of any depth (`.b.a`, `.arr[1].s`, GNU ranges), a union's
        one member (the last designated), unnamed bit-fields skipped, excess elements dropped; a bit-field keeps
        its width (bitfield_value)."""
        resolved = self.resolve((ct, list(dims or []))) if ct is not None and depth < 32 else None
        if resolved is None or resolved[0] is None or init is None:
            return None
        ct, dims = resolved
        kind = init["type"]
        if ct[1][:1] == (ARR,):
            if kind == "StringLiteral":
                element = (ct[0], ct[1][1:])
                items = [self.convert(unit, element) for unit in self.string_units(init["parts"])]
                if any(item is None for item in items):
                    return None
                length = dims[0] if dims and isinstance(dims[0], int) else len(items)
                if length > _LONGEST:
                    return None
                items = items[:length]
                if len(items) < length:
                    zero = self.zero_value(element, dims[1:], depth + 1)
                    if zero is None:
                        return None
                    items += [zero] * (length - len(items))
                return items
            if kind != "InitializerList":
                return None
            elements = init["elements"]
            if elements and elements[0].get("type") == "StringLiteral" and hasattr(self.b, "is_char_array") \
                    and self.b.is_char_array(self.b.shape(ct, dims), elements[0]):
                return self.initial_value(elements[0], ct, dims, depth + 1)    # (`{ "ab" }`: the braces)
            return self._list_value(init, ct, dims, depth)
        if self.vector_shape_of(ct) is not None:
            # (a vector: its elements, as an array's - audit9 U QO; or those of a vector expression, 12.22.17 F2)
            if kind == "InitializerList":
                return self._list_value(init, ct, dims, depth)
            found, effects = self.fold(init)
            return found if isinstance(found, list) and not effects else None
        struct = self.b.struct_of(ct)
        if struct is not None:
            if kind != "InitializerList":
                found, effects = self.fold(init)        # (`const struct P q = p;`)
                return found if isinstance(found, dict) and not effects else None
            return self._list_value(init, ct, dims, depth)
        if ct[1] and ct[1][0] != PTR:
            return None
        if kind == "InitializerList":
            # a scalar in braces: `const int k = {0};` (the first element; the rest is excess, dropped; `{}`: zero)
            elements = init["elements"]
            if not elements:
                return self.convert(Int(0), ct)
            if elements[0].get("type") == "DesignatedInitializer":
                return None
            return self.initial_value(elements[0], ct, dims, depth + 1)
        found, effects = self.fold(init)
        if effects or (isinstance(found, Ptr) and not found.is_global()):
            return None                 # (EM_ConstantFold stops at a side effect; `&local` is not constant)
        return self.convert(found, ct)

    # -- the semantic form of a brace-enclosed initializer (Clang's InitListChecker), for its value ---------------
    def _aggregate(self, ct, dims, depth):
        """A subobject being initialized: [kind, members, length, slots, notes] - kind "array" / "struct" /
        "union", members [(key, ct, dims, field)] (an array: its element, for every index), slots {index: value or
        a nested aggregate}, notes {index: the expression (a string literal, a structure-typed expression) that
        gave the slot its value whole, "poison": the expression a designator went into the middle of}; None when
        the type is not an aggregate, or not known well enough."""
        resolved = self.resolve((ct, list(dims or []))) if ct is not None and depth < 32 else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        vector = self.vector_shape_of(ct)
        if vector is not None:
            return ["array", ((None, vector[0], [], None),), vector[1], {}, {}]
        if ct[1][:1] == (ARR,):
            length = dims[0] if dims else None
            if length is not None and (not isinstance(length, int) or length > _LONGEST):
                return None
            return ["array", ((None, (ct[0], ct[1][1:]), list(dims[1:]), None),), length, {}, {}]
        struct = self.b.struct_of(ct)
        if struct is None or not self.b.nodes[struct].get("is_complete", True):
            return None
        members = tuple((name, self.b.ctype.get(field), list(self.b.var_dims.get(field, [])), field)
                        for name, field in self.b.fields.get(struct, ()))
        return [self.b.nodes[struct].get("category"), members, len(members), {}, {}]

    @staticmethod
    def _is_aggregate(found):
        return isinstance(found, list) and len(found) == 5 and found[0] in ("array", "struct", "union") \
            and isinstance(found[3], dict)

    @staticmethod
    def _member(agg, index):
        return agg[1][0] if agg[0] == "array" else agg[1][index]

    @staticmethod
    def _frame_length(agg):
        return float("inf") if agg[0] == "array" and agg[2] is None else agg[2]

    def _list_value(self, init, ct, dims, depth):
        agg = self._aggregate(ct, dims, depth)
        if agg is None or not self._fill(agg, init["elements"], depth):
            return None
        return self._finish(agg, depth)

    def _fill(self, agg, elements, depth):
        """Place ``elements`` in the aggregate ``agg``; False when a part cannot be followed."""
        stack = [[agg, 0]]
        absorbs = False
        for x in elements:
            if x.get("type") == "DesignatedInitializer":
                stacks = self._designate(agg, x["designators"], depth)
                if not stacks:
                    return False
                for designated in stacks:               # (a GNU range: each index in turn)
                    if not self._place(designated, x["value"], depth):
                        return False
                stack = stacks[-1]
                # (a designator list that ends in an index, and is not the first designator: InitListChecker
                # checks "the remaining elements within this array subobject" and takes a string literal that
                # follows as the string initializer of the array - which it leaves as it is; audit9 O)
                absorbs = len(x["designators"]) > 1 and x["designators"][-1]["type"] != "FieldDesignator"
                continue
            if absorbs and x.get("type") == "StringLiteral" and self._absorb_string(stack, x):
                absorbs = False
                continue
            absorbs = False
            if not self._advance(stack):
                break           # (an excess element: Clang looks at no more of the list — a designator after it
                                # applies nothing either; audit9 O)
            if not self._place(stack, x, depth):
                return False
        return True

    def _absorb_string(self, stack, string):
        """The string literal ``string`` right after an array designator is the string initializer of the array
        (when its elements are of a character type that fits it): the slot after the designated one holds the
        string - a value that reads as zero - and the array is complete."""
        agg, index = stack[-1]
        if agg[0] != "array":
            return False
        _, ect, edims, _ = agg[1][0]
        length = agg[2]
        dims = [length if length is not None else "?"] + list(edims)
        shape = self.b.shape((ect[0], (ARR,) + tuple(ect[1])), dims)
        if not self.b.is_char_array(shape, string):
            return False
        if length is not None:
            if index < length:
                zero = self.zero_value(ect, edims, 1)
                if zero is None:
                    return False
                self._set(agg, index, zero)
            stack[-1][1] = length
        return True

    def _advance(self, stack):
        while True:
            agg, index = stack[-1]
            if index < self._frame_length(agg):
                return True
            if len(stack) == 1:
                return False
            stack.pop()
            self._consumed(stack)

    @staticmethod
    def _consumed(stack):
        frame = stack[-1]
        frame[1] = frame[0][2] if frame[0][0] == "union" else frame[1] + 1

    @staticmethod
    def _set(agg, index, value, whole=None):
        """``value`` is the initialization of the member ``index``; ``whole``: the expression that gave it
        whole (a string literal, a structure-typed expression: not a list, which a later designator extends)."""
        if agg[0] == "union":
            agg[3].clear()                              # (a union holds the member initialized last)
            for key in [k for k in agg[4] if k != "poison"]:
                del agg[4][key]
        agg[3][index] = value
        if whole is None:
            agg[4].pop(index, None)
        else:
            agg[4][index] = whole

    def _child(self, agg, index, depth):
        """The nested aggregate at ``index`` of ``agg`` to place in (made when it is new), or None."""
        found = agg[3].get(index)
        if self._is_aggregate(found):
            if agg[0] == "union":
                self._set(agg, index, found)
            return found
        whole = agg[4].get(index)
        if found is not None and whole is None:
            return None             # (a value that is not an aggregate's: not followed)
        _, cct, cdims, _ = self._member(agg, index)
        child = self._aggregate(cct, cdims, depth + 1)
        if child is not None:
            self._set(agg, index, child)
            if whole is not None:
                # (a designator into a subobject an expression initialized whole: InitListChecker starts a new
                # list for it, and the expression is no initializer of the object's members - the evaluation
                # fails at it; audit9 O)
                child[4]["poison"] = whole
        return child

    def _designate(self, agg, designators, depth):
        """The frame stacks of a designation from the list's object, one per subobject designated, or None."""
        stacks, currents = [[]], [agg]
        for position, designator in enumerate(designators):
            more = position < len(designators) - 1
            following, nexts = [], []
            for stack, current in zip(stacks, currents):
                if current is None:
                    return None
                if designator["type"] == "FieldDesignator":
                    if current[0] not in ("struct", "union"):
                        return None
                    path = self._member_path(current, designator["name"], depth)
                    if path is None:
                        return None
                    frames = [list(f) for f in stack]
                    for step, index in enumerate(path):
                        frames.append([current, index])
                        if step < len(path) - 1 or more:
                            current = self._child(current, index, depth)
                            if current is None:
                                return None
                    following.append(frames)
                    nexts.append(current)
                    continue
                if current[0] != "array":
                    return None
                first = self.value(designator["index"])
                last = self.value(designator["last"]) if designator.get("last") is not None else first
                if not isinstance(first, int) or not isinstance(last, int) or first < 0 or last < first \
                        or last >= self._frame_length(current):
                    return None
                for index in range(first, last + 1):
                    following.append([list(f) for f in stack] + [[current, index]])
                    nexts.append(self._child(current, index, depth) if more else current)
            stacks, currents = following, nexts
        return stacks

    def _member_path(self, agg, name, depth):
        """Member indices from a struct / union to the member ``name``, through anonymous members."""
        for index, member in enumerate(agg[1]):
            if member[0] == name:
                return [index]
        for index, (key, cct, cdims, _) in enumerate(agg[1]):
            if key is None:
                inner = self._aggregate(cct, cdims, depth + 1)
                if inner is not None and inner[0] in ("struct", "union"):
                    rest = self._member_path(inner, name, depth + 1)
                    if rest is not None:
                        return [index] + rest
        return None

    def _place(self, stack, x, depth):
        """``x`` initializes the current member of ``stack[-1]``; an expression for an aggregate member that is not
        of its type initializes the first scalar inside (brace elision) and the next elements follow it."""
        kind = x.get("type")
        while True:
            agg, index = stack[-1]
            _, cct, cdims, field = self._member(agg, index)
            inner = self._aggregate(cct, cdims, depth + 1)
            whole = None
            if kind == "InitializerList" and inner is not None:
                elements = x["elements"]
                if inner[0] == "array" and elements and elements[0].get("type") == "StringLiteral" \
                        and hasattr(self.b, "is_char_array") \
                        and self.b.is_char_array(self.b.shape(*self.resolve((cct, list(cdims or [])))),
                                                 elements[0]):
                    whole = elements[0]                 # (`{ "ab" }`: the braces around the string)
                else:
                    # a list initializes the member's own list, which a later designator goes into
                    if not self._fill(inner, elements, depth + 1):
                        return False
                    self._set(agg, index, inner)
                    self._consumed(stack)
                    return True
            if whole is not None or kind == "InitializerList" or inner is None \
                    or (kind == "StringLiteral" and inner[0] == "array"):
                value = self.initial_value(x, cct, cdims, depth + 1)
                if value is None:
                    return False
                if whole is None and inner is not None and kind == "StringLiteral":
                    whole = x
                self._set(agg, index, self.bitfield_value(field, value), whole)
                self._consumed(stack)
                return True
            if inner[0] in ("struct", "union"):
                found, effects = self.fold(x)
                if isinstance(found, dict) and not effects:     # (an expression of the member's type: whole)
                    self._set(agg, index, found, x)
                    self._consumed(stack)
                    return True
            child = self._child(agg, index, depth)
            if child is None:
                return False
            stack.append([child, 0])
            if not self._advance(stack) or stack[-1][0] is not child:
                return False            # (an empty aggregate)

    def _finish(self, agg, depth):
        """The value of a placed aggregate: a list / dict, members not initialized zero (C17 6.7.9p21)."""
        kind, members, length, slots = agg[:4]
        if depth > 64:
            return None
        if agg[4].get("poison") is not None:
            self._ff("sub", agg[4]["poison"])
            return None

        def value_of(index):
            found = slots.get(index)
            if self._is_aggregate(found):
                return self._finish(found, depth + 1)
            if found is not None:
                return found
            _, cct, cdims, _ = self._member(agg, index)
            return self.zero_value(cct, cdims, depth + 1)

        if kind == "array":
            if length is None:
                length = max(slots, default=-1) + 1
            items = [value_of(i) for i in range(length)]
            return None if any(item is None for item in items) else items
        if kind == "union":
            indices = sorted(slots) if slots else [0] if members else []
        else:
            indices = range(len(members))
        out = {}
        for i in indices:
            value = value_of(i)
            name = members[i][0]
            if value is None or (name is None and not isinstance(value, dict)):
                return None
            if name is None:
                out.update(value)           # (an anonymous member's members are read by their names)
            else:
                out[name] = value
        return out

    def bitfield_promoted(self, e, value):
        """The value of the member expression ``e`` as the usual conversions see it: a bit-field narrower than int
        is promoted to int (Clang's isPromotableBitField; audit9 D2: `(struct { unsigned a : 3; }){ 7 }.a - 8` is
        -1), one as wide as int to int / unsigned int by its type."""
        if not isinstance(value, Int):
            return value
        inner = self.type_of(e["base"])
        ct = None if inner is None else inner[0] if e["operator"] == "." else self.b.deref(inner[0])
        struct = self.b.struct_of(ct) if ct is not None else None
        field = self.b.find_field(struct, e["member"]) if struct is not None else None
        width = self.b.nodes[field].get("bit_width") if field is not None and self._is_bitfield(field) else None
        int_bits = self.layout["int"][0] * 8
        if not isinstance(width, int):
            return value
        if width < int_bits:
            return Int(value.value, int_bits, True)
        if width == int_bits:
            return Int(value.value, int_bits, value.signed)
        return value

    def bitfield_value(self, field, value):
        """``value`` (already converted to the field's type) stored in the member ``field``: a bit-field keeps its
        low ``width`` bits, sign-extended when its type is signed (Clang's ExprConstant truncateBitfieldValue, when
        a bit-field is initialized or assigned; audit9 D2: `(struct { unsigned a : 3; }){ 9 }.a` is 1,
        `(struct { int s : 4; }){ 9 }.s` is -7)."""
        if not isinstance(value, Int) or field is None or not self._is_bitfield(field):
            return value
        width = self.b.nodes[field].get("bit_width")
        if not isinstance(width, int) or width <= 0 or width >= value.bits:
            return value
        bits = value.value & ((1 << width) - 1)
        if value.signed and bits >> (width - 1):
            bits -= 1 << width
        return Int(bits, value.bits, value.signed)

    def string_units(self, parts):
        """The elements of the array a (concatenated) string literal makes, its terminating 0 included, as Ints of
        its element type."""
        prefix, units = _string_code_units(parts)
        bits, signed = {"u": (16, False), "U": (32, False), "L": (32, self.wchar_signed)}.get(
            prefix, (8, self.char_signed))
        return tuple(Int(unit, bits, signed) for unit in units)

    # -- CFGBuilder::tryEvaluateBool ---------------------------------------------------------------------------
    def try_bool(self, e, wrapped):
        """The truth value Clang's CFG builder gives a condition (CFGBuilder::tryEvaluateBool, clang 18 CFG.cpp), or
        None.  ``wrapped(e)``: ``e`` is written in parentheses of its own (a ParenExpr: not a BinaryOperator)."""
        if e is None:
            return None
        if e["type"] == "BinaryExpression" and not wrapped(e) and e["operator"] in ("*", "&"):
            # `x * 0`, `x & 0`: either operand folds to 0 (EvaluateAsInt) -> false
            for side in (e["left"], e["right"]):
                if self.fold_int(side) == 0:
                    return False
        return self._bool_no_cache(e, wrapped)

    def _bool_no_cache(self, e, wrapped):
        if e["type"] == "BinaryExpression" and not wrapped(e):
            op = e["operator"]
            if op in ("&&", "||"):
                orr = op == "||"
                left = self.try_bool(e["left"], wrapped)
                if left is not None:
                    if left == orr:
                        return left
                    right = self.try_bool(e["right"], wrapped)
                    if right is not None:
                        return (left or right) if orr else (left and right)
                else:
                    right = self.try_bool(e["right"], wrapped)
                    if right is not None:
                        if right == orr:
                            return right
                    else:
                        found = self._incorrect_logic(e)
                        if found is not None:
                            return found
                return None
            found = None
            if op in ("==", "!="):
                found = self._incorrect_equality(e)
            elif op in ("<", ">", "<=", ">="):
                found = self._incorrect_relational(e)
            elif op == "|":
                found = self._incorrect_bitwise_or(e)
            if found is not None:
                return found
        return self.fold_truth(e)

    def _literal(self, e):
        """An IntegerLiteral: (value, bits, signed), or None."""
        if e is not None and e.get("type") == "NumericLiteral":
            found = self.number(e["raw"])
            if isinstance(found, Int):
                return found.value, found.bits, found.signed
        return None

    def _literal_subexpression(self, e):
        """getIntegerLiteralSubexpressionValue: a literal, or +, -, ~, ! of one (APInt of the literal's width)."""
        if e.get("type") == "UnaryExpression" and e.get("operator") in ("+", "-", "~", "!"):
            found = self._literal(e["operand"])
            if found is None:
                return None
            value, bits, _ = found
            op = e["operator"]
            if op == "!":
                return int(not value), self.layout["int"][0] * 8
            mask = (1 << bits) - 1
            return {"+": value, "-": -value, "~": ~value}[op] & mask, bits
        found = self._literal(e)
        return None if found is None else (found[0], found[1])

    def known_boolean(self, e, depth=0):
        """Expr::isKnownToHaveBooleanValue (Semantic): its value is 0 or 1."""
        if e is None or depth > 64:
            return False
        typed = self.type_of(e)
        resolved = self.resolve(typed) if typed is not None else None
        if resolved is not None and resolved[0] is not None and not resolved[0][1] \
                and isinstance(resolved[0][0], str) and "_Bool" in resolved[0][0].split():
            return True
        kind = e["type"]
        if kind == "UnaryExpression":
            if e["operator"] == "!":
                return True
            return e["operator"] == "+" and self.known_boolean(e["operand"], depth + 1)
        if kind == "BinaryExpression":
            op = e["operator"]
            if op in ("<", ">", "<=", ">=", "==", "!=", "&&", "||"):
                return True
            if op in ("&", "^", "|"):
                return self.known_boolean(e["left"], depth + 1) and self.known_boolean(e["right"], depth + 1)
            return False
        if kind in ("CommaExpression", "AssignmentExpression"):
            return e.get("operator", "=") == "=" and self.known_boolean(e["right"], depth + 1)
        if kind == "ConditionalExpression" and e["consequent"] is not None:
            return self.known_boolean(e["consequent"], depth + 1) and self.known_boolean(e["alternate"], depth + 1)
        return False

    def _incorrect_relational(self, e):
        """checkIncorrectRelationalOperator: `(x < y) < 2` — a boolean compared with a literal other than 0 / 1."""
        literal, boolean, int_first = self._literal(e["left"]), e["right"], True
        if literal is None:
            literal, boolean, int_first = self._literal(e["right"]), e["left"], False
        if literal is None or not self.known_boolean(boolean) or literal[0] in (0, 1):
            return None
        int_larger = True                       # (an IntegerLiteral is never negative)
        if e["operator"] in (">", ">="):
            return int_first == int_larger
        return int_first != int_larger

    def _incorrect_equality(self, e):
        """checkIncorrectEqualityOperator: `(x & 8) == 4`, `(x | 4) != 1`, `!x == 10`."""
        first, boolean = self._literal_subexpression(e["left"]), e["right"]
        if first is None:
            first, boolean = self._literal_subexpression(e["right"]), e["left"]
        if first is None:
            return None
        ne = e["operator"] == "!="
        if boolean.get("type") == "BinaryExpression" and boolean["operator"] in ("&", "|"):
            second = self._literal_subexpression(boolean["left"]) or self._literal_subexpression(boolean["right"])
            if second is None or second[1] != first[1]:
                return None
            if (boolean["operator"] == "&" and (second[0] & first[0]) != first[0]) or \
                    (boolean["operator"] == "|" and (second[0] | first[0]) != first[0]):
                return ne
            return None
        if self.known_boolean(boolean):
            return None if first[0] in (0, 1) else ne
        return None

    def _int_or_enum_constant(self, e):
        """tryTransformToIntOrEnumConstant: [cast to an integer type] [-] literal, or an enumeration constant."""
        x = e
        if x.get("type") == "CastExpression":
            target = self.b.type_name(x["target"])
            resolved = self.resolve((target, [])) if target is not None else None
            if resolved is None or resolved[0] is None or resolved[0][1] or not isinstance(resolved[0][0], str) \
                    or self.int_type(resolved[0][0]) is None:
                return None
            x = x["operand"]
        if x.get("type") == "UnaryExpression" and x.get("operator") == "-":
            x = x["operand"]
        if self._literal(x) is not None:
            return ("literal", None)
        if e.get("type") == "Identifier":
            found = self.b.lookup(e["name"])
            if found is not None and self.b.nodes[found].get("role") == "enumerator":
                return ("enum", next((enum for enum, members in self.b.enum_members.items() if found in members),
                                     None))
        return None

    def _normalized(self, e):
        """tryNormalizeBinaryOperator: (operand, operator, constant, constant kind) with the constant on the right."""
        flip = {">": "<", ">=": "<=", "<": ">", "<=": ">="}
        op = e["operator"]
        found = self._int_or_enum_constant(e["right"])
        if found is not None:
            return e["left"], op, e["right"], found
        found = self._int_or_enum_constant(e["left"])
        if found is not None:
            return e["right"], flip.get(op, op), e["left"], found
        return None

    def same_operand(self, a, b, depth=0):
        """Expr::isSameComparisonOperand (for C: the same variable, member chain or element with the same index)."""
        if depth > 32 or a.get("type") != b.get("type"):
            return False
        kind = a["type"]
        if kind == "Identifier":
            x, y = self.b.lookup(a["name"]), self.b.lookup(b["name"])
            return x is not None and x == y
        if kind == "SubscriptExpression":
            if not self.same_operand(a["base"], b["base"], depth + 1):
                return False
            ia, ib = self._literal(a["index"]), self._literal(b["index"])
            if ia is not None and ib is not None:
                return ia[0] == ib[0]
            return self.same_operand(a["index"], b["index"], depth + 1)
        if kind == "MemberExpression":
            while a.get("type") == "MemberExpression" and b.get("type") == "MemberExpression":
                if a["member"] != b["member"] or a["operator"] != b["operator"]:
                    return False
                a, b = a["base"], b["base"]
            if a.get("type") == "Identifier" and b.get("type") == "Identifier":
                x, y = self.b.lookup(a["name"]), self.b.lookup(b["name"])
                return x is not None and x == y
            return False
        return False

    def _incorrect_logic(self, e):
        """checkIncorrectLogicOperator: `x && !x`, `x || !x`, `x < 2 && x > 5`, `x != 3 || x != 4`."""
        orr = e["operator"] == "||"
        left, right = e["left"], e["right"]
        for one, other in ((left, right), (right, left)):
            if one.get("type") == "UnaryExpression" and one.get("operator") == "!" \
                    and self.same_operand(one["operand"], other):
                return orr
        compare = ("<", ">", "<=", ">=", "==", "!=")
        if not (left.get("type") == right.get("type") == "BinaryExpression"
                and left["operator"] in compare and right["operator"] in compare):
            return None
        first, second = self._normalized(left), self._normalized(right)
        if first is None or second is None or not self.same_operand(first[0], second[0]):
            return None
        if first[3][0] != second[3][0] or (first[3][0] == "enum" and first[3][1] != second[3][1]):
            return None                 # (areExprTypesCompatible)
        values = []
        for side, constant in ((left, first[2]), (right, second[2])):
            typed = [self.type_of(side["left"]), self.type_of(side["right"])]
            ints = []
            for t in typed:
                r = self.resolve(t) if t is not None else None
                ct = r[0] if r is not None else None
                if ct is not None and not ct[1] and isinstance(ct[0], int) \
                        and self.b.nodes[ct[0]].get("category") == "enum":
                    ints.append((32, True))
                else:
                    ints.append(self.int_type(ct[0]) if ct is not None and not ct[1] and isinstance(ct[0], str)
                                else None)
            if any(i is None for i in ints):
                return None
            bits, signed = _common(Int(0, *ints[0]), Int(0, *ints[1]))
            value = self.fold_int(constant)
            if value is None:
                return None
            values.append((_wrap(value, bits, signed), bits, signed))
        (l1, bits, signed), (l2, bits2, signed2) = values
        if (bits, signed) != (bits2, signed2):
            return None
        low = -(1 << (bits - 1)) if signed else 0
        high = (1 << (bits - 1)) - 1 if signed else (1 << bits) - 1
        tests = {"==": lambda v, c: v == c, "!=": lambda v, c: v != c, "<": lambda v, c: v < c,
                 "<=": lambda v, c: v <= c, ">": lambda v, c: v > c, ">=": lambda v, c: v >= c}
        always_true = always_false = True
        for v in (low, l1, _wrap(min(l1, l2) + 1, bits, signed), l2, high):
            r1, r2 = tests[first[1]](v, l1), tests[second[1]](v, l2)
            both = (r1 or r2) if orr else (r1 and r2)
            always_true &= both
            always_false &= not both
        if always_true or always_false:
            return always_true
        return None

    def _incorrect_bitwise_or(self, e):
        """checkIncorrectBitwiseOrOperator: `x | 4` (one operand a non-zero literal / enumeration constant)."""
        constants = [self._int_or_enum_constant(side) is not None for side in (e["left"], e["right"])]
        if constants[0] == constants[1]:
            return None
        value = self.fold_int(e["left"] if constants[0] else e["right"])
        return True if value else None

    # -- statement expressions (Clang's VisitStmtExpr / EvaluateStmt, folding: EM_IgnoreSideEffects) ----------------
    _STEPS = 10000          # (a statement expression that runs longer is not folded: Clang's step limit)

    def statement_expression(self, e, depth):
        """The value of `({ ... })` as Clang's evaluator folds it (audit6 R29, checked form by form against clang's
        DumpCFG): the statements before the last are evaluated - an expression statement that does not fold is
        a side effect and is skipped; a declaration of an automatic object needs an initializer that folds (a
        `static` one fails), `if` / loops / `switch` run with conditions that fold, `return` / `goto` / asm fail -
        and the value is that of the last statement, which must be an expression.  An automatic object is read
        only when it is const and not volatile (C: other objects are not constants)."""
        body = e["body"]
        items = body["items"]
        if not items:
            return None
        if not getattr(self, "running", 0):
            self.steps = 0              # (one budget for a statement expression and those inside it)
        self.running = getattr(self, "running", 0) + 1
        try:
            return self._statement_expression(body, items, depth)
        finally:
            self.running -= 1

    def _statement_expression(self, body, items, depth):
        mark = self.autos
        found = self._statement_expression_items(body, items, depth)
        failed = self.autos > mark and self.side_effect and not self.cleanups_ignored     # (its BlockScopeRAII: see _end_scope)
        self.autos = mark
        return None if failed else found

    def _statement_expression_items(self, body, items, depth):
        with self._scope_of(body) as ok:
            if not ok:
                return None
            for item in items[:-1]:
                if self._run(item, depth) != "ok":
                    return None
            last = items[-1]
            if last["type"] != "ExpressionStatement" or last.get("expression") is None \
                    or last.get("error") is not None:
                return None
            value, failed = self._full(last["expression"], depth)
            return None if failed else value

    def _full(self, e, depth, ignored=False, test_of=None, own=True):
        """(value, failed) of a full expression in a statement expression (audit9 N): the temporary of a GNU `?:`
        evaluated in it is destroyed at its end (FullExpressionRAII, the final expression's with the block -
        BlockScopeRAII), and HandleDestruction fails once a side effect was noted (EvalStatus.HasSideEffects: the
        state may be wrong) - checked against clang's DumpCFG: `p || ({ c(); 1 ?: 0; })` is not pruned, `p || ({
        1 ?: 0; })` and `p || ({ c(); 1 ? 1 : 0; })` are."""
        mark = self.temps
        # (the condition of a statement: through _test, so that its parentheses are not a ParenExpr - audit9 O)
        value = self._test(test_of, depth, own) if test_of is not None else self.evaluate(e, depth + 1)
        if value is None and ignored:
            self.side_effect = True     # (EvaluateIgnoredValue: noteSideEffect, and go on)
        failed = self.temps > mark and self.side_effect and not self.cleanups_ignored
        self.temps = mark
        return value, failed

    def _scope_of(self, owner):
        """The scope the builder made for a block (or a `for`) the statements of ``owner`` stand in, pushed while
        they are evaluated (their names are found there); without it only a block that declares nothing."""
        evaluator = self

        class _Pushed:
            def __enter__(self):
                b = evaluator.b
                saved = getattr(b, "saved_scopes", {}).get(id(owner))
                self.pushed = saved is not None
                if saved is not None:
                    b.scopes.append(saved[0])
                    b.tags.append(saved[1])
                    b.compound_scopes.append(True)
                    evaluator.own_scopes = getattr(evaluator, "own_scopes", []) + [saved[0]]
                    return True
                items = owner.get("items") if owner.get("type") == "CompoundStatement" else None
                ok = items is not None and not any(i.get("type") == "Declaration" for i in items)
                if not ok:
                    # (audit9 N: not built yet - a result without its names is not to be kept, see vla_bound)
                    evaluator.unsure = getattr(evaluator, "unsure", 0) + 1
                return ok

            def __exit__(self, *exc):
                if self.pushed:
                    b = evaluator.b
                    b.scopes.pop()
                    b.tags.pop()
                    b.compound_scopes.pop()
                    evaluator.own_scopes = evaluator.own_scopes[:-1]
                return False
        return _Pushed()

    def _initializer_folds(self, init, depth):
        if init is None:
            return True
        kind = init.get("type")
        if kind == "InitializerList":
            return all(self._initializer_folds(x, depth) for x in init["elements"])
        if kind == "DesignatedInitializer":
            return self._initializer_folds(init["value"], depth)
        if kind == "StringLiteral":
            return True
        return self.evaluate(init, depth + 1) is not None

    def _run(self, s, depth, case=None):
        """Run one statement (Clang's EvaluateStmt): "ok", "break", "continue", None when the evaluation fails, and
        while ``case`` (the label a `switch` jumps to) is hunted, "notfound" when the label is not in ``s``."""
        self.steps += 1
        if self.steps > self._STEPS or s is None:
            return None
        kind = s["type"]
        if kind in _CONDITION_STATEMENTS and id(s) not in self._entered and id(s) in getattr(self.b, "saved_scopes", {}):
            # (a tag declared in its condition: the statement is a block of its own, spec 12.22.17 D2)
            self._entered.add(id(s))
            try:
                with self._scope_of(s):
                    return self._run(s, depth, case)
            finally:
                self._entered.discard(id(s))
        if case is not None:
            # (Clang hunts the label through these statements; any other one is passed over)
            if kind in ("CaseStatement",) and s is case:
                return self._run(s["body"], depth)
            if kind in ("CaseStatement", "LabeledStatement"):
                return self._run(s["body"], depth, case)
            if kind == "CompoundStatement":
                return self._block(s, depth, case)
            if kind == "IfStatement":
                result = self._controlled(s["consequent"], depth, case)
                if result != "notfound" or s["alternate"] is None:
                    return result
                return self._controlled(s["alternate"], depth, case)
            if kind in ("WhileStatement", "ForStatement", "DoWhileStatement"):
                return self._loop(s, depth, case)
            if kind == "Declaration":
                words = [w for w in s["specifiers"] if isinstance(w, str)]
                if "static" in words or "_Thread_local" in words:
                    return None
                return "notfound"
            return "notfound"
        if kind == "ExpressionStatement":
            if s.get("error") is not None:
                return None
            if s.get("expression") is not None:
                mark = self.temps
                value = self.evaluate(s["expression"], depth + 1)
                if value is None:
                    if self._writes_own_object(s["expression"]):
                        self.temps = mark
                        return None              # (an object of the statement expression changed: Clang stops)
                    self.side_effect = True      # (EvaluateIgnoredValue: noteSideEffect, and go on)
                failed = self.temps > mark and self.side_effect and not self.cleanups_ignored     # (FullExpressionRAII: see _full)
                self.temps = mark
                if failed:
                    return None
            return "ok"
        if kind == "Declaration":
            words = [w for w in s["specifiers"] if isinstance(w, str)]
            if "typedef" in words:
                return "ok"
            if "static" in words or "_Thread_local" in words:
                return None                      # (a static local: not in a constant evaluation)
            for item in s.get("declarators") or ():
                if "extern" not in words and not _declares_function(item.get("declarator")):
                    self.autos += 1          # (EvaluateVarDecl: a temporary of the block's scope)
                mark = self.temps
                folds = self._initializer_folds(item.get("initializer"), depth)
                failed = self.temps > mark and self.side_effect and not self.cleanups_ignored     # (FullExpressionRAII: see _full)
                self.temps = mark
                if not folds or failed:
                    return None
            return "ok"
        if kind in ("StaticAssertion", "LocalLabelDeclaration"):
            return "ok"
        if kind in ("BreakStatement", "ContinueStatement"):
            return "break" if kind == "BreakStatement" else "continue"
        if kind in ("LabeledStatement", "CaseStatement"):
            return self._run(s["body"], depth)
        if kind == "CompoundStatement":
            return self._block(s, depth, None)
        if kind == "IfStatement":
            value, failed = self._full(s["test"], depth, test_of=s)
            truth = None if failed else _truth(value)
            if truth is None:
                return None
            branch = s["consequent"] if truth else s["alternate"]
            return "ok" if branch is None else self._controlled(branch, depth)
        if kind in ("WhileStatement", "DoWhileStatement", "ForStatement"):
            return self._loop(s, depth, None)
        if kind == "SwitchStatement":
            value, failed = self._full(s["test"], depth, test_of=s)
            if failed or not isinstance(value, Int):
                return None
            found = default = None
            for label in self._case_labels(s["body"]):
                if label.get("test") is None:
                    default = label
                    continue
                low = self.evaluate(label["test"], depth + 1)
                high = self.evaluate(label["last"], depth + 1) if label.get("last") is not None else low
                if not isinstance(low, Int) or not isinstance(high, Int):
                    return None
                if low.value <= value.value <= high.value and found is None:
                    found = label
            found = found if found is not None else default
            if found is None:
                return "ok"
            result = self._controlled(s["body"], depth, found)
            if result in ("break", "ok"):
                return "ok"
            return None if result == "notfound" else result
        return None             # (return, goto, asm: the evaluation stops there)

    def _controlled(self, s, depth, case=None):
        """Run the body of a selection or iteration statement: without braces it is a block all the same, when it
        declares something (`if (1) int k = 1;`; the builder keeps its scope, statement_scope)."""
        if s["type"] in _CONDITION_STATEMENTS or s["type"] in ("CompoundStatement", "ForStatement") \
                or not self.b.declares_itself(s):
            return self._run(s, depth, case)
        mark = self.autos
        with self._scope_of(s) as ok:
            return self._end_scope(mark, self._run(s, depth, case) if ok else None)

    def _test(self, s, depth, own=True):
        """The value of the condition ``s["test"]`` of a statement: the parentheses of the `if` / `while` /
        `switch` around it are not a ParenExpr (a note at an object read in it is at the object)."""
        test = s["test"]
        bounds = None
        b = self.b
        start, end = b.start_of(test), b.end_of(test)
        if own and start is not None and end is not None:
            src = b.source
            i = start
            while i > 0 and (src[i - 1].isspace() or src[i - 1] == "("):
                i -= 1
            opening = src.find("(", i, start) if i < start else -1
            j = end
            while j < len(src) and (src[j].isspace() or src[j] == ")"):
                j += 1
            closing = src.rfind(")", end, j)
            if opening >= 0 and closing >= 0:
                bounds = (opening + 1, closing - 1)
        self.arg_bounds.append(bounds)
        try:
            return self.evaluate(test, depth + 1)
        finally:
            self.arg_bounds.pop()

    def _writes_own_object(self, e):
        """``e`` names an object declared in the statement expression being evaluated (its scopes are pushed by
        _scope_of) that is not a const object Clang folds: Clang's evaluation stops there, where a failure on any
        other object is only a side effect it goes on after (checked against clang: `({ int k = 0; k = 1; 0; })`,
        `({ int k = 0; x = k; 0; })`, `({ int *p = &g; *p = 1; 0; })` are not folded, `({ x = 1; 0; })` with a
        parameter is)."""
        b = self.b
        own = getattr(self, "own_scopes", None) or []
        stack = [e]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
                continue
            if not isinstance(x, dict):
                continue
            if x.get("type") == "UnaryExpression" and x.get("operator") in ("sizeof", "_Alignof", "__alignof__"):
                continue
            if x.get("type") == "Identifier":
                for scope in reversed(own):
                    node = scope.get(x["name"])
                    if node is not None:
                        if b.nodes[node].get("kind") == M.VAR and b.nodes[node].get("role") != "enumerator" \
                                and node not in b.const_fold:
                            return True
                        break
                continue
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
        return False

    def _block(self, s, depth, case):
        mark = self.autos
        result = self._block_items(s, depth, case)
        return self._end_scope(mark, result)

    def _end_scope(self, mark, result):
        """The end of a block (BlockScopeRAII::destroy, also when it is left by `break` / `continue`): an automatic
        object declared in it is destroyed, and HandleDestruction fails once a side effect was noted (audit9 N,
        clang's DumpCFG: `p || ({ int k = 1; c(); 1; })` is not pruned, `p || ({ int k = 1; 1; })` is)."""
        failed = self.autos > mark and self.side_effect and not self.cleanups_ignored
        self.autos = mark
        return None if failed and result is not None else result

    def _block_items(self, s, depth, case):
        with self._scope_of(s) as ok:
            if not ok:
                return None
            for item in s["items"]:
                result = self._run(item, depth, case)
                if case is not None:
                    if result == "notfound":
                        continue
                    case = None                  # (found: the statements after it run)
                if result != "ok":
                    return result
        return "notfound" if case is not None else "ok"

    def _loop(self, s, depth, case):
        """while / do / for (EvaluateLoopBody); with ``case``, the first pass starts at the label in the body."""
        mark = self.autos                       # (the scope of a `for` declaration)
        return self._end_scope(mark, self._loop_run(s, depth, case))

    def _loop_run(self, s, depth, case):
        kind = s["type"]
        with self._scope_of(s) if kind == "ForStatement" else _NoScope() as ok:
            if kind == "ForStatement":
                init = s.get("init")
                if not ok and init is not None and init.get("type") == "Declaration":
                    return None
                if init is not None and case is None:
                    if init.get("type") in ("Declaration", "StaticAssertion"):
                        if self._run(init, depth) != "ok":
                            return None
                    elif self._full(init, depth, ignored=True)[1]:
                        return None
            first = True
            while True:
                hunting = case is not None and first
                if not hunting and kind != "DoWhileStatement" or (kind == "DoWhileStatement" and not first):
                    if kind != "DoWhileStatement" and s.get("test") is not None:
                        value, failed = self._full(s["test"], depth, test_of=s, own=kind == "WhileStatement")
                        truth = None if failed else _truth(value)
                        if truth is None:
                            return None
                        if not truth:
                            return "ok"
                result = self._controlled(s["body"], depth, case if hunting else None)
                first = False
                if result is None or result == "notfound":
                    return result
                if result == "break":
                    return "ok"
                if kind == "ForStatement" and s.get("update") is not None \
                        and self._full(s["update"], depth, ignored=True)[1]:
                    return None
                if kind == "DoWhileStatement":
                    value, failed = self._full(s["test"], depth, test_of=s)
                    truth = None if failed else _truth(value)
                    if truth is None:
                        return None
                    if not truth:
                        return "ok"
                self.steps += 1
                if self.steps > self._STEPS:
                    return None

    @staticmethod
    def _case_labels(body):
        """The case / default labels of a switch's body (Clang's switch case list): in its statements, not in a
        nested switch or an expression."""
        out, stack = [], [body]
        while stack:
            x = stack.pop()
            if not isinstance(x, dict):
                continue
            kind = x.get("type")
            if kind == "SwitchStatement" or (kind and kind.endswith("Expression")):
                continue
            if kind == "CaseStatement":
                out.append(x)
                stack.append(x["body"])
                continue
            for key in ("items", "body", "consequent", "alternate"):
                value = x.get(key)
                if isinstance(value, list):
                    stack.extend(reversed(value))
                elif isinstance(value, dict):
                    stack.append(value)
        return out

    def evaluate(self, e, depth=0):
        """Int, float, or None.  (Folding: a failure without a note of Clang's is kept as one, so that a later
        note does not take the place of the first failure: Clang's evaluation stops there.)"""
        b = self.b
        b.in_evaluator = getattr(b, "in_evaluator", 0) + 1     # (a type name read again does not declare: tag())
        # (what is wrong with a type name in it is found as the parser reads it, not with the declarator that asks)
        acting, about = getattr(b, "acting", None), (getattr(b, "check_node", None), getattr(b, "check_written", None))
        if acting is not None:
            b.acting = None
        try:
            found = self._evaluate(e, depth)
        finally:
            b.in_evaluator -= 1
            b.check_node, b.check_written = about
            if acting is not None:
                b.acting = acting
        if found is None and self.folding and not self.hard:
            self.notes, self.hard = [("silent", e)], True
        return found

    def vector_component(self, e, depth):
        """The components of an ext vector (Clang's VisitExtVectorElementExpr: it evaluates the base and takes the
        elements of a vector value): one is a scalar, several a list.  An lvalue base — a compound literal, an
        object — evaluates to an lvalue, no vector: the evaluation fails without a note of its own, and
        VerifyIntegerConstantExpression reports at the start of the whole expression; a note of the base (the read
        of a pointer, an index) stays (audit9 Z)."""
        b = self.b
        base = e["base"]
        if e["operator"] == "->":
            if self.evaluate(base, depth + 1) is None:
                return None
        elif not b.vector_lvalue(base):
            values = self.evaluate(base, depth + 1)
            indices = b.swizzle_indices(e)
            if not isinstance(values, list) or indices is None or max(indices) >= len(values):
                return None
            return values[indices[0]] if len(indices) == 1 else [values[i] for i in indices]
        elif b.swizzle_of(base) is None:
            self.address(base, depth + 1)
        if not self.hard:
            self.notes, self.hard = [("unnoted", e)], True
        return None

    # -- vector values (Clang's VectorExprEvaluator, spec 12.22.17 F2): a list of the elements, Int / float -------
    def _vector_element(self, e):
        """(kind, element name, count) of the vector type of ``e`` (after lvalue conversion), or None."""
        from .c_types import unqual
        t = self.b.value_ft(e)
        return self.b.vinfo(unqual(t)) if t is not None else None

    def _splat(self, value, element, count):
        """A scalar converted to the element type, ``count`` times (CK_VectorSplat)."""
        value = self.convert(value, (element, ()))
        return None if value is None else [value] * count

    def vector_cast(self, e, inner, info):
        """A cast to the vector type ``info``: a scalar to an ext vector is each element, any other cast keeps the
        bits (CK_BitCast)."""
        kind, element, count = info
        own = self._vector_element(e["operand"])
        if own is None:
            if not isinstance(inner, (Int, float)) or isinstance(inner, Cx):
                return None
            if kind == "ext":
                return self._splat(inner, element, count)
            inner = [inner]
        elif own[1:] == (element, count):
            return inner
        if not isinstance(inner, list):
            return None
        parts = [self._element_bytes(value) for value in inner]
        layout = self.scalar_layout(element)
        if None in parts or layout is None or not layout[0]:
            return None
        return self._elements_of_bytes(b"".join(parts), element, layout[0], count)

    def _element_bytes(self, value):
        import struct
        if isinstance(value, Int):
            return (value.value & ((1 << value.bits) - 1)).to_bytes(value.bits // 8, "little")
        code = {"half": "<e", "single": "<f", "double": "<d"}.get(F.fmt_of(value)) \
            if isinstance(value, float) and not isinstance(value, Cx) else None
        try:
            return struct.pack(code, value) if code is not None else None
        except (OverflowError, struct.error):
            return None

    def _elements_of_bytes(self, raw, element, size, count):
        import struct
        if len(raw) != size * count:
            return None
        found = self.int_type(element)
        fmt = None if found is not None else self.float_format(element)
        code = {"half": "<e", "single": "<f", "double": "<d"}.get(fmt)
        if found is None and code is None:
            return None
        out = []
        for i in range(count):
            part = raw[i * size:(i + 1) * size]
            out.append(Int(_wrap(int.from_bytes(part, "little"), *found), *found) if found is not None
                       else F.convert(struct.unpack(code, part)[0], fmt))
        return out

    def vector_binary(self, e, op, left, right):
        """handleVectorVectorBinOp: element by element, in the type of the elements (no promotion).  A comparison is
        -1 or 0; `&&` and `||`, which evaluate both operands, are 1 or 0 (Clang 18)."""
        info = self._vector_element(e)
        if info is None:
            return None
        sides = []
        vectors = [self._vector_element(e["left"]), self._vector_element(e["right"])]
        for value, own, other in ((left, vectors[0], vectors[1]), (right, vectors[1], vectors[0])):
            if own is None:
                if not isinstance(value, (Int, float)) or isinstance(value, Cx) or other is None:
                    return None
                # (a scalar operand is converted to the other's elements; a shift count keeps its own type)
                value = [value] * info[2] if op in ("<<", ">>") and other is vectors[0] else \
                    self._splat(value, other[1], info[2])
            if not isinstance(value, list) or len(value) != info[2]:
                return None
            sides.append(value)
        found = self.int_type(info[1])
        out = []
        for x, y in zip(*sides):
            if op in ("&&", "||"):
                p, q = _truth(x), _truth(y)
                if p is None or q is None:
                    return None
                value = Int(int((p and q) if op == "&&" else (p or q)))
            elif isinstance(x, float) or isinstance(y, float):
                value = F.binary(op, x if isinstance(x, float) else x.value, y if isinstance(y, float) else y.value)
                if isinstance(value, float) and value != value:
                    self.ub = True
                if isinstance(value, int):
                    value = Int(-value)
            else:
                value = self._vector_integer(e, op, x, y)
            if value is None:
                return None
            if isinstance(value, Int):
                if found is None:
                    return None
                value = Int(value.value, *found)
            out.append(value)
        return out

    def _vector_integer(self, e, op, x, y):
        """handleIntIntBinOp / handleCompareOpForVector on two elements."""
        a, b = x.value, y.value
        if op in ("<", ">", "<=", ">=", "==", "!="):
            return Int(-int({"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "==": a == b, "!=": a != b}[op]))
        if op in ("<<", ">>"):
            if b < 0:
                b, op = -b, ">>" if op == "<<" else "<<"
            b = min(b, x.bits - 1)
            return Int(a << b if op == "<<" else a >> b, x.bits, x.signed)
        if op in ("/", "%"):
            if b == 0:
                self._ff("other", e)            # (note_expr_divide_by_zero)
                return None
            quotient = abs(a) // abs(b) * (1 if (a >= 0) == (b >= 0) else -1)
            if _wrap(quotient, x.bits, x.signed) != quotient:
                self.ub = True
            return Int(quotient if op == "/" else a - quotient * b, x.bits, x.signed)
        value = {"+": a + b, "-": a - b, "*": a * b, "&": a & b, "|": a | b, "^": a ^ b}.get(op)
        if value is not None and x.signed and op in "+-*" and _wrap(value, x.bits, True) != value:
            self.ub = True
        return None if value is None else Int(value, x.bits, x.signed)

    def vector_unary(self, e, op, inner):
        """handleVectorUnaryOperator: `+` `-` `~` (integers) and `!`, which is -1 for true."""
        info = self._vector_element(e)
        found = self.int_type(info[1]) if info is not None else None
        if info is None or op not in ("+", "-", "~", "!"):
            return None
        if op == "+":
            return inner
        out = []
        for value in inner:
            if op == "!":
                truth = _truth(value)
                if truth is None or found is None:
                    return None
                out.append(Int(-int(not truth), *found))
            elif isinstance(value, Int):
                out.append(Int(-value.value if op == "-" else ~value.value, value.bits, value.signed))
            elif isinstance(value, float) and op == "-":
                out.append(F.negate(value))
            else:
                return None
        return out

    def _array_typed(self, e):
        """The expression ``e`` has an array type (it decays to a pointer to its first element)."""
        typed = self.type_of(e)
        resolved = self.resolve(typed) if typed is not None else None
        return resolved is not None and resolved[0] is not None and resolved[0][1][:1] == (ARR,)

    def _function_typed(self, e):
        typed = self.type_of(e)
        resolved = self.resolve(typed) if typed is not None else None
        return resolved is not None and resolved[0] is not None and resolved[0][1][:1] == (FUN,)

    def _evaluate(self, e, depth=0):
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
                if len(_char_units(raw)) > 1:       # (a multi-character constant: an int, Clang)
                    return Int(_wrap(value, 32, True), 32, True)
                bits, signed = self.layout["char"][0] * 8, self.char_signed
                return Int(_wrap(value, bits, signed), 32, True)
            if raw[0] == "u":                       # char16_t: unsigned short, promoted
                return Int(_wrap(value, 16, False), 32, True)
            signed = raw[0] == "L" and self.wchar_signed      # (wchar_t: int, or unsigned int on ARM / AArch64)
            return Int(_wrap(value, 32, signed), 32, signed)
        if kind == "Identifier":
            found = b.lookup(e["name"])
            if found is not None and b.nodes[found].get("role") == "enumerator":
                value = b.nodes[found].get("value")
                typed = getattr(b, "enum_const_type", {}).get(found)
                kind = self.int_type(typed) if typed else None
                if value is not None and kind is not None:      # (its type: audit7 R7)
                    return Int(value, *kind)
                return None if value is None else Int(value, 32 if -(1 << 31) <= value < (1 << 31) else 64,
                                                      value < (1 << 31) or value < 0)
            if self.folding and found is not None:
                value = self.fold_object_value(found)
                if value is None:
                    self._ff("read", e)         # (a read of an object that is not a constant)
                return value
            return None
        if kind == "StringLiteral":
            return Ptr(("str", self.string_units(e["parts"]), e), (0,)) if self.folding else None
        if kind == "CompoundLiteral" and self.folding:
            if self._array_typed(e):
                return Ptr(("cl", e, b.fn is None), (0,))
            return self.literal_value(e)
        if self.folding and (kind == "AssignmentExpression" or (kind == "UnaryExpression"
                                                                and e["operator"] in ("++", "--"))):
            # (ExprConstant's VisitBinAssign / VisitUnaryPostInc ...: in C an assignment or an increment is
            # `Error(E)` — the note is at the expression's getExprLoc: its operator; audit9 O)
            self._ff("sub", e)
            return None
        if kind == "GNUStatementExpression" and self.folding:
            return self.statement_expression(e, depth)
        if kind == "CommaExpression" and self.folding:
            # (Clang evaluates the left operand only for its side effects: one it cannot fold is one)
            self._ignored(e["left"], depth + 1)
            return self.evaluate(e["right"], depth + 1)
        if kind == "SubscriptExpression" and self.folding:
            typed = self.type_of(e["base"])
            if typed is not None and self.vector_shape_of(self.resolve(typed)[0] if self.resolve(typed) else None):
                self._ff("sub", e)          # (Clang 18's evaluator does not read an element of a vector)
                return None
            base = self.evaluate(e["base"], depth + 1)
            if base is None:
                return None
            index = self.evaluate(e["index"], depth + 1)
            if isinstance(index, Ptr):
                base, index = index, base
            if isinstance(base, list) and isinstance(index, Int):        # an element of a const array's element
                return base[index.value] if 0 <= index.value < len(base) else None
            if not isinstance(base, Ptr) or not isinstance(index, Int):
                return None
            found = self.adjust(base, index.value, self.type_of(e))
            if self._array_typed(e):
                return self.decay(found)
            return self.read(found, e)
        if kind == "MemberExpression" and self.folding:
            if b.swizzle_of(e) is not None:
                return self.vector_component(e, depth)
            if self._array_typed(e):
                return self.decay(self.address(e, depth + 1))
            base = self.evaluate(e["base"], depth + 1)
            if e["operator"] == "->":
                base = self.read(base, e)
            elif base is None:
                self._lift_read(e["base"], e)       # (the member is what is read: `(ks.m)`)
            if isinstance(base, dict) and e["member"] not in base and self._union_member(e):
                self._ff("other", e)        # (a read of a union member that is not the active one)
                return None
            return self.bitfield_promoted(e, base.get(e["member"])) if isinstance(base, dict) else None
        if kind == "UnaryExpression":
            op = e["operator"]
            operand = e["operand"]
            if op == "&":
                return self.address(operand, depth + 1) if self.folding else None
            if op == "*":
                if not self.folding:
                    return None
                found = self.evaluate(operand, depth + 1)
                if not isinstance(found, Ptr) or found.as_int:
                    return None
                if self._array_typed(e):
                    return self.decay(found)
                if self._function_typed(e):
                    return found
                return self.read(found, e)
            if op in ("sizeof", "_Alignof", "__alignof__", "__alignof"):
                if operand["type"] == "TypeName":
                    typed = self.type_name_typed(operand)
                else:
                    typed = self.type_of(operand)
                if typed is None:
                    return None
                if op != "sizeof" and operand["type"] == "TypeName" and typed[1]:
                    # (the alignment of an array is its elements', whatever its length: `_Alignof(int[n])` is a constant)
                    typed = (typed[0], [d if isinstance(d, int) else 1 for d in typed[1]])
                sa = self.size_align(typed[0], typed[1])
                if sa is None and op != "sizeof" and operand["type"] == "TypeName" and hasattr(self.b, "type_name_ft"):
                    from .c_constant_builtins import ft_ct
                    ft = self.b.type_name_ft(operand)           # (through a typedef: `typedef int T[n]; _Alignof(T)`)
                    while ft is not None and ft[0] == "a":
                        ft = ft[1]
                    ct = ft_ct(ft) if ft is not None else None
                    sa = self.size_align(ct, []) if ct is not None else None
                if sa is not None and hasattr(self.b, "type_name_ft"):
                    ft = self.b.type_name_ft(operand) if operand["type"] == "TypeName" else self.b.expr_ft(operand)
                    sa = self.atomic_size_align(typed[0], list(typed[1]), ft, sa)
                if sa is None:
                    return None
                if op != "sizeof" and operand["type"] != "TypeName":
                    align = self.object_alignment(operand, sa[1])
                    return None if align is None else Int(align, self.layout["long"][0] * 8, False)
                return Int(sa[0] if op == "sizeof" else sa[1], self.layout["long"][0] * 8, False)
            if op == "__extension__":
                found = self.evaluate(operand, depth + 1)
                if found is None:
                    self._lift_read(operand, e)
                return found
            inner = self.evaluate(operand, depth + 1)
            if inner is None:
                return None
            if isinstance(inner, list):
                return self.vector_unary(e, op, inner)
            if op in ("__real__", "__imag__"):
                # (GNU: the real / imaginary part of a complex value; of a real one, itself / zero)
                if isinstance(inner, Cx):
                    return inner.re if op == "__real__" else inner.im
                if isinstance(inner, float):
                    return inner if op == "__real__" else F.convert(0, F.fmt_of(inner))
                if isinstance(inner, Int):
                    return inner if op == "__real__" else Int(0, inner.bits, inner.signed)
                return None
            if isinstance(inner, Cx):
                if op == "!":
                    return Int(int(not _truth(inner)))
                if op == "+":
                    return inner
                neg = (lambda v: Int(-v.value, v.bits, v.signed) if isinstance(v, Int) else F.negate(v))
                if op == "-":
                    return Cx(neg(inner.re), neg(inner.im))
                if op == "~":                   # (GNU: the conjugate)
                    return Cx(inner.re, neg(inner.im))
                return None
            if not isinstance(inner, (Int, float)):         # (folding: a pointer, an aggregate)
                if isinstance(inner, Ptr) and inner.as_int and op != "!":
                    if op == "+":
                        return inner
                    self._ff("sub", e)              # (`-(long)&x`: not an integer)
                    return None
                truth = _truth(inner)
                return Int(int(not truth)) if op == "!" and truth is not None else None
            if isinstance(inner, float):
                if op == "!":
                    return Int(int(not F.truth(inner)))
                return {"-": F.negate(inner), "+": inner}.get(op)
            if op == "!":
                return Int(int(not inner.value))
            inner = _promote(inner)
            if op == "-":
                if inner.signed and inner.value == -(1 << (inner.bits - 1)):
                    self.ub = True              # (HandleOverflow: -INT_MIN)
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
            if self.folding and not ct[1] and (isinstance(inner, list) or self.vector_shape_of(ct) is not None):
                info = self._vector_element(e)
                return self.vector_cast(e, inner, info) if info is not None else None
            if self.folding and (ct[1][:1] == (PTR,) or isinstance(inner, Ptr)):
                return self.cast_pointer(e, ct, inner)
            if not ct[1] and isinstance(ct[0], str) and "_Complex" in ct[0].split():
                fmt = self.float_format(ct[0])
                if fmt is not None:
                    return self.to_complex(inner, fmt)
                # (a GNU integer complex: each part converted to the integer type)
                found = self.int_type(" ".join(w for w in ct[0].split() if w != "_Complex") or "int")
                if found is None:
                    return None
                parts = (inner.re, inner.im) if isinstance(inner, Cx) else (inner, Int(0))
                out = []
                for part in parts:
                    if isinstance(part, float):
                        if not F.fits(part, *found):
                            self.ub = True
                        part = Int(F.to_int(part, *found))
                    if not isinstance(part, Int):
                        return None
                    out.append(Int(part.value, *found))
                return Cx(*out)
            if isinstance(inner, Cx):
                inner = inner.re            # (a complex value converted to a real type: its real part)
            if ct[1] or not isinstance(ct[0], (str, int)) or not isinstance(inner, (Int, float)):
                return None
            if isinstance(ct[0], int):
                if b.nodes[ct[0]].get("category") != "enum":
                    return None
                bits, signed = self.enum_int(ct[0])
            else:
                found = self.int_type(ct[0])
                if found is None:
                    fmt = self.float_format(ct[0])
                    if fmt is not None:
                        return F.convert(inner.value if isinstance(inner, Int) else inner, fmt)
                    return None
                bits, signed = found
            if "_Bool" in str(ct[0]):
                return Int(int(F.truth(inner) if isinstance(inner, float) else inner.value != 0), 8, False)
            if isinstance(inner, float):
                # (Clang's HandleFloatToIntCast: APFloat::convertToInteger toward zero, saturated to the type's
                # range on overflow; NaN is 0 — both undefined behavior)
                if not F.fits(inner, bits, signed):
                    self.ub = True
                return Int(F.to_int(inner, bits, signed), bits, signed)
            return Int(inner.value, bits, signed)
        if kind == "ConditionalExpression":
            test = self.evaluate(e["test"], depth + 1)
            truth = _truth(test)
            if truth is None:
                return None
            if e["consequent"] is None:              # GNU `a ?: b`
                if getattr(self, "running", 0):
                    self.temps += 1         # (its common operand: a temporary, destroyed with the scope - _full)
                return test if truth else self.evaluate(e["alternate"], depth + 1)
            chosen = self.evaluate(e["consequent"] if truth else e["alternate"], depth + 1)
            if chosen is None:
                return None
            # (the arm not taken is not evaluated: it is only looked at for the type of the result)
            saved = self.notes, self.hard, self.side_effect, self.temps
            other = self.evaluate(e["alternate"] if truth else e["consequent"], depth + 1)
            self.notes, self.hard, self.side_effect, self.temps = saved
            if isinstance(chosen, Int) and isinstance(other, Int):
                bits, signed = _common(chosen, other)
                return Int(chosen.value, bits, signed)
            if isinstance(chosen, (Int, float)) and isinstance(other, float) and not isinstance(chosen, bool):
                fmt = F.common(chosen if isinstance(chosen, float) else 0, other)
                return F.convert(chosen.value if isinstance(chosen, Int) else chosen, fmt)
            return chosen
        if kind == "BinaryExpression":
            op = e["operator"]
            # (a chain of binary operators, `a + b + …`, is no nesting: the limit is not for it)
            left = self.evaluate(e["left"], depth + (e["left"].get("type") != "BinaryExpression"))
            if op in ("&&", "||") and self.folding and isinstance(left, list):
                right = self.evaluate(e["right"], depth + 1)
                return None if right is None else self.vector_binary(e, op, left, right)
            if op in ("&&", "||"):
                truth = _truth(left)
                if truth is None:
                    return self.decided_by_right(e, op, depth)
                if truth == (op == "||"):           # (the right operand is not evaluated)
                    return Int(int(truth))
                truth = _truth(self.evaluate(e["right"], depth + 1))
                return None if truth is None else Int(int(truth))
            if left is None:
                return None
            right = self.evaluate(e["right"], depth + 1)
            if right is None:
                return None
            if isinstance(left, list) or isinstance(right, list):
                return self.vector_binary(e, op, left, right)
            if isinstance(left, Ptr) or isinstance(right, Ptr):
                return self.pointer_operation(e, op, left, right)
            if isinstance(left, Cx) or isinstance(right, Cx):
                return self.complex_operation(op, left, right)
            if not isinstance(left, (Int, float)) or not isinstance(right, (Int, float)):
                return None
            if isinstance(left, float) or isinstance(right, float):
                # (APFloat in the format of the usual arithmetic conversions, rounded to nearest even: float
                # operands are a float operation, long double the target's format; x / 0 an infinity or NaN)
                found = F.binary(op, left if isinstance(left, float) else left.value,
                                 right if isinstance(right, float) else right.value)
                if isinstance(found, float) and found != found:
                    self.ub = True              # (handleFloatFloatBinOp: a NaN result is undefined behavior)
                return Int(found) if isinstance(found, int) else found
            if op in ("<<", ">>"):
                # Clang's evaluator (handleIntIntBinOp): a negative count shifts the other way, a count of the
                # width or more is the width - 1 (`1 << 32` is INT_MIN); a signed overflow wraps
                lp = _promote(left)
                count = right.value
                if count < 0:
                    count, op = -count, ">>" if op == "<<" else "<<"
                count = min(count, lp.bits - 1)
                return Int(lp.value << count if op == "<<" else lp.value >> count, lp.bits, lp.signed)
            bits, signed = _common(left, right)
            lv, rv = _wrap(left.value, bits, signed), _wrap(right.value, bits, signed)
            if op in ("<", ">", "<=", ">=", "==", "!="):
                return Int(int({"<": lv < rv, ">": lv > rv, "<=": lv <= rv, ">=": lv >= rv, "==": lv == rv,
                                "!=": lv != rv}[op]))
            if op in ("/", "%"):
                if rv == 0:
                    self._ff("other", e)        # (note_expr_divide_by_zero)
                    return None
                if signed and rv == -1 and lv == -(1 << (bits - 1)):
                    self.ub = True              # (INT_MIN / -1)
                quotient = abs(lv) // abs(rv) * (1 if (lv >= 0) == (rv >= 0) else -1)
                return Int(quotient if op == "/" else lv - quotient * rv, bits, signed)
            found = {"+": lv + rv, "-": lv - rv, "*": lv * rv, "&": lv & rv, "|": lv | rv, "^": lv ^ rv}.get(op)
            if found is not None and signed and op in "+-*" and _wrap(found, bits, True) != found:
                self.ub = True                  # (CheckedIntArithmetic: a signed overflow)
            return None if found is None else Int(found, bits, signed)
        if kind == "CommaExpression":
            return None
        if kind == "BuiltinExpression" and e["name"] == "__builtin_offsetof":
            return self.offsetof(e["arguments"][0], e["arguments"][1])
        if kind == "BuiltinExpression" and e["name"] == "__builtin_vectorelements":
            count = b.vector_elements(e)
            return None if count is None else Int(count, *self.int_type(self.size_type()))
        if kind == "BuiltinExpression" and e["name"] == "__builtin_bit_cast":
            return self.bit_cast(e, depth)
        if kind == "BuiltinExpression" and e["name"] == "__builtin_types_compatible_p":
            # (GCC / Clang: 1 when the two types without their top-level qualifiers are compatible)
            from .c_types import unqual_array
            types = [unqual_array(b.type_name_ft(a)) for a in e["arguments"]]
            if None in types:
                return None
            same = b.compatible(types[0], types[1])
            return None if same is None else Int(int(same))
        if kind == "CallExpression":
            from .c_constant_builtins import call
            return call(self, e, depth)
        if kind == "GenericSelection":
            # (only the selected association is evaluated: the controlling expression is not, C17 6.5.1.1p3)
            selected = b.generic_selected(e)
            if selected is None:
                return None
            chosen = e["associations"][selected]["expression"]
            found = self.evaluate(chosen, depth + 1)
            if found is None:
                self._lift_read(chosen, e)      # (the lvalue read is the selection's)
            return found
        return None

    def _ignored(self, e, depth):
        """EvaluateIgnoredValue: an operand evaluated for its side effects only; one Clang cannot fold is one.  (A
        cast to void folds as its operand, itself ignored: `((void)0, 3)` has no side effect.)"""
        while e.get("type") == "CastExpression" and self.b.type_name(e["target"]) == ("void", ()):
            e = e["operand"]
        if self.evaluate(e, depth) is None:
            self.side_effect = True

    def _lift_read(self, inner, outer, outside=1):
        """The note of a failed read of ``inner`` moved to ``outer`` (`__extension__ x`, `_Generic(…, T: x)`,
        `__builtin_choose_expr(1, x, …)` are lvalues: the lvalue-to-rvalue conversion is theirs), with the
        bounds of the context ``outside`` levels out (the parentheses of an `if (…)` or a call are no ParenExpr;
        audit9 U X)."""
        if not (self.notes and self.notes[0][0] == "read" and self.notes[0][1] is inner):
            return
        bounds = self.arg_bounds[-outside] if len(self.arg_bounds) >= outside else None
        self.notes = [("read", outer, bounds) if bounds else ("read", outer)]

    _BIT_FORMATS = {2: "<e", 4: "<f", 8: "<d"}

    def bit_cast(self, e, depth):
        """The value of `__builtin_bit_cast(T, x)` (Clang's BuiltinBitCastExpr: the bytes of ``x`` read as a ``T``;
        the targets are little-endian): integers and the binary16 / 32 / 64 floating types of one size; else None."""
        found = self._bit_cast(e, depth)
        if found is None and self.folding and (not self.notes or self.notes[0][0] == "read"):
            # (CK_LValueToRValueBitCast: the operand is read by the cast itself - the note is at the builtin)
            self.notes, self.hard = [("sub", e)], True
        return found

    def _bit_cast(self, e, depth):
        import struct
        target = self.type_name_typed(e["arguments"][0])
        source = self._decayed(self.type_of(e["arguments"][1]))
        shape = self.vector_shape_of(self.resolve(target)[0]) if target is not None and target[0] is not None \
            and self.resolve(target) is not None else None
        if shape is not None and self.folding:
            # (to a vector: the bytes of a number or of a vector; 12.22.17 F2)
            value = self.evaluate(e["arguments"][1], depth + 1)
            parts = [self._element_bytes(x) for x in (value if isinstance(value, list) else [value])]
            layout = self.scalar_layout(shape[0][0])
            return None if None in parts or not layout else \
                self._elements_of_bytes(b"".join(parts), shape[0][0], layout[0], shape[1])
        if target is None or source is None or target[0] is None or source[0] is None \
                or target[0][1] or source[0][1] or not isinstance(target[0][0], str) \
                or not isinstance(source[0][0], str):
            return None
        size = self.size_align(target[0], target[1])
        if size is None or size != self.size_align(source[0], source[1]):
            return None
        size = size[0]
        value = self.evaluate(e["arguments"][1], depth + 1)
        if isinstance(value, Int) and self.int_type(source[0][0]) is not None:
            raw = value.value & ((1 << size * 8) - 1)
        elif isinstance(value, float) and not isinstance(value, Cx) and size in self._BIT_FORMATS \
                and self.float_format(source[0][0]) is not None and "_Complex" not in source[0][0]:
            try:
                raw = int.from_bytes(struct.pack(self._BIT_FORMATS[size], value), "little")
            except (OverflowError, struct.error):
                return None
        else:
            return None
        found = self.int_type(target[0][0])
        if found is not None:
            if "_Bool" in target[0][0].split():
                return None if raw > 1 else Int(raw, 8, False)
            return Int(_wrap(raw, found[0], found[1]), found[0], found[1])
        if size in self._BIT_FORMATS and self.float_format(target[0][0]) is not None \
                and "_Complex" not in target[0][0]:
            return struct.unpack(self._BIT_FORMATS[size], raw.to_bytes(size, "little"))[0]
        return None

    def _union_member(self, e):
        """``e`` (a member access) names a member of a union."""
        inner = self.type_of(e["base"])
        if inner is None or inner[0] is None:
            return False
        ct = inner[0] if e["operator"] == "." else self.b.deref(inner[0])
        struct = self.b.struct_of(ct) if ct is not None else None
        return struct is not None and self.b.nodes[struct].get("category") == "union"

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
                if index is None and not self.folding:
                    index = self.fold_int(part["index"])        # (CheckEvalInICE: whatever folds, `n[(1, 2)]`)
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


def _narrow_bytes(ch):
    """The bytes of a source character in a narrow literal: its UTF-8, or for a byte that is not UTF-8 (read as a
    surrogate escape, U+DC80..U+DCFF) that byte - Clang copies the bytes of an ordinary literal it cannot decode
    (spec §12.21.3)."""
    if "\udc80" <= ch <= "\udcff":
        return bytes((ord(ch) - 0xDC00,))
    return ch.encode("utf-8", "surrogatepass")


def string_prefix(parts):
    """The encoding prefix of a (concatenated) string literal: the one wide / Unicode prefix among its pieces (C17
    6.4.5p5: `"a" U"bc"` is a U literal), else u8 or none."""
    prefixes = [part[:part.index('"')] for part in parts if '"' in part]
    return next((x for x in prefixes if x not in ("", "u8")), next((x for x in prefixes if x), ""))


def _string_code_units(parts):
    """(prefix, code units) of a (concatenated) string literal, the terminating 0 included: the characters and
    UCNs of every piece encoded in the literal's encoding (none / u8: UTF-8, u: UTF-16 with surrogate pairs,
    U / L: UTF-32), an octal or hexadecimal escape one unit of its value (Clang's StringLiteralParser)."""
    prefix = string_prefix(parts)
    width = {"u": 16, "U": 32, "L": 32}.get(prefix, 8)
    units = []

    def encode(code):
        if width == 8:
            units.extend(_narrow_bytes(chr(code)))
        elif width == 16 and code > 0xFFFF:
            code -= 0x10000
            units.extend((0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)))
        else:
            units.append(code)

    for part in parts:
        body = part[part.index('"') + 1:-1]
        i = 0
        while i < len(body):
            ch = body[i]
            if ch == "\\" and i + 1 < len(body):
                c = body[i + 1]
                if c in "01234567":
                    j = i + 1
                    while j < len(body) and j < i + 4 and body[j] in "01234567":
                        j += 1
                    units.append(int(body[i + 1:j], 8) & ((1 << width) - 1))
                    i = j
                    continue
                if c == "x":
                    j = i + 2
                    while j < len(body) and body[j] in "0123456789abcdefABCDEF":
                        j += 1
                    units.append(int(body[i + 2:j] or "0", 16) & ((1 << width) - 1))
                    i = j
                    continue
                if c in "uU":
                    digits = 4 if c == "u" else 8
                    encode(int(body[i + 2:i + 2 + digits] or "0", 16))
                    i += 2 + digits
                    continue
                units.append({"n": 10, "t": 9, "r": 13, "a": 7, "b": 8, "f": 12, "v": 11, "e": 27, "E": 27}.get(
                    c, ord(c)))
                i += 2
                continue
            encode(ord(ch))
            i += 1
    units.append(0)
    return prefix, units


def _string_length(parts):
    """Number of elements of the array a (concatenated) string literal makes, the terminating 0 included."""
    return len(_string_code_units(parts)[1])


def _char_units(raw):
    """The code units of a character constant's body (escapes decoded; a narrow constant's characters as UTF-8
    bytes), or None."""
    quote = raw.index("'")
    body = raw[quote + 1:-1]
    narrow = quote == 0
    escapes = {"n": 10, "t": 9, "r": 13, "\\": 92, "'": 39, '"': 34, "a": 7, "b": 8, "f": 12, "v": 11,
               "?": 63, "e": 27, "E": 27}
    units = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            units.extend(_narrow_bytes(ch) if narrow else [ord(ch)])
            i += 1
            continue
        m = re.match(r"[0-7]{1,3}|x[0-9a-fA-F]+|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}", body[i + 1:])
        if m is None:
            nxt = body[i + 1:i + 2]
            if not nxt:
                return None
            units.append(escapes.get(nxt, ord(nxt)))      # (an unknown escape is the character: Clang)
            i += 2
            continue
        text = m[0]
        i += 1 + len(text)
        if text[0] in "uU":
            code = int(text[1:], 16)
            units.extend(chr(code).encode("utf-8") if narrow else [code])
        elif text[0] == "x":
            units.append(int(text[1:], 16))
        else:
            units.append(int(text, 8))
    return units


def _character(raw):
    """The value of a character constant as written (one unit: its code; several: Clang's big-endian packing of
    the bytes into an int), or None."""
    units = _char_units(raw)
    if not units:
        return None
    if len(units) == 1:
        return units[0]
    value = 0
    for unit in units:
        value = ((value << 8) | (unit & 0xFF)) & 0xFFFFFFFF
    return value
    if len(body.encode("utf-8")) > 1 and len(body) == 1:
        return ord(body)
    if len(body) > 1 and "\\" not in body:          # multi-character constant (GCC: big-endian packing)
        value = 0
        for ch in body.encode("utf-8"):
            value = (value << 8) | ch
        return value
    return None
