"""Fetch the C corpora used to verify the C graph, preprocess them, run the Clang oracle.

    python tools/conformance/fetch_c_corpus.py [fetch]      download, verify SHA-256, extract, write manifest.json
    python tools/conformance/fetch_c_corpus.py preprocess   WSL GNU cpp -E -> <root>/pp/<corpus>/<rel>.i
    python tools/conformance/fetch_c_corpus.py oracle       Clang oracle on every .i -> <root>/oracle/<corpus>/<rel>.json
    python tools/conformance/fetch_c_corpus.py derive --target builtin:x86_64 [--corpus NAME ...] [--from-root DIR]
        a second corpus root (ORION_C_CORPUS=<new root>) over the same sources for a built-in target: manifest.json
        (the chosen corpora; cpp_flags = ``-undef -nostdinc -isystem <the target's headers> -include predef.h``,
        clang_target = the oracle's triple) and predef.h (the target's predefined macros); then run
        preprocess / oracle with that ORION_C_CORPUS.

The root is ``C:/tmp/orion-c-corpus`` (override with ORION_C_CORPUS); it is never inside the repository.
Local corpora (beginners-C-program-examples, vscode-triview/samples) are referenced in place and never modified.
"""
import argparse
import collections
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
HERE = Path(__file__).resolve().parent

# sha256 pinned from the first fetch (None would mean 'print the digest only').
DOWNLOADS = {
    "zlib": {
        "version": "1.3.1 (commit 51b7f2abdade71cd9bb0e7a373ef2610ec6f9daf)",
        "url": "https://codeload.github.com/madler/zlib/tar.gz/51b7f2abdade71cd9bb0e7a373ef2610ec6f9daf",
        "sha256": "d9e270d46252734aa49770fbc544125391617956266f220bd63216c834f3a522",
        "archive": "zlib.tar.gz",
        "glob": "zlib-*/*.c",
    },
    "c-testsuite": {
        "version": "commit 5c7275656d751de0e68b2d340a95b5681858ed07",
        "url": "https://codeload.github.com/c-testsuite/c-testsuite/tar.gz/5c7275656d751de0e68b2d340a95b5681858ed07",
        "sha256": "010008bf4b5671f947ae7e8d693a1c959a4a4d795fa7227c0abb1f95de45f7e7",
        "archive": "c-testsuite.tar.gz",
        "glob": "c-testsuite-*/tests/single-exec/*.c",
    },
    "lua": {
        "version": "5.4.7",
        "url": "https://www.lua.org/ftp/lua-5.4.7.tar.gz",
        "sha256": "9fbf5e28ef86c69858f6d3d34eccc32e911c1a28b4120ff3e84aaa70cfbf1e30",
        "archive": "lua-5.4.7.tar.gz",
        "glob": "lua-5.4.7/src/*.c",
    },
    "sqlite": {
        "version": "amalgamation 3.46.1",
        "url": "https://www.sqlite.org/2024/sqlite-amalgamation-3460100.zip",
        "sha256": "77823cb110929c2bcb0f5d48e4833b5c59a8a6e40cdea3936b99e199dbbe5784",
        "archive": "sqlite-amalgamation-3460100.zip",
        "glob": "sqlite-amalgamation-3460100/*.c",
    },
}
LOCAL = {
    "beginners-C-program-examples": Path("C:/workspace/beginners-C-program-examples"),
    "vscode-triview-samples": Path("C:/workspace/vscode-triview/samples"),
}
# Extra preprocessor flags per corpus (include dirs are added automatically).
# zlib: same hosted configuration as check_c17.py.  sqlite: strict -std=c17 hides POSIX declarations (fileno).
DEFINES = {"zlib": ["HAVE_UNISTD_H", "_POSIX_C_SOURCE=200809L"], "sqlite": ["_POSIX_C_SOURCE=200809L"]}
# Why the GCC version is overridden: glibc 2.35 headers assume GCC features Clang 18 lacks: for
# __GNUC__ >= 11 they emit __attribute__((__malloc__ (dealloc, n))), for >= 7 they use the native
# _Float32/_Float64 types.  Claiming GCC 4.2.1 (what Clang itself reports) selects the portable spellings.
# Empty stand-ins for non-standard headers that some local samples include (MS-DOS <conio.h>).
# The directory lives under ROOT, never in the sample repository; it is added with -I only for the
# corpora listed here.  getch() & co. then become implicit function declarations (lenient tier).
STUB_HEADERS = {"beginners-C-program-examples": ["conio.h"]}
STUB_DIR = ROOT / "stub-include"
CPP_FLAGS = ["-E", "-std=c17", "-D__GNUC__=4", "-D__GNUC_MINOR__=2", "-D__GNUC_PATCHLEVEL__=1"]
# a root made by ``derive`` carries its own flags (the original manifest holds exactly the list above)
try:
    CPP_FLAGS = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8")).get("cpp_flags", CPP_FLAGS)
except (OSError, ValueError):
    pass


def to_wsl(path):
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m else p


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tree_digest(files):
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(str(f).encode("utf-8", "replace") + b"\0" + sha256_file(f).encode())
    return h.hexdigest()


def download(name, spec):
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "downloads").mkdir(exist_ok=True)
    archive = ROOT / "downloads" / spec["archive"]
    if not archive.exists():
        print("downloading", spec["url"])
        req = urllib.request.Request(spec["url"], headers={"User-Agent": "orion-corpus-fetch"})
        with urllib.request.urlopen(req, timeout=120) as r, open(archive, "wb") as f:
            while True:
                block = r.read(1 << 20)
                if not block:
                    break
                f.write(block)
    digest = sha256_file(archive)
    if spec["sha256"] is None:
        print("UNPINNED %s sha256=%s  (paste into DOWNLOADS[%r]['sha256'])" % (spec["archive"], digest, name))
    elif digest != spec["sha256"]:
        raise SystemExit("SHA-256 MISMATCH for %s: expected %s got %s" % (spec["archive"], spec["sha256"], digest))
    else:
        print("verified", spec["archive"], digest)
    return archive, digest


def extract(name, archive):
    dest = ROOT / "src" / name
    marker = dest / ".extracted"
    if marker.exists():
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for member in z.namelist():
                target = (dest / member).resolve()
                if dest.resolve() not in target.parents and target != dest.resolve():
                    raise SystemExit("unsafe zip member " + member)
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    marker.write_text("ok")
    return dest


def cmd_fetch(_args):
    manifest = {"root": str(ROOT).replace("\\", "/"), "cpp_flags": CPP_FLAGS, "corpora": {}}
    for name, spec in DOWNLOADS.items():
        archive, digest = download(name, spec)
        src = extract(name, archive)
        files = sorted(p for p in src.glob(spec["glob"]) if p.is_file())
        top = sorted({p.parent for p in files})
        manifest["corpora"][name] = {
            "version": spec["version"], "url": spec["url"], "archive_sha256": digest,
            "root": str(src).replace("\\", "/"), "files": [str(p).replace("\\", "/") for p in files],
            "include_dirs": [str(p).replace("\\", "/") for p in top] if name != "c-testsuite" else [],
            "defines": DEFINES.get(name, []),
        }
    for name, path in LOCAL.items():
        files = sorted(p for p in path.rglob("*.c") if p.is_file())
        manifest["corpora"][name] = {
            "version": "local, not copied", "url": None,
            "tree_sha256": tree_digest(files),   # informational; local trees are not pinned
            "root": str(path).replace("\\", "/"), "files": [str(p).replace("\\", "/") for p in files],
            "include_dirs": [], "defines": DEFINES.get(name, []),
        }
        if name in STUB_HEADERS:
            STUB_DIR.mkdir(parents=True, exist_ok=True)
            for header in STUB_HEADERS[name]:
                (STUB_DIR / header).write_text("", encoding="utf-8")
            stub = str(STUB_DIR).replace(chr(92), "/")
            manifest["corpora"][name]["include_dirs"].append(stub)
            manifest["corpora"][name]["stub_headers"] = {
                "dir": stub, "headers": STUB_HEADERS[name],
                "note": "empty headers standing in for non-standard ones; not part of the sample tree"}
    for c in manifest["corpora"].values():
        c["origin_markers"] = {f: to_wsl(f) for f in c["files"]}  # path spelled in the .i line markers
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, c in manifest["corpora"].items():
        print("%-32s %4d .c files" % (name, len(c["files"])))
    return 0


def load_manifest():
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))


def rel_of(corpus, f):
    return os.path.relpath(f, corpus["root"]).replace("\\", "/")


def i_path(name, corpus, f):
    rel = rel_of(corpus, f)
    return ROOT / "pp" / name / (rel[:-2] + ".i" if rel.endswith(".c") else rel + ".i")


def classify(err):
    for line in err.splitlines():
        m = re.search(r"fatal error: (.+?): No such file or directory", line)
        if m:
            return "missing header: " + m.group(1)
        m = re.search(r"#error (.*)", line)
        if m:
            return "#error: " + m.group(1)[:60]
        m = re.search(r"error: (.*)", line)
        if m:
            return "error: " + re.sub(r"\d+", "N", m.group(1))[:80]
    return "unknown (rc!=0): " + err.strip()[:80]


def preprocess_one(args):
    name, corpus, f, flags = args
    out = i_path(name, corpus, f)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["wsl", "-e", "cpp", *flags]
    for d in corpus["include_dirs"]:
        cmd += ["-I", to_wsl(d)]
    for d in corpus["defines"]:
        cmd += ["-D" + d]
    cmd += [to_wsl(f), "-o", to_wsl(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        if out.exists():
            out.unlink()
        errors = [line for line in r.stderr.splitlines() if "error" in line]   # keep file:line: error: …
        return name, f, None, classify(r.stderr), "\n".join(errors or [r.stderr.strip()])[:400]
    stub = corpus.get("stub_headers")
    used = []
    if stub:
        marker = to_wsl(stub["dir"]).encode()
        with open(out, "rb") as handle:
            used = sorted({line.split(b'"')[1].decode().rsplit("/", 1)[-1] for line in handle
                           if line.startswith(b"#") and marker in line})
    return name, f, str(out).replace(chr(92), "/"), None, used


def cmd_preprocess(args):
    manifest = load_manifest()
    jobs, seen = [], {}
    for name, c in manifest["corpora"].items():
        for f in c["files"]:
            key = (name, str(i_path(name, c, f)).lower())
            if key in seen:
                print("COLLISION", f, seen[key])
            seen[key] = f
            jobs.append((name, c, f, manifest["cpp_flags"]))
    report = {"ok": collections.Counter(), "fail": collections.Counter(), "reasons": collections.defaultdict(collections.Counter),
              "failures": [], "files": {}}
    t0 = time.time()
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        for name, f, out, reason, err in ex.map(preprocess_one, jobs):
            if out:
                report["ok"][name] += 1
                report["files"][f] = out
                if err:
                    report.setdefault("stub_used", {})[f] = err
            else:
                report["fail"][name] += 1
                report["reasons"][name][reason] += 1
                report["failures"].append({"corpus": name, "file": f, "reason": reason, "stderr": err})
    report["seconds"] = round(time.time() - t0, 1)
    report = {k: (dict(v) if isinstance(v, collections.Counter) else v) for k, v in report.items()}
    report["reasons"] = {k: dict(v) for k, v in report["reasons"].items()}
    (ROOT / "pp_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    for name in manifest["corpora"]:
        print("%-32s ok=%-4d fail=%-4d %s" % (name, report["ok"].get(name, 0), report["fail"].get(name, 0),
                                              report["reasons"].get(name, {})))
    for x in report["failures"]:
        print("FAIL [%s] %s -> %s" % (x["corpus"], x["file"], x["reason"]))
    print("preprocess seconds:", report["seconds"])
    return 0


def _load_oracle():
    spec = importlib.util.spec_from_file_location("c_clang_oracle", HERE / "c_clang_oracle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def oracle_one(job):
    name, rel, i, main, out = job
    mod = _load_oracle()
    res = mod.run_tiered(i, main)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return name, rel, res["accepted"], res["diagnostics"][:1], len(res["functions"]), \
        sum(len(f["calls"]) for f in res["functions"]), res["stats"], res["tier"]


def cmd_oracle(args):
    manifest = load_manifest()
    if manifest.get("clang_target"):
        os.environ["ORION_CLANG_TARGET"] = manifest["clang_target"]     # read by c_clang_oracle in the workers
    pp = json.loads((ROOT / "pp_report.json").read_text(encoding="utf-8"))["files"]
    jobs = []
    for name, c in manifest["corpora"].items():
        for f in c["files"]:
            if f in pp:
                rel = rel_of(c, f)
                jobs.append((name, rel, pp[f], c["origin_markers"][f],
                             str(ROOT / "oracle" / name / (rel[:-2] + ".json"))))
    big = [j for j in jobs if os.path.getsize(j[2]) > 20_000_000]
    small = [j for j in jobs if j not in big]
    rows, t0 = [], time.time()
    with cf.ProcessPoolExecutor(args.jobs) as ex:
        rows += list(ex.map(oracle_one, small))
    for j in big:   # huge TUs one at a time (clang + stream parser memory)
        rows.append(oracle_one(j))
    summary = {}
    for name, rel, ok, diag, nf, nc, st, tier in rows:
        s = summary.setdefault(name, {"files": 0, "accepted": 0, "accepted_lenient": 0, "rejected": 0,
                                      "functions": 0, "calls": 0,
                                      "functions_accepted_only": 0, "calls_accepted_only": 0,
                                      "reject_reasons": collections.Counter(), "rejected_files": [],
                                      "presumed_mismatch": 0})
        s["files"] += 1
        s["functions"] += nf
        s["calls"] += nc
        s["presumed_mismatch"] += st["presumed_mismatch"]
        if ok:
            s["accepted"] += 1
            s["accepted_lenient"] += tier == "lenient"
            s["functions_accepted_only"] += nf
            s["calls_accepted_only"] += nc
        else:
            s["rejected"] += 1
            msg = re.sub(r"\d+", "N", diag[0]["message"]) if diag else "?"
            s["reject_reasons"][msg[:100]] += 1
            s["rejected_files"].append(rel)
    for s in summary.values():
        s["reject_reasons"] = dict(s["reject_reasons"].most_common())
    summary["_seconds"] = round(time.time() - t0, 1)
    summary["_per_file_stats"] = {r[0] + "/" + r[1]: r[6] for r in rows if r[6]["seconds"] > 5}
    (ROOT / "oracle_summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, s in summary.items():
        if name.startswith("_"):
            continue
        print("%-32s files=%-4d accepted=%-4d (lenient %d) rejected=%-4d functions=%-6d calls=%-7d "
              "(accepted only: %d / %d) mismatch=%d"
              % (name, s["files"], s["accepted"], s["accepted_lenient"], s["rejected"], s["functions"], s["calls"],
                 s["functions_accepted_only"], s["calls_accepted_only"], s["presumed_mismatch"]))
        for k, v in s["reject_reasons"].items():
            print("      %4d  %s" % (v, k))
    print("oracle seconds:", summary["_seconds"])
    for k, v in summary["_per_file_stats"].items():
        print("slow:", k, v)
    return 0


# macros GNU cpp keeps with -undef (it defines them itself, from -std): not written to predef.h
_KEPT_BY_UNDEF = {"__STDC__", "__STDC_VERSION__", "__STDC_HOSTED__", "__STDC_UTF_16__", "__STDC_UTF_32__"}


def cmd_derive(args):
    """A root for a built-in target: the same sources, flags that make GNU cpp use the target's headers."""
    sys.path.insert(0, str(HERE.parents[1] / "src"))
    from orionparser.languages.c.targets import find_target
    folder, _ = find_target(args.target)
    profile = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
    source = json.loads((Path(args.from_root) / "manifest.json").read_text(encoding="utf-8"))
    ROOT.mkdir(parents=True, exist_ok=True)
    lines = ["#define %s %s" % (head, body) for head, body in profile["predefined"]
             if head.split("(")[0] not in _KEPT_BY_UNDEF]
    lines.append("#include <%s>" % profile["pre_include"])
    (ROOT / "predef.h").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    include = os.path.join(str(folder), profile.get("sysroot", "sysroot"),
                           *profile["system_dirs"][0]["path"].strip("/").split("/"))
    triple = profile["clang_target"]
    manifest = {"root": str(ROOT).replace("\\", "/"), "target": args.target, "clang_target": triple,
                "cpp_flags": ["-E", "-std=c17", "-undef", "-nostdinc", "-isystem", to_wsl(include),
                              "-include", to_wsl(ROOT / "predef.h")], "corpora": {}}
    for name, corpus in source["corpora"].items():
        if args.corpus and name not in args.corpus:
            continue
        manifest["corpora"][name] = corpus
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    print("derived %s: %d corpora, %s, flags %s" % (ROOT, len(manifest["corpora"]), triple, manifest["cpp_flags"]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?", default="fetch", choices=["fetch", "preprocess", "oracle", "derive"])
    ap.add_argument("-j", "--jobs", type=int, default=8)
    ap.add_argument("--target", help="derive: builtin:<name> or a target folder")
    ap.add_argument("--corpus", action="append", help="derive: only these corpora (default: all)")
    ap.add_argument("--from-root", default="C:/tmp/orion-c-corpus", help="derive: the root to copy the sources from")
    args = ap.parse_args(argv)
    return {"fetch": cmd_fetch, "preprocess": cmd_preprocess, "oracle": cmd_oracle,
            "derive": cmd_derive}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
