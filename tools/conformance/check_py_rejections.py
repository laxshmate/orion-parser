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

Reported for each input set: how many inputs both reject / both accept, CPython rejects but the
project accepts (split into parser errors and errors of the later stages), CPython accepts but the
project rejects, and the project crashed (an exception other than its syntax errors: never counted
as a rejection) — with the CPython error messages grouped.  Exit code 1 if any input is in one of
the last four groups.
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
    """('accept', '', None) / ('parser', message, where) / ('later', message, where); where =
    (exception type name, line, 1-based column)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(code)
        except (SyntaxError, ValueError) as error:
            return "parser", _message(error), _where(error)
        try:
            compile(code, "<case>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as error:
            return "later", _message(error), _where(error)
    return "accept", "", None


def _where(error):
    if not isinstance(error, SyntaxError):
        return (type(error).__name__, None, None)
    return (type(error).__name__, error.lineno, error.offset)


def _message(error):
    text = getattr(error, "msg", None) or str(error)
    text = re.sub(r"'[^']*'", "'…'", text)
    text = re.sub(r"\(.*line \d+\)", "", text)
    return text.strip()[:90]


def own_verdict(code):
    from orionparser.languages.python.parser import parse_detailed

    from orionparser.languages.python.parser import error_kind

    try:
        outcome = parse_detailed(code)
    except Exception as error:  # noqa: BLE001 - a crash is not a rejection (audit L7)
        return "crash", f"{type(error).__name__}: {str(error)[:80]}", None
    if outcome.tree is None or outcome.errors:
        if not outcome.errors:
            return "reject", "no tree", None
        line, col, message = outcome.errors[0]
        return "reject", message, (error_kind(message), line, col + 1)
    # the later stages (symtable / compiler): languages/python/semantic.py (audit L3)
    from orionparser.languages.python.semantic import check
    later = check(outcome.tree, outcome.positions, outcome.text)
    if later:
        line, col, message = later[0]
        return "reject-later", message, ("SyntaxError", line, col + 1)
    return "accept", "", None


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
    cp, message, cp_where = cpython_verdict(code)
    started = time.time()
    own, own_message, own_where = own_verdict(code)
    return {"label": label, "cpython": cp, "message": message, "own": own, "own_message": own_message,
            "cp_where": cp_where, "own_where": own_where,
            "code": code if len(code) < 300 else None, "seconds": time.time() - started}


BAD_GROUPS = ("CPython rejects (parser), project accepts",
              "CPython rejects (later stage: symtable / compiler), project accepts",
              "CPython accepts, project rejects", "project crashed (not a syntax error)")


def report(name, rows, show):
    slow = sorted(rows, key=lambda r: -r["seconds"])[:3]
    print(f"\n[{name}] the project's parser: {sum(r['seconds'] for r in rows):.1f}s in all, slowest " +
          ", ".join(f"{r['label']} {r['seconds']:.1f}s" for r in slow))
    table = Counter()
    groups = defaultdict(list)
    for row in rows:
        if row["own"] == "crash":
            key = "project crashed (not a syntax error)"
        elif row["cpython"] == "accept":
            key = "both accept" if row["own"] == "accept" else "CPython accepts, project rejects"
        elif row["cpython"] == "parser":
            key = "both reject" if row["own"] in ("reject", "reject-later") else \
                "CPython rejects (parser), project accepts"
        else:
            key = "both reject (later stage)" if row["own"] in ("reject", "reject-later") else \
                "CPython rejects (later stage: symtable / compiler), project accepts"
        table[key] += 1
        groups[key].append(row)
    print(f"\n[{name}] {len(rows)} inputs")
    later = [r for r in rows if r["cpython"] == "later" and r["own"] == "reject-later" and r["own_where"]]
    if later:
        line_ok = [r for r in later if r["own_where"][1] == r["cp_where"][1]]
        col_ok = [r for r in line_ok if r["own_where"][2] == r["cp_where"][2]]
        same_message = sum(1 for r in later if r["own_message"].replace("'", "…") and _message(SyntaxError(r["own_message"])) == r["message"])
        print(f"  later-stage errors both report ({len(later)}): line same {len(line_ok)}, line and column same "
              f"{len(col_ok)}, message same {same_message}")
        for r in [r for r in later if r["own_where"][1:] != r["cp_where"][1:]][:show * 3]:
            code = (r["code"] or "").strip().replace("\n", "\\n")[:100]
            print(f"     later:     CPython {r['cp_where']} {r['message'][:50]!r} | project {r['own_where']} "
                  f"{r['own_message'][:50]!r} | {code}")
    both = [r for r in rows if r["cpython"] == "parser" and r["own"] == "reject" and r["own_where"] and r["cp_where"]]
    if both:
        kind_ok = sum(1 for r in both if r["own_where"][0] == r["cp_where"][0])
        line_ok = [r for r in both if r["own_where"][1] == r["cp_where"][1]]
        col_ok = [r for r in line_ok if r["own_where"][2] == r["cp_where"][2]]
        print(f"  where both parsers reject ({len(both)}): exception type same {kind_ok}, line same {len(line_ok)} "
              f"({100 * len(line_ok) / len(both):.1f}%), line and column same {len(col_ok)} "
              f"({100 * len(col_ok) / len(both):.1f}%)")
        for r in [r for r in both if r["own_where"][1] != r["cp_where"][1] or r["own_where"][0] != r["cp_where"][0]][:show * 4]:
            code = (r["code"] or "").strip().replace("\n", "\\n")[:100]
            print(f"     line/type: CPython {r['cp_where']} {r['message'][:50]!r} | project {r['own_where']} "
                  f"{r['own_message'][:50]!r} | {code}")
        for r in [r for r in line_ok if r["own_where"][2] != r["cp_where"][2]][:show * 3]:
            code = (r["code"] or "").strip().replace("\n", "\\n")[:100]
            print(f"     column:    CPython {r['cp_where']} {r['message'][:50]!r} | project {r['own_where']} "
                  f"{r['own_message'][:50]!r} | {code}")
    for key in ("both reject", "both reject (later stage)", "both accept", "CPython rejects (parser), project accepts",
                "CPython rejects (later stage: symtable / compiler), project accepts",
                "CPython accepts, project rejects", "project crashed (not a syntax error)"):
        print(f"  {table.get(key, 0):>6}  {key}")
    for key in BAD_GROUPS:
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
    return sum(table.get(key, 0) for key in BAD_GROUPS)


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
    bad = 0
    for name, jobs in sets.items():
        if args.jobs > 1:
            with multiprocessing.Pool(args.jobs) as pool:
                rows = pool.map(judge, jobs, chunksize=8)
        else:
            rows = [judge(job) for job in jobs]
        bad += report(name, rows, args.show)
    print(f"\nexit {1 if bad else 0}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
