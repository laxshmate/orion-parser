"""Make the built-in target ``builtin:arm-hf`` (hard-float ARM EABI) from ``builtin:arm`` (audit9 Maker V, spec 12.22.10).

    PYTHONUTF8=1 python tools/conformance/make_arm_hf_target.py [--clang clang] [--check]

``builtin:arm`` stands for ``arm-linux-musleabi`` (soft float, ARMv4T).  A triple of the hard-float ABI
(``arm-linux-gnueabihf``, ``arm-linux-musleabihf``) is another CPU (ARMv6KZ + VFP2) and another macro set
(``__ARM_PCS_VFP``, ``__ARM_ARCH 6``, the lock-free atomics, ``__bf16``).  The type ABI and the headers (musl's
``arm`` ones: a hard-float musl differs in no header) are the soft one's, so the profile is ``arm``'s with the
macros of ``clang --target=arm-linux-gnueabihf`` and its sysroot (``"sysroot": "../arm/sysroot"``).  ``--check``
re-makes the soft profile's macros the same way and compares them with the shipped ones (the method's test).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_builtin_targets as M  # noqa: E402

ARM = M.OUT / "arm"
HF = M.OUT / "arm-hf"
TRIPLE_HF = "arm-linux-gnueabihf"


def macros(clang, triple):
    M.TARGETS["arm"]["triple"] = triple
    base = M.macros_for(clang, "arm", "c17")
    return base, M.std_predefined(base, clang, "arm")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    profile = json.loads((ARM / "profile.json").read_text(encoding="utf-8"))
    if args.check:
        base, std = macros(args.clang, profile["clang_target"])
        same = base == profile["predefined"] and std == profile["std_predefined"]
        print("builtin:arm macros re-made from clang:", "identical" if same else "DIFFERENT")
        return 0 if same else 1
    base, std = macros(args.clang, TRIPLE_HF)
    profile["name"] = "builtin:arm-hf"
    profile["clang_target"] = TRIPLE_HF
    profile["compiler"] = profile["compiler"].replace(profile["compiler"].split("clang --target=")[1].split(" ")[0],
                                                      TRIPLE_HF)
    profile["predefined"] = base
    profile["predefined_note"] = profile["predefined_note"].replace("arm-linux-musleabi", TRIPLE_HF)
    profile["std_predefined"] = std
    profile["type_layout_note"] = profile["type_layout_note"].replace(
        "(soft-float ABI of musl's 'arm')", "(hard-float ABI: arm-linux-gnueabihf; the headers are builtin:arm's)")
    profile["sysroot"] = "../arm/sysroot"
    profile["sysroot_note"] = "the musl headers of builtin:arm (no header differs between the soft and the hard-float ABI)"
    HF.mkdir(exist_ok=True)
    (HF / "profile.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                     newline="\n")
    print("builtin:arm-hf: %d macros" % len(base))
    return 0


if __name__ == "__main__":
    sys.exit(main())
