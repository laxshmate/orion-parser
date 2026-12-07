"""Rebuild the Python PLY tables and fail on LALR conflicts (the Python line check_tables.py lacks).

    python tools/conformance/check_py_tables.py

Same output format as ``check_tables.py``: "<label>: N PLY productions, M states", then every
warning PLY reports (conflicts, unused tokens / rules).  Exit code 1 on any conflict.
"""
from __future__ import annotations

import io
from pathlib import Path
import sys

from ply import yacc

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from orionparser.languages.python import adapter, grammar  # noqa: E402
from orionparser.languages.python.parser import _Module  # noqa: E402


def main():
    module = {name: getattr(grammar, name) for name in dir(grammar) if name.startswith("p_")}
    module["tokens"] = adapter.TOKENS
    output = io.StringIO()
    parser = yacc.yacc(module=_Module(module), start="file_input", debug=True, write_tables=False,
                       tabmodule="_orion_python_tables", debuglog=yacc.NullLogger(),
                       errorlog=yacc.PlyLogger(output))
    messages = [line for line in output.getvalue().splitlines() if line != "Generating LALR tables"]
    print(f"Python 3.13: {len(parser.productions) - 1} PLY productions, {len(parser.action)} states")
    failed = False
    for line in messages:
        print(line)
        if "conflict" in line or line.startswith("ERROR"):
            failed = True
    if not messages:
        print("no conflicts, no warnings")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
