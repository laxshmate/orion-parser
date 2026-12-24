"""The earlier analysis (``orionparser.analysis``) of a parsed tree: ``analyze --engine legacy`` of Python."""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

from . import Unit, pipeline_for


def analyze_legacy(f: Path, args, want_ct: bool, want_df: bool, want_sym: bool) -> Unit | None:
    result = pipeline_for(f, args).analyze_file(f)
    if not result.ast:
        print(f"[FAIL] {f}: parse failed", file=sys.stderr)
        return None

    output: dict[str, Any] = {"file": str(f)}
    unit = Unit(output)

    if want_ct:
        from orionparser.analysis.call_tree import extract_call_tree
        ct = extract_call_tree(result.ast)
        output["call_tree"] = {"functions": ct["functions"], "calls": ct["calls"]}
        unit.functions, unit.calls = ct["functions"], ct["calls"]

    if want_df:
        from orionparser.analysis.data_flow import extract_data_flow
        df = extract_data_flow(result.ast)
        output["data_flow"] = {"variables": df["variables"], "flows": df["flows"]}
        unit.variables, unit.flows = df["variables"], df["flows"]

    if want_sym:
        from orionparser.analysis.symbols import extract_symbols
        output["symbols"] = extract_symbols(result.ast).to_dict()

    return unit
