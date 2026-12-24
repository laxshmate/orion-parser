"""Regressions for the ninth independent audit of the C analysis, Maker L's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.1): where a failed _Static_assert is reported (D4), a static assertion on
a pointer cast to an integer, per target (D5), and the order of the errors in one initializer (D11).  Places are
clang 18.1.8's (`-std=c17 -fgnu-keywords` / `-pedantic-errors`; the target's builtin sysroot for ARM / AArch64),
checked here by hand; tests/conformance/c_pedantic/a9l_* compare the same files with clang mechanically."""
import textwrap

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

_TRIPLES = {"arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}


def first_error(tmp_path, text, gnu=True):
    """Orion's first error as ``line:col: message`` (None if it accepts), in GNU or strict mode."""
    path = tmp_path / ("g.c" if gnu else "s.c")
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    try:
        build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=gnu), root=tmp_path)
    except Exception as error:      # noqa: BLE001 - the message is checked
        return str(error).splitlines()[0].split(".c:", 1)[-1]
    return None


def place(found):
    return None if found is None else ":".join(found.split(":", 2)[:2])


def check(tmp_path, text, gnu, strict):
    assert place(first_error(tmp_path, text, True)) == gnu
    assert place(first_error(tmp_path, text, False)) == strict


# -- D4: the failed term of the conjunction (findFailedBooleanCondition) ------------------------------------------
_K = "enum { K = 5 };\n"


@pytest.mark.parametrize("assertion, at", [
    ("1 && K == 6", "2:21"),                             # (a literal term is skipped)
    ("K > 1 && K < 3", "2:25"),
    ("(K == 1 || K == 2) && (K != 5)", "2:17"),          # (inside the parentheses of the term)
    ("(K > 1 && K < 3) && K > 0", "2:26"),               # (a parenthesized conjunction is split too)
    ("K > 1 && (K < 3 && K > 0)", "2:26"),
    ("K == 5 && K == 6 && K == 7", "2:26"),              # (the first false term)
    ("K && 0", "2:16"),                                  # (the failed term is a literal: the whole condition)
    ("0 && K", "2:16"),
    ("(0)", "2:16"),
    ("K == 6 || K == 7", "2:16"),                        # (a disjunction is not split)
    ("!(K == 5)", "2:16"),
    ("K > 1 && (int)(K - 5)", "2:25"),                   # (a cast is not skipped)
    ("K > 1 && 'a' == 0", "2:25"),
    ("K > 1 && _Generic(K, int: 0, default: 1)", "2:16"),    # (IgnoreParens: the selected arm, a literal)
    ("K > 1 && _Generic(K, int: K < 3, default: 1)", "2:42"),
    ("K > 1 && __extension__ (K < 3)", "2:40"),
    ("K > 1 && 0.0", "2:25"),                            # (a floating literal is not an integer literal)
    ("K > 1 && (K, 0)", "2:26"),
])
def test_failed_static_assertion_place(tmp_path, assertion, at):
    text = f'{_K}_Static_assert({assertion}, "m");\n'
    if "(K, 0)" in assertion or "0.0" in assertion:      # (-pedantic-errors reports the extension first)
        assert place(first_error(tmp_path, text, True)) == at
        assert place(first_error(tmp_path, text, False)) == "2:16"
        return
    check(tmp_path, text, at, at)


def test_failed_static_assertion_place_in_macros_and_blocks(tmp_path):
    check(tmp_path, f'{_K}#define BAD (K < 3)\n_Static_assert(K > 1 && BAD, "m");\n', "3:25", "3:25")
    check(tmp_path, f'{_K}#define AND(a, b) a && b\n_Static_assert(AND(K > 1, K < 3), "m");\n', "3:27", "3:27")
    check(tmp_path, f'{_K}_Static_assert(K > 1 &&\n   K < 3 &&\n   K > 0, "m");\n', "3:4", "3:4")
    check(tmp_path, f'{_K}void f(void) {{ _Static_assert(K > 1 && K < 3, "b"); }}\n', "2:40", "2:40")
    check(tmp_path, f'{_K}struct S {{ int a; _Static_assert(K > 1 && K < 3, "s"); }};\n', "2:43", "2:43")


# -- D5: a pointer cast to an integer in a static assertion's condition -------------------------------------------
# {target: (GNU place or None, strict place)}: the cast keeps the address only in an integer as wide as the pointer
_PTR = [
    ("(int)(long)&g", {"x86_64": ("1:23", "1:23"), "arm": (None, "1:23"), "aarch64": ("1:23", "1:23")}),
    ("(long)&g", {"x86_64": (None, "1:23"), "arm": (None, "1:23"), "aarch64": (None, "1:23")}),
    ("(int)&g", {"x86_64": ("1:23", "1:23"), "arm": (None, "1:23"), "aarch64": ("1:23", "1:23")}),
    ("(short)(long)&g", {"x86_64": ("1:23", "1:23"), "arm": ("1:23", "1:23"), "aarch64": ("1:23", "1:23")}),
    ("(long long)&g", {"x86_64": (None, "1:23"), "arm": ("1:23", "1:23"), "aarch64": (None, "1:23")}),
    ("(float)(long)&g", {"x86_64": ("1:30", "1:30"), "arm": ("1:30", "1:30"), "aarch64": ("1:30", "1:30")}),
    ("(long)&g - (long)&g", {"x86_64": ("1:23", "1:23"), "arm": ("1:23", "1:23"), "aarch64": ("1:23", "1:23")}),
    ("(_Bool)(long)&g", {"x86_64": (None, "1:23"), "arm": (None, "1:23"), "aarch64": (None, "1:23")}),
    ("(int)((long)&g * 2)", {"x86_64": ("1:38", "1:38"), "arm": ("1:38", "1:38"), "aarch64": ("1:38", "1:38")}),
    ("(int)((long)&g + 0)", {"x86_64": ("1:23", "1:23"), "arm": (None, "1:23"), "aarch64": ("1:23", "1:23")}),
]


@pytest.mark.parametrize("target", ["x86_64", "arm", "aarch64"])
@pytest.mark.parametrize("condition, expected", _PTR)
def test_pointer_cast_to_integer_in_static_assert(tmp_path, monkeypatch, target, condition, expected):
    if target != "x86_64":
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    gnu, strict = expected[target]
    check(tmp_path, f'int g; _Static_assert({condition}, "y");\n', gnu, strict)


@pytest.mark.parametrize("target", ["x86_64", "arm", "aarch64"])
def test_pointer_cast_to_integer_is_no_constant_elsewhere(tmp_path, monkeypatch, target):
    if target != "x86_64":
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    for text in ("int g; enum { E = (int)(long)&g };\n", "int g; enum { E = (long)&g };\n"):
        check(tmp_path, text, "1:19", "1:19")


# -- D11: the errors of one initializer in the order of its elements ----------------------------------------------
_PQ = "struct P { int x, y; };\nstruct Q { union { int i; float f; } u; struct P p; };\n"


@pytest.mark.parametrize("init, gnu, strict", [
    ("{ { 1, 2 }, { .z = 3 } }", "3:29", "3:21"),                       # (the union's excess element comes first)
    ("{ { 1, 2 }, { .z = 3 }, 4 }", "3:29", "3:21"),
    ("{ .p = { .z = 3 }, .u = { 1, 2 } }", "3:24", "3:24"),
    ("{ .u = { 1, 2 }, .p = { .z = 3 } }", "3:39", "3:26"),
    ("{ { 1, 2 }, { [0] = 3 } }", "3:28", "3:21"),                      # (array designator for a struct)
    ("{ { 1, 2 }, (struct P){ .z = 3 } }", "3:39", "3:39"),            # (a compound literal is built first)
])
def test_initializer_error_order(tmp_path, init, gnu, strict):
    text = f"{_PQ}struct Q q = {init};\n"
    check(tmp_path, text, gnu, strict)


@pytest.mark.parametrize("text, gnu, strict", [
    ('struct S { int a; char *p; } s = { 3, "s", 1, .zz = 1 };\n', None, "1:44"),   # (nothing after an excess element)
    ("union U { int a; int b; } u = { 1, 2, .q = 1 };\n", None, "1:36"),
    ("int a[3] = { [0] = 1, 2, 3, 4, [7] = 1 };\n", None, "1:29"),
    ("struct S { int a[2]; int b; } s = { { 1, 2, 3 }, .q = 1 };\n", "1:51", "1:45"),
    ("struct S { int a[2]; int b; } s = { .q = 1, { 1, 2, 3 } };\n", "1:38", "1:38"),
    ("struct S { int a; } s[2] = { { 1, 2 }, { .q = 1 } };\n", "1:43", "1:35"),
])
def test_nothing_after_an_excess_element_is_examined(tmp_path, text, gnu, strict):
    check(tmp_path, text, gnu, strict)


@pytest.mark.parametrize("text, at", [
    ("struct S { int a; } s = { .a.b = 1 };\n", "1:29"),
    ("struct S { int a[2]; } s = { .a.b = 1 };\n", "1:32"),
    ("struct S { int a; } s = { [0] = 1 };\n", "1:27"),
    ("struct S { int a; } s = { .a[0] = 1 };\n", "1:29"),
    ("struct S { int a[2]; } s = { .a[0][1] = 1 };\n", "1:35"),
    ("struct S { int a[2][2]; } s = { .a[0].x = 1 };\n", "1:38"),
    ("int a[2][2] = { [0][1][2] = 1 };\n", "1:23"),
    ("struct S { union { int a; int b; }; } s = { [1] = 1 };\n", "1:45"),
])
def test_designator_of_the_wrong_kind(tmp_path, text, at):
    check(tmp_path, text, at, at)


def test_the_valid_designators_still_work(tmp_path):
    for text in ("struct S { int a[2]; struct { int b; } c; } s = { .a[1] = 1, .c.b = 2 };\n",
                 "int a[3][2] = { [1][0] = 1, [2] = { 3 } };\n",
                 "struct S { int a; int b; int c; } s = { .b = 1, 2 };\n",
                 "int a[2] = { 1, [0] = 2 };\n"):
        check(tmp_path, text, None, None)


# -- D11: the element after a designator is checked (the next member / index, InitListChecker) -------------------
_S = "struct S { int a; char *p; int c; char *q; } s = "


@pytest.mark.parametrize("text, gnu, strict", [
    (_S + "{ .a = 5, 7, .zz = 1 };\n", "1:" + str(len(_S) + 11), "1:" + str(len(_S) + 11)),
    (_S + "{ .a = 5, 7 };\n", "1:" + str(len(_S) + 11), "1:" + str(len(_S) + 11)),
    (_S + "{ .p = 0, 7 };\n", None, None),
    (_S + "{ .p = 0, 7, 8 };\n", "1:" + str(len(_S) + 14), "1:" + str(len(_S) + 14)),
    ("char *a[4] = { [1] = 0, 7, 8 };\n", "1:25", "1:25"),
    ("char *a[4] = { [3] = 0, 7, 8 };\n", None, "1:25"),             # (excess: a warning only)
    ("char *a[4] = { [1 ... 2] = 0, 7 };\n", "1:31", "1:19"),
    ("struct T { int x[2]; char *p; } t = { .x[1] = 1, 7 };\n", "1:50", "1:50"),
    ("struct T { int x[2][2]; char *p; } t = { .x[1][1] = 1, 7 };\n", "1:56", "1:56"),
    ("struct T { int x[2]; char *p; } t = { .x[0] = 1, 7 };\n", None, None),     # (7 initializes x[1])
])
def test_element_after_a_designator(tmp_path, text, gnu, strict):
    check(tmp_path, text, gnu, strict)
