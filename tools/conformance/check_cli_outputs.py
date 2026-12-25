"""Compare what two source trees of orionparser write: CLI (stdout, stderr, exit code, -o files), the engine's
responses and the VS Code bridge, for C and Python inputs (the one intended difference is counted apart, see
``only_the_skipped_files``).  Used to show that a change of the language dispatch
leaves C and Python as they were.

    python tools/conformance/check_cli_outputs.py --base OLD/src --work DIR [--new src] [--only c,py,misc,engine]

The inputs are copied from tests/ into DIR/inputs; each tree runs in its own process, one after the other, with
the same paths, and writes DIR/base.jsonl / DIR/new.jsonl.  A run that was stopped continues where it was (cases
already in those files are not run again); remove DIR to start over.  Exit code 1 on any difference.

The old tree can be made with ``git archive REV src | tar x -C OLD``.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import traceback

REPO = Path(__file__).resolve().parents[2]
C_LIST = ("functions", "globals", "macros", "typedefs", "structs", "enums", "includes", "calls", "errors", "all")
PY_LIST = ("functions", "classes", "globals", "imports", "calls", "all")
FORMATS = ("json", "mermaid", "dot", "svg")


# ------------------------------------------------------------------------------------------------- inputs
def make_inputs(work: Path) -> None:
    done = work / "inputs.done"
    if done.exists():
        return
    root = work / "inputs"
    shutil.rmtree(root, ignore_errors=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    cases = REPO / "tests" / "conformance" / "c_cases"
    (root / "c").mkdir(parents=True)
    for header in cases.glob("*.h"):
        shutil.copy(header, root / "c")
    for source in sorted(cases.glob("*.c"))[::5][:44]:
        shutil.copy(source, root / "c")
    projects = REPO / "tests" / "conformance" / "c_projects"
    for name in ("p1_statics", "p5_fptable", "p6_cc"):
        shutil.copytree(projects / name, root / name, ignore=ignore)
    for database in (root / "p6_cc").glob("*.json"):
        text = database.read_text(encoding="utf-8")
        database.write_text(text.replace("C:/tmp/orion-audit3/proj/p6_cc", (root / "p6_cc").as_posix()),
                            encoding="utf-8")
    (root / "py").mkdir()
    sources = sorted((REPO / "tests" / "conformance" / "py_flow_cases").glob("*.py"))
    sources += sorted((REPO / "tests" / "graph_py").glob("test_*.py"), key=lambda p: (p.stat().st_size, p.name))
    sources += sorted((REPO / "tests" / "analysis").glob("*.py"))
    for source in sources[:40]:
        shutil.copy(source, root / "py")
    shutil.copytree(REPO / "tests" / "conformance" / "py_flow_cases", root / "pyfolder", ignore=ignore)
    (root / "mixed").mkdir()
    (root / "mixed" / "a.c").write_text("int f(void) { return 0; }\n", encoding="utf-8")
    (root / "mixed" / "m.py").write_text("def g():\n    pass\n", encoding="utf-8")
    (root / "bad").mkdir()
    (root / "bad" / "bad.c").write_text("int f( {\nint g(void) { return 1; }\n", encoding="utf-8")
    (root / "bad" / "bad.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    (root / "bad" / "a.txt").write_text("text\n", encoding="utf-8")
    (root / "bad" / "a.h").write_text("int h(void);\n", encoding="utf-8")
    (root / "bad" / "s.pyi").write_text("def f(x: int) -> int: ...\n", encoding="utf-8")
    (root / "bad" / "v1.c").write_text("int f(int a) {\n#ifdef X\n  a++;\n#endif\n  return a;\n}\n",
                                       encoding="utf-8")
    (root / "bad" / "v0.c").write_text("int f(int a) {\n  return a;\n}\n", encoding="utf-8")
    (root / "empty").mkdir()
    done.write_text("ok", encoding="utf-8")


# ------------------------------------------------------------------------------------------------- worker
class Recorder:
    def __init__(self, src: Path, out: Path) -> None:
        self.src, self.out = str(src), out
        self.done: dict[str, dict] = {}
        if out.exists():
            for line in out.read_text(encoding="utf-8").splitlines():
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                self.done[entry["case"]] = entry
        self.log = out.open("a", encoding="utf-8")

    def clean(self, text: str) -> str:
        return text.replace(self.src, "<SRC>")

    def put(self, case: str, **result) -> dict:
        entry = {"case": case, **result}
        self.done[case] = entry
        self.log.write(json.dumps(entry) + "\n")
        self.log.flush()
        return entry

    def run(self, argv: list[str], module: str = "cli") -> dict:
        case = f"{module}: " + " ".join(argv)
        if case in self.done:
            return self.done[case]
        out, err = io.BytesIO(), io.BytesIO()
        stdout = io.TextIOWrapper(out, encoding="utf-8", errors="backslashreplace", newline="\n")
        stderr = io.TextIOWrapper(err, encoding="utf-8", errors="backslashreplace", newline="\n")
        saved = sys.argv
        sys.argv = ["orion-parser", *argv]
        code = 0
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                if module == "cli":
                    from orionparser.cli import main
                else:
                    from orionparser.vscode_bridge import main
                main()
            except SystemExit as error:
                if isinstance(error.code, str):
                    print(error.code, file=sys.stderr)
                    code = 1
                else:
                    code = error.code or 0
            except BaseException as error:  # noqa: BLE001 - a traceback is an output to compare
                code = 1
                print("".join(traceback.format_exception_only(type(error), error)), file=sys.stderr)
            stdout.flush()
            stderr.flush()
        sys.argv = saved
        files = {}
        written = Path("out")
        if written.exists():
            files = {p.name: p.read_text(encoding="utf-8", errors="backslashreplace") for p in written.iterdir()}
            shutil.rmtree(written)
        return self.put(case, code=code, out=self.clean(out.getvalue().decode("utf-8", "backslashreplace")),
                        err=self.clean(err.getvalue().decode("utf-8", "backslashreplace")), files=files)


def names_of(entry: dict, limit: int = 2) -> list[str]:
    try:
        rows = json.loads(entry["out"])
    except ValueError:
        return []
    return list(dict.fromkeys(r["name"] for r in rows if r.get("name") and r.get("definition") != "declaration"))[:limit]


def common(rec: Recorder, file: str) -> None:
    rec.run(["parse", file])
    rec.run(["parse", file, "--json"])
    rec.run(["tokens", file])
    rec.run(["analyze", file])
    rec.run(["analyze", file, "--call-tree"])
    rec.run(["analyze", file, "--data-flow", "--symbols"])


def lists(rec: Recorder, target: str, kinds) -> None:
    for kind in kinds:
        rec.run(["list", target, "--kind", kind])
    for fmt in ("csv", "tsv", "markdown"):
        rec.run(["list", target, "--kind", "all", "--format", fmt])


def figures(rec: Recorder, target: str, language: str, functions: list[str], others: list[str]) -> None:
    fourth = "structgraph" if language == "c" else "classgraph"
    for fmt in FORMATS:
        rec.run(["graph", target, "--kind", "calltree", "--format", fmt])
        rec.run(["graph", target, "--kind", fourth, "--format", fmt])
    for name in functions:
        for kind in ("calltree", "flowchart", "dfd"):
            for fmt in FORMATS:
                rec.run(["graph", target, "--kind", kind, "--symbol", name, "--format", fmt])
    for name in others:
        rec.run(["graph", target, "--kind", "dfd" if language == "c" else "classgraph", "--symbol", name])
        if language == "c":
            rec.run(["graph", target, "--kind", "structgraph", "--symbol", name])


def side_c(rec: Recorder) -> None:
    for path in sorted(Path("c").glob("*.c")):
        file = path.as_posix()
        common(rec, file)
        lists(rec, file, C_LIST)
        functions = names_of(rec.run(["list", file, "--kind", "functions"]))
        others = names_of(rec.run(["list", file, "--kind", "globals"]), 1)
        others += names_of(rec.run(["list", file, "--kind", "structs"]), 1)
        figures(rec, file, "c", functions, others)
    for folder in ("c", "p1_statics", "p5_fptable", "p6_cc", "p6_cc/compile_commands.json", "p6_cc/cc2.json"):
        if folder != "p6_cc/cc2.json":
            rec.run(["analyze", folder])
            rec.run(["analyze", folder, "--all", "-o", "out/a.json"])
            lists(rec, folder, C_LIST)
            functions = names_of(rec.run(["list", folder, "--kind", "functions"]))
            figures(rec, folder, "c", functions, [])
    rec.run(["parse", "p1_statics", "--json"])


def side_py(rec: Recorder) -> None:
    for path in sorted(Path("py").glob("*.py")):
        file = path.as_posix()
        common(rec, file)
        rec.run(["analyze", file, "--engine", "legacy"])
        lists(rec, file, PY_LIST)
        functions = names_of(rec.run(["list", file, "--kind", "functions"]))
        others = names_of(rec.run(["list", file, "--kind", "classes"]), 1)
        figures(rec, file, "py", functions, others)
        for command in ("symbols", "calltree", "flowchart", "dfd", "classdiagram", "tokens", "ast", "all"):
            rec.run([command, file], "bridge")
    for folder in ("pyfolder", "py"):
        rec.run(["analyze", folder])
        rec.run(["analyze", folder, "--engine", "legacy"])
        rec.run(["parse", folder])
        lists(rec, folder, PY_LIST)
        functions = names_of(rec.run(["list", folder, "--kind", "functions"]))
        figures(rec, folder, "py", functions, names_of(rec.run(["list", folder, "--kind", "classes"]), 1))
        rec.run(["calltree", folder], "bridge")


def side_misc(rec: Recorder) -> None:
    for command in ("parse", "tokens", "analyze", "graph", "list", "target", "gui"):
        rec.run([command, "--help"])
    rec.run(["--help"])
    rec.run([])
    rec.run(["langs"])
    files = ("bad/bad.c", "bad/bad.py", "bad/a.txt", "bad/a.h", "bad/s.pyi", "bad/none.c", "bad/none.py",
             "bad", "mixed", "empty", "mixed/a.c", "mixed/m.py")
    for file in files:
        for command in (["parse"], ["tokens"], ["analyze"], ["graph", "--kind", "calltree"],
                        ["list", "--kind", "functions"], ["graph", "--kind", "classgraph"],
                        ["graph", "--kind", "structgraph"]):
            rec.run([command[0], file, *command[1:]])
    for file in ("bad/bad.c", "mixed/a.c"):
        rec.run(["list", file, "--kind", "errors", "--strict"])
        rec.run(["analyze", file, "--strict"])
    for lang in ("c", "python"):
        for file in ("mixed", "mixed/a.c", "mixed/m.py", "bad/a.txt"):
            rec.run(["graph", file, "--lang", lang, "--kind", "calltree"])
            rec.run(["list", file, "--lang", lang, "--kind", "functions"])
    rec.run(["list", "mixed/m.py", "--kind", "functions", "-I", "x"])
    rec.run(["graph", "mixed/m.py", "--kind", "calltree", "-D", "x"])
    rec.run(["list", "mixed/m.py", "--kind", "structs"])
    rec.run(["list", "mixed/a.c", "--kind", "classes"])
    rec.run(["list", "mixed/a.c", "--kind", "functions", "--project"])
    rec.run(["list", "mixed/a.c", "--kind", "functions", "-o", "out/l.json"])
    rec.run(["graph", "mixed/a.c", "--kind", "calltree", "--project", "-o", "out/g.json"])
    rec.run(["graph", "mixed/m.py", "--kind", "calltree", "-o", "out/g.json"])
    rec.run(["graph", "bad/v1.c", "--kind", "flowchart", "--symbol", "f", "--all-variants"])
    rec.run(["graph", "bad/v1.c", "--kind", "flowchart", "--symbol", "f", "--compare-define", "X"])
    rec.run(["graph", "bad/v1.c", "--kind", "flowchart", "--symbol", "f", "--baseline-file", "bad/v0.c"])
    rec.run(["graph", "bad/v1.c", "--kind", "flowchart", "--symbol", "f", "--target", "nothing"])
    for command in ("symbols", "calltree", "flowchart", "dfd", "classdiagram", "tokens", "ast", "all"):
        for file in ("mixed/a.c", "mixed/m.py", "bad/bad.c", "bad/bad.py"):
            rec.run([command, file], "bridge")


def side_engine(rec: Recorder) -> None:
    from orionparser.engine.server import Server

    class Captured(Server):
        def send(self, payload):
            self.sent.append(payload)

    server = Captured()
    server.sent = []
    requests = []

    def ask(method, params=None):
        requests.append((method, params))

    inputs = Path.cwd()
    ask("initialize", {"rootPath": str(inputs), "cacheDir": str(inputs.parent / "cache" / "engine")})
    c_files = [p.as_posix() for p in sorted(Path("c").glob("*.c"))][:12]
    c_files += ["p1_statics/" + p.name for p in sorted(Path("p1_statics").glob("*.c"))]
    py_files = [p.as_posix() for p in sorted(Path("py").glob("*.py"))][:6]
    for file in c_files + py_files + ["bad/bad.c", "bad/bad.py", "bad/a.h", "bad/none.c", "bad/a.txt", "bad/s.pyi"]:
        ask("document/symbols", {"file": file})
        ask("document/errors", {"file": file})
        for line in (1, 3, 5, 8, 12):
            ask("resolve/blockRange", {"file": file, "line": line})
            for column in (0, 4, 9, 15):
                ask("resolve/symbol", {"file": file, "line": line, "column": column})
        try:
            names = re.findall(r"(?m)^[\w \*]*?\b(\w+)\s*\(", Path(file).read_text(encoding="utf-8"))[:2]
        except OSError:
            names = []
        for kind in ("calltree", "flowchart", "dfd", "structgraph", "classgraph", "nothing"):
            ask("graph/build", {"kind": kind, "file": file})
            for name in names:
                ask("graph/build", {"kind": kind, "file": file, "symbol": name, "trigger": "menu"})
    ask("graph/build", {"kind": "flowchart", "file": "bad/v1.c", "symbol": "f", "variants": {"X": True}})
    ask("graph/build", {"kind": "flowchart", "file": "bad/v1.c", "symbol": "f", "variants": {"X": False},
                        "compare": {"variants": {"X": True}}, "labels": "expanded"})
    for mode in ("parent", "child"):
        ask("graph/build", {"kind": "calltree", "file": c_files[0], "mode": mode})
    ask("workspace/list", {"kind": "functions"})
    ask("workspace/analyze", {"files": c_files + ["bad/none.c", "bad/bad.c"]})
    for kind in C_LIST + ("classes",):
        ask("workspace/list", {"kind": kind})
    ask("graph/build", {"kind": "calltree", "file": c_files[-1]})
    for kind in PY_LIST + ("structs",):
        ask("workspace/list", {"kind": kind, "files": py_files})
        ask("workspace/list", {"kind": kind, "files": ["bad/s.pyi"]})
    ask("workspace/list", {"kind": "functions", "files": [py_files[0], c_files[0]]})
    ask("workspace/list", {"kind": "functions", "files": ["bad/a.h"], "includeSystem": True})
    ask("symbol/details", {})
    ask("nothing", {})
    ask("graph/build", {"kind": 1})
    ask("workspace/invalidate", {"file": c_files[0]})
    ask("workspace/invalidate", {})
    ask("shutdown")

    def steady(value):
        if isinstance(value, dict):
            return {k: (0 if k in ("seconds", "elapsedMs") else steady(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [steady(v) for v in value]
        return value

    for index, (method, params) in enumerate(requests):
        case = f"engine: {index:04d} {method} {json.dumps(params, ensure_ascii=False)}"
        server.sent = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            server.handle({"jsonrpc": "2.0", "id": index, "method": method, "params": params})
        # (not resumed: the server's state is the sequence; run the whole sequence, record what is missing)
        if case not in rec.done:
            text = json.dumps(steady(server.sent), ensure_ascii=False, sort_keys=False, default=str)
            rec.put(case, code=0, out=rec.clean(text), err=rec.clean(err.getvalue()), files={})


def worker(args) -> None:
    src = Path(args.src).resolve()
    sys.path.insert(0, str(src))
    import orionparser

    if not Path(orionparser.__file__).resolve().is_relative_to(src):
        raise SystemExit(f"imported {orionparser.__file__}, not the tree {src}")
    rec = Recorder(src, Path(args.out))
    os.chdir(Path(args.work) / "inputs")
    for name in args.only.split(","):
        {"c": side_c, "py": side_py, "misc": side_misc, "engine": side_engine}[name](rec)
        print(f"  {name}: {len(rec.done)} cases recorded", flush=True)


NO_GRAPH = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".java", ".cpp", ".cc", ".cxx", ".hpp", ".hh")


def only_the_skipped_files(a: dict | None, b: dict | None) -> bool:
    """The one intended difference: a folder that also holds files of a language without a graph.  The new tree adds
    one stderr line per such language and, in ``analyze``, leaves out their (empty) entries; the exit code and
    everything else are equal."""
    if not a or not b or a["code"] != b["code"] or not a["case"].startswith(("cli: analyze ", "cli: graph ",
                                                                             "cli: list ")):
        return False
    lines = b["err"].splitlines(keepends=True)
    added = [line for line in lines if line.startswith("[WARN] ") and "は解析していない(まだ対応していない言語)" in line]
    if not added or len(added) != len(set(added)) or "".join(x for x in lines if x not in added) != a["err"]:
        return False
    analyze = a["case"].startswith("cli: analyze ")

    def kept(text):
        return json.dumps([e for e in json.loads(text) if not e["file"].endswith(NO_GRAPH)], indent=2)

    def same(x, y):
        return x == y or (analyze and x.startswith("[") and kept(x) == y.rstrip("\n"))

    return (same(a["out"], b["out"]) and set(a["files"]) == set(b["files"])
            and all(same(a["files"][k], b["files"][k]) for k in a["files"]))


# the texts that name what a language added (stage J3: --source-type, --lang javascript, the kinds of ``list``)
HELP = ("cli: ", "cli: analyze --help", "cli: graph --help", "cli: list --help", "cli: --help")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", help="src folder of the tree before the change")
    parser.add_argument("--new", default=str(REPO / "src"))
    parser.add_argument("--work", required=True)
    parser.add_argument("--only", default="misc,engine,c,py")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--src")
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.worker:
        worker(args)
        return
    if not args.base:
        parser.error("--base is required")
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    make_inputs(work)
    for side, src in (("base", args.base), ("new", args.new)):
        print(f"{side}: {src}", flush=True)
        for name in args.only.split(","):      # one process per group: the same paths and an empty cache for both
            shutil.rmtree(work / "cache", ignore_errors=True)
            env = dict(os.environ, PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1", COLUMNS="100",
                       PYTHONPATH=str(Path(src).resolve()), ORION_CACHE_DIR=str(work / "cache"))
            subprocess.run([sys.executable, __file__, "--worker", "--src", str(Path(src).resolve()), "--work",
                            str(work), "--only", name, "--out", str(work / f"{side}.jsonl")], env=env, check=True)

    def read(side):
        entries = {}
        for line in (work / f"{side}.jsonl").read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            entries[entry["case"]] = entry
        return entries

    base, new = read("base"), read("new")
    different = [case for case in sorted(set(base) | set(new)) if base.get(case) != new.get(case)]
    intended = [case for case in different if only_the_skipped_files(base.get(case), new.get(case))]
    help_texts = [case for case in different if case in HELP and base.get(case) and new.get(case)
                  and base[case]["code"] == new[case]["code"]]
    different = [case for case in different if case not in intended and case not in help_texts]
    groups: dict[str, list[int]] = {}
    for case in sorted(set(base) | set(new)):
        group = case.split(":")[0]
        if group == "cli":
            group = "cli " + case.split()[1] if len(case.split()) > 1 else "cli"
        groups.setdefault(group, [0, 0])[0] += 1
        groups[group][1] += case in different
    for group, (total, bad) in sorted(groups.items()):
        print(f"{group}: {total} cases, {bad} differ")
    print(f"total: {len(set(base) | set(new))} cases, {len(different)} differ unexpectedly, {len(intended)} differ "
          f"only by the files of languages without a graph (mixed folders), {len(help_texts)} help texts differ")
    for case in intended:
        print(f"  intended: {case}")
    print("exit codes (base):", {code: sum(e["code"] == code for e in base.values())
                                 for code in sorted({e["code"] for e in base.values()})})
    for case in different[:40]:
        a, b = base.get(case), new.get(case)
        print(f"--- {case}")
        for key in ("code", "out", "err", "files"):
            x, y = (a or {}).get(key), (b or {}).get(key)
            if x != y:
                print(f"    {key}: {str(x)[:300]!r}\n      -> {str(y)[:300]!r}")
    raise SystemExit(1 if different else 0)


if __name__ == "__main__":
    main()
