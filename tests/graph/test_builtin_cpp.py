"""The built-in preprocessor is the default: no cpp / clang / WSL needed (spec §3).

The CLI runs with PATH reduced to the folder of the Python interpreter, so that no external preprocessor
can be found.  A small target profile (two headers in a sysroot) is made inside the test; the real one
(the targets folder or ORION_C_TARGET) is used when it is there.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

from orionparser.languages.c.targets import find_target

SOURCE = textwrap.dedent("""\
    #include <stdio.h>
    #define GREETING "hello"
    static int twice(int v) { return v * 2; }
    int main(void) { printf("%s %d\\n", GREETING, twice(BUFSIZ)); return 0; }
    """)


def tiny_target(folder):
    """profile.json + sysroot/usr/include/{stdio.h, stddef.h}: enough for SOURCE."""
    include = folder / "sysroot" / "usr" / "include"
    include.mkdir(parents=True)
    (include / "stddef.h").write_text("typedef unsigned long size_t;\n", encoding="utf-8")
    (include / "stdio.h").write_text(textwrap.dedent("""\
        #ifndef _STDIO_H
        #define _STDIO_H
        #include <stddef.h>
        #define BUFSIZ 8192
        int printf(const char *format, ...);
        #endif
        """), encoding="utf-8")
    profile = {"format": 2, "name": "tiny", "predefined": [["__STDC__", "1"], ["__STDC_HOSTED__", "1"],
                                              ["__STDC_VERSION__", "201710L"], ["__x86_64__", "1"]],
               "system_dirs": [{"path": "/usr/include", "sysp": 2}], "sysroot": "sysroot"}
    (folder / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    return folder


def python_only_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("ORION_CPP", "ORION_C_TARGET")}
    env["PATH"] = str(Path(sys.executable).parent)
    env["PYTHONUTF8"] = "1"
    env.update(extra)
    return env


def run(args, env):
    return subprocess.run([sys.executable, "-m", "orionparser", *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def test_analyze_and_graph_with_python_only(tmp_path):
    target = tiny_target(tmp_path / "target")
    source = tmp_path / "hello.c"
    source.write_text(SOURCE, encoding="utf-8")
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "no-targets"), ORION_CACHE_DIR=str(tmp_path / "cache"))
    analyzed = run(["analyze", source, "--all", "--target", target], env)
    assert analyzed.returncode == 0, analyzed.stderr
    data = json.loads(analyzed.stdout)
    first = data[0] if isinstance(data, list) else data
    text = json.dumps(first)
    assert '"orion-cpp"' in text and "tiny" in text
    graph = run(["graph", source, "--kind", "calltree", "--symbol", "main", "--target", target], env)
    assert graph.returncode == 0, graph.stderr
    view = json.loads(graph.stdout)
    assert {"twice", "printf"} <= {n.get("label", n.get("name")) for n in view["nodes"]} | \
        {n.get("name") for n in view["nodes"]}
    # the same through ORION_C_TARGET
    env["ORION_C_TARGET"] = str(target)
    assert run(["graph", source, "--kind", "calltree", "--no-cache"], env).returncode == 0


def test_without_target_angled_include_says_how_to_make_one(tmp_path):
    source = tmp_path / "hello.c"
    source.write_text(SOURCE, encoding="utf-8")
    plain = tmp_path / "plain.c"
    plain.write_text("#define N 3\nint f(void) { return N; }\n", encoding="utf-8")
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "no-targets"), ORION_CACHE_DIR=str(tmp_path / "cache"))
    ok = run(["graph", plain, "--kind", "flowchart", "--symbol", "f"], env)          # no <...>: minimal profile
    assert ok.returncode == 0, ok.stderr
    failed = run(["graph", source, "--kind", "calltree", "--strict"], env)
    assert failed.returncode == 1
    assert "hello.c:1:" in failed.stderr and "stdio.h" in failed.stderr and "target make" in failed.stderr
    # the tolerant default goes on and says the same as a warning
    warned = run(["graph", source, "--kind", "calltree", "--no-cache"], env)
    assert warned.returncode == 0, warned.stderr
    assert "hello.c:1:" in warned.stderr and "stdio.h" in warned.stderr and "target make" in warned.stderr


def test_explicit_target_without_profile_is_an_error(tmp_path):
    source = tmp_path / "plain.c"
    source.write_text("int f(void) { return 0; }\n", encoding="utf-8")
    result = run(["graph", source, "--kind", "calltree", "--target", tmp_path / "nothing"], python_only_env())
    assert result.returncode == 1 and "profile.json" in result.stderr


@pytest.mark.skipif(find_target()[0] is None, reason="no real target profile set up")
def test_real_target_with_python_only(tmp_path):
    source = tmp_path / "hello.c"
    source.write_text(SOURCE + "#include <stdlib.h>\n#include <string.h>\n", encoding="utf-8")
    folder = find_target()[0]
    env = python_only_env(ORION_C_TARGET=str(folder), ORION_CACHE_DIR=str(tmp_path / "cache"))
    result = run(["graph", source, "--kind", "calltree", "--symbol", "main"], env)
    assert result.returncode == 0, result.stderr


def test_minimal_profile_is_announced(tmp_path):
    plain = tmp_path / "plain.c"
    plain.write_text("int f(void) { return 0; }" + chr(10), encoding="utf-8")
    env = python_only_env(ORION_TARGETS_DIR=str(tmp_path / "no-targets"), ORION_CACHE_DIR=str(tmp_path / "cache"))
    result = run(["analyze", plain, "--all"], env)
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("no target profile") == 1
    data = json.loads(result.stdout)
    info = (data[0] if isinstance(data, list) else data)["preprocessor"]
    assert info["target"] == "minimal" and "target make" in info["warning"]
