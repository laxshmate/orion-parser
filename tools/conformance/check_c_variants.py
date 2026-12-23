"""Check the all-branch graph against re-preprocessing, node by node and edge by edge (spec §12.12).

    PYTHONUTF8=1 python tools/conformance/check_c_variants.py [--corpus NAME …] [--max-flips 12]
    PYTHONUTF8=1 python tools/conformance/check_c_variants.py --cases     # tests/conformance/c_variants/

The contract of ``select_config``: the graph it returns equals the graph built from the file preprocessed
with those definitions — the same node IDs with the same attributes, the same edges (as a multiset) with the
same attributes.  For every file:

  1. ``build_all_variants`` makes the all-branch graph;
  2. configurations: corpus files — the default one, each macro of the conditions of the file and its user
     headers flipped alone, then pairs while fewer than 5 configurations besides the default were
     extractable; ``--cases`` files — every combination of the macros named on their ``// MACROS:`` line
     (with each value of ``// VALUES:`` if any);
  3. each configuration is taken with ``select_config`` (all layers) and compared with the graph built
     afresh.  A configuration ``select_config`` refuses is "refused" with its reason.  One the fresh build
     cannot analyze either is not taken on trust: if the failure came after preprocessing (the parse or the
     graph), Orion's preprocessed text goes to clang (c_clang_oracle's CLANG_FLAGS, then LENIENT_FLAGS, without
     the AST dump).  Clang accepts it: "different" (reason "clang accepts, Orion rejects").  Clang rejects it
     too: "n/a (clang rejects too)".  A preprocessing failure stays "n/a (preprocess)" with its message (the
     preprocessor has its own oracle check).

Printed: counts per corpus, every difference (file, configuration, node or edge, attribute, both values),
the refusals by reason, ``config_only_regions`` (distinct regions and the total over translation units).
Exit code 1 on any difference.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))
import gnu_env  # noqa: E402

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
CASES = HERE.parents[1] / "tests" / "conformance" / "c_variants"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
WORD = re.compile(r"[A-Za-z_]\w*")
# Version of the saved per-file results (--state): a result saved by another version is not reused.
# 2: an "n/a" configuration is checked with clang (na_kind "preprocess" / "clang rejects too").
# 3: clang with -fgnu-keywords (CLANG_FLAGS); both rejecting at different places is a difference; a preprocessing
#    failure is checked with GNU cpp; a crash of the entry or of the fresh build is always a difference.
# 4: the first errors are compared by (file, line, column), clang's column in characters as Orion's.
# 5: the GNU-mode analysis preprocesses as GNU cpp without -pedantic-errors (GCC's pedwarns, such as a macro
#    redefined differently or extra tokens after #endif, are warnings); GNU cpp is run that way too.
# 6: both rejecting, the entry point's first error is compared too (it must be the fresh analysis's, at clang's
#    place); where clang's place on the .i is not comparable (a macro expanded before it), clang on the .c itself
#    (the target profile's sysroot and GNU cpp's predefined macros, c_clang_oracle.source_flags) decides; clang
#    is run in the tier the analysis stands for (strict, or lenient with Orion's lenient option), not both.
STATE_VERSION = 6
CLANG_ACCEPTS = "clang accepts, Orion rejects"
ELSEWHERE = "both reject, different place"
ENTRY_ELSEWHERE = "the entry point's first error is not the fresh analysis's"
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"
CPP_ACCEPTS = "GNU cpp preprocesses it, Orion does not"
CRASH = "Orion crashed (not a diagnosed error)"
_PLACE = re.compile(r"^(.*?):(\d+):(?:(\d+):)? ")
SAME_LINE = "clang rejects too (same line, column not comparable)"
NOT_MACROS = {"defined", "__GNUC__", "__GNUC_MINOR__", "__GNUC_PATCHLEVEL__", "__STDC__", "__STDC_VERSION__",
              "__cplusplus", "__has_include", "__has_attribute", "__has_builtin"}


def differences(selected, fresh, limit=20):
    """[(what, where, attribute, selected value, fresh value)] — empty when the graphs are equal."""
    out = []
    for node in sorted(set(selected.nodes) | set(fresh.nodes)):
        if node not in selected:
            out.append(("node", node, "*", "(none)", fresh.nodes[node].get("kind")))
        elif node not in fresh:
            out.append(("node", node, "*", selected.nodes[node].get("kind"), "(none)"))
        else:
            a, b = selected.nodes[node], fresh.nodes[node]
            for key in sorted(set(a) | set(b)):
                if a.get(key) != b.get(key):
                    out.append(("node", node, key, a.get(key), b.get(key)))
        if len(out) >= limit:
            return out

    def edges(g):
        return Counter(json.dumps([u, v, d], sort_keys=True, default=str) for u, v, d in g.edges(data=True))
    ea, eb = edges(selected), edges(fresh)
    for item in sorted((ea - eb).elements())[:limit]:
        out.append(("edge", item[:200], "*", "selected only", ""))
    for item in sorted((eb - ea).elements())[:limit]:
        out.append(("edge", item[:200], "*", "", "fresh only"))
    keys = ("language", "schema", "main_file", "tu", "root", "source", "files", "provenance")
    for key in keys:
        if selected.graph.get(key) != fresh.graph.get(key):
            out.append(("graph", key, key, selected.graph.get(key), fresh.graph.get(key)))
    return out[:limit]


def corpus_configs(full, defines, max_flips, main_file=None, scope="all", sample=0):
    """The configurations to try: the default, every single flip, and pairs of flips.

    scope "all": every pair.  scope "own": every pair in which at least one macro occurs in a condition
    written in the translation unit's own .c file, plus `sample` pairs of header-only macros drawn with a
    fixed seed (the file name), so the set is the same on every run."""
    names = []
    own = set()
    main_name = Path(main_file).name if main_file else None
    for meta in full.graph["variants"]["groups"].values():
        if meta.get("status") == "include guard":
            continue
        in_main = main_name is not None and Path(str(meta.get("file", ""))).name == main_name
        for branch in meta["branches"]:
            for name in WORD.findall(branch["condition"]):
                if name in NOT_MACROS:
                    continue
                if name not in names:
                    names.append(name)
                if in_main:
                    own.add(name)

    def flip(defs, name):
        if any(d.split("=")[0] == name for d in defs):
            return [d for d in defs if d.split("=")[0] != name]
        return list(defs) + [name]
    names = names[:max_flips] if max_flips else names
    singles = [(f"flip {n}", flip(defines, n)) for n in names]
    combos = list(itertools.combinations(names, 2))
    if scope == "none":
        combos = []
    elif scope == "own":
        chosen = [c for c in combos if c[0] in own or c[1] in own]
        rest = [c for c in combos if c[0] not in own and c[1] not in own]
        if sample and rest:
            import random
            picker = random.Random(main_name or "")
            chosen += picker.sample(rest, min(sample, len(rest)))
        combos = chosen
    pairs = [(f"flip {a} {b}", flip(flip(defines, a), b)) for a, b in combos]
    return [("default", list(defines))] + singles, pairs


def case_configs(path):
    head = path.read_text(encoding="utf-8").split("\n")[:3]
    macros, values = [], []
    for line in head:
        m = re.match(r"// MACROS: (.*)", line)
        if m:
            macros = m.group(1).split()
        m = re.match(r"// VALUES: (.*)", line)
        if m:
            values = m.group(1).split()
    out = []
    for r in range(len(macros) + 1):
        for comb in itertools.combinations(macros, r):
            for value in [None] + values:
                defs = list(comb) + ([value] if value else [])
                out.append((" ".join(defs) or "default", defs))
    return out


def error_place(message):
    """(file, line, column) at the start of a diagnostic ``file:line[:col]: …`` (the file normalized; column None
    if not given), or None."""
    m = _PLACE.match(message or "")
    if not m:
        return None
    name = re.sub(r"^/mnt/([a-zA-Z])/", lambda g: g[1].upper() + ":/", m[1].strip())
    return os.path.normcase(os.path.normpath(name)), int(m[2]), int(m[3]) if m[3] else None


def clang_place(message, path):
    """(place, comparable) of clang's first error on the preprocessed text at ``path``: the column converted from
    UTF-8 bytes to characters (Orion's unit, spec §12.3) on the .i line; ``comparable`` is False where that .i line
    is not the source line up to the column (a macro expanded or a comment removed before it), so the column says
    nothing about the source column Orion reports."""
    import c_clang_oracle as oracle
    place = error_place(message)
    if place is None or place[2] is None:
        return place, False
    lmap = oracle.LineMap(path)
    wanted = place[:2]
    for actual in range(1, len(lmap.file_of)):
        name, line = lmap.presumed(actual)
        if name and line == wanted[1] and error_place(f"{name}:{line}:1: x")[:2] == wanted:
            col = oracle.char_column(path, actual, place[2])
            i_lines = oracle._file_lines(path) or []
            source = oracle._file_lines(re.sub(r"^/mnt/([a-zA-Z])/", lambda g: g[1].upper() + ":/", name)) or []
            text = i_lines[actual - 1].decode("utf-8", "replace") if actual <= len(i_lines) else ""
            original = source[line - 1].decode("utf-8", "replace") if 0 < line <= len(source) else None
            return (place[0], place[1], col), original is not None and text[:col] == original[:col]
    return place, False


def clang_source_place(file, defs, common):
    """(place, first error) of clang on the .c itself for the configuration (the target profile's sysroot and
    GNU cpp's predefined macros, as check_c_macro_origin runs it: c_clang_oracle.source_flags), the place with
    the column in characters; (None, reason) if it accepts or cannot be run.  Clang places an error in a macro
    expansion by SourceManager::getFileLoc, which the .i cannot show."""
    import subprocess
    import c_clang_oracle as oracle
    if not (TARGET / "profile.json").exists():
        return None, f"no target profile at {TARGET}"
    options = [("U", name) for name in common.get("undefines", ())] + [("D", d) for d in defs]
    flags, predef, _ = oracle.source_flags(str(TARGET), common.get("include_dirs", ()), options)
    flags = [f for f in flags if f not in ("-Xclang", "-ast-dump=json")]
    try:
        run = subprocess.run(["clang", *flags, file], capture_output=True, text=True, errors="replace")
    finally:
        os.unlink(predef)
    errors = [line for line in run.stderr.splitlines() if oracle.DIAG.match(line)]
    if run.returncode == 0 and not errors:
        return None, "clang accepts the .c"
    if not errors:
        return None, f"clang exit code {run.returncode}"
    place = error_place(errors[0])
    if place is None or place[2] is None:
        return None, errors[0][:300]
    name = re.sub(r"^/mnt/([a-zA-Z])/", lambda g: g[1].upper() + ":/", _PLACE.match(errors[0])[1].strip())
    lines = oracle._file_lines(name) or []
    column = place[2]
    if 0 < place[1] <= len(lines):         # (clang's column counts UTF-8 bytes; Orion's characters, spec §12.3)
        column = len(lines[place[1] - 1][:place[2] - 1].decode("utf-8", "replace")) + 1
    return (place[0], place[1], column), errors[0][:300]


def gnu_cpp_verdict(file, defs, common):
    """(accepted, first error) of GNU cpp (as check_c_preprocessor runs it) on the configuration, without
    -pedantic-errors as the GNU-mode analysis preprocesses (spec section 3); (None, reason) if it cannot be run."""
    import subprocess
    from fetch_c_corpus import to_wsl
    cmd = [*gnu_env.gnu_prefix(), "cpp", "-E", "-std=c17"]
    cmd += ["-U" + name for name in common.get("undefines", ())]
    cmd += ["-D" + d for d in defs]
    for d in common.get("include_dirs", ()):
        cmd += ["-I", to_wsl(d)]
    cmd += [to_wsl(file), "-o", "/dev/null"]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"GNU cpp did not run: {error}"[:160]
    errors = [line for line in run.stderr.splitlines() if re.search(r": (fatal )?error: ", line)]
    if run.returncode == 0 and not errors:
        return True, None
    return False, (errors[0] if errors else f"exit code {run.returncode}")[:200]


def clang_verdict(text, lenient=False):
    """(accepted, tier, first error) of clang on Orion's preprocessed text: CLANG_FLAGS without the AST dump —
    with LENIENT_FLAGS too when the analysis is Orion's lenient option (spec §12.8: the tier Orion's analysis
    stands for, no other).  The first error is given as ``file:line:col: message`` (the place clang gives through
    the line markers); when rejected, the second value is clang_place of it."""
    import subprocess
    import tempfile
    import c_clang_oracle as oracle
    base = [f for f in oracle.CLANG_FLAGS if f not in ("-Xclang", "-ast-dump=json")]
    handle, path = tempfile.mkstemp(suffix=".i")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        first = None
        for tier, flags in ((("lenient", base + oracle.LENIENT_FLAGS),) if lenient else (("strict", base),)):
            run = subprocess.run(["clang", *flags, path], capture_output=True, text=True, errors="replace")
            errors = [line for line in run.stderr.splitlines() if oracle.DIAG.match(line)]
            if run.returncode == 0 and not errors:
                return True, tier, None
            if first is None:
                first = (errors[0] if errors else f"clang exit code {run.returncode}")[:300]
                place = clang_place(first, path)
        return False, place, first
    finally:
        os.unlink(path)
        oracle._LINES.pop(path, None)


def check_file(job):
    import traceback
    from orionparser.graph.c_builder import build_c_graph
    from orionparser.graph.variants import build_all_variants, graph_for_config
    from orionparser.languages.c.source_map import analyze_c_unit
    name, file, settings, mode, max_flips = job[:5]
    chunk = job[5] if len(job) > 5 else None          # (index, size): only that slice of the configurations
    defines = settings["defines"]
    common = {k: v for k, v in settings.items() if k not in ("defines", "pair_scope", "pair_sample")}
    row = {"corpus": name, "file": file, "configs": [], "config_only": [], "error": None}
    started = time.time()
    try:
        full = build_all_variants(file, defines=defines, **common)
    except Exception as error:          # the default configuration itself cannot be analyzed
        row["error"] = f"{type(error).__name__}: {error}"[:300]
        return row
    row["build_seconds"] = round(time.time() - started, 2)
    row["runs"] = full.graph["variants"]["runs"]
    row["config_only"] = full.graph["config_only_regions"]

    def try_config(label, defs):
        record = {"label": label, "defines": defs}
        preprocessed = {}

        def keep(text):         # the preprocessed text the parse gets (unchanged): preprocessing succeeded
            preprocessed["text"] = text
            return text
        try:
            fresh = build_c_graph(analyze_c_unit(file, defines=defs, edit_preprocessed=keep, **common),
                                  root=common["root"])
        except ValueError as error:
            fresh = None
            record["fresh_error"] = str(error).splitlines()[0][:300]
        except Exception as error:      # a crash is recorded, never the end of the check (and is a difference)
            fresh = None
            record["fresh_crash"] = True
            record["fresh_error"] = f"{type(error).__name__}: {error} | " + \
                traceback.format_exc(limit=2).replace(chr(10), " ")[-300:]
        try:
            entry = graph_for_config(full, defs)
        except ValueError as error:
            entry = None
            record["entry_error"] = str(error).splitlines()[0][:160]
        except Exception as error:      # never a crash of the check: an entry that breaks is a difference
            entry = None
            record["entry_crash"] = True
            record["entry_error"] = f"{type(error).__name__}: {error} | " + \
                traceback.format_exc(limit=2).replace(chr(10), " ")[-300:]
        if fresh is None and entry is None:
            # not analyzable by Orion either way: an oracle decides whether that is right
            def differ(reason):
                record["result"] = "different"
                record["diffs"] = [("graph", "*", reason, record.get("entry_error", ""), record.get("fresh_error", ""))]
                return record
            if record.get("entry_crash") or record.get("fresh_crash"):
                return differ(CRASH)
            if "text" not in preprocessed:
                # preprocessing failed: GNU cpp (the preprocessor's oracle) must fail too
                accepted, message = gnu_cpp_verdict(file, defs, common)
                record["cpp_error"] = message
                if accepted is None:
                    return differ(message)
                if accepted:
                    return differ(CPP_ACCEPTS)
                record["result"], record["na_kind"] = "n/a", "preprocess"
                return record
            accepted, tier, message = clang_verdict(preprocessed["text"], lenient=bool(common.get("lenient")))
            record["clang_error"] = message
            if accepted:
                record["clang_tier"] = tier
                return differ(CLANG_ACCEPTS)
            (theirs, comparable), ours = tier, error_place(record.get("fresh_error"))
            entry_place = error_place(record.get("entry_error"))
            record["places"] = [theirs, ours, entry_place]
            if entry_place != ours:
                return differ(ENTRY_ELSEWHERE)
            if theirs is None or ours is None or theirs[:2] != ours[:2]:
                return differ(ELSEWHERE)
            if theirs[2] != ours[2]:
                if comparable:
                    return differ(ELSEWHERE)
                # a macro expanded before clang's place on the .i line: clang on the .c places it in the source
                source_place, source_error = clang_source_place(file, defs, common)
                record["clang_source_error"] = source_error
                if source_place is None:
                    record["result"], record["na_kind"] = "n/a", SAME_LINE
                    return record
                record["places"].append(source_place)
                if source_place != ours:
                    return differ(ELSEWHERE)
            record["result"], record["na_kind"] = "n/a", "clang rejects too"
            return record
        if fresh is None or entry is None:
            record["result"] = "different"
            record["diffs"] = [("graph", "*", "*", record.get("entry_error", "the entry returned a graph"),
                                record.get("fresh_error", "the fresh build succeeds"))]
            return record
        record["source"] = entry.graph.get("variants_source")
        if record["source"] == "repreprocessed":
            record["reason"] = entry.graph.get("variants_reason", "")[:240]
        diffs = differences(entry, fresh)
        record["result"] = "equal" if not diffs else "different"
        record["diffs"] = diffs
        return record

    if mode == "cases":
        for label, defs in case_configs(Path(file)):
            row["configs"].append(try_config(label, defs))
    else:
        firsts, pairs = corpus_configs(full, defines, max_flips, main_file=file,
                                       scope=settings.get("pair_scope", "all"),
                                       sample=settings.get("pair_sample", 0))
        row["singles"] = len(firsts) - 1
        row["pairs"] = len(pairs)
        todo = firsts + pairs
        row["total_configs"] = len(todo)
        if chunk:
            todo = todo[chunk[0] * chunk[1]:(chunk[0] + 1) * chunk[1]]
        for label, defs in todo:
            row["configs"].append(try_config(label, defs))
    row["seconds"] = round(time.time() - started, 2)
    return row


def reason_kind(text):
    for pattern, kind in (("枝の中の #define", "枝の #define/#include が後続に影響"), ("この枝では解析できない", "枝が解析できない"),
                          ("#error", "#error"), ("枝の外に新しいノード", "枝の外の構造が変わる"),
                          ("枝の外のノードが消える", "枝の外の構造が変わる"), ("枝の外のノードの親が変わる", "枝の外の構造が変わる"),
                          ("include guard", "include guard の外し"), ("システムヘッダ", "システムヘッダの条件が変わる"),
                          ("到達しない", "既定では到達しない条件"), ("コマンドラインのマクロ", "コードに展開される -D の値"),
                          ("同じ流れ", "cfg/dfg: 2 グループが同じ流れを変える"), ("同じ変数", "dfg: 2 グループが同じ変数"),
                          ("書き換える", "2 グループが同じ属性を変える"),
                          ("宣言する名前", "2 グループが名前でつながる (宣言と使用)"),
                          ("定義を変えるマクロ", "2 グループがマクロでつながる (定義と使用)"), ("前処理できない", "構成が前処理できない"),
                          ("複数回取り込まれる", "2 回取り込まれるヘッダ"), ("解析の上限", "解析の上限")):
        if pattern in text:
            return kind
    return "その他"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: vscode-triview-samples and zlib")
    parser.add_argument("--cases", action="store_true", help="the cases of tests/conformance/c_variants/")
    parser.add_argument("--max-flips", type=int, default=0, help="corpus: at most this many macros (0: all)")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--show", type=int, default=40)
    parser.add_argument("--pairs", choices=("all", "own", "none"), default="all",
                        help="corpus: which pairs of flips to try. all: every pair. none: no pairs. own: every pair with at "
                        "least one macro from a condition in the .c file itself, plus --pair-sample pairs of "
                        "header-only macros chosen with a fixed seed")
    parser.add_argument("--pair-sample", type=int, default=0)
    parser.add_argument("--file", action="append", help="corpus: only the files with this name (e.g. zutil.c)")
    parser.add_argument("--chunk", type=int, default=0,
                        help="corpus, with --state: save after every CHUNK configurations of a file, so that a "
                        "stopped run resumes inside the file (each chunk rebuilds the all-branch graph)")
    parser.add_argument("--state", help="folder that keeps each finished file's result; a later run with the same "
                        "folder skips the files already done (the run can be stopped and resumed)")
    args = parser.parse_args(argv)
    jobs = []
    if args.cases:
        for path in sorted(CASES.glob("*.c")):
            jobs.append(("c_variants", str(path), {"defines": [], "root": str(CASES)}, "cases", 0))
    else:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("clang_target"):
            os.environ["ORION_CLANG_TARGET"] = manifest["clang_target"]     # clang_verdict (c_clang_oracle)
        for name in args.corpus or ["vscode-triview-samples", "zlib"]:
            corpus = manifest["corpora"][name]
            settings = {"defines": OVERRIDE + list(corpus["defines"]), "include_dirs": corpus["include_dirs"],
                        "undefines": [d.split("=")[0] for d in OVERRIDE], "root": corpus["root"],
                        "pair_scope": args.pairs, "pair_sample": args.pair_sample}
            jobs += [(name, f, settings, "corpus", args.max_flips) for f in corpus["files"]
                     if not args.file or Path(f).name in args.file]
    started = time.time()
    done = {}
    state = Path(args.state) if args.state else None

    def key_of(job):
        return (job[0], job[1], job[4], job[5][0] if len(job) > 5 else None)

    def save(job, row):
        row = dict(row, max_flips=job[4], chunk=key_of(job)[3], state_version=STATE_VERSION)
        digest = hashlib.sha256("|".join(str(part) for part in key_of(job) + (f"v{STATE_VERSION}",))
                                .encode("utf-8")).hexdigest()[:16]
        temporary = state / (digest + ".tmp")
        temporary.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
        temporary.replace(state / (digest + ".json"))

    if state:
        state.mkdir(parents=True, exist_ok=True)
        stale = 0
        for saved in state.glob("*.json"):
            row = json.loads(saved.read_text(encoding="utf-8"))
            if row.get("state_version") != STATE_VERSION:
                stale += 1              # saved by another version of this check: done again
                continue
            done[(row["corpus"], row["file"], row.get("max_flips", 0), row.get("chunk"))] = row
        print(f"state {state}: {len(done)} saved results"
              + (f" ({stale} of another version ignored)" if stale else ""), flush=True)
    rows = []
    with multiprocessing.Pool(args.jobs, maxtasksperchild=1) as pool:
        if state and args.chunk and not args.cases:
            for job in jobs:                               # one file after the other, chunk by chunk
                whole = done.get(key_of(job))              # a result saved for the whole file
                if whole is not None:
                    rows.append(whole)
                    continue
                parts, index = [], 0
                while True:
                    part_job = job + ((index, args.chunk),)
                    row = done.get(key_of(part_job))
                    if row is None:
                        row = pool.apply(check_file, (part_job,))
                        save(part_job, row)
                        done[key_of(part_job)] = row
                        print(f"  done {Path(job[1]).name} chunk {index}: {len(row['configs'])} configurations"
                              f"{' ERROR ' + str(row['error']) if row.get('error') else ''}", flush=True)
                    parts.append(row)
                    index += 1
                    if row.get("error") or index * args.chunk >= row.get("total_configs", 0):
                        break
                merged = dict(parts[0])
                merged["configs"] = [c for part in parts for c in part["configs"]]
                merged["error"] = next((part["error"] for part in parts if part.get("error")), merged.get("error"))
                merged["seconds"] = round(sum(part.get("seconds", 0) for part in parts), 2)
                rows.append(merged)
        else:
            todo = [j for j in jobs if key_of(j) not in done]
            for job, row in zip(todo, pool.imap(check_file, todo, chunksize=1)):
                done[key_of(job)] = row
                if state:
                    save(job, row)
                    print(f"  done {Path(job[1]).name}: {len(row['configs'])} configurations", flush=True)
            rows = [done[key_of(j)] for j in jobs]
    bad = 0
    print(f"{'corpus':<26} {'files':>5} {'runs':>5} {'configs':>7} {'equal':>6} {'differ':>6} {'(select':>8} "
          f"{'reproc.)':>8} {'(clang+':>8} {'n/a':>5} {'(pp':>5} {'clang-':>6} {'line)':>5} {'old':>4}")
    for name in dict.fromkeys(r["corpus"] for r in rows):
        mine = [r for r in rows if r["corpus"] == name]
        configs = [c for r in mine for c in r["configs"]]
        counts = Counter(c["result"] for c in configs)
        sources = Counter(c.get("source") for c in configs if c["result"] == "equal")
        na = Counter(c.get("na_kind", "unchecked") for c in configs if c["result"] == "n/a")
        accepts = sum(1 for c in configs if c["result"] == "different" and c.get("diffs")
                      and c["diffs"][0][2] in (CLANG_ACCEPTS, ELSEWHERE, CPP_ACCEPTS, CRASH))
        bad += counts["different"] + sum(1 for r in mine if r["error"]) + na["unchecked"]
        same_line = na[SAME_LINE]
        print(f"{name:<26} {len(mine):>5} {sum(r.get('runs', 0) for r in mine):>5} {len(configs):>7} "
              f"{counts['equal']:>6} {counts['different']:>6} {sources['select_config']:>8} "
              f"{sources['repreprocessed']:>8} {accepts:>8} {counts['n/a']:>5} {na['preprocess']:>5} "
              f"{na['clang rejects too']:>6} {same_line:>5} {na['unchecked']:>4}")
    print("(configs = every configuration tried; equal / differ = the entry point graph_for_config against the "
          "graph built afresh, every node, edge and attribute; select / reproc. = how the entry made the equal "
          "ones; clang+ = of the differences, configurations Orion cannot analyze (entry nor afresh) that an oracle "
          "does not back: \"" + CLANG_ACCEPTS + "\", \"" + ELSEWHERE + "\" (first errors at different places), \""
          + CPP_ACCEPTS + "\", \"" + CRASH + "\"; n/a = cannot be analyzed at all, by the entry "
          "nor afresh: pp = preprocessing fails and GNU cpp fails too, clang- = after preprocessing, and clang "
          "rejects the text too with its first error at the same place (file, line, column in characters) as "
          "Orion's, line = the same file and line, and the column not comparable (a macro expanded or a comment "
          "removed before it on that line of the .i); "
          "old = n/a without that check (a result of an older version: counted as a difference))")
    shown = 0
    for r in rows:
        if r["error"]:
            print(f"  ERROR {r['file']}: {r['error']}")
        for c in r["configs"]:
            if c["result"] == "different":
                for d in c["diffs"]:
                    if shown < args.show:
                        print(f"  DIFF {Path(r['file']).name} [{c['label']}] {d[0]} {str(d[1])[:120]} {d[2]}: "
                              f"selected={str(d[3])[:80]} fresh={str(d[4])[:80]}")
                    shown += 1
    print("\npreprocessed again (the all-branch graph could not give them), by reason:")
    reasons = Counter(reason_kind(c.get("reason", "")) for r in rows for c in r["configs"]
                      if c.get("source") == "repreprocessed")
    for kind, count in reasons.most_common():
        print(f"  {count:5}  {kind}")
    pairs = [c for r in rows for c in r["configs"] if len(c["defines"]) - len(r["configs"][0]["defines"]) >= 2
             or c["label"].count(" ") >= 2]
    print(f"two-group configurations taken from the all-branch graph: "
          f"{sum(1 for c in pairs if c.get('source') == 'select_config')} of {len(pairs)}")
    if args.cases:
        print("\nper case (configurations: equal by select / equal preprocessed again / n/a / differ):")
        for r in rows:
            counts = Counter((c["result"], c.get("source")) for c in r["configs"])
            print(f"  {Path(r['file']).name:<26} {counts[('equal', 'select_config')]:>2} / "
                  f"{counts[('equal', 'repreprocessed')]:>2} / {counts[('n/a', None)]:>2} / "
                  f"{sum(v for (res, _), v in counts.items() if res == 'different'):>2}")
    regions = [(r["file"], region) for r in rows for region in r["config_only"]]
    distinct = {(g["file"], g["start_line"], g["end_line"], g["condition"]) for _, g in regions}
    print(f"\nconfig_only_regions: {len(distinct)} distinct regions, {len(regions)} over all translation units")
    by_reason = Counter()
    seen = set()
    for _, g in regions:
        key = (g["file"], g["start_line"], g["end_line"], g["condition"])
        if key in seen:
            continue
        seen.add(key)
        by_reason[reason_kind(g["reason"])] += 1
    for kind, count in by_reason.most_common():
        print(f"  {count:5}  {kind}")
    print(f"\nfiles: {len(rows)}  differences: {bad}  seconds: {time.time() - started:.1f}")
    if not args.cases:
        print(f"configurations per file: the default, every single flip ({sum(r.get('singles', 0) for r in rows)} "
              f"in all) and pairs of flips ({sum(r.get('pairs', 0) for r in rows)} in all; --pairs {args.pairs}, "
              f"--pair-sample {args.pair_sample})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
