"""The C preprocessor: -std=, extended identifiers, -iquote/-idirafter/-imacros, #assert, strict=False,
SYNTH tokens, target profile format, the minimal-profile warning.

Expected texts and messages are those of GNU cpp 11.4 for the same inputs (checked with WSL GNU cpp when the
tests were written; tests/conformance/c_pp_cases checks many more against stored GNU output).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from orionparser.languages.c.cpp import Preprocessor, PreprocessError, TargetProfile
from orionparser.languages.c.cpp.std import standard
from orionparser.languages.c.cpp.target import TargetFormatError
from orionparser.languages.c.cpp.tokens import PASTED, SYNTH

BS = "\\"


def write(root, files):
    for name, text in files.items():
        p = Path(root) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def run(tmp_path, text, **kw):
    write(tmp_path, {"main.c": text})
    kw.setdefault("profile", TargetProfile.minimal())
    return Preprocessor(**kw).preprocess(tmp_path / "main.c")


def body(r):
    return " ".join(t.text for t in r.tokens)


# -- -std= -------------------------------------------------------------------------------------------------
def test_standard_names():
    assert standard("ansi").name == standard("c90").name == standard("iso9899:1990").name == "c89"
    assert standard("iso9899:199409").name == "c94"
    assert standard("gnu18").name == "gnu17" and standard("c18").name == "c17"
    assert standard("c23") is None and standard("gnu++17") is None


@pytest.mark.parametrize("std, expected", [
    ("c17", "a 1 z ( , ) 201710L 1"),
    ("gnu17", "a ? ? = define TG 1 TG z ( ) 201710L __STRICT_ANSI__"),
    ("c99", "a 1 z ( , ) 199901L 1"),
    ("gnu89", "a ? ? = define TG 1 TG z ( ) __STDC_VERSION__ __STRICT_ANSI__"),
])
def test_std_trigraphs_comma_rule_and_version(tmp_path, std, expected):
    # minimal profile: __STDC_VERSION__ follows the standard; trigraphs only in ISO modes; GNU's ", ##"
    src = "a // c\n??=define TG 1\nTG\n#define Z(...) z(, ## __VA_ARGS__)\nZ()\n__STDC_VERSION__ __STRICT_ANSI__\n"
    prof = TargetProfile.minimal() if std.startswith("c") else TargetProfile.minimal()
    r = run(tmp_path, src.replace("__STRICT_ANSI__\n", "__STRICT_ANSI__\n" if std.startswith("gnu")
                                  else "1\n"), std=std, strict=False, profile=prof)
    assert body(r) == expected
    assert r.std == standard(std).name
    tri = [d for d in r.diagnostics if "trigraph" in d.message]
    assert tri == ([] if std.startswith("c") else [tri[0]])
    if tri:
        assert (tri[0].line, tri[0].col, tri[0].message) == (2, 1, "trigraph ??= ignored, use -trigraphs to enable")


def test_c90_line_comment_is_an_error_once(tmp_path):
    r = run(tmp_path, "a // one\nb // two\n#define D x // y\nD\n", std="c89", strict=False)
    assert body(r) == "a b x / / y"            # in a directive // is two '/' in C90
    assert [(d.line, d.col, d.severity, d.message) for d in r.diagnostics] == [
        (1, 3, "error", "C++ style comments are not allowed in ISO C90"),
        (1, 3, "note", "(this will be reported only once per input file)")]


def test_unknown_std_is_reported_and_c17_used(tmp_path):
    r = run(tmp_path, "__STDC_VERSION__\n", std="c23", strict=False)
    assert body(r) == "201710L" and r.std == "c17"
    assert [(d.file, d.severity, d.message) for d in r.diagnostics] == [
        ("<command-line>", "warning", "-std=c23 is not a C standard GCC 11 knows: using -std=c17")]


def test_profile_macros_per_standard():
    prof = TargetProfile(name="t", predefined=[("__STDC__", "1"), ("__STDC_VERSION__", "201710L"),
                                               ("__STRICT_ANSI__", "1")],
                         std_predefined={"gnu99": {"undef": ["__STRICT_ANSI__"],
                                                   "define": [["__STDC_VERSION__", "199901L"], ["unix", "1"]]}},
                         sysroot="x")
    assert prof.predefined_for("gnu99") == [("__STDC__", "1"), ("__STDC_VERSION__", "199901L"), ("unix", "1")]
    assert prof.predefined_for("c17") == prof.predefined


def test_pedantic_warnings_only_with_pedantic(tmp_path):
    src = "#define V(...) v(__VA_ARGS__)\n#define N(a, ...) n(a)\nV() N(1)\n#line 0\n"
    plain = run(tmp_path, src, std="c99", strict=False)
    assert plain.diagnostics == []
    ped = run(tmp_path, src, std="c99", strict=False, pedantic=True)
    assert [(d.line, d.severity, d.message) for d in ped.diagnostics] == [
        (3, "pedwarn", 'ISO C99 requires at least one argument for the "..." in a variadic macro'),
        (4, "pedwarn", "line number out of range")]


# -- extended identifiers ----------------------------------------------------------------------------------------
def test_ucn_identifiers_print_like_gnu(tmp_path):
    src = "café x" + BS + "u00e9 " + BS + "u0024a\n#define é 2\n" + BS + "u00e9\n#define S(x) #x\nS(café)\n"
    r = run(tmp_path, src)
    assert body(r) == r'caf\U000000e9 x\U000000e9 $a 2 "café"'
    t = r.tokens[1]
    assert (t.text, t.spelling, t.name) == (r"x\U000000e9", "x" + BS + "u00e9", "xé")
    assert r.tokens[0].spelling == "café" and r.tokens[0].name == "café"


def test_ucn_errors(tmp_path):
    r = run(tmp_path, "a " + BS + "u0040 " + BS + "u00\n", strict=False)
    assert body(r) == "a @ " + BS + " u00"
    assert [(d.line, d.col, d.message) for d in r.diagnostics] == [
        (1, 3, "universal character " + BS + "u0040 is not valid in an identifier")]


def test_no_extended_identifiers_in_c90(tmp_path):
    r = run(tmp_path, "café x" + BS + "u00e9\n", std="c89")
    assert r.text.endswith("café x" + BS + "u00e9\n")


# -- #if, #assert -------------------------------------------------------------------------------------------------
def test_if_errors_keep_gnus_value(tmp_path):
    r = run(tmp_path, "#if -1 / 0u\nT1\n#endif\n#if 1 % 0\nT2\n#endif\n#define X\n#if defined (X\nT3\n#endif\n",
            strict=False)
    assert body(r) == "T1 T2"
    assert [(d.line, d.col, d.message) for d in r.diagnostics] == [
        (1, 8, "division by zero in #if"), (4, 7, "division by zero in #if"), (8, 15, "missing ')' after \"defined\"")]


def test_assertions(tmp_path):
    src = "#assert machine(x)\n#if #machine(x) && #machine && !#cpu\nA\n#endif\n#unassert machine\n#if #machine\nB\n#endif\n"
    r = run(tmp_path, src, strict=False)
    assert body(r) == "A"
    assert [d.message for d in r.diagnostics] == ["#assert is a deprecated GCC extension",
                                                   "assertions are a deprecated extension",
                                                   "assertions are a deprecated extension",
                                                   "assertions are a deprecated extension",
                                                   "#unassert is a deprecated GCC extension",
                                                   "assertions are a deprecated extension"]


def test_profile_assertions(tmp_path):
    prof = TargetProfile(assertions=["system=linux", "cpu=x86_64"])
    r = run(tmp_path, "#if #system(linux) && #cpu(x86_64) && !#system(windows)\nyes\n#endif\n", profile=prof,
            strict=False)
    assert body(r) == "yes"


# -- strict=False: #error goes on, a missing header stops like GCC ---------------------------------------------
def test_error_directive_goes_on(tmp_path):
    r = run(tmp_path, "a\n#error stop\nb\n", strict=False)
    assert body(r) == "a b" and r.errors
    with pytest.raises(PreprocessError, match="#error stop"):
        run(tmp_path, "a\n#error stop\nb\n")


def test_missing_header_stops_with_partial_output(tmp_path):
    r = run(tmp_path, "before\n#include \"nope.h\"\nafter\n", strict=False)
    assert body(r) == "before" and r.errors
    assert r.text.endswith("before")                  # GCC stops there: no final newline
    d, = r.diagnostics
    assert (d.line, d.col, d.message, d.fatal) == (2, 10, "nope.h: No such file or directory", True)


# -- search paths, -imacros ---------------------------------------------------------------------------------------
def test_iquote_idirafter_imacros(tmp_path):
    write(tmp_path, {"q/only_q.h": "from_q\n", "a/after.h": "from_after\n", "imac.h": "#define IMAC 7\nnot_printed\n"})
    r = run(tmp_path, '#include "only_q.h"\n#include <after.h>\nIMAC\n', quote_dirs=[tmp_path / "q"],
            after_dirs=[tmp_path / "a"], imacros=[tmp_path / "imac.h"])
    assert body(r) == "from_q from_after 7"
    with pytest.raises(PreprocessError, match="only_q.h: No such file"):
        run(tmp_path, "#include <only_q.h>\n", quote_dirs=[tmp_path / "q"])


def test_windows_absolute_include_by_path_style(tmp_path):
    write(tmp_path, {"h.h": "inside\n"})
    src = '#include "%s"\n' % str(tmp_path / "h.h").replace(BS, "/")
    assert body(run(tmp_path, src)) == "inside"                                   # native: found
    r = run(tmp_path, src, path_style="posix-mnt", strict=False)                  # like GNU cpp in WSL
    assert r.diagnostics[0].message.endswith(": No such file or directory")


# -- SYNTH ----------------------------------------------------------------------------------------------------------
def test_synthesized_tokens_are_marked(tmp_path):
    r = run(tmp_path, "#define S(x) #x\n#define P(a,b) a##b\nS(q) __LINE__ __FILE__ P(x,y) plain\n")
    string, line, file, pasted, plain = r.tokens
    assert SYNTH == 256
    assert string.text == '"q"' and line.text == "3" and file.text.startswith('"')
    assert string.flags & SYNTH and line.flags & SYNTH and file.flags & SYNTH
    assert pasted.flags & PASTED and not pasted.flags & SYNTH and not plain.flags & (SYNTH | PASTED)


# -- target profiles ------------------------------------------------------------------------------------------------
def test_old_profile_format_is_refused(tmp_path):
    # written by make_target before format 2 ("compiler", "sysroot_files", no "format")
    (tmp_path / "profile.json").write_text(json.dumps({"name": "old", "compiler": "cpp 11.4", "predefined": [],
                                                       "system_dirs": [], "sysroot_files": 1}), encoding="utf-8")
    with pytest.raises(TargetFormatError, match="make the target again"):
        TargetProfile.load(tmp_path)
    (tmp_path / "profile.json").write_text(json.dumps({"format": 3, "name": "new", "predefined": [],
                                                       "system_dirs": []}), encoding="utf-8")
    with pytest.raises(TargetFormatError, match="format 3"):
        TargetProfile.load(tmp_path)
    # a hand-written profile (no generator keys) is read as it is
    (tmp_path / "profile.json").write_text(json.dumps({"name": "toy", "predefined": [["X", "1"]],
                                                       "system_dirs": []}), encoding="utf-8")
    assert TargetProfile.load(tmp_path).predefined_for("gnu99") == [("X", "1")]


def test_case_map_finds_headers_that_differ_only_in_case(tmp_path):
    write(tmp_path / "t" / "sysroot" / "usr" / "include", {"x/ab.h": "lower\n"})
    write(tmp_path / "t" / "sysroot-case" / "1" / "usr" / "include", {"x/AB.h": "upper\n"})
    (tmp_path / "t" / "profile.json").write_text(json.dumps({
        "format": 2, "name": "t", "predefined": [], "system_dirs": [{"path": "/usr/include", "sysp": 2}],
        "case_map": {"/usr/include/x/AB.h": "sysroot-case/1/usr/include/x/AB.h"}}), encoding="utf-8")
    prof = TargetProfile.load(tmp_path / "t")
    r = run(tmp_path, "#include <x/ab.h>\n#include <x/AB.h>\n", profile=prof, path_style="posix-mnt")
    assert body(r) == "lower upper"
    assert '# 1 "/usr/include/x/AB.h" 1 3 4' in r.text
    with pytest.raises(PreprocessError, match="x/Ab.h: No such file"):
        run(tmp_path, "#include <x/Ab.h>\n", profile=prof)


def test_minimal_profile_warning(tmp_path, capsys, monkeypatch):
    from orionparser.languages.c import preprocess
    monkeypatch.setattr(preprocess, "_warned", set())
    tool = preprocess.OrionCpp(None, "none")
    info = tool.info()
    assert info["target"] == "minimal" and "orion-parser target make" in info["warning"]
    write(tmp_path, {"main.c": "x\n"})
    tool.preprocess(tmp_path / "main.c")
    tool.preprocess(tmp_path / "main.c")
    err = capsys.readouterr().err
    assert err.count("no target profile") == 1
