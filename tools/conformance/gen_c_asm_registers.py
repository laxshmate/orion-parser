"""Write src/orionparser/graph/c_asm_registers.py: the asm clobber register names clang 18 accepts per target.

    python tools/conformance/gen_c_asm_registers.py [--check]

Every candidate name is tried as a clobber (`__asm__("" ::: "name")`) with clang for each target Orion supports
(x86_64-linux-gnu, arm-linux-musleabi, aarch64-linux-gnu): all names of 1 to 3 letters, 1 to 3 letters followed by
a number below 40, 1 or 2 letters with such a number and one more letter, `st(N)` and the special names of the
targets.  The numbers a clobber may be (a GCCRegNames index) are tried up to 600.  ``--check``: compare with the
module instead of writing it (exit 1 on a difference).
"""
import itertools
import re
import string
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULE = HERE.parents[1] / "src" / "orionparser" / "graph" / "c_asm_registers.py"
TARGETS = {"x86_64": "x86_64-linux-gnu", "arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}
L = string.ascii_lowercase
EXTRA = ["fpscr", "fpexc", "apsr", "cpsr", "spsr", "fpcr", "fpsr", "nzcv", "ffr", "vg", "wsp", "wzr", "xzr", "zt0",
         "za", "rfp", "fpsid", "mvfr0", "mvfr1", "flags", "frame", "argp", "dirflag", "fpsw"] + \
    ["st(%d)" % i for i in range(40)]


def candidates():
    for n in (1, 2, 3):
        for p in itertools.product(L, repeat=n):
            word = "".join(p)
            yield word
            for i in range(40):
                yield f"{word}{i}"
    for p in [a + b for a in [""] + list(L) for b in L]:
        for i in range(40):
            for s in L:
                yield f"{p}{i}{s}"
    yield from EXTRA


def accepted(triple, names):
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "clobbers.c"
        path.write_text("void f(void) {\n" + "".join(f'  __asm__("" ::: "{c}");\n' for c in names) + "}\n",
                        newline="\n")
        run = subprocess.run(["clang", f"--target={triple}", "-std=c17", "-fsyntax-only", "-ferror-limit=0", "-w",
                              "-fno-caret-diagnostics", str(path)], capture_output=True, text=True)
    bad = {int(m[1]) for m in re.finditer(r"\.c:(\d+):\d+: error: unknown register name", run.stderr)}
    return [c for i, c in enumerate(names) if (i + 2) not in bad]


def sweep(triple):
    names, chunk = set(), []
    for name in candidates():
        chunk.append(name)
        if len(chunk) == 40000:
            names |= set(accepted(triple, chunk))
            chunk = []
    names |= set(accepted(triple, chunk))
    numbers = [int(x) for x in accepted(triple, [str(i) for i in range(600)])]
    return sorted(names - {"memory", "cc", "unwind"}), max(numbers) + 1


def render(tables):
    out = ['"""Clang 18\'s asm clobber register names per target (written by tools/conformance/gen_c_asm_registers.py',
           'from clang itself; do not edit).  NAMES: what a clobber may be (after one `%` or `#`) besides "memory",',
           '"cc" and "unwind"; COUNT: the number of the target\'s GCCRegNames (a clobber may be a number below it)."""',
           "", "NAMES = {"]
    for key, (names, _) in tables.items():
        out.append(f"    {key!r}: frozenset({{")
        line = "       "
        for name in names:
            piece = " " + repr(name) + ","
            if len(line) + len(piece) > 118:
                out.append(line)
                line = "       "
            line += piece
        out.append(line)
        out.append("    }),")
    out.append("}")
    out.append("COUNT = {" + ", ".join(f"{k!r}: {count}" for k, (_, count) in tables.items()) + "}")
    return "\n".join(out) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tables = {key: sweep(triple) for key, triple in TARGETS.items()}
    for key, (names, count) in tables.items():
        print(f"{key}: {len(names)} names, {count} numbered registers")
    text = render(tables)
    if "--check" in argv:
        same = MODULE.read_text(encoding="utf-8") == text
        print("module up to date" if same else "module differs")
        return 0 if same else 1
    MODULE.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {MODULE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
