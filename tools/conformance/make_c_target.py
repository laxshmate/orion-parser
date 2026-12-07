"""Extract the C target profile of the corpus from WSL GNU cpp (a wrapper of orionparser.languages.c.cpp.make_target).

    PYTHONUTF8=1 python tools/conformance/make_c_target.py [--out DIR] [--reuse-sysroot]

Default ``--out``: ``C:/tmp/orion-c-corpus/target/gnu-11.4-glibc-2.35`` (the profile the conformance checks use).
The ``__has_*`` names are also collected from the corpus sources and the Tri-View / beginners samples, as
before.  ``orion-parser target make`` does the same into the user's targets folder.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from orionparser.languages.c.cpp.make_target import make_target  # noqa: E402

CORPUS = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
DEFAULT_OUT = CORPUS / "target" / "gnu-11.4-glibc-2.35"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--reuse-sysroot", action="store_true", help="keep an existing sysroot/ (no copy)")
    ap.add_argument("--corpus", type=Path, default=CORPUS)
    args = ap.parse_args(argv)
    make_target(args.out, reuse_sysroot=args.reuse_sysroot,
                scan=[args.corpus / "src", "C:/workspace/beginners-C-program-examples",
                      "C:/workspace/vscode-triview/samples"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
