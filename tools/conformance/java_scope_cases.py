"""Reader of tests/conformance/java_scope_cases/*.txt: ``//# name [FILE]`` starts a case, the rest up to the next one is
its Java source (FILE: the file name when it matters, e.g. package-info.java).

Of tests/conformance/java_world_cases/*.txt: behind the source follow the worlds, each begins with ``//@@``; ``//@ FILE`` starts
another file of the package there."""
from pathlib import Path
import re

FOLDER = Path(__file__).resolve().parents[2] / "tests/conformance/java_scope_cases"
_HEAD = re.compile(r"^//# ([\w-]+)(?: (\S+))?\n", re.M)


def read_cases(folder=FOLDER):
    """{name: (file name, source)}"""
    cases = {}
    for path in sorted(folder.glob("*.txt")):
        parts = _HEAD.split(path.read_bytes().decode("utf-8"))
        if parts[0].strip():
            raise ValueError(f"{path}: text before the first case")
        for name, file, source in zip(parts[1::3], parts[2::3], parts[3::3]):
            if name in cases:
                raise ValueError(f"{path}: {name} is there twice")
            cases[name] = file or "Case.java", source
    return cases


def read_worlds(folder=FOLDER.with_name("java_world_cases")):
    """{name: (source, [{file name: text}])}"""
    cases = {}
    for name, (_, text) in read_cases(folder).items():
        source, *worlds = re.split(r"^//@@\n", text, flags=re.M)
        files = [re.split(r"^//@ (\S+)\n", world, flags=re.M)[1:] for world in worlds]
        cases[name] = source, [dict(zip(world[::2], world[1::2])) for world in files]
    return cases
