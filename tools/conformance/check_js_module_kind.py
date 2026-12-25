"""Compare how Orion reads a JavaScript file (Script / Module / CommonJS, accept / reject) with Node 24.20.0.

    python tools/conformance/check_js_module_kind.py kinds [--write-expected OUT.json]
    python tools/conformance/check_js_module_kind.py forms [--write-expected OUT.json]
    python tools/conformance/check_js_module_kind.py pairs [--state OUT.jsonl] [--seed N]
    python tools/conformance/check_js_module_kind.py lines|detect|packages [--count N] [--seed N] [--write-expected OUT.json]
    python tools/conformance/check_js_module_kind.py test262 TEST262.tgz --state OUT.jsonl [--negative]

kinds / forms: every case is a small tree of files.  Node is asked by loading the file (`node FILE`, `require`,
`import`) with js_module_probe.cjs, which records the compilations of that file through the inspector: the last one
says whether Node read it as CommonJS or as a module, and whether it compiled.  Only the cases below are executed.
forms also compares the whole tree of every accepted file with acorn 8.14.1 (CommonJS: allowReturnOutsideFunction
and new.target at the top level; set ORION_ACORN_LATEST to a directory of acorn >= 8.15 to use its
sourceType "commonjs" instead).
lines / detect / packages: random cases (js_random_cases.py), compiled but never executed.
  lines: a statement that ends at a line break and a line that starts with await, yield, let, static, (, / …; the three
    explicit readings against acorn 8.14.1, whole trees.  Where acorn and V8 disagree on accepting, V8 decides.
  detect: `.js` files with top-level await before regular expressions and templates.  V8's first message as CommonJS
    against v8_commonjs.first_error (the files that compile as modules), and the goal against Node's loader.
  packages: broken package.json files; the goal of `export {}` next to them.
  A difference is "outside" when Node accepts a file that Orion and acorn refuse (syntax after ES2024, f()++).
test262: every Script test of the pinned archive that is not a parse/early negative test (--negative: only those),
read as CommonJS, against vm.compileFunction with the five parameters Node gives a CommonJS file.  Resumable.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))
from orionparser.languages.javascript.pipeline import JavaScriptCommonJSPipeline  # noqa: E402
from orionparser.registry import get_pipeline  # noqa: E402
from js_module_cases import forms_cases, kinds_cases, pairs_cases  # noqa: E402
from js_random_cases import await_cases, line_cases, package_cases  # noqa: E402
from orionparser.languages.javascript.node_format import has_esm_syntax, may_be_module  # noqa: E402
from orionparser.languages.javascript.pipeline import JavaScriptPipeline  # noqa: E402
from orionparser.languages.javascript.v8_commonjs import first_error  # noqa: E402

NODE_VERSION = "v24.20.0"
PROBE = str(HERE / "js_module_probe.cjs")
ESM_STATEMENT_MESSAGES = {"Cannot use import statement outside a module", "Unexpected token 'export'",
                          "Cannot use 'import.meta' outside a module"}


def materialize(root: Path, case):
    for name, text in case["files"].items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
    for name, target in case.get("links", {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(root / target)
    return root / case["target"]


def ask_node(path: Path, how):
    """{"verdict": accept|reject|config-error, "format": commonjs|module|None}"""
    real = os.path.realpath(path)
    command = ["node", "--no-warnings", "--require", PROBE]
    if how == "main":
        command.append(str(path))
    elif how == "require":
        command += ["-e", f"require({json.dumps(str(path))})"]
    else:
        command += ["-e", f"import(require('node:url').pathToFileURL({json.dumps(str(path))}))"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=30, env={**os.environ, "ORION_PROBE": real})
    records = []
    for line in done.stderr.splitlines():
        if line.startswith("PROBE "):
            records = json.loads(line[6:])
    if not records:
        if "ERR_INVALID_PACKAGE_CONFIG" in done.stderr or ("SyntaxError: " in done.stderr and "JSON" in done.stderr):
            return {"verdict": "config-error", "format": None}
        # A lexical error of a CommonJS file can stop Node before the inspector hears of it.
        if "SyntaxError" in done.stderr:
            return {"verdict": "reject", "format": "commonjs"}
        raise RuntimeError(f"Node did not compile {path} ({how}): {done.stderr[-500:]}")
    accepted = [module for parsed, module in records if parsed]
    module = accepted[-1] if accepted else records[-1][1]
    if not accepted and len({module for _, module in records}) > 1:
        # Detection tried both readings; the goal of a rejected file is the one whose error Node reports.
        report = [line for line in done.stderr.splitlines() if line.startswith("SyntaxError: ")]
        commonjs = commonjs_message(path)
        # src/node_contextify.cc: these three always mean a module, whatever the module parse then says.
        module = commonjs.removeprefix("SyntaxError: ") in ESM_STATEMENT_MESSAGES or not (report and report[0] == commonjs)
    return {"verdict": "accept" if accepted else "reject", "format": "module" if module else "commonjs"}


def commonjs_message(path: Path):
    code = ("const s = require('node:fs').readFileSync(process.argv[1], 'utf8');"
            "try { require('node:vm').compileFunction(s, ['exports', 'require', 'module', '__filename', '__dirname']); }"
            "catch (e) { console.log('SyntaxError: ' + e.message); }")
    return subprocess.run(["node", "--no-warnings", "-e", code, str(path)], capture_output=True, text=True,
                          timeout=30).stdout.strip()


def ask_orion(path: Path):
    result = get_pipeline(path).analyze_file(path)
    if not result.success and "package.json: " in result.errors[0]:
        return {"verdict": "config-error", "format": None}
    return {"verdict": "accept" if result.success else "reject", "format": result.stats.get("goal"),
            "reason": result.stats.get("goal_reason")}


def same(node, orion):
    return node["verdict"] == orion["verdict"] and (node["verdict"] != "accept" or node["format"] == orion["format"])


def run_pairs(cases, workdir: Path, state: Path | None):
    """Many cases, `node FILE` only; resumable with --state."""
    done = {}
    if state and state.exists():
        done = {r["name"]: r for r in map(json.loads, state.read_text(encoding="utf-8").splitlines())}
    for index, case in enumerate(cases):
        if case["name"] in done:
            continue
        path = materialize(workdir / f"p{index:05d}", case)
        done[case["name"]] = {"name": case["name"], "node": ask_node(path, "main"), "orion": ask_orion(path),
                              "source": case["files"][case["target"]]}
        if state:
            with state.open("a", encoding="utf-8") as out:
                out.write(json.dumps(done[case["name"]]) + "\n")
        if len(done) % 500 == 0:
            print(len(done), "cases", flush=True)
    bad = [r for r in done.values() if not same(r["node"], r["orion"])]
    for row in bad[:60]:
        print("DIFF", row["name"], "node", row["node"], "orion", row["orion"], json.dumps(row["source"]))
    rejected = [r for r in done.values() if r["node"]["verdict"] == "reject" == r["orion"]["verdict"]]
    tally = collections.Counter(f"{r['node']['verdict']}/{r['node']['format']}" for r in done.values())
    print(f"{len(done)} cases; Node: {dict(sorted(tally.items()))}")
    print(f"differences (accept/reject, and the goal of accepted files): {len(bad)}")
    print(f"rejected by both: {len(rejected)}; of those the goal differs in "
          f"{sum(r['node']['format'] != r['orion']['format'] for r in rejected)}")
    return len(bad)


def run_cases(cases, workdir: Path):
    paths = []
    for index, case in enumerate(cases):
        paths.append(materialize(workdir / f"c{index:04d}", case))
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        answers = list(pool.map(lambda p: {how: ask_node(p, how) for how in ("main", "require", "import")}, paths))
    rows = []
    for case, path, node in zip(cases, paths, answers):
        rows.append({"case": case, "path": path, "node": node["main"], "loaders": node, "orion": ask_orion(path)})
    return rows


def report(rows):
    bad = [r for r in rows if not same(r["node"], r["orion"])]
    for row in bad[:60]:
        print("DIFF", row["case"]["name"], "node", row["node"], "orion", row["orion"],
              json.dumps(row["case"]["files"].get(row["case"]["target"], ""))[:100])
    tally = collections.Counter((r["node"]["verdict"], r["node"]["format"]) for r in rows)
    rejected = [r for r in rows if r["node"]["verdict"] == "reject" == r["orion"]["verdict"]]
    print(f"{len(rows)} cases; Node: {dict((f'{v}/{f}', n) for (v, f), n in sorted(tally.items(), key=str))}")
    print(f"differences (accept/reject, and the goal of accepted files): {len(bad)}")
    print(f"rejected by both: {len(rejected)}; of those the goal differs in "
          f"{sum(r['node']['format'] != r['orion']['format'] for r in rejected)}")
    for how in ("require", "import"):
        other = [r["case"]["name"] for r in rows if r["loaders"][how]["verdict"] != r["node"]["verdict"]]
        print(f"`{how}` differs from `node FILE` in {len(other)}: {other[:12]}")
    return len(bad)


# ---------------------------------------------------------------- trees (forms)
def compare_trees(rows, workdir: Path):
    accepted = [r for r in rows if r["node"]["verdict"] == "accept"]
    cases = [{"name": r["case"]["name"], "path": r["case"]["name"],
              "source": r["case"]["files"][r["case"]["target"]].removeprefix("\ufeff"), "goal": "commonjs"}
             for r in accepted]
    listing = workdir / "forms.json"
    listing.write_text(json.dumps(cases), encoding="utf-8")
    state = workdir / "forms.jsonl"
    done = subprocess.run([sys.executable, str(HERE / "check_js_ast.py"), str(listing), "--state", str(state),
                           "--goal", "commonjs"], capture_output=True, text=True,
                          env={**os.environ, "ESTREE_MIN_FREE_GB": "1"})
    print(done.stdout[-4000:])
    if done.returncode not in {0, 1} or not state.exists():
        raise SystemExit("tree comparison failed: " + done.stderr[-2000:])
    statuses = collections.Counter()
    differing = []
    for line in state.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        statuses[record["status"]] += 1
        if record["status"] != "compared" or record.get("diffs") or record.get("locBad"):
            differing.append(record)
    for record in differing[:20]:
        print("TREE", json.dumps(record)[:300])
    print(f"trees: {len(cases)} accepted files, statuses {dict(statuses)}, differing {len(differing)}")
    if sum(statuses.values()) != len(cases):
        raise SystemExit("tree comparison is incomplete")
    return len(differing)


# ---------------------------------------------------------------- random cases
def ask_formats(files, workdir: Path, chunk=1000):
    """Node's loader and V8's messages for many small trees of files ([{name: bytes}]; the target is x.js)."""
    answers = []
    for start in range(0, len(files), chunk):
        with tempfile.TemporaryDirectory(dir=workdir) as folder:
            paths = []
            for index, tree in enumerate(files[start:start + chunk]):
                root = Path(folder) / str(index)
                root.mkdir()
                for name, data in tree.items():
                    (root / name).write_bytes(data)
                paths.append(json.dumps(str(root / "x.js")))
            done = subprocess.run(["node", "--no-warnings", "--experimental-vm-modules", str(HERE / "js_module_format.cjs")],
                                  input="\n".join(paths), capture_output=True, text=True)
            rows = [json.loads(line) for line in done.stdout.splitlines()]
            if len(rows) != len(paths):
                raise SystemExit("Node stopped: " + done.stderr[-2000:])
            for path, row in zip(paths, rows):
                compiled = row["format"] in {"commonjs", "module"} and row[row["format"]] is None
                orion = ask_orion(Path(json.loads(path)))
                row["verdict"] = row["format"] if compiled else "config-error" if row.get("error") and row["format"] is None else "reject"
                row["orion"] = orion["format"] if orion["verdict"] == "accept" else orion["verdict"]
                if row["verdict"] == "config-error" and row["error"] == "SyntaxError" and orion["format"] == "commonjs":
                    # `import` parses "exports" / "imports" for a CommonJS file too; `node FILE` does not
                    row["verdict"] = "commonjs" if row["commonjs"] is None else "reject"
            answers += rows
        print(len(answers), "cases", flush=True)
    return answers


def acorn_trees(cases, workdir: Path):
    """[source, goal] cases against acorn: (what acorn refuses, the indexes whose trees differ, those only acorn accepts)."""
    refused, differing, orion_refuses = set(), [], set()
    for goal in ("script", "module", "commonjs"):
        indexes = [i for i, case in enumerate(cases) if case[1] == goal]
        listing, state = workdir / f"{goal}.json", workdir / f"{goal}.jsonl"
        listing.write_text(json.dumps([{"name": str(i), "path": "x.js", "source": cases[i][0]} for i in indexes]), encoding="utf-8")
        done = subprocess.run([sys.executable, str(HERE / "check_js_ast.py"), str(listing), "--state", str(state), "--goal", goal],
                              capture_output=True, text=True, env={**os.environ, "ESTREE_MIN_FREE_GB": "1"})
        rows = [json.loads(line) for line in state.read_text(encoding="utf-8").splitlines()] if state.exists() else []
        if len(rows) != len(indexes):
            raise SystemExit("tree comparison failed: " + done.stderr[-2000:])
        for row in rows:
            index = int(row["name"])
            if row["status"] == "reference-rejects":
                refused.add(index)
            elif row["status"] == "orion-exception":
                orion_refuses.add(index)
            elif row["status"] != "compared" or row["tree"] or row["token"] or row["comment"] or row.get("locBad"):
                differing.append(index)
    return refused, differing, orion_refuses


def run_lines(cases, workdir: Path):
    refused, differing, orion_refuses = acorn_trees(cases, workdir)
    suspects = set(orion_refuses)
    for index in refused:
        try:
            JavaScriptPipeline(cases[index][1]).parse(cases[index][0])
            suspects.add(index)
        except ValueError:
            pass
    suspects = sorted(suspects)
    answers = ask_formats([{"x.js": cases[i][0].encode()} for i in suspects], workdir)
    acorn_only = [i for i, row in zip(suspects, answers)
                  if (row["module" if cases[i][1] == "module" else "commonjs"] is None) == (i not in orion_refuses)]
    bad = differing + [i for i in suspects if i not in acorn_only]
    for index in bad[:40]:
        print("DIFF", cases[index])
    for index in acorn_only[:5]:
        print("acorn differs from V8 and Orion:", cases[index])
    print(f"lines: {len(cases)} cases, acorn accepts {len(cases) - len(refused)}; differences {len(bad)} "
          f"(trees {len(differing)}); acorn alone differs in {len(acorn_only)}")
    acorn_only = set(acorn_only)
    return len(bad), [{"source": source, "goal": goal, "accept": index not in refused}
                      for index, (source, goal) in enumerate(cases) if index not in acorn_only]


def message_class(message):
    return "accept" if message is None else "module" if has_esm_syntax(message) else "retry" if may_be_module(message) else "keep"


def run_detect(cases, workdir: Path):
    answers = ask_formats([{"x.js": source.encode()} for source in cases], workdir)
    messages, texts, bad, valid = [], 0, [], 0
    for source, row in zip(cases, answers):
        if row["module"] is None:
            valid += 1
            found = first_error(source)
            found = found and found.message
            texts += found != row["commonjs"]
            if message_class(found) != message_class(row["commonjs"]):
                messages.append((source, row["commonjs"], found))
        if row["verdict"] != row["orion"]:
            bad.append((source, row["verdict"]))
    refused, _, _ = acorn_trees([[source, verdict] for source, verdict in bad if verdict != "reject"], workdir)
    outside = [item for index, item in enumerate(item for item in bad if item[1] != "reject") if index in refused]
    bad = [item for item in bad if item not in outside]
    accepted = [[source, row["verdict"]] for source, row in zip(cases, answers) if row["verdict"] == row["orion"] != "reject"]
    refused, differing, _ = acorn_trees(accepted, workdir)
    for item in messages[:20]:
        print("MESSAGE", item)
    for item in bad[:20]:
        print("DIFF", item)
    for index in differing[:20]:
        print("TREE", accepted[index])
    print("Node:", dict(collections.Counter(row["verdict"] for row in answers)))
    print(f"detect: {len(cases)} cases; first message as CommonJS ({valid} that compile as modules): class differs {len(messages)}, "
          f"wording differs {texts}")
    print(f"goal and accept / reject: differences {len(bad)}, outside {len(outside)}; trees of {len(accepted)} accepted files: "
          f"{len(differing)} differ, {len(refused)} refused by acorn alone")
    return len(messages) + len(bad) + len(differing), [
        {"source": source, "message": row["commonjs"] if row["module"] is None else "", "verdict": row["verdict"]}
        for source, row in zip(cases, answers) if source not in {item[0] for item in outside}]


def run_packages(cases, workdir: Path):
    answers = ask_formats([{"x.js": b"export {}", "package.json": text.encode("utf-8", "surrogateescape")} for text in cases], workdir)
    bad = [(text, row["verdict"], row["orion"]) for text, row in zip(cases, answers) if row["verdict"] != row["orion"]]
    for item in bad[:40]:
        print("DIFF", item)
    print(f"packages: {len(cases)} cases; Node: {dict(collections.Counter(row['verdict'] for row in answers))}; differences {len(bad)}")
    return len(bad), [{"text": text, "verdict": row["verdict"]} for text, row in zip(cases, answers)]


# ---------------------------------------------------------------- Test262 as CommonJS
_COMPILE = """
const vm = require("node:vm");
const lines = require("node:readline").createInterface({ input: process.stdin });
const parameters = ["exports", "require", "module", "__filename", "__dirname"];
lines.on("line", line => {
    try { vm.compileFunction(JSON.parse(line), parameters); process.stdout.write("accept\\n"); }
    catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
        process.stdout.write("reject\\n");
    }
});
"""


@contextmanager
def compiler():
    with subprocess.Popen(["node", "--no-warnings", "-e", _COMPILE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as process:
        def verdict(source):
            process.stdin.write(json.dumps(source) + "\n")
            process.stdin.flush()
            answer = process.stdout.readline().strip()
            if answer not in {"accept", "reject"}:
                raise RuntimeError(f"Node protocol failed: {answer!r}")
            return answer
        try:
            yield verdict
        finally:
            process.stdin.close()


def test262(archive, state: Path, negative: bool):
    import yaml
    from check_js_exponentiation import ARCHIVE_HASH, variants
    import hashlib
    with open(archive, "rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_HASH:
            raise SystemExit("Test262 archive does not match the recorded SHA-256")
    done = {}
    if state.exists():
        for line in state.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            done[record["key"]] = record
    pipeline = JavaScriptCommonJSPipeline()
    pipeline.ast_shape = "estree"
    with tarfile.open(archive) as corpus, compiler() as node, state.open("a", encoding="utf-8") as out:
        for member in corpus:
            parts = member.name.split("/")
            if not (member.isfile() and member.name.endswith(".js") and len(parts) > 1 and parts[1] == "test"
                    and "_FIXTURE" not in member.name):
                continue
            source = corpus.extractfile(member).read().decode("utf-8", errors="replace")
            if "/*---" not in source:
                continue
            metadata = yaml.safe_load(source.split("/*---", 1)[1].split("---*/", 1)[0])
            if "module" in metadata.get("flags", []):
                continue
            if (metadata.get("negative", {}).get("phase") in {"parse", "early"}) != negative:
                continue
            for mode, program in variants(source, metadata):
                key = f"{mode} {member.name.split('/', 2)[2]}"
                if key in done:
                    continue
                reference = node(program)
                try:
                    pipeline.parse(program)
                    actual, error = "accept", ""
                except ValueError as failure:
                    actual, error = "reject", str(failure)
                except Exception as failure:  # noqa: BLE001 - an internal failure is always a difference
                    actual, error = "internal", f"{type(failure).__name__}: {failure}"
                done[key] = {"key": key, "node": reference, "orion": actual, "error": error[:200]}
                out.write(json.dumps(done[key]) + "\n")
                if len(done) % 2000 == 0:
                    out.flush()
                    print(len(done), "cases", flush=True)
    bad = [r for r in done.values() if r["node"] != r["orion"]]
    for record in bad[:60]:
        print("DIFF", record)
    nodes = collections.Counter(r["node"] for r in done.values())
    print(f"Test262 as CommonJS ({'negative' if negative else 'not negative'} Script tests): {len(done)} cases, "
          f"Node {dict(nodes)}, differences {len(bad)}")
    return len(bad)


def save(path: Path, rows):
    path.write_text("[\n" + ",\n".join(json.dumps(row, ensure_ascii=True) for row in rows) + "\n]\n", encoding="ascii")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=("kinds", "forms", "pairs", "lines", "detect", "packages", "test262"))
    cli.add_argument("archive", nargs="?")
    cli.add_argument("--state", type=Path)
    cli.add_argument("--negative", action="store_true")
    cli.add_argument("--seed", type=int, default=1, help="pairs, lines, detect, packages: which random cases")
    cli.add_argument("--count", type=int, default=3000, help="lines, detect, packages: how many cases")
    cli.add_argument("--write-expected", type=Path, metavar="FILE", help="save the cases with Node's answers")
    args = cli.parse_args()
    if subprocess.check_output(["node", "--version"], text=True).strip() != NODE_VERSION:
        raise SystemExit("Expected Node.js 24.20.0")
    if args.command == "test262":
        return int(bool(test262(args.archive, args.state, args.negative)))
    random_checks = {"lines": (line_cases, run_lines), "detect": (await_cases, run_detect), "packages": (package_cases, run_packages)}
    if args.command in random_checks:
        generate, run = random_checks[args.command]
        with tempfile.TemporaryDirectory() as folder:
            differences, rows = run(generate(args.count, args.seed), Path(os.path.realpath(folder)))
        if args.write_expected:
            save(args.write_expected, rows)
        return int(bool(differences))
    cases = {"kinds": kinds_cases, "forms": forms_cases, "pairs": lambda: pairs_cases(seed=args.seed)}[args.command]()
    with tempfile.TemporaryDirectory() as folder:
        workdir = Path(os.path.realpath(folder))
        # package.json files above the temporary folder would take part in the lookup
        for parent in (workdir, *workdir.parents):
            if (parent / "package.json").exists():
                raise SystemExit(f"{parent / 'package.json'} would change the answers; set TMPDIR elsewhere")
        if args.command == "pairs":
            return int(bool(run_pairs(cases, workdir, args.state)))
        rows = run_cases(cases, workdir)
        differences = report(rows)
        if args.command == "forms":
            differences += compare_trees(rows, workdir)
    if args.write_expected:
        save(args.write_expected, [{**r["case"], "node": r["node"]} for r in rows])
    return int(bool(differences))


if __name__ == "__main__":
    sys.exit(main())
