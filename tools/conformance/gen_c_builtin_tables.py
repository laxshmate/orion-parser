"""Generate Orion's tables of Clang's builtins (spec §12.17.1) from Clang 18.1.8's sources.

    python tools/conformance/gen_c_builtin_tables.py SOURCES TBLGEN_OUTPUT

SOURCES holds, from llvmorg-18.1.8: clang/include/clang/Basic/{Builtins,BuiltinsX86,BuiltinsX86_64,BuiltinsARM,
BuiltinsAArch64}.def, AArch64SVEACLETypes.def (as sve_types.def), clang/lib/Sema/SemaChecking.cpp and
llvm/include/llvm/TargetParser/X86TargetParser.def.
TBLGEN_OUTPUT holds arm_sve_sme_incl.td and the output of clang-tblgen 18.1.8 (-I the .td directory):
  --gen-arm-neon-sema arm_neon.td -o neon_sema.inc      --gen-arm-neon-sema arm_fp16.td -o fp16_sema.inc
  --gen-arm-sve-sema-rangechecks arm_sve.td -o sve_ranges.inc   --gen-arm-sve-builtins arm_sve.td -o sve_builtins.inc
  --gen-arm-sme-sema-rangechecks arm_sme.td -o sme_ranges.inc   --gen-arm-sme-builtins arm_sme.td -o sme_builtins.inc
  --gen-arm-mve-builtin-sema arm_mve.td -o mve_sema.inc  --gen-arm-mve-builtin-def arm_mve.td -o mve_def.inc
  --gen-arm-cde-builtin-sema arm_cde.td -o cde_sema.inc  --gen-arm-cde-builtin-def arm_cde.td -o cde_def.inc
It writes src/orionparser/languages/c/clang_builtins.py and src/orionparser/graph/c_builtin_args.py.
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
B = sys.argv[1].rstrip("/\\") + "/"
T = sys.argv[2].rstrip("/\\") + "/"
OUT1 = str(REPO / "src/orionparser/languages/c/clang_builtins.py")
OUT2 = str(REPO / "src/orionparser/graph/c_builtin_args.py")

ENTRY = re.compile(r"^([A-Z_]*BUILTIN)\(\s*([A-Za-z_0-9]+)\s*,\s*\"([^\"]*)\"\s*,\s*\"([^\"]*)\"(.*)$", re.M)

def entries(text):
    for kind, name, ty, attrs, rest in ENTRY.findall(text):
        if kind == "LANGBUILTIN" and not re.search(r"ALL_LANGUAGES|ALL_GNU_LANGUAGES", rest):
            continue
        if kind == "LIBBUILTIN" and re.search(r"ALL_MS_LANGUAGES|CXX_LANG", rest) and "ALL_LANGUAGES" not in rest \
                and "ALL_GNU" not in rest:
            continue
        yield kind, name, ty, attrs

def section(text, macro):
    m = re.search(r"#ifdef " + macro + r"\n(.*?)#endif", text, re.S)
    return m.group(1) if m else ""

def ice_args(ty):
    """Indexes of the arguments a builtin type string marks `I` (integer constant expression), or None."""
    i, n, out, index = 0, len(ty), [], -1
    def one(i):
        ice = False
        while i < n and ty[i] in "LZWNOSUI":
            if ty[i] == "I":
                ice = True
            if ty[i] == "S" and i + 1 < n and ty[i + 1] == "J":
                break
            i += 1
        if i >= n:
            raise ValueError
        c = ty[i]
        if c in "VqE":
            i += 1
            while i < n and ty[i].isdigit():
                i += 1
            _, i = one(i)
        elif c == "X":
            _, i = one(i + 1)
        elif c == "Q":
            i += 2
        elif c == "S" and ty[i + 1:i + 2] == "J":
            i += 2
        elif c in "vbcsihxyfdzwFGHMaAYPJKp":
            i += 1
        else:
            raise ValueError(c)
        while i < n and ty[i] in "*&CDR0123456789":
            i += 1
        return ice, i
    while i < n:
        if ty[i] == ".":
            break
        ice, i = one(i)
        if index >= 0 and ice:
            out.append(index)
        index += 1
    PARAMS[0] = index
    return tuple(out)


PARAMS = [0]

ARITY = {}


def names_and_ice(texts, family):
    names, ice = set(), {}
    ARITY.setdefault(family, {})
    for text in texts:
        for kind, name, ty, attrs in entries(text):
            if not name.startswith("__") or not ty:
                continue        # (an empty type: reachable only through a header's __clang_arm_builtin_alias)
            names.add(name)
            if "t" in attrs:
                continue
            try:
                found = ice_args(ty)
                ARITY[family][name] = (PARAMS[0], ty.endswith("."), ty)
            except (ValueError, IndexError):
                continue
            if found:
                ice[name] = found
    return names, ice

read = lambda p: open(p, encoding="utf-8").read()
generic = read(B + "Builtins.def")
x86 = read(B + "BuiltinsX86.def") + read(B + "BuiltinsX86_64.def")
arm = read(B + "BuiltinsARM.def")
a64 = read(B + "BuiltinsAArch64.def")
neon = section(read(T + "neon_sema.inc"), "GET_NEON_BUILTINS") + section(read(T + "fp16_sema.inc"), "GET_NEON_BUILTINS")
sve = section(read(T + "sve_builtins.inc"), "GET_SVE_BUILTINS")
sme = section(read(T + "sme_builtins.inc"), "GET_SME_BUILTINS")
mve = read(T + "mve_def.inc")
cde = read(T + "cde_def.inc")
G, GI = names_and_ice([generic], "GENERIC")
X, XI = names_and_ice([x86], "X86")
A, AI = names_and_ice([arm, neon, mve, cde], "ARM")
A64, A64I = names_and_ice([a64, neon, sve, sme], "AARCH64")
print("names", len(G), len(X), len(A), len(A64), "ice", len(GI), len(XI), len(AI), len(A64I), file=sys.stderr)

sema = read(B + "SemaChecking.cpp").split("\n")
def region(fn):
    start = next(i for i, l in enumerate(sema) if l.startswith("bool Sema::" + fn + "("))
    end = next(i for i in range(start + 1, len(sema)) if sema[i] == "}")
    return sema[start:end]
def parse_x86(fn):
    out, names, cur = {}, [], {}
    for l in region(fn):
        m = re.match(r"\s*case X86::BI(\w+):", l)
        if m:
            names.append(m[1]); continue
        for k, v in re.findall(r"\b(i|l|u|ArgNum)\s*=\s*(\d+)", l):
            cur[k] = int(v)
        if re.search(r"\bHasRC\s*=\s*true", l):
            cur["rc"] = True
        if re.match(r"\s*break;", l):
            for n_ in names:
                out[n_] = dict(cur)
            names, cur = [], {}
    return out

def ops_for(code):
    """The checks of a generated MVE / CDE case body, in order."""
    ops = []
    for m in re.finditer(r"SemaBuiltinConstantArg(Range|Multiple|Power2|ShiftedByteOrXXFF|ShiftedByte)\(TheCall,([^)]*)\)", code):
        args = [int(a.strip(), 0) for a in m[2].split(",") if a.strip()]
        kind = {"Range": "range", "Multiple": "multiple", "Power2": "power2", "ShiftedByte": "shifted_byte",
                "ShiftedByteOrXXFF": "shifted_byte_xxff"}[m[1]]
        ops.append((kind, *args))
    return ops

def parse_cases(text, prefix, tail=()):
    out, names, body = {}, [], []
    for l in text.split("\n"):
        m = re.match(r"case " + prefix + r"::BI(\w+):", l)
        if m:
            if body:
                for n_ in names:
                    out[n_] = ops_for("\n".join(body)) + list(tail)
                names, body = [], []
            names.append(m[1]); continue
        body.append(l)
        if re.match(r"\s*break;", l) or l.strip().startswith("return"):
            if ";" in l and (l.strip().endswith(";")):
                pass
    if names:
        for n_ in names:
            out[n_] = ops_for("\n".join(body)) + list(tail)
    return out

# NEON: overload masks and immediates
neon_all = read(T + "neon_sema.inc") + read(T + "fp16_sema.inc")
masks, pointers = {}, {}
for sec in re.findall(r"#ifdef GET_NEON_OVERLOAD_CHECK\n(.*?)#endif", neon_all, re.S):
    for name, body in re.findall(r"case NEON::BI(\w+): (.*?) break;", sec):
        m = re.search(r"mask = (0x[0-9A-Fa-f]+)ULL;", body)
        if m:
            masks[name] = int(m[1], 16)
        m = re.search(r"PtrArgNum = (\d+);", body)
        if m:
            pointers[name] = (int(m[1]), "HasConstPtr = true" in body)
neon_imm = {}
for sec in re.findall(r"#ifdef GET_NEON_IMMEDIATE_CHECK\n(.*?)#endif", neon_all, re.S):
    for name, body in re.findall(r"case NEON::BI(\w+): (.*?) break;", sec):
        vals = dict(re.findall(r"\b(i|l|u) = ([^;]+);", body))
        u = vals.get("u", "0").strip()
        m = re.match(r"RFT\(TV(?:, (true|false))?(?:, (true|false))?\)", u)
        u = ("rft", m[1] == "true", m[2] == "true") if m else int(u, 0)
        neon_imm[name] = (int(vals.get("i", "0")), int(vals.get("l", "0")), u)
NEON = {}
for name in set(masks) | set(neon_imm) | set(pointers):
    ops = []
    if name in masks:
        ops.append(("neon_type", masks[name]))
    if name in pointers:
        ops.append(("neon_pointer",) + pointers[name])
    if name in neon_imm:
        ops.append(("neon_range",) + neon_imm[name])
    NEON[name] = ops

# SVE / SME immediates (ParseSVEImmChecks, the ImmCheckType values of arm_sve_sme_incl.td)
kinds = {int(v): k for k, v in re.findall(r"def (ImmCheck\w+)\s*: ImmCheckType<(\d+)>", read(T + "arm_sve_sme_incl.td"))}
def sve_ops(arg, kind, bits):
    k = kinds[kind]
    fixed = {"ImmCheck0_31": (0, 31), "ImmCheck0_13": (0, 13), "ImmCheck1_16": (1, 16), "ImmCheck0_7": (0, 7),
             "ImmCheck1_1": (1, 1), "ImmCheck1_3": (1, 3), "ImmCheck1_7": (1, 7), "ImmCheck0_1": (0, 1),
             "ImmCheck0_2": (0, 2), "ImmCheck0_3": (0, 3), "ImmCheck0_0": (0, 0), "ImmCheck0_15": (0, 15),
             "ImmCheck0_255": (0, 255)}
    if k in fixed:
        return [("range", arg, *fixed[k])]
    if k == "ImmCheckExtract":
        return [("range", arg, 0, 2048 // bits - 1)]
    if k == "ImmCheckShiftRight":
        return [("range", arg, 1, bits)]
    if k == "ImmCheckShiftRightNarrow":
        return [("range", arg, 1, bits // 2)]
    if k == "ImmCheckShiftLeft":
        return [("range", arg, 0, bits - 1)]
    if k == "ImmCheckLaneIndex":
        return [("range", arg, 0, 128 // bits - 1)]
    if k == "ImmCheckLaneIndexCompRotate":
        return [("range", arg, 0, 128 // (2 * bits) - 1)]
    if k == "ImmCheckLaneIndexDot":
        return [("range", arg, 0, 128 // (4 * bits) - 1)]
    if k == "ImmCheckComplexRot90_270":
        return [("set", arg, (90, 270), "argument should be the value 90 or 270")]
    if k == "ImmCheckComplexRotAll90":
        return [("set", arg, (0, 90, 180, 270), "argument should be the value 0, 90, 180 or 270")]
    if k == "ImmCheck2_4_Mul2":
        return [("range", arg, 2, 4), ("multiple", arg, 2)]
    raise ValueError(k)
SVE = {}
for path, prefix in ((T + "sve_ranges.inc", "SVE"), (T + "sme_ranges.inc", "SME")):
    text = read(path)
    for name, body in re.findall(r"case " + prefix + r"::BI(\w+):\n(.*?)  break;", text, re.S):
        ops = []
        for a, k, b in re.findall(r"std::make_tuple\((\d+), (\d+), (\d+)\)", body):
            ops += sve_ops(int(a), int(k), int(b))
        SVE[name] = ops

MVE = parse_cases(read(T + "mve_sema.inc"), "ARM")
CDE = parse_cases(read(T + "cde_sema.inc"), "ARM", tail=[("cde_coproc", 0)])

ARM_HAND = {"__builtin_arm_prefetch": [("range", 1, 0, 1), ("range", 2, 0, 1)],
            "__builtin_arm_ssat": [("range", 1, 1, 32)], "__builtin_arm_usat": [("range", 1, 0, 31)],
            "__builtin_arm_ssat16": [("range", 1, 1, 16)], "__builtin_arm_usat16": [("range", 1, 0, 15)],
            "__builtin_arm_vcvtr_f": [("range", 1, 0, 1)], "__builtin_arm_vcvtr_d": [("range", 1, 0, 1)]}
for n_ in ("dmb", "dsb", "isb", "dbg"):
    ARM_HAND["__builtin_arm_" + n_] = [("range", 0, 0, 15)]
for n_ in ("cdp", "cdp2", "mcr", "mcr2", "mrc", "mrc2", "mcrr", "mcrr2", "mrrc", "mrrc2", "ldc", "ldcl", "ldc2",
           "ldc2l", "stc", "stcl", "stc2", "stc2l"):
    ARM_HAND["__builtin_arm_" + n_] = [("range", 0, 0, 15)]       # (and the GCP coprocessor: always, no CDE)
A64_HAND = {"__builtin_arm_prefetch": [("range", 1, 0, 1), ("range", 2, 0, 3), ("range", 3, 0, 1),
                                       ("range", 4, 0, 1)],
            "__builtin_arm_dmb": [("range", 0, 0, 15)], "__builtin_arm_dsb": [("range", 0, 0, 15)],
            "__builtin_arm_isb": [("range", 0, 0, 15)], "__builtin_arm_tcancel": [("range", 0, 0, 65535)]}
ARM_CHECKS = {**NEON, **MVE, **CDE, **ARM_HAND}
A64_CHECKS = {**NEON, **SVE, **A64_HAND}

x_ranges = parse_x86("CheckX86BuiltinFunctionCall")
x_round = parse_x86("CheckX86BuiltinRoundingOrSAE")
x_scale = parse_x86("CheckX86BuiltinGatherScatterScale")
X86_CHECKS = {}
for name, v in x_round.items():
    X86_CHECKS.setdefault(name, []).append(("rounding", v["ArgNum"], bool(v.get("rc"))))
for name, v in x_scale.items():
    X86_CHECKS.setdefault(name, []).append(("scale", v["ArgNum"]))
for name in ("__builtin_ia32_tileloadd64", "__builtin_ia32_tileloaddt164", "__builtin_ia32_tilestored64",
             "__builtin_ia32_tilezero"):
    X86_CHECKS.setdefault(name, []).append(("range", 0, 0, 7))
for name in ("__builtin_ia32_tdpbssd", "__builtin_ia32_tdpbsud", "__builtin_ia32_tdpbusd", "__builtin_ia32_tdpbuud",
             "__builtin_ia32_tdpbf16ps", "__builtin_ia32_tdpfp16ps", "__builtin_ia32_tcmmimfp16ps",
             "__builtin_ia32_tcmmrlfp16ps"):
    X86_CHECKS.setdefault(name, []).extend([("range", 0, 0, 7), ("range", 1, 0, 7), ("range", 2, 0, 7),
                                            ("distinct", (0, 1, 2))])
for name, v in x_ranges.items():
    X86_CHECKS.setdefault(name, []).append(("warn_range", v["i"], v["l"], v["u"]))
for name in ("__builtin_ia32_readeflags_u32", "__builtin_ia32_writeeflags_u32"):
    X86_CHECKS.setdefault(name, []).insert(0, ("x86_32_only",))

x86_def = read(B + "X86TargetParser.def")
CPU_SUPPORTS = set(re.findall(r'^X86_(?:FEATURE_COMPAT|MICROARCH_LEVEL)\(\w+,\s*"([^"]+)"', x86_def, re.M))
CPU_IS = set(re.findall(r'^X86_(?:VENDOR|CPU_TYPE|CPU_TYPE_ALIAS|CPU_SUBTYPE|CPU_SUBTYPE_ALIAS)\(\w+,\s*"([^"]+)"',
                        x86_def, re.M))


def fmt_set(n_, s):
    items = sorted(s); lines = []; cur = "    "
    for it in items:
        piece = f'"{it}", '
        if len(cur) + len(piece) > 118:
            lines.append(cur.rstrip()); cur = "    "
        cur += piece
    lines.append(cur.rstrip())
    return f"{n_} = frozenset({{\n" + "\n".join(lines) + "\n})\n"
def fmt_dict(n_, d):
    return f"{n_} = {{\n" + "\n".join(f'    "{k}": {v!r},' for k, v in sorted(d.items())) + "\n}\n"

open(OUT1, "w", encoding="utf-8", newline="\n").write('''"""The builtins Clang 18.1.8 knows by name (clang/include/clang/Basic/Builtins.def, BuiltinsX86.def,
BuiltinsX86_64.def, BuiltinsARM.def, BuiltinsAArch64.def at llvmorg-18.1.8, and the NEON / SVE / SME / MVE / CDE
builtins clang-tblgen 18.1.8 makes of arm_neon.td, arm_fp16.td, arm_sve.td, arm_sme.td, arm_mve.td, arm_cde.td;
names that start with `__`, the languages C has: not the MS, C++, OpenCL, HLSL, CUDA ones).  Generated by
tools/conformance/gen_c_builtin_tables.py (spec §12.17.1).  A call of a `__builtin_` name that is not here is Clang's "use of unknown builtin"
(DefaultError); another `__sync_` / `__atomic_` … name is an implicit function declaration."""

''' + fmt_set("GENERIC", G) + "\n" + fmt_set("X86", X) + "\n" + fmt_set("ARM", A) + "\n" + fmt_set("AARCH64", A64)
    + "\n# the SVE / SME types Clang predeclares on AArch64 (AArch64SVEACLETypes.def)\n"
    + fmt_set("AARCH64_TYPES", set(re.findall(r'^SVE_[A-Z_]+\("([A-Za-z0-9_]+)"', read(B + "sve_types.def"), re.M))))

open(OUT2, "w", encoding="utf-8", newline="\n").write('''"""Clang 18.1.8's checks of the constant arguments of builtins (spec §12.17.1), generated by tools/conformance/gen_c_builtin_tables.py from
clang/lib/Sema/SemaChecking.cpp (CheckX86BuiltinFunctionCall, CheckX86BuiltinRoundingOrSAE,
CheckX86BuiltinGatherScatterScale, CheckX86BuiltinTileArguments, CheckARMBuiltinFunctionCall,
CheckAArch64BuiltinFunctionCall, CheckNeonBuiltinFunctionCall, ParseSVEImmChecks), the builtin type strings of
Builtins*.def (an argument marked `I` must be an integer constant expression) and clang-tblgen 18.1.8's
arm_neon / arm_fp16 / arm_sve / arm_sme sema range checks and arm_mve / arm_cde builtin sema.

*_ICE: name → indexes of the arguments that must be integer constant expressions (err_constant_integer_arg_type).
*_CHECKS: name → the checks in Clang's order, each a tuple:
  ("range", arg, low, high)          err_argument_invalid_range
  ("warn_range", arg, low, high)     warn_argument_invalid_range (DefaultError; not in unevaluated / dead code)
  ("multiple", arg, n) / ("power2", arg) / ("shifted_byte", arg, bits) / ("shifted_byte_xxff", arg, bits)
  ("set", arg, values, message)      the SVE rotations
  ("rounding", arg, has_rc) / ("scale", arg)                   x86 rounding mode, gather / scatter scale
  ("distinct", args)                 x86 AMX tiles: different tile registers
  ("x86_32_only",)                   err_32_bit_builtin_64_bit_tgt (x86-64 targets)
  ("neon_type", mask)                the NEON type code (the last argument) one of ``mask``'s bits
  ("neon_range", arg, low, u)        [low, u + low]; ``u`` an int or ("rft", shift, force_quad) of the type code
  ("cde_coproc", arg)                err_arm_invalid_coproc: no coprocessor is configured as CDE by default
"""

''' + fmt_dict("GENERIC_ICE", GI) + "\n" + fmt_dict("X86_ICE", XI) + "\n" + fmt_dict("ARM_ICE", AI) + "\n"
    + fmt_dict("AARCH64_ICE", A64I) + "\n" + fmt_dict("X86_CHECKS", X86_CHECKS) + "\n"
    + fmt_dict("ARM_CHECKS", ARM_CHECKS) + "\n" + fmt_dict("AARCH64_CHECKS", A64_CHECKS) + "\n"
    + "# name -> (parameters, variadic, type string) of the builtin's prototype (its type string; not the custom-checked ones)\n"
    + "".join(fmt_dict(f"{family}_ARITY", table) + "\n" for family, table in ARITY.items())
    + "# x86: the strings of __builtin_cpu_supports / __builtin_cpu_is (llvm/TargetParser/X86TargetParser.def)\n"
    + fmt_set("X86_CPU_SUPPORTS", CPU_SUPPORTS) + "\n" + fmt_set("X86_CPU_IS", CPU_IS))
print("checks", len(X86_CHECKS), len(ARM_CHECKS), len(A64_CHECKS), "neon", len(NEON), "sve", len(SVE), "mve", len(MVE), "cde", len(CDE), file=sys.stderr)
print("sample ice", GI.get("__builtin_prefetch"), XI.get("__builtin_ia32_vec_ext_v2di"), file=sys.stderr)
