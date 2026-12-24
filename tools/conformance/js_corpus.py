"""The pinned public JavaScript / TypeScript projects (js_corpus.json): fetch, install, case lists, checks, tests.

    python tools/conformance/js_corpus.py fetch    [NAME ...]   source archives -> $ORION_JS_CORPUS/projects/NAME
    python tools/conformance/js_corpus.py install  [NAME ...]   test dependencies (npm ci --ignore-scripts)
    python tools/conformance/js_corpus.py cases    [NAME ...]   case lists for check_js_ast.py / check_ts_ast.py
    python tools/conformance/js_corpus.py check    [NAME ...]   whole-tree comparison, one list at a time, resumable
    python tools/conformance/js_corpus.py report   [NAME ...]   the table of the results of `check`
    python tools/conformance/js_corpus.py test     [NAME ...]   the projects' own tests under the pinned Node.js

The folder is $ORION_JS_CORPUS (default $ORION_LANG/corpus), outside the repository:
    archives/  projects/NAME/  cases/NAME-{js,ts}.json  cases/NAME-held.json  state/  results/

The projects' code is untrusted data.  Nothing of a package runs while it is installed (--ignore-scripts); only the
test command written in js_corpus.json is run, with an empty environment, a temporary HOME and, where `unshare` is
available, no network but the loopback device.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "js_corpus.json"
LOCKS = HERE / "js_corpus_locks"
ORION_LANG = Path(os.environ.get("ORION_LANG", "/opt/orion-env/lang"))
ROOT = Path(os.environ.get("ORION_JS_CORPUS", ORION_LANG / "corpus"))

JS_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx")
TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")
# folders that hold dependencies or build output (javascript-property-graph-spec.md 13.1)
SKIPPED_FOLDERS = ("node_modules", "dist", "build", "out", "coverage")


def projects(names):
    listed = json.loads(MANIFEST.read_text(encoding="utf-8"))["projects"]
    unknown = set(names) - {p["name"] for p in listed}
    if unknown:
        raise SystemExit(f"not in js_corpus.json: {', '.join(sorted(unknown))}")
    return [p for p in listed if not names or p["name"] in names]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def archive_path(project):
    return ROOT / "archives" / f"{project['name']}-{project['commit'][:12]}.tar.gz"


def project_path(project):
    return ROOT / "projects" / project["name"]


def fetch(project):
    archive = archive_path(project)
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.is_file() or sha256(archive) != project["sha256"]:
        url = f"https://codeload.github.com/{project['repository']}/tar.gz/{project['commit']}"
        partial = archive.with_suffix(".partial")
        subprocess.run(["curl", "-fsSL", "--retry", "4", "--retry-delay", "5", "-o", str(partial), url], check=True)
        if sha256(partial) != project["sha256"]:
            raise SystemExit(f"SHA-256 mismatch: {url}")
        partial.replace(archive)
    target = project_path(project)
    marker = target / ".orion-corpus"
    if marker.is_file() and marker.read_text(encoding="utf-8") == project["sha256"]:
        print(f"{project['name']}: present")
        return
    partial = target.with_name(target.name + ".partial")
    for folder in (partial, target):
        if folder.exists():
            shutil.rmtree(folder)
    partial.mkdir(parents=True)
    with tarfile.open(archive) as package:
        members = []
        for member in package:
            member.name = member.name.partition("/")[2]          # drop the "<repository>-<commit>/" folder
            if member.name:
                members.append(member)
        package.extractall(partial, members=members, filter="data")
    (partial / ".orion-corpus").write_text(project["sha256"], encoding="utf-8")
    partial.rename(target)
    print(f"{project['name']}: {project['version']} unpacked")


def npm_environment():
    env = dict(os.environ)
    env["PATH"] = f"{ORION_LANG / 'node' / 'bin'}{os.pathsep}{env['PATH']}"
    env["npm_config_cache"] = str(ORION_LANG / "npm-cache")
    return env


def install(project):
    how = project.get("install")
    if not how:
        return
    target = project_path(project)
    if not (target / ".orion-corpus").is_file():
        raise SystemExit(f"{project['name']}: run `fetch` first")
    lock_folder = target if how == "own-lock" else LOCKS / project["name"]
    digest = sha256(lock_folder / "package-lock.json")
    modules = target / "node_modules"
    marker = modules / ".orion-lock"
    if marker.is_file() and marker.read_text(encoding="utf-8") == digest:
        print(f"{project['name']}: dependencies present")
        return
    if modules.exists():
        shutil.rmtree(modules)
    command = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    if how == "own-lock":
        subprocess.run(command, cwd=target, env=npm_environment(), check=True, stdout=subprocess.DEVNULL)
    else:
        # install beside the project and move node_modules in: the project's own package.json stays as published
        with tempfile.TemporaryDirectory(dir=ROOT) as work:
            for name in ("package.json", "package-lock.json"):
                shutil.copy(lock_folder / name, work)
            subprocess.run(command, cwd=work, env=npm_environment(), check=True, stdout=subprocess.DEVNULL)
            (Path(work) / "node_modules").rename(modules)
    marker.write_text(digest, encoding="utf-8")
    print(f"{project['name']}: dependencies installed")


def read(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def archive_files(project):
    """{path: bytes} of the regular files of the pinned archive (tests may write into the unpacked folder)."""
    files = {}
    with tarfile.open(archive_path(project)) as package:
        for member in package:
            if member.isfile():
                files[member.name.partition("/")[2]] = package.extractfile(member).read()
    return files


def excluded(path, files):
    parts = path.split("/")
    for folder in parts[:-1]:
        if folder in SKIPPED_FOLDERS or folder.startswith("."):
            return "folder " + ("." if folder.startswith(".") else folder)
    name = parts[-1]
    data = files[path]
    if name.endswith(".min.js") or (name.endswith(JS_SUFFIXES) and len(data) > 5000
                                    and len(data) / (data.count(b"\n") + 1) > 500):
        return "minified"
    if name.endswith((".js", ".jsx")):
        stem = path.rsplit(".", 1)[0]
        if any(stem + suffix in files for suffix in (".ts", ".tsx")):
            return "output of the .ts beside it"
    return None


def package_type(path, files):
    """The "type" of the nearest package.json above `path`: "module", "commonjs" or None."""
    folder = posixpath.dirname(path)
    while True:
        manifest = posixpath.join(folder, "package.json") if folder else "package.json"
        if manifest in files:
            try:
                value = json.loads(read(files[manifest])).get("type")
            except (ValueError, AttributeError):
                value = None
            return value if value in ("module", "commonjs") else None
        if not folder:
            return None
        folder = posixpath.dirname(folder)


def classify(sources):
    if not sources:
        return []
    with tempfile.TemporaryDirectory() as work:
        listing = Path(work) / "files.json"
        listing.write_text(json.dumps(sources), encoding="utf-8")
        output = subprocess.run([str(ORION_LANG / "node" / "bin" / "node"), str(HERE / "js_corpus_goals.cjs"),
                                 str(listing)], cwd=HERE, check=True, capture_output=True, text=True).stdout
    return json.loads(output)


def goal_of(path, kind_of_package, reading):
    """(kind, goal, held reason).  `goal` is what check_js_ast.py takes; a held file is not compared."""
    if path.endswith(".jsx"):
        return "jsx", None, "jsx: .jsx (stage J10)"
    if path.endswith(".mjs"):
        kind, goal = "module", "module"
    elif path.endswith(".cjs"):
        kind, goal = "commonjs", "script"
    elif kind_of_package:
        kind, goal = kind_of_package, "module" if kind_of_package == "module" else "script"
    elif reading["script"]:
        kind, goal = "commonjs", "script"           # no "type": Node reads it as CommonJS first
    elif reading["module"]:
        kind, goal = "module", "module"             # Node's syntax detection
    else:
        kind, goal = "commonjs", "auto"
    if reading["jsx"]:
        return kind, None, "jsx: JSX in a .js file (spec 17 D4)"
    if kind == "commonjs" and not reading["script"] and reading["returnScript"]:
        return kind, None, "commonjs: top-level return"
    if kind == "commonjs" and not reading["script"] and "new.target" in (reading["error"] or ""):
        return kind, None, "commonjs: top-level new.target"
    return kind, goal, None


def build_cases(project):
    name = project["name"]
    files = archive_files(project)
    skipped = collections.Counter()
    js_paths, ts_cases = [], []
    for path in sorted(files):
        if not path.endswith(JS_SUFFIXES + TS_SUFFIXES):
            continue
        reason = excluded(path, files)
        if reason:
            skipped[reason] += 1
        elif path.endswith(TS_SUFFIXES):
            ts_cases.append({"name": posixpath.basename(path), "path": f"{name}/{path}", "source": read(files[path])})
        else:
            js_paths.append(path)
    js_cases, held = [], []
    readings = classify([read(files[path]) for path in js_paths])
    for path, reading in zip(js_paths, readings):
        kind, goal, reason = goal_of(path, package_type(path, files), reading)
        if reason:
            held.append({"path": f"{name}/{path}", "kind": kind, "reason": reason})
        else:
            js_cases.append({"name": posixpath.basename(path), "path": f"{name}/{path}", "kind": kind, "goal": goal,
                             "source": read(files[path])})
    folder = ROOT / "cases"
    folder.mkdir(parents=True, exist_ok=True)
    for suffix, content in (("js", js_cases), ("ts", ts_cases), ("held", held)):
        (folder / f"{name}-{suffix}.json").write_text(json.dumps(content), encoding="utf-8")
    summary = {"js": len(js_cases), "ts": len(ts_cases), "held": dict(collections.Counter(h["reason"] for h in held)),
               "excluded": dict(skipped), "kinds": dict(collections.Counter(c["kind"] for c in js_cases))}
    (folder / f"{name}-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    print(name, json.dumps(summary))


def check(project):
    ok = True
    for language in ("js", "ts"):
        cases = ROOT / "cases" / f"{project['name']}-{language}.json"
        if not cases.is_file():
            raise SystemExit(f"{project['name']}: run `cases` first")
        if not json.loads(cases.read_text(encoding="utf-8")):
            continue
        # the state of one version of one list: a rebuilt list that differs starts over
        state = ROOT / "state" / f"{project['name']}-{language}-{sha256(cases)[:12]}.jsonl"
        command = [sys.executable, str(HERE / f"check_{language}_ast.py"), str(cases), "--state", str(state),
                   "--label", f"{project['name']}-{language}"]
        env = npm_environment()
        env.setdefault("ESTREE_MIN_FREE_GB", "2")
        ok = subprocess.run(command, env=env).returncode == 0 and ok
    return ok


def report(chosen):
    head = ("project", "lang", "listed", "compared", "nodes", "tokens", "reference rejects", "held", "mismatch files",
            "Orion exceptions", "oracle errors")
    print("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
    for project in chosen:
        name = project["name"]
        held = json.loads((ROOT / "cases" / f"{name}-held.json").read_text(encoding="utf-8"))
        for language in ("js", "ts"):
            cases = ROOT / "cases" / f"{name}-{language}.json"
            listed = len(json.loads(cases.read_text(encoding="utf-8")))
            state = ROOT / "state" / f"{name}-{language}-{sha256(cases)[:12]}.jsonl"
            rows = {}
            if state.is_file():
                for line in state.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    rows[row["i"]] = row
            status = collections.Counter(r["status"] for r in rows.values())
            compared = [r for r in rows.values() if r["status"] == "compared"]
            holds = len(held) if language == "js" else 0
            if not listed and not holds:
                continue
            values = (name, language, listed, len(compared), sum(r.get("nodes", 0) for r in compared),
                      sum(r.get("tokens", 0) for r in compared), status["reference-rejects"], holds,
                      sum(1 for r in compared if r["tree"] or r["token"] or r["comment"]), status["orion-exception"],
                      status["oracle-error"])
            print("| " + " | ".join(str(v) for v in values) + " |")


COUNTS = {  # the summary lines of mocha, jest and vitest
    "passed": (r"^\s*(\d+) passing", r"^Tests:.*?(\d+) passed", r"^\s*Tests\s.*?(\d+) passed"),
    "failed": (r"^\s*(\d+) failing", r"^Tests:.*?(\d+) failed", r"^\s*Tests\s.*?(\d+) failed"),
    "skipped": (r"^\s*(\d+) pending", r"^Tests:.*?(\d+) (?:skipped|todo)", r"^\s*Tests\s.*?(\d+) skipped"),
}


# bring the loopback device of a new network namespace up (SIOCGIFFLAGS / SIOCSIFFLAGS), then run the command
LOOPBACK = """
import fcntl, os, socket, struct, sys
with socket.socket() as s:
    flags = struct.unpack("16sH", fcntl.ioctl(s, 0x8913, struct.pack("16sH", b"lo", 0)))[1]
    fcntl.ioctl(s, 0x8914, struct.pack("16sH", b"lo", flags | 1))
os.execv(sys.argv[1], sys.argv[1:])
"""


def test(project):
    if "test" not in project:
        return True
    target = project_path(project)
    command = [str(ORION_LANG / "node" / "bin" / "node"), *project["test"]]
    if shutil.which("unshare") and subprocess.run(["unshare", "-n", "true"], capture_output=True).returncode == 0:
        command = ["unshare", "-n", sys.executable, "-I", "-c", LOOPBACK, *command]
    with tempfile.TemporaryDirectory() as home:
        env = {"PATH": f"{ORION_LANG / 'node' / 'bin'}:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": home, "TMPDIR": home,
               "LANG": "C.UTF-8", "TZ": "UTC", "CI": "1"}
        started = time.perf_counter()
        run = subprocess.run(command, cwd=target, env=env, capture_output=True, text=True, errors="replace",
                             stdin=subprocess.DEVNULL, timeout=1800)
        seconds = time.perf_counter() - started
    output = re.sub(r"\x1b\[[0-9;]*m", "", run.stdout + run.stderr)
    result = {"exit": run.returncode, "seconds": round(seconds, 1)}
    for key, patterns in COUNTS.items():
        result[key] = 0
        for pattern in patterns:
            found = re.findall(pattern, output, re.MULTILINE)
            if found:
                result[key] = int(found[-1])
    folder = ROOT / "results"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"test-{project['name']}.log").write_text(output, encoding="utf-8")
    (folder / f"test-{project['name']}.json").write_text(json.dumps(result), encoding="utf-8")
    print(project["name"], json.dumps(result), flush=True)
    return run.returncode == 0 and result["passed"] > 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("fetch", "install", "cases", "check", "report", "test"))
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    chosen = projects(args.names)
    ROOT.mkdir(parents=True, exist_ok=True)
    if args.action == "report":
        report(chosen)
        return 0
    action = {"fetch": fetch, "install": install, "cases": build_cases, "check": check, "test": test}[args.action]
    results = [action(project) for project in chosen]
    return 1 if False in results else 0


if __name__ == "__main__":
    raise SystemExit(main())
