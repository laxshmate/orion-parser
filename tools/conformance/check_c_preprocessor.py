"""Compare the Python C preprocessor (orionparser.languages.c.cpp) with GNU cpp on the C corpus.

    PYTHONUTF8=1 python tools/conformance/check_c_preprocessor.py [--jobs 3] [--corpus NAME] [--file SUBSTR]
                                                                [--no-refresh] [--examples N] [--tokens-only]
    PYTHONUTF8=1 python tools/conformance/check_c_preprocessor.py --cases [--regenerate] [--no-gnu]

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
(3) the whole printed text, with the same placeholders, must be equal; (4) the diagnostics (file, line,
error|warning, message; notes excluded) must be the same multiset.

Exit status 1 when any file has a token sequence, a (file, line) attribution, the normalized text or the
diagnostics different from GNU cpp (``--tokens-only``: the token sequence alone, the old rule).

``--cases``: the fixed regression cases of tests/conformance/c_pp_cases/ (the auditor's pp/ files, the
43 headers x 7 configurations, the hdr9 headers whose names differ only in case), see :func:`run_cases`.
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
if os.environ.get("ORION_C_CHECK_TARGET"):       # --target (corpus mode): a folder or builtin:<name>
    _spec = os.environ["ORION_C_CHECK_TARGET"]
    if _spec.startswith("builtin:"):
        from orionparser.languages.c.targets import builtin_target
        TARGET = builtin_target(_spec)
    else:
        TARGET = Path(_spec)
CHECK_DIR = ROOT / "target" / "pp_check"   # GNU stderr per file (the only place this tool writes besides pp/)

_MARKER = re.compile(r'# (\d+) "((?:[^"\\]|\\.)*)"((?: \d)*)$')
_DATE_TEXT = re.compile(r'"(?:[A-Z][a-z]{2} [ 0-9]\d \d{4}|\d\d:\d\d:\d\d|[A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-9]\d '
                        r'\d\d:\d\d:\d\d \d{4}|\?\?\? \?\? \?\?\?\?|\?\?:\?\?:\?\?)"')


def normalized_text(text):
    """The printed text with the values of __DATE__ / __TIME__ / __TIMESTAMP__ replaced."""
    return _DATE_TEXT.sub('"<date/time>"', text)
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


def _after_preamble(text, path, fetch):
    """In a root made by ``fetch_c_corpus.py derive`` GNU cpp reads the target's macros from ``-include predef.h``,
    which prints its own line markers before the main file; ours defines them internally.  Compared from the
    main file's first marker on (every other root: the whole text)."""
    if not (ROOT / "predef.h").is_file():
        return text
    marker = '# 1 "%s"' % fetch.to_wsl(path)
    start = text.find(chr(10) + marker)
    return text if start < 0 else text[start + 1:]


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
    # a built-in target is given to GNU cpp as -isystem <package folder>/sysroot/usr/include: its file names are
    # spelled as the target's own /usr/include (what ours prints)
    host = fetch.to_wsl(str(TARGET / "sysroot"))
    gnu_text, stderr = gnu_text.replace(host, ""), stderr.replace(host, "")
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
    res["text_identical"] = normalized_text(_after_preamble(gnu_text, f, fetch)) ==         normalized_text(_after_preamble(r.text, f, fetch))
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
    ap.add_argument("--tokens-only", action="store_true", help="exit status from the token sequences alone")
    ap.add_argument("--cases", action="store_true", help="check tests/conformance/c_pp_cases instead of the corpus")
    ap.add_argument("--cases-dir", type=Path, default=CASES_DIR, help="(with --cases) the cases folder")
    ap.add_argument("--regenerate", action="store_true", help="(with --cases) rewrite expected/ from GNU cpp")
    ap.add_argument("--no-gnu", action="store_true", help="(with --cases) compare with expected/ only")
    ap.add_argument("--target", help="the target profile, a folder or builtin:<name> (default: the corpus one); "
                                     "for the corpus run it is also exported to the workers")
    args = ap.parse_args(argv)
    global TARGET
    if args.target:
        os.environ["ORION_C_CHECK_TARGET"] = args.target
        if args.target.startswith("builtin:"):
            from orionparser.languages.c.targets import builtin_target
            args.target = builtin_target(args.target)
        args.target = Path(args.target)
        TARGET = args.target
    if args.cases:
        return cases_main(args)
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
    text_diff = [r["file"] for r in results if r.get("ok") and not r.get("text_identical")]
    diag_diff = [r["file"] for r in results if r.get("diag_mine_only") or r.get("diag_gnu_only")]
    print("\nexit status: token sequences %d, (file, line) %d files, normalized text %d files, diagnostics %d files"
          % (total["mismatch"], total["line_diff_files"], len(text_diff), len(diag_diff)))
    for f in text_diff[:10]:
        print("   text differs:", f)
    if args.tokens_only:
        return 1 if total["mismatch"] else 0
    return 1 if (total["mismatch"] or total["line_diff_files"] or text_diff or diag_diff) else 0


# ---------------------------------------------------------------------------------------------------------
# --cases: tests/conformance/c_pp_cases
CASES_DIR = REPO / "tests" / "conformance" / "c_pp_cases"
SPOOF = ["-D__GNUC__=4", "-D__GNUC_MINOR__=2", "-D__GNUC_PATCHLEVEL__=1"]
HEADERS = ("stdatomic tgmath complex threads stdalign stdnoreturn uchar wchar wctype fenv inttypes iso646 setjmp "
           "signal locale time math float limits stdarg stddef stdbool stdint assert ctype errno string stdlib stdio "
           "unistd pthread sys/socket netinet/in sys/stat fcntl dirent regex termios sys/mman poll semaphore "
           "linux/input sys/epoll").split()
CONFIGS = {"plain": [], "gnu": ["-D_GNU_SOURCE"], "posix": ["-D_POSIX_C_SOURCE=200809L"],
           "default_ndebug": ["-D_DEFAULT_SOURCE", "-DNDEBUG"], "fortify": ["-D_FORTIFY_SOURCE=2", "-D__OPTIMIZE__"],
           "nospoof": ["-nospoof"],
           "nospoof_gnu_fortify": ["-nospoof", "-D_GNU_SOURCE", "-D_FORTIFY_SOURCE=2", "-D__OPTIMIZE__",
                                   "-D__STRICT_ANSI__"]}
STDS = ["c89", "c90", "ansi", "iso9899:199409", "c99", "c11", "c17", "c18", "c2x", "gnu89", "gnu99", "gnu11",
        "gnu17", "gnu2x"]
# dirs/m1.c: the include search chains (-iquote / -I / -isystem / -idirafter, duplicates, #include_next)
DIR_VARIANTS = [["-iquote", "q", "-I", "i", "-isystem", "s", "-idirafter", "after"],
                ["-I", "i", "-iquote", "q", "-idirafter", "after", "-I", "q"],
                ["-idirafter", "after", "-isystem", "after", "-iquote", "i"],
                ["-I", "after", "-idirafter", "i"]]
FULL_TOKENS = 300          # expected/ keeps the whole token list up to this many tokens (else count + sha256)
_GNU_LINE = re.compile(r"^(.*?):(-?\d+)(?::(\d+))?: (warning|error|fatal error): (.*)$")
_GNU_NOPOS = re.compile(r"^(cpp|cc1|<command-line>): (warning|error|fatal error): (.*)$")


def case_list(root):
    """[(key, file relative to root, extra flags)]: pp/*.c (flags from their first line), hdr x configs, hdr9,
    std/*.c x every -std= x {plain, -pedantic}, dirs/m1.c x DIR_VARIANTS."""
    out = []
    for f in sorted((root / "pp").iterdir()):
        if f.name.endswith((".c", ".c.in")):
            out.append(("pp/" + f.name.removesuffix(".in"), "pp/" + f.name.removesuffix(".in"), None))
    for h in HEADERS:
        for c, flags in CONFIGS.items():
            out.append(("hdr/%s|%s" % (h, c), "hdr/%s.c" % h.replace("/", "_"), list(flags)))
    for f in sorted((root / "hdr9").glob("*.c")):
        out.append(("hdr9/" + f.name, "hdr9/" + f.name, []))
    for f in sorted((root / "std").glob("*.c")):
        for std in STDS:
            flag = "-ansi" if std == "ansi" else "-std=" + std
            out.append(("std/%s|%s" % (f.name, std), "std/" + f.name, ["-nospoof", flag]))
            out.append(("std/%s|%s -pedantic" % (f.name, std), "std/" + f.name, ["-nospoof", flag, "-pedantic"]))
    if (root / "dirs" / "m1.c").exists():
        for flags in DIR_VARIANTS:
            out.append(("dirs/m1.c|" + " ".join(flags), "dirs/m1.c", list(flags)))
    return out


def instantiate(src, dst):
    """Copy the cases to ``dst`` (a scratch folder) and fill in the *.c.in templates (absolute paths)."""
    import shutil
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("expected", ".gitattributes", "*.md"))
    win = str(dst / "pp").replace("\\", "/")
    for t in dst.rglob("*.c.in"):
        text = t.read_text(encoding="utf-8").replace("@ROOT_WIN@", win).replace("@ROOT_MNT@", _wsl(win))
        t.with_suffix("").write_text(text, encoding="utf-8", newline="\n")
        t.unlink()


def _wsl(path):
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m else p


def parse_flags(path, extra):
    """-> dict of the run's options (from ``// FLAGS:`` of the file, or ``extra``)."""
    import shlex
    if extra is None:
        first = path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
        m = re.match(r"\s*//\s*FLAGS:(.*)", first)
        extra = shlex.split(m.group(1)) if m else []
    o = {"std": "c17", "spoof": True, "pedantic": False, "I": [], "iquote": [], "isystem": [], "idirafter": [], "include": [],
         "imacros": [], "opts": []}
    it = iter(extra)
    base = path.parent
    for f in it:
        if f == "-nospoof":
            o["spoof"] = False
        elif f == "-pedantic":
            o["pedantic"] = True
        elif f == "-ansi":
            o["std"] = "c89"
        elif f.startswith("-std="):
            o["std"] = f[5:]
        elif f in ("-I", "-iquote", "-isystem", "-idirafter", "-include", "-imacros"):
            o[f[1:]].append(str((base / next(it)).resolve()))
        elif f.startswith("-I"):
            o["I"].append(str((base / f[2:]).resolve()))
        elif f.startswith(("-D", "-U")):
            o["opts"].append((f[1], f[2:]))
        else:
            raise ValueError("unsupported flag %r in %s" % (f, path))
    return o


def _norm_file(name, root_mnt):
    if name and name.startswith(root_mnt + "/"):
        return "<root>" + name[len(root_mnt):]
    return name


def _norm_text(text, root):
    """The scratch folder of the run inside a spelling or a message (__FILE__, a path) -> <root>."""
    win = str(root).replace(chr(92), "/")
    return text.replace(_wsl(win), "<root>").replace(win, "<root>")


def run_ours(path, o, profile, root):
    """Our preprocessor (strict=False, posix-mnt) -> {"tokens", "diagnostics", "error"}."""
    from orionparser.languages.c.cpp import Preprocessor
    root_mnt = _wsl(root)
    spoof = [("D", d[2:]) for d in SPOOF] if o["spoof"] else []
    pp = Preprocessor(profile=profile, include_dirs=o["I"], options=spoof + o["opts"], forced_includes=o["include"],
                      system_dirs=o["isystem"], quote_dirs=o["iquote"], after_dirs=o["idirafter"],
                      imacros=o["imacros"], path_style="posix-mnt", strict=False, std=o["std"], pedantic=o["pedantic"])
    try:
        r = pp.preprocess(path)
    except Exception as error:          # a crash is a difference
        return {"tokens": [], "diagnostics": [], "error": "%s: %s" % (type(error).__name__, error)}
    sysroot = os.path.normcase(profile.sysroot or "\0")

    def spell(p):
        if p is None or p.startswith("<"):
            return p
        if os.path.normcase(p).startswith(sysroot):
            return "/" + p[len(sysroot) + 1:].replace("\\", "/")
        return _norm_file(_wsl(p) if re.match(r"^[A-Za-z]:", p) else p, root_mnt)
    diags = []
    for d in r.diagnostics:
        if d.severity == "note":
            continue
        cmd = d.file == "<command-line>"
        diags.append([spell(d.file), 0 if cmd else d.line, 0 if cmd else (d.display_col or d.col),
                      "error" if d.severity == "error" else "warning", _norm_text(d.message, root), bool(d.fatal)])
    toks = [[_norm_text(t, root), _norm_file(f, root_mnt), ln] for t, f, ln in tokens_of(r.text)]
    return {"tokens": toks, "diagnostics": diags, "error": None}


def run_gnu(path, o, root):
    """GNU cpp in WSL -> {"tokens", "diagnostics", "rc"}."""
    root_mnt = _wsl(root)
    cmd = ["wsl", "-e", "cpp", "-E", "-std=" + o["std"]] + (SPOOF if o["spoof"] else []) + (
        ["-pedantic"] if o["pedantic"] else [])
    for d in o["iquote"]:
        cmd += ["-iquote", _wsl(d)]
    for d in o["I"]:
        cmd += ["-I", _wsl(d)]
    for d in o["isystem"]:
        cmd += ["-isystem", _wsl(d)]
    for d in o["idirafter"]:
        cmd += ["-idirafter", _wsl(d)]
    for kind, value in o["opts"]:
        cmd.append("-" + kind + value)
    for f in o["imacros"]:
        cmd += ["-imacros", _wsl(f)]
    for f in o["include"]:
        cmd += ["-include", _wsl(f)]
    g = subprocess.run(cmd + [_wsl(path)], capture_output=True)
    diags = []
    for line in g.stderr.decode("utf-8", "surrogateescape").splitlines():
        m = _GNU_LINE.match(line)
        n = _GNU_NOPOS.match(line)
        if n:
            cmdline = n.group(1) == "<command-line>"
            diags.append(["<command-line>" if cmdline else None, 0, 0, "error" if "error" in n.group(2) else "warning",
                          _norm_text(re.sub(r" \[-W[^\]]*\]$", "", n.group(3).strip()), root),
                          n.group(2) == "fatal error"])
        elif m:
            diags.append([_norm_file(m.group(1), root_mnt), int(m.group(2)), int(m.group(3) or 0),
                          "error" if "error" in m.group(4) else "warning",
                          _norm_text(re.sub(r" \[-W[^\]]*\]$", "", m.group(5).strip()), root),
                          m.group(4) == "fatal error"])
    toks = [[_norm_text(t, root), _norm_file(f, root_mnt), ln]
            for t, f, ln in tokens_of(g.stdout.decode("utf-8", "surrogateescape"))]
    return {"tokens": toks, "diagnostics": diags, "rc": g.returncode}


def _bytes_shown(text):
    if not isinstance(text, str) or not any("\udc80" <= c <= "\udcff" for c in text):
        return text
    return "".join("<0x%02X>" % (ord(c) - 0xDC00) if "\udc80" <= c <= "\udcff" else c for c in text)


def summary(run, full=True):
    """What expected/ keeps of a run (the token list itself only with ``full`` and up to FULL_TOKENS)."""
    import hashlib
    # (a byte that is not UTF-8 - a Latin-1 file, audit8 R15 - is a surrogate escape in both sides' text: written
    # <0xNN> so that the hash and expected.json take any bytes)
    toks = [[_bytes_shown(t[0])] + list(t[1:]) for t in run["tokens"]]
    out = {"count": len(toks), "sha256": hashlib.sha256(json.dumps(toks, ensure_ascii=False).encode()).hexdigest(),
           "diagnostics": sorted(([_bytes_shown(x) for x in d] for d in run["diagnostics"]), key=lambda d: json.dumps(d))}
    if full and len(toks) <= FULL_TOKENS:
        out["tokens"] = toks
    if "rc" in run:
        out["gnu_rc"] = run["rc"]
    return out


def _diag_key(d):
    return tuple(d[:5])


def compare(ref, ours):
    """Differences between a reference summary (expected/ or a GNU run) and ours: [text]."""
    out = []
    mine = summary(ours)
    if ours.get("error"):
        out.append("ours crashed: " + ours["error"])
    if mine["sha256"] != ref["sha256"]:
        if "tokens" in ref:
            a, b = ref["tokens"], mine.get("tokens") or summary(ours, True).get("tokens") or ours["tokens"]
            k = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
            same_spelling = [t[0] for t in a] == [t[0] for t in b]
            what = "(file, line)" if same_spelling else "tokens"
            out.append("%s differ at #%d: expected %s, ours %s" % (what, k, a[k] if k < len(a) else None,
                                                                   b[k] if k < len(b) else None))
        else:
            out.append("tokens differ (expected %d tokens sha %s.., ours %d sha %s..)" % (
                ref["count"], ref["sha256"][:10], mine["count"], mine["sha256"][:10]))
    exp = collections.Counter(_diag_key(d) for d in ref["diagnostics"])
    # GCC prints the fatal error of #pragma GCC dependency without a place ("cc1: fatal error: ..."): our fatal
    # error with the same message is compared without its place
    mine_list = [list(d) for d in mine["diagnostics"]]
    for d in ref["diagnostics"]:
        if d[0] is None and d[5]:
            for m in mine_list:
                if m[4] == d[4] and m[5] and m[0] is not None:
                    m[0], m[1], m[2] = None, 0, 0
                    break
    got = collections.Counter(_diag_key(d) for d in mine_list)
    if exp != got:
        out.append("diagnostics: expected only %s; ours only %s" % (list((exp - got).elements())[:4],
                                                                    list((got - exp).elements())[:4]))
    return out


def _case_job(job):
    key, rel, extra, root, target, use_gnu, expected = job
    sys.path.insert(0, str(REPO / "src"))
    from orionparser.languages.c.cpp import TargetProfile
    profile = _profiles.get(target) or _profiles.setdefault(target, TargetProfile.load(target))
    path = Path(root) / rel
    o = parse_flags(path, extra)
    ours = run_ours(path, o, profile, root)
    res = {"key": key, "vs_expected": None, "vs_gnu": None, "gnu": None}
    if expected is not None:
        res["vs_expected"] = compare(expected, ours)
    if use_gnu:
        g = run_gnu(path, o, root)
        res["gnu"] = summary(g, full=key.startswith(("pp/", "std/", "dirs/")))
        res["vs_gnu"] = compare(res["gnu"], ours)
    return res


_profiles = {}


def gnu_available():
    try:
        return subprocess.run(["wsl", "-e", "cpp", "--version"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def default_cases_target():
    """The target profile the expected files were made with (gnu-11.4-glibc-2.35): ORION_C_TARGET, the
    corpus one, else the default targets folder; None if there is none."""
    candidates = [os.environ.get("ORION_C_TARGET"), str(TARGET)]
    sys.path.insert(0, str(REPO / "src"))
    from orionparser.languages.c.targets import default_targets_dir
    candidates.append(str(default_targets_dir() / "gnu-11.4-glibc-2.35"))
    for c in candidates:
        if c and (Path(c) / "profile.json").is_file():
            return Path(c)
    return None


def run_cases(cases_dir=CASES_DIR, target=None, use_gnu=None, jobs=3, regenerate=False, keys=None):
    """Check every case.  -> (results by key, used_gnu).  Each result: ``vs_expected`` / ``vs_gnu`` = list of
    differences (empty = same; None = not compared)."""
    import tempfile
    target = Path(target) if target is not None else default_cases_target()
    if target is None:
        raise FileNotFoundError("no gnu-11.4-glibc-2.35 target profile (make one with make_c_target.py)")
    if use_gnu is None:
        use_gnu = gnu_available()
    if regenerate and not use_gnu:
        raise RuntimeError("--regenerate needs GNU cpp (wsl -e cpp)")
    expected_file = Path(cases_dir) / "expected" / "expected.json"
    expected = {} if regenerate or not expected_file.exists() else json.loads(expected_file.read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(prefix="orion_pp_cases_"))
    root = tmp / "c_pp_cases"
    instantiate(Path(cases_dir), root)
    todo = [(k, rel, extra, str(root), str(target), use_gnu, expected.get(k))
            for k, rel, extra in case_list(root) if keys is None or k in keys]
    try:
        if jobs > 1:
            with cf.ProcessPoolExecutor(jobs) as ex:
                results = list(ex.map(_case_job, todo, chunksize=4))
        else:
            results = [_case_job(j) for j in todo]
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    out = {r["key"]: r for r in results}
    if regenerate:
        lines = ["%s: %s" % (json.dumps(k), json.dumps(r["gnu"], ensure_ascii=False, separators=(",", ":")))
                 for k, r in sorted(out.items())]
        expected_file.parent.mkdir(parents=True, exist_ok=True)
        expected_file.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")
    return out, use_gnu


def cases_main(args):
    t0 = time.time()
    out, used_gnu = run_cases(args.cases_dir, args.target, False if args.no_gnu else None, args.jobs, args.regenerate)
    groups = collections.OrderedDict()
    for key, r in out.items():
        g = groups.setdefault(key.split("/")[0], collections.Counter())
        g["runs"] += 1
        g["expected_same"] += r["vs_expected"] == []
        g["expected_missing"] += r["vs_expected"] is None
        g["gnu_same"] += r["vs_gnu"] == []
    print("cases: %s  (GNU cpp %s; target %s)" % (args.cases_dir, "used" if used_gnu else "not available: expected/ only",
                                                 args.target or default_cases_target()))
    print("%-6s %5s %14s %10s" % ("group", "runs", "vs expected/", "vs GNU"))
    bad = 0
    for name, g in groups.items():
        print("%-6s %5d %9d/%-4d %5s" % (name, g["runs"], g["expected_same"], g["runs"],
                                         "%d/%d" % (g["gnu_same"], g["runs"]) if used_gnu else "-"))
    for key, r in out.items():
        diffs = []
        if r["vs_expected"]:
            diffs += ["expected/: " + d for d in r["vs_expected"]]
        if r["vs_expected"] is None and not args.regenerate:
            diffs.append("expected/: no entry (run --cases --regenerate)")
        if r["vs_gnu"]:
            diffs += ["GNU cpp: " + d for d in r["vs_gnu"]]
        if diffs:
            bad += 1
            print("DIFF", key)
            for d in diffs:
                print("   ", d[:400])
    if args.regenerate:
        print("expected/expected.json written (%d runs)" % len(out))
    print("runs %d, with a difference %d; seconds %.1f" % (len(out), bad, time.time() - t0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
