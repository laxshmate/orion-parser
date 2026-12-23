"""Generate ``src/orionparser/languages/c/cpp/clang_predefined.py``: what Clang 18.1.8 predefines for the strict
analysis (``pedantic="clang"``, spec §12.1.3 / §12.19): for each target triple, the object-like macros of
``clang --target=<triple> -dM -E -std=<spelling>`` (the c17 list and, per standard, the difference from it) and the
values of Clang's built-in function-like macros (``__has_attribute``, ``__has_c_attribute``, ``__has_builtin``,
``__has_feature``, ``__has_declspec_attribute``, ``__has_constexpr_builtin``, ``__has_warning``, ``__is_target_*``) for
every name that gives a non-zero value, and the names ``__is_identifier`` answers 0 for (the keywords).  (With
-pedantic-errors ``__has_extension`` is ``__has_feature``.)

    PYTHONUTF8=1 python tools/conformance/gen_c_clang_predefined.py [--check] [--sources DIR]

The candidate names (``candidate_sets``) are the identifiers of Clang's own definitions (SOURCES: Builtins*.def,
Attr.td, TokenKinds.def, Features.def, the diagnostics …, fetched once from the tag llvmorg-18.1.8 and checked against
SOURCES_SHA256; ``--sources``: a checkout or the folder to keep them in), the names of the module as it is, the
identifier-like strings of the clang executable, and the names of the target profiles and of Orion's builtin tables.
The strings of the executable alone are not enough: a linker that merges the tails of strings (the Windows build) leaves
no `acosf` of its own beside `__builtin_acosf`.  Each candidate is asked of clang itself (``-E`` of a probe file), so the
tables are Clang's answers, not a reading of its sources.
``--check`` regenerates in memory and compares with the module (exit 1 on a difference).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import itertools
import json
from pathlib import Path
import re
import string
import subprocess
import sys
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "src" / "orionparser" / "languages" / "c" / "cpp" / "clang_predefined.py"
CLANG = "clang"
TRIPLES = ("x86_64-linux-gnu", "x86_64-linux-musl", "arm-linux-musleabi", "arm-linux-gnueabihf", "aarch64-linux-musl")
# Orion's canonical standard names (cpp/std.py) -> the spelling given to clang
SPELLINGS = {"c89": "c89", "c94": "iso9899:199409", "c99": "c99", "c11": "c11", "c17": "c17", "c2x": "c2x",
             "gnu89": "gnu89", "gnu99": "gnu99", "gnu11": "gnu11", "gnu17": "gnu17", "gnu2x": "gnu2x"}

# Clang's definitions the candidate names are read from: llvm-project at the tag, SHA-256 of the files one after another
SOURCES_URL = "https://raw.githubusercontent.com/llvm/llvm-project/llvmorg-18.1.8/"
SOURCES = tuple("clang/include/clang/Basic/" + name for name in """
    Attr.td Builtins.def BuiltinsAArch64.def BuiltinsAArch64NeonSVEBridge.def
    BuiltinsAArch64NeonSVEBridge_cg.def BuiltinsAMDGPU.def BuiltinsARM.def BuiltinsBPF.def
    BuiltinsHexagon.def BuiltinsHexagonDep.def BuiltinsHexagonMapCustomDep.def BuiltinsLoongArch.def
    BuiltinsLoongArchBase.def BuiltinsLoongArchLASX.def BuiltinsLoongArchLSX.def BuiltinsMips.def
    BuiltinsNEON.def BuiltinsNVPTX.def BuiltinsPPC.def BuiltinsRISCV.def BuiltinsSME.def BuiltinsSVE.def
    BuiltinsSystemZ.def BuiltinsVE.def BuiltinsVEVL.gen.def BuiltinsWebAssembly.def BuiltinsX86.def
    BuiltinsX86_64.def BuiltinsXCore.def Diagnostic.td DiagnosticASTKinds.td DiagnosticCategories.td
    DiagnosticCommentKinds.td DiagnosticCommonKinds.td DiagnosticCrossTUKinds.td DiagnosticDriverKinds.td
    DiagnosticFrontendKinds.td DiagnosticGroups.td DiagnosticLexKinds.td DiagnosticParseKinds.td
    DiagnosticRefactoringKinds.td DiagnosticSemaKinds.td DiagnosticSerializationKinds.td Features.def
    TokenKinds.def TransformTypeTraits.def
""".split()) + ("clang/lib/Lex/PPMacroExpansion.cpp",)
SOURCES_SHA256 = "bb4c733b2d72c7e23ceff3eaed80e742da409699fc3d5bfac976056585d816e8"


def source_text(folder):
    """The text of SOURCES, from ``folder`` (a file that is not there is fetched into it), checked."""
    data = []
    for name in SOURCES:
        path = Path(folder) / name
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(SOURCES_URL + name, timeout=120) as answer:
                path.write_bytes(answer.read())
        data.append(path.read_bytes())
    data = b"".join(data)
    digest = hashlib.sha256(data).hexdigest()
    if digest != SOURCES_SHA256:
        raise SystemExit(f"{folder}: SHA-256 of Clang's sources {digest}, expected {SOURCES_SHA256}")
    return data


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


def shipped_names():
    """(names, warning names) of the module as it is: a name once found stays a candidate."""
    from orionparser.languages.c.cpp.clang_predefined import TABLES
    names, warnings = set(), set()
    for table in TABLES.values():
        for kind, values in table["has"].items():
            if kind == "warning":
                warnings.update(w[2:] for w in values)
            elif kind == "target":
                names.update(values["arch"])
            else:
                names.update(name.rpartition("::")[2] for name in values)
    return names, warnings


def candidate_sets(folder):
    """({origin: names}, {origin: warning names}): the candidates, by where they come from."""
    # (a warning name may have capitals and `#`: -WCL4, -W#warnings; sources: every string literal that may be one, among
    # them every DiagGroup<"...">, so that no property of a name decides)
    identifier, option = rb"[A-Za-z_][A-Za-z0-9_]*", rb"[A-Za-z0-9#+_=.-]{1,80}"
    source, binary = source_text(folder), clang_exe().read_bytes()
    shipped, shipped_warnings = shipped_names()
    tables = set()
    for profile in ROOT.glob("src/orionparser/languages/c/builtin_targets/*/profile.json"):
        d = json.loads(profile.read_text(encoding="utf-8"))
        for key in ("has_attribute", "has_builtin", "has_c_attribute"):
            tables.update(d.get(key, {}))
    from orionparser.languages.c import clang_builtins as cb   # noqa: E402
    for value in vars(cb).values():
        if isinstance(value, frozenset):
            tables.update(value)
    names = {"sources": {w.decode() for w in re.findall(identifier, source)}, "module": shipped,
             "executable": {w.decode() for w in re.findall(rb"[A-Za-z_][A-Za-z0-9_]{1,80}", binary)}, "tables": tables}
    warnings = {"sources": {w.decode() for w in re.findall(rb'"([!#-~]{1,80})"', source) if b"\\" not in w},
                "module": shipped_warnings,
                "executable": {w.decode() for w in re.findall(option, binary) if b"-" in w or w.isalpha()}}
    return names, warnings


def probe(triple, lines, zeros=False):
    """-E of the probe lines (`@k <expression>`): {k: value} of the non-zero ones (``zeros``: of the zero ones)."""
    with tempfile.TemporaryDirectory() as work:
        src = Path(work) / "probe.c"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run = subprocess.run([CLANG, f"--target={triple}", "-std=c17", "-pedantic-errors", "-E", "-P", "-Wno-everything", "-ferror-limit=0", "-fno-caret-diagnostics", str(src)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out = {}
    answered = run.stdout.decode("utf-8", "replace").splitlines()
    if len(answered) < len(lines):              # (a name that is no string or identifier: the rest would be lost)
        raise SystemExit(f"{triple} {lines[0]} ...: {len(answered)} answers to {len(lines)} questions")
    for line in answered:
        m = re.match(r"\s*@(\d+)\s+(\d+)L?\s*$", line)
        if m and (m[2] == "0") == zeros:
            out[int(m[1])] = int(m[2])
    return out


BUILTIN_MACROS = ("__FILE__", "__LINE__", "__DATE__", "__TIME__", "__TIMESTAMP__", "__COUNTER__", "__INCLUDE_LEVEL__",
                  "__BASE_FILE__", "__FILE_NAME__", "__FLT_EVAL_METHOD__", "_Pragma", "__building_module", "__MODULE__", "defined",
                  "__VA_ARGS__", "__VA_OPT__")
# the kinds whose operand Clang does not macro-expand: the names of built-in macros can be asked of them too
UNEXPANDED = ("builtin", "feature", "constexpr_builtin")


# every ARM version of up to two characters after `v` and its digit, after `arm` and `aarch64` (of three, asked once of
# clang for all 506,530: only `v5tej` is a version LLVM knows, and has_tables adds the versions of the names); up to one
# character, and the `eb` spellings, after every other name an ARM version may follow
_LETTERS = string.ascii_lowercase + string.digits + "_"
_VERSIONS = [["".join(v) for v in itertools.product("v", string.digits, *[_LETTERS] * k)] for k in range(3)]
ARM_NAMES = [p + v for p in ("arm", "aarch64") for v in itertools.chain(_LETTERS, *_VERSIONS)] + [
    p + v for p in ("armeb", "thumb", "thumbeb", "aarch64_be", "aarch64_32", "arm64", "arm64_32", "arm64e", "arm64ec")
    for v in ("", *_LETTERS, *_VERSIONS[0], *_VERSIONS[1])] + [
    p + v for p in ("arm", "thumb", "aarch64", "aarch64_32", "arm64", "arm64_32", "arm64e")
    for w in ("", "v", "v4", "v7", "v8", "v4x", "xx") for v in ("eb" + w, w + "eb", w + "ebx")]


def has_tables(triple, names, warnings):
    """(A name that is a macro is expanded in the operand by Clang too: those are not asked.)"""
    tables = {}
    defined = set(macros(triple, "c17"))
    ok = [n for n in names if not n.startswith("__has_") and n not in BUILTIN_MACROS and n not in defined
          and not n.startswith(("__is_target_", "__is_identifier"))]
    macro_names = sorted(set(names) - set(ok))
    for kind, fmt in (("attribute", "__has_attribute({})"), ("builtin", "__has_builtin({})"),
                      ("feature", "__has_feature({})"), ("constexpr_builtin", "__has_constexpr_builtin({})"),
                      ("declspec_attribute", "__has_declspec_attribute({})"),
                      ("c_attribute", "__has_c_attribute({})")):
        keys = ok + macro_names if kind in UNEXPANDED else list(ok)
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
    keys = sorted(ok + macro_names)
    values = probe(triple, [f"@{k} __is_identifier({n})" for k, n in enumerate(keys)], zeros=True)
    tables["keyword"] = {keys[k]: 1 for k in sorted(values)}
    values = probe(triple, [f'@{k} __has_warning("-W{w}")' for k, w in enumerate(warnings)])
    tables["warning"] = {"-W" + warnings[k]: v for k, v in sorted(values.items())}
    # __is_target_<kind>(name): Clang parses the lower-cased name as that part of a triple (llvm::Triple).  Kept: the
    # architecture names without a version that answer 1 (lower-cased) and the ARM versions that answer 0; the rules
    # (clang_predefined_rules.is_target) are checked here against every candidate
    from orionparser.languages.c.cpp.clang_predefined_rules import arm_version, is_target    # noqa: E402
    written = {found[1] for n in ok if (found := arm_version(n.lower()))}       # (`armv5tej`: asked of aarch64 too)
    arches = sorted(set(ok) | (set(ARM_NAMES) | {p + v for p in ("arm", "aarch64") for v in written}) - defined)
    values = probe(triple, [f"@{k} __is_target_arch({n})" for k, n in enumerate(arches)])
    target = tables["target"] = {"arch": sorted({arches[k].lower() for k in values
                                                 if arm_version(arches[k].lower()) is None})}
    target["other_versions"] = sorted({found[1] for k, n in enumerate(arches) if k not in values
                                       and (found := arm_version(n.lower())) and found[0] in target["arch"]})
    for kind in ("arch", "vendor", "os", "environment"):
        asked = arches if kind == "arch" else ok
        if kind != "arch":
            values = probe(triple, [f"@{k} __is_target_{kind}({n})" for k, n in enumerate(asked)])
        wrong = [n for k, n in enumerate(asked) if is_target(triple, target, kind, n) != (k in values)]
        if wrong:
            raise SystemExit(f"{triple} __is_target_{kind}: the rule differs from clang for {wrong[:20]}")
    return tables


def generate(folder):
    by_origin, warnings_by_origin = candidate_sets(folder)
    names = sorted(n for n in set().union(*by_origin.values()) if re.fullmatch(r"[A-Za-z_]\w*", n))
    warnings = sorted(set().union(*warnings_by_origin.values()))
    print("candidates: " + ", ".join(f"{k} {len(v)}" for k, v in by_origin.items()) + f"; together {len(names)}")
    print("warning names: " + ", ".join(f"{k} {len(v)}" for k, v in warnings_by_origin.items())
          + f"; together {len(warnings)}", flush=True)

    def table(triple):
        base = macros(triple, SPELLINGS["c17"])
        delta = {}
        for name, spelling in SPELLINGS.items():
            other = macros(triple, spelling)
            removed = sorted(set(base) - set(other))
            changed = {k: v for k, v in sorted(other.items()) if base.get(k) != v}
            if removed or changed:
                delta[name] = {"removed": removed, "set": changed}
        return {"predefined": sorted(base.items()), "std": delta, "has": has_tables(triple, names, warnings)}

    with ThreadPoolExecutor(len(TRIPLES)) as pool:
        data = dict(zip(TRIPLES, pool.map(table, TRIPLES)))
    version = subprocess.run([CLANG, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    text = [
        '"""What Clang predefines for the strict analysis (``pedantic="clang"``, spec §12.19): per target triple the',
        "object-like macros of ``clang -dM -E`` (``predefined`` = -std=c17, ``std`` = per standard the names removed and",
        "set), and ``has`` = the non-zero answers of Clang's built-in function-like macros (``__has_attribute`` …,",
        "``target`` = what clang_predefined_rules.is_target reads).  Generated by tools/conformance/gen_c_clang_predefined.py",
        f'from {version}; do not edit."""',
        "",
        "VERSION = " + repr(version),
        "TABLES = " + json.dumps(data, indent=None, sort_keys=True, ensure_ascii=True),
        "",
    ]
    return "\n".join(text)


def main():
    sys.path.insert(0, str(ROOT / "src"))
    folder = Path(sys.argv[sys.argv.index("--sources") + 1]) if "--sources" in sys.argv else \
        Path(tempfile.gettempdir()) / "clang-definitions-llvmorg-18.1.8"
    text = generate(folder)
    if "--check" in sys.argv:
        same = OUT.read_text(encoding="utf-8") == text
        print("clang_predefined.py: " + ("up to date" if same else "DIFFERS"))
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
