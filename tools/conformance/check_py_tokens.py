"""Compare the project's Python tokenizer with CPython's ``tokenize`` (python-property-graph-spec.md §13).

    python tools/conformance/check_py_tokens.py [--corpus NAME ...] [--file PATH ...] [--jobs N] [--show N]

For every file of the corpora (the same four as check_py_graph.py) both token streams
are produced from the same text (``tokenize.open``) and compared token by token:
type, string, start and end position.  The first difference of each file is classified
(by the CPython token type and the kind of difference).  Files ``tokenize`` itself rejects
are out of scope.  Exit code 1 if any file differs.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import io
import multiprocessing
from pathlib import Path
import sys
import time
import tokenize

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))


def cpython_tokens(text):
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        out.append((tokenize.tok_name[tok.type], tok.string, tok.start, tok.end))
    return out


def own_tokens(text):
    from orionparser.languages.python.tokenizer import generate

    return [(t.type, t.string, t.start, t.end) for t in generate(text)]


def check_one(job):
    path, root = job
    result = {"file": path, "root": root}
    try:
        with tokenize.open(path) as handle:
            text = handle.read()
    except (SyntaxError, UnicodeDecodeError, LookupError) as error:
        result["excluded"] = f"{type(error).__name__}: {error}"
        return result
    try:
        expected = cpython_tokens(text)
    except (tokenize.TokenError, SyntaxError) as error:
        result["excluded"] = f"tokenize が拒否: {error}"
        return result
    try:
        compile(text, path, "exec", flags=0x400, dont_inherit=True)   # ast.PyCF_ONLY_AST
    except SyntaxError as error:
        result["excluded"] = f"CPython が拒否: {error.msg} ({error.lineno})"
        return result
    try:
        actual = own_tokens(text)
    except SyntaxError as error:
        result["diff"] = ("自作が拒否", f"{error.msg} ({error.lineno})", None, None)
        result["tokens"] = len(expected)
        return result
    result["tokens"] = len(expected)
    for index, (e, a) in enumerate(zip(expected, actual)):
        if e != a:
            if e[0] != a[0]:
                kind = f"種類 {e[0]} / {a[0]}"
            elif e[1] != a[1]:
                kind = f"綴り ({e[0]})"
            else:
                kind = f"位置 ({e[0]})"
            result["diff"] = (kind, f"{e[2][0]}:{e[2][1]}", e, a)
            return result
    if len(expected) != len(actual):
        result["diff"] = ("トークン数", str(min(len(expected), len(actual))), len(expected), len(actual))
    return result


def main(argv=None):
    from check_py_graph import corpora, corpus_files

    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--corpus", action="append", choices=sorted(corpora()))
    cli.add_argument("--file", action="append")
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--show", type=int, default=3)
    args = cli.parse_args(argv)
    started = time.time()
    if args.file:
        plan = {"files": [(str(Path(f).resolve()), str(Path(f).resolve().parent)) for f in args.file]}
    else:
        plan = {name: corpus_files(name) for name in (args.corpus or ["repo", "fixtures", "parser_sample", "stdlib"])}
    jobs = [(name, job) for name, files in plan.items() for job in files]
    index = {job[0]: name for name, job in jobs}
    results = defaultdict(list)
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs) as pool:
            for result in pool.imap_unordered(check_one, [job for _, job in jobs], chunksize=4):
                results[index[result["file"]]].append(result)
    else:
        for name, job in jobs:
            results[name].append(check_one(job))
    print(f"Python {sys.version.split()[0]}  oracle: tokenize.generate_tokens")
    header = f"{'corpus':<14} {'files':>6} {'same':>6} {'differ':>6} {'excluded':>8} {'tokens':>10}"
    print(header)
    print("-" * len(header))
    failed = False
    for name in plan:
        rows = results[name]
        differ = [r for r in rows if "diff" in r]
        excluded = [r for r in rows if "excluded" in r]
        print(f"{name:<14} {len(rows):>6} {len(rows) - len(differ) - len(excluded):>6} {len(differ):>6} "
              f"{len(excluded):>8} {sum(r.get('tokens', 0) for r in rows):>10}")
        failed = failed or bool(differ)
    for name in plan:
        rows = results[name]
        differ = [r for r in rows if "diff" in r]
        if differ:
            print(f"\n[{name}] first difference per file, by kind:")
            kinds = Counter(r["diff"][0] for r in differ)
            for kind, count in kinds.most_common():
                print(f"  {count:>5}  {kind}")
                for r in sorted((r for r in differ if r["diff"][0] == kind), key=lambda r: r["file"])[:args.show]:
                    print(f"         {r['file']}:{r['diff'][1]}\n           tokenize: {r['diff'][2]}\n           自作:     {r['diff'][3]}")
        excluded = [r for r in rows if "excluded" in r]
        for r in excluded:
            print(f"  [{name}] out of scope: {r['file']}: {r['excluded']}")
    print(f"\nelapsed {time.time() - started:.1f}s  exit {1 if failed else 0}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
