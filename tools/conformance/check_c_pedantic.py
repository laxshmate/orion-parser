"""Acceptance and first-error place of Orion's two modes against the Clang setting each stands for (spec §12.1).

    PYTHONUTF8=1 python tools/conformance/check_c_pedantic.py [FILE …]     # default: tests/conformance/c_pedantic/*.c

GNU mode (``gnu_extensions=True``, the default of the analysis) is Clang ``--target=x86_64-linux-gnu -std=c17
-fgnu-keywords``; the strict mode (``gnu_extensions=False``) is Clang ``-std=c17 -pedantic-errors``.  For every file
and both modes: does Clang accept it, does Orion (``analyze_c_unit`` + ``build_c_graph``), and if both reject, is
the first error at the same (line, column) — Clang's column converted from UTF-8 bytes to characters (Orion's
unit, spec §12.3).  The cases are GNU extensions and their pedantic diagnostics, ``__extension__``, the reserved
alternate spellings, preprocessor extensions, labels at the end of a block, unnamed parameters, the bracket depth,
and error places (macros, UTF-8 identifiers, unterminated conditionals).

``KNOWN`` lists the differences that are explained (spec §12.8.1 / §12.1): each must still occur — a known
difference that went away is reported too, so that the list stays true.  Exit code 1 on any other difference.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

CASES = HERE.parents[1] / "tests" / "conformance" / "c_pedantic"
GNU = ["--target=x86_64-linux-gnu", "-std=c17", "-fgnu-keywords"]
PEDANTIC = ["--target=x86_64-linux-gnu", "-std=c17", "-pedantic-errors"]

# (file, mode) -> reason.  Mode "gnu" or "strict".
KNOWN = {
    ("ped_p39.c", "strict"): "type check: returning `const char[2]` (__func__) as `char *` (§12.8.1, no types)",
    ("ped_q06.c", "gnu"): "both reject; Clang says 'unknown type name' at the type, Orion stops at the declarator "
                          "(no type lookup; §12.8.1)",
    ("pp_u12.c", "gnu"): "the preprocessor follows GNU cpp 11 in GNU mode: #elifdef is not a directive there",
    ("a4_x07_include_tokens.c", "gnu"): "the preprocessor follows GNU cpp 11 in GNU mode: `#include LT NAME GT` "
                                        "names `<stddef.h>` there (Clang: ' stddef.h ')",
    ("a4_x32_has_builtin_self.c", "gnu"): "the preprocessor follows GNU cpp 11 in GNU mode: the operand of "
                                          "__has_builtin is macro-expanded there",
    ("a4_x33_has_c_attr_scoped.c", "gnu"): "the preprocessor follows GNU cpp 11 in GNU mode: `gnu::packed` is "
                                           "not one operand in C17 there",
    ("a4_x27_return_value_void.c", "gnu"): "-Wreturn-type: the GNU mode accepts what Clang's lenient tier "
                                           "accepts (spec §12.8)",
    ("a4_sem_21.c", "gnu"): "an undeclared identifier: the GNU mode keeps it as an Unresolved symbol (spec §12.17; "
                            "the strict mode rejects it as Clang does)",
    ("pp_r23_pp_hash_nondirective.c", "gnu"): "implicit declaration of a function: Clang 18 rejects it by "
                                              "default, Orion does not check declarations (§12.8.1)",
    ("err_m5.c", "gnu"): "both reject; Clang's 'expected ;' points at the end of the previous token",
    ("err_m5.c", "strict"): "both reject; Clang's 'expected ;' points at the end of the previous token",
    ("err_r17_utf8_err_col.c", "gnu"): "both reject; Clang's 'expected ;' points at the end of the previous token",
    ("err_r17_utf8_err_col.c", "strict"): "both reject; Clang's 'expected ;' points at the end of the previous token",
    ("err_up6.c", "strict"): "-Wstrict-prototypes (`int (int ())`): the strict mode keeps the C17 non-prototype "
                             "forms (spec §12.1), so the next pedantic error is reported",
}


def clang(path, flags):
    """(accepted, (line, column in characters) of the first error or None, message)."""
    import c_clang_oracle as oracle
    run = subprocess.run(["clang", *flags, "-fsyntax-only", "-fno-color-diagnostics", "-fno-caret-diagnostics",
                          "-I", str(Path(path).parent), str(path)], capture_output=True)
    for line in run.stderr.decode("utf-8", "replace").splitlines():
        m = re.match(r"(.*?):(\d+):(\d+): (?:fatal )?error: (.*)", line)
        if m:
            return False, (int(m[2]), oracle.char_column(m[1], int(m[2]), int(m[3]))), m[4]
    return run.returncode == 0, None, ""


def orion(path, gnu):
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    path = Path(path)
    try:
        unit = analyze_c_unit(path, include_dirs=[path.parent], root=path.parent, gnu_extensions=gnu)
        build_c_graph(unit, root=path.parent)
        return True, None, ""
    except Exception as error:      # noqa: BLE001 - a crash is a difference like any other
        text = str(error).splitlines()[0] if str(error) else repr(error)
        m = re.search(r":(\d+):(\d+): (.*)", text)
        if m:
            return False, (int(m[1]), int(m[2])), m[3]
        return False, None, f"{type(error).__name__}: {text}"


def check(files):
    unexpected, known_seen = [], set()
    for path in files:
        for mode, flags, gnu in (("gnu", GNU, True), ("strict", PEDANTIC, False)):
            theirs, ours = clang(path, flags), orion(path, gnu)
            if theirs[:2] == ours[:2]:
                continue
            key = (path.name, mode)
            line = (f"{path.name} {mode}: clang {'accepts' if theirs[0] else theirs[1]} {theirs[2][:80]} | "
                    f"orion {'accepts' if ours[0] else ours[1]} {ours[2][:80]}")
            if key in KNOWN:
                known_seen.add(key)
                print(f"  known  {line}  [{KNOWN[key]}]")
            else:
                unexpected.append(line)
                print(f"  DIFF   {line}")
    names = {p.name for p in files}
    gone = [key for key in KNOWN if key[0] in names and key not in known_seen]
    for key in gone:
        print(f"  GONE   {key}: a known difference no longer occurs (update KNOWN)")
    print(f"files: {len(files)}  runs: {2 * len(files)}  unexpected differences: {len(unexpected)}  "
          f"known: {len(known_seen)}  known but gone: {len(gone)}")
    return 1 if unexpected or gone else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)
    files = [p.resolve() for p in args.files] or sorted(CASES.glob("*.c"))
    return check(files)


if __name__ == "__main__":
    sys.exit(main())
