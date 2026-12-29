"""Calls in constant expressions: the builtins Clang 18.1.8's evaluator computes (spec §12.15, §12.20).

The list is Clang's, not a guess: the builtins Builtins.def marks constant-evaluated (flag ``E``) that exist in C
(not the Microsoft-only or C++-only ones, nor ``bcmp`` — a GNU-mode library builtin, and ``-std=c17`` is not a
GNU mode), each computed as ExprConstant.cpp computes it (IntExprEvaluator::VisitBuiltinCallExpr,
PointerExprEvaluator::VisitBuiltinCallExpr, FloatExprEvaluator::VisitCallExpr).  The target builtin tables of
Clang 18 (BuiltinsX86 / X86_64 / ARM / AArch64) mark none.  ``__builtin_choose_expr`` is a ChooseExpr: the chosen
operand.  A call to any other function is not a constant (the note is at the call).

A library function (``strlen``, ``memcmp`` …) is the builtin only when it is not declared ``static`` (Clang's
builtin ID of a declaration with external linkage; an implicit declaration is the builtin too); Clang notes the
call (CCEDiag note_invalid_subexpr_in_const_expr) and folds it all the same.

``__builtin_complex`` (a complex value: not modelled) and ``__builtin_os_log_format_buffer_size`` (Darwin's
os_log buffer layout) are not computed: Orion folds them to no value, where Clang has one.
"""
from __future__ import annotations


from . import model as M
from . import c_float as F
from .c_constant import Int, Ptr, PTR, ARR, FUN, _truth, _has_side_effects

# Builtins.def (clang 18.1.8), flag 'E': name -> type string
SIGNATURES = {
    "__builtin_copysign": "ddd", "__builtin_copysignf": "fff", "__builtin_copysignl": "LdLdLd",
    "__builtin_copysignf128": "LLdLLdLLd", "__builtin_fabs": "dd", "__builtin_fabsf": "ff", "__builtin_fabsl": "LdLd",
    "__builtin_fabsf128": "LLdLLd", "__builtin_huge_val": "d", "__builtin_huge_valf": "f", "__builtin_huge_vall": "Ld",
    "__builtin_huge_valf16": "x", "__builtin_huge_valf128": "LLd", "__builtin_inf": "d", "__builtin_inff": "f",
    "__builtin_infl": "Ld", "__builtin_inff16": "x", "__builtin_inff128": "LLd", "__builtin_nan": "dcC*",
    "__builtin_nanf": "fcC*", "__builtin_nanl": "LdcC*", "__builtin_nanf16": "xcC*", "__builtin_nanf128": "LLdcC*",
    "__builtin_nans": "dcC*", "__builtin_nansf": "fcC*", "__builtin_nansl": "LdcC*", "__builtin_nansf16": "xcC*",
    "__builtin_nansf128": "LLdcC*", "__builtin_fmax": "ddd", "__builtin_fmaxf": "fff", "__builtin_fmaxf16": "hhh",
    "__builtin_fmaxl": "LdLdLd", "__builtin_fmaxf128": "LLdLLdLLd", "__builtin_fmin": "ddd", "__builtin_fminf": "fff",
    "__builtin_fminf16": "hhh", "__builtin_fminl": "LdLdLd", "__builtin_fminf128": "LLdLLdLLd",
    "__builtin_complex": "v.", "__builtin_fpclassify": "iiiiii.", "__builtin_isfinite": "i.",
    "__builtin_isinf": "i.", "__builtin_isinf_sign": "i.", "__builtin_isnan": "i.", "__builtin_isnormal": "i.",
    "__builtin_issubnormal": "i.", "__builtin_iszero": "i.", "__builtin_issignaling": "i.",
    "__builtin_isfpclass": "i.", "__builtin_clzs": "iUs", "__builtin_clz": "iUi", "__builtin_clzl": "iULi",
    "__builtin_clzll": "iULLi", "__builtin_ctzs": "iUs", "__builtin_ctz": "iUi", "__builtin_ctzl": "iULi",
    "__builtin_ctzll": "iULLi", "__builtin_ffs": "ii", "__builtin_ffsl": "iLi", "__builtin_ffsll": "iLLi",
    "__builtin_parity": "iUi", "__builtin_parityl": "iULi", "__builtin_parityll": "iULLi",
    "__builtin_popcount": "iUi", "__builtin_popcountl": "iULi", "__builtin_popcountll": "iULLi",
    "__builtin_clrsb": "ii", "__builtin_clrsbl": "iLi", "__builtin_clrsbll": "iLLi", "__builtin_bswap16": "UsUs",
    "__builtin_bswap32": "UZiUZi", "__builtin_bswap64": "UWiUWi", "__builtin_bitreverse8": "UcUc",
    "__builtin_bitreverse16": "UsUs", "__builtin_bitreverse32": "UZiUZi", "__builtin_bitreverse64": "UWiUWi",
    "__builtin_rotateleft8": "UcUcUc", "__builtin_rotateleft16": "UsUsUs", "__builtin_rotateleft32": "UZiUZiUZi",
    "__builtin_rotateleft64": "UWiUWiUWi", "__builtin_rotateright8": "UcUcUc", "__builtin_rotateright16": "UsUsUs",
    "__builtin_rotateright32": "UZiUZiUZi", "__builtin_rotateright64": "UWiUWiUWi", "__builtin_constant_p": "i.",
    "__builtin_classify_type": "i.", "__builtin_assume_aligned": "v*vC*z.", "__builtin_bcmp": "ivC*vC*z",
    "__builtin_memchr": "v*vC*iz", "__builtin_memcmp": "ivC*vC*z", "__builtin_memcpy": "v*v*vC*z",
    "__builtin_memmove": "v*v*vC*z", "__builtin_strchr": "c*cC*i", "__builtin_strcmp": "icC*cC*",
    "__builtin_strlen": "zcC*", "__builtin_strncmp": "icC*cC*z", "__builtin_wcschr": "w*wC*w",
    "__builtin_wcscmp": "iwC*wC*", "__builtin_wcslen": "zwC*", "__builtin_wcsncmp": "iwC*wC*z",
    "__builtin_wmemchr": "w*wC*wz", "__builtin_wmemcmp": "iwC*wC*z", "__builtin_wmemcpy": "w*w*wC*z",
    "__builtin_wmemmove": "w*w*wC*z", "__builtin_eh_return_data_regno": "iIi", "__builtin_launder": "v*v*",
    "__builtin_object_size": "zvC*i", "__builtin_dynamic_object_size": "zvC*i", "__builtin_expect": "LiLiLi",
    "__builtin_expect_with_probability": "LiLiLid", "__c11_atomic_is_lock_free": "bz",
    "__atomic_always_lock_free": "bzvCD*", "__atomic_is_lock_free": "bzvCD*", "memcpy": "v*v*vC*z",
    "memcmp": "ivC*vC*z", "memmove": "v*v*vC*z", "strcmp": "icC*cC*", "strncmp": "icC*cC*z", "memchr": "v*vC*iz",
    "strchr": "c*cC*i", "strlen": "zcC*", "wcschr": "w*wC*w", "wcscmp": "iwC*wC*", "wcslen": "zwC*",
    "wcsncmp": "iwC*wC*z", "wmemchr": "w*wC*wz", "wmemcmp": "iwC*wC*z", "wmemcpy": "w*w*wC*z",
    "wmemmove": "w*w*wC*z", "__builtin_assume": "vb", "__builtin_assume_separate_storage": "vvCD*vCD*",
    "__builtin_add_overflow": "b.", "__builtin_sub_overflow": "b.", "__builtin_mul_overflow": "b.",
    "__builtin_uadd_overflow": "bUiCUiCUi*", "__builtin_uaddl_overflow": "bULiCULiCULi*",
    "__builtin_uaddll_overflow": "bULLiCULLiCULLi*", "__builtin_usub_overflow": "bUiCUiCUi*",
    "__builtin_usubl_overflow": "bULiCULiCULi*", "__builtin_usubll_overflow": "bULLiCULLiCULLi*",
    "__builtin_umul_overflow": "bUiCUiCUi*", "__builtin_umull_overflow": "bULiCULiCULi*",
    "__builtin_umulll_overflow": "bULLiCULLiCULLi*", "__builtin_sadd_overflow": "bSiCSiCSi*",
    "__builtin_saddl_overflow": "bSLiCSLiCSLi*", "__builtin_saddll_overflow": "bSLLiCSLLiCSLLi*",
    "__builtin_ssub_overflow": "bSiCSiCSi*", "__builtin_ssubl_overflow": "bSLiCSLiCSLi*",
    "__builtin_ssubll_overflow": "bSLLiCSLLiCSLLi*", "__builtin_smul_overflow": "bSiCSiCSi*",
    "__builtin_smull_overflow": "bSLiCSLiCSLi*", "__builtin_smulll_overflow": "bSLLiCSLLiCSLLi*",
    "__builtin_addressof": "v*v&", "__builtin_function_start": "v*v&", "__builtin_char_memchr": "c*cC*iz",
    "__builtin_is_aligned": "bvC*z", "__builtin_align_up": "v*vC*z", "__builtin_align_down": "v*vC*z",
    "__builtin_os_log_format_buffer_size": "zcC*.", "__arithmetic_fence": "v.",
}
LIBRARY = frozenset({"memcpy", "memcmp", "memmove", "strcmp", "strncmp", "memchr", "strchr", "strlen", "wcschr",
                     "wcscmp", "wcslen", "wcsncmp", "wmemchr", "wmemcmp", "wmemcpy", "wmemmove"})
# custom type checking ('t'): the arguments keep their types (no conversion to a parameter type)
_CUSTOM = frozenset({"__builtin_classify_type", "__builtin_constant_p", "__builtin_fpclassify", "__builtin_isfinite",
                     "__builtin_isinf", "__builtin_isinf_sign", "__builtin_isnan", "__builtin_isnormal",
                     "__builtin_issubnormal", "__builtin_iszero", "__builtin_issignaling", "__builtin_isfpclass",
                     "__builtin_add_overflow", "__builtin_sub_overflow", "__builtin_mul_overflow",
                     "__builtin_is_aligned", "__builtin_align_up", "__builtin_align_down",
                     "__builtin_assume_aligned", "__builtin_launder", "__builtin_addressof",
                     "__builtin_function_start", "__arithmetic_fence", "__builtin_complex"})
# llvm::FPClassTest bits (__builtin_isfpclass)
_FC = {"snan": 1, "qnan": 2, "-inf": 4, "-normal": 8, "-subnormal": 16, "-zero": 32, "+zero": 64,
       "+subnormal": 128, "+normal": 256, "+inf": 512}


class SNaN(float):
    """A signaling NaN (__builtin_nans): Python's floats have none."""


def builtin_name(ev, name):
    """``name`` names the builtin (not a declaration of the user's that takes its place), else None."""
    b = ev.b
    found = b.lookup(name)
    if name in LIBRARY:
        if found is None:
            return name                 # (an implicit declaration of a library function is the builtin)
        data = b.nodes[found]
        if data.get("kind") != M.FUNC or data.get("storage") == "static":
            return None
        return name
    if name.startswith(("__builtin_", "__atomic_", "__c11_atomic_")) or name == "__arithmetic_fence":
        if found is not None and b.nodes[found].get("kind") != M.FUNC:
            return None
        return name
    return None


def signature(ev, name):
    """[returned, parameters …] full types of a builtin's type string, or None."""
    cache = ev._signatures
    if name not in cache:
        text = SIGNATURES.get(name)
        cache[name] = None if text is None or not hasattr(ev.b, "builtin_signature_types") else \
            ev.b.builtin_signature_types(text, ev.b.builtin_target())
    return cache[name]


def ft_ct(t):
    """A builtin full type ("b", name …) / ("p", …) as the evaluator's ctype, or None."""
    derivs = []
    while t is not None and t[0] == "p":
        derivs.append(PTR)
        t = t[1]
    if t is None or t[0] != "b":
        return None
    return t[1], tuple(derivs)


def result_type(ev, name):
    """(ctype, dims) of what a builtin returns (its type string), or None."""
    if name in _CUSTOM:
        return None             # (custom type checking: the type string is not the result's - c_types' builtin_call_ft)
    sig = signature(ev, name)
    if not sig or sig[0] is None:
        return None
    ct = ft_ct(sig[0])
    return None if ct is None else (ct, [])


def _int_result(ev, name, value):
    sig = signature(ev, name)
    ret = sig[0] if sig else None
    found = ev.int_type(ret[1]) if ret is not None and ret[0] == "b" else None
    if ret is not None and ret[0] == "b" and ret[1] == "_Bool":
        found = (8, False)
    bits, signed = found or (32, True)
    return Int(value, bits, signed)


def _arg(ev, name, args, index, depth):
    """Argument ``index`` evaluated and converted to the builtin's parameter type (the implicit conversion of the
    call), or None."""
    if index >= len(args):
        return None
    value = ev.evaluate(args[index], depth + 1)
    if value is None or name in _CUSTOM:
        return value
    sig = signature(ev, name)
    t = sig[index + 1] if sig and index + 1 < len(sig) else None
    ct = ft_ct(t) if t is not None else None
    if ct is None:
        return value
    return ev.convert(value, ct)


def call(ev, e, depth):
    """The value of a call (Clang's evaluator), or None with Clang's note."""
    b = ev.b
    open_at = b.op_after(e["callee"], "(") if hasattr(b, "op_after") else None
    close_at = b.end_of(e) if hasattr(b, "end_of") else None
    ev.arg_bounds.append((open_at + 1, close_at - 2) if open_at is not None and close_at is not None else None)
    try:
        return _call(ev, e, depth)
    finally:
        ev.arg_bounds.pop()


def _call(ev, e, depth):
    callee = e["callee"]
    args = e["arguments"]
    if callee["type"] != "Identifier":
        ev._ff("sub", e)                # (a call through a pointer: not a constant)
        return None
    name = builtin_name(ev, callee["name"])
    if callee["name"] == "__builtin_choose_expr" and name is not None and len(args) == 3:
        # (a ChooseExpr: the condition is an integer constant expression, Sema; the chosen operand is the value)
        cond = ev.ice_value(args[0])
        if cond is None:
            return None
        chosen = args[1] if cond else args[2]
        found = ev.evaluate(chosen, depth + 1)
        if found is None:
            ev._lift_read(chosen, e, outside=2)     # (the lvalue read is the ChooseExpr's: outside its own call)
        return found
    if name is None or name not in SIGNATURES:
        if name is None and ev.folding:
            # (VisitCallExpr: the arguments are evaluated before the function is checked: the first one that is
            # not a constant has the note — `f(p)` with a parameter `p` is at `p`; audit9 O)
            for argument in args:
                if ev.evaluate(argument, depth + 1) is None:
                    return None
        ev._ff("sub", e)                # (a function that is not a constant-evaluated builtin)
        return None
    if not ev.folding:
        # (an integer constant expression: Clang's CheckEvalInICE folds the call, in a constant context)
        found, effects = ev.fold(e, constant=True)
        return found if isinstance(found, Int) and not effects and not ev.last_ub else None
    if name in LIBRARY:
        ev._cce("sub", e)               # (C: a call to strlen … is not a constant expression, folded all the same)
    found = _builtin(ev, name, e, args, depth)
    if found is None:
        if name.removeprefix("__builtin_") in LIBRARY and any(
                isinstance(value, Ptr) and value.base is None for value in (
                    _arg(ev, name, args, i, depth) for i in range(len(args)))):
            ev._ff("other", e)          # (note_constexpr_access_null)
        ev._ff("sub", e)                # (Error(E))
    return found


def _builtin(ev, name, e, args, depth):
    short = name[len("__builtin_"):] if name.startswith("__builtin_") else name
    pbits = ev.layout["pointer"][0] * 8

    def arg(i):
        return _arg(ev, name, args, i, depth)

    def ints(*indexes):
        out = []
        for i in indexes:
            v = arg(i)
            if not isinstance(v, Int):
                return None
            out.append(v)
        return out

    def unsigned(v):
        return v.value & ((1 << v.bits) - 1)

    # -- integer bit builtins ------------------------------------------------------------------------------------
    for prefix in ("bswap", "bitreverse"):
        if short.startswith(prefix):
            got = ints(0)
            if got is None:
                return None
            v = got[0]
            raw = unsigned(v)
            if prefix == "bswap":
                out = int.from_bytes(raw.to_bytes(v.bits // 8, "little"), "big")
            else:
                out = int(format(raw, f"0{v.bits}b")[::-1], 2)
            return Int(out, v.bits, v.signed)
    if short in ("clz", "clzl", "clzll", "clzs", "ctz", "ctzl", "ctzll", "ctzs", "popcount", "popcountl",
                 "popcountll", "parity", "parityl", "parityll", "ffs", "ffsl", "ffsll", "clrsb", "clrsbl", "clrsbll"):
        got = ints(0)
        if got is None:
            return None
        v = got[0]
        raw = unsigned(v)
        if short.startswith("clz"):
            if raw == 0:
                return None             # (undefined for 0: Error)
            return _int_result(ev, name, v.bits - raw.bit_length())
        if short.startswith("ctz"):
            if raw == 0:
                return None
            return _int_result(ev, name, (raw & -raw).bit_length() - 1)
        if short.startswith("popcount"):
            return _int_result(ev, name, bin(raw).count("1"))
        if short.startswith("parity"):
            return _int_result(ev, name, bin(raw).count("1") % 2)
        if short.startswith("ffs"):
            return _int_result(ev, name, 0 if raw == 0 else (raw & -raw).bit_length())
        signed = v.value if v.signed else raw
        significant = (signed if signed >= 0 else ~signed).bit_length() + 1
        return _int_result(ev, name, v.bits - significant)
    if short.startswith(("rotateleft", "rotateright")):
        got = ints(0, 1)
        if got is None:
            return None
        v, amount = got
        n = unsigned(amount) % v.bits
        raw = unsigned(v)
        if short.startswith("rotateright"):
            n = (v.bits - n) % v.bits
        out = ((raw << n) | (raw >> (v.bits - n))) & ((1 << v.bits) - 1) if n else raw
        return Int(out, v.bits, v.signed)
    if short == "classify_type":
        return Int(classify_type(ev, args[0]) if args else -1)
    if short == "constant_p":
        return _constant_p(ev, args[0], depth) if len(args) == 1 else None
    if short == "eh_return_data_regno":
        got = ints(0)
        if got is None:
            return None
        return Int(got[0].value if got[0].value in (0, 1) else -1)
    if short in ("expect", "expect_with_probability"):
        return arg(0)
    if short in ("object_size", "dynamic_object_size"):
        return _object_size(ev, name, args, depth)
    if short in ("c11_atomic_is_lock_free", "atomic_always_lock_free", "atomic_is_lock_free") \
            or name in ("__c11_atomic_is_lock_free", "__atomic_always_lock_free", "__atomic_is_lock_free"):
        return _lock_free(ev, name, args, depth)
    if short in ("is_aligned", "align_up", "align_down", "assume_aligned"):
        return _alignment(ev, name, short, e, args, depth)
    if short in ("launder",):
        return ev.evaluate(args[0], depth + 1) if args else None
    if short in ("addressof", "function_start"):
        return ev.address(args[0], depth + 1) if args else None
    if short.endswith("_overflow"):
        # (the result is stored through the third argument: an object the evaluation did not create)
        for i in range(min(2, len(args))):
            if ev.evaluate(args[i], depth + 1) is None:
                return None
        if len(args) > 2 and ev.evaluate(args[2], depth + 1) is None:
            return None
        ev._ff("other", e)
        return None
    if short in ("strlen", "wcslen"):
        return _strlen(ev, name, args, depth)
    if short in ("strcmp", "strncmp", "wcscmp", "wcsncmp", "memcmp", "bcmp", "wmemcmp"):
        return _compare(ev, name, short, e, args, depth)
    if short in ("strchr", "wcschr", "memchr", "wmemchr", "char_memchr"):
        return _find(ev, name, short, e, args, depth)
    if short in ("memcpy", "memmove", "wmemcpy", "wmemmove"):
        for i in range(min(3, len(args))):
            if ev.evaluate(args[i], depth + 1) is None:
                return None
        ev._ff("other", e)              # (it writes an object the evaluation did not create)
        return None
    # -- floating (c_float: each in its format) -------------------------------------------------------------------
    fmt = _builtin_format(ev, short)
    if short.startswith(("huge_val", "inf")):
        return F.make(F.R("inf"), fmt)
    if short.startswith(("nan", "nans")) and short[:3] == "nan":
        return _nan(ev, args, short.startswith("nans"), fmt)
    if short.startswith(("fabs", "copysign", "fmax", "fmin")):
        a = arg(0)
        if not isinstance(a, float):
            return None
        x = F.exact(F.convert(a, fmt))
        if short.startswith("fabs"):
            return F.make(F.R(x.kind, False, x.q), fmt)
        c = arg(1)
        if not isinstance(c, float):
            return None
        y = F.exact(F.convert(c, fmt))
        if short.startswith("copysign"):
            return F.make(F.R(x.kind, y.neg, x.q), fmt)
        if x.is_nan():
            return F.make(y, fmt)
        if y.is_nan():
            return F.make(x, fmt)
        order = F.compare(x, y)
        if order == 0 and x.is_zero() and y.is_zero() and x.neg != y.neg:   # (maxnum / minnum: +0 against -0)
            take_x = (not x.neg) if short.startswith("fmax") else x.neg
        else:
            take_x = order >= 0 if short.startswith("fmax") else order <= 0
        return F.make(x if take_x else y, fmt)
    if short in ("isinf", "isinf_sign", "isfinite", "isnan", "isnormal", "issubnormal", "iszero", "issignaling",
                 "isfpclass", "fpclassify"):
        return _classification(ev, short, args, depth)
    if short == "arithmetic_fence" or name == "__arithmetic_fence":
        return arg(0)
    if short == "complex":
        re_, im = arg(0), arg(1)
        if isinstance(re_, float) and isinstance(im, float) and F.fmt_of(re_) == F.fmt_of(im):
            return F.Cx(re_, im)
        return None
    if short == "os_log_format_buffer_size":
        size = os_log_buffer_size(ev, args)
        return None if size is None else _int_result(ev, name, size)
    return None                         # (__builtin_assume …: no value)


def classify_type(ev, e):
    """GCCTypeClass of an argument's type (EvaluateBuiltinClassifyType): void 0, integer 1 (char, enum in C),
    bool 4, pointer 5 (arrays and functions too), real float 8, complex 9, struct 12, union 13, vector 19."""
    typed = ev.type_of(e)
    resolved = ev.resolve(typed) if typed is not None else None
    if resolved is None or resolved[0] is None:
        t = ev.b.expr_ft(e) if hasattr(ev.b, "expr_ft") else None
        return _classify_ft(ev, t)
    ct = resolved[0]
    if ct[1]:
        return 5
    base = ct[0]
    if isinstance(base, int):
        category = ev.b.nodes[base].get("category")
        return {"struct": 12, "union": 13, "enum": 1}.get(category, -1)
    if not isinstance(base, str):
        return _classify_ft(ev, ev.b.expr_ft(e) if hasattr(ev.b, "expr_ft") else None)
    words = base.split()
    if "_Complex" in words:
        return 9
    if "void" in words:
        return 0
    if "_Bool" in words:
        return 4
    if ev.int_type(base) is not None:
        return 1
    if any(w in words for w in ("float", "double", "_Float128", "__float128", "_Float32", "_Float64", "_Float16",
                                "__fp16", "__bf16")):
        return 8
    return -1


def _classify_ft(ev, t):
    if t is None:
        return -1
    kind = t[0]
    if kind in ("p", "a", "f"):
        return 5
    if kind == "s":
        return 13 if ev.b.nodes[t[1]].get("category") == "union" else 12
    if kind == "e":
        return 1
    if kind == "b":
        name = t[1]
        if name == "void":
            return 0
        if name == "_Bool":
            return 4
        if name.startswith("_Complex"):
            return 9
        if name in ("float", "double", "long double", "__float128", "_Float16", "__fp16", "__bf16"):
            return 8
        return 1
    return -1


def _constant_p(ev, operand, depth):
    """EvaluateBuiltinConstantP (speculative: no note of it stays): 1 for an arithmetic value or a null / integer
    pointer or a pointer to the start of a string literal folded without side effects; else 0 in a constant
    context or when the operand has side effects, and no value otherwise."""
    saved = ev.folding, ev.side_effect, ev.notes, ev.hard
    ev.folding, ev.side_effect, ev.notes, ev.hard = True, False, [], False
    try:
        found = ev.evaluate(operand, depth + 1)
        effects = ev.side_effect
    finally:
        ev.folding, ev.side_effect, ev.notes, ev.hard = saved
    if isinstance(found, Ptr):
        constant = found.base is None or (found.base[0] == "str" and found.nbytes == 0)
    else:
        constant = isinstance(found, (Int, float))
    if constant and not effects:
        return Int(1)
    if ev.constant_context or _has_side_effects(operand):
        return Int(0)
    return None


def _strlen(ev, name, args, depth):
    pointer = _arg(ev, name, args, 0, depth)
    if not isinstance(pointer, Ptr):
        return None
    if pointer.base is None:
        return None
    wide = "wcs" in name
    count = 0
    element = (("int" if wide else "char"), ())
    while count < 1 << 20:
        unit = ev.read(pointer, args[0])
        if not isinstance(unit, Int):
            path = pointer.path if pointer.path is not None else (-1,)
            if not count and pointer.base[0] == "str" and len(path) == 1 and isinstance(path[0], int):
                # (one past the end: the read fails; farther: note_constexpr_array_index)
                ev._ff("read" if path[0] == len(pointer.base[1]) else "other", args[0])
            return None
        if unit.value == 0:
            return _int_result(ev, name, count)
        pointer = ev.adjust(pointer, 1, (element, []))
        count += 1
    return None


def _one_byte(ev, pointer):
    """The elements a pointer designates are one-byte characters (memcmp / memchr)."""
    if pointer.base is None:
        return False
    if pointer.base[0] == "str":
        return bool(pointer.base[1]) and pointer.base[1][0].bits == 8
    typed = ev.base_type(pointer.base)
    resolved = ev.resolve(typed) if typed is not None and typed[0] is not None else None
    if resolved is None or resolved[0] is None:
        return False
    ct = resolved[0]
    base = ct[0]
    return isinstance(base, str) and "char" in base.split() and all(d == ARR for d in ct[1])


def _compare(ev, name, short, e, args, depth):
    first = _arg(ev, name, args, 0, depth)
    if not isinstance(first, Ptr):
        return None
    second = _arg(ev, name, args, 1, depth)
    if not isinstance(second, Ptr):
        return None
    limit = None
    if short not in ("strcmp", "wcscmp"):
        n = _arg(ev, name, args, 2, depth)
        if not isinstance(n, Int):
            return None
        limit = n.value & ((1 << n.bits) - 1)
    if limit == 0:
        return Int(0)
    if first.path is None or second.path is None or first.base is None or second.base is None:
        return None
    raw = short in ("memcmp", "bcmp")
    if raw and not (_one_byte(ev, first) and _one_byte(ev, second)):
        ev._ff("other", e)              # (memcmp of other elements: not supported)
        return None
    wide = short.startswith(("wcs", "wmem"))
    stop = short in ("strcmp", "strncmp", "wcscmp", "wcsncmp")
    element = (("int" if wide else "char"), ())
    while limit is None or limit > 0:
        a, c = ev.read(first), ev.read(second)
        if not isinstance(a, Int) or not isinstance(c, Int):
            return None
        av, cv = (a.value, c.value) if wide else (a.value & 0xFF, c.value & 0xFF)
        if av != cv:
            return Int(-1 if av < cv else 1)
        if stop and av == 0:
            return Int(0)
        first, second = ev.adjust(first, 1, (element, [])), ev.adjust(second, 1, (element, []))
        if limit is not None:
            limit -= 1
    return Int(0)


def _find(ev, name, short, e, args, depth):
    pointer = _arg(ev, name, args, 0, depth)
    if not isinstance(pointer, Ptr):
        return None
    wanted = _arg(ev, name, args, 1, depth)
    if not isinstance(wanted, Int):
        return None
    limit = None
    if short not in ("strchr", "wcschr"):
        n = _arg(ev, name, args, 2, depth)
        if not isinstance(n, Int):
            return None
        limit = n.value & ((1 << n.bits) - 1)
    if limit == 0:
        return Ptr.integer(0)
    if pointer.base is None or pointer.path is None:
        return None
    if short in ("memchr",) and not _one_byte(ev, pointer):
        ev._ff("other", e)
        return None
    wide = short.startswith(("wcs", "wmem"))
    stop = short in ("strchr", "wcschr")
    if short == "strchr":
        bits, signed = 8, ev.char_signed
        if Int(wanted.value, bits, signed).value != wanted.value:
            return Ptr.integer(0)       # (strchr of an int that is not a char: never found)
    desired = wanted.value if wide else wanted.value & 0xFF
    element = (("int" if wide else "char"), ())
    while limit is None or limit > 0:
        unit = ev.read(pointer)
        if not isinstance(unit, Int):
            return None
        value = unit.value & ((1 << unit.bits) - 1) if not wide else unit.value & 0xFFFFFFFF
        if value == (desired & 0xFFFFFFFF if wide else desired):
            return pointer
        if stop and unit.value == 0:
            break
        pointer = ev.adjust(pointer, 1, (element, []))
        if limit is not None:
            limit -= 1
    return Ptr.integer(0)


def _nan(ev, args, signaling, fmt="double"):
    """TryEvaluateBuiltinNaN: the argument is a string literal, empty or an integer (C's strtoull form)."""
    if not args:
        return None
    a = args[0]
    while a.get("type") == "CastExpression":
        a = a["operand"]
    if a.get("type") != "StringLiteral":
        return None
    text = "".join(p[p.index('"') + 1:-1] for p in a["parts"])
    if text and _llvm_integer(text) is None:
        return None
    return F.make(F.R("snan" if signaling else "nan"), fmt)


def _llvm_integer(text):
    """StringRef::getAsInteger(0, …): 0x / 0b / 0o / a leading 0 choose the radix; the whole text is digits."""
    low = text.lower()
    radix, digits = 10, text
    if low.startswith("0x"):
        radix, digits = 16, text[2:]
    elif low.startswith("0b"):
        radix, digits = 2, text[2:]
    elif low.startswith("0o"):
        radix, digits = 8, text[2:]
    elif text.startswith("0") and len(text) > 1:
        radix, digits = 8, text[1:]
    try:
        return int(digits, radix) if digits and digits.isalnum() else None
    except ValueError:
        return None


def _classification(ev, short, args, depth):
    """The classification builtins: of the value in its own format (a float stays a float; an integer argument
    is converted to double)."""
    index = 5 if short == "fpclassify" else 0
    if len(args) <= index:
        return None
    value = ev.evaluate(args[index], depth + 1)
    if isinstance(value, Int):
        value = F.convert(value.value, "double")
    if not isinstance(value, float):
        return None
    category, negative = F.classify(value)
    nan = category in ("nan", "snan")
    if short == "fpclassify":
        chosen = {"nan": 0, "snan": 0, "inf": 1, "normal": 2, "subnormal": 3, "zero": 4}[category]
        found = ev.evaluate(args[chosen], depth + 1)
        return ev.convert(found, ("int", ())) if found is not None else None
    if short == "isinf_sign":
        return Int((-1 if negative else 1) if category == "inf" else 0)
    if short == "isfpclass":
        mask = ev.evaluate(args[1], depth + 1) if len(args) > 1 else None
        if not isinstance(mask, Int):
            return None
        key = category if nan else ("-" if negative else "+") + category
        key = {"nan": "qnan"}.get(key, key)
        return Int(int(bool(_FC[key] & mask.value)))
    result = {"isinf": category == "inf", "isfinite": not nan and category != "inf", "isnan": nan,
              "isnormal": category == "normal", "issubnormal": category == "subnormal", "iszero": category == "zero",
              "issignaling": category == "snan"}[short]
    return Int(int(result))


def _builtin_format(ev, short):
    """The floating format of a floating builtin from its name (`…f` float, `…l` long double, `…f128`, `…f16`)."""
    if short.endswith("f128"):
        return "quad"
    if short.endswith("f16"):
        return "half"
    if short.endswith("l") and short not in ("isnormal",):
        return ev.float_format("long double")
    if short.endswith("f") and short not in ("inf",):
        return "single"
    return "double"


def _object_size(ev, name, args, depth):
    """tryEvaluateBuiltinObjectSize: the bytes from the pointer to the end of the object (types 0 / 2) or of the
    closest subobject (types 1 / 3); else (type & 2) ? 0 : -1 when the operand has side effects, no value
    otherwise."""
    kind = ev.evaluate(args[1], depth + 1) if len(args) > 1 else None
    if not isinstance(kind, Int):
        return None
    t = kind.value & 3
    saved = ev.side_effect, ev.notes, ev.hard
    operand = args[0]
    while operand.get("type") == "CastExpression":
        target = ev.b.type_name(operand["target"])
        resolved = ev.resolve((target, [])) if target is not None else None
        if resolved is None or resolved[0] is None or resolved[0][1][:1] != (PTR,):
            break
        operand = operand["operand"]
    pointer = ev.evaluate(operand, depth + 1)
    ev.side_effect, ev.notes, ev.hard = saved
    size = None
    if isinstance(pointer, Ptr) and not pointer.as_int and pointer.base is not None and pointer.nbytes is not None:
        if pointer.nbytes < 0:
            size = 0
        else:
            end = _end_offset(ev, t, pointer)
            if end is not None:
                size = max(0, end - pointer.nbytes)
    if size is not None:
        return _int_result(ev, name, size)
    if _has_side_effects(args[0]):
        return _int_result(ev, name, 0 if t & 2 else -1)
    return None


def _end_offset(ev, t, pointer):
    path = pointer.path
    complete = path is not None and not path
    if path is not None and path and isinstance(path[0], int):
        typed = ev.base_type(pointer.base)
        resolved = ev.resolve(typed) if typed is not None and typed[0] is not None else None
        if resolved is not None and resolved[0] is not None and resolved[0][1][:1] == (ARR,) \
                and (not resolved[1] or resolved[1][0] is None) and len(path) == 1:
            complete = True             # (isMostDerivedAnUnsizedArray)
    if not (t & 1) or path is None or complete:
        if t == 3 and not complete:
            return None
        if pointer.base[0] not in ("var", "cl"):
            return None                 # (getObjectType: a declared object or a compound literal only)
        size = ev.complete_size(pointer.base)
        return size if isinstance(size, int) else None
    # the closest subobject: what the designator ends at
    bound = ev.path_bound(pointer) if path and isinstance(path[-1], int) else None
    element = _designated_type(ev, pointer)
    each = ev.object_size(element) if element is not None else None
    if each is None:
        return None
    if path and isinstance(path[-1], int):
        if bound is None:
            return None
        remaining = 0 if bound <= path[-1] else bound - path[-1]
    else:
        remaining = 0 if path and path[-1] == "\x00past" else 1
    return pointer.nbytes + each * remaining


def _designated_type(ev, pointer):
    """(ct, dims) of the object the designator ends at (its MostDerivedType), or None."""
    b = ev.b
    typed = ev.base_type(pointer.base)
    for entry in pointer.path:
        resolved = ev.resolve(typed) if typed is not None and typed[0] is not None else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if entry == "\x00past":
            continue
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
    return typed


def _lock_free(ev, name, args, depth):
    """__atomic_always_lock_free / __atomic_is_lock_free / __c11_atomic_is_lock_free: a power-of-two size not
    above the target's widest inline atomic (MaxAtomicInlineWidth, from the profile's macros: x86-64 8 bytes,
    AArch64 16, arm-linux-musleabi 0 — target.max_atomic_inline) is lock free for c11, a size of 1, a null object
    pointer, or an object aligned to the size; else __atomic_always_lock_free is 0 and the others not a constant."""
    size = _arg(ev, name, args, 0, depth)
    if not isinstance(size, Int):
        return None
    n = size.value & ((1 << size.bits) - 1)
    inline = ev.layout.get("max_atomic_inline", (8,))[0] if isinstance(ev.layout.get("max_atomic_inline"),
                                                                       tuple) else 8
    if n and n & (n - 1) == 0 and n <= inline:
        if name == "__c11_atomic_is_lock_free" or n == 1 or (len(args) > 1 and ev.b.null_constant(args[1])
                                                             is True):
            return _int_result(ev, name, 1)
        if len(args) > 1:
            operand = args[1]
            while operand.get("type") == "CastExpression" and False:
                operand = operand["operand"]
            pointee = ev.pointee(operand)
            sa = ev.size_align(*pointee) if pointee is not None and pointee[0] is not None else None
            if sa is not None and sa[1] >= n:
                return _int_result(ev, name, 1)
    if name == "__atomic_always_lock_free":
        return _int_result(ev, name, 0)
    return None


def _alignment(ev, name, short, e, args, depth):
    """__builtin_is_aligned / align_up / align_down / assume_aligned (ExprConstant.cpp)."""
    if len(args) < 2:
        return None
    value = ev.evaluate(args[0], depth + 1)
    if value is None:
        return None
    align = ev.evaluate(args[1], depth + 1)
    if not isinstance(align, Int):
        return None
    a = align.value
    if a <= 0 or a & (a - 1):
        ev._ff("other", args[1])
        return None
    if isinstance(value, Int) and short != "assume_aligned":
        raw = value.value & ((1 << value.bits) - 1)
        if short == "is_aligned":
            return _int_result(ev, name, int(raw & (a - 1) == 0))
        out = (raw + a - 1) & ~(a - 1) if short == "align_up" else raw & ~(a - 1)
        return Int(out, value.bits, value.signed)
    if not isinstance(value, Ptr) or value.as_int:
        return None
    offset = value.nbytes
    if short == "assume_aligned" and len(args) > 2:
        extra = ev.evaluate(args[2], depth + 1)
        if not isinstance(extra, Int):
            return None
        offset = None if offset is None else offset - (extra.value & ((1 << extra.bits) - 1))
    if offset is None:
        return None
    base_align = _base_alignment(ev, value)
    if short == "assume_aligned":
        if value.base is not None and (base_align is None or base_align < a):
            if base_align is None:
                return None
            ev._cce("other", args[0])
            return None
        if offset % a:
            ev._cce("other", args[0])
            return None
        return value
    if base_align is None:
        return None
    at_offset = base_align if offset == 0 else min(base_align, offset & -offset)
    if short == "is_aligned":
        if at_offset >= a:
            return _int_result(ev, name, 1)
        if base_align >= a:
            return _int_result(ev, name, 0)
        ev._ff("other", args[0])
        return None
    if at_offset >= a:
        return value
    if base_align >= a:
        new = (offset // a) * a if short == "align_down" else -(-offset // a) * a
        return Ptr(value.base, value.path if new == offset else None, value.nbytes + (new - offset))
    ev._ff("other", args[0])
    return None


def _base_alignment(ev, pointer):
    """getBaseAlignment: the declared alignment of the base object (its _Alignas / aligned), or its type's."""
    base = pointer.base
    if base is None:
        return None
    b = ev.b
    if base[0] == "var":
        typed = ev.base_type(base)
        sa = ev.size_align(*typed) if typed is not None and typed[0] is not None else None
        if sa is None:
            return None
        aligns = getattr(b, "var_aligns", {})
        if base[1] in aligns:
            return aligns[base[1]]      # (getDeclAlign: the attribute's alignment only, even below the type's)
        return sa[1]
    if base[0] == "func":
        return 4                        # (GCC extension: alignof(function) is 32 bits)
    typed = ev.base_type(base)
    sa = ev.size_align(*typed) if typed is not None and typed[0] is not None else None
    return None if sa is None else sa[1]


_PRINTF = None


def os_log_buffer_size(ev, args):
    """OSLogBufferLayout::size of `__builtin_os_log_format_buffer_size(format, args…)` (clang's OSLog.cpp): 2
    bytes, and for each item 2 bytes and its data — an argument's size after the default promotions (a
    string, a pointer: the pointer), 0 for `%m`, an int for a `%.<n>s` length, 8 for a `%{mask.…}` mask, the `*`
    width / precision arguments — read from the format as clang's printf parser reads it."""
    import re
    global _PRINTF
    if _PRINTF is None:
        _PRINTF = re.compile(r"%(?:\{(?P<annot>[^}]*)\})?(?P<pos>\d+\$)?(?P<flags>[-+ #0']*)"
                             r"(?P<width>\*(?:\d+\$)?|\d+)?(?:\.(?P<prec>\*(?:\d+\$)?|\d*))?"
                             r"(?P<len>hh|h|ll|l|j|z|t|L|q)?(?P<conv>[%a-zA-Z@])")
    if not args:
        return None
    literal = args[0]
    while literal.get("type") == "CastExpression":
        literal = literal["operand"]
    if literal.get("type") != "StringLiteral":
        return None
    text = "".join(p[p.index('"') + 1:-1] for p in literal["parts"])
    rest = args[1:]
    position = 0
    sizes = []

    def size_of(index):
        if index >= len(rest):
            return None
        typed = ev.type_of(rest[index])
        resolved = ev.resolve(typed) if typed is not None else None
        if resolved is None or resolved[0] is None:
            return None
        ct, dims = resolved
        if ct[1][:1] in ((ARR,), (FUN,)):
            return ev.layout["pointer"][0]
        if not ct[1] and isinstance(ct[0], str):
            if ev.int_type(ct[0]) is not None and ev.int_type(ct[0])[0] < 32:
                return ev.layout["int"][0]
            if ct[0].split() == ["float"]:
                return ev.layout["double"][0]
        found = ev.size_align(ct, dims)
        return None if found is None else found[0]

    for m in _PRINTF.finditer(text):
        conv = m["conv"]
        if conv == "%":
            continue
        annot = m["annot"] or ""
        mask = any(part.strip().startswith("mask.") for part in annot.split(","))
        items = []
        if mask:
            items.append(8)
        if m["width"] and m["width"].startswith("*"):
            items.append(size_of(position))
            position += 1
        count = None
        prec = m["prec"]
        if conv in ("s", "S", "P"):
            if prec is None:
                if conv == "P":
                    break                       # (the length of a %P is required: clang stops reading)
            elif prec.startswith("*"):
                count = size_of(position)
                position += 1
            elif prec != "":
                count = ev.layout["int"][0]
        elif prec is not None and prec.startswith("*"):
            items.append(size_of(position))
            position += 1
        if count is not None:
            items.append(count)
        if conv == "m":
            items.append(0)
        else:
            items.append(size_of(position))
            position += 1
        if None in items:
            return None
        sizes.extend(items)
    return 2 + sum(2 + size for size in sizes)
