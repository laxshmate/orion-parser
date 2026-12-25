"""Reader of tests/conformance/java_scope_cases/*.txt: ``//# name [FILE]`` starts a case, the rest up to the next one is
its Java source (FILE: the file name when it matters, e.g. package-info.java)."""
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
