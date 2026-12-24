"""A bare architecture name as the Clang target (spec §12.22.20; audit9 Maker Zf).  `arm`, `aarch64` and `x86_64` used to
stand on the built-in profile although Clang predefines other macros for them; by the user's decision the exception is
gone: with no profile named they are TargetMismatch, like every other triple no built-in profile has the macros of."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.graph.project import build_project
from orionparser.languages.c import targets
from orionparser.languages.c.source_map import analyze_c_unit

ROOT = Path(__file__).resolve().parents[2]
BARE = ["arm", "aarch64", "x86_64"]


@pytest.fixture
def source(monkeypatch, tmp_path):
    """A one-file project, with nothing set up (no profile named, an empty targets folder)."""
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.delenv("ORION_CLANG_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "none"))
    path = tmp_path / "p" / "a.c"
    path.parent.mkdir()
    path.write_text("int a(void) { return 1; }\n", encoding="utf-8", newline="\n")
    return path


def cli(source, *options):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1")
    return subprocess.run([sys.executable, "-m", "orionparser", "analyze", str(source), "--no-cache", *options],
                          capture_output=True, text=True, encoding="utf-8", env=env)


def api(source):
    return [lambda: targets.find_target(), lambda: analyze_c_unit(source, root=source.parent),
            lambda: build_project(source.parent, use_cache=False)]


def assert_guides(message, triple):
    """The message says how to go on: the triples that have a built-in profile, or naming a profile."""
    assert f"ORION_CLANG_TARGET={triple}: no built-in profile has its macros" in message
    for name, folder in targets.list_builtin_targets():
        assert f"{name} is {targets.load_profile(folder).clang_target}" in message
    assert "orion-parser target make" in message and "--target / ORION_C_TARGET" in message
    assert "or set a triple of one of them" in message


@pytest.mark.parametrize("triple", BARE)
def test_a_bare_name_alone_is_a_mismatch(source, monkeypatch, triple):
    assert targets.builtin_name_for(triple) is None
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    for call in api(source):
        with pytest.raises(targets.TargetMismatch) as raised:
            call()
        assert_guides(str(raised.value), triple)
    run = cli(source)
    assert run.returncode == 1
    assert_guides(run.stderr, triple)


@pytest.mark.parametrize("triple", ["aarch64", "x86_64"])
def test_a_bare_name_with_a_named_profile_of_its_architecture(source, monkeypatch, triple):
    """The rule for a named profile is unchanged: outside 32-bit ARM only the architecture must agree."""
    monkeypatch.setenv("ORION_CLANG_TARGET", triple)
    run = cli(source, "--target", "builtin:" + triple)
    assert run.returncode == 0, run.stderr
    monkeypatch.setenv("ORION_C_TARGET", "builtin:" + triple)
    assert targets.find_target()[0].name == triple
    for call in api(source):
        call()


@pytest.mark.parametrize("profile", ["builtin:arm", "builtin:arm-hf"])
def test_bare_arm_with_a_named_builtin_arm_profile_is_a_mismatch(source, monkeypatch, profile):
    """The rule for a named profile is unchanged: a built-in ARM profile must be the one that stands for the triple,
    and none stands for bare `arm`."""
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm")
    run = cli(source, "--target", profile)
    assert run.returncode == 1
    assert f"--target={profile} is not it" in run.stderr
    monkeypatch.setenv("ORION_C_TARGET", profile)
    for call in api(source):
        with pytest.raises(targets.TargetMismatch, match=f"ORION_C_TARGET={profile} is not it") as raised:
            call()
        assert_guides(str(raised.value), "arm")
