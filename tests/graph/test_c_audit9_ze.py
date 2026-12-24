"""The architecture an analysis stands for, asked in one place (targets.target_arch), the strict mode's __has_warning and
__is_target_arch / __is_target_vendor, and a named built-in profile with a triple of an unknown architecture (spec §12.22.18;
audit9 Maker Ze).  The expected values come from clang 18.1.8 at test time."""
import functools
import os
from pathlib import Path
import random
import re
import shutil
import string
import subprocess

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c import builtin_triples, targets
from orionparser.languages.c.clang_warning_groups import WARNING_GROUPS
from orionparser.languages.c.cpp.clang_predefined import TABLES
from orionparser.languages.c.cpp.preprocessor import Preprocessor
from orionparser.languages.c.source_map import analyze_c_unit

SOURCE = Path(targets.__file__).resolve().parents[2]


def _clang_18_1_8():
    if shutil.which("clang") is None:
        return False
    return "18.1.8" in subprocess.run(["clang", "--version"], capture_output=True, text=True).stdout


needs_clang = pytest.mark.skipif(not _clang_18_1_8(), reason="needs clang 18.1.8")


@pytest.fixture
def nothing_set_up(monkeypatch, tmp_path):
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "targets"))
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)


@functools.lru_cache(None)
def clang(triple, text, *flags):
    """clang's first error as (place, message), None if it accepts the text."""
    run = subprocess.run(["clang", f"--target={triple}", "-std=c17", *flags, "-fsyntax-only", "-fno-caret-diagnostics",
                          "-x", "c", "-"], input=text, capture_output=True, text=True)
    found = re.search(r"^<stdin>:(\d+:\d+): (?:fatal )?error: (.*?)(?: \[-W[^\]]*\])?$", run.stderr, re.M)
    assert (found is None) == (run.returncode == 0), run.stderr
    return found and found.groups()


def orion(path, text, strict):
    path.write_text(text, encoding="utf-8")
    try:
        build_c_graph(analyze_c_unit(path, gnu_extensions=not strict))
    except Exception as error:
        found = re.search(r":(\d+:\d+): *(?:error: )?(.*)", str(error).splitlines()[0])
        return found.groups() if found else repr(error)
    return None


def both(path, triple, text, strict=True):
    return (clang(triple, text, "-pedantic-errors" if strict else "-fgnu-keywords"), orion(path, text, strict))


# -- the architecture is asked in one place -----------------------------------------------------------------------------
_ABI = [f"struct s {{ char a[16]; }}; _Static_assert(_Alignof(_Atomic struct s) == {n}, \"\");\n" for n in (1, 8, 16)] + [
    f"struct z {{ char a; int : 0; char b; }}; _Static_assert(_Alignof(struct z) == {n}, \"\");\n" for n in (1, 4)] + [
    f"struct z {{ char a; long long : 0; }}; _Static_assert(sizeof(struct z) == {n}, \"\");\n" for n in (4, 8)] + [
    f"struct d {{ char c; }} __attribute__((aligned)); _Static_assert(_Alignof(struct d) == {n}, \"\");\n" for n in (8, 16)] + [
    f"_Static_assert(sizeof(long double) == {n}, \"\");\n" for n in (8, 16)] + [
    "_Static_assert(1.0L + 0x1p-60L != 1.0L, \"\");\n", "_Static_assert(1.0L + 0x1p-100L != 1.0L, \"\");\n",
    "__int128 x;\n", "void f(void) { __asm__(\"\" : : : \"r3\"); }\n",
    "void f(void) { __asm__(\"\" : : : \"x20\"); }\n", "void f(void) { __asm__(\"\" : : : \"rax\"); }\n",
    "__float128 x;\n"]                    # (__int128_t, __SVInt8_t: read once, when the parser is imported)
_SPELLINGS = """arm64-linux-gnu aarch64-linux-gnu arm64-pc-linux-gnu-elf linux-arm64-gnu arm64-linux-musl amd64-linux-gnu
    linux-x86_64-gnu x86_64-pc-linux-gnu thumb-linux-gnueabi armv4t-none-linux-gnueabi linux-arm-gnueabi
    arm-linux-gnueabihf arm-suse-linux-gnueabi linux-arm-gnueabihf thumbv6kz-linux-gnueabihf""".split()


@needs_clang
@pytest.mark.parametrize("triple", _SPELLINGS)
def test_every_spelling_of_a_triple_has_its_abi(nothing_set_up, monkeypatch, tmp_path, triple):
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    for text in _ABI:
        theirs, ours = both(tmp_path / "a.c", triple, text, strict=False)
        assert (theirs and theirs[0]) == (ours and ours[0]), text


@needs_clang
@pytest.mark.parametrize("name", ["builtin:arm", "builtin:arm-hf", "builtin:aarch64", "builtin:x86_64"])
def test_the_profile_alone_is_its_architecture_throughout(nothing_set_up, monkeypatch, tmp_path, name):
    monkeypatch.setenv("ORION_C_TARGET", name)
    triple = targets.load_profile(targets.builtin_target(name)).clang_target
    assert targets.target_arch() == targets.triple_arch(triple)
    for text in _ABI:
        theirs, ours = both(tmp_path / "a.c", triple, text, strict=False)
        assert (theirs and theirs[0]) == (ours and ours[0]), text


def test_every_spelling_the_table_accepts_has_the_architecture_of_its_profile(nothing_set_up, monkeypatch):
    for shape, (name, _) in builtin_triples.SHAPES.items():
        arch, system, environment = shape.split(" ")[:3]
        tail = "" if environment == "-" else "-" + environment
        expected = targets.profile_arch(targets.load_profile(targets.builtin_target(name)))
        for triple in (f"{arch}-{system}{tail}", f"{arch}-pc-{system}{tail}", f"{system}-{arch}{tail}",
                       f" {arch}-{system}5.10{tail} "):
            if targets.builtin_name_for(triple.strip()) is None:         # (LLVM reads another shape there)
                continue
            monkeypatch.setenv("ORION_CLANG_TARGET", triple)
            assert targets.target_arch() == expected, triple


def test_nothing_else_reads_the_triple():
    """The environment variables and the text of an architecture name: only targets.py (and the cache's key, the CLI)."""
    variables = re.compile(r"environ[^\n]*(?:ORION_CLANG_TARGET|ORION_C_TARGET)")
    names = re.compile(r"startswith\(\s*\(?\s*\"(?:arm|thumb|aarch64|x86_64|amd64)\"")
    allowed = {"languages/c/targets.py": 9, "graph/cache.py": 1, "cli.py": 1,
               "languages/c/cpp/clang_predefined_rules.py": 1}      # (arm_version: of an operand, not of the target)
    for path in SOURCE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found = len(variables.findall(text)) + len(names.findall(text))
        assert found <= allowed.get(path.relative_to(SOURCE).as_posix(), 0), path


# -- a named built-in profile and a triple of an architecture Orion does not know ----------------------------------------
_UNKNOWN = ["riscv64-linux-gnu", "i686-linux-gnu", "powerpc64le-linux-gnu", "s390x-linux-gnu", "wasm32-wasi", "nonsense"]


@pytest.mark.parametrize("name", ["builtin:x86_64", "builtin:arm", "builtin:arm-hf", "builtin:aarch64"])
@pytest.mark.parametrize("triple", _UNKNOWN)
def test_a_named_builtin_is_not_used_for_an_unknown_architecture(nothing_set_up, monkeypatch, triple, name):
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    for how in ("--target", "ORION_C_TARGET", "folder"):
        with pytest.raises(targets.TargetMismatch, match=f"{name if how != 'folder' else 'builtin_targets'}.* is not it"):
            if how == "--target":
                targets.find_target(name)
            else:
                monkeypatch.setenv("ORION_C_TARGET",
                                   name if how == "ORION_C_TARGET" else str(targets.builtin_target(name)))
                targets.find_target()
        monkeypatch.delenv("ORION_C_TARGET", raising=False)


def test_a_profile_the_user_made_is_still_used(nothing_set_up, monkeypatch, tmp_path):
    """(Undecided, spec §12.22.18: neither its architecture nor its OS is compared with a triple Orion does not know.)"""
    folder = tmp_path / "targets" / "mine"
    shutil.copytree(targets.builtin_target("builtin:x86_64"), folder)
    monkeypatch.setenv("ORION_CLANG_TARGET", "riscv64-linux-gnu")
    assert targets.find_target()[0] == folder
    assert targets.find_target(str(folder))[0] == folder
    assert targets.target_arch() == "x86_64"


# -- __has_warning ------------------------------------------------------------------------------------------------------
THREE = ("x86_64-linux-gnu", "arm-linux-musleabi", "aarch64-linux-gnu")


def answers(path, triple, monkeypatch, lines):
    """{k: value} of `@k <expression>` lines in the strict mode, (clang's, Orion's)."""
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    path.write_text("".join(f"@{k} {line}\n" for k, line in enumerate(lines)), encoding="utf-8")
    theirs = subprocess.run(["clang", f"--target={triple}", "-std=c17", "-pedantic-errors", "-E", "-P",
                             "-Wno-everything", str(path)], capture_output=True, text=True).stdout
    profile = targets.target_profile(targets.find_target()[0])
    ours = Preprocessor(profile=profile, strict=True, std="c17", pedantic="clang").preprocess(str(path)).text
    out = [dict(re.findall(r"@ *(\d+) +(\w+)", text)) for text in (theirs, ours)]
    assert len(out[0]) == len(lines)
    return out


@needs_clang
@pytest.mark.parametrize("triple", THREE)
def test_every_warning_group_is_known(nothing_set_up, monkeypatch, tmp_path, triple):
    """The groups read from clang's own table, and names beside them."""
    known = sorted(WARNING_GROUPS | {name[2:] for name in TABLES["x86_64-linux-gnu"]["has"]["warning"]})
    assert {"#warnings", "CL4", "NSObject-attribute", "arc-performSelector-leaks"} <= set(known)
    names = known + [n.lower() for n in known if n != n.lower()] + [n + "x" for n in known] + ["everything", "no-all"]
    theirs, ours = answers(tmp_path / "w.c", triple, monkeypatch, [f'__has_warning("-W{n}")' for n in names])
    assert [n for k, n in enumerate(names) if theirs[str(k)] != ours.get(str(k))] == []


@needs_clang
@pytest.mark.parametrize("operand", [
    '("-W" "all")', '("-W" "a" /**/ "ll")', '("-" "Wall" "")', r'("-W\x61ll")', r'("-W\141ll")', '("-W" "foo")',
    r'("-Wall\0")', "", ' "-Wall"', "()", "(", '("-Wall"', '("-Wall" x)', '("-Wall", "a")', "(x)", '(L"-Wall")',
    '("-Wall" L"x")', '("-Wall" u8"x")', "(\"-Wall\" 'x')", '("-Wall" 1)', '("-Wall" +)', '(("-Wall"))', '("Wall")',
    '("-W")', '("-Rpass")', '("")', '("-Wall" (x))', '(x y)', '(, "-Wall")', "('a')", "(1)", "(W)"])
def test_the_operand_of_has_warning(nothing_set_up, monkeypatch, tmp_path, operand):
    text = f'int x;\n#define W "-Wall"\n#if !__has_warning{operand}\n#error no\n#endif\n'
    monkeypatch.setenv("ORION_CLANG_TARGET", "x86_64-linux-gnu")
    theirs, ours = both(tmp_path / "o.c", "x86_64-linux-gnu", text)
    clean = [answer and (answer[0], answer[1].replace("#error ", "")) for answer in (theirs, ours)]
    assert clean[0] == clean[1]


# -- __is_target_arch, __is_target_vendor -------------------------------------------------------------------------------
_VERSIONED = ("arm", "armeb", "thumb", "aarch64", "aarch64_be", "aarch64_32", "arm64", "arm64_32", "arm64e", "arm64ec", "ARM")


@needs_clang
@pytest.mark.parametrize("triple", ["arm-linux-gnueabi", "arm-linux-gnueabihf", "thumb-linux-gnueabi",
                                    "armv6kz-linux-musleabihf", "aarch64-linux-gnu", "arm64-pc-linux-musl", "x86_64-linux-gnu"])
def test_architecture_names(nothing_set_up, monkeypatch, tmp_path, triple):
    pick = random.Random(triple)
    letters = string.ascii_lowercase + string.digits + "_"
    versions = ["", "eb", "v4eb", "ebv4", "v7ebx", "xx", "v", "vx", *letters] + sorted(
        {v for table in TABLES.values() for v in table["has"]["target"]["other_versions"]}) + [
        "v" + pick.choice(string.digits) + "".join(pick.choices(letters, k=pick.randrange(4))) for _ in range(300)]
    names = [p + v for p in _VERSIONED for v in versions] + ["x86_64", "amd64", "x86_64h", "x86", "i386", "xscale", "xscaleeb"]
    theirs, ours = answers(tmp_path / "t.c", triple, monkeypatch, [f"__is_target_arch({n})" for n in names])
    assert [(n, theirs[str(k)]) for k, n in enumerate(names) if theirs[str(k)] != ours.get(str(k))] == []


@needs_clang
@pytest.mark.parametrize("triple", ["x86_64-linux-gnu", "x86_64-pc-linux-gnu", "x86_64-unknown-linux-gnu",
                                    "arm-suse-linux-gnueabi", "aarch64-none-linux-gnu", "arm64-foo-linux-gnu"])
def test_vendor_names(nothing_set_up, monkeypatch, tmp_path, triple):
    names = ["pc", "PC", "unknown", "none", "suse", "foo", "apple", "linux", "gnu"]
    theirs, ours = answers(tmp_path / "v.c", triple, monkeypatch, [f"__is_target_vendor({n})" for n in names])
    assert theirs == ours
