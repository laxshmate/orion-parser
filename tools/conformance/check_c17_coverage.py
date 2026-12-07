"""Run the lexical, phrase and directive witnesses and audit their union against Annex A."""
import csv
import sys

from check_c17 import ROOT
from check_c17_examples import main as check_ast
from check_c17_lexical import main as check_tokens
from check_c17_preprocessing import main as check_directives


def main():
    # Consoles such as cp932 cannot encode the en dash in the summary line.
    sys.stdout.reconfigure(errors="backslashreplace")
    seen = check_ast() | check_tokens() | check_directives()
    with (ROOT / "docs/conformance/c17.tsv").open(encoding="utf-8") as stream:
        inventory = {(r["rule"], r["alternative"]) for r in csv.DictReader(stream, delimiter="\t")}
    if seen != inventory:
        raise ValueError(f"missing or unindexed grammar alternatives: {sorted(seen ^ inventory)}")
    print(f"{len(seen)}/{len(inventory)} Annex A.1–A.3 alternatives exercised")


if __name__ == "__main__":
    main()
