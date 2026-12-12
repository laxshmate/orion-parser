"""The built-in targets (musl libc headers shipped with the package): selection, priority, `target list`, and
analysis of a file that includes <stdio.h> without any target set up (no GCC, no sysroot)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from orionparser.languages.c import targets
from orionparser.languages.c.cpp import Preprocessor, TargetProfile
from orionparser.languages.c.targets import (BUILTIN_DIR, TargetNotFound, builtin_target, find_target,
                                             list_builtin_targets)

SOURCE = textwrap.dedent("""\
    #include <stdio.h>
    #include <stdlib.h>
    #include <string.h>
    #include <stdint.h>
    #include <stdarg.h>
    #include <limits.h>
    static int twice(int v) { return v * 2; }
    int main(int argc, char **argv) {
        char buf[BUFSIZ > 100 ? 16 : 8];
        snprintf(buf, sizeof buf, "%d", twice(argc));
        puts(buf);
        return argv ? 0 : (int)strlen(buf);
    }
    """)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "no-targets"))
    return tmp_path


def user_target(folder):
    (folder / "sysroot").mkdir(parents=True)
    (folder / "profile.json").write_text(json.dumps({"format": 2, "name": folder.name, "predefined": [],
                                                     "system_dirs": [], "sysroot": "sysroot"}), encoding="utf-8")
    return folder


def python_only_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("ORION_CPP", "ORION_C_TARGET")}
    env["PATH"] = str(Path(sys.executable).parent)       # no cpp / clang / WSL
    env["PYTHONUTF8"] = "1"
    env.update(extra)
    return env


def run(args, env):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_the_package_ships_four_targets():
    assert [n for n, _ in list_builtin_targets()] == ["builtin:aarch64", "builtin:arm", "builtin:arm-hf",
                                                      "builtin:x86_64"]
    for name, folder in list_builtin_targets():
        if name == "builtin:arm-hf":            # (the hard-float ARM profile has builtin:arm's headers: audit9 V)
            assert json.loads((folder / "profile.json").read_text(encoding="utf-8"))["sysroot"] == "../arm/sysroot"
            continue
        assert (folder / "sysroot" / "usr" / "include" / "stdio.h").is_file()
        assert (folder / "sysroot" / "usr" / "include" / "bits" / "alltypes.h").is_file()
        assert (folder / "sysroot" / "usr" / "include" / "stddef.h").is_file()    # musl's own, not GCC's
    assert (BUILTIN_DIR / "COPYRIGHT.musl").is_file()


def test_nothing_set_up_uses_the_builtin_default(clean_env):
    folder, how = find_target()
    assert folder == builtin_target("builtin:x86_64")
    assert how.startswith("built-in") and "no target in" in how


def test_user_targets_come_before_the_builtin_one(clean_env, monkeypatch):
    mine = user_target(clean_env / "no-targets" / "mine")
    folder, how = find_target()
    assert folder == mine and not how.startswith("built-in")
    other = user_target(clean_env / "other")
    monkeypatch.setenv("ORION_C_TARGET", str(other))
    assert find_target()[0] == other
    assert find_target(str(mine))[0] == mine                      # --target before ORION_C_TARGET


def test_builtin_is_chosen_by_name(clean_env, monkeypatch):
    assert find_target("builtin:arm") == (builtin_target("builtin:arm"), "--target")
    monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    assert find_target() == (builtin_target("builtin:arm"), "ORION_C_TARGET")
    user_target(clean_env / "no-targets" / "mine")
    assert find_target()[0] == builtin_target("builtin:arm")      # an explicit choice beats the targets folder
    with pytest.raises(TargetNotFound, match="builtin:mips.*builtin:arm"):
        find_target("builtin:mips")


def test_profiles_describe_their_targets():
    x86 = TargetProfile.load(builtin_target("builtin:x86_64"))
    arm = TargetProfile.load(builtin_target("builtin:arm"))
    macros = {n: dict(p.predefined) for n, p in (("x86", x86), ("arm", arm))}
    assert macros["x86"]["__SIZEOF_POINTER__"] == "8" and macros["x86"]["__x86_64__"] == "1"
    assert macros["arm"]["__SIZEOF_POINTER__"] == "4" and macros["arm"]["__arm__"] == "1"
    assert "__x86_64__" not in macros["arm"] and "__arm__" not in macros["x86"]
    assert macros["arm"]["__CHAR_UNSIGNED__"] == "1" and "__CHAR_UNSIGNED__" not in macros["x86"]
    for table in macros.values():
        assert table["__GNUC__"] == "4" and "__clang__" not in table     # GNU C compatible, not Clang
    assert x86.type_layout["long"] == (8, 8) and arm.type_layout["long"] == (4, 4)
    assert x86.type_layout["pointer"] == (8, 8) and arm.type_layout["pointer"] == (4, 4)
    assert arm.types["char_signed"] is False and x86.types["char_signed"] is True
    a64 = TargetProfile.load(builtin_target("builtin:aarch64"))
    m64 = dict(a64.predefined)
    assert m64["__aarch64__"] == "1" and m64["__CHAR_UNSIGNED__"] == "1" and m64["__WCHAR_UNSIGNED__"] == "1"
    assert m64["__SIZEOF_LONG_DOUBLE__"] == "16" and "__x86_64__" not in m64 and "__arm__" not in m64
    assert a64.types["char_signed"] is False and a64.types["wchar_signed"] is False
    assert a64.type_layout["long"] == (8, 8) and a64.type_layout["__builtin_va_list"] == (32, 8)
    assert a64.clang_target == "aarch64-linux-musl"
    for profile in (x86, arm, a64):
        assert profile.name.startswith("builtin:") and not profile.is_minimal
        assert dict(profile.predefined_for("c99"))["__STDC_VERSION__"] == "199901L"
        assert "__STDC_VERSION__" not in dict(profile.predefined_for("c89"))


def test_standard_headers_are_found_and_sizes_follow_the_target(tmp_path):
    source = tmp_path / "t.c"
    source.write_text("#include <limits.h>\n#include <stdint.h>\nlong_max LONG_MAX\nptr_max UINTPTR_MAX\n"
                      "#if CHAR_MIN < 0\nchar_signed\n#endif\n", encoding="utf-8")
    seen = {}
    for name in ("builtin:x86_64", "builtin:arm"):
        profile = TargetProfile.load(builtin_target(name))
        seen[name] = Preprocessor(profile=profile, strict=True).preprocess(str(source)).text
    x86, arm = seen["builtin:x86_64"], seen["builtin:arm"]
    assert "0x7fffffffffffffffL" in x86 and "char_signed" in x86 and "0xffffffffffffffffu" in x86
    assert "0x7fffffffL" in arm and "char_signed" not in arm and "0xffffffffu" in arm
    assert "0x7fffffffffffffffL" not in arm


def enum_values(graph):
    return {data["name"]: data.get("value") for _, data in graph.nodes(data=True)
            if data.get("role") == "enumerator"}


def test_graph_constants_use_the_layout_of_the_target(c_graph, clean_env, monkeypatch):
    text = ("#include <stddef.h>\nenum { L = sizeof(long), P = sizeof(void *), W = sizeof(long long), "
            "C = '\\xff', N = sizeof(size_t) };\nint f(void) { return 0; }\n")
    monkeypatch.setenv("ORION_C_TARGET", "builtin:x86_64")
    assert enum_values(c_graph(text, preprocess=True)) == {"L": 8, "P": 8, "W": 8, "C": -1, "N": 8}
    monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    assert enum_values(c_graph(text, name="b.c", preprocess=True)) == {"L": 4, "P": 4, "W": 8, "C": 255, "N": 4}


def test_function_redeclared_with_typeof_and_asm_is_still_a_function(c_graph, clean_env, monkeypatch):
    """musl's __REDIR (32-bit time_t): `__typeof__(time) time __asm__("__time64");` keeps `time` a function."""
    monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    graph = c_graph("#include <time.h>\nlong now(void) { return (long)time(0); }\n", preprocess=True)
    calls = [d for _, d in graph.nodes(data=True) if d.get("kind") == "Call" and d.get("callee_name") == "time"]
    variables = [d for _, d in graph.nodes(data=True) if d.get("kind") == "Var" and d.get("name") == "time"]
    assert [c["resolved"] for c in calls] == ["external"] and variables == []


def test_target_list_shows_the_builtin_targets(tmp_path):
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "none"))
    result = run(["target", "list"], env)
    assert result.returncode == 0, result.stderr
    assert "builtin:x86_64" in result.stdout and "builtin:arm" in result.stdout
    assert "in use:" in result.stdout and "x86_64" in result.stdout.split("in use:")[1]
    user_target(tmp_path / "targets" / "mine")
    result = run(["target", "list"], python_only_env(ORION_TARGETS_DIR=str(tmp_path / "targets")))
    assert " * mine" in result.stdout and "builtin:arm" in result.stdout        # a user target still wins
    assert "[built-in" not in result.stdout.split("in use:")[1]


def test_analysis_without_any_target_reports_the_builtin_one(tmp_path):
    source = tmp_path / "hello.c"
    source.write_text(SOURCE, encoding="utf-8")
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "none"), ORION_CACHE_DIR=str(tmp_path / "cache"))
    graph = run(["graph", source, "--kind", "flowchart", "--symbol", "main"], env)
    assert graph.returncode == 0, graph.stderr
    assert json.loads(graph.stdout)["kind"] == "flowchart"
    listed = run(["list", source, "--kind", "functions", "--format", "tsv"], env)
    assert listed.returncode == 0, listed.stderr
    assert "twice" in listed.stdout and "main" in listed.stdout
    analyzed = run(["analyze", source, "--all"], env)
    assert analyzed.returncode == 0, analyzed.stderr
    data = json.loads(analyzed.stdout)
    info = (data[0] if isinstance(data, list) else data)["preprocessor"]
    assert info["target"] == "builtin:x86_64" and info["builtin_target"] is True
    assert "built-in target" in info["note"] and "warning" not in info
    arm = run(["analyze", source, "--all", "--target", "builtin:arm", "--no-cache"], env)
    assert arm.returncode == 0, arm.stderr
    data = json.loads(arm.stdout)
    info = (data[0] if isinstance(data, list) else data)["preprocessor"]
    assert info["target"] == "builtin:arm" and "note" not in info        # chosen explicitly: no "nothing set up" note


def test_server_notes_the_builtin_target(tmp_path, monkeypatch):
    from orionparser.languages.c.preprocess import select_preprocessor
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "none"))
    info = select_preprocessor().info()
    assert info["target"] == "builtin:x86_64" and "note" in info
    assert targets.BUILTIN_NOTE.split("{")[0] in info["note"]


# -- one setting is enough: ORION_CLANG_TARGET and the profile agree (2026-12-12, spec §3.1) ------------------------
def x86_user_target(folder):
    """A user profile of x86_64 (its macros say so), as `target make` writes for GCC."""
    (folder / "sysroot").mkdir(parents=True)
    (folder / "profile.json").write_text(json.dumps({
        "format": 2, "name": folder.name, "predefined": [["__x86_64__", "1"], ["__SIZEOF_POINTER__", "8"],
                                                          ["__SIZEOF_INT__", "4"], ["__SIZEOF_LONG__", "8"]],
        "system_dirs": [], "sysroot": "sysroot"}), encoding="utf-8")
    return folder


@pytest.fixture
def clang_env(clean_env, monkeypatch):
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)
    targets._clang_targets.clear()
    yield clean_env
    targets._clang_targets.clear()


@pytest.mark.parametrize("triple, arch", [("arm-linux-musleabi", "arm"), ("aarch64-linux-gnu", "aarch64"),
                                          ("armv7-linux-gnueabihf", "arm-hf"), ("arm-linux-gnueabihf", "arm-hf")])
def test_clang_target_alone_picks_the_builtin_profile_of_its_architecture(clang_env, monkeypatch, triple, arch):
    x86_user_target(clang_env / "no-targets" / "gcc-x86")          # the targets folder has only an x86_64 profile
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    folder, how = find_target()
    assert folder == builtin_target("builtin:" + arch) and how.startswith("built-in (ORION_CLANG_TARGET")
    monkeypatch.setenv("ORION_CLANG_TARGET", "x86_64-linux-gnu")
    assert find_target()[0].name == "gcc-x86"                      # the same architecture: the user's profile


@pytest.mark.parametrize("profile, triple", [("builtin:x86_64", "arm-linux-musleabi"),
                                             ("builtin:arm", "aarch64-linux-gnu"),
                                             ("builtin:aarch64", "x86_64-linux-gnu")])
def test_a_profile_of_another_architecture_is_rejected(clang_env, monkeypatch, profile, triple):
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    with pytest.raises(targets.TargetMismatch, match="is a profile for .* but ORION_CLANG_TARGET="):
        find_target(profile)
    monkeypatch.setenv("ORION_C_TARGET", profile)
    with pytest.raises(targets.TargetMismatch):
        find_target()
    mine = x86_user_target(clang_env / "mine")
    if not triple.startswith("x86_64"):
        with pytest.raises(targets.TargetMismatch):
            find_target(str(mine))


def test_profile_alone_sets_the_clang_target(clang_env, monkeypatch):
    assert targets.clang_target() == "x86_64-linux-musl"            # (nothing set: builtin:x86_64)
    for profile, triple in (("builtin:arm", "arm-linux-musleabi"), ("builtin:aarch64", "aarch64-linux-musl"),
                            ("builtin:x86_64", "x86_64-linux-musl")):
        monkeypatch.setenv("ORION_C_TARGET", profile)
        assert targets.clang_target() == triple
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-gnueabihf")
    assert targets.clang_target() == "arm-linux-gnueabihf"         # the explicit triple wins (same architecture)


_ABI = ("enum { WU = _Generic(L'a', unsigned: 1, default: 0), CU = (char)-1 > 0, LF = __atomic_always_lock_free(8, 0),"
        " SZ = sizeof(long), LD = sizeof(long double) };\n")


@pytest.mark.parametrize("setting, expected", [
    ({"ORION_CLANG_TARGET": "arm-linux-musleabi"}, {"WU": 1, "CU": 1, "LF": 0, "SZ": 4, "LD": 8}),
    ({"ORION_C_TARGET": "builtin:arm"}, {"WU": 1, "CU": 1, "LF": 0, "SZ": 4, "LD": 8}),
    ({"ORION_CLANG_TARGET": "aarch64-linux-gnu"}, {"WU": 1, "CU": 1, "LF": 1, "SZ": 8, "LD": 16}),
    ({"ORION_C_TARGET": "builtin:aarch64"}, {"WU": 1, "CU": 1, "LF": 1, "SZ": 8, "LD": 16}),
    ({"ORION_C_TARGET": "builtin:x86_64"}, {"WU": 0, "CU": 0, "LF": 1, "SZ": 8, "LD": 16}),
])
def test_one_setting_gives_the_whole_abi(c_graph, clang_env, monkeypatch, setting, expected):
    x86_user_target(clang_env / "no-targets" / "gcc-x86")
    for name, value in setting.items():
        monkeypatch.setenv(name, value)
    assert enum_values(c_graph(_ABI, preprocess=True)) == expected


def test_mismatch_is_an_error_of_the_cli_the_api_and_build_project(clang_env, monkeypatch, tmp_path):
    from orionparser.graph.project import build_project
    from orionparser.languages.c.source_map import analyze_c_unit
    source = tmp_path / "p" / "a.c"
    source.parent.mkdir()
    source.write_text("int a(void) { return 1; }\n", encoding="utf-8")
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "none"), ORION_CACHE_DIR=str(tmp_path / "cache"),
                          ORION_CLANG_TARGET="arm-linux-musleabi",
                          PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))   # (this checkout's code)
    result = run(["analyze", source, "--target", "builtin:x86_64", "--no-cache"], env)
    assert result.returncode == 1 and "is a profile for x86_64" in result.stderr and "builtin:arm" in result.stderr
    assert run(["analyze", source, "--no-cache"], env).returncode == 0          # the clang target alone: fine
    result = run(["analyze", source, "--no-cache"], dict(env, ORION_C_TARGET="builtin:aarch64"))
    assert result.returncode == 1 and "is a profile for aarch64" in result.stderr
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-musleabi")
    monkeypatch.setenv("ORION_C_TARGET", "builtin:x86_64")
    with pytest.raises(targets.TargetMismatch):
        analyze_c_unit(source, root=source.parent)
    with pytest.raises(targets.TargetMismatch):
        build_project(source.parent, use_cache=False)
