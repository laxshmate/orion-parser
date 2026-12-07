"""The C preprocessor's API: errors with positions, line markers, origin records, #if tree, force=.

Messages, positions and the line-marker text are those of GNU cpp 11.4 (``cpp -E -std=c17``) for the
same inputs; the tests do not need GNU cpp.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from orionparser.languages.c.cpp import Preprocessor, PreprocessError, TargetProfile, clear_cache

REPO = Path(__file__).resolve().parents[3]
REAL_TARGET = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus")) / "target" / "gnu-11.4-glibc-2.35"


def write(root, files):
    for name, text in files.items():
        p = Path(root) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def pp(tmp_path, files, **kw):
    write(tmp_path, files)
    kw.setdefault("profile", TargetProfile.minimal())
    return Preprocessor(**kw).preprocess(tmp_path / "main.c")


def wsl(path):
    p = str(path).replace("\\", "/")
    return "/mnt/" + p[0].lower() + p[2:]


# -- errors: (source, line, col, message) as GNU cpp reports them -----------------------------------------------
ERRORS = [
    ("#error hi  there\n", 1, 2, "#error hi there"),
    ("#include <nope.h>\n", 1, 10, "nope.h: No such file or directory"),
    ("#if 1\nx\n", 1, 0, "unterminated #if"),
    ("#foo\n", 1, 2, "invalid preprocessing directive #foo"),
    ("#if foo(1)\n#endif\n", 1, 8, 'missing binary operator before token "("'),
    ("#if 1 / 0\n#endif\n", 1, 7, "division by zero in #if"),
    ("#if\n#endif\n", 1, 4, "#if with no expression"),
    ("#if 1 +\n#endif\n", 1, 8, "operator '+' has no right operand"),
    ("#if 1.0\n#endif\n", 1, 5, "floating constant in preprocessor expression"),
    ("#define f(a) a\nf(1,2)\n", 2, 6, 'macro "f" passed 2 arguments, but takes just 1'),
    ("#define f(a) a\nf(1\n", 2, 4, 'unterminated argument list invoking macro "f"'),
    ("#define c(a,b) a##b\nc(+,-)\n", 2, 3, 'pasting "+" and "-" does not give a valid preprocessing token'),
    ("#endif\n", 1, 2, "#endif without #if"),
    ("#else\n", 1, 2, "#else without #if"),
    ("#if 1\n#else\n#else\n#endif\n", 3, 2, "#else after #else"),
    ("#define defined\n", 1, 9, '"defined" cannot be used as a macro name'),
    ("#define f(x,x) x\n", 1, 13, 'duplicate macro parameter "x"'),
    ("#define f(x) #y\n", 1, 12, "'#' is not followed by a macro parameter"),
    ("#define f(x) ## x\n", 1, 12, "'##' cannot appear at either end of a macro expansion"),
    ("#if 1 ? 2\n#endif\n", 1, 10, "'?' without following ':'"),
    ("#if (1\n#endif\n", 1, 5, "missing ')' in expression"),
    ('#if "s"\n#endif\n', 1, 5, 'token ""s"" is not valid in preprocessor expressions'),
    ("#include\n", 1, 9, '#include expects "FILENAME" or <FILENAME>'),
    ("#line x\n", 1, 7, '"x" after #line is not a positive integer'),
    ("#if 08\n#endif\n", 1, 5, 'invalid digit "8" in octal constant'),
    ("#if 1u2\n#endif\n", 1, 5, 'invalid suffix "u2" on integer constant'),
    ("#pragma GCC poison bad\nint ok;\n#ifdef bad\n#endif\n", 3, 8, 'attempt to use poisoned "bad"'),
    ("#pragma GCC poison bad\nint bad;\n", 2, 5, 'attempt to use poisoned "bad"'),
]


@pytest.mark.parametrize("source,line,col,message", ERRORS)
def test_error_position(tmp_path, source, line, col, message):
    with pytest.raises(PreprocessError) as info:
        pp(tmp_path, {"main.c": source})
    e = info.value
    assert (e.line, e.col, e.message) == (line, col, message)
    assert Path(e.file) == tmp_path / "main.c"
    assert str(e) == "%s:%d:%d: %s" % (e.file, line, col, message)


def test_include_through_missing_directory(tmp_path):
    # Linux resolves "nodir/.." through nodir (GNU cpp: fatal error); Windows would drop it lexically.
    with pytest.raises(PreprocessError) as info:
        pp(tmp_path, {"main.c": '#include "nodir/../h.h"\n', "h.h": "h\n"})
    assert (info.value.line, info.value.col, info.value.message) == (1, 10, "nodir/../h.h: No such file or directory")
    r = pp(tmp_path, {"main.c": '#include "dir/../h.h"\n', "h.h": "h\n", "dir/x.h": ""})
    assert [t.text for t in r.tokens] == ["h"]


def test_error_in_included_file_and_lenient_mode(tmp_path):
    with pytest.raises(PreprocessError) as info:
        pp(tmp_path, {"main.c": '#include "h.h"\n', "h.h": "\n\n#if\n#endif\n"})
    assert (Path(info.value.file).name, info.value.line, info.value.col) == ("h.h", 3, 4)
    # strict=False goes on like GNU cpp and records the error
    r = pp(tmp_path, {"main.c": "#define f(a) a\nf(1,2) x\n#if 1/0\n#endif\ny\n"}, strict=False)
    assert [(d.line, d.severity) for d in r.diagnostics] == [(2, "error"), (3, "error")]
    assert r.text.split()[-2:] == ["x", "y"]


def test_warning_directive_and_redefinition(tmp_path):
    r = pp(tmp_path, {"main.c": "#warning careful  now\n#define A 1\n#define A 1\n#define A 2\n"})
    assert [(d.line, d.severity, d.message) for d in r.diagnostics] == [
        (1, "warning", "#warning careful now"), (4, "pedwarn", '"A" redefined')]


# -- line markers (GNU cpp output for the same tree, invoked as `cpp -E -std=c17 -isystem sys main.c`) ----------
MARKER_FILES = {
    "main.c": '#include "a.h"\nint m;\n#include <s.h>\n#include "p.h"\n#define N NULLISH\nint z = N;\n',
    "a.h": '#include "inc/b.h"\nint a;\n',
    "inc/b.h": "int b;\n",
    "sys/s.h": "#define NULLISH ((void*)0)\nint s;\n",
    "p.h": "int p1;\n#pragma GCC system_header\nint p2;\n",
}
MARKER_TEXT = ('# 1 "main.c"\n# 1 "a.h" 1\n# 1 "inc/b.h" 1\nint b;\n# 2 "a.h" 2\nint a;\n# 2 "main.c" 2\nint m;\n'
               '# 1 "sys/s.h" 1 3 4\n\n\n# 2 "sys/s.h" 3 4\nint s;\n# 4 "main.c" 2\n# 1 "p.h" 1\n\n# 1 "p.h"\n'
               'int p1;\n       \n# 3 "p.h" 3\n\n# 3 "p.h" 3\nint p2;\n# 5 "main.c" 2\n\n\n# 6 "main.c"\nint z = \n'
               '# 6 "main.c" 3 4\n       ((void*)0)\n# 6 "main.c"\n        ;\n')


def test_line_markers_and_flags(tmp_path):
    r = pp(tmp_path, MARKER_FILES, system_dirs=[tmp_path / "sys"], path_style="posix-mnt")
    text = r.text.replace(wsl(tmp_path) + "/", "")
    assert text[text.index('# 1 "main.c"'):] == MARKER_TEXT
    # the first lines: main file, <built-in>, <command-line>, then the main file again
    assert text.split("\n")[:4] == ['# 0 "main.c"', '# 0 "<built-in>"', '# 0 "<command-line>"', '# 1 "main.c"']


def test_native_paths(tmp_path):
    r = pp(tmp_path, {"main.c": '#include "d/h.h"\n__FILE__\n', "d/h.h": "__FILE__\n"})
    native = str(tmp_path)
    assert '# 1 "%s\\\\d\\\\h.h" 1' % native.replace("\\", "\\\\") in r.text
    strings = [t.text for t in r.tokens]
    assert strings == ['"%s"' % (native + "\\d\\h.h").replace("\\", "\\\\"),
                       '"%s"' % (native + "\\main.c").replace("\\", "\\\\")]
    assert {Path(f.path).name for f in r.files} == {"main.c", "h.h"}
    assert all(len(f.sha256) == 64 for f in r.files)


# -- token origin -------------------------------------------------------------------------------------------------
def test_token_positions_are_physical(tmp_path):
    r = pp(tmp_path, {"main.c": "int\\\n  a = ??< 1 ??>;\n/* x\n */ b\n"})
    assert [(t.text, t.line, t.col) for t in r.tokens] == [
        ("int", 1, 1), ("a", 2, 3), ("=", 2, 5), ("{", 2, 7), ("1", 2, 11), ("}", 2, 13), (";", 2, 16),
        ("b", 4, 5)]


def test_expansion_records(tmp_path):
    src = ("#define INNER(x) [x]\n"          # 1
           "#define OUTER(y) INNER(y) + k\n"  # 2
           "#define K 7\n"                     # 3
           "OUTER(K) end\n"                    # 4
           "OUTER(\n"                          # 5
           "  q)\n")                           # 6
    r = pp(tmp_path, {"main.c": src})
    toks = r.tokens

    def chain(t):
        return [(e.macro, e.call_line, e.call_col, e.from_arg, e.def_line) for e in t.expansion]
    first = toks[:7]
    assert [t.text for t in first] == ["[", "7", "]", "+", "k", "end", "["]
    # "[" comes from INNER's body; INNER was called inside OUTER's body (line 2, col 18)
    assert chain(first[0]) == [("OUTER", 4, 1, False, 2), ("INNER", 2, 18, False, 1)]
    assert (first[0].line, first[0].col) == (1, 18)          # spelled in INNER's #define
    # "7": argument of OUTER (K at 4:7), then argument of INNER, and K's own body
    assert chain(first[1]) == [("OUTER", 4, 1, True, 2), ("INNER", 2, 18, True, 1), ("K", 4, 7, False, 3)]
    assert (first[1].line, first[1].col) == (3, 11)
    assert chain(first[4]) == [("OUTER", 4, 1, False, 2)]
    assert chain(first[5]) == []
    # a call spread over two lines: call_line is the line of the macro name
    q = [t for t in toks if t.text == "q"][0]
    assert chain(q)[0][:3] == ("OUTER", 5, 1) and q.line == 6 and q.col == 3
    assert all(e.call_file == str(tmp_path / "main.c") for t in toks for e in t.expansion)
    assert first[1].expansion[2].def_file == str(tmp_path / "main.c")


def test_stringify_and_paste_origin(tmp_path):
    r = pp(tmp_path, {"main.c": "#define S(x) #x\n#define C(a,b) a##b\nS(hello) C(fo,o)\n"})
    s, c = r.tokens
    assert (s.text, s.kind, s.line, s.col, s.expansion[0].from_arg) == ('"hello"', "string", 3, 3, True)
    assert (c.text, c.kind, c.line, c.col) == ("foo", "ident", 3, 12)


def test_system_header_flags_on_tokens(tmp_path):
    r = pp(tmp_path, MARKER_FILES, system_dirs=[tmp_path / "sys"])
    by = {t.text: t for t in r.tokens}
    assert by["s"].in_system_header and not by["m"].in_system_header
    assert by["b"].include_stack == ((str(tmp_path / "main.c"), 1), (str(tmp_path / "a.h"), 1))


# -- records --------------------------------------------------------------------------------------------------
def test_macro_history(tmp_path):
    r = pp(tmp_path, {"main.c": "#define A 1\n#undef A\n#define A(x, ...) x __VA_ARGS__\n#define B args...\n"
                                "#define G(fmt, args...) fmt args\n"})
    user = [m for m in r.macros if m.file == str(tmp_path / "main.c")]
    assert [(m.name, m.params, m.variadic, m.function_like, m.line, m.col) for m in user] == [
        ("A", None, False, False, 1, 9), ("A", ("x", "__VA_ARGS__"), True, True, 3, 9),
        ("B", None, False, False, 4, 9), ("G", ("fmt", "args"), True, True, 5, 9)]
    assert user[0].undef_at == (str(tmp_path / "main.c"), 2) and user[1].undef_at is None
    assert [t.text for t in user[1].body_tokens] == ["x", "__VA_ARGS__"]
    assert {m.name for m in r.macros if m.file == "<built-in>"} >= {"__STDC__", "__STDC_VERSION__"}


def test_includes_record(tmp_path):
    files = {"main.c": '#include "g.h"\n#include "g.h"\n#include "o.h"\n#include "o.h"\n#define H <x.h>\n#include H\n',
             "g.h": "#ifndef G\n#define G\n#endif\n", "o.h": "#pragma once\n", "d/x.h": ""}
    r = pp(tmp_path, files, include_dirs=[tmp_path / "d"])
    got = [(Path(i.file).name, i.line, i.spelling, Path(i.resolved).name, i.system, i.skipped_by_guard)
           for i in r.includes]
    assert got == [("main.c", 1, '"g.h"', "g.h", False, False), ("main.c", 2, '"g.h"', "g.h", False, True),
                   ("main.c", 3, '"o.h"', "o.h", False, False), ("main.c", 4, '"o.h"', "o.h", False, True),
                   ("main.c", 6, "H", "x.h", True, False)]
    assert r.includes[-1].header == "x.h"


def test_conditional_tree(tmp_path):
    src = ("#ifdef A\n"            # 1
           "a\n"
           "#elif defined(B) && C > 1\n"   # 3
           "#  ifndef D /* d */\n"          # 4
           "d\n"
           "#  endif\n"                     # 6
           "#else\n"                        # 7
           "#  if X\n"                      # 8
           "#  endif\n"                     # 9
           "#endif\n")                      # 10
    r = pp(tmp_path, {"main.c": src}, defines=["B", "C=2"])
    (top,) = r.conditionals
    assert (top.file, top.start_line, top.end_line) == (str(tmp_path / "main.c"), 1, 10)
    got = [(b.kind, b.condition_text, b.normalized, b.start_line, b.end_line, b.taken, b.value) for b in top.branches]
    assert got == [("ifdef", "A", "A", 1, 3, False, 0),
                   ("elif", "defined(B) && C > 1", "!A && defined(B) && C > 1", 3, 7, True, 1),
                   ("else", "", "!A && !(defined(B) && C > 1)", 7, 10, False, None)]
    inner = top.branches[1].children[0]
    assert [(b.kind, b.condition_text, b.normalized, b.taken, b.value) for b in inner.branches] == [
        ("ifndef", "D /* d */", "!D", True, 1)]
    skipped = top.branches[2].children[0]
    assert skipped.active is False and skipped.branches[0].taken is False and skipped.branches[0].value is None
    assert top.children == [inner, skipped]


def test_normalization_matches_source_map():
    from orionparser.languages.c import source_map
    from orionparser.languages.c.cpp import preprocessor as ours
    for cond in ["A", "!A", "!(A && B)", "(A) || B", "defined(X)", "defined X", "A == 1", "!(A)", "x_1"]:
        assert ours.negate(cond) == source_map.negate(cond)
        assert ours.if_condition(cond) == source_map._if_condition(cond)
        assert ours.normalize_condition("  a \t b ") == source_map.normalize_condition("  a \t b ")


def test_force_selects_a_branch(tmp_path):
    src = "#if 0\nzero\n#define F 0\n#elif 1\none\n#else\nelse_\n#define F 2\n#endif\nF\n"
    files = {"main.c": src}
    plain = pp(tmp_path, files)
    assert [t.text for t in plain.tokens] == ["one", "F"]
    main = tmp_path / "main.c"
    for k, expected in [(0, ["zero", "0"]), (1, ["one", "F"]), (2, ["else_", "2"]), (3, ["F"])]:
        r = Preprocessor(profile=TargetProfile.minimal()).preprocess(main, force={(main, 1): k})
        assert [t.text for t in r.tokens] == expected
        assert [b.taken for b in r.conditionals[0].branches] == [i == k for i in range(3)]
        assert all(b.forced for b in r.conditionals[0].branches)
    # a forced group still records the values it could compute
    r = Preprocessor(profile=TargetProfile.minimal()).preprocess(main, force={(str(main), 1): 2})
    assert [b.value for b in r.conditionals[0].branches] == [0, 1, None]


def test_defines_change_configuration(tmp_path):
    write(tmp_path, {"main.c": "#ifdef DEBUG\nlog(X);\n#endif\nX\n"})
    a = Preprocessor(profile=TargetProfile.minimal(), defines=["DEBUG", "X=3"]).preprocess(tmp_path / "main.c")
    b = Preprocessor(profile=TargetProfile.minimal(), defines=["X"]).preprocess(tmp_path / "main.c")
    c = Preprocessor(profile=TargetProfile.minimal(), defines=["X=1"], undefines=["X"]).preprocess(tmp_path / "main.c")
    assert [t.text for t in a.tokens] == ["log", "(", "3", ")", ";", "3"]
    assert [t.text for t in b.tokens] == ["1"]
    assert [t.text for t in c.tokens] == ["1"]


# -- targets and external tools -----------------------------------------------------------------------------------
def fake_target(root):
    """A tiny target profile: one system dir with a stdio.h, two predefined macros."""
    root = Path(root)
    write(root / "sysroot" / "usr" / "include", {
        "stdio.h": "#ifndef _STDIO_H\n#define _STDIO_H 1\n#include <bits/types.h>\nint printf(const char *, ...);\n"
                   "#define EOF (-1)\n#endif\n",
        "bits/types.h": "typedef unsigned long size_t;\n",
        "stdc-predef.h": "#define __STDC_ISO_10646__ 201706L\n"})
    import json
    (root / "profile.json").write_text(json.dumps({
        "format": 2, "name": "fake", "predefined": [["__STDC__", "1"], ["__x86_64__", "1"]],
        "pre_include": "stdc-predef.h",
        "system_dirs": [{"path": "/usr/include", "sysp": 2}], "sysroot": "sysroot"}), encoding="utf-8")
    return root


def test_target_profile_from_sysroot(tmp_path):
    target = fake_target(tmp_path / "target")
    r = pp(tmp_path / "src", {"main.c": "#include <stdio.h>\nint x = EOF + __x86_64__ + __STDC_ISO_10646__;\n"},
           profile=TargetProfile.load(target), path_style="posix-mnt")
    assert '# 1 "/usr/include/stdio.h" 1 3 4' in r.text
    assert '# 1 "/usr/include/stdc-predef.h" 1 3 4' in r.text
    assert " ".join(t.text for t in r.tokens).endswith("int x = ( - 1 ) + 1 + 201706L ;")
    assert r.includes[0].system_header


def test_case_sensitive_sysroot(tmp_path):
    target = fake_target(tmp_path / "target")
    with pytest.raises(PreprocessError) as info:
        pp(tmp_path / "src", {"main.c": "\n#include <STDIO.h>\n"}, profile=TargetProfile.load(target))
    assert (info.value.line, info.value.col, info.value.message) == (2, 10, "STDIO.h: No such file or directory")


def test_minimal_profile(tmp_path):
    r = pp(tmp_path, {"main.c": "__STDC_VERSION__ __STDC__ __STDC_HOSTED__\n#ifdef __GNUC__\ngnu\n#endif\n"})
    assert [t.text for t in r.tokens] == ["201710L", "1", "1"]
    with pytest.raises(PreprocessError) as info:
        pp(tmp_path, {"main.c": "int a;\n  #  include <stdio.h>\n"})
    assert (info.value.line, info.value.col, info.value.message) == (2, 14, "stdio.h: No such file or directory")


_CHILD = r"""
import shutil, sys
from orionparser.languages.c.cpp import Preprocessor, TargetProfile
assert shutil.which("wsl") is None and shutil.which("cpp") is None and shutil.which("clang") is None
r = Preprocessor(profile=TargetProfile.load(sys.argv[1]), path_style="posix-mnt").preprocess(sys.argv[2])
print(len(r.tokens), "tokens")
print(r.text.count("\n"), "lines")
"""


def _run_isolated(target, main):
    env = {"PATH": os.path.dirname(sys.executable), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
           "PYTHONPATH": str(REPO / "src"), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-c", _CHILD, str(target), str(main)], capture_output=True, text=True,
                          env=env, timeout=600)


def test_no_external_tools_needed(tmp_path):
    target = fake_target(tmp_path / "target")
    write(tmp_path / "src", {"main.c": "#include <stdio.h>\nint main(void) { return printf(\"hi\") == EOF; }\n"})
    r = _run_isolated(target, tmp_path / "src" / "main.c")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split()[0] == "33"


@pytest.mark.skipif(not (REAL_TARGET / "profile.json").exists(), reason="the GNU target profile is not installed")
def test_no_external_tools_with_glibc_headers(tmp_path):
    write(tmp_path, {"main.c": "#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n"
                               "int main(void) { puts(\"x\"); return EXIT_SUCCESS; }\n"})
    r = _run_isolated(REAL_TARGET, tmp_path / "main.c")
    assert r.returncode == 0, r.stderr
    assert int(r.stdout.split()[0]) > 1000


def test_lexer_cache_is_invalidated(tmp_path):
    write(tmp_path, {"main.c": '#include "h.h"\n', "h.h": "one\n"})
    p = Preprocessor(profile=TargetProfile.minimal())
    assert [t.text for t in p.preprocess(tmp_path / "main.c").tokens] == ["one"]
    (tmp_path / "h.h").write_text("two three\n")
    os.utime(tmp_path / "h.h", ns=(1, 1))
    assert [t.text for t in p.preprocess(tmp_path / "main.c").tokens] == ["two", "three"]
    clear_cache()


def test_date_and_time_format(tmp_path):
    r = pp(tmp_path, {"main.c": "__DATE__ __TIME__ __TIMESTAMP__\n"})
    date, time_, stamp = (t.text for t in r.tokens)
    assert re.fullmatch(r'"[A-Z][a-z]{2} [ 123]\d \d{4}"', date)
    assert re.fullmatch(r'"\d\d:\d\d:\d\d"', time_)
    assert re.fullmatch(r'"[A-Z][a-z]{2} [A-Z][a-z]{2} [ 123]\d \d\d:\d\d:\d\d \d{4}"', stamp)


# -- #if: value and diagnostics, as GNU cpp 11.4 gives them (cpp -E -std=c17 -undef; "#if E / T / #else / F") --
IF_TABLE = [
    ('-1 < 0u', 'F', []),
    ('-1 > 0u', 'T', []),
    ('0x7fffffffffffffff + 1 < 0', 'T', ['1:28: warning: integer overflow in preprocessor expression']),
    ('-9223372036854775807 - 1 < 0', 'T', []),
    ('1 << 63 < 0', 'T', ['1:13: warning: integer overflow in preprocessor expression']),
    ('1u << 63 > 0', 'T', []),
    ('1 << 64 == 0', 'T', ['1:13: warning: integer overflow in preprocessor expression']),
    ('1 << -1 == 0', 'T', []),
    ('-1 >> 1 == -1', 'T', []),
    ('-1 >> 64 == -1', 'T', []),
    ('8 >> -1 == 16', 'T', []),
    ('-7 / 2 == -3', 'T', []),
    ('-7 % 2 == -1', 'T', []),
    ('7 % -2 == 1', 'T', []),
    ('(-9223372036854775807 - 1) / -1 < 0', 'T', ['1:37: warning: integer overflow in preprocessor expression']),
    ("'\\0' == 0", 'T', []),
    ("'\\x7f' == 127", 'T', []),
    ("'\\x80' < 0", 'T', []),
    ("'\\200' == -128", 'T', []),
    ("'ab' == 0x6162", 'T', ['1:5: warning: multi-character character constant']),
    ("'abcd' < 0x7fffffff", 'T', ['1:5: warning: multi-character character constant']),
    ("'\\xff\\xff\\xff\\xff' == -1", 'T', ['1:5: warning: multi-character character constant']),
    ("L'\\x80' == 128", 'T', []),
    ("u'\\x80' == 128", 'T', []),
    ("U'\\xffffffff' > 0", 'T', []),
    ("L'ab' == 'b'", 'T', ['1:5: warning: character constant too long for its type']),
    ("'\\a\\b\\f\\n\\r\\t\\v' != 0", 'T', ['1:5: warning: character constant too long for its type']),
    ("'\\e' == 27", 'T', []),
    ("'\\?' == 63", 'T', []),
    ("'\\'' == 39", 'T', []),
    ('\'"\' == 34', 'T', []),
    ("'é' == 0xc3a9", 'T', ['1:5: warning: multi-character character constant']),
    ("L'é' == 0xe9", 'T', []),
    ("u'\\u00e9' == 0xe9", 'T', []),
    ("'\\u00e9' == 0xc3a9", 'T', ['1:5: warning: multi-character character constant']),
    ("U'\\U0001F600' == 0x1F600", 'T', []),
    ('u8"x"[0]', 'F', ['1:5: error: token "u8"x"" is not valid in preprocessor expressions']),
    ('1 ? 2 : 3', 'T', []),
    ('0 ? 1/0 : 2', 'T', []),
    ('(1 ? -1 : 0u) > 0', 'T', []),
    ('(0 ? 1 : -1) < 0', 'T', []),
    ('!0 == 1', 'T', []),
    ('~0 == -1', 'T', []),
    ('~0u > 0', 'T', []),
    ('-(-9223372036854775807 - 1) < 0', 'T', ['1:33: warning: integer overflow in preprocessor expression']),
    ('+3 == 3', 'T', []),
    ('1 == 1 == 1', 'T', []),
    ('2 > 1 > 0', 'T', []),
    ('3 & 5 == 1', 'F', []),
    ('(3 & 5) == 1', 'T', []),
    ('1 ', 'T', []),
    (' 2 ^ 3', 'T', []),
    ('1 && 2 ', 'T', []),
    (' 0', 'F', []),
    ('0 ', 'F', []),
    (' 0 && 1/0', 'F', []),
    ('0x1p3', 'F', ['1:5: error: floating constant in preprocessor expression']),
    ('1e2', 'F', ['1:5: error: floating constant in preprocessor expression']),
    ('1.', 'F', ['1:5: error: floating constant in preprocessor expression']),
    ('.5', 'F', ['1:5: error: floating constant in preprocessor expression']),
    ('07 == 7', 'T', []),
    ('0b11 == 3', 'T', []),
    ('0B11 == 3', 'T', []),
    ('0x == 0', 'T', ['1:5: error: invalid suffix "x" on integer constant']),
    ('12ul == 12', 'T', []),
    ('12LU == 12', 'T', []),
    ('12lu', 'T', []),
    ('12uLL', 'T', []),
    ('12llu', 'T', []),
    ('12Ll', 'F', ['1:5: error: invalid suffix "Ll" on integer constant']),
    ('12i', 'F', ['1:5: error: imaginary number in preprocessor expression']),
    ('0xe+1', 'F', ['1:5: error: invalid suffix "+1" on integer constant']),
    ("1''", 'F', ['1:6: error: missing binary operator before token "\'\'"']),
    ("'", 'F', ["1:5: warning: missing terminating ' character", '1:5: error: token "\'" is not valid in preprocessor expressions']),
    ('(1', 'F', ["1:5: error: missing ')' in expression"]),
    ('()', 'F', ["1:6: error: missing expression between '(' and ')'"]),
    ('1 +', 'F', ["1:8: error: operator '+' has no right operand"]),
    ('+', 'F', ["1:6: error: operator '+' has no right operand"]),
    ('1 2', 'F', ['1:7: error: missing binary operator before token "2"']),
    ('(1)(2)', 'F', ['1:8: error: missing binary operator before token "("']),
    ('foo bar', 'F', ['1:9: error: missing binary operator before token "bar"']),
    ('a(1)', 'F', ['1:6: error: missing binary operator before token "("']),
    ('1 = 1', 'F', ['1:7: error: token "=" is not valid in preprocessor expressions']),
    ('"x"', 'F', ['1:5: error: token ""x"" is not valid in preprocessor expressions']),
    ('1,2', 'T', []),
    ('(1,2)', 'T', []),
    ('1 ? 2', 'F', ["1:10: error: '?' without following ':'"]),
    (': 1', 'F', ["1:5: error: operator ':' has no left operand"]),
    ('1 ?: 2', 'F', ["1:8: error: operator '?' has no right operand"]),
    ('18446744073709551616', 'F', ['1:5: warning: integer constant is too large for its type']),
    ('0xffffffffffffffffff', 'T', ['1:5: warning: integer constant is too large for its type']),
    ('99999999999999999999 > 0', 'T', ['1:5: warning: integer constant is too large for its type']),
    ('-18446744073709551615 == 1', 'T', ['1:6: warning: integer constant is so large that it is unsigned']),
    ('9223372036854775807 + 1 < 0', 'T', ['1:29: warning: integer overflow in preprocessor expression']),
    ('true', 'F', []),
    ('false', 'F', []),
]


@pytest.mark.parametrize("expression,branch,diagnostics", IF_TABLE)
def test_if_expression(tmp_path, expression, branch, diagnostics):
    r = pp(tmp_path, {"main.c": "#if %s\nT\n#else\nF\n#endif\n" % expression}, strict=False)
    assert "".join(t.text for t in r.tokens) == branch
    got = ["%d:%d: %s: %s" % (d.line, d.col, "error" if d.severity == "error" else "warning", d.message)
           for d in r.diagnostics]
    assert got == diagnostics


def test_existing_parser_reads_the_text(tmp_path):
    from orionparser.languages.c.pipeline import CPipeline
    target = fake_target(tmp_path / "target")
    r = pp(tmp_path / "src", {"main.c": "#include <stdio.h>\n#define SQ(x) ((x) * (x))\n"
                                        "int f(int a)\n{\n  return SQ(a) +\n    EOF;\n}\n"},
           profile=TargetProfile.load(target))
    tree, positions, _alive = CPipeline().parse_with_positions(r.text, gnu_extensions=True)
    fn = [d for d in tree["declarations"] if d["type"] == "FunctionDefinition"][0]
    start, _end = positions[id(fn)]
    i = r.offsets.index(start)
    assert (r.tokens[i].text, r.tokens[i].line, Path(r.tokens[i].file).name) == ("int", 3, "main.c")
