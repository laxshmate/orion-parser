"""Generate src/orionparser/languages/c/clang_builtin_decls.py: how Clang 18.1.8 treats a declaration or a definition
that has the name of one of its builtins (spec §12.17.1, audit9 D6).  The oracle is clang itself, run on a file
that declares every name:

    python tools/conformance/gen_c_builtin_decls.py DEFDIR

DEFDIR holds Builtins.def, BuiltinsX86.def, BuiltinsX86_64.def, BuiltinsARM.def, BuiltinsAArch64.def of llvmorg-18.1.8
(only the names of the entries without a `__` prefix and the attributes are read from them: the library functions
``printf`` ... (attribute `f`), the header builtins ``_mm_clflush`` ... (`h`); the
`__` names are Orion's clang_builtins tables).  For each of the targets x86_64, arm and aarch64 (-std=c17, -nostdinc):

  `int NAME;`      "redefinition of 'NAME' as different kind of symbol" -> NAME is a builtin of the target
  `void NAME(void);`  "cannot redeclare builtin function" -> NO_REDECLARE (builtins with custom type checking: any
                      declaration, any definition is that error)
  `void NAME(void){}` OK without a conflict -> a library function (``f``) whose type is not checked

and the attributes of the entries of the .def files: `i` (a runtime function of compiler-rt / libgcc,
Builtin::Context::isPredefinedRuntimeFunction) -> RUNTIME: Sema's ActOnStartOfFunctionDef lets it be defined (its
type is still checked: "conflicting types").  The table is written with LF line endings.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from orionparser.languages.c import clang_builtins as K  # noqa: E402

DEFS = sys.argv[1].rstrip("/\\") + "/"
OUT = REPO / "src/orionparser/languages/c/clang_builtin_decls.py"
TARGETS = {"x86": "x86_64-linux-gnu", "arm": "arm-linux-gnueabihf", "aarch64": "aarch64-linux-gnu"}
FAMILY = {"x86": K.GENERIC | K.X86, "arm": K.GENERIC | K.ARM, "aarch64": K.GENERIC | K.AARCH64}
IMPLICIT_PREFIXES = ("__builtin_", "__sync_", "__atomic_", "__c11_atomic_", "__scoped_atomic_", "__hip_atomic_",
                     "__opencl_atomic_")


def library_candidates():
    names = set()
    for name in ("Builtins.def", "BuiltinsX86.def", "BuiltinsX86_64.def", "BuiltinsARM.def", "BuiltinsAArch64.def"):
        text = (Path(DEFS) / name).read_text(encoding="utf-8")
        for m in re.finditer(r"^[A-Z_]*BUILTIN\(\s*(\w+)\s*,", text, re.M):
            if not m[1].startswith("__"):
                names.add(m[1])
    return sorted(names)


def attributed(flag):
    """The names of the entries with the attribute ``flag`` (`i`: runtime functions that may be defined; `f`:
    library functions, Builtin::Context::isPredefinedLibFunction)."""
    names = set()
    for name in ("Builtins.def", "BuiltinsX86.def", "BuiltinsX86_64.def", "BuiltinsARM.def", "BuiltinsAArch64.def"):
        text = (Path(DEFS) / name).read_text(encoding="utf-8")
        for m in re.finditer(r'^[A-Z_]*BUILTIN\(\s*(\w+)\s*,\s*"[^"]*"\s*,\s*"([^"]*)"', text, re.M):
            if flag in m[2]:
                names.add(m[1])
    return names


def runtime_functions():
    return attributed("i")


def run(target, names, body, tag):
    out = {}
    for start in range(0, len(names), 2500):
        part = names[start:start + 2500]
        path = Path(f"{tag}_{target}.c")
        path.write_text("\n".join(body % n for n in part) + "\n")
        r = subprocess.run(["clang", "--target=" + target, "-std=c17", "-nostdinc", "-fsyntax-only",
                            "-fno-caret-diagnostics", "-ferror-limit=0", str(path)], capture_output=True)
        messages = {}
        for line in r.stderr.decode("utf-8", "replace").splitlines():
            m = re.match(r".*?:(\d+):\d+: error: (.*)", line)
            if m:
                messages.setdefault(int(m[1]), m[2])
        for i, n in enumerate(part):
            out[n] = messages.get(i + 1, "OK")
        path.unlink()
    return out


def main():
    plain = library_candidates()
    runtime = runtime_functions()
    lib_attr, header_attr = attributed("f"), attributed("h")
    result = {}
    for fam, triple in TARGETS.items():
        names = sorted(set(plain) | FAMILY[fam])
        var = run(triple, names, "int %s;", "var")
        decl = run(triple, names, "void %s(void);", "decl")
        define = run(triple, names, "void %s(void){}", "def")
        is_builtin = {n for n in names if var[n].startswith("redefinition")}
        cannot = {n for n in is_builtin if decl[n].startswith("cannot redeclare")}
        # a builtin whose definition / declaration of any type is no error: a library function
        library = {n for n in is_builtin if define[n] == "OK"}
        library |= {n for n in plain if n in is_builtin and n in lib_attr}
        # (a header builtin — the attribute `h`, no `f`: `_mm_clflush` of <emmintrin.h> — has a prototype: a
        # definition, another type are errors; it is not declared implicitly when called)
        header = {n for n in plain if n in is_builtin and n in header_attr and n not in lib_attr} - library
        # a table name that is no builtin here (needs <stdio.h>'s FILE ..., or MS-only): clang declares nothing
        absent = {n for n in FAMILY[fam] if n.startswith(IMPLICIT_PREFIXES) and n not in is_builtin}
        # (no `__` needed: `_mm_prefetch` is a target builtin of BuiltinsX86.def without `h`)
        extra = {n for n in is_builtin if not n.startswith(IMPLICIT_PREFIXES)} - library - header
        result[fam] = {"cannot": cannot, "library": library, "absent": absent, "extra": extra,
                       "runtime": (runtime & is_builtin) - library, "header": header}

    def split(key):
        common = set.intersection(*(result[f][key] for f in TARGETS))
        return common, {f: result[f][key] - common for f in TARGETS}

    lines = ['"""How Clang 18.1.8 treats a declaration or a definition named like one of its builtins (spec §12.17.1,',
             "audit9 D6).  Generated by tools/conformance/gen_c_builtin_decls.py: the oracle is clang itself (--target=x86_64,",
             "arm, aarch64; -std=c17), run on every builtin name.",
             "",
             "LIBRARY       library functions (printf, memcpy, abs, __finite ... ): a declaration of any type or a definition",
             "              is no error (a wrong type is a warning); a non-static object of that name is \"redefinition ... as",
             "              different kind of symbol\".",
             "NO_REDECLARE  builtins with a type of their own (atomics, __sync_, va_list ones ...): any declaration or",
             "              definition is \"cannot redeclare builtin function\".",
             "ABSENT        names of Orion's builtin tables that are no builtin for clang (they need <stdio.h>'s FILE ...).",
             "EXTRA         builtins without a `__builtin_` / `__sync_` ... prefix, implicitly declared when called "
             "(`__rdtsc` ...).",
             "RUNTIME       runtime functions (the attribute `i` of Builtins*.def: `__clear_cache`): a definition is no "
             "error, a",
             "              declaration or a definition of another type is \"conflicting types\".",
             "HEADER        header builtins without the `__` prefix (the attribute `h`: `_mm_clflush` of <emmintrin.h>): a",
             "              prototype (a definition, another type are errors), not declared when called.",
             "Any other table name is a builtin with a prototype: a definition is \"definition of builtin function\", a "
             "declaration of",
             "another type \"conflicting types\".",
             '"""',
             ""]

    def emit(name, names):
        body = ", ".join(repr(n) for n in sorted(names))
        lines.append(f"{name} = frozenset({{{body}}})")

    for key, label in (("library", "LIBRARY"), ("cannot", "NO_REDECLARE"), ("absent", "ABSENT"), ("extra", "EXTRA"),
                       ("runtime", "RUNTIME"), ("header", "HEADER")):
        common, per = split(key)
        emit(f"{label}_COMMON", common)
        for fam in TARGETS:
            emit(f"{label}_{fam.upper()}", per[fam])
        lines.append("")
    lines.append("")
    OUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")      # (LF on Windows too)
    for fam in TARGETS:
        print(fam, {k: len(v) for k, v in result[fam].items()})


main()
