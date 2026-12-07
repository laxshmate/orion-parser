"""The C preprocessor (orionparser.languages.c.cpp) on small inputs, against GNU cpp 11.4.

Every expected value below is the output of ``cpp -E -std=c17`` (GCC 11.4.0, Ubuntu 22.04) for the
same files and options, reduced to its non-empty, non-line-marker lines with the indentation removed
(spacing inside a line is kept: it is GNU cpp's).  The tests themselves do not need GNU cpp.
Each case: files (``main.c`` is preprocessed), options (``I`` = -I dirs, ``isystem``, ``D``), expected.
"""
from __future__ import annotations

import pytest

from orionparser.languages.c.cpp import Preprocessor, TargetProfile


def write(tmp_path, files):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def body(text):
    out = []
    for line in text.split("\n"):
        if line.startswith("# ") and '"' in line:
            continue
        line = line.strip()
        if line:
            out.append(line)
    return "\n".join(out)


def run(tmp_path, files, opts=None, **kw):
    opts = opts or {}
    write(tmp_path, files)
    pp = Preprocessor(profile=TargetProfile.minimal(), include_dirs=[tmp_path / d for d in opts.get("I", ())],
                      system_dirs=[tmp_path / d for d in opts.get("isystem", ())], defines=opts.get("D", ()),
                      forced_includes=[tmp_path / f for f in opts.get("include", ())], **kw)
    return pp.preprocess(tmp_path / "main.c")


CASES = {
    # -- C17 6.10.3.5 -------------------------------------------------------------------------------------
    "c17_example3": ({"main.c": r"""#define x 3
#define f(a) f(x * (a))
#undef x
#define x 2
#define g f
#define z z[0]
#define h g(~
#define m(a) a(w)
#define w 0,1
#define t(a) a
#define p() int
#define q(x) x
#define r(x,y) x ## y
#define str(x) # x
f(y+1) + f(f(z)) % t(t(g)(0) + t)(1);
g(x+(3,4)-w) | h 5) & m
(f)^m(m);
p() i[q()] = { q(1), r(2,3), r(4,), r(,5), r(,) };
char c[2][6] = { str(hello), str() };
"""}, {}, """f(2 * (y+1)) + f(2 * (f(2 * (z[0])))) % f(2 * (0)) + t(1);
f(2 * (2 +(3,4)-0,1)) | f(2 * (~ 5)) & f(2 * (0,1))
^m(0,1);
int i[] = { 1, 23, 4, 5, };
char c[2][6] = { "hello", "" };"""),
    "c17_example4": ({"main.c": r"""#define str(s) # s
#define xstr(s) str(s)
#define debug(s, t) printf("x" # s "= %d, x" # t "= %s", \
 x ## s, x ## t)
#define INCFILE(n) vers ## n
#define glue(a, b) a ## b
#define xglue(a, b) glue(a, b)
#define HIGHLOW "hello"
#define LOW LOW ", world"
debug(1, 2);
fputs(str(strncmp("abc\0d", "abc", '\4') // this goes away
 == 0) str(: @\n), s);
xstr(INCFILE(2).h)
glue(HIGH, LOW);
xglue(HIGH, LOW)
"""}, {}, r"""printf("x" "1" "= %d, x" "2" "= %s", x1, x2);
fputs("strncmp(\"abc\\0d\", \"abc\", '\\4') == 0"
": @\n", s);
"vers2.h"
"hello";
"hello" ", world""" + '"'),
    "c17_example5": ({"main.c": """#define t(x,y,z) x ## y ## z
int j[] = { t(1,2,3), t(,4,5), t(6,,7), t(8,9,),
 t(10,,), t(,11,), t(,,12), t(,,) };
"""}, {}, """int j[] = { 123, 45, 67, 89,
10, 11, 12, };"""),
    "c17_example7": ({"main.c": r"""#define debug(...) fprintf(stderr, __VA_ARGS__)
#define showlist(...) puts(#__VA_ARGS__)
#define report(test, ...) ((test)?puts(#test):\
 printf(__VA_ARGS__))
debug("Flag");
debug("X = %d\n", x);
showlist(The first, second, and third items.);
report(x>y, "x is %d but y is %d", x, y);
"""}, {}, r"""fprintf(stderr, "Flag");
fprintf(stderr, "X = %d\n", x);
puts("The first, second, and third items.");
((x>y)?puts("x>y"): printf("x is %d but y is %d", x, y));"""),
    # -- classic puzzles ------------------------------------------------------------------------------------
    "f2_9": ({"main.c": "#define f(a) a*g\n#define g(a) f(a)\nf(2)(9)\n"}, {}, "2*9*g"),
    "self_reference": ({"main.c": "#define foo foo\n#define x (4 + y)\n#define y (2 * x)\nfoo x y\n"}, {},
                       "foo (4 + (2 * x)) (2 * (4 + y))"),
    "mutual_recursion": ({"main.c": "#define AA BB\n#define BB AA\nAA BB\n"}, {}, "AA BB"),
    "recursion_in_arguments": ({"main.c": "#define foo(x) bar x\nfoo(foo) (2)\n#define f(x) x\nf(f)(1)\n"
                                          "#define g(x) x g\ng(g)(3)\n"}, {}, "bar foo (2)\nf(1)\ng g(3)"),
    "empty_between_name_and_paren": ({"main.c": "#define EMPTY\n#define f(x) [x]\n#define g f\n"
                                                "f EMPTY (1)\ng (2)\nf\n(3)\n"}, {}, "f (1)\n[2]\n[3]"),
    "funlike_without_paren": ({"main.c": "#define f(x) <x>\nf; f + f(1) (f)(2) f\n"}, {}, "f; f + <1> (f)(2) f"),
    "stringify_spacing": ({"main.c": r"""#define str(x) #x
#define xstr(x) str(x)
#define E
str( a  +  b ) str() str(  lead) str(x/**/y) str(a
b)
str("a\n" '\'' "\\" '"') str(L"w" u8"u") str(a\b) str(\\)
xstr(E a E b E) xstr(1 E) xstr(E)
"""}, {}, r""""a + b" "" "lead" "x y" "a b"
"\"a\\n\" '\\'' \"\\\\\" '\"'" "L\"w\" u8\"u\"" "a\b" "\\"
"a b" "1" """ + '""'),
    "paste_makes_macro_name": ({"main.c": "#define cat(a,b) a##b\n#define xy 42\n#define AB(x) x+1\n"
                                          "cat(x,y) cat(A,B)(3) cat(1,e)+2 cat(.,5) cat(-,>) cat(<,<=)\n"}, {},
                               "42 3 +1 1e +2 .5 -> <<="),
    "paste_comma_va_args": ({"main.c": "#define e(fmt, ...) f(fmt, ##__VA_ARGS__)\n"
                                       "#define e2(...) g(a, ##__VA_ARGS__)\n"
                                       "#define e3(fmt, args...) h(fmt, ##args)\n"
                                       "e(1) e(1,) e(1,2,3)\ne2() e2(1)\ne3(1) e3(1, 2, 3)\n"}, {},
                            "f(1) f(1,) f(1,2,3)\ng(a,) g(a,1)\nh(1) h(1, 2, 3)"),
    "hash_hash": ({"main.c": "#define hash_hash # ## #\n#define mkstr(a) # a\n#define in_between(a) mkstr(a)\n"
                             "#define join(c, d) in_between(c hash_hash d)\nchar p[] = join(x, y);\n"}, {},
                  'char p[] = "x ## y";'),
    "va_opt": ({"main.c": "#define E\n#define F(a,...) f(a __VA_OPT__(,) __VA_ARGS__)\nF(1,E) F(1, ) F(1,2,3)\n"
                          "#define H(a,...) a ## __VA_OPT__(b) c\nH(x) H(x,1)\n"
                          "#define K(...) __VA_OPT__(a b)__VA_OPT__(c)d\nK() K(1)\n"}, {},
               "f(1 ) f(1 ) f(1 , 2,3)\nx c xb c\nd a b c d"),
    "multiline_call_lines": ({"main.c": "#define f(a,b) a+b\nint x = f(1,\n  2) + 3;\nint y;\n"
                                        "#define g(a) a\ng(x\n)+y z\n"}, {},
                             "int x = 1 +2\n+ 3;\nint y;\nx\n+y z"),
    "directive_inside_arguments": ({"main.c": "#define f(x) [x]\nf(1\n#define Y 2\nY)\nf\n#define Z 3\n(Z)\n"}, {},
                                   "[1 2]\nf\n(3)"),
    "object_like_with_paren_after_space": ({"main.c": "#define f (x) x\n#define g(x) <x>\nf g (1) g\n(2)\n"}, {},
                                           "(x) x <1> <2>"),
    "nested_expansion_order": ({"main.c": "#define a b\n#define b(x) x a\n#define c(y) y(c)\nc(a)(1)\n"
                                          "#define AND &\n#define OP(o) 1 o 2\nOP(AND)\n"}, {},
                               "c b(1)\n1 & 2"),
    "trigraphs_and_digraphs": ({"main.c": "??=define A ??< 1 ??>\nA ??( ??) ??' ??! ??- ??/\n%:define B <: :>\n"
                                          "B <% %> %:%: %:\n"}, {},
                               "{ 1 } [ ] ^ | ~\n%:define B <: :>\nB <% %> %:%: %:"),
    "line_splices": ({"main.c": "#def\\\nine X 1\\\n+2\nX in\\\nt y;\n\"ab\\\ncd\"\n"}, {}, "1+2 int\ny;\n\"abcd\""),
    "builtin_line_file": ({"main.c": "#define L __LINE__\n#define f(x) x\n__LINE__ L\nf((L\n,\n__LINE__))\n"
                                     "#line 100 \"x.c\"\n__LINE__ __FILE__\n#line 7\n__LINE__ __FILE__ "
                                     "__INCLUDE_LEVEL__ __COUNTER__ __COUNTER__\n"}, {},
                          '3 3\n(4 , 6)\n100 "x.c"\n7 "x.c" 0 0 1'),
    "builtin_macro_counts_args": ({"main.c": "#define f(a) a\n#define g() G\n#define h(a,b) a b\n"
                                             "f() g() h(,) h((a,b),c)\n"}, {}, "G (a,b) c"),
    # -- #if -------------------------------------------------------------------------------------------------
    "if_unsigned_promotion": ({"main.c": "#if -1 < 0u\nA\n#else\nB\n#endif\n#if -1 < 0\nC\n#endif\n"
                                         "#if (0u - 1) == 18446744073709551615\nD\n#endif\n"
                                         "#if -1 >> 63 == -1 && (-1u >> 63) == 1\nE\n#endif\n"}, {}, "B\nC\nD\nE"),
    "if_short_circuit": ({"main.c": "#if (2 || 1/0)\nA\n#endif\n#if 0 && (1/0)\nB\n#else\nC\n#endif\n"
                                    "#if 1 ? 2 : (1 % 0)\nD\n#endif\n#if (1, 0)\nE\n#else\nF\n#endif\n"}, {},
                         "A\nC\nD\nF"),
    "if_char_constants": ({"main.c": "#if 'ab' == 24930\nA\n#endif\n#if '\\377' < 0\nB\n#endif\n"
                                     "#if L'x' == 120 && u'\\xffff' == 65535 && U'\\377' == 255\nC\n#endif\n"
                                     "#if '\\0' == 0 && '\\n' == 10 && 'a' == 97 && '\\x41' == 65\nD\n#endif\n"
                                     "#if L'\\xffffffff' < 0 && 'abcd' == 0x61626364\nE\n#endif\n"}, {},
                          "A\nB\nC\nD\nE"),
    "if_big_numbers": ({"main.c": "#if 18446744073709551615 == -1\nA\n#endif\n#if 0xffffffffffffffff > 0\nB\n#endif\n"
                                  "#if 9223372036854775807 > 0 && 0x8000000000000000 > 0\nC\n#endif\n"
                                  "#if 0b101 == 5 && 017 == 15 && 10ull == 10\nD\n#endif\n"}, {}, "A\nB\nC\nD"),
    "if_identifiers": ({"main.c": "#define X\n#define Y 0\n#if UNDEFINED == 0 && !true && !false\nA\n#endif\n"
                                  "#if defined X && defined(Y) && !defined Z && !defined(Z)\nB\n#endif\n"
                                  "#if Y\nC\n#elif defined(X)\nD\n#else\nE\n#endif\n"
                                  "#define D defined(X)\n#if D\nF\n#endif\n#ifdef __FILE__\nG\n#endif\n"}, {},
                       "A\nB\nD\nF\nG"),
    "if_has_include": ({"main.c": '#if __has_include("inc.h") && !__has_include(<nope.h>) && __has_include(<i.h>)\n'
                                  'A\n#endif\n#define HDR "inc.h"\n#if __has_include(HDR)\nB\n#endif\n',
                        "inc.h": "", "d/i.h": ""}, {"I": ["d"]}, "A\nB"),
    "if_nested_skipped": ({"main.c": "#if 0\n#if 1/0\n#error no\n#elif garbage(\n#endif\n#else\nA\n#endif\n"
                                     "#if 1\nB\n#elif 1/0\n#endif\n"}, {}, "A\nB"),
    # -- #include ----------------------------------------------------------------------------------------------
    "include_guard": ({"main.c": '#include "g.h"\n#include "g.h"\nG_COUNT\n',
                       "g.h": "#ifndef G_H\n#define G_H\nint g;\n#define G_COUNT 1\n#endif\n"}, {}, "int g;\n1"),
    "pragma_once": ({"main.c": '#include "o.h"\n#include "./o.h"\nend\n', "o.h": "#pragma once\nint o;\n"}, {},
                    "int o;\nend"),
    "include_next": ({"main.c": "#include <h.h>\n", "a/h.h": "a_first\n#include_next <h.h>\n",
                      "b/h.h": "b_second\n"}, {"I": ["a", "b"]}, "a_first\nb_second"),
    "include_macro_forms": ({"main.c": '#define H "inc.h"\n#include H\n#define HH <inc2.h>\n#include HH\n'
                                       "#define S(x) #x\n#define XS(x) S(x)\n#include XS(inc.h)\n",
                             "inc.h": "from_inc\n", "d/inc2.h": "from_inc2\n"}, {"I": ["d"]},
                            "from_inc\nfrom_inc2\nfrom_inc"),
    "include_quote_vs_angle": ({"main.c": '#include "same.h"\n#include <same.h>\n', "same.h": "local\n",
                                "d/same.h": "idir\n"}, {"I": ["d"]}, "local\nidir"),
    "forced_include": ({"main.c": "main __INCLUDE_LEVEL__ FORCED\n#include \"h.h\"\n",
                        "force.h": "forced __INCLUDE_LEVEL__\n#define FORCED 1\n", "h.h": "h __INCLUDE_LEVEL__\n"},
                       {"include": ["force.h"]}, "forced 1\nmain 0 1\nh 1"),
    "include_relative_to_includer": ({"main.c": '#include "sub/a.h"\n', "sub/a.h": '#include "b.h"\n',
                                      "sub/b.h": "sub_b\n", "b.h": "top_b\n"}, {}, "sub_b"),
}


CASES.update({
    'pragmas_ident_and_pragma_operator': ({'main.c': 'a\n#pragma foo bar(x)  /* c */ y\n#pragma pack(push, E 4)\n#pragma STDC FP_CONTRACT ON\nb _Pragma("foo \\"q\\" 1") after\n#define f(x) x\nf(_Pragma("inarg") z)\n#ident "hello"\n#sccs "x"\n#pragma GCC diagnostic push\n#pragma GCC poison qq\n#pragma message("hi" " there")\n#pragma redefine_extname a b\n#\n#pragma\n#define P _Pragma("omp parallel")\nP int q;\n#pragma push_macro("f")\n#undef f\nf(1)\n#pragma pop_macro("f")\nf(2)\n'},
        {},
        'a\n#pragma foo bar(x) y\n#pragma pack(push, E 4)\n#pragma STDC FP_CONTRACT ON\nb\n#pragma foo "q" 1\nafter\n#pragma inarg\nz\n#ident "hello"\n#ident "x"\n#pragma GCC diagnostic push\n#pragma message("hi" " there")\n#pragma redefine_extname a b\n#pragma\n#pragma omp parallel\nint q;\nf(1)\n2'),
    'include_edge_cases': ({'main.c': '#define F(a,b) <a|b>\n#include "open.h"\n2) after __INCLUDE_LEVEL__\n#include "sub/../g1.h"\n#include "g1.h"\n#include "g2.h"\n#include "g2.h"\n#include "g3.h"\n#include "g3.h"\n#include "n.h"\n#import "imp.h"\n#import "imp.h"\n#include "empty.h"\n#include "noeol.h"\n end\n#include "d1/q.h" // c\n#include <q.h> junk\n', 'open.h': 'F(1,\n', 'g1.h': '#if !defined(G1)\n#define G1\ng1 __INCLUDE_LEVEL__\n#endif\n', 'g2.h': '#ifndef G2\n#define G2\ng2\n#endif\n#if 0\n#endif\n', 'g3.h': '/* c */\n#ifndef G3\n#define G3\ng3\n#else\n#endif\n', 'n.h': 'n_top\n#include_next <n.h>\n', 'd1/n.h': 'n_d1\n', 'd2/n.h': 'n_d2\n', 'imp.h': 'imp\n', 'empty.h': '', 'noeol.h': 'no_eol_line', 'd1/q.h': 'q_d1\n', 'd2/q.h': 'q_d2\n', 'sub/keep.h': ''},
        {'I': ['d1', 'd2']},
        'F\n2) after 0\ng1 1\ng2\ng3\nn_top\nn_d1\nimp\nno_eol_line\nend\nq_d1\nq_d1'),
    'cr_and_crlf_line_endings': ({'main.c': 'one\r\ntwo\rthree\r\n#define X \\\r\n 5\r\nX\r\n"a\\\r\nb"\r\n'},
        {},
        'one\ntwo\nthree\n5\n"ab"'),
    'linemarker_directives': ({'main.c': '# 33 "foo.c"\nx __LINE__ __FILE__\n# 1 "sys.h" 3\ny\n#line 5\nz __LINE__\n'},
        {},
        'x 33 "foo.c"\ny\nz 5'),
    'unknown_directives_in_skipped_groups': ({'main.c': '#if 0\n#foo bar\n#include <nope.h>\n#error no\n#else\nok\n#endif\n#ifdef X\n#bad\n#elif 1\nyes\n#endif\n'},
        {},
        'ok\nyes'),
    'stringify_odd_tokens': ({'main.c': '#define EMPTY\n#define LPAREN (\n#define F(x, y) x + y\n#define ELLIP_FUNC(...) __VA_ARGS__\nELLIP_FUNC(F, LPAREN, 1, 2 ))\n#define G(x) #x\nG(  "a  b"  /* c */ x   y  )\n#define CAT(a,b) a ## b\nCAT(1, .5e+) CAT(L, "s") CAT(u8, "s") CAT(/, =) CAT(%:, %:) CAT(<, :)\n#define OBJ (1)\n#define FN() 2\nFN EMPTY () FN() OBJ\n__VA_ARGS__\nG(don\'t) tail\nnext\n'},
        {},
        'F, (, 1, 2)\n"\\"a  b\\" x y"\n1.5e+ L"s" u8"s" /= %:%: <:\nFN () 2 (1)\n__VA_ARGS__\nG'),
})


@pytest.mark.parametrize("name", sorted(CASES))
def test_matches_gnu_cpp(name, tmp_path):
    files, opts, expected = CASES[name]
    r = run(tmp_path, files, opts, strict=False)
    assert body(r.text) == expected


def test_offsets_point_at_tokens(tmp_path):
    for name, (files, opts, _expected) in CASES.items():
        sub = tmp_path / name
        r = run(sub, files, opts, strict=False)
        assert len(r.offsets) == len(r.tokens)
        for t, o in zip(r.tokens, r.offsets):
            assert r.text[o:o + len(t.text)] == t.text, name
