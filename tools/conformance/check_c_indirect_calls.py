"""Check the candidate callees of function-pointer calls against what really runs (spec §6.4, §11).

    python tools/conformance/check_c_indirect_calls.py                 # cases + zlib + lua
    python tools/conformance/check_c_indirect_calls.py --target cases  # or zlib / lua, repeatable
    python tools/conformance/check_c_indirect_calls.py --only c039     # cases whose name contains this

The oracle is the program itself.  Each target is compiled with GCC in WSL (``-g -O0 -finstrument-functions``
plus ``c_indirect_recorder.c``) and run; every function entry reports the address it was called from, which
``addr2line`` turns into file:line.  That gives "call site (file, line) → function actually called".  The graph is
built from the same sources (the merged project graph, so a call can reach another unit).  Then:

  (1) soundness: for every recorded call whose site holds an indirect call of the graph, the callee is one of the
      candidates (``complete=True`` site), or one of the candidates or the fallback (``complete=False`` site).
      A call that enters a function from code outside the sources (qsort's comparator, a signal handler, an
      atexit function) must enter a function whose address is taken (``graph.graph["indirect"]``).
      One site is one line (``addr2line`` has no columns): the indirect calls of a line are pooled.
  (2) the cases (tests/conformance/c_indirect_cases): the comment ``/*@ f g */`` on a call's line is the exact
      candidate set (``/*@~ f g */``: the set is not closed and these are the candidates found; ``a.c:h`` names a
      function by file).  Every indirect call of a case must carry one, every comment must meet a call.
  (3) precision: candidates per call (mean, max), the share of complete calls, and, for the executed complete
      sites, the candidates that were never called there.

Exit code 0 only when there is no miss and every case matches.  Waits (checks between targets) while less than 3 GB of memory is free.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
CASES = REPO / "tests" / "conformance" / "c_indirect_cases"
BUILD = Path(os.environ.get("ORION_IND_BUILD", "C:/tmp/orion-ind-build"))
WSL_WORK = "/tmp/orion-ind"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
ANNOTATION = re.compile(r"/\*@(~?)(.*?)\*/")
LUA_SCRIPTS = HERE / "c_indirect_lua"


# -- WSL ----------------------------------------------------------------------------------
def to_wsl(path):
    path = str(path).replace("\\", "/")
    return "/mnt/" + path[0].lower() + path[2:] if len(path) > 1 and path[1] == ":" else path


def wsl(script, timeout=900):
    return subprocess.run(["wsl", "-e", "bash", "-c", script], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


# -- targets --------------------------------------------------------------------------------
class Target:
    def __init__(self, name, source, files, include_dirs=(), defines=(), runs=(), libs=("-lm",), group="cases",
                 only_copy=None):
        self.name, self.source, self.files = name, source, list(files)     # files: relative to source
        self.include_dirs, self.defines, self.runs, self.libs = list(include_dirs), list(defines), list(runs), libs
        self.group = group
        self.root = BUILD / name
        self.only_copy = only_copy


def case_targets(only=None):
    targets = []
    for entry in sorted(CASES.iterdir()):
        if only and only not in entry.name:
            continue
        if entry.is_file() and entry.suffix == ".c":
            targets.append(Target(entry.stem, entry.parent, [entry.name], runs=["{bin}"], only_copy=[entry.name]))
        elif entry.is_dir():
            files = sorted(p.relative_to(entry).as_posix() for p in entry.rglob("*.c"))
            targets.append(Target(entry.name, entry, files, runs=["{bin}"]))
    return targets


def zlib_targets():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["corpora"]["zlib"]
    base = Path(manifest["include_dirs"][0])
    lib = [Path(f).relative_to(base).as_posix() for f in manifest["files"]]
    defines = list(manifest["defines"])
    data = "zlib.h"
    return [
        Target("zlib_minigzip", base, lib + ["test/minigzip.c"], include_dirs=["."], defines=defines, group="zlib",
               runs=["{bin} -c " + data + " > c.gz", "{bin} -d < c.gz > out.txt",
                     "{bin} -f -c " + data + " > f.gz", "{bin} -d < f.gz > out2.txt",
                     "{bin} -h -c " + data + " > h.gz", "{bin} -d < h.gz > out3.txt",
                     "{bin} -R -c " + data + " > r.gz", "{bin} -d < r.gz > out4.txt",
                     "{bin} -F -c " + data + " > fx.gz", "{bin} -d < fx.gz > out5.txt",
                     "{bin} -1 -c deflate.c > d1.gz", "{bin} -d < d1.gz > out6.txt",
                     "{bin} -9 -c inflate.c > d9.gz", "{bin} -d < d9.gz > out7.txt"]),
        Target("zlib_example", base, lib + ["test/example.c"], include_dirs=["."], defines=defines, group="zlib",
               runs=["{bin}"]),
    ]


def lua_targets():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["corpora"]["lua"]
    src = Path(manifest["include_dirs"][0])
    files = [Path(f).relative_to(src).as_posix() for f in manifest["files"] if Path(f).name != "luac.c"]
    scripts = sorted(LUA_SCRIPTS.glob("*.lua")) if LUA_SCRIPTS.is_dir() else []
    runs = [f"{{bin}} {to_wsl(p)}" for p in scripts] or ["{bin} -e 'print(1)'"]
    return [Target("lua", src, files, include_dirs=["."], defines=["LUA_USE_POSIX"] + list(manifest["defines"]),
                   runs=runs, group="lua")]


# -- the graph --------------------------------------------------------------------------------
def build_graph(target):
    from orionparser.graph.project import build_project

    files = [str(target.root / f) for f in target.files]
    include = [str(target.root / d) for d in target.include_dirs]
    defines = list(target.defines)
    start = time.time()
    g = build_project(files, include_dirs=include, defines=OVERRIDE + defines, root=target.root, jobs=1,
                      use_cache=False, undefines=[d.split("=", 1)[0] for d in OVERRIDE])
    failed = [u for u in g.graph["units"] if u.get("error")]
    return g, failed, time.time() - start


def rel(root, file):
    from orionparser.graph.model import id_path

    return id_path(file, root)


def graph_facts(g, root):
    """(indirect calls, direct calls by line, functions) of the graph; calls in system headers left out."""
    from orionparser.graph import model as M

    nodes = g.nodes
    indirect, direct = [], defaultdict(set)
    for node, data in nodes(data=True):
        if data["kind"] != M.CALL or data.get("in_system_header"):
            continue
        file = rel(root, data["file"])
        if data["resolved"] == M.FUNCPTR:
            verdict = data.get("indirect") or {"complete": True, "reasons": [], "fallback": []}
            targets = {fid(nodes, root, v) for _, v, d in g.out_edges(node, data=True)
                       if d["layer"] == M.CALL_LAYER and d.get("resolution") == M.INDIRECT}
            indirect.append({"node": node, "file": file, "line": data["line"], "end": data.get("end_line", data["line"]),
                             "text": data["text"], "complete": verdict["complete"], "reasons": verdict["reasons"],
                             "cands": targets, "fallback": {fid(nodes, root, f) for f in verdict["fallback"]}})
        else:
            for _, v, d in g.out_edges(node, data=True):
                if d["layer"] == M.CALL_LAYER and nodes[v]["kind"] == M.FUNC:
                    for line in range(data["line"], data.get("end_line", data["line"]) + 1):
                        direct[(file, line)].add(nodes[v]["name"])
    return indirect, direct


def fid(nodes, root, node):
    data = nodes[node]
    return (data["name"], rel(root, data["file"]) if data["kind"] == "Func" else "")


# -- the run ----------------------------------------------------------------------------------
def compile_and_run(target, log):
    work = f"{WSL_WORK}/{target.name}"
    recorder = to_wsl(HERE / "c_indirect_recorder.c")
    sources = " ".join(target.files)
    includes = " ".join(f"-I{d}" for d in target.include_dirs)
    defines = " ".join(f"-D{d}" for d in target.defines)
    libs = " ".join(target.libs)
    script = (f"rm -rf {work} && mkdir -p {work} && cp -r {to_wsl(target.root)}/. {work}/ && cd {work} && "
              f"gcc -g -O0 -w -no-pie -fno-pie -finstrument-functions -fno-omit-frame-pointer {includes} {defines} "
              f"{sources} -o ind.bin -x c {recorder} {libs} 2>&1 | tail -20; test -x ind.bin")
    result = wsl(script)
    if result.returncode != 0:
        log(f"   gcc failed: {result.stdout[-1500:]}{result.stderr[-500:]}")
        return None
    records = []
    for index, run in enumerate(target.runs):
        out = f"{work}/rec{index}.txt"
        command = f"IND_OUT={out} timeout 300 " + run.replace("{bin}", "./ind.bin") + f" 2>run{index}.err"
        if ">" not in run:
            command = command.replace(f" 2>run{index}.err", f" > /dev/null 2>run{index}.err")
        wsl(f"cd {work} && {command}", timeout=400)
        got = wsl(f"cd {work} && cat rec{index}.txt 2>/dev/null")
        if not got.stdout.strip():
            log(f"   run {index} ({run[:50]!r}): no record (crash or _exit); stderr: "
                f"{wsl(f'cd {work}; head -c 300 run{index}.err').stdout.strip()[:200]}")
        records += [line.split() for line in got.stdout.splitlines() if line.strip()]
    return work, records


def resolve_addresses(work, records):
    """{address: (function, file, line)} through addr2line (addresses of call sites are looked up one byte back)."""
    wanted = set()
    for site, fn, _ in records:
        wanted.add(int(site, 16) - 1)
        wanted.add(int(fn, 16))
    ordered = sorted(wanted)
    lines = wsl(f"cd {work} && printf '%s\\n' {' '.join(hex(a) for a in ordered)} | addr2line -e ind.bin -f -a",
                timeout=600).stdout.splitlines()
    resolved = {}
    for index in range(0, len(lines) - 2, 3):
        address = int(lines[index], 16)
        function, where = lines[index + 1], lines[index + 2]
        where = re.sub(r" \(discriminator \d+\)", "", where)
        file, _, line = where.rpartition(":")
        resolved[address] = (function, file, int(line) if line.isdigit() else 0)
    return resolved


def local_file(work, file, target):
    """The path inside the target of an addr2line file, or None when it is outside (libc, system headers)."""
    if file in ("??", ""):
        return None
    for prefix in (work + "/", "./"):
        if file.startswith(prefix):
            file = file[len(prefix):]
    if file.startswith("/"):
        return None
    return file


# -- comparing ----------------------------------------------------------------------------------
def parse_annotations(target):
    """{(file, line): (incomplete, [names])} of the sources of a case."""
    found = {}
    for file in target.files:
        text = (target.root / file).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            match = ANNOTATION.search(line)
            if match:
                names = [] if match[2].strip() in ("", "-") else match[2].split()
                found[(file, number)] = (match[1] == "~", names)
    return found


def match_name(token, candidate):
    name, file = candidate
    if ":" in token:
        want_file, want_name = token.rsplit(":", 1)
        return want_name == name and file.endswith(want_file)
    return token == name


def check_target(target, args, log):
    stats = {"calls": 0, "complete": 0, "cands": [], "pairs": 0, "misses": 0, "external": 0, "unmapped": 0,
             "direct": 0, "never": 0, "executed_sites": 0, "expect_bad": 0, "records": 0, "fallback_hits": 0,
             "cand_hits": 0, "lines": 0, "dynamic": 0}
    shutil.rmtree(target.root, ignore_errors=True)
    if target.only_copy:
        target.root.mkdir(parents=True)
        for name in target.only_copy:
            shutil.copy2(target.source / name, target.root / name)
    else:
        shutil.copytree(target.source, target.root, ignore=shutil.ignore_patterns(".git", "doc", "contrib", "win32",
                        "old", "amiga", "msdos", "os400", "qnx", "watcom", "nintendods", "examples"))
    started = time.time()
    g, failed, seconds = build_graph(target)
    for unit in failed:
        log(f"   graph FAIL {unit['file']}: {unit['error'][:200]}")
        stats["misses"] += 1
    indirect, direct = graph_facts(g, target.root)
    summary = g.graph.get("indirect", {})
    stats["calls"] = len(indirect)
    stats["complete"] = sum(1 for c in indirect if c["complete"])
    stats["cands"] = [len(c["cands"]) for c in indirect]
    log(f"== {target.name}: {len(target.files)} files, graph {g.number_of_nodes()} nodes {seconds:.1f}s, "
        f"{len(indirect)} indirect calls ({stats['complete']} complete), whole_program={summary.get('whole_program')}")
    problems = []
    # -- (2) the annotations of the cases
    if target.group == "cases":
        expected = parse_annotations(target)
        by_line = defaultdict(list)
        for call in indirect:
            by_line[(call["file"], call["line"])].append(call)
        for key, calls in by_line.items():
            if key not in expected:
                problems.append(f"{key[0]}:{key[1]}: indirect call without a /*@ */ comment: {calls[0]['text']}")
                continue
            incomplete, names = expected[key]
            for call in calls:
                if call["complete"] == incomplete:
                    problems.append(f"{key[0]}:{key[1]} {call['text']}: complete={call['complete']} "
                                    f"({call['reasons']}), expected {'incomplete' if incomplete else 'complete'}")
                got = call["cands"]
                missing = [t for t in names if not any(match_name(t, c) for c in got)]
                extra = sorted(c for c in got if not any(match_name(t, c) for t in names))
                if missing or extra:
                    problems.append(f"{key[0]}:{key[1]} {call['text']}: candidates {sorted(got)}; "
                                    f"missing {missing}, extra {extra}")
        for key in expected:
            if key not in by_line:
                problems.append(f"{key[0]}:{key[1]}: a /*@ */ comment but no indirect call in the graph")
    stats["expect_bad"] = len(problems)
    # -- (1) the run
    ran = compile_and_run(target, log) if not args.no_run else None
    if ran is not None:
        work, records = ran
        stats["records"] = len(records)
        resolved = resolve_addresses(work, records) if records else {}
        observed = defaultdict(set)         # (file, line) -> {callee}
        by_file_line = defaultdict(list)
        for call in indirect:
            for line in range(call["line"], call["end"] + 1):
                by_file_line[(call["file"], line)].append(call)
        addr_taken = {(g.nodes[f]["name"], rel(target.root, g.nodes[f]["file"]))
                      for f in summary.get("address_taken", []) + summary.get("escaped", []) if f in g.nodes}
        seen_pairs = set()
        counts = defaultdict(int)
        indirect_pairs = set()
        all_direct = set().union(*direct.values()) if direct else set()
        for site, fn, count in records:
            callee = resolved.get(int(fn, 16))
            where = resolved.get(int(site, 16) - 1)
            if callee is None:
                continue
            callee_id = (callee[0], local_file(work, callee[1], target) or "")
            site_file = local_file(work, where[1], target) if where else None
            if site_file is None:                       # called from outside the sources
                if callee[0] == "main" or not callee_id[1]:
                    continue
                stats["external"] += 1
                if callee_id not in addr_taken:
                    problems.append(f"MISS external entry of {callee_id} whose address is not taken")
                    stats["misses"] += 1
                continue
            key = (site_file, where[2])
            counts[(key, callee_id)] += int(count)
            if (key, callee_id) in seen_pairs:
                continue
            seen_pairs.add((key, callee_id))
            calls = by_file_line.get(key)
            if not calls:
                if callee[0] in direct.get(key, ()):
                    stats["direct"] += 1
                elif callee[0] in all_direct:
                    stats["direct"] += 1          # a call spelled in a macro: its place is the macro's, not this line
                else:
                    stats["unmapped"] += 1
                    stats["misses"] += 1
                    problems.append(f"MISS {key[0]}:{key[1]}: a call of {callee_id} that no call of the graph covers")
                continue
            if callee[0] in direct.get(key, ()) and not any(callee_id in c["cands"] for c in calls):
                stats["direct"] += 1
                continue
            stats["pairs"] += 1
            indirect_pairs.add((key, callee_id))
            observed[key].add(callee_id)
            pooled = set().union(*(c["cands"] for c in calls))
            if callee_id in pooled:
                stats["cand_hits"] += 1
                continue
            fallback = set().union(*(c["fallback"] for c in calls if not c["complete"]))
            if any(not c["complete"] for c in calls) and callee_id in fallback:
                stats["fallback_hits"] += 1
                continue
            stats["misses"] += 1
            kind = "complete" if all(c["complete"] for c in calls) else "incomplete"
            problems.append(f"MISS {key[0]}:{key[1]} ({kind}) calls {callee_id}; candidates {sorted(pooled)}; "
                            f"{calls[0]['text']}")
        # -- (3) never called candidates at executed complete sites
        for key, got in observed.items():
            calls = by_file_line[key]
            stats["executed_sites"] += 1
            if all(c["complete"] for c in calls):
                pooled = set().union(*(c["cands"] for c in calls))
                stats["never"] += len(pooled - got)
        stats["lines"] = len(observed)
        stats["dynamic"] = sum(counts[pair] for pair in indirect_pairs)
    for problem in problems[: args.show]:
        log("   " + problem)
    if len(problems) > args.show:
        log(f"   … {len(problems) - args.show} more")
    log(f"   {target.name}: calls {stats['calls']}, recorded {stats['records']}, site/callee pairs {stats['pairs']}, "
        f"external entries {stats['external']}, misses {stats['misses']}, expectation problems {stats['expect_bad']}, "
        f"{time.time() - started:.1f}s")
    return stats, problems


def free_memory_gb():
    try:
        out = subprocess.run(["powershell", "-c", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out.replace(",", "."))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 99.0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", action="append", choices=("cases", "zlib", "lua"))
    parser.add_argument("--only", help="cases whose name contains this")
    parser.add_argument("--no-run", action="store_true", help="only the graph and the case comments")
    parser.add_argument("--show", type=int, default=40)
    parser.add_argument("--show-unmapped", action="store_true")
    args = parser.parse_args(argv)
    selected = args.target or ["cases", "zlib", "lua"]
    targets = []
    if "cases" in selected:
        targets += case_targets(args.only)
    if "zlib" in selected:
        targets += zlib_targets()
    if "lua" in selected:
        targets += lua_targets()
    BUILD.mkdir(parents=True, exist_ok=True)
    total = defaultdict(int)
    candidates, per_group = [], defaultdict(lambda: defaultdict(int))
    exit_code = 0
    for target in targets:
        while target.group != "cases" and free_memory_gb() < 3.0:
            print("   waiting for 3 GB of free memory …", flush=True)
            time.sleep(30)
        stats, problems = check_target(target, args, lambda text: print(text, flush=True))
        for key in ("calls", "complete", "records", "pairs", "external", "misses", "expect_bad", "never",
                    "executed_sites", "fallback_hits", "cand_hits", "direct", "unmapped", "dynamic"):
            total[key] += stats[key]
            per_group[target.group][key] += stats[key]
        candidates += stats["cands"]
        if stats["misses"] or stats["expect_bad"]:
            exit_code = 1
    names = ", ".join(sorted({t.group for t in targets}))
    mean = sum(candidates) / len(candidates) if candidates else 0.0
    share = 100.0 * total["complete"] / total["calls"] if total["calls"] else 0.0
    print()
    for group, values in per_group.items():
        print(f"[{group}] indirect calls {values['calls']}, complete {values['complete']}, recorded site/callee "
              f"pairs {values['pairs']} ({values['dynamic']} executions; in candidates {values['cand_hits']}, in fallback only "
              f"{values['fallback_hits']}), entered from outside {values['external']}, misses {values['misses']}, "
              f"expectation problems {values['expect_bad']}, candidates never called at executed complete sites "
              f"{values['never']}")
    print(f"SUMMARY targets={len(targets)} ({names}) call_sites={total['calls']} recorded_calls={total['pairs']} executions={total['dynamic']} "
          f"misses={total['misses']} expectation_problems={total['expect_bad']} candidates_mean={mean:.2f} "
          f"candidates_max={max(candidates, default=0)} complete={total['complete']}/{total['calls']} ({share:.1f}%) "
          f"never_called_candidates={total['never']} unmapped_sites={total['unmapped']}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
