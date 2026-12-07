"""Compare the Python C preprocessor (orionparser.languages.c.cpp) with GNU cpp on the C corpus.

    PYTHONUTF8=1 python tools/conformance/check_c_preprocessor.py [--jobs 3] [--corpus NAME] [--file SUBSTR]
                                                                [--no-refresh] [--examples N]

For every .c file that GNU cpp preprocesses (pp_report.json, 429 files), the file is preprocessed by
our preprocessor with the conditions of fetch_c_corpus.py (CPP_FLAGS, the corpus -I/-D, the
beginners stub headers) and the target profile (default ``<root>/target/gnu-11.4-glibc-2.35``), with
``path_style="posix-mnt"``.  The GNU side is the stored ``pp/<corpus>/*.i``; before use, each one is
regenerated with the current fetch_c_corpus.py command (WSL) and compared byte for byte; a stale file
is rewritten (``--no-refresh`` skips that and reuses the stored .i and stderr).

Comparison: both texts are split into preprocessing tokens with the same lexer; white space,
newlines and line-marker lines (``# N "file" flags``) are dropped.  (1) the token spellings must be
equal, in order; (2) each token's (file, line), computed from the line markers, must be equal (a
separate column).  Normalized before comparing: the values of __DATE__ / __TIME__ / __TIMESTAMP__
(both sides' string literals of those exact shapes are replaced by a placeholder) - nothing else.

Exit status 1 when a token sequence differs.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
CHECK_DIR = ROOT / "target" / "pp_check"   # GNU stderr per file (the only place this tool writes besides pp/)

_MARKER = re.compile(r'# (\d+) "((?:[^"\\]|\\.)*)"((?: \d)*)$')
_DATE = re.compile(r'"(?:[A-Z][a-z]{2} [ 0-9]\d \d{4}|\d\d:\d\d:\d\d|[A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-9]\d '
                   r'\d\d:\d\d:\d\d \d{4}|\?\?\? \?\? \?\?\?\?|\?\?:\?\?:\?\?)"$')


def _fetch():
    spec = importlib.util.spec_from_file_location("fetch_c_corpus", HERE / "fetch_c_corpus.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tokens_of(text):
    """[(spelling, file, line)] of a cpp -E text: markers resolved, marker lines and white space dropped."""
    from orionparser.languages.c.cpp.lexer import lex_text
    lines = text.split("\n")
    where = [None] * (len(lines) + 2)
    file, line = None, 0
    for i, s in enumerate(lines, 1):
        m = _MARKER.match(s) if s.startswith("# ") else None
        if m:
            file = re.sub(r"\\(.)", r"\1", m.group(2))
            line = int(m.group(1))
            where[i] = None
            continue
        where[i] = (file, line)
        line += 1
    lx = lex_text(text)
    out = []
    for raw_line in lx.lines:
        for kind, spelling, ln, _col, _flags, _off in raw_line:
            w = where[ln] if ln < len(where) else None
            if w is None:
                continue          # a line marker
            if kind == "string" and _DATE.match(spelling):
                spelling = '"<date/time>"'
            out.append((spelling, w[0], w[1]))
    return out


def gnu_command(fetch, corpus, f, out):
    cmd = ["wsl", "-e", "cpp", *fetch.CPP_FLAGS]
    for d in corpus["include_dirs"]:
        cmd += ["-I", fetch.to_wsl(d)]
    for d in corpus["defines"]:
        cmd += ["-D" + d]
    return cmd + [fetch.to_wsl(f), "-o", fetch.to_wsl(out)]


def refresh(fetch, corpus, f, stored, key):
    """Regenerate the GNU output; returns (status, seconds, stderr)."""
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    fresh = CHECK_DIR / (key + ".i")
    t0 = time.perf_counter()
    r = subprocess.run(gnu_command(fetch, corpus, f, fresh), capture_output=True)
    seconds = time.perf_counter() - t0
    stderr = r.stderr.decode("utf-8", "replace")
    if r.returncode:
        return "gnu-failed", seconds, stderr
    new = fresh.read_bytes()
    old = Path(stored).read_bytes() if Path(stored).exists() else None
    status = "same"
    if old != new:
        Path(stored).write_bytes(new)
        status = "rewritten"
    fresh.unlink()
    return status, seconds, stderr


_GNU_DIAG = re.compile(r"^(.*?):(\d+)(?::(\d+))?: (warning|error|fatal error): (.*)$")


def gnu_diagnostics(stderr):
    out = []
    for line in stderr.splitlines():
        m = _GNU_DIAG.match(line)
        if m:
            out.append((m.group(1), int(m.group(2)), m.group(4), m.group(5).strip()))
        elif re.match(r"^<command-line>: (warning|error): ", line):
            sev, msg = line.split(": ", 2)[1:]
            out.append(("<command-line>", 0, sev, msg.strip()))
    return out


def check_one(job):
    name, corpus, f, stored, key, do_refresh, examples = job
    from orionparser.languages.c.cpp import Preprocessor, PreprocessError, TargetProfile
    fetch = _fetch()
    res = {"corpus": name, "file": f}
    if do_refresh:
        status, gsec, stderr = refresh(fetch, corpus, f, stored, key)
        (CHECK_DIR / (key + ".stderr")).write_text(stderr, encoding="utf-8")
        res["refresh"] = status
        res["gnu_seconds"] = round(gsec, 3)
    else:
        p = CHECK_DIR / (key + ".stderr")
        stderr = p.read_text(encoding="utf-8") if p.exists() else ""
        res["refresh"] = "not checked"
    gnu_text = Path(stored).read_bytes().decode("utf-8", "surrogateescape")
    defines = [d[2:] for d in fetch.CPP_FLAGS if d.startswith("-D")] + list(corpus["defines"])
    pp = Preprocessor(profile=TargetProfile.load(TARGET), include_dirs=corpus["include_dirs"], defines=defines,
                      path_style="posix-mnt", strict=False)
    t0 = time.perf_counter()
    try:
        r = pp.preprocess(f)
    except PreprocessError as error:
        res.update(ok=False, error=str(error), gnu_tokens=0, mine_tokens=0)
        return res
    res["mine_seconds"] = round(time.perf_counter() - t0, 3)
    g = tokens_of(gnu_text)
    m = tokens_of(r.text)
    res["gnu_tokens"] = len(g)
    res["mine_tokens"] = len(m)
    res["text_identical"] = gnu_text == r.text
    first = None
    for i in range(min(len(g), len(m))):
        if g[i][0] != m[i][0]:
            first = i
            break
    if first is None and len(g) != len(m):
        first = min(len(g), len(m))
    res["ok"] = first is None
    if first is not None:
        res["first"] = first
        res["where"] = "%s:%s" % (g[first][1], g[first][2]) if first < len(g) else "(end of GNU output)"
        res["gnu_ctx"] = [t[0] for t in g[max(0, first - 5):first + 6]]
        res["mine_ctx"] = [t[0] for t in m[max(0, first - 5):first + 6]]
        res["mine_where"] = "%s:%s" % (m[first][1], m[first][2]) if first < len(m) else "(end of our output)"
    else:
        diff = [(i, g[i], m[i]) for i in range(len(g)) if g[i][1:] != m[i][1:]]
        res["line_diffs"] = len(diff)
        res["line_examples"] = [{"token": x[1][0], "index": x[0], "gnu": "%s:%s" % x[1][1:],
                                 "mine": "%s:%s" % x[2][1:]} for x in diff[:examples]]
    # API self-check: offsets point at the tokens, one per token
    bad = sum(1 for t, o in zip(r.tokens, r.offsets) if r.text[o:o + len(t.text)] != t.text)
    res["offset_errors"] = bad + abs(len(r.tokens) - len(r.offsets))
    # diagnostics (warnings / errors; notes excluded)
    sysroot = os.path.normcase(str(TARGET / "sysroot"))

    def spell(path):
        if path is None:
            return None
        if path.startswith("<"):
            return path
        if os.path.normcase(path).startswith(sysroot):
            return "/" + path[len(sysroot) + 1:].replace("\\", "/")
        return fetch.to_wsl(path)
    mine_d = collections.Counter((spell(d.file), d.line, "error" if d.severity == "error" else "warning",
                                  d.message) for d in r.diagnostics if d.severity != "note")
    gnu_d = collections.Counter((fl, ln, "error" if sev != "warning" else "warning", msg)
                                for fl, ln, sev, msg in gnu_diagnostics(stderr))
    res["diag_mine_only"] = [list(k) for k in (mine_d - gnu_d).elements()]
    res["diag_gnu_only"] = [list(k) for k in (gnu_d - mine_d).elements()]
    res["notes"] = [str(d) for d in r.diagnostics if d.severity == "note"][:5]
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus", action="append", help="only these corpora")
    ap.add_argument("--file", action="append", help="only files whose path contains this text")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--no-refresh", action="store_true", help="do not regenerate the GNU .i files")
    ap.add_argument("--examples", type=int, default=3, help="line-attribution examples per file")
    ap.add_argument("--json", type=Path, help="write the per-file results here")
    args = ap.parse_args(argv)
    fetch = _fetch()
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))
    jobs = []
    for name, corpus in manifest["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        for f in corpus["files"]:
            if f not in report["files"]:
                continue          # GNU cpp cannot preprocess it either
            if args.file and not any(s in f for s in args.file):
                continue
            stored = report["files"][f]
            key = name + "__" + fetch.rel_of(corpus, f).replace("/", "__")
            jobs.append((name, corpus, f, stored, key, not args.no_refresh, args.examples))
    t0 = time.time()
    # Big files first so that they do not end up alone at the tail.
    jobs.sort(key=lambda j: -os.path.getsize(j[2]))
    with cf.ProcessPoolExecutor(args.jobs) as ex:
        results = list(ex.map(check_one, jobs))
    elapsed = time.time() - t0
    order = {n: i for i, n in enumerate(manifest["corpora"])}
    results.sort(key=lambda r: (order[r["corpus"]], r["file"]))
    per = collections.OrderedDict()
    for r in results:
        s = per.setdefault(r["corpus"], collections.Counter())
        s["files"] += 1
        s["match"] += bool(r.get("ok"))
        s["mismatch"] += not r.get("ok")
        s["gnu_tokens"] += r.get("gnu_tokens", 0)
        s["text_identical"] += bool(r.get("text_identical"))
        s["line_diff_tokens"] += r.get("line_diffs", 0)
        s["line_diff_files"] += bool(r.get("line_diffs"))
        s["refresh_rewritten"] += r.get("refresh") == "rewritten"
        s["refresh_same"] += r.get("refresh") == "same"
        s["offset_errors"] += r.get("offset_errors", 0)
        s["diag_mine_only"] += len(r.get("diag_mine_only", []))
        s["diag_gnu_only"] += len(r.get("diag_gnu_only", []))
    print("%-30s %5s %6s %8s %11s %9s %10s %9s %8s %9s %9s" % (
        "corpus", "files", "match", "mismatch", "gnu_tokens", "text_same", "line_diff", "refreshed", "offsets",
        "diag_mine", "diag_gnu"))
    total = collections.Counter()
    for name, s in per.items():
        total.update(s)
        print("%-30s %5d %6d %8d %11d %9d %4d/%-5d %9s %8d %9d %9d" % (
            name, s["files"], s["match"], s["mismatch"], s["gnu_tokens"], s["text_identical"],
            s["line_diff_files"], s["line_diff_tokens"],
            "%d/%d" % (s["refresh_rewritten"], s["refresh_same"] + s["refresh_rewritten"]),
            s["offset_errors"], s["diag_mine_only"], s["diag_gnu_only"]))
    print("%-30s %5d %6d %8d %11d %9d %4d/%-5d %9s %8d %9d %9d" % (
        "TOTAL", total["files"], total["match"], total["mismatch"], total["gnu_tokens"], total["text_identical"],
        total["line_diff_files"], total["line_diff_tokens"],
        "%d/%d" % (total["refresh_rewritten"], total["refresh_same"] + total["refresh_rewritten"]),
        total["offset_errors"], total["diag_mine_only"], total["diag_gnu_only"]))
    print("(refreshed = GNU .i rewritten because stale / regenerated; line_diff = files/tokens whose (file, line)"
          " differs; offsets = API offset errors)")
    for r in results:
        if not r.get("ok"):
            print("\nMISMATCH [%s] %s" % (r["corpus"], r["file"]))
            if "error" in r:
                print("   error:", r["error"])
                continue
            print("   first difference at token #%d, GNU %s / ours %s" % (r["first"], r["where"], r["mine_where"]))
            print("   GNU :", " ".join(r["gnu_ctx"]))
            print("   ours:", " ".join(r["mine_ctx"]))
    shown = 0
    for r in results:
        if r.get("line_diffs"):
            if shown == 0:
                print("\nLine attribution differences (token spelling equal):")
            shown += 1
            print("   [%s] %s: %d tokens, e.g. %s" % (r["corpus"], r["file"], r["line_diffs"],
                                                      "; ".join("%r gnu %s ours %s" % (e["token"], e["gnu"], e["mine"])
                                                                for e in r["line_examples"])))
    dm = collections.Counter()
    dg = collections.Counter()
    for r in results:
        for d in r.get("diag_mine_only", []):
            dm[re.sub(r'"[^"]*"', '"…"', d[3])] += 1
        for d in r.get("diag_gnu_only", []):
            dg[re.sub(r'"[^"]*"', '"…"', d[3])] += 1
    print("\nDiagnostics only from ours: %d" % sum(dm.values()))
    for k, v in dm.most_common(15):
        print("   %5d  %s" % (v, k))
    print("Diagnostics only from GNU cpp: %d" % sum(dg.values()))
    for k, v in dg.most_common(15):
        print("   %5d  %s" % (v, k))
    secs = [(r.get("mine_seconds", 0), r.get("gnu_seconds"), r["file"]) for r in results]
    secs.sort(reverse=True)
    print("\nSlowest (ours s / GNU s incl. WSL start):")
    for a, b, f in secs[:6]:
        print("   %7.2f  %7s  %s" % (a, "-" if b is None else "%.2f" % b, f))
    print("seconds: %.1f (jobs=%d)" % (elapsed, args.jobs))
    if args.json:
        args.json.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return 1 if total["mismatch"] else 0


if __name__ == "__main__":
    sys.exit(main())
