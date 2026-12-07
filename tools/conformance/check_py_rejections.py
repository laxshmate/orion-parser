"""Does the project report CPython's syntax errors exactly? (python-property-graph-spec.md §16)

    PYTHONUTF8=1 python tools/conformance/check_py_rejections.py [--only SOURCE] [--kind TYPE] [--file PATH ...]
        [--mutants-per-stratum N] [--seed N] [--show N] [--json OUT] [--jobs N] [--timeout S]

The answer key is CPython itself: ``compile(source, "<file>", "exec")`` (``bytes`` sources as
bytes) and the exception it raises — ``type(e).__name__``, ``e.lineno``, ``e.offset``,
``e.end_lineno``, ``e.end_offset``, ``e.msg`` (six items, compared as they are, None / 0 / -1
included) — and the warnings it emits (``warnings.catch_warnings(record=True)`` with
``simplefilter("always")``: category, message, line, in order).  The project's answer is
``verdict.cpython_view(source)``: ``ParseOutcome.syntax_error`` (CPython's parser stage, the PEG port)
or the later stages (``compile_stage``), and ``outcome.warnings`` + the later stages' warnings.

Inputs (``--only`` picks one source):
  cpython   the snippets of CPython's own tests (``extract_cpython_syntax_cases.py``): the ones
            CPython rejects, the ones it accepts, the ones it rejects with another exception;
  mutants   correct files of the standard library and of this repository (fixed seed) with one
            token deleted / duplicated / swapped with the next / replaced by another kind, in 13
            categories (delimiters, ':', brackets, operators, keywords, names, numbers, strings,
            quotes, indentation, newlines, line continuations, f-strings) — stratified: every
            (category, operation) gets the same number of mutants CPython rejects (and some it accepts);
  invalid   tests/conformance/py_invalid_cases/*.jsonl (one JSON object per line: ``id``, ``source``
            or ``source_b64``).

An input matches when all six items (or "both accept") and the warnings are equal.  Reported: per
source the counts, per item the number equal, the number with all six equal, the warnings equal,
CPython-accepts-project-rejects and CPython-rejects-project-accepts (parser stage / later stages),
crashes (an exception escaping the project) and timeouts — and every mismatch in full (input,
CPython's six items, the project's six items).  Exit code 1 if anything does not match.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
import io
import json
import keyword
import multiprocessing
from pathlib import Path
import random
import sys
import sysconfig
import time
import tokenize
import warnings

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

STDLIB = Path(sysconfig.get_paths()["stdlib"])
INVALID_DIR = ROOT / "tests" / "conformance" / "py_invalid_cases"
ITEMS = ("type", "lineno", "offset", "end_lineno", "end_offset", "msg")
CATEGORIES = ("delimiter", "colon", "bracket", "operator", "keyword", "name", "number", "string", "quote",
              "indent", "newline", "continuation", "fstring")
OPERATIONS = ("delete", "duplicate", "swap", "replace")
PALETTE = (",", ":", "(", ")", "[", "]", "{", "}", "=", "==", "if", "else", "lambda", "for", "in", "not", "1", "'s'",
           "x", "**", "*", "->", "...", "@", ";", ".", "def", "return", "yield", "import", "as", "+=", "\\", "!",
           "await", "async", "None", "class", "f'", "'", '"', ":=", "|", "-")
MAX_FILE = 15_000


# ---------------------------------------------------------------------------------------------
# the answer key
# ---------------------------------------------------------------------------------------------
def cpython(source):
    """(error dict or None, warnings) of compile(source, "<file>", "exec")."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            compile(source, "<file>", "exec", dont_inherit=True)
            error = None
        except SyntaxError as exc:
            error = {"type": type(exc).__name__, "msg": exc.msg, "lineno": exc.lineno, "offset": exc.offset,
                     "end_lineno": exc.end_lineno, "end_offset": exc.end_offset}
        except Exception as exc:  # noqa: BLE001 - MemoryError, RecursionError, UnicodeDecodeError, ...
            error = {"type": type(exc).__name__, "msg": str(exc), "lineno": None, "offset": None,
                     "end_lineno": None, "end_offset": None}
    # a warning CPython attributes to the caller of compile() (e.g. one raised while folding constants) has
    # no line of the source: None
    return error, [(w.category.__name__, str(w.message), w.lineno if w.filename == "<file>" else None)
                   for w in caught]


def project(source):
    """(error dict or None, warnings, stage) from the project, or ("crash", text)."""
    from orionparser.languages.python import verdict

    error, warns, outcome = verdict.cpython_view(source)
    stage = None
    if error is not None:
        stage = "parser" if outcome.syntax_error is not None or error.get("project_only") else "later"
    return error, [tuple(w) for w in warns], stage


# ---------------------------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------------------------
def cpython_inputs(test_dir=None):
    from extract_cpython_syntax_cases import extract

    out = []
    for row in extract(test_dir):
        source = base64.b64decode(row["source_b64"]) if "source_b64" in row else row["source"]
        out.append(("cpython", f"{row['file']}:{row['line']}", source))
    return out


def invalid_inputs():
    out = []
    for path in sorted(INVALID_DIR.glob("*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            source = base64.b64decode(row["source_b64"]) if "source_b64" in row else row["source"]
            out.append(("invalid", f"{path.name}:{row.get('id', number)}", source))
    return out


def corpus_files():
    files = []
    for path in sorted(STDLIB.glob("*.py")) + sorted(STDLIB.glob("*/*.py")) + sorted((ROOT / "src").rglob("*.py")):
        if "site-packages" in path.parts or path.name.startswith("bad"):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if 200 < size <= MAX_FILE:
            files.append(path)
    return files


def _tokens(text):
    try:
        return list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None


def _offsets(text):
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    return starts


def _category(tok, inside_fstring):
    t, s = tok.type, tok.string
    if inside_fstring:
        return "fstring"
    if t == tokenize.OP:
        if s in (",", ";", "."):
            return "delimiter"
        if s == ":":
            return "colon"
        if s in "()[]{}":
            return "bracket"
        return "operator"
    if t == tokenize.NAME:
        return "keyword" if keyword.iskeyword(s) or keyword.issoftkeyword(s) else "name"
    if t == tokenize.NUMBER:
        return "number"
    if t == tokenize.STRING:
        return "string"
    if t == tokenize.NEWLINE and s:
        return "newline"
    return None


def _token_spans(text, toks):
    starts = _offsets(text)
    spans = defaultdict(list)
    depth = 0
    for i, tok in enumerate(toks):
        if tok.type == tokenize.FSTRING_START:
            depth += 1
        inside = depth > 0
        if tok.type == tokenize.FSTRING_END:
            depth -= 1
        cat = _category(tok, inside)
        if cat is None:
            continue
        a = starts[tok.start[0] - 1] + tok.start[1]
        b = starts[tok.end[0] - 1] + tok.end[1]
        nxt = None
        for later in toks[i + 1:]:
            if later.type not in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT) and later.string:
                nxt = (starts[later.start[0] - 1] + later.start[1], starts[later.end[0] - 1] + later.end[1])
                break
        spans[cat].append((a, b, nxt))
    return spans


def _mutate(text, toks, category, operation, rng):
    """(mutated text, description) or None."""
    if category == "indent":
        lines = text.split("\n")
        candidates = [i for i, line in enumerate(lines) if line[:1] in (" ", "\t") and line.strip()
                      and not line.strip().startswith("#")]
        if not candidates:
            return None
        i = rng.choice(candidates)
        line = lines[i]
        indent = len(line) - len(line.lstrip(" \t"))
        if operation == "delete":
            new = line[1:]
        elif operation == "duplicate":
            new = line[:indent] + line[indent - 1] + line[indent:]
        elif operation == "swap":
            new = line[:indent].replace("    ", "\t", 1) + line[indent:] if "    " in line[:indent] else "\t" + line
        else:
            new = " " * rng.choice([1, 2, 3, 5, 6, 7]) + line[indent:]
        if new == line:
            return None
        lines[i] = new
        return "\n".join(lines), f"line {i + 1}: indentation {operation}"
    if category == "continuation":
        lines = text.split("\n")
        if operation == "delete":
            candidates = [i for i, line in enumerate(lines) if line.endswith("\\")]
            if not candidates:
                return None
            i = rng.choice(candidates)
            lines[i] = lines[i][:-1]
        elif operation == "duplicate":
            candidates = [i for i, line in enumerate(lines[:-1]) if line.strip() and not line.strip().startswith("#")]
            if not candidates:
                return None
            i = rng.choice(candidates)
            lines[i] = lines[i] + " \\"
        elif operation == "swap":
            candidates = [i for i, line in enumerate(lines[:-1]) if line.strip() and not line.strip().startswith("#")]
            if not candidates:
                return None
            i = rng.choice(candidates)
            lines[i] = lines[i] + "\\ "
        else:
            candidates = [i for i, line in enumerate(lines) if " " in line.strip()]
            if not candidates:
                return None
            i = rng.choice(candidates)
            line = lines[i]
            stripped = len(line) - len(line.lstrip())
            spaces = [k for k, c in enumerate(line) if c == " " and k > stripped]
            if not spaces:
                return None
            k = rng.choice(spaces)
            lines[i] = line[:k] + " \\" + rng.choice(["", " x", "1", "\t"]) + line[k:]
        return "\n".join(lines), f"line {i + 1}: continuation {operation}"
    spans = _token_spans(text, toks)
    if category == "quote":
        strings = spans.get("string", [])
        if not strings:
            return None
        a, b, _ = rng.choice(strings)
        literal = text[a:b]
        body_start = next((k for k, c in enumerate(literal) if c in "'\""), None)
        if body_start is None:
            return None
        quote = literal[body_start]
        if operation == "delete":
            k = rng.choice([a + body_start, b - 1])
            new = text[:k] + text[k + 1:]
        elif operation == "duplicate":
            k = rng.choice([a + body_start, b - 1])
            new = text[:k] + text[k] + text[k:]
        elif operation == "swap":
            other = "'" if quote == '"' else '"'
            new = text[:b - 1] + other + text[b:]
        else:
            new = text[:a] + rng.choice(["f", "b", "rb", "u", "br", "fr", "x", "B", "U"]) + text[a + body_start:]
        return new, f"offset {a}: quote {operation} in {literal[:30]!r}"
    candidates = spans.get(category, [])
    if not candidates:
        return None
    a, b, nxt = rng.choice(candidates)
    piece = text[a:b]
    if operation == "delete":
        new = text[:a] + text[b:]
    elif operation == "duplicate":
        new = text[:b] + (" " if piece[-1:].isalnum() else "") + piece + text[b:]
    elif operation == "swap":
        if nxt is None:
            return None
        c, d = nxt
        new = text[:a] + text[c:d] + text[b:c] + piece + text[d:]
    else:
        replacement = rng.choice([p for p in PALETTE if p != piece])
        if replacement[:1].isalnum() and a > 0 and (text[a - 1].isalnum() or text[a - 1] == "_"):
            replacement = " " + replacement
        if replacement[-1:].isalnum() and b < len(text) and (text[b].isalnum() or text[b] == "_"):
            replacement = replacement + " "
        new = text[:a] + replacement + text[b:]
    return new, f"offset {a}: {category} {piece[:20]!r} {operation}"


def mutant_inputs(per_stratum, seed, accepted_per_stratum=8):
    rng = random.Random(seed)
    files = corpus_files()
    rng.shuffle(files)
    rejected = Counter()
    accepted = Counter()
    out = []
    strata = [(c, o) for c in CATEGORIES for o in OPERATIONS]
    attempts = Counter()
    for path in files:
        if all(rejected[s] >= per_stratum for s in strata):
            break
        try:
            with tokenize.open(path) as handle:
                text = handle.read()
            compile(text, "<file>", "exec", dont_inherit=True)
        except Exception:  # noqa: BLE001 - a file CPython does not accept is no seed
            continue
        toks = _tokens(text)
        if toks is None:
            continue
        file_rng = random.Random(f"{seed}:{path.name}:{path.stat().st_size}")
        for stratum in strata:
            if rejected[stratum] >= per_stratum and accepted[stratum] >= accepted_per_stratum:
                continue
            if attempts[stratum] > per_stratum * 40:
                continue
            attempts[stratum] += 1
            made = _mutate(text, toks, stratum[0], stratum[1], file_rng)
            if made is None:
                continue
            new, description = made
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    compile(new, "<file>", "exec", dont_inherit=True)
                    ok = True
                except SyntaxError:
                    ok = False
                except Exception:  # noqa: BLE001
                    ok = False
            if ok:
                if accepted[stratum] >= accepted_per_stratum:
                    continue
                accepted[stratum] += 1
            else:
                if rejected[stratum] >= per_stratum:
                    continue
                rejected[stratum] += 1
            rel = path.relative_to(ROOT) if ROOT in path.parents else path.relative_to(STDLIB.parent)
            out.append(("mutants", f"{rel.as_posix()} {stratum[0]}/{stratum[1]} {description}", new))
    short = {s: rejected[s] for s in strata if rejected[s] < per_stratum}
    return out, rejected, accepted, short


# ---------------------------------------------------------------------------------------------
# judging
# ---------------------------------------------------------------------------------------------
def judge(job):
    origin, label, source = job
    expected, expected_warnings = cpython(source)
    started = time.time()
    try:
        got, got_warnings, stage = project(source)
        crash = None
    except Exception as exc:  # noqa: BLE001 - a crash is reported, never counted as a rejection
        import traceback
        got, got_warnings, stage = None, [], None
        crash = f"{type(exc).__name__}: {exc} | {traceback.format_exc().splitlines()[-3].strip()}"
    return {"origin": origin, "label": label, "source": source, "cpython": expected, "own": got,
            "cpython_warnings": expected_warnings, "own_warnings": got_warnings, "stage": stage, "crash": crash,
            "seconds": time.time() - started}


def _show_source(source):
    if isinstance(source, bytes):
        return "b64:" + base64.b64encode(source).decode("ascii") if len(source) > 400 else repr(source)
    return repr(source) if len(source) <= 400 else repr(source[:200]) + f" … ({len(source)} chars)"


def report(rows, timeout):
    bad = 0
    by_origin = defaultdict(list)
    for row in rows:
        by_origin[row["origin"]].append(row)
    mismatches = []
    print()
    for origin in ("cpython", "mutants", "invalid"):
        group = by_origin.get(origin)
        if not group:
            continue
        rejected = [r for r in group if r["cpython"] is not None]
        accepted = [r for r in group if r["cpython"] is None]
        syntax = [r for r in rejected if r["cpython"]["type"] in ("SyntaxError", "IndentationError", "TabError")]
        print(f"[{origin}] {len(group)} inputs: CPython rejects {len(rejected)} "
              f"(SyntaxError family {len(syntax)}, other exceptions {len(rejected) - len(syntax)}), accepts {len(accepted)}")
        item_equal = Counter()
        all_six = 0
        warn_equal = 0
        for r in rejected:
            if r["crash"] is None and r["own"] is not None:
                for item in ITEMS:
                    if r["own"].get(item) == r["cpython"][item]:
                        item_equal[item] += 1
                if all(r["own"].get(item) == r["cpython"][item] for item in ITEMS) and not r["own"].get("project_only"):
                    all_six += 1
        for r in group:
            if r["crash"] is None and r["own_warnings"] == r["cpython_warnings"]:
                warn_equal += 1
        if rejected:
            print("   items equal: " + ", ".join(f"{item} {item_equal[item]}/{len(rejected)}" for item in ITEMS))
            print(f"   all six equal: {all_six}/{len(rejected)} ({100 * all_six / len(rejected):.2f}%)")
        print(f"   warnings equal: {warn_equal}/{len(group)}")
        accept_ok = sum(1 for r in accepted if r["crash"] is None and r["own"] is None)
        print(f"   CPython accepts, project accepts: {accept_ok}/{len(accepted)}")
        rej_acc_parser = sum(1 for r in rejected if r["crash"] is None and r["own"] is None
                             and r["cpython"]["type"] in ("SyntaxError", "IndentationError", "TabError"))
        print(f"   CPython rejects, project accepts: {rej_acc_parser}")
        acc_rej = sum(1 for r in accepted if r["crash"] is None and r["own"] is not None)
        print(f"   CPython accepts, project rejects: {acc_rej}")
        crashes = sum(1 for r in group if r["crash"] is not None)
        slow = sum(1 for r in group if r["seconds"] > timeout)
        print(f"   crashes: {crashes}   timeouts (> {timeout:g}s): {slow}   time {sum(r['seconds'] for r in group):.1f}s")
        for r in group:
            if r["crash"] is not None or r["seconds"] > timeout:
                mismatches.append(r)
            elif r["own"] != r["cpython"] and not (r["own"] and r["cpython"] and all(
                    r["own"].get(item) == r["cpython"][item] for item in ITEMS) and not r["own"].get("project_only")):
                mismatches.append(r)
            elif r["own_warnings"] != r["cpython_warnings"]:
                mismatches.append(r)
    if mismatches:
        print(f"\nMISMATCHES ({len(mismatches)}):")
        kinds = Counter()
        for r in mismatches:
            cp = r["cpython"]
            kinds[(cp["msg"][:60] if cp else "ACCEPT")] += 1
        for k, v in kinds.most_common():
            print(f"  {v:5d}  {k}")
        print()
        for r in mismatches:
            print(f"--- [{r['origin']}] {r['label']}")
            print(f"    source:  {_show_source(r['source'])}")
            print(f"    cpython: {_six(r['cpython'])}  warnings {r['cpython_warnings']}")
            if r["crash"]:
                print(f"    project: CRASH {r['crash']}")
            else:
                print(f"    project: {_six(r['own'])}  warnings {r['own_warnings']}  stage {r['stage']}")
            if r["seconds"] > timeout:
                print(f"    TIMEOUT {r['seconds']:.1f}s")
        bad = len(mismatches)
    total = len(rows)
    print(f"\nTOTAL {total} inputs, {total - bad} match, {bad} mismatch")
    return bad


def _six(e):
    if e is None:
        return "accept"
    return "(" + ", ".join(f"{k}={e.get(k)!r}" for k in ITEMS) + ")"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--only", choices=("cpython", "mutants", "invalid"), action="append")
    cli.add_argument("--kind", help="only inputs CPython rejects with this exception type (or 'accept')")
    cli.add_argument("--file", action="append", help="check these files (as bytes) instead")
    cli.add_argument("--mutants-per-stratum", type=int, default=42)
    cli.add_argument("--mutants", type=int, help="about this many mutants CPython rejects in all (sets "
                                                 "--mutants-per-stratum; check_py_mutations uses it)")
    cli.add_argument("--show", type=int, help="(accepted for compatibility: every mismatch is shown)")
    cli.add_argument("--seed", type=int, default=20261208)
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--timeout", type=float, default=30.0)
    cli.add_argument("--json", help="write every row here")
    cli.add_argument("--test-dir", help="CPython's Lib/test (default: the running Python's)")
    args = cli.parse_args(argv)
    if args.mutants is not None:
        args.mutants_per_stratum = max(1, -(-args.mutants // (len(CATEGORIES) * len(OPERATIONS))))
    print(f"Python {sys.version.split()[0]}; answer key: compile(source, '<file>', 'exec') + warnings")
    jobs = []
    if args.file:
        for name in args.file:
            jobs.append(("file", name, Path(name).read_bytes()))
    else:
        only = args.only or ["cpython", "mutants", "invalid"]
        if "cpython" in only:
            jobs += cpython_inputs(args.test_dir)
        if "mutants" in only:
            made, rejected, accepted, short = mutant_inputs(args.mutants_per_stratum, args.seed)
            jobs += made
            print(f"mutants: {len(made)} ({sum(rejected.values())} rejected by CPython, {sum(accepted.values())} "
                  f"accepted) over {len(rejected)} strata; strata short of {args.mutants_per_stratum}: {short or 'none'}")
        if "invalid" in only:
            jobs += invalid_inputs()
    if args.kind:
        keep = []
        for job in jobs:
            error, _ = cpython(job[2])
            if (error is None and args.kind == "accept") or (error is not None and error["type"] == args.kind):
                keep.append(job)
        jobs = keep
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs) as pool:
            rows = pool.map(judge, jobs, chunksize=16)
    else:
        rows = [judge(job) for job in jobs]
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            for row in rows:
                row = dict(row)
                if isinstance(row["source"], bytes):
                    row["source"] = "b64:" + base64.b64encode(row["source"]).decode("ascii")
                handle.write(json.dumps(row, ensure_ascii=True) + "\n")
    bad = report(rows, args.timeout)
    print(f"exit {1 if bad else 0}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
