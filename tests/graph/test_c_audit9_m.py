"""Regressions for the ninth independent audit of the C analysis, Maker M's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.2): declarations and definitions named like a builtin (D6) and the cache's
dependency on every folder a lookup went through (D12).  The expected messages and places are Clang 18.1.8's."""
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.graph.cache import load_or_build
from orionparser.languages.c.source_map import analyze_c_unit

SRC = str(Path(__file__).resolve().parents[2] / "src")
RUN = """
import json, sys
from pathlib import Path
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
out = []
for name in json.load(open(sys.argv[1])):
    p = Path(name).resolve()
    try:
        build_c_graph(analyze_c_unit(p, include_dirs=[p.parent], root=p.parent, gnu_extensions=sys.argv[2] == "gnu",
                                     lenient=sys.argv[3] == "lenient"), root=p.parent)
        out.append("ACCEPT")
    except Exception as e:
        out.append(str(e).splitlines()[0].replace(str(p), "F"))
print(json.dumps(out))
"""


def verdicts(tmp_path, texts, target="x86_64-linux-gnu", mode="gnu", tier="plain"):
    """Orion's first error ("F:line:col: message") or "ACCEPT" for each of ``texts``, for a clang target (a fresh
    process: the builtin tables read ORION_CLANG_TARGET when the analysis starts)."""
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{abs(hash(target + mode + tier)) % 1000}.c"
        path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{len(texts)}_{abs(hash(target + mode + tier)) % 1000}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode, tier], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def verdict(tmp_path, text, target="x86_64-linux-gnu", mode="gnu", tier="plain"):
    return verdicts(tmp_path, [text], target, mode, tier)[0]


X86, ARM, A64 = "x86_64-linux-gnu", "arm-linux-gnueabihf", "aarch64-linux-gnu"
ALL = (X86, ARM, A64)


# -- D6: a definition of a builtin (Sema::ActOnStartOfFunctionDef: err_builtin_definition) --------------------
def test_definition_of_a_target_builtin_is_an_error(tmp_path):
    # (audit9 bt03: clang `1:20: definition of builtin function '__rdtsc'`)
    text = "unsigned long long __rdtsc(void) { return 0; }\n"
    for mode in ("gnu", "strict"):
        assert verdict(tmp_path, text, mode=mode) == "F:1:20: definition of builtin function '__rdtsc'"
        # the name is no builtin of the ARM / AArch64 targets
        assert verdict(tmp_path, text, ARM, mode) == "ACCEPT" and verdict(tmp_path, text, A64, mode) == "ACCEPT"
    for text in ("unsigned long long __rdtsc(void);\nunsigned long long __rdtsc(void) { return 1; }\n",
                 "extern inline __attribute__((gnu_inline)) unsigned long long __rdtsc(void) { return 0; }\n"):
        assert verdict(tmp_path, text).endswith("definition of builtin function '__rdtsc'")


DEFINITIONS = [
    ("int __builtin_abs(int x) { return x; }\n", "1:5: definition of builtin function '__builtin_abs'"),
    ("void __builtin_trap(void) { }\n", "1:6: definition of builtin function '__builtin_trap'"),
    ("int __builtin_clz(unsigned x) { return 0; }\n", "1:5: definition of builtin function '__builtin_clz'"),
    ("void __atomic_thread_fence(int o) { }\n", "1:6: definition of builtin function '__atomic_thread_fence'"),
    ("int __builtin_abs(x) int x; { return x; }\n", "1:5: definition of builtin function '__builtin_abs'"),
    ("extern int __builtin_abs(int x) { return x; }\n", "1:12: definition of builtin function '__builtin_abs'"),
    ("extern inline __attribute__((gnu_inline)) int __builtin_abs(int x) { return x; }\n",
     "1:47: definition of builtin function '__builtin_abs'"),
    ("int g(int x) { return __builtin_abs(x); }\nint __builtin_abs(int x) { return x; }\n",
     "2:5: definition of builtin function '__builtin_abs'"),
    ("int __builtin_abs(int x) { return x; }\nint __builtin_abs(int);\n",
     "1:5: definition of builtin function '__builtin_abs'"),
]


def check(tmp_path, cases, targets=ALL, modes=("gnu", "strict"), tier="plain", placed=True):
    for target in targets:
        for mode in modes:
            found = verdicts(tmp_path, [text for text, _ in cases], target, mode, tier)
            for (text, expected), got in zip(cases, found):
                assert got == (expected if expected == "ACCEPT" else "F:" + expected), (target, mode, text, got)


def test_definition_of_a_generic_builtin(tmp_path):
    check(tmp_path, DEFINITIONS)


def test_definition_of_a_builtin_with_empty_parentheses(tmp_path):
    # (audit9 P: -pedantic-errors reports -Wstrict-prototypes while the declarator is parsed, at its `(`, before
    # Sema's "definition of builtin function" at the name)
    text = "int __builtin_abs() { return 0; }\n"
    for target in ALL:
        assert verdict(tmp_path, text, target, "gnu") == "F:1:5: definition of builtin function '__builtin_abs'"
        assert verdict(tmp_path, text, target, "strict").startswith("F:1:18: a function declaration without a prototype")


def test_target_builtins_differ_per_target(tmp_path):
    pause = "void __builtin_ia32_pause(void) { }\n"
    dmb = "void __builtin_arm_dmb(unsigned x) { }\n"
    nop = "void __builtin_arm_nop(void) { }\n"
    check(tmp_path, [(pause, "1:6: definition of builtin function '__builtin_ia32_pause'"), (dmb, "ACCEPT"),
                     (nop, "ACCEPT")], (X86,))
    check(tmp_path, [(pause, "ACCEPT"), (dmb, "1:6: definition of builtin function '__builtin_arm_dmb'"),
                     (nop, "1:6: definition of builtin function '__builtin_arm_nop'")], (ARM,))
    check(tmp_path, [(pause, "ACCEPT"), (dmb, "1:6: definition of builtin function '__builtin_arm_dmb'"),
                     (nop, "1:6: definition of builtin function '__builtin_arm_nop'")], (A64,))


# -- D6: what is allowed -------------------------------------------------------------------------------------
ACCEPTED = [
    "int printf(const char *f, ...) { return 0; }\n",                        # library functions: defined,
    "void *memcpy(void *d, const void *s, unsigned long n) { return d; }\n",
    "int abs(int x) { return x < 0 ? -x : x; }\n",
    "int printf(int);\nint strlen(char);\n",                                  # redeclared with any type (a warning)
    "int abs(int);\nint abs(int x) { return x; }\n",
    "static unsigned long long __rdtsc(void) { return 0; }\n",               # static: another function
    "static int __builtin_abs(long x) { return 0; }\n",
    "static int __builtin_abs;\n",
    "static unsigned long long __rdtsc(void);\n",
    "static int __sync_fetch_and_add_4(int *p, int v) { return 0; }\n",
    "int __attribute__((overloadable)) __builtin_abs(long x) { return 0; }\n",
    "int __builtin_abs(int);\nint __builtin_abs(int);\nint g(int x) { return __builtin_abs(x); }\n",
    "void __builtin_abort(void);\nvoid __builtin_trap(void) __attribute__((noreturn));\n",
    "typedef int __builtin_abs;\nstruct __builtin_abs2 { int __builtin_abs; };\nenum { __builtin_trap };\n",
    "int g(int __builtin_abs) { int __builtin_trap = __builtin_abs; return __builtin_trap; }\n",
    "int g(int x) { return (__builtin_abs)(x) + ((__builtin_abs))(x); }\n",   # a callee in parentheses is a call
    "int g(void) { __builtin_abs: return 0; }\n",
]


def test_what_clang_accepts(tmp_path):
    check(tmp_path, [(text, "ACCEPT") for text in ACCEPTED])
    # x86-64 only: `__rdtsc` has its own prototype there
    check(tmp_path, [("unsigned long long __rdtsc(void);\nint g(void) { return (int)__rdtsc(); }\n", "ACCEPT"),
                     ("int g(void) { unsigned long long __rdtsc(void); return 0; }\n", "ACCEPT")], (X86,))


# -- D6: redeclaration rules ---------------------------------------------------------------------------------
REDECLARATIONS = [
    ("long __builtin_abs(long);\n", "1:6: conflicting types for '__builtin_abs'"),
    ("extern int __builtin_abs(long);\n", "1:12: conflicting types for '__builtin_abs'"),
    ("int __builtin_abs(int, int);\n", "1:5: conflicting types for '__builtin_abs'"),
    ("long __builtin_abs(long x) { return x; }\n", "1:6: conflicting types for '__builtin_abs'"),
    ("int g(void) { int __builtin_abs(long); return 0; }\n", "1:19: conflicting types for '__builtin_abs'"),
    ("int __sync_fetch_and_add_4(int *p, int v) { return 0; }\n",
     "1:5: cannot redeclare builtin function '__sync_fetch_and_add_4'"),
    ("void __builtin_va_end(void);\n", "1:6: cannot redeclare builtin function '__builtin_va_end'"),
    ("int g(void) { int __sync_fetch_and_add_4(int *, int); return 0; }\n",
     "1:19: cannot redeclare builtin function '__sync_fetch_and_add_4'"),
    ("void __builtin_va_copy(void) {}\n", "1:6: cannot redeclare builtin function '__builtin_va_copy'"),
]


def test_redeclaration_of_a_builtin(tmp_path):
    check(tmp_path, REDECLARATIONS)
    check(tmp_path, [("int __rdtsc(void);\n", "1:5: conflicting types for '__rdtsc'")], (X86,))
    check(tmp_path, [("int __rdtsc(void);\n", "ACCEPT")], (ARM, A64))


def test_a_wrong_builtin_type_depends_on_the_target(tmp_path):
    # (size_t is `unsigned int` on ARM: clang `conflicting types` there, a definition on the LP64 targets)
    text = "void *__builtin_alloca(unsigned long n) { return 0; }\n"
    check(tmp_path, [(text, "1:7: definition of builtin function '__builtin_alloca'")], (X86, A64))
    check(tmp_path, [(text, "1:7: conflicting types for '__builtin_alloca'")], (ARM,))


# -- D6: an object of a builtin's name; a builtin that is not called -------------------------------------------
OBJECTS = [
    ("int __builtin_abs;\n", "1:5: redefinition of '__builtin_abs' as different kind of symbol"),
    ("int __builtin_abs = 3;\n", "1:5: redefinition of '__builtin_abs' as different kind of symbol"),
    ("extern int __builtin_abs;\n", "1:12: redefinition of '__builtin_abs' as different kind of symbol"),
    ("int (*__builtin_abs)(int);\n", "1:7: redefinition of '__builtin_abs' as different kind of symbol"),
    ("int g(void) { extern int __builtin_abs; return 0; }\n",
     "1:26: redefinition of '__builtin_abs' as different kind of symbol"),
]
LIBRARY_OBJECTS = [
    ("int printf;\n", "1:5: redefinition of 'printf' as different kind of symbol"),
    ("int *strlen;\n", "1:6: redefinition of 'strlen' as different kind of symbol"),
    ("int __sinpi;\n", "1:5: redefinition of '__sinpi' as different kind of symbol"),
]


def test_object_named_like_a_builtin(tmp_path):
    check(tmp_path, OBJECTS + LIBRARY_OBJECTS)
    # -ffreestanding (the lenient tier): the library functions are no builtins, the others still are
    check(tmp_path, OBJECTS + [(text, "ACCEPT") for text, _ in LIBRARY_OBJECTS], modes=("gnu",), tier="lenient")


CALLED = [
    ("int (*p)(int) = __builtin_abs;\n", "1:17"),
    ("int (*p)(int) = (__builtin_abs);\n", "1:17"),
    ("unsigned long n = sizeof(__builtin_trap);\n", "1:25"),
    ("unsigned long n = sizeof __builtin_trap;\n", "1:26"),
    ("void *p = &__builtin_trap;\n", "1:12"),
    ("int g(int x) { return x ? __builtin_abs : 0; }\n", "1:27"),
    ("int g(int x) { return (0, __builtin_abs)(x); }\n", "1:27"),
    ("int g(void) { return __builtin_constant_p(__builtin_abs); }\n", "1:43"),
    ("int g(int x) { if (__builtin_abs) return 1; return 0; }\n", "1:20"),
    ("int f(int (*)(int)); int g(void) { return f((__builtin_abs)); }\n", "1:45"),
]


def test_a_builtin_must_be_called(tmp_path):
    check(tmp_path, [(text, place + ": builtin functions must be directly called") for text, place in CALLED])


def test_rdtsc_is_a_builtin_of_x86_only(tmp_path):
    call = "unsigned long long g(void) { return __rdtsc(); }\n"
    assert verdict(tmp_path, call, X86) == "ACCEPT"
    for target in (ARM, A64):
        assert verdict(tmp_path, call, target).startswith("F:1:37: call to undeclared function '__rdtsc'")
    clear = "void g(char *a) { __clear_cache(a, a); }\n"
    assert verdict(tmp_path, clear, X86).startswith("F:1:19: call to undeclared function '__clear_cache'")
    assert verdict(tmp_path, clear, ARM) == "ACCEPT" and verdict(tmp_path, clear, A64) == "ACCEPT"
    # the builtins that carry no `__builtin_` prefix on every target
    assert verdict(tmp_path, "void g(void) { __xray_customevent(\"a\", 1); __warn_memset_zero_len(); }\n", ARM) == "ACCEPT"


def test_a_system_header_that_defines_a_builtin_is_reported_before_later_code(tmp_path):
    """audit9 ly04: GCC's <ia32intrin.h> defines `__rdtsc`; clang stops there, before the main file's later errors
    (the tolerant analysis that orders them crashed on a list in the parser's live nodes)."""
    include = tmp_path / "sys"
    include.mkdir()
    (include / "intrin.h").write_text(
        "extern __inline unsigned long long\n__attribute__((__gnu_inline__, __always_inline__, __artificial__))\n"
        "__rdtsc (void)\n{\n  return __builtin_ia32_rdtsc ();\n}\n", encoding="utf-8")
    main = tmp_path / "main.c"
    main.write_text('#include <intrin.h>\nint f(int x) { return __builtin_ia32_bsrsi(x | 1); }\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"intrin\.h:3:1: definition of builtin function '__rdtsc'"):
        build_c_graph(analyze_c_unit(main, include_dirs=[include], system_include_dirs=[include], root=tmp_path),
                      root=tmp_path)


# -- D12: the cache depends on every folder a lookup went through -------------------------------------------------
def _cached(tmp_path, files, mutate, include_dirs=(), forced=(), **options):
    work = tmp_path / "w"
    work.mkdir()
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8", newline="\n")
    main, cache = work / "u.c", tmp_path / "cache"
    extra = dict(include_dirs=[work / d for d in include_dirs], root=work, **options)
    if forced:
        extra["forced_includes"] = [work / f for f in forced]
    load_or_build(main, cache_dir=cache, **extra)
    time.sleep(1.1)
    mutate(work)
    try:
        fresh = build_c_graph(analyze_c_unit(main, **extra), root=work)
        fresh_error = None
    except Exception as error:
        fresh, fresh_error = None, str(error).splitlines()[0]
    try:
        again = load_or_build(main, cache_dir=cache, **extra)
        cached_error = None
    except Exception as error:
        again, cached_error = None, str(error).splitlines()[0]
    assert cached_error == fresh_error
    return again.graph["cache"]["hit"] if again is not None else None, fresh_error


TOP = "int top_var;\n"
USE = "\nint f(void) { return top_var; }\n"


@pytest.mark.parametrize("options", [{}, {"gnu_extensions": False}, {"lenient": True}])
def test_dotdot_needs_the_folder_it_leaves(tmp_path, options):
    # audit9 D12: `#include "sub/../top.h"` found top.h without `sub`; after removing `sub` the cache said "hit"
    hit, error = _cached(tmp_path, {"top.h": TOP, "sub/x": "", "u.c": '#include "sub/../top.h"' + USE},
                         lambda w: shutil.rmtree(w / "sub"), **options)
    assert hit is None and "sub/../top.h: No such file or directory" in error


@pytest.mark.parametrize("name, files, mutate, kwargs", [
    ("angle", {"inc/top.h": TOP, "inc/sub/x": "", "u.c": "#include <sub/../top.h>" + USE},
     lambda w: shutil.rmtree(w / "inc/sub"), {"include_dirs": ["inc"]}),
    ("two levels", {"top.h": TOP, "a/b/x": "", "u.c": '#include "a/b/../../top.h"' + USE},
     lambda w: shutil.rmtree(w / "a/b"), {}),
    ("dot between", {"top.h": TOP, "sub/x": "", "u.c": '#include "./sub/./../top.h"' + USE},
     lambda w: shutil.rmtree(w / "sub"), {}),
    ("macro name", {"top.h": TOP, "sub/x": "", "u.c": '#define H "sub/../top.h"\n#include H' + USE},
     lambda w: shutil.rmtree(w / "sub"), {}),
    ("-include", {"top.h": TOP, "sub/x": "", "u.c": "int f(void) { return top_var; }\n"},
     lambda w: shutil.rmtree(w / "sub"), {"forced": ["sub/../top.h"]}),
    ("from a header's folder", {"top.h": TOP, "sub/x/y": "", "sub/h.h": '#include "x/../../top.h"\n',
                                "u.c": '#include "sub/h.h"' + USE},
     lambda w: shutil.rmtree(w / "sub/x"), {}),
    ("the folder became a file", {"top.h": TOP, "sub/x": "", "u.c": '#include "sub/../top.h"' + USE},
     lambda w: (shutil.rmtree(w / "sub"), (w / "sub").write_text("file")), {}),
    ("-I with .. through a folder that is gone", {"inc1/x": "", "inc2/top.h": TOP, "u.c": "#include <top.h>" + USE},
     lambda w: shutil.rmtree(w / "inc1"), {"include_dirs": ["inc1/../inc2"]}),
])
def test_every_folder_a_lookup_traversed_is_a_dependency(tmp_path, name, files, mutate, kwargs):
    hit, error = _cached(tmp_path, files, mutate, **kwargs)
    assert hit is None and "No such file or directory" in error, (name, hit, error)


@pytest.mark.parametrize("files, mutate, expect", [
    # a folder that appears makes `__has_include` true (it was false because the folder was missing)
    ({"top.h": TOP, "u.c": '#if __has_include("sub/../top.h")\n#define V 1\n#else\n#define V 2\n#endif\nint v = V;\n'},
     lambda w: (w / "sub").mkdir(), False),
    # a folder that goes makes it false
    ({"top.h": TOP, "sub/x": "", "u.c": '#if __has_include("sub/../top.h")\n#define V 1\n#else\n#define V 2\n#endif\nint v = V;\n'},
     lambda w: shutil.rmtree(w / "sub"), False),
    # a folder that is removed and made again changes nothing: still a hit
    ({"top.h": TOP, "sub/x": "", "u.c": '#include "sub/../top.h"' + USE},
     lambda w: (shutil.rmtree(w / "sub"), (w / "sub").mkdir()), True),
    ({"top.h": TOP, "sub/x": "", "u.c": '#include "sub/../top.h"' + USE}, lambda w: None, True),
])
def test_folders_that_come_and_go(tmp_path, files, mutate, expect):
    hit, error = _cached(tmp_path, files, mutate)
    assert error is None and hit is expect


def test_an_include_directory_that_appears_is_a_dependency(tmp_path):
    # `-I inc1/../inc2` was dropped (inc1 missing) when built; inc1 now exists, so inc2's top.h is found again
    files = {"inc2/top.h": TOP, "u.c": "#include <top.h>" + USE}
    work = tmp_path / "w"
    work.mkdir()
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8")
    main, cache, dirs = work / "u.c", tmp_path / "cache", [work / "inc1/../inc2"]
    with pytest.raises(ValueError, match="top.h: No such file or directory"):
        load_or_build(main, include_dirs=dirs, root=work, cache_dir=cache)
    (work / "inc1").mkdir()
    time.sleep(1.1)
    assert load_or_build(main, include_dirs=dirs, root=work, cache_dir=cache).graph["cache"]["hit"] is False
