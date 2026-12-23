"""Compare a GNU target profile made on this machine with the record of the reference one.

    python tools/cloud/check_target_profile.py REFERENCE_DIR TARGET_DIR [--adopt-missing-names]

``REFERENCE_DIR`` holds ``profile.json`` and ``sysroot.sha256.gz`` of the profile the baseline numbers were measured
with (branch ``audit9-material``, folder ``target-profile/``); ``TARGET_DIR`` is the profile ``orion-parser target
make`` wrote here (``~/.cache/orion-parser/targets/gnu-11.4-glibc-2.35``).

Exit status 0 when it is the same configuration:
  * ``compiler`` / ``libc`` / ``predefined`` / ``std_predefined`` / ``assertions`` / ``system_dirs`` / ``quote_dirs`` /
    ``specials`` / ``types`` / ``type_layout`` / ``has_c_attribute`` are equal;
  * ``has_attribute`` / ``has_builtin`` / ``has_cpp_attribute``: every name both have has the same value, and this
    profile has no name the reference lacks.  Names only the reference has come from headers of packages that were
    installed only there (the names asked in a header are queried when the profile is made); they must all be 0,
    which is also what a name outside the table means.  ``--adopt-missing-names`` writes them into this profile,
    so that the tables are equal;
  * every header here has the SHA-256 of the reference's header of that path (the reference may have more headers:
    other development packages), and none is missing here from the folders only GCC and the kernel headers fill
    (``usr/lib/gcc`` without ``objc/``, ``usr/include/linux``, ``usr/include/asm-generic``).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

EQUAL = ("format", "name", "compiler", "libc", "std", "language", "predefined", "std_predefined", "assertions",
         "pre_include", "macros_after_pre_include", "system_dirs", "quote_dirs", "specials", "types", "type_layout",
         "has_c_attribute")
TABLES = ("has_attribute", "has_builtin", "has_cpp_attribute")
OWNED = ("/usr/include/linux/", "/usr/include/asm-generic/", "/usr/lib/gcc/")


def linux_path(name):
    return re.sub(r"^sysroot(?:-case/\d+)?/", "/", name.replace("\\", "/"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("reference", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--adopt-missing-names", action="store_true")
    args = parser.parse_args()
    reference = json.loads((args.reference / "profile.json").read_text(encoding="utf-8"))
    profile_path = args.target / "profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    bad = 0
    for key in EQUAL:
        same = reference.get(key) == profile.get(key)
        bad += not same
        print(f"{'same     ' if same else 'DIFFERENT'} {key}")
    adopted = 0
    for key in TABLES:
        ref, new = reference[key], profile[key]
        changed = sorted(n for n in ref.keys() & new.keys() if ref[n] != new[n])
        only_new = sorted(new.keys() - ref.keys())
        only_ref = sorted(ref.keys() - new.keys())
        nonzero = [n for n in only_ref if ref[n]]
        ok = not changed and not only_new and not nonzero
        bad += not ok
        print(f"{'same     ' if ok and not only_ref else 'same*    ' if ok else 'DIFFERENT'} {key}: {len(new)} names, "
              f"different values {len(changed)}, only here {len(only_new)}, only in the reference {len(only_ref)} "
              f"(non-zero {len(nonzero)}){': ' + ' '.join(only_ref) if only_ref else ''}")
        if args.adopt_missing_names and ok and only_ref:
            new.update({n: ref[n] for n in only_ref})
            profile[key] = dict(sorted(new.items()))
            adopted += len(only_ref)
    if adopted:
        profile_path.write_text(json.dumps(profile, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"adopted {adopted} names (all 0) from the reference into {profile_path}")
    with gzip.open(args.reference / "sysroot.sha256.gz", "rt", encoding="utf-8") as stream:
        ref_files = {}
        for line in stream:
            digest, name = line.rstrip("\n").split(" ", 1)
            ref_files[linux_path(name.lstrip("*"))] = digest
    new_files = {}
    for folder in ("sysroot", "sysroot-case"):
        for path in (args.target / folder).rglob("*"):
            if path.is_file():
                new_files[linux_path(path.relative_to(args.target).as_posix())] = \
                    hashlib.sha256(path.read_bytes()).hexdigest()
    differ = sorted(p for p in new_files.keys() & ref_files.keys() if new_files[p] != ref_files[p])
    only_new = sorted(new_files.keys() - ref_files.keys())
    missing = sorted(p for p in ref_files.keys() - new_files.keys()
                     if p.startswith(OWNED) and "/include/objc/" not in p)
    bad += bool(differ or only_new or missing)
    print(f"headers: here {len(new_files)}, reference {len(ref_files)}, same content "
          f"{len(new_files.keys() & ref_files.keys()) - len(differ)}, different content {len(differ)}, "
          f"only here {len(only_new)}, missing from GCC / kernel folders {len(missing)}")
    for label, names in (("different", differ), ("only here", only_new), ("missing", missing)):
        for name in names[:20]:
            print(f"   {label}: {name}")
    print("RESULT:", "same configuration" if not bad else f"{bad} differences")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
