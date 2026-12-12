"""Generate ``src/orionparser/languages/c/cpp/clang_predefined.py``: what Clang 18.1.8 predefines for the strict
analysis (``pedantic="clang"``, spec §12.1.3 / §12.19): for each target triple, the object-like macros of
``clang --target=<triple> -dM -E -std=<spelling>`` (the c17 list and, per standard, the difference from it) and the
values of Clang's built-in function-like macros (``__has_attribute``, ``__has_c_attribute``, ``__has_builtin``,
``__has_feature``, ``__has_declspec_attribute``, ``__has_constexpr_builtin``, ``__has_warning``, ``__is_target_*``) for
every name that gives a non-zero value, and the names ``__is_identifier`` answers 0 for (the keywords).  (With
-pedantic-errors ``__has_extension`` is ``__has_feature``.)

    PYTHONUTF8=1 python tools/conformance/gen_c_clang_predefined.py [--check]

The candidate names are the identifier-like strings of the clang executable (the tables Clang answers from are
compiled into it; a name that is not among them answers 0) plus the GNU target profiles' names; each candidate is
asked of clang itself (``-E`` of a probe file), so the tables are Clang's answers, not a reading of its sources.
``--check`` regenerates in memory and compares with the module (exit 1 on a difference).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "src" / "orionparser" / "languages" / "c" / "cpp" / "clang_predefined.py"
CLANG = "clang"
TRIPLES = ("x86_64-linux-gnu", "x86_64-linux-musl", "arm-linux-musleabi", "arm-linux-gnueabihf", "aarch64-linux-musl")
# Orion's canonical standard names (cpp/std.py) -> the spelling given to clang
SPELLINGS = {"c89": "c89", "c94": "iso9899:199409", "c99": "c99", "c11": "c11", "c17": "c17", "c2x": "c2x",
             "gnu89": "gnu89", "gnu99": "gnu99", "gnu11": "gnu11", "gnu17": "gnu17", "gnu2x": "gnu2x"}


def clang_exe():
    out = subprocess.run([CLANG, "-print-prog-name=clang"], capture_output=True, text=True).stdout.strip()
    path = Path(out)
    if not path.is_file():
        for d in __import__("os").environ.get("PATH", "").split(__import__("os").pathsep):
            for name in ("clang.exe", "clang"):
                if (Path(d) / name).is_file():
                    return Path(d) / name
    return path


def macros(triple, spelling):
    run = subprocess.run([CLANG, f"--target={triple}", f"-std={spelling}", "-dM", "-E", "-x", "c", "-"],
                         input=b"", capture_output=True, check=True)
    out = {}
    for line in run.stdout.decode().splitlines():
        m = re.match(r"#define (\w+) ?(.*)$", line)
        out[m[1]] = m[2]
    return out


def candidates():
    data = clang_exe().read_bytes()
    words = set(re.findall(rb"[A-Za-z_][A-Za-z0-9_]{1,80}", data))
    names = {w.decode() for w in words}
    for profile in ROOT.glob("src/orionparser/languages/c/builtin_targets/*/profile.json"):
        d = json.loads(profile.read_text(encoding="utf-8"))
        for key in ("has_attribute", "has_builtin", "has_c_attribute"):
            names.update(d.get(key, {}))
    from orionparser.languages.c import clang_builtins as cb   # noqa: E402
    for value in vars(cb).values():
        if isinstance(value, frozenset):
            names.update(value)
    return sorted(n for n in names if not n[0].isdigit())


def warning_candidates():
    data = clang_exe().read_bytes()
    words = set(re.findall(rb"[a-z0-9][a-z0-9+_=.-]{1,80}", data))
    return sorted(w.decode() for w in words if b"-" in w or w.isalpha())


def probe(triple, lines, zeros=False):
    """-E of the probe lines (`@k <expression>`): {k: value} of the non-zero ones (``zeros``: of the zero ones)."""
    with tempfile.TemporaryDirectory() as work:
        src = Path(work) / "probe.c"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run = subprocess.run([CLANG, f"--target={triple}", "-std=c17", "-pedantic-errors", "-E", "-P", "-Wno-everything", "-ferror-limit=0", str(src)],
                             capture_output=True)
    out = {}
    for line in run.stdout.decode("utf-8", "replace").splitlines():
        m = re.match(r"\s*@(\d+)\s+(\d+)L?\s*$", line)
        if m and (m[2] == "0") == zeros:
            out[int(m[1])] = int(m[2])
    return out


BUILTIN_MACROS = ("__FILE__", "__LINE__", "__DATE__", "__TIME__", "__TIMESTAMP__", "__COUNTER__", "__INCLUDE_LEVEL__",
                  "__BASE_FILE__", "__FILE_NAME__", "__FLT_EVAL_METHOD__", "_Pragma", "__building_module", "__MODULE__", "defined",
                  "__VA_ARGS__", "__VA_OPT__")


def has_tables(triple, names, warnings):
    """(A name that is a macro is expanded in the operand by Clang too: those are not asked.)"""
    tables = {}
    defined = set(macros(triple, "c17"))
    ok = [n for n in names if not n.startswith(("__has", "__is_")) and n not in BUILTIN_MACROS and n not in defined]
    for kind, fmt in (("attribute", "__has_attribute({})"), ("builtin", "__has_builtin({})"),
                      ("feature", "__has_feature({})"), ("constexpr_builtin", "__has_constexpr_builtin({})"),
                      ("declspec_attribute", "__has_declspec_attribute({})"),
                      ("c_attribute", "__has_c_attribute({})")):
        keys = list(ok)
        if kind == "c_attribute":
            keys += [f"{scope}::{n}" for scope in ("gnu", "clang", "__gnu__", "_Clang") for n in ok]
        if kind == "attribute":
            keys += [f"{scope}::{n}" for scope in ("gnu", "clang") for n in ok]
        values = probe(triple, [f"@{k} " + fmt.format(name) for k, name in enumerate(keys)])
        found = {keys[k]: v for k, v in values.items()}
        # the `__name__` spellings of the names found (not all of them are strings of the executable)
        more = sorted({(k.rpartition("::")[0] + "::" if "::" in k else "") + "__" + k.rpartition("::")[2] + "__"
                       for k in found} - set(keys))
        values = probe(triple, [f"@{k} " + fmt.format(name) for k, name in enumerate(more)])
        found.update({more[k]: v for k, v in values.items()})
        tables[kind] = dict(sorted(found.items()))
    values = probe(triple, [f"@{k} __is_identifier({n})" for k, n in enumerate(ok)], zeros=True)
    tables["keyword"] = {ok[k]: 1 for k in sorted(values)}
    values = probe(triple, [f'@{k} __has_warning("-W{w}")' for k, w in enumerate(warnings)])
    tables["warning"] = {"-W" + warnings[k]: v for k, v in sorted(values.items())}
    # __is_target_<kind>(name): Clang parses the lower-cased name as that part of a triple (llvm::Triple: the
    # architecture and the vendor by their exact names, the OS and the environment by the first known name it
    # starts with).  Kept: the architecture / vendor names that answer 1 (lower-cased), and the OS / environment
    # rule, checked here against every candidate
    from orionparser.languages.c.cpp.clang_predefined_rules import is_target    # noqa: E402
    target = {}
    for kind in ("arch", "vendor"):
        values = probe(triple, [f"@{k} __is_target_{kind}({n})" for k, n in enumerate(ok)])
        target[kind] = sorted({ok[k].lower() for k in values})
    tables["target"] = target
    for kind in ("os", "environment"):
        values = probe(triple, [f"@{k} __is_target_{kind}({n})" for k, n in enumerate(ok)])
        wrong = [n for k, n in enumerate(ok) if is_target(triple, target, kind, n) != (k in values)]
        if wrong:
            raise SystemExit(f"{triple} __is_target_{kind}: the rule differs from clang for {wrong[:20]}")
    return tables


def generate():
    names = candidates()
    warnings = warning_candidates()
    data = {}
    for triple in TRIPLES:
        base = macros(triple, SPELLINGS["c17"])
        delta = {}
        for name, spelling in SPELLINGS.items():
            other = macros(triple, spelling)
            removed = sorted(set(base) - set(other))
            changed = {k: v for k, v in sorted(other.items()) if base.get(k) != v}
            if removed or changed:
                delta[name] = {"removed": removed, "set": changed}
        data[triple] = {"predefined": sorted(base.items()), "std": delta, "has": has_tables(triple, names, warnings)}
    version = subprocess.run([CLANG, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    text = [
        '"""What Clang predefines for the strict analysis (``pedantic="clang"``, spec §12.19): per target triple the',
        "object-like macros of ``clang -dM -E`` (``predefined`` = -std=c17, ``std`` = per standard the names removed and",
        "set), and ``has`` = the non-zero answers of Clang's built-in function-like macros (``__has_attribute`` …,",
        "``target`` = the names ``__is_target_<kind>`` accepts).  Generated by tools/conformance/gen_c_clang_predefined.py",
        f'from {version}; do not edit."""',
        "",
        "VERSION = " + repr(version),
        "TABLES = " + json.dumps(data, indent=None, sort_keys=True, ensure_ascii=True),
        "",
    ]
    return "\n".join(text)


def main():
    sys.path.insert(0, str(ROOT / "src"))
    text = generate()
    if "--check" in sys.argv:
        same = OUT.read_text(encoding="utf-8") == text
        print("clang_predefined.py: " + ("up to date" if same else "DIFFERS"))
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
