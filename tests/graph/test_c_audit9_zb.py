"""Which built-in target profile stands for a Clang target triple (spec §3.1, §12.22.15; audit9 Maker Zb): the one whose
predefined macros are Clang's for the triple, with the changes the generated table has for it.  The expected values come from clang 18.1.8 itself (skipped without it);
the tests without clang check the selection against the generated table (builtin_triples.py)."""
import functools
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

from orionparser.languages.c import builtin_triples, targets
from orionparser.languages.c.cpp.clang_predefined_rules import normalize_triple

ROOT = Path(__file__).resolve().parents[2]


def _clang_18_1_8():
    if shutil.which("clang") is None:
        return False
    return "18.1.8" in subprocess.run(["clang", "--version"], capture_output=True, text=True).stdout


needs_clang = pytest.mark.skipif(not _clang_18_1_8(), reason="needs clang 18.1.8")

# the triples of the matrix of Checker 3 (tm.py), then the reviewed x86-64 / AArch64 / other ones
MATRIX = """armv7-linux-gnueabihf arm-linux-gnueabihf armv6kz-linux-gnueabihf thumbv4t-linux-gnueabi armv4t-linux-gnueabi
    armeb-linux-gnueabi arm-linux-gnueabihf-elf thumbv7-linux-gnueabihf arm-none-eabi thumbv6kz-linux-gnueabihf
    aarch64-linux-gnu arm-linux-gnueabi armv6-linux-gnueabihf armv4t-linux-gnueabihf""".split()
REVIEWED = """x86_64-linux-gnu x86_64-linux-musl x86_64-pc-linux-gnu x86_64-unknown-linux x86_64 x86_64-linux-gnux32
    x86_64-linux-android x86_64-w64-mingw32 x86_64-pc-windows-msvc x86_64-apple-darwin x86_64-none-elf
    x86_64-unknown-freebsd amd64-linux-gnu x86_64h-apple-darwin x86_64-mti-linux aarch64-linux-musl aarch64-none-elf
    aarch64-none-linux-gnu aarch64-apple-darwin arm64-apple-macos arm64-linux-gnu aarch64-linux-android
    aarch64-linux-android30 aarch64_be-linux-gnu aarch64-w64-mingw32 aarch64-pc-windows-msvc aarch64-linux-ohos
    aarch64-mti-linux aarch64-unknown-unknown arm-linux-musleabi arm-linux-musleabihf arm-linux arm-none-eabihf
    arm-none-gnueabi arm-linux-androideabi arm-linux-androideabi21 arm-windows-gnu arm-apple-ios arm-freebsd-eabi
    arm-netbsd-eabi arm-linux-ohos arm-suse-linux-gnueabi arm-linux-gnueabihf-musl arm-linux-eabihf-gnu
    arm-linux-gnueabihf5 arm-linux-gnueabihf-macho arm-unknown-unknown armv7hl-redhat-linux-gnueabi
    thumb-linux-gnueabihf thumbv7em-none-eabihf ARM-linux-gnueabihf arm-Linux-gnueabihf riscv64-linux-gnu
    i686-linux-gnu nonsense""".split()
TRIPLES = MATRIX + REVIEWED


@functools.lru_cache(None)
def _generator():
    spec = importlib.util.spec_from_file_location("gen_c_builtin_triples",
                                                  ROOT / "tools" / "conformance" / "gen_c_builtin_triples.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(None)
def macros(triple, std="c17"):
    run = subprocess.run(["clang", f"--target={triple}", f"-std={std}", "-dM", "-E", "-x", "c", os.devnull],
                         capture_output=True, text=True)
    if run.returncode:
        return None
    return dict(re.match(r"#define (\S+) ?(.*)", line).groups() for line in run.stdout.splitlines())


def differing(triple, name, std="c17"):
    one = macros(triple, std)
    other = macros(targets.load_profile(targets.builtin_target("builtin:" + name)).clang_target, std)
    return {k for k in one.keys() | other.keys() if one.get(k) != other.get(k)}


def clang_answer(triple):
    """The profile whose macros are clang's for the triple (but for __NO_MATH_ERRNO__), else None."""
    if macros(triple) is None:
        return None
    return next((n.split(":")[1] for n, _ in targets.list_builtin_targets()
                 if differing(triple, n.split(":")[1]) <= {"__NO_MATH_ERRNO__"}), None)


@pytest.fixture
def nothing_set_up(monkeypatch, tmp_path):
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "none"))


@needs_clang
@pytest.mark.parametrize("triple", TRIPLES)
def test_the_selected_profile_is_the_one_with_clangs_macros(nothing_set_up, monkeypatch, triple):
    expected = clang_answer(triple)
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    if expected is None:
        assert targets.builtin_name_for(triple) is None or triple in builtin_triples.KEPT
        if triple not in builtin_triples.KEPT:
            with pytest.raises(targets.TargetMismatch, match="no built-in profile has its macros"):
                targets.find_target()
        return
    assert targets.find_target()[0].name == expected
    name, changes = targets.triple_entry(triple)
    for std in ("c89", "c17", "gnu17", "gnu2x"):
        assert {n: macros(triple, std).get(n) for n in differing(triple, name, std)} == dict(changes)
    # the macros the preprocessor starts with are clang's, whether the profile is found or named, in both modes
    generator = _generator()
    for named in (None, "builtin:" + name):
        profile = targets.target_profile(targets.find_target(named)[0])
        for std, spelling in generator.STD_SPELLING.items():
            for strict in (False, True):
                assert generator.effective_difference(profile, std, strict, macros(triple, spelling)) == []


@needs_clang
def test_the_kept_names_record_their_differences():
    assert set(builtin_triples.KEPT) == {"arm", "aarch64", "x86_64"}
    for triple, (name, recorded) in builtin_triples.KEPT.items():
        assert differing(triple, name) == set(recorded) and "__linux__" in recorded


@needs_clang
@pytest.mark.parametrize("triple", TRIPLES + ["linux-arm-gnueabi", "arm-gnueabi", "aarch64-pc-gnu", "arm-none--gnu"])
def test_triples_are_normalized_as_clang_does(triple):
    run = subprocess.run(["clang", f"--target={triple}", "-print-target-triple"], capture_output=True, text=True)
    if not run.stdout or "mingw" in triple or "windows" in triple:
        pytest.skip("clang prints none, or the Windows spellings (left as they are)")
    assert "-".join(normalize_triple(triple)) == run.stdout.strip()


@needs_clang
def test_every_architecture_of_the_table_has_clangs_macros():
    """(The whole table: gen_c_builtin_triples.py --check, some minutes.)"""
    for name, changes, arches, rests in builtin_triples.ROWS:
        for arch in arches:
            for rest in {rests[0], rests[-1]}:
                triple = f"{arch}-unknown-" + rest.replace(" -", "").replace(" ", "-")
                assert {n: macros(triple).get(n) for n in differing(triple, name)} == dict(changes), triple


def test_a_found_profile_of_another_architecture_does_not_hide_the_mismatch(monkeypatch, tmp_path):
    import json
    folder = tmp_path / "targets" / "x86"
    folder.mkdir(parents=True)
    (folder / "profile.json").write_text(json.dumps({"format": 2, "name": "x86", "predefined": [["__x86_64__", "1"]],
                                                     "system_dirs": []}), encoding="utf-8")
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(folder.parent))
    for triple in ("arm-none-eabi", "arm-linux-androideabi", "aarch64-none-elf", "aarch64-apple-darwin"):
        monkeypatch.setenv("ORION_CLANG_TARGET", triple)
        with pytest.raises(targets.TargetMismatch, match="no built-in profile has its macros"):
            targets.find_target()
    monkeypatch.setenv("ORION_CLANG_TARGET", "aarch64-linux-gnu")
    assert targets.find_target()[0].name == "aarch64"


def test_a_named_profile(monkeypatch):
    """Named explicitly: a built-in ARM profile must be the triple's; for the others the architecture must agree."""
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-none-eabi")
    with pytest.raises(targets.TargetMismatch, match="builtin:arm is not it"):
        targets.find_target("builtin:arm")
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-suse-linux-gnueabi")      # (SUSE's gnueabi is hard-float)
    with pytest.raises(targets.TargetMismatch, match="soft-float ARM profile"):
        targets.find_target("builtin:arm")
    monkeypatch.setenv("ORION_CLANG_TARGET", "aarch64-none-elf")
    assert targets.find_target("builtin:aarch64")[0].name == "aarch64"
    monkeypatch.setenv("ORION_CLANG_TARGET", "x86_64-apple-darwin")
    assert targets.find_target("builtin:x86_64")[0].name == "x86_64"


@pytest.mark.parametrize("triple, agrees", [("arm-none-eabi", False), ("aarch64-none-elf", False),
                                            ("arm-linux-gnueabihf", True)])
def test_the_cli_the_api_and_build_project_agree(nothing_set_up, monkeypatch, tmp_path, triple, agrees):
    from orionparser.graph.project import build_project
    from orionparser.languages.c.source_map import analyze_c_unit
    source = tmp_path / "p" / "a.c"
    source.parent.mkdir()
    source.write_text("int a(void) { return 1; }\n", encoding="utf-8")
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    run = subprocess.run([sys.executable, "-m", "orionparser", "analyze", str(source), "--no-cache"], capture_output=True,
                         text=True, encoding="utf-8", env=dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1"))
    assert (run.returncode == 0) is agrees, run.stderr
    for call in (lambda: analyze_c_unit(source, root=source.parent),
                 lambda: build_project(source.parent, use_cache=False)):
        if agrees:
            call()
        else:
            with pytest.raises(targets.TargetMismatch):
                call()


@pytest.mark.parametrize("command", ["parse", "tokens", "analyze", "graph", "list"])
def test_the_help_of_target_names_every_builtin_target(command):
    run = subprocess.run([sys.executable, "-m", "orionparser", command, "--help"], capture_output=True, text=True,
                         encoding="utf-8", env=dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1",
                                                    COLUMNS="200"))
    assert run.returncode == 0, run.stderr
    names = set(re.findall(r"builtin:[\w-]+", run.stdout))
    assert names == {name for name, _ in targets.list_builtin_targets()} and "builtin:arm-hf" in names


# __NO_MATH_ERRNO__ is defined for musl's triples and not for glibc's: both directions of the change
_ERRNO = "#ifdef __NO_MATH_ERRNO__\nenum { E = 1 };\n#else\nenum { E = 0 };\n#endif\n"
_ERRNO_TRIPLES = [("x86_64-linux-gnu", 0, ["-U__NO_MATH_ERRNO__"]), ("x86_64-linux-musl", 1, None),
                  ("aarch64-linux-gnu", 0, ["-U__NO_MATH_ERRNO__"]), ("aarch64-linux-musl", 1, None),
                  ("arm-linux-gnueabi", 0, ["-U__NO_MATH_ERRNO__"]), ("arm-linux-musleabi", 1, None),
                  ("arm-linux-gnueabihf", 0, None), ("arm-linux-musleabihf", 1, ["-D__NO_MATH_ERRNO__=1"])]


def _value(graph):
    return next(d["value"] for _, d in graph.nodes(data=True) if d.get("role") == "enumerator")


@pytest.mark.parametrize("triple, value, changes", _ERRNO_TRIPLES)
def test_ifdef_answers_as_for_the_triple(nothing_set_up, monkeypatch, tmp_path, triple, value, changes):
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    if _clang_18_1_8():
        assert ("__NO_MATH_ERRNO__" in macros(triple)) == bool(value)
    source = tmp_path / "e.c"
    source.write_text(_ERRNO, encoding="utf-8")
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    for gnu in (True, False):
        graph = build_c_graph(analyze_c_unit(source, gnu_extensions=gnu))
        assert _value(graph) == value
        assert graph.graph["preprocessor"].get("target_macros") == changes


def test_the_graph_cache_keeps_the_triples_apart(nothing_set_up, monkeypatch, tmp_path):
    from orionparser.graph.cache import cache_key, load_or_build
    source = tmp_path / "e.c"
    source.write_text(_ERRNO, encoding="utf-8")
    keys = set()
    for _ in range(2):
        for triple, value, changes in _ERRNO_TRIPLES:
            monkeypatch.setenv("ORION_CLANG_TARGET", triple)
            key, material = cache_key(source)
            keys.add(key)
            assert material["preprocessor"].get("target_macros") == changes
            assert _value(load_or_build(source, cache_dir=tmp_path / "cache")) == value
    assert len(keys) == len(_ERRNO_TRIPLES)


def test_a_profile_without_a_triple_is_unchanged(nothing_set_up, monkeypatch):
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)
    folder = targets.builtin_target("builtin:x86_64")
    assert targets.target_profile(folder) is targets.load_profile(folder)
    monkeypatch.setenv("ORION_CLANG_TARGET", "x86_64-linux-gnu")
    assert "__NO_MATH_ERRNO__" not in dict(targets.target_profile(folder).predefined)
    assert "__NO_MATH_ERRNO__" in dict(targets.load_profile(folder).predefined)       # (the shared one is not touched)
    monkeypatch.setenv("ORION_CLANG_TARGET", "x86_64-apple-darwin")                   # (named, not the triple's)
    assert targets.target_profile(folder) is targets.load_profile(folder)
