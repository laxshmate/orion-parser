"""Check the tolerant mode of the C analysis (docs/specs/c-property-graph-spec.md §13).

    PYTHONUTF8=1 python tools/conformance/check_c_recovery.py [--check R1 R2 R3 R4 R5] [--work DIR]
                                                              [--seed N] [--count N] [--show 20]

The corpus is the one of check_c_graph.py (``<corpus root>/manifest.json``: zlib, Lua, c-testsuite and the
Tri-View samples); the files are analyzed from the ``.c`` with the built-in preprocessor.  Broken copies are
written only into the work folder (default ``C:/tmp/orion-recovery``: a mirror of the corpus folders, so the
IDs of the original and of the broken file are the same); nothing in the corpus is touched.  Each check appends
one JSON line per case to ``<work>/<check>.jsonl`` and skips the cases already there when it is started again
(the cases are generated from ``--seed``, so a restart sees the same ones).  Analyses run one after another in
this process.

  R1  every file Clang accepts (the oracle files of check_c_graph.py): the tolerant graph is the strict graph —
      every node with all its attributes and every edge — and has no errors.
  R2  locality: one balanced breakage inside the body of one function (12 kinds: a token deleted, a ``;``
      deleted, a stray character / ``else`` / ``case 1:`` / ``goto`` / ``int`` inserted, an operand missing, the
      tail of an expression cut, two tokens swapped, a token doubled, an identifier turned into a keyword; the
      line count and the columns of the other lines do not change).  Per case: no exception, an error range
      that contains the breakage (when the strict analysis rejects the file), every node and edge outside
      the broken function equal to the unbroken file's (edges into the function from outside too), the
      function itself still there with its signature and callers.  Reported besides: how many of the other
      statements of the function keep their cfg node.
  R3  broken nesting: a ``}`` / ``)`` / ``{`` / ``(`` deleted, a ``}`` / ``)`` inserted, the file cut after
      any token.  Per case: no exception, inside the time limit, every node wholly before the breakage equal
      to the unbroken file's, and every function Clang recovers after the breakage (``clang -fsyntax-only
      -Xclang -ast-dump=json`` on the same preprocessed text; name and line) is found by Orion too.
  R4  unknown types: every ``#include <…>`` of the system headers is blanked in a copy of zlib and of the
      Tri-View samples; the list of defined functions must be the unbroken file's.
  R5  half-typed files: every prefix (one token more each time) of small files: no exception, inside the
      time limit.

The last line of each check is ``R<n>: …`` with the counts; the exit code is 1 if any check has a failure.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import random
import re
import shutil
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
os.environ.setdefault("ORION_C_TARGET", str(TARGET))
GCC_OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]    # fetch_c_corpus.CPP_FLAGS
CORPORA = ("zlib", "lua", "c-testsuite", "vscode-triview-samples")
TIME_FLOOR = 30.0
TIME_FACTOR = 20
CATEGORY = {"statement", "block", "body", "declaration", "token"}


# -- corpus -------------------------------------------------------------------------------------------------
def load_manifest():
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


def accepted_files(manifest, names=CORPORA):
    """[(corpus name, corpus, file)] of the files Clang accepts (check_c_graph.py's oracle files)."""
    found = []
    for name in names:
        corpus = manifest["corpora"].get(name)
        if corpus is None:
            continue
        for file in corpus["files"]:
            rel = os.path.relpath(file, corpus["root"]).replace("\\", "/")
            oracle = ROOT / "oracle" / name / (rel[:-2] + ".json")
            if not oracle.is_file():
                continue
            if json.loads(oracle.read_text(encoding="utf-8")).get("accepted"):
                found.append((name, corpus, file))
    return found


class Mirror:
    """A copy of the corpus folders in the work folder; ``path(file)`` is where a corpus file lives there."""

    def __init__(self, work, manifest):
        self.work = Path(work)
        self.manifest = manifest
        self.mirror = self.work / "mirror"

    def prepare(self, names=CORPORA):
        for name in names:
            corpus = self.manifest["corpora"].get(name)
            if corpus is None:
                continue
            target = self.mirror / name
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(corpus["root"], target, ignore=shutil.ignore_patterns(".git"))
                continue
            # a run that was killed may have left a broken file behind: every file is made equal to the corpus's
            repaired = 0
            for source in Path(corpus["root"]).rglob("*"):
                if source.is_file() and ".git" not in source.parts:
                    copy = target / source.relative_to(corpus["root"])
                    if not copy.is_file() or copy.read_bytes() != source.read_bytes():
                        copy.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(source, copy)
                        repaired += 1
            if repaired:
                print(f"mirror {name}: {repaired} files restored from the corpus", flush=True)

    def path(self, name, file):
        corpus = self.manifest["corpora"][name]
        return self.mirror / name / os.path.relpath(file, corpus["root"])

    def options(self, name):
        corpus = self.manifest["corpora"][name]
        include_dirs = [str(self.mirror / name / os.path.relpath(d, corpus["root"])) for d in corpus["include_dirs"]
                        if os.path.commonpath([d, corpus["root"]]) == os.path.normpath(corpus["root"])
                        or d.replace("\\", "/").startswith(corpus["root"].replace("\\", "/"))]
        include_dirs += [d for d in corpus["include_dirs"] if not d.replace("\\", "/").startswith(
            corpus["root"].replace("\\", "/"))]
        return {"include_dirs": include_dirs, "defines": GCC_OVERRIDE + list(corpus["defines"]),
                "undefines": [d.split("=")[0] for d in GCC_OVERRIDE], "root": str(self.mirror / name)}


def analyze(path, options, tolerant, keep_unit=False):
    """(graph, unit-or-None, seconds): the file through analyze_c_unit and build_c_graph."""
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.languages.c.source_map import analyze_c_unit
    started = time.perf_counter()
    unit = analyze_c_unit(path, include_dirs=options["include_dirs"], defines=options["defines"],
                          undefines=options["undefines"], root=options["root"], tolerant=tolerant)
    graph = build_c_graph(unit, root=options["root"])
    return graph, unit if keep_unit else None, time.perf_counter() - started


def slurp(path):
    """The text of a file as it is (CR LF kept)."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as stream:
        return stream.read()


# -- C tokens of the original text (for choosing breakages) --------------------------------------------------
_TOKEN = re.compile(r"""
    (?P<comment>/\*.*?\*/|//[^\n]*)
  | (?P<pp>^[ \t]*\#(?:[^\n\\]|\\\n|\\.)*)
  | (?P<string>(?:u8|[LuU])?"(?:[^"\\\n]|\\.)*")
  | (?P<char>(?:[LuU])?'(?:[^'\\\n]|\\.)*')
  | (?P<ident>[A-Za-z_]\w*)
  | (?P<number>\.?\d(?:[eEpP][+-]|[\w.])*)
  | (?P<punct>\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\#\#|[^\s\w])
""", re.X | re.S | re.M)


class Tok:
    __slots__ = ("kind", "start", "end", "text", "line", "col")

    def __init__(self, kind, start, end, text, line, col):
        self.kind, self.start, self.end, self.text, self.line, self.col = kind, start, end, text, line, col


def tokenize(text):
    """The code tokens of a C text (comments dropped; a preprocessor line is one token of kind ``pp``)."""
    tokens = []
    line_starts = [0] + [m.end() for m in re.finditer(r"\n", text)]
    from bisect import bisect_right
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup
        if kind == "comment":
            continue
        start = match.start()
        if kind == "pp":
            start = match.start() + (len(match.group()) - len(match.group().lstrip(" \t")))
        index = bisect_right(line_starts, start) - 1
        tokens.append(Tok(kind, start, match.end(), text[start:match.end()], index + 1, start - line_starts[index] + 1))
    return tokens


# -- breakages ----------------------------------------------------------------------------------------------
BRACKETS = set("{}()[]")
BODY_KINDS = ("delete_token", "delete_semicolon", "insert_char", "insert_else", "insert_operator",
              "cut_expression_tail", "swap_tokens", "double_token", "insert_type", "identifier_to_keyword",
              "insert_case", "insert_goto")
NESTING_KINDS = ("delete_close_brace", "delete_close_paren", "delete_open_brace", "delete_open_paren",
                 "insert_close_brace", "insert_close_paren", "truncate")


def _blank(text, start, end):
    """The text with [start, end) replaced by spaces (the columns of what follows do not change)."""
    return text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]


def apply_body(text, tokens, kind, i, rng_value):
    """The text broken by ``kind`` at token ``i`` and the site (line, col) of the breakage; None if impossible."""
    t = tokens[i]
    nxt = tokens[i + 1] if i + 1 < len(tokens) else None
    site = ((t.line, t.col), (t.line, t.col))        # (first, last) place of the breakage in the broken text
    # a deleted token leaves spaces: the breakage reaches up to the next token of its line
    reach = ((t.line, t.col), (t.line, nxt.col if nxt is not None and nxt.line == t.line else t.col + len(t.text)))
    if kind == "delete_token":
        if t.kind == "pp" or t.text in BRACKETS or t.text == ";":
            return None
        return _blank(text, t.start, t.end), reach
    if kind == "delete_semicolon":
        if t.text != ";":
            return None
        return _blank(text, t.start, t.end), reach
    if kind == "insert_char":
        if t.kind == "pp":
            return None
        return text[:t.start] + "@ " + text[t.start:], ((t.line, t.col), (t.line, t.col + 1))
    if kind == "insert_else":
        if t.kind == "pp":
            return None
        return text[:t.start] + "else " + text[t.start:], ((t.line, t.col), (t.line, t.col + 3))
    if kind == "insert_operator":
        if t.text != ";":
            return None
        return text[:t.start] + "+ " + text[t.start:], ((t.line, t.col), (t.line, t.col))
    if kind == "cut_expression_tail":
        if t.kind != "punct" or t.text in BRACKETS or t.text in (";", ",", ":", "?"):
            return None
        end = i
        depth = 0
        while end < len(tokens):
            u = tokens[end]
            if u.text in "([{" and u.kind == "punct":
                depth += 1
            elif u.text in ")]}" and u.kind == "punct":
                if depth == 0:
                    break
                depth -= 1
            elif u.text == ";" and depth == 0:
                break
            if u.kind == "pp":
                return None
            end += 1
        else:
            return None
        if end <= i + 1:
            return None
        # keep the delimiter; the tail from the operator up to it is blanked
        stop = tokens[end]
        return _blank(text, t.start, tokens[end - 1].end), (
            (t.line, t.col), (stop.line, stop.col if stop.line == t.line else t.col))
    if kind == "swap_tokens":
        if nxt is None or t.kind == "pp" or nxt.kind == "pp" or t.text in BRACKETS or nxt.text in BRACKETS \
                or t.text == nxt.text or t.line != nxt.line:
            return None
        return (text[:t.start] + nxt.text + text[t.end:nxt.start] + t.text + text[nxt.end:],
                ((t.line, t.col), (t.line, t.col + nxt.end - t.start - 1)))
    if kind == "double_token":
        if t.kind == "pp" or t.text in BRACKETS or t.text == ";" or t.kind in ("string", "char"):
            return None
        if t.text == "/" or t.text.startswith("/"):
            return None
        return text[:t.end] + " " + t.text + text[t.end:], ((t.line, t.col), (t.line, t.col + 2 * len(t.text)))
    if kind == "insert_type":
        if t.kind != "ident":
            return None
        return text[:t.start] + "int " + text[t.start:], ((t.line, t.col), (t.line, t.col + 2))
    if kind == "identifier_to_keyword":
        if t.kind != "ident":
            return None
        word = ("while", "return", "struct", "if")[rng_value % 4]
        return text[:t.start] + word + text[t.end:], ((t.line, t.col), (t.line, t.col + len(word) - 1))
    if kind == "insert_case":
        if t.kind == "pp" or i == 0 or tokens[i - 1].text not in (";", "{", "}"):
            return None
        return text[:t.start] + "case 1: " + text[t.start:], ((t.line, t.col), (t.line, t.col + 6))
    if kind == "insert_goto":
        if t.kind == "pp" or i == 0 or tokens[i - 1].text not in (";", "{", "}"):
            return None
        return text[:t.start] + "goto no_such_label; " + text[t.start:], ((t.line, t.col), (t.line, t.col + 18))
    raise ValueError(kind)


def apply_nesting(text, tokens, kind, i):
    t = tokens[i]
    site = ((t.line, t.col), (t.line, t.col))
    if t.kind == "pp":
        return None
    nxt = tokens[i + 1] if i + 1 < len(tokens) else None
    reach = ((t.line, t.col), (t.line, nxt.col if nxt is not None and nxt.line == t.line else t.col))
    if kind == "delete_close_brace":
        return (_blank(text, t.start, t.end), reach) if t.text == "}" else None
    if kind == "delete_close_paren":
        return (_blank(text, t.start, t.end), reach) if t.text == ")" else None
    if kind == "delete_open_brace":
        return (_blank(text, t.start, t.end), reach) if t.text == "{" else None
    if kind == "delete_open_paren":
        return (_blank(text, t.start, t.end), reach) if t.text == "(" else None
    if kind == "insert_close_brace":
        return text[:t.start] + "} " + text[t.start:], site
    if kind == "insert_close_paren":
        return text[:t.start] + ") " + text[t.start:], site
    if kind == "truncate":
        end = (t.line, t.col + len(t.text))
        return text[:t.end], (end, end)
    raise ValueError(kind)


# -- reading graphs ----------------------------------------------------------------------------------------
def definitions(g, main):
    """{(name, line)} of the functions defined in ``main`` (the line of the name, as Clang gives it)."""
    out = set()
    for _, d in g.nodes(data=True):
        if d["kind"] == "Func":
            for decl in d.get("decls", ()):
                if decl.get("is_definition") and decl["file"] == main:
                    out.add((d["name"], decl["line"]))
    return out


def main_key(g):
    return g.graph["main_file"]


def graph_diff(a, b, skip=lambda node, data: False, skip_edge=lambda u, v, d: False, fast=False,
               normalize=lambda data: data):
    """Differences of two graphs (node attributes, edges as a multiset), after dropping what ``skip`` says."""
    problems = []
    na = {n: d for n, d in a.nodes(data=True) if not skip(n, d)}
    nb = {n: d for n, d in b.nodes(data=True) if not skip(n, d)}
    # edges between two nodes of system headers (most of a graph) are compared by their number only
    system_a = {n for n, d in na.items() if d.get("in_system_header")} if fast else set()
    system_b = {n for n, d in nb.items() if d.get("in_system_header")} if fast else set()

    def clean(d):
        return normalize({k: v for k, v in d.items() if k not in ("path",)})
    for n, d in na.items():
        other = nb.get(n)
        if other is None:
            problems.append(("missing node", n))
            continue
        if clean(d) != clean(other):
            left, right = clean(d), clean(other)
            keys = sorted(k for k in set(left) | set(right) if left.get(k) != right.get(k))
            problems.append(("attributes differ", n, keys))
    for n in nb:
        if n not in na:
            problems.append(("extra node", n))
    def edge_key(u, v, d):
        return (u, v, json.dumps(d, sort_keys=True, default=str))
    system_edges_a = sum(1 for u, v, d in a.edges(data=True) if u in system_a and v in system_a)
    system_edges_b = sum(1 for u, v, d in b.edges(data=True) if u in system_b and v in system_b)
    if system_edges_a != system_edges_b:
        problems.append(("system header edges differ", str(system_edges_a), str(system_edges_b)))
    ea = Counter(edge_key(u, v, d) for u, v, d in a.edges(data=True)
                 if u in na and v in na and not (u in system_a and v in system_a) and not skip_edge(u, v, d))
    eb = Counter(edge_key(u, v, d) for u, v, d in b.edges(data=True)
                 if u in nb and v in nb and not (u in system_b and v in system_b) and not skip_edge(u, v, d))
    for key, count in (ea - eb).items():
        problems.append(("missing edge", key[0], key[1], key[2][:80]))
    for key, count in (eb - ea).items():
        problems.append(("extra edge", key[0], key[1], key[2][:80]))
    return problems


def validate(g):
    from orionparser.graph.c_builder import validate_graph
    return validate_graph(g)


# -- result files -------------------------------------------------------------------------------------------
class Log:
    """One JSON line per finished case; a restart skips what is in the file."""

    def __init__(self, path):
        self.path = Path(path)
        self.done = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                self.done[row["id"]] = row
        self.stream = self.path.open("a", encoding="utf-8")

    def add(self, row):
        self.done[row["id"]] = row
        self.stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.stream.flush()


MID_RUN_FLOOR_GB = 2.0      # between two cases of a running check (a check is started with 6 GB free)
_LAST_MEMORY_CHECK = [0.0]


def wait_for_memory(minimum_gb=6.0):
    """The checks run one by one; start only with ``minimum_gb`` of free memory (waits otherwise).

    Asking Windows takes a second or two, so it is asked at most every 20 seconds."""
    import subprocess
    if time.time() - _LAST_MEMORY_CHECK[0] < 20:
        return
    while True:
        try:
            out = subprocess.run(["powershell", "-c", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB"],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
            free = float(out.replace(",", "."))
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        if free >= minimum_gb:
            _LAST_MEMORY_CHECK[0] = time.time()
            return
        print(f"free memory {free:.1f} GB < {minimum_gb} GB: waiting", flush=True)
        time.sleep(30)


# -- file index ---------------------------------------------------------------------------------------------
class Index:
    """The breakable things of each corpus file (functions with their line ranges), cached in the work folder."""

    def __init__(self, work, mirror, files):
        self.path = Path(work) / "index.json"
        self.mirror = mirror
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.files = files

    def entry(self, name, file):
        if file in self.data:
            return self.data[file]
        options = self.mirror.options(name)
        path = self.mirror.path(name, file)
        graph, _, seconds = analyze(path, options, tolerant=False)
        main = main_key(graph)
        functions = []
        for _, d in graph.nodes(data=True):
            if d["kind"] == "Func" and d.get("is_definition") and d["file"] == main and not d.get("in_system_header"):
                decl = next(x for x in d["decls"] if x.get("is_definition") and x["file"] == main)
                functions.append({"name": d["name"], "line": d["line"], "end_line": d["end_line"],
                                  "name_line": decl["line"]})
        functions.sort(key=lambda f: f["line"])
        self.data[file] = {"seconds": round(seconds, 3), "functions": functions}
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return self.data[file]


# -- the checks ---------------------------------------------------------------------------------------------
def check_r1(args, ctx):
    log = Log(ctx.work / "R1.jsonl")
    files = accepted_files(ctx.manifest)
    print(f"R1: {len(files)} files Clang accepts", flush=True)
    bad = []
    skipped = 0
    for number, (name, corpus, file) in enumerate(files):
        case_id = f"{name}:{file}"
        if case_id in log.done:
            row = log.done[case_id]
        else:
            wait_for_memory(MID_RUN_FLOOR_GB)
            options = ctx.mirror.options(name)
            path = ctx.mirror.path(name, file)
            row = {"id": case_id, "file": os.path.relpath(file, corpus["root"]).replace("\\", "/")}
            try:
                strict, _, s1 = analyze(path, options, tolerant=False)
            except Exception as error:     # strict analysis fails on a file Clang accepts: not comparable
                row.update(strict_failed=f"{type(error).__name__}: {str(error)[:200]}")
            else:
                try:
                    tolerant, _, s2 = analyze(path, options, tolerant=True)
                    diff = graph_diff(strict, tolerant)
                    row.update(nodes=strict.number_of_nodes(), edges=strict.number_of_edges(),
                               errors=len(tolerant.graph.get("errors", ())),
                               assumed=len(tolerant.graph.get("assumed_types", ())),
                               differences=len(diff), first=[list(map(str, d)) for d in diff[:3]],
                               seconds=[round(s1, 2), round(s2, 2)])
                except Exception:
                    row.update(exception=traceback.format_exc()[-400:])
            log.add(row)
        if row.get("strict_failed"):
            skipped += 1
        if row.get("exception") or row.get("errors") or row.get("differences") or row.get("assumed"):
            bad.append(row)
        if (number + 1) % 20 == 0:
            print(f"  R1 {number + 1}/{len(files)}", flush=True)
    compared = [r for r in log.done.values() if "differences" in r]
    exceptions = sum(1 for r in log.done.values() if r.get("exception"))
    for row in bad[:args.show]:
        print("  R1 FAIL", row["file"], {k: row[k] for k in ("errors", "assumed", "differences", "first", "exception")
                                          if k in row})
    for row in [r for r in log.done.values() if r.get("strict_failed")][:args.show]:
        print("  R1 strict analysis fails:", row["file"], row["strict_failed"])
    ok = not bad
    print(f"R1: files={len(files)} compared={len(compared)} strict_failed={skipped} exceptions={exceptions} "
          f"files_with_errors={sum(1 for r in compared if r['errors'])} "
          f"files_with_assumed_types={sum(1 for r in compared if r['assumed'])} "
          f"nodes_compared={sum(r['nodes'] for r in compared)} edges_compared={sum(r['edges'] for r in compared)} "
          f"files_with_differences={sum(1 for r in compared if r['differences'])} "
          f"{'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def _function_nodes(g, main, function):
    """The nodes that belong to one function body: the Func's descendants, found by the lines of the body."""
    first, last = function["line"], function["end_line"]
    inside = set()
    for n, d in g.nodes(data=True):
        if d["file"] == main and first <= d["line"] and (d.get("end_line") or d["line"]) <= last \
                and d["kind"] not in ("File", "Func", "Macro") and not d.get("in_system_header"):
            inside.add(n)
    return inside


def _statement_keys(g, inside):
    """(kind, line, col) of the cfg statements among ``inside`` (nodes with a cfg edge)."""
    keys = {}
    for u, v, d in g.edges(data=True):
        if d["layer"] == "cfg":
            for n in (u, v):
                if n in inside:
                    data = g.nodes[n]
                    keys[n] = (data["kind"], data["line"], data["col"], data.get("end_line") or data["line"])
    return keys


def show_case(ctx, case, texts, row, kinds):
    """--only: the breakage as a diff of the lines it touched, and what the case found."""
    entry = texts[case["file"] + "#tokens"] if case["file"] + "#tokens" in texts else texts[case["file"]][1]
    original = texts[case["file"]] if isinstance(texts[case["file"]], str) else texts[case["file"]][0]
    tokens = entry
    if case["id"].startswith("R2"):
        text, site = apply_body(original, tokens, case["kind"], case["token"], case["value"])
    else:
        text, site = apply_nesting(original, tokens, case["kind"], case["token"])
    a, b = original.splitlines(), text.splitlines()
    print(f"--- {case['id']} {case['file']} {case['kind']} site={site}")
    for i, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            print(f"  {i}: - {x}")
            print(f"  {i}: + {y}")
    print("  row:", json.dumps(row, ensure_ascii=False)[:1200])


def check_r2(args, ctx):
    log = Log(ctx.work / "R2.jsonl")
    files = accepted_files(ctx.manifest)
    index = Index(ctx.work, ctx.mirror, files)
    rng = random.Random(args.seed)
    # the cases: file → function → breakage; drawn once from the seed, in a fixed order
    pool = []
    for name, corpus, file in files:
        try:
            entry = index.entry(name, file)
        except Exception as error:
            print(f"  R2 index failed {file}: {error}", flush=True)
            continue
        for function in entry["functions"]:
            if function["end_line"] - function["line"] >= 2:
                pool.append((name, file, function))
    print(f"R2: {len(pool)} functions in {len(files)} files; drawing {args.count} breakages (seed {args.seed})",
          flush=True)
    cases = []
    texts = {}
    attempts = 0
    while len(cases) < args.count and attempts < args.count * 50:
        attempts += 1
        name, file, function = pool[rng.randrange(len(pool))]
        kind = BODY_KINDS[rng.randrange(len(BODY_KINDS))]
        if file not in texts:
            path = ctx.mirror.path(name, file)
            texts[file] = slurp(path)
            texts[file + "#tokens"] = tokenize(texts[file])
        tokens = texts[file + "#tokens"]
        body = [i for i, t in enumerate(tokens) if function["line"] <= t.line <= function["end_line"]]
        opening = next((i for i in body if tokens[i].text == "{" and tokens[i].kind == "punct"), None)
        if opening is None or len(body) < 4:
            continue
        body = [i for i in body if i > opening and tokens[i].line <= function["end_line"]][:-1]
        if not body:
            continue
        i = body[rng.randrange(len(body))]
        value = rng.randrange(1 << 20)
        changed = apply_body(texts[file], tokens, kind, i, value)
        if changed is None:
            continue
        cases.append({"id": f"R2:{len(cases)}", "name": name, "file": file, "function": function["name"],
                      "kind": kind, "token": i, "value": value})
    print(f"R2: {len(cases)} cases drawn", flush=True)
    cases.sort(key=lambda c: (c["name"], c["file"], int(c["id"].split(":")[1])))
    baseline = {}
    stats = Counter()
    kept, total_other = 0, 0
    worst_time = 0.0
    failures = []
    diff_keys, diff_kinds = Counter(), Counter()
    for number, case in enumerate(cases):
        if args.only and case["id"] not in args.only:
            continue
        if case["id"] in log.done and not args.only:
            row = log.done[case["id"]]
        else:
            wait_for_memory(MID_RUN_FLOOR_GB)
            row = run_r2_case(args, ctx, index, case, texts, baseline)
            if args.only:
                show_case(ctx, case, texts, row, BODY_KINDS)
            else:
                log.add(row)
        stats["cases"] += 1
        worst_time = max(worst_time, row.get("seconds", 0))
        for flag in ("exception", "no_range", "outside_differs", "function_lost", "invalid", "late", "no_error",
                     "valid_differs"):
            if row.get(flag):
                stats[flag] += 1
        if row.get("outside_differs"):
            if row["diff_kinds"] == ["attributes differ"]:
                stats["only_attributes"] += 1
            for key in row.get("diff_keys", ()):
                diff_keys[key] += 1
            for kind in row["diff_kinds"]:
                diff_kinds[kind] += 1
        if row.get("valid_mutation"):
            stats["still_valid"] += 1
        kept += row.get("kept", 0)
        total_other += row.get("other", 0)
        if any(row.get(f) for f in ("exception", "no_range", "outside_differs", "function_lost", "invalid", "late",
                                    "valid_differs")):
            failures.append(row)
        if (number + 1) % 100 == 0:
            print(f"  R2 {number + 1}/{len(cases)} failures={len(failures)}", flush=True)
    for row in failures[:args.show]:
        print("  R2 FAIL", row["id"], row["file"], row["function"], row["kind"],
              {k: row[k] for k in row if k in ("exception", "no_range", "outside_differs", "function_lost", "invalid",
                                              "late", "first", "valid_differs", "diff_keys")})
    by_kind = Counter(c["kind"] for c in cases)
    print("  R2 kinds: " + ", ".join(f"{k}={by_kind[k]}" for k in BODY_KINDS), flush=True)
    print(f"  R2 outside differences: kinds={dict(diff_kinds)} attributes={dict(diff_keys)} "
          f"cases_with_attribute_differences_only={stats['only_attributes']}", flush=True)
    ok = not failures and len(cases) >= min(args.count, 3000)
    ratio = kept / total_other if total_other else 1.0
    print(f"R2: cases={stats['cases']} exceptions={stats['exception']} range_misses={stats['no_range']} "
          f"outside_differences={stats['outside_differs']} function_lost={stats['function_lost']} "
          f"strict_valid_but_graph_differs={stats['valid_differs']} "
          f"invalid_graphs={stats['invalid']} too_slow={stats['late']} strict_still_valid={stats['still_valid']} "
          f"other_statements_kept={kept}/{total_other} ({ratio:.4f}) max_seconds={worst_time:.2f} "
          f"{'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def run_r2_case(args, ctx, index, case, texts, baseline):
    name, file = case["name"], case["file"]
    options = ctx.mirror.options(name)
    path = ctx.mirror.path(name, file)
    original = texts[file]
    tokens = texts[file + "#tokens"]
    row = {"id": case["id"], "file": os.path.relpath(file, ctx.manifest["corpora"][name]["root"]).replace("\\", "/"),
           "function": case["function"], "kind": case["kind"]}
    if file not in baseline:
        baseline.clear()
        graph, _, seconds = analyze(path, options, tolerant=False)
        baseline[file] = (graph, seconds)
    base, strict_seconds = baseline[file]
    main = main_key(base)
    function = next(f for f in index.entry(name, file)["functions"] if f["name"] == case["function"])
    text, site = apply_body(original, tokens, case["kind"], case["token"], case["value"])
    try:
        path.write_text(text, encoding="utf-8", errors="surrogateescape", newline="")
        started = time.perf_counter()
        try:
            graph, unit, seconds = analyze(path, options, tolerant=True, keep_unit=True)
        except Exception:
            row["exception"] = traceback.format_exc()[-500:]
            return row
        row["seconds"] = round(time.perf_counter() - started, 2)
        # the tolerant analysis reports an error exactly when the strict one fails
        strict_valid = not graph.graph.get("errors")
        if strict_valid:
            # nothing was cut: the tolerant graph must be the strict graph of the broken file
            try:
                strict_graph, _, _ = analyze(path, options, tolerant=False)
                diff = graph_diff(strict_graph, graph, fast=True)
                if diff:
                    row["valid_differs"] = len(diff)
                    row["first"] = [list(map(str, d))[:4] for d in diff[:3]]
            except Exception:
                row["valid_differs"] = -1
                row["first"] = [traceback.format_exc()[-300:]]
        try:
            row.update(check_r2_graph(base, graph, unit, main, function, site, strict_valid, strict_seconds, row))
        except Exception:
            row["exception"] = traceback.format_exc()[-500:]
        return row
    finally:
        path.write_text(original, encoding="utf-8", errors="surrogateescape", newline="")


def contains(error, site):
    """The error range reaches the place of the breakage ``site`` = (first, last) (an overlap, ends included)."""
    first, last = (error["line"], error["col"]), (error["end_line"], error["end_col"] + 1)
    return first <= site[1] and site[0] <= last


def check_r2_graph(base, graph, unit, main, function, site, strict_valid, strict_seconds, row):
    out = {}
    errors = graph.graph.get("errors", [])
    problems = validate(graph)
    if problems:
        out["invalid"] = problems[:2]
    if row["seconds"] > max(TIME_FLOOR, TIME_FACTOR * strict_seconds):
        out["late"] = True
    if strict_valid:
        out["valid_mutation"] = True
    elif not any(contains(e, site) for e in errors if e["file"] == main):
        out["no_range"] = {"site": list(site), "errors": [(e["line"], e["col"], e["end_line"], e["end_col"]) for e in errors]}
    out["errors"] = len(errors)
    inside = _function_nodes(base, main, function)
    func_id = next(n for n, d in base.nodes(data=True) if d["kind"] == "Func" and d["name"] == function["name"]
                   and d.get("is_definition") and d["file"] == main)
    new_inside = _function_nodes(graph, main, function) | {n for n, d in graph.nodes(data=True) if d["kind"] == "Error"}
    gone = inside | new_inside | {func_id}

    def skip(n, d):
        return n in gone

    def skip_edge(u, v, d):
        return False
    if strict_valid:
        out["valid_mutation"] = True
        return out        # nothing was cut: the program is just another one (a use may be gone); no locality to check
    diff = graph_diff(base, graph, skip=skip, fast=True)
    # edges into the function from outside must stay (they point at the Func node)
    incoming = Counter((u, json.dumps(d, sort_keys=True, default=str)) for u, v, d in base.in_edges(func_id, data=True)
                       if u not in gone)
    incoming_new = Counter((u, json.dumps(d, sort_keys=True, default=str))
                           for u, v, d in graph.in_edges(func_id, data=True) if u not in gone) \
        if func_id in graph else Counter()
    if incoming != incoming_new:
        diff.append(("callers differ", func_id, str(sum((incoming - incoming_new).values()))))
    if func_id not in graph:
        out["function_lost"] = True
    else:
        old, new = base.nodes[func_id], graph.nodes[func_id]
        for key in ("name", "type", "ret_type", "storage", "line", "col", "inline", "variadic", "is_definition"):
            if old.get(key) != new.get(key):
                diff.append(("signature differs", key, str(old.get(key)), str(new.get(key))))
    if diff:
        out["outside_differs"] = len(diff)
        out["first"] = [list(map(str, d))[:4] for d in diff[:3]]
        out["diff_kinds"] = sorted({d[0] for d in diff})
        out["diff_keys"] = sorted({key for d in diff if d[0] == "attributes differ" for key in d[2]})
    # how many of the function's other statements keep their cfg node
    before = _statement_keys(base, inside)
    after = _statement_keys(graph, new_inside)
    after_keys = {k[:3] for k in after.values()}
    broken = {k for k in before.values() if k[1] <= site[0][0] <= k[3]}     # the statements the breakage is in
    other = [k for k in before.values() if k not in broken]
    out["other"] = len(other)
    out["kept"] = sum(1 for k in other if k[:3] in after_keys)
    return out


def corrupt_files(args, ctx, seed_offset):
    """The files R3 breaks, with their tokens (cached)."""


def check_r3(args, ctx):
    import c_clang_oracle
    log = Log(ctx.work / "R3.jsonl")
    files = accepted_files(ctx.manifest)
    index = Index(ctx.work, ctx.mirror, files)
    rng = random.Random(args.seed + 3)
    cases = []
    texts = {}
    attempts = 0
    weights = []
    while len(cases) < args.count3 and attempts < args.count3 * 50:
        attempts += 1
        name, corpus, file = files[rng.randrange(len(files))]
        kind = NESTING_KINDS[rng.randrange(len(NESTING_KINDS))]
        if file not in texts:
            path = ctx.mirror.path(name, file)
            text = slurp(path)
            texts[file] = (text, tokenize(text))
        text, tokens = texts[file]
        # tokens of the code only (not the preprocessor lines)
        code = [i for i, t in enumerate(tokens) if t.kind != "pp"]
        if not code:
            continue
        wanted = {"delete_close_brace": "}", "delete_close_paren": ")", "delete_open_brace": "{",
                  "delete_open_paren": "("}.get(kind)
        pool = [i for i in code if tokens[i].text == wanted] if wanted else code
        if not pool:
            continue
        i = pool[rng.randrange(len(pool))]
        if apply_nesting(text, tokens, kind, i) is None:
            continue
        cases.append({"id": f"R3:{len(cases)}", "name": name, "file": file, "kind": kind, "token": i})
    print(f"R3: {len(cases)} cases drawn (seed {args.seed + 3})", flush=True)
    cases.sort(key=lambda c: (c["name"], c["file"], int(c["id"].split(":")[1])))
    baseline = {}
    stats = Counter()
    failures = []
    worst = 0.0
    clang_total = orion_only = 0
    for number, case in enumerate(cases):
        if args.only and case["id"] not in args.only:
            continue
        if case["id"] in log.done and not args.only:
            row = log.done[case["id"]]
        else:
            wait_for_memory(MID_RUN_FLOOR_GB)
            row = run_r3_case(args, ctx, index, case, texts, baseline, c_clang_oracle)
            if args.only:
                show_case(ctx, case, texts, row, NESTING_KINDS)
            else:
                log.add(row)
        stats["cases"] += 1
        worst = max(worst, row.get("seconds", 0))
        for flag in ("exception", "late", "before_differs", "clang_missed", "invalid", "clang_failed"):
            if row.get(flag):
                stats[flag] += 1
        clang_total += row.get("clang_after", 0)
        orion_only += row.get("orion_only", 0)
        if any(row.get(f) for f in ("exception", "late", "before_differs", "clang_missed", "invalid")):
            failures.append(row)
        if (number + 1) % 100 == 0:
            print(f"  R3 {number + 1}/{len(cases)} failures={len(failures)}", flush=True)
    for row in failures[:args.show]:
        print("  R3 FAIL", row["id"], row["file"], row["kind"],
              {k: row[k] for k in row if k in ("exception", "late", "before_differs", "clang_missed", "invalid",
                                              "first")})
    by_kind = Counter(c["kind"] for c in cases)
    print("  R3 kinds: " + ", ".join(f"{k}={by_kind[k]}" for k in NESTING_KINDS), flush=True)
    ok = not failures and len(cases) >= min(args.count3, 2000)
    print(f"R3: cases={stats['cases']} exceptions={stats['exception']} too_slow={stats['late']} "
          f"before_differences={stats['before_differs']} clang_found_orion_missed={stats['clang_missed']} "
          f"clang_functions_after={clang_total} orion_only_functions={orion_only} clang_failed={stats['clang_failed']} "
          f"invalid_graphs={stats['invalid']} max_seconds={worst:.2f} {'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def _before_nodes(g, main, site):
    """Nodes of ``main`` wholly before the site: not in a top-level declaration that holds the breakage, and
    (for a function / variable) with every declaration before it."""
    out = set()
    holding = []
    file_node = next((n for n, d in g.nodes(data=True) if d["kind"] == "File" and d["file"] == main), None)
    for _, child, edge in g.out_edges(file_node, data=True) if file_node is not None else ():
        d = g.nodes[child]
        if edge["layer"] == "ast" and d["file"] == main and d["line"] <= site[0][0] <= (d.get("end_line") or d["line"]):
            holding.append((d["line"], d.get("end_line") or d["line"]))      # a top-level declaration with the breakage
    for n, d in g.nodes(data=True):
        if d["file"] != main or d["kind"] in ("File",) or d.get("in_system_header"):
            continue
        end = d.get("end_line") or d["line"]
        if end >= site[0][0] or any(a <= d["line"] and end <= b for a, b in holding):
            continue
        decls = d.get("decls")
        if decls and any(x["file"] == main and x["line"] >= site[0][0] for x in decls):
            continue
        out.add(n)
    return out


def run_r3_case(args, ctx, index, case, texts, baseline, oracle):
    name, file = case["name"], case["file"]
    options = ctx.mirror.options(name)
    path = ctx.mirror.path(name, file)
    original, tokens = texts[file]
    row = {"id": case["id"], "file": os.path.relpath(file, ctx.manifest["corpora"][name]["root"]).replace("\\", "/"),
           "kind": case["kind"]}
    if file not in baseline:
        baseline.clear()
        graph, _, seconds = analyze(path, options, tolerant=False)
        baseline[file] = (graph, seconds)
    base, strict_seconds = baseline[file]
    main = main_key(base)
    text, site = apply_nesting(original, tokens, case["kind"], case["token"])
    row["site"] = site
    try:
        path.write_text(text, encoding="utf-8", errors="surrogateescape", newline="")
        started = time.perf_counter()
        try:
            graph, unit, _ = analyze(path, options, tolerant=True, keep_unit=True)
        except Exception:
            row["exception"] = traceback.format_exc()[-500:]
            return row
        row["seconds"] = round(time.perf_counter() - started, 2)
        if row["seconds"] > max(TIME_FLOOR, TIME_FACTOR * strict_seconds):
            row["late"] = True
        problems = validate(graph)
        if problems:
            row["invalid"] = problems[:2]
        row["errors"] = len(graph.graph.get("errors", ()))
        before = _before_nodes(base, main, site)
        def only_before(data, line=site[0][0], main=main):
            if data.get("decls"):         # a declaration after the breakage is not one "before" it
                data = dict(data, decls=[x for x in data["decls"] if x["file"] != main or x["line"] < line])
            if data.get("undef_at") and data["undef_at"][0] == main and data["undef_at"][1] >= line:
                data = dict(data, undef_at=None)          # the #undef is after the breakage
            return data
        diff = graph_diff(base, graph, skip=lambda n, d: n not in before, fast=True, normalize=only_before)
        if diff:
            row["before_differs"] = len(diff)
            row["first"] = [list(map(str, d))[:4] for d in diff[:3]]
            row["diff_kinds"] = sorted({d[0] for d in diff})
            row["diff_keys"] = sorted({key for d in diff if d[0] == "attributes differ" for key in d[2]})
        # Clang's recovery on the same preprocessed text
        ipath = ctx.work / "r3.i"
        ipath.write_text(unit.source, encoding="utf-8", errors="surrogateescape", newline="")
        try:
            result = oracle.run(str(ipath))
        except Exception as error:
            row["clang_failed"] = f"{type(error).__name__}: {str(error)[:200]}"
            return row
        mine = definitions(graph, main_key(graph))
        after = [f for f in result["functions"] if f["line"] > site[1][0]]
        row["clang_after"] = len(after)
        if re.search(r"^[ \t]*#[ \t]*line\b", original, re.M):
            # a #line directive: Clang's line is the presumed one, Orion's the physical one (spec §12): by name
            row["line_directive"] = True
            names = {name for name, _ in mine}
            missed = [(f["name"], f["line"]) for f in after if f["name"] not in names]
        else:
            missed = [(f["name"], f["line"]) for f in after if (f["name"], f["line"]) not in mine]
        if missed:
            row["clang_missed"] = missed[:5]
        theirs = {(f["name"], f["line"]) for f in result["functions"]}
        row["orion_only"] = len([1 for item in mine if item[1] > site[1][0] and item not in theirs])
        return row
    finally:
        path.write_text(original, encoding="utf-8", errors="surrogateescape", newline="")


def check_r4(args, ctx):
    """R4 as asked (every system #include blanked), then R4b: the same but ``<limits.h>`` kept (its macros decide
    #if branches, which has nothing to do with unknown types)."""
    first = _r4(args, ctx, "R4", ())
    second = _r4(args, ctx, "R4b", ("limits.h",))
    return first and second


def _r4(args, ctx, label, keep):
    log = Log(ctx.work / f"{label}.jsonl")
    system_include = re.compile(r"^([ \t]*#[ \t]*include[ \t]*)<([^>\n]+)>.*$", re.M)
    results = []
    names = ("zlib", "vscode-triview-samples")
    stats = Counter()
    for name in names:
        corpus = ctx.manifest["corpora"][name]
        sandbox = ctx.work / label.lower() / name
        if sandbox.exists():
            shutil.rmtree(sandbox)
        shutil.copytree(corpus["root"], sandbox, ignore=shutil.ignore_patterns(".git"))
        options = {"include_dirs": [str(sandbox / os.path.relpath(d, corpus["root"])) for d in corpus["include_dirs"]],
                   "defines": GCC_OVERRIDE + list(corpus["defines"]),
                   "undefines": [d.split("=")[0] for d in GCC_OVERRIDE], "root": str(sandbox)}
        pristine = ctx.mirror.mirror / name
        removed = 0
        for source in list(sandbox.rglob("*.c")) + list(sandbox.rglob("*.h")):
            text = slurp(source)
            new_text, count = system_include.subn(
                lambda m: m.group(0) if m.group(2) in keep else " " * len(m.group(0)), text)
            count = sum(1 for m in system_include.finditer(text) if m.group(2) not in keep)
            if count:
                source.write_text(new_text, encoding="utf-8", errors="surrogateescape", newline="")
                removed += count
        print(f"{label}: {name}: {removed} system #include lines blanked" + (f" (kept: {', '.join(keep)})" if keep else ""),
              flush=True)
        for _, _, file in accepted_files(ctx.manifest, (name,)):
            rel = os.path.relpath(file, corpus["root"])
            case_id = f"{name}:{rel}"
            if case_id in log.done:
                row = log.done[case_id]
            else:
                wait_for_memory(MID_RUN_FLOOR_GB)
                row = {"id": case_id, "file": rel.replace("\\", "/")}
                try:
                    base, _, _ = analyze(pristine / rel, ctx.mirror.options(name), tolerant=False)
                    expected = definitions(base, main_key(base))
                    graph, _, seconds = analyze(sandbox / rel, options, tolerant=True)
                    found = definitions(graph, main_key(graph))
                    notes = [e for e in graph.graph.get("errors", ()) if e.get("assumed_type")]
                    row.update(functions=len(expected), missing=sorted(map(list, expected - found)),
                               extra=sorted(map(list, found - expected)),
                               assumed=[a["name"] for a in graph.graph.get("assumed_types", ())],
                               errors=len(graph.graph.get("errors", ())) - len(notes), seconds=round(seconds, 2))
                    row["messages"] = [e["message"] for e in graph.graph.get("errors", ())
                                       if not e.get("assumed_type")][:3]
                except Exception:
                    row["exception"] = traceback.format_exc()[-400:]
                log.add(row)
            results.append(row)
            stats["files"] += 1
            stats["functions"] += row.get("functions", 0)
            stats["missing"] += len(row.get("missing", ()))
            stats["extra"] += len(row.get("extra", ()))
            stats["exceptions"] += bool(row.get("exception"))
            stats["assumed"] += len(row.get("assumed", ()))
            stats["errors"] += row.get("errors", 0)
            stats["with_assumed"] += bool(row.get("assumed"))
            stats["files_missing"] += bool(row.get("missing"))
    for row in results:
        if row.get("exception") or row.get("missing") or row.get("extra"):
            print(f"  {label} FAIL", row["file"], {k: row[k] for k in ("exception", "missing", "extra", "messages")
                                                  if k in row}, flush=True)
    ok = not (stats["missing"] or stats["extra"] or stats["exceptions"])
    print(f"{label}: files={stats['files']} functions={stats['functions']} missing_functions={stats['missing']} "
          f"(files: {stats['files_missing']}) extra_functions={stats['extra']} exceptions={stats['exceptions']} "
          f"files_with_assumed_types={stats['with_assumed']} assumed_type_names={stats['assumed']} "
          f"other_errors={stats['errors']} {'PASS' if ok else 'FAIL'}", flush=True)
    return ok


def check_r5(args, ctx):
    log = Log(ctx.work / "R5.jsonl")
    files = accepted_files(ctx.manifest)
    index = Index(ctx.work, ctx.mirror, files)
    chosen = []
    total = 0
    for name, corpus, file in files:
        text = slurp(ctx.mirror.path(name, file))
        tokens = tokenize(text)
        if 60 <= len(tokens) <= args.r5_max_tokens and len(text) < 20000:
            chosen.append((name, file, tokens))
    chosen.sort(key=lambda c: (-len(c[2]) if False else len(c[2]), c[1]))
    picked, total = [], 0
    # spread over the corpora: take the largest small files first until the budget is met
    for item in sorted(chosen, key=lambda c: -len(c[2])):
        if total >= args.r5_states and len(picked) >= 20:
            break
        picked.append(item)
        total += len(item[2])
    print(f"R5: {len(picked)} files, {total} prefix states", flush=True)
    stats = Counter()
    worst = 0.0
    failures = []
    for name, file, tokens in picked:
        path = ctx.mirror.path(name, file)
        options = ctx.mirror.options(name)
        original = slurp(path)
        strict_seconds = index.entry(name, file)["seconds"]
        limit = max(TIME_FLOOR, TIME_FACTOR * strict_seconds)
        rel = os.path.relpath(file, ctx.manifest["corpora"][name]["root"]).replace("\\", "/")
        try:
            for k, token in enumerate(tokens):
                case_id = f"R5:{name}:{rel}:{k}"
                if case_id in log.done:
                    row = log.done[case_id]
                else:
                    if k % 200 == 0:
                        wait_for_memory(MID_RUN_FLOOR_GB)
                    path.write_text(original[:token.end], encoding="utf-8", errors="surrogateescape", newline="")
                    row = {"id": case_id}
                    started = time.perf_counter()
                    try:
                        graph, _, _ = analyze(path, options, tolerant=True)
                        row["seconds"] = round(time.perf_counter() - started, 3)
                        row["errors"] = len(graph.graph.get("errors", ()))
                        problems = validate(graph)
                        if problems:
                            row["invalid"] = problems[:2]
                    except Exception:
                        row["seconds"] = round(time.perf_counter() - started, 3)
                        row["exception"] = traceback.format_exc()[-500:]
                    if row["seconds"] > limit:
                        row["late"] = True
                    log.add(row)
                stats["states"] += 1
                worst = max(worst, row["seconds"])
                for flag in ("exception", "late", "invalid"):
                    if row.get(flag):
                        stats[flag] += 1
                        failures.append((rel, k, row))
                stats["with_errors"] += bool(row.get("errors"))
        finally:
            path.write_text(original, encoding="utf-8", errors="surrogateescape", newline="")
        print(f"  R5 {rel}: {len(tokens)} states, failures so far {len(failures)}", flush=True)
    for rel, k, row in failures[:args.show]:
        print("  R5 FAIL", rel, k, {x: row[x] for x in ("exception", "late", "invalid") if x in row})
    ok = not failures and stats["states"] >= 10000 and len(picked) >= 20
    print(f"R5: files={len(picked)} states={stats['states']} exceptions={stats['exception']} too_slow={stats['late']} "
          f"invalid_graphs={stats['invalid']} states_with_errors={stats['with_errors']} max_seconds={worst:.2f} "
          f"{'PASS' if ok else 'FAIL'}", flush=True)
    return ok


class Context:
    def __init__(self, args):
        self.work = Path(args.work)
        self.work.mkdir(parents=True, exist_ok=True)
        self.manifest = load_manifest()
        self.mirror = Mirror(self.work, self.manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", nargs="*", default=["R1", "R2", "R3", "R4", "R5"])
    parser.add_argument("--work", default="C:/tmp/orion-recovery")
    parser.add_argument("--seed", type=int, default=20261208)
    parser.add_argument("--count", type=int, default=3000, help="R2: breakages")
    parser.add_argument("--count3", type=int, default=2000, help="R3: breakages")
    parser.add_argument("--r5-states", type=int, default=10000, help="R5: prefix states at least")
    parser.add_argument("--r5-max-tokens", type=int, default=900, help="R5: largest file (tokens)")
    parser.add_argument("--show", type=int, default=20)
    parser.add_argument("--resume", action="store_true",
                        help="continue a run that was started with 6 GB free: do not wait for it again (the floor "
                             "between two cases stays)")
    parser.add_argument("--only", nargs="*", default=[], help="R2 / R3: run only these case ids (e.g. R2:79) and show them")
    args = parser.parse_args(argv)
    ctx = Context(args)
    if not args.resume:
        wait_for_memory()
    ctx.mirror.prepare()
    results = {}
    for name in args.check:
        if not args.resume:
            _LAST_MEMORY_CHECK[0] = 0.0
            wait_for_memory()
        started = time.time()
        results[name] = {"R1": check_r1, "R2": check_r2, "R3": check_r3, "R4": check_r4, "R5": check_r5}[name](args, ctx)
        print(f"  ({name}: {time.time() - started:.0f} s)", flush=True)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
