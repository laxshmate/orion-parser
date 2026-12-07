"""Check ``src_text`` / ``src_text_exact`` against the original sources (spec §12.3).

    python tools/conformance/check_c_source_text.py [--corpus NAME …] [--no-cases]

For every node with a ``src_text`` (system headers excluded) of zlib, the Tri-View samples and the
regression cases (tests/conformance/c_cases), counted per corpus:

  unbalanced      ``text`` (the expansion) has balanced ( [ { but ``src_text`` does not
  exact-mismatch  ``src_text_exact`` is true but ``src_text`` is not the original source starting at
                  line:col (comments blanked, directive lines and lines of branches not taken skipped,
                  whitespace collapsed), or it ends in
                  the middle of a token
  exact-not-text  ``src_text_exact`` is true and no macro name occurs in it, but it differs from ``text``
  not-in-source   an inexact ``src_text`` that is not found on the node's original lines (directive lines
                  and lines of branches not taken left out)

Exit code 1 if any count is not zero.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"
SPACE = re.compile(r"\s+")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]


def normalize(text):
    return SPACE.sub(" ", text).strip()


def balanced(text):
    text = LITERAL.sub('""', text)
    return all(text.count(a) == text.count(b) for a, b in ("()", "[]", "{}"))


class Sources:
    """Original files with comments blanked (as the builder reads them)."""

    def __init__(self):
        self.cache = {}

    def lines(self, path):
        if path not in self.cache:
            from orionparser.languages.c.source_map import _NEWLINE, _strip_comments
            try:
                text = Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.cache[path] = None
            else:
                self.cache[path] = _NEWLINE.split(_strip_comments(text)[0])
        return self.cache[path]


def check_graph(g, sources, stats, samples, tag, macro_names=()):
    paths = {d["file"]: d.get("path") for _, d in g.nodes(data=True) if d["kind"] == "File"}
    macros = {d["name"] for _, d in g.nodes(data=True) if d["kind"] == "Macro"} | set(macro_names)
    skipped = {d["file"]: {n for r in d.get("inactive_regions") or () for n in range(r["start_line"], r["end_line"] + 1)}
               for _, d in g.nodes(data=True) if d["kind"] == "File"}
    for node, d in g.nodes(data=True):
        if d["kind"] in ("Macro", "File", "Entry", "Exit") or d.get("src_text") is None or d["in_system_header"]:
            continue
        code = sources.lines(paths.get(d["file"]) or "")
        if code is None:
            continue
        stats["nodes"] += 1
        src = d["src_text"]
        cut = src.endswith("…")
        core = src[:-1] if cut else src
        line, col, end_line = d["line"], d["col"], d.get("end_line") or d["line"]
        if d["src_text_exact"] and d.get("provenance") == "recorded":
            # recorded: an exact text starts where the first token is spelled (a token written in a macro
            # argument is seen at the invocation, but spelled in the argument)
            line, col = d["spelling_line"], d["spelling_col"]
        if d["src_text_exact"]:
            stats["exact"] += 1
            skip = skipped.get(d["file"], ())
            stream = normalize(" ".join([code[line - 1][col - 1:]] + [
                text for n, text in enumerate(code[line:line + 400], line + 1)
                if not text.lstrip().startswith("#") and n not in skip]))
            if not stream.startswith(core) or (not cut and len(stream) > len(core)
                                               and re.match(r"\w\w", core[-1:] + stream[len(core):len(core) + 1])):
                stats["exact-mismatch"] += 1
                samples.append((tag, "exact-mismatch", node, line, col, src[:70], stream[:70]))
            elif not cut and not d["text"].endswith("…") and normalize(d["text"]) != core \
                    and not (set(re.findall(r"[A-Za-z_]\w*", core)) & macros):
                stats["exact-not-text"] += 1
                samples.append((tag, "exact-not-text", node, src[:70], d["text"][:70]))
        else:
            skip = skipped.get(d["file"], ())
            window = normalize(" ".join(text for n, text in enumerate(code[max(0, line - 1):end_line + 1], max(1, line))
                                        if not text.lstrip().startswith("#") and n not in skip))
            if core not in window:
                stats["not-in-source"] += 1
                samples.append((tag, "not-in-source", node, line, src[:70], window[:90]))
        if not cut and not d["text"].endswith("…") and balanced(d["text"]) and not balanced(src):
            stats["unbalanced"] += 1
            samples.append((tag, "unbalanced", node, line, col, src[:70], d["text"][:70], d["src_text_exact"]))


def jobs(names, cases):
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    out = []
    for name in names:
        corpus = manifest["corpora"][name]
        out += [(f, corpus["include_dirs"], OVERRIDE + corpus["defines"], corpus["root"], name)
                for f in corpus["files"]]
    if cases:
        out += [(str(p), [], OVERRIDE, str(p.parent), "c_cases") for p in sorted(CASES.glob("*.c"))]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: zlib and vscode-triview-samples")
    parser.add_argument("--no-cases", action="store_true")
    parser.add_argument("--external", action="store_true",
                        help="use the external preprocessor (ORION_CPP or the search) instead of the built-in one")
    parser.add_argument("--show", type=int, default=6)
    args = parser.parse_args(argv)
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit

    if args.external:
        from orionparser.languages.c import preprocess
        os.environ["ORION_CPP"] = preprocess.select_external_preprocessor().name
    from orionparser.languages.c.preprocess import select_preprocessor
    print(f"preprocessor: {select_preprocessor().info()}")
    sources = Sources()
    per, samples = {}, []
    for file, include_dirs, defines, root, tag in jobs(args.corpus or ["zlib", "vscode-triview-samples"],
                                                       not args.no_cases):
        stats = per.setdefault(tag, Counter())
        try:
            unit = analyze_c_unit(file, include_dirs=include_dirs, defines=defines,
                                  undefines=[d.split("=")[0] for d in OVERRIDE], root=root)
        except ValueError:
            stats["not parsed (skipped)"] += 1
            continue
        check_graph(build_c_graph(unit, root=root), sources, stats, samples, Path(file).name, unit._macro_names)
    kinds = ("unbalanced", "exact-mismatch", "exact-not-text", "not-in-source")
    print(f"{'corpus':<28} {'nodes':>7} {'exact':>7} " + " ".join(f"{k:>15}" for k in kinds))
    total = 0
    for tag, stats in per.items():
        total += sum(stats[k] for k in kinds)
        print(f"{tag:<28} {stats['nodes']:>7} {stats['exact']:>7} " + " ".join(f"{stats[k]:>15}" for k in kinds)
              + (f"   (not parsed: {stats['not parsed (skipped)']})" if stats["not parsed (skipped)"] else ""))
    shown = Counter()
    for sample in samples:
        if shown[sample[1]] < args.show:
            print("   ", sample)
            shown[sample[1]] += 1
    print(f"total problems: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
