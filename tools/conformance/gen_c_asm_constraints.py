"""Write src/orionparser/graph/c_asm_constraints.py: the target's inline asm constraints as clang 18 takes them.

    python tools/conformance/gen_c_asm_constraints.py [--check]

Every string of one to three printable characters that no generic constraint begins (and `@cc` with one to three
letters) is tried with clang as an input (`"x"(v)`, `"x"(1)`) and as an output (`"=x,r"(v)`, `"=x"(v)`, `"+x,r"(v)`) for each target Orion
supports; the immediate operands a constraint takes are searched around the powers of two.  ``--check``: compare
with the module instead of writing it (exit 1 on a difference).
"""
import itertools
import pprint
import re
import string
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULE = HERE.parents[1] / "src" / "orionparser" / "graph" / "c_asm_constraints.py"
TARGETS = {"x86_64": "x86_64-linux-gnu", "arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}
GENERIC = set("=+&*?!#,%[]<>EFgimnorVXp") | set(string.digits)
LETTERS = [c for c in string.ascii_letters + "@^~$_" if c not in GENERIC]


def errors(triple, statements):
    """{index: message} of the statements clang rejects."""
    found = {}
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "c.c"
        path.write_text("void f(long v) {\n" + "".join(f"  {s}\n" for s in statements) + "}\n", newline="\n")
        run = subprocess.run(["clang", f"--target={triple}", "-std=c17", "-fsyntax-only", "-ferror-limit=0", "-w",
                              "-fno-caret-diagnostics", str(path)], capture_output=True, text=True)
    for m in re.finditer(r"\.c:(\d+):\d+: error: (.*)", run.stderr):
        found.setdefault(int(m[1]) - 2, m[2])
    return found


def rest(name):
    """Another alternative, that an immediate is taken beside (`@cc…` is the whole constraint)."""
    return "" if name.startswith("@") else ",r"


def usable(triple, names):
    """The names clang knows as an input or an output constraint."""
    names = list(names)
    ins = errors(triple, [f'__asm__("" : : "{c}"(v));' for c in names])
    outs = errors(triple, [f'__asm__("" : "={c}{rest(c)}"(v));' for c in names])
    both = errors(triple, [f'__asm__("" : "+{c}{rest(c)}"(v));' for c in names])
    # (an output: True, False, or "+" for one that is only read and written, x86's `f`)
    known = {c: ("invalid input" not in ins.get(i, ""), "invalid output" not in outs.get(i, "") or
                 ("invalid output" not in both.get(i, "") and "+")) for i, c in enumerate(names)}
    return {c: found for c, found in known.items() if any(found)}


def values():
    out = {0}
    for k in range(0, 34):
        out |= {s * (1 << k) + d for s in (1, -1) for d in (-1, 0, 1)}
    return sorted(out | {255 * 4, 508, 1020, 65280, 4095, 4096})


def sweep(triple):
    known = usable(triple, LETTERS)
    prefixes = [c for c in LETTERS if c not in known]
    two = usable(triple, [a + b for a in prefixes for b in string.ascii_letters + string.digits])
    known.update(two)
    three = [a + b + c for a in ("U", "Y", "@", "^", "W", "j") if a in prefixes
             for b in string.ascii_letters for c in string.ascii_letters if a + b not in known]
    known.update(usable(triple, three))
    flags = ["@cc" + "".join(p) for n in (1, 2, 3) for p in itertools.product(string.ascii_lowercase, repeat=n)]
    # (`@ccna`: one name, not `@ccn` and `a`: the longest is looked for first)
    found = usable(triple, flags)
    known.update({c: v for c, v in found.items()})
    names = sorted(known)
    one = errors(triple, [f'__asm__("" : : "{c}"(1));' for c in names])
    alone = errors(triple, [f'__asm__("" : "{'+' if known[c][1] == '+' else '='}{c}"(v));' for c in names])
    table = {}
    for i, c in enumerate(names):
        kind = "memory" if "invalid lvalue" in one.get(i, "") else \
            "register" if known[c][1] and "invalid output" not in alone.get(i, "") else "other"
        taken = None
        if kind == "other":
            tried = values()
            bad = errors(triple, [f'__asm__("" : : "{c}"({v}LL));' for v in tried])
            taken = [v for k, v in enumerate(tried) if "out of range" not in bad.get(k, "")]
            if len(taken) == len(tried):
                taken = None
            else:
                low, high = min(taken), max(taken)
                taken = (low, high) if taken == [v for v in tried if low <= v <= high] else tuple(taken)
        table[c] = (known[c][0], known[c][1], kind, taken)
    return table


def text():
    out = ['"""Clang 18\'s target constraints of inline asm (written by tools/conformance/gen_c_asm_constraints.py',
           'from clang itself; do not edit).  CONSTRAINTS: target -> {constraint: (an input, an output, kind, values)};',
           'an output: True, False or "+" (only one that is read and written); kind "register", "memory" or "other" (an',
           'immediate: no output alone); values, the immediates taken: None (any), (low, high) or, with more than two',
           'members, the values themselves."""', "", "CONSTRAINTS = {"]
    for name, triple in TARGETS.items():
        body = pprint.pformat(sweep(triple), width=116, compact=True, sort_dicts=True)
        out.append(f"    {name!r}: " + body.replace("\n", "\n    ") + ",")
    return "\n".join(out + ["}", ""])


def main():
    made = text()
    if "--check" in sys.argv[1:]:
        same = MODULE.exists() and MODULE.read_text(encoding="utf-8") == made
        print("same" if same else "different")
        return 0 if same else 1
    MODULE.write_text(made, encoding="utf-8", newline="\n")
    print("wrote", MODULE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
