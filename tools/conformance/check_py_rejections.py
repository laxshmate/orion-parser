"""Does the project's Python parser reject what CPython rejects? (python-property-graph-spec.md §13)

    python tools/conformance/check_py_rejections.py [--jobs N] [--mutants N] [--seed N] [--show N]

Inputs:
  (a) the code examples of CPython's own tests: the doctests of ``test/test_syntax.py`` and the
      first (string) argument of ``check_syntax_error`` / ``_check_error`` / ``assertInvalid`` style
      calls in ``test_syntax.py`` / ``test_grammar.py``;
  (b) mutants: a correct file of the corpora with one delimiter token removed
      (``( ) [ ] { } , : ; .`` and ``=``), chosen with a fixed seed.

CPython's verdict: ``ast.parse`` (the parser) and, when that succeeds, ``compile`` (the
later stages: symtable / compiler errors such as ``return`` outside a function,
``nonlocal`` without a binding, duplicate argument names).  The project's verdict: a
tree without errors (no ``ErrorNode``, no tokenizer / parser error) = accepted.

Reported (no pass/fail condition, exit code 0): for each input set, how many inputs both
reject / both accept, CPython rejects but the project accepts (split into parser errors and
errors of the later stages), CPython accepts but the project rejects — with the CPython
error messages grouped.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import doctest
import io
import multiprocessing
from pathlib import Path
import random
import re
import sys
import sysconfig
import tokenize
import warnings

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

STDLIB = Path(sysconfig.get_paths()["stdlib"])
DELIMITERS = ("(", ")", "[", "]", "{", "}", ",", ":", ";", ".", "=")
CALLS = ("check_syntax_error", "_check_error", "assertInvalid", "check_syntax", "_check_in_scopes")


def cpython_verdict(code):
    """('accept', '') / ('parser', message) / ('later', message)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(code)
        except (SyntaxError, ValueError) as error:
            return "parser", _message(error)
        try:
            compile(code, "<case>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as error:
            return "later", _message(error)
    return "accept", ""


def _message(error):
    text = getattr(error, "msg", None) or str(error)
    text = re.sub(r"'[^']*'", "'…'", text)
    text = re.sub(r"\(.*line \d+\)", "", text)
    return text.strip()[:90]


def own_verdict(code):
    from orionparser.languages.python.parser import parse_detailed

    try:
        outcome = parse_detailed(code)
    except Exception as error:  # noqa: BLE001 - counted as a rejection with its type
        return "reject", f"{type(error).__name__}"
    if outcome.tree is None or outcome.errors:
        return "reject", (outcome.errors[0][2] if outcome.errors else "no tree")
    return "accept", ""


def examples():
    """(source, label) of CPython's syntax test cases."""
    out = []
    syntax = (STDLIB / "test" / "test_syntax.py").read_text(encoding="utf-8")
    grammar = (STDLIB / "test" / "test_grammar.py").read_text(encoding="utf-8")
    docstring = ast.get_docstring(ast.parse(syntax), clean=False) or ""
    for example in doctest.DocTestParser().get_examples(docstring):
        out.append((example.source, "test_syntax.py doctest"))
    for name, text in (("test_syntax.py", syntax), ("test_grammar.py", grammar)):
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            callee = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            first = node.args[0]
            if callee in CALLS and isinstance(first, ast.Constant) and isinstance(first.value, str):
                out.append((first.value, f"{name} {callee}"))
    return out


def mutants(count, seed):
    from check_py_graph import corpus_files

    rng = random.Random(seed)
    files = [f for f, _ in corpus_files("repo") + corpus_files("parser_sample") + corpus_files("stdlib")]
    files = [f for f in files if Path(f).stat().st_size < 20000]
    rng.shuffle(files)
    out = []
    for path in files:
        if len(out) >= count:
            break
        try:
            with tokenize.open(path) as handle:
                text = handle.read()
            tokens = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)
                      if t.type == tokenize.OP and t.string in DELIMITERS]
        except (SyntaxError, tokenize.TokenError, UnicodeDecodeError):
            continue
        if not tokens:
            continue
        lines = text.split("\n")
        starts = [0]
        for line in lines:
            starts.append(starts[-1] + len(line) + 1)
        tok = rng.choice(tokens)
        offset = starts[tok.start[0] - 1] + tok.start[1]
        mutated = text[:offset] + text[offset + len(tok.string):]
        out.append((mutated, f"{Path(path).name}:{tok.start[0]}: '{tok.string}' を削除"))
    return out


def judge(job):
    import time

    code, label = job
    cp, message = cpython_verdict(code)
    started = time.time()
    own, own_message = own_verdict(code)
    return {"label": label, "cpython": cp, "message": message, "own": own, "own_message": own_message,
            "code": code if len(code) < 300 else None, "seconds": time.time() - started}


def report(name, rows, show):
    slow = sorted(rows, key=lambda r: -r["seconds"])[:3]
    print(f"\n[{name}] the project's parser: {sum(r['seconds'] for r in rows):.1f}s in all, slowest " +
          ", ".join(f"{r['label']} {r['seconds']:.1f}s" for r in slow))
    table = Counter()
    groups = defaultdict(list)
    for row in rows:
        if row["cpython"] == "accept":
            key = "both accept" if row["own"] == "accept" else "CPython accepts, project rejects"
        elif row["cpython"] == "parser":
            key = "both reject" if row["own"] == "reject" else "CPython rejects (parser), project accepts"
        else:
            key = "both reject (later stage)" if row["own"] == "reject" else \
                "CPython rejects (later stage: symtable / compiler), project accepts"
        table[key] += 1
        groups[key].append(row)
    print(f"\n[{name}] {len(rows)} inputs")
    for key in ("both reject", "both reject (later stage)", "both accept", "CPython rejects (parser), project accepts",
                "CPython rejects (later stage: symtable / compiler), project accepts",
                "CPython accepts, project rejects"):
        print(f"  {table.get(key, 0):>6}  {key}")
    for key in ("CPython rejects (parser), project accepts",
                "CPython rejects (later stage: symtable / compiler), project accepts",
                "CPython accepts, project rejects"):
        rows_k = groups.get(key)
        if not rows_k:
            continue
        print(f"\n  [{name}] {key}: by CPython message")
        by_message = Counter(r["message"] or r["own_message"] for r in rows_k)
        for message, number in by_message.most_common(40):
            print(f"    {number:>5}  {message}")
            for r in [r for r in rows_k if (r["message"] or r["own_message"]) == message][:show]:
                code = (r["code"] or "").strip().replace("\n", "\\n")[:120]
                print(f"           {r['label']}: {code}")


def main(argv=None):
    warnings.simplefilter("ignore")
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--mutants", type=int, default=2000)
    cli.add_argument("--seed", type=int, default=20261207)
    cli.add_argument("--show", type=int, default=2)
    args = cli.parse_args(argv)
    print(f"Python {sys.version.split()[0]}  oracle: ast.parse + compile")
    sets = {"CPython の構文テストの例": examples(), "区切り子を 1 つ消した変異": mutants(args.mutants, args.seed)}
    for name, jobs in sets.items():
        if args.jobs > 1:
            with multiprocessing.Pool(args.jobs) as pool:
                rows = pool.map(judge, jobs, chunksize=8)
        else:
            rows = [judge(job) for job in jobs]
        report(name, rows, args.show)
    return 0


if __name__ == "__main__":
    sys.exit(main())
