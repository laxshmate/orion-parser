"""Generate ``src/orionparser/languages/c/builtin_triples.py``: which built-in target profile stands for which Clang
target triples (spec §3.1, §12.22.15).

    PYTHONUTF8=1 python tools/conformance/gen_c_builtin_triples.py [--check] [--measure TRIPLE …]

A built-in profile stands for a triple when Clang predefines for it the profile's macros: ``clang --target=<triple>
-std=<std> -dM -E -x c /dev/null`` is the output for the profile's ``clang_target``, for each of the standards the
profiles distinguish (c89 … gnu2x), but for the macros of ``CHANGEABLE``, and the sizes and alignments of the basic
types are the profile's (``type_layout``).  Every decision is Clang's output; nothing is decided from the name of a triple.  The triples are
asked by shape (clang_predefined_rules.triple_shape: architecture, OS, environment): every candidate architecture name
Clang accepts, with Linux × the environments of SCREEN; those a profile stands for in one of them, with Linux × every
environment LLVM knows and with every other OS × SCREEN.  A shape not asked is not in the table: no profile stands for
it (the safe side).  The run stops if

* the macros of a shipped profile.json are not those of its ``clang_target``;
* normalize_triple differs from ``clang -print-target-triple`` for a triple asked or for RANDOM random ones;
* the macros Orion's preprocessor starts with for a shape (the profile with the changes of the table; GNU and strict
  mode, every standard) are not Clang's (GNU mode: but for the Clang-only names, __GNUC__ … and __VERSION__, which the
  profiles set on purpose: make_builtin_targets.py);
* a version suffix or another spelling of a shape changes a macro of a shape of the table (the vendors that do are in the
  module, ``VENDORS``).

``CHANGEABLE``: the names in which a triple may differ from the profile.  The table has Clang's value for the triple
(None: not defined; the same with every standard), and the analysis makes the change (targets.target_profile): the names
are only a limit, the changes are Clang's output.  ``KEPT``: bare architecture names the existing tests use, kept
although their macros differ (the table has the names of the macros); see the spec.
``--check`` regenerates in memory and compares with the module (exit 1 on a difference); ``--measure`` prints, for the
triples given, the number of macros in which Orion's differ from Clang's (GNU and strict mode; the most of any standard)
and the closest profile.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import itertools
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(HERE)]
import make_builtin_targets as profiles  # noqa: E402
from orionparser.languages.c.cpp import clang_predefined_rules as rules  # noqa: E402
from orionparser.languages.c.cpp.make_target import STD_SPELLING  # noqa: E402
from orionparser.languages.c.cpp.preprocessor import Preprocessor, _Run  # noqa: E402
from orionparser.languages.c.targets import load_profile  # noqa: E402

OUT = ROOT / "src" / "orionparser" / "languages" / "c" / "builtin_triples.py"
CLANG = "clang"
# glibc's libm sets errno, musl's does not: the one macro in which `*-linux-gnu*` and `*-linux-musl*` differ
CHANGEABLE = frozenset({"__NO_MATH_ERRNO__"})
KEPT = {"arm": "arm", "aarch64": "aarch64", "x86_64": "x86_64"}
RANDOM = 2000
# the environments an architecture is first asked with, and those asked with the other systems
SCREEN = ("", "-gnu", "-musl", "-android", "-eabi", "-eabihf", "-gnueabi", "-gnueabihf", "-musleabi", "-musleabihf")
VENDORS = ("unknown", "none", "pc", "redhat", "alpine", "openwrt", "w64", "foo") + tuple(sorted(rules._VENDORS))


def architectures():
    """Candidate architecture names: the ARM ones LLVM 18 knows (ARMTargetParser: names and synonyms) and the 64-bit
    ones.  (Clang takes any other `armv<digit>...` too, as a generic ARMv4T: no profile stands for a name LLVM does not
    know.)"""
    arm = ["", "v4", "v4t", "v5", "v5t", "v5e", "v5te", "v5tej", "v6", "v6j", "v6hl", "v6k", "v6kz", "v6z", "v6zk",
           "v6t2", "v6m", "v6sm", "v7", "v7a", "v7hl", "v7l", "v7ve", "v7r", "v7m", "v7em", "v7s", "v7k", "v8", "v8a",
           "v8l", "v8r", "v8m.base", "v8m.main", "v8.1m.main", "v9", "v9a", "xscale", "iwmmxt", "iwmmxt2"]
    arm += [f"v8.{n}a" for n in range(1, 10)] + [f"v9.{n}a" for n in range(1, 6)]
    return [p + a for p in ("arm", "armeb", "thumb", "thumbeb") for a in arm] + [
        "aarch64", "aarch64_be", "aarch64_32", "arm64", "arm64e", "arm64ec", "arm64_32", "x86_64", "x86_64h", "amd64",
        "x64", "i386", "i486", "i586", "i686"]


def step(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", file=sys.stderr, flush=True)


def macros(triple, spelling="c17"):
    """{name: body} of ``clang -dM -E``; None if Clang rejects the triple."""
    run = subprocess.run([CLANG, f"--target={triple}", f"-std={spelling}", "-dM", "-E", "-x", "c", os.devnull],
                         capture_output=True, text=True)
    if run.returncode:
        return None
    out = {}
    for line in run.stdout.splitlines():
        _, name, *body = line.split(" ", 2)
        out[name] = body[0] if body else ""
    return out


def effective(profile, std, strict):
    """{name: body without spaces} of the predefined macros Orion's preprocessor starts with for the profile."""
    run = _Run(Preprocessor(profile=profile, std=STD_SPELLING[std], pedantic="clang" if strict else False), {})
    run.define_builtins()
    return {name: "".join(t.text for t in m.body_tokens) for name, m in run.macros.items() if not m.builtin}


def effective_difference(profile, std, strict, table):
    """The names in which those differ from Clang's ``table`` (GNU mode: of the names the profiles keep)."""
    ours = effective(profile, std, strict)
    theirs = {k.split("(")[0]: "".join(v.split()) for k, v in table.items()}
    if not strict:
        own = {name for name, _ in profiles.GNUC} | {"__VERSION__"}
        ours = {k: v for k, v in ours.items() if k not in own}
        theirs = {k: v for k, v in theirs.items() if profiles.keep(k)}
    return sorted(k for k in ours.keys() | theirs.keys()
                  if k not in ours or k not in theirs or "".join(ours[k].split()) != theirs[k])


def difference(one, other):
    return frozenset(k for k in one.keys() | other.keys() if one.get(k) != other.get(k))


def spelled(triple):
    """What Clang's driver makes of the triple (``-print-target-triple``)."""
    return subprocess.run([CLANG, f"--target={triple}", "-print-target-triple"], capture_output=True,
                          text=True).stdout.strip()


def layout_agrees(triple, layout):
    names = {"pointer": "void *", "enum": "enum e"}
    lines = ["enum e { A };"]
    for name, (size, align) in layout.items():
        if name in ("void", "function", "_Float128", "__int128"):
            continue
        spelling = {"wchar_t": "__WCHAR_TYPE__"}.get(name, names.get(name, name))
        lines.append(f'_Static_assert(sizeof({spelling}) == {size} && _Alignof({spelling}) == {align}, "{name}");')
    return subprocess.run([CLANG, f"--target={triple}", "-std=c17", "-fsyntax-only", "-x", "c", "-"],
                          input="\n".join(lines) + "\n", capture_output=True, text=True).returncode == 0


def references():
    """{profile: ({standard: macros of its clang_target}, type_layout)}, after checking the shipped profile."""
    out = {}
    for path in sorted(profiles.OUT.glob("*/profile.json")):
        shipped = json.loads(path.read_text(encoding="utf-8"))
        name, triple = path.parent.name, shipped["clang_target"]
        info = profiles.TARGETS.setdefault(name, {})
        base = profiles.macros_for(CLANG, name, "c17") if info.get("triple") == triple else None
        if base is None:                                    # (arm-hf: make_arm_hf_target.py; its __VERSION__ is arm's)
            info["triple"] = triple
            base = profiles.macros_for(CLANG, name, "c17")
            base[-1] = profiles.version_macro("arm")
        if dict(map(tuple, base)) != dict(map(tuple, shipped["predefined"])):
            raise SystemExit(f"{path}: the macros are not those of clang --target={triple}")
        out[name] = ({std: macros(triple, spelling) for std, spelling in STD_SPELLING.items()}, shipped["type_layout"])
    return out


def closest(table, refs):
    return min((len(difference(table, by_std["c17"])), name) for name, (by_std, _) in refs.items())


def random_triples():
    pick = random.Random(18)
    names = (["arm", "thumb", "armv7", "armv6kz", "aarch64", "arm64", "x86_64", "amd64", "aarch64_be", "armeb"],
             ["pc", "apple", "suse", "none", "unknown", "redhat", "foo", ""],
             ["linux", "linux5.10", "freebsd", "none", "ios", "netbsd", "haiku", ""],
             ["gnu", "gnueabi", "gnueabihf", "musl", "musleabihf", "android21", "androideabi", "eabi", "elf", "macho",
              "", "bar", "gnux32"])
    for _ in range(RANDOM):
        parts = [pick.choice(names[0])] + [pick.choice(n) for n in (*names[1:], names[3]) if pick.random() < 0.75]
        if pick.random() < 0.25:
            pick.shuffle(parts)
        yield "-".join(parts)


def generate():
    pool = ThreadPoolExecutor(os.cpu_count() or 1)
    refs = references()
    c17 = {name: by_std["c17"] for name, (by_std, _) in refs.items()}

    def match(triple):
        """(profile, macros that differ) of a triple a profile may stand for, else None: -std=c17 only."""
        table = macros(triple)
        if table is None:
            return None
        best = min(((difference(table, base), name) for name, base in c17.items()), key=lambda d: (len(d[0]), d[1]))
        return (best[1], best[0]) if best[0] <= CHANGEABLE else None

    accepted = [a for a, table in zip(architectures(), pool.map(macros, (f"{a}-unknown-linux" for a in architectures())))
                if table is not None]
    step(f"{len(accepted)} architecture names accepted")
    environments = ("",) + rules._ENVIRONMENTS
    screen = [(a, f"{a}-unknown-linux{e}") for a in accepted for e in SCREEN]
    matching = sorted({a for (a, _), m in zip(screen, pool.map(match, (t for _, t in screen))) if m})
    systems = tuple(s for s in rules._SYSTEMS if s != "linux") + ("none", "unknown", "mingw32", "cygwin")
    asked = [f"{a}-unknown-linux" + (e and "-" + e) for a in matching for e in environments]
    found = {t: m for t, m in zip(asked, pool.map(match, asked)) if m}
    step(f"{len(matching)} of them match with Linux: {' '.join(matching)}")
    others = [f"{a}-unknown-{s}{e}" for a in matching for s in systems for e in SCREEN]
    found.update((t, m) for t, m in zip(others, pool.map(match, others)) if m)

    step(f"{len(asked) + len(others)} shapes asked, {len(found)} match with -std=c17")

    def confirm(item):
        """((name, Clang's body for the triple or None), ...) of the differing macros; None if one is not changeable,
        the standards do not agree or the layout is another."""
        triple, (name, _) = item
        by_std, layout = refs[name]
        theirs = {std: macros(triple, STD_SPELLING[std]) for std in by_std}
        found = {tuple((n, theirs[std].get(n)) for n in sorted(difference(theirs[std], base)))
                 for std, base in by_std.items()}
        changes = found.pop()
        if found or not {n for n, _ in changes} <= CHANGEABLE or not layout_agrees(triple, layout):
            return None
        profile = load_profile(profiles.OUT / name).with_changes(changes)
        for std, table in theirs.items():
            for strict in (False, True):
                wrong = effective_difference(profile, std, strict, table)
                if wrong:
                    raise SystemExit(f"{triple} {std} strict={strict}: Orion's macros are not clang's: {wrong[:9]}")
        return changes

    shapes = {}
    items = sorted(found.items())
    for (triple, (name, _)), differ in zip(items, pool.map(confirm, items)):
        if differ is None:
            print(f"left out (another standard or the type layout differs): {triple}")
            continue
        entry = (name, differ)
        if shapes.setdefault(rules.triple_shape(triple), entry) != entry:
            raise SystemExit(f"{triple}: its shape has two answers")

    # another spelling of a shape has the same macros: the vendors, versions, object formats, component orders
    def answer(triple):
        table = macros(triple)
        differ = None
        shape = rules.triple_shape(triple)
        entry = shapes.get(shape) if (rules.normalize_triple(triple) + [""])[1] not in vendors.get(shape, ()) else None
        if entry is not None:
            differ = None if table is None else tuple((n, table.get(n))
                                                      for n in sorted(difference(table, c17[entry[0]])))
        best = None if table is None else next((n for n, b in c17.items() if difference(table, b) <= CHANGEABLE), None)
        return entry, differ, best

    vendors = {}            # shape -> the vendors with which Clang's macros are not the shape's

    def verify(triples, exceptions=False):
        """Every spelling is answered as Clang's macros say (a clang-matching one that is not in the table too)."""
        for triple, (entry, differ, best) in zip(triples, pool.map(answer, triples)):
            if entry != (None if best is None else (best, differ)):
                vendor = rules.normalize_triple(triple)[1]
                if exceptions and best is None and vendor in rules._VENDORS:
                    vendors.setdefault(rules.triple_shape(triple), []).append(vendor)
                    continue
                raise SystemExit(f"{triple}: the shape {rules.triple_shape(triple)!r} gives {entry}, clang {best} "
                                 f"{differ}")

    spellings = set()
    for shape in shapes:
        arch, system, environment = shape.split(" ")[:3]
        tail = "" if environment == "-" else "-" + environment
        spellings.update(f"{arch}-{v}-{system}{tail}" for v in VENDORS)
        spellings.update((f"{arch}-{system}{tail}", f"{arch}-{system}5.10{tail}", f"{system}-{arch}{tail}"))
        spellings.update(f"{arch}-unknown-{system}{tail or '-foo'}{x}" for x in ("5", "1.2.5", "-elf", "-coff", "-macho",
                                                                              "-foo", "x"))
    spellings = sorted(spellings)
    step(f"{len(shapes)} shapes in the table; {len(spellings)} other spellings to check")
    verify(spellings, exceptions=True)
    verify(spellings)
    extra = sorted(set(random_triples()))
    step("the spellings agree; the normalized triples")
    everything = asked + others + spellings + extra
    for triple, theirs in zip(everything, pool.map(spelled, everything)):
        ours = "-".join(rules.normalize_triple(triple))
        if theirs and ours != theirs and "mingw" not in triple and "cygwin" not in triple and "win32" not in triple \
                and "windows" not in triple:
            raise SystemExit(f"{triple}: normalized {ours}, clang {theirs}")
    verify(extra)
    kept = {triple: (name, tuple(sorted(difference(macros(triple), c17[name])))) for triple, name in KEPT.items()}
    print(f"architectures {len(accepted)} (matching {len(matching)}), shapes asked {len(asked) + len(others)}, in the "
          f"table {len(shapes)}; other spellings {len(spellings)}, random triples {len(extra)}")
    return render(shapes, vendors, kept)


def render(shapes, vendors, kept):
    version = subprocess.run([CLANG, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    rows = {}
    for shape, (name, differ) in shapes.items():
        arch, rest = shape.split(" ", 1)
        rows.setdefault((name, differ, rest), []).append(arch)
    grouped = {}
    for (name, differ, rest), arches in rows.items():
        grouped.setdefault((name, differ, tuple(sorted(arches))), []).append(rest)
    lines = [
        '"""Which built-in target profile stands for which Clang target triples (spec §3.1, §12.22.15): the shapes of the',
        "triples (clang_predefined_rules.triple_shape) whose macros (``clang --target=<triple> -std=<each standard> -dM -E``)",
        "and type layout are the profile's, once the changes of the row are made (targets.target_profile).  A row: the",
        "profile, the changes ((macro, Clang's body for the triple or None = not defined); the same with every standard),",
        "the architectures, the `OS environment` pairs (``-``: none).  ``VENDORS``: the vendors with which a shape",
        "of the table has other macros (or Clang rejects the triple).  ``KEPT``: triples answered by a profile",
        "whose macros are not theirs (the names that differ), until that is decided.  Generated by",
        f'tools/conformance/gen_c_builtin_triples.py from {version}; do not edit."""',
        "",
        f"VERSION = {version!r}",
        "ROWS = (",
    ]
    for (name, differ, arches), rests in sorted(grouped.items()):
        lines.append(f"    ({name!r}, {differ!r},")
        for values, end in ((arches, ","), (tuple(sorted(rests)), "),")):
            text = "     ("
            for value in values:
                if len(text) + len(repr(value)) > 112:
                    lines.append(text.rstrip())
                    text = "      "
                text += repr(value) + ", "
            lines.append(text.rstrip(" ") + ")" + end)
    lines += [")", "VENDORS = {"]
    lines += [f"    {shape!r}: {tuple(sorted(names))!r}," for shape, names in sorted(vendors.items())]
    lines += ["}", "KEPT = {"]
    for triple, (name, differ) in sorted(kept.items()):
        lines.append(f"    {triple!r}: ({name!r}, (")
        text = "        "
        for value in differ:
            if len(text) + len(repr(value)) > 112:
                lines.append(text.rstrip())
                text = "        "
            text += repr(value) + ", "
        lines += [text.rstrip() + ")),"]
    lines += ["}", "SHAPES = {f\"{arch} {rest}\": (name, changes) for name, changes, arches, rests in ROWS",
              "          for arch in arches for rest in rests}", ""]
    return "\n".join(lines)


def measure(triples):
    from orionparser.languages.c.targets import triple_entry
    refs = references()
    wrong = 0
    for triple in triples:
        tables = {std: macros(triple, spelling) for std, spelling in STD_SPELLING.items()}
        chosen, changes = triple_entry(triple)
        if tables["c17"] is None:
            print(f"{triple:36} clang rejects it  orion: {chosen or 'mismatch'}")
            wrong += chosen is not None
            continue
        count, near = closest(tables["c17"], refs)
        gnu = strict = "-"
        if chosen:
            profile = load_profile(profiles.OUT / chosen).with_changes(changes)
            gnu, strict = (max(len(effective_difference(profile, std, mode, table)) for std, table in tables.items())
                           for mode in (False, True))
            wrong += bool(gnu or strict)
        made = " ".join("-U" + n if body is None else f"-D{n}={body}" for n, body in changes)
        print(f"{triple:36} orion: {chosen or 'mismatch':8} differing: gnu {gnu:>2} strict {strict:>2}   closest: "
              f"{near:8} {count:3}  {made}".rstrip())
    print(f"triples: {len(triples)}  answered with other macros than clang's: {wrong}")
    return 1 if wrong else 0


def main():
    if "--measure" in sys.argv:
        return measure(sys.argv[sys.argv.index("--measure") + 1:])
    text = generate()
    if "--check" in sys.argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("builtin_triples.py: " + ("up to date" if same else "DIFFERS"))
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
