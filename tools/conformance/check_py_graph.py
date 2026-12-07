"""Check the Python property graph against CPython (docs/specs/python-property-graph-spec.md §6).

    python tools/conformance/check_py_graph.py [--corpus NAME ...] [--file PATH ...] [--jobs N] [--show N]

For every ``.py`` of the corpora the graph is built (``build_py_graph``) and these
facts are read *from the graph* (nodes, their attributes and ast edges) and compared,
exactly, with ``py_ast_oracle`` (CPython's ``ast`` + ``symtable``):

  scopes    the scope nodes (File / Func / Type / Comprehension Ope): kind, qualname, line
  calls     per module / def / lambda / class: the ``callee`` of the Call nodes in the scope's
            region (ast edges; nested defs / classes / lambdas contribute only what the
            enclosing scope evaluates), in textual preorder (line, col, then the longer first)
  counts    per module / def / lambda / class: Sel / Loop / Jump / With / Stmt(assert) /
            Ope(Ternary, Bool, Comprehension) nodes in the same region
  symbols   per symbol table: the Var nodes on the scope's ``symbol`` edges, "binding:flags"
  imports   Import nodes (module, name, asname, level, line, owner scope)
  names     every ``Name`` of the source: the graph's Use node at its position, its access (CPython's ctx:
            Load = read / call, Store = write / readwrite / annotate, Del = del) and the scope of the
            Var its ref edge reaches (the symbol table CPython resolves the name in)
  complexity  per def / lambda: the Func's ``complexity`` = 1 + if / elif, loops, except, case, boolean
            operators, conditional expressions, assert, comprehension for / if (counted from ``ast``)
  inherits  per class: one type-layer ``inherits`` edge per base
  classes / functions   bases, keywords, decorators (Type / Func attributes, spelling
            normalised by ``ast.unparse`` exactly as the oracle does)

Corpora: ``repo`` (src/ tests/ tools/ of this repository), ``fixtures``
(tests/fixtures/real_world_repos/files — not in git: fetch it with
``python tests/fixtures/real_world_repos/download_repos.py`` and ``download.py``, which take fixed
files of 60+ GitHub repositories at their default branch, so the corpus can drift; the output prints
the number of files and a SHA-256 digest of the corpus to tell runs apart), ``parser_sample``
(C:/workspace/OrionParser/parser_sample/python, read only), ``stdlib`` (this Python's Lib/, without
site-packages).

Out of scope, one by one with the reason: files CPython rejects.  Exit code 1 if any compared file
differs, the builder fails, or the project's parser fails on a file CPython accepts (classified by
syntax in the output).
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import io
import multiprocessing
import os
from pathlib import Path
import sys
import sysconfig
import time
import tokenize
import traceback
import warnings

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

PARSER_SAMPLE = Path(os.environ.get("ORION_PYTHON_SAMPLES", "C:/workspace/OrionParser/parser_sample/python"))
STDLIB = Path(sysconfig.get_paths()["stdlib"])


def corpora():
    return {
        "repo": [(REPO / "src", REPO), (REPO / "tests", REPO), (REPO / "tools", REPO)],
        "fixtures": [(REPO / "tests" / "fixtures" / "real_world_repos" / "files", REPO / "tests" / "fixtures")],
        "parser_sample": [(PARSER_SAMPLE, PARSER_SAMPLE)],
        "stdlib": [(STDLIB, STDLIB)],
        "mutation": [],           # a file list: corpus_files
    }


def corpus_digest(files):
    """SHA-256 over the corpus (relative paths and file bytes), first 16 hex digits: tells two runs
    on different corpus contents apart (the fixtures corpus is downloaded, not in git)."""
    import hashlib
    digest = hashlib.sha256()
    for path, root in sorted(files):
        digest.update(os.path.relpath(path, root).replace("\\", "/").encode("utf-8") + b"\0")
        try:
            digest.update(hashlib.sha256(Path(path).read_bytes()).digest())
        except OSError:
            digest.update(b"<unreadable>")
    return f"{len(files)} files sha256:{digest.hexdigest()[:16]}"


def corpus_files(name):
    if name == "mutation":
        # check_py_mutations.py: a small fixed corpus with the constructs its mutations break
        listed = (REPO / "tests" / "conformance" / "py_mutation_corpus.txt").read_text(encoding="utf-8").splitlines()
        files = [(str(STDLIB / line.strip()), str(STDLIB)) for line in listed
                 if line.strip() and not line.startswith("#") and (STDLIB / line.strip()).is_file()]
        for folder in ("py_runtime_cases", "py_flow_cases", "py_projects"):
            base = REPO / "tests" / "conformance" / folder
            files += [(str(p), str(REPO)) for p in sorted(base.rglob("*.py")) if "__pycache__" not in p.parts]
        return files
    files = []
    for directory, root in corpora()[name]:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.py")):
            rel = path.relative_to(directory).as_posix()
            if name == "stdlib" and (rel.startswith("site-packages/") or "/site-packages/" in rel):
                continue
            if any(part in ("__pycache__", ".git", "node_modules") for part in path.parts):
                continue
            if name == "repo" and "real_world_repos" in path.parts:
                continue   # the "fixtures" corpus
            files.append((str(path), str(root)))
    return files


# -- facts from the graph -------------------------------------------------------------------------
OUTER_ROLES = {"Func": ("default", "decorator", "annotation", "returns"),
               "Type": ("base", "keyword", "decorator")}


def normalise_expr(text):
    try:
        if text.lstrip().startswith("*"):          # a starred base class: `class A(*bases)`
            return ast.unparse(ast.parse("f(" + text + "\n)", mode="eval").body.args[0])
        return ast.unparse(ast.parse("(" + text + "\n)", mode="eval").body)
    except SyntaxError:
        return "<unparsable> " + text


def normalise_keyword(text):
    try:
        call = ast.parse("f(" + text + "\n)", mode="eval").body
        return ast.unparse(call.keywords[0])
    except (SyntaxError, IndexError):
        return "<unparsable> " + text


def graph_facts(g):
    from orionparser.graph import model as M

    children = defaultdict(list)
    for u, v, data in g.edges(data=True):
        if data["layer"] == M.AST:
            children[u].append((data["role"], data["index"], v))
    scope_nodes = []
    for node, data in g.nodes(data=True):
        if data.get("scope_key") is None:
            continue
        kind = data["kind"]
        if kind == "File":
            skind = "module"
        elif kind == "Func":
            skind = "lambda" if data["is_lambda"] else ("async def" if data["is_async"] else "def")
        elif kind == "Type":
            if data.get("category") != "class":
                continue
            skind = "class"
        elif kind == "Ope" and data.get("type") == "Comprehension":
            skind = data["name"]
        elif kind == "Block" and data.get("scope_kind"):
            skind = data["scope_kind"]          # PEP 695 scopes
        else:
            continue
        scope_nodes.append((node, skind, data))

    def region(start):
        """Nodes the scope ``start`` evaluates (nested scopes contribute their outer parts)."""
        out = []
        if g.nodes[start]["kind"] in OUTER_ROLES:   # a def / lambda / class: its body only
            stack = [v for role, _, v in children[start] if role == "body"]
        else:
            stack = [v for _, _, v in children[start]]
        while stack:
            node = stack.pop()
            data = g.nodes[node]
            kind = data["kind"]
            if kind in OUTER_ROLES:
                if kind == "Type" and data.get("category") != "class":
                    pass
                else:
                    out.append(node)
                    stack.extend(v for role, _, v in children[node] if role in OUTER_ROLES[kind])
                    continue
            out.append(node)
            if kind == "Block" and data.get("scope_kind"):
                continue          # PEP 695 bounds / defaults / alias values: evaluated in scopes of their own
            stack.extend(v for _, _, v in children[node])
        return out

    scopes = {}
    imports = []
    classes = {}
    functions = {}
    for node, skind, data in scope_nodes:
        key = data["scope_key"]
        entry = {"key": key, "kind": skind, "qualname": data["qualname"],
                 "line": 1 if skind == "module" else data["line"]}
        if skind in ("module", "def", "async def", "lambda", "class"):
            calls = []
            counts = Counter()
            for member in region(node):
                mdata = g.nodes[member]
                mkind = mdata["kind"]
                if mkind == "Call":
                    calls.append((mdata["line"], mdata["col"], -mdata["end_line"], -mdata["end_col"],
                                  mdata["callee"]))
                elif mkind == "Sel":
                    t = mdata["type"]
                    if t in ("if", "try", "except", "match", "case"):
                        counts[t] += 1
                    elif t == "comp-if":
                        counts["comp_if"] += 1
                elif mkind == "Loop":
                    t = mdata["type"]
                    if t in ("for", "async for"):
                        counts["for"] += 1
                    elif t == "while":
                        counts["while"] += 1
                    elif t == "comprehension":
                        counts["comp_for"] += 1
                elif mkind == "Jump":
                    counts[mdata["type"]] += 1
                elif mkind == "With" and mdata.get("part") != "exit":
                    counts["with"] += 1
                elif mkind == "Stmt" and mdata["type"] == "assert":
                    counts["assert"] += 1
                elif mkind == "Ope":
                    t = mdata["type"]
                    if t == "Ternary":
                        counts["ternary"] += 1
                    elif t == "Bool":
                        counts["boolop"] += 1
                    elif t == "Comprehension":
                        counts["comprehension"] += 1
                elif mkind == "Import":
                    imports.append((member, key))
            entry["calls"] = [c[4] for c in sorted(calls)]
            entry["counts"] = {k: v for k, v in counts.items() if v}
        symbols = [(index, v) for role, index, v in children[node] if role == "symbol"]
        if symbols:
            entry["symbols"] = {g.nodes[v]["name"]: f"{g.nodes[v]['binding']}:{g.nodes[v]['flags']}"
                                for _, v in sorted(symbols)}
        elif skind in ("module", "def", "async def", "lambda", "class", "genexpr", "type params", "type variable",
                       "type alias"):
            entry["symbols"] = {}
        scopes[key] = entry
        if skind == "class":
            classes[key] = {"bases": [normalise_expr(t) for t in data["bases"]],
                            "keywords": [normalise_keyword(t) for t in data["keywords"]],
                            "decorators": [normalise_expr(t) for t in data["decorators"]]}
        elif skind in ("def", "async def"):
            functions[key] = [normalise_expr(t) for t in data["decorators"]]
    import_rows = []
    for member, owner in imports:
        data = g.nodes[member]
        for name, alias in data["names"]:
            if data["module"] is None:
                row = {"line": data["line"], "col": data["col"], "owner": owner, "kind": "import", "module": name,
                       "name": None, "asname": alias, "level": 0}
            else:
                row = {"line": data["line"], "col": data["col"], "owner": owner, "kind": "from",
                       "module": data["module"], "name": name, "asname": alias, "level": data["level"]}
            import_rows.append(row)
    import_rows.sort(key=lambda r: (r["line"], r["col"]))
    for row in import_rows:
        del row["col"]
    # names: Use node at (line, col, name) -> (access, the scope of the Var its ref edge reaches)
    names = {}
    complexity = {}
    inherits = Counter()
    for node, data in g.nodes(data=True):
        kind = data["kind"]
        if kind == "Use" and not data.get("copy_of"):
            var = next((v for _, v, e in g.out_edges(node, data=True) if e["layer"] == "ref"
                        and g.nodes[v]["kind"] == "Var"), None)
            names[(data["line"], data["col"] - 1, data["name"])] = (data.get("access"),
                                                                    g.nodes[var].get("scope") if var else None)
        elif kind == "Func" and not data.get("copy_of") and data.get("scope_key"):
            complexity[data["scope_key"]] = data.get("complexity")
        elif kind == "Type" and data.get("category") == "class" and data.get("scope_key"):
            inherits[data["scope_key"]] += sum(1 for _, _, e in g.out_edges(node, data=True)
                                               if e["layer"] == "type" and e.get("relation") == "inherits")
    return {"scopes": scopes, "imports": import_rows, "classes": classes, "functions": functions,
            "names": names, "complexity": complexity, "inherits": inherits}


NOT_COMPARABLE = Counter()       # names whose binding scope has no run-time answer: reason -> count


def compare(expected, actual):
    mismatches = []
    exp_scopes = {s["key"]: s for s in expected["scopes"]}
    act_scopes = actual["scopes"]
    for key in exp_scopes.keys() | act_scopes.keys():
        e = exp_scopes.get(key)
        a = act_scopes.get(key)
        if e is None or a is None:
            mismatches.append((key, "scope", None if e is None else (e["kind"], e["line"]),
                               None if a is None else (a["kind"], a["line"])))
            continue
        for item in ("kind", "qualname", "line"):
            if e[item] != a[item]:
                mismatches.append((key, item, e[item], a[item]))
        if "calls" in e and e["calls"] != a.get("calls"):
            mismatches.append((key, "calls", e["calls"], a.get("calls")))
        if "counts" in e and e["counts"] != a.get("counts"):
            mismatches.append((key, "counts", e["counts"], a.get("counts")))
        if "symbols" in e or "symbols" in a:
            es, as_ = e.get("symbols"), a.get("symbols")
            if es is None and as_ == {}:
                continue
            es = es or {}
            as_ = as_ or {}
            for name in sorted(es.keys() | as_.keys()):
                if es.get(name) != as_.get(name):
                    mismatches.append((key, "symbol " + name, es.get(name), as_.get(name)))
    exp_imports = expected["imports"]          # source order (line, column)
    if exp_imports != actual["imports"]:
        mismatches.append(("<module>#1", "imports", exp_imports, actual["imports"]))
    for item in ("classes", "functions"):
        for key in expected[item].keys() | actual[item].keys():
            if expected[item].get(key) != actual[item].get(key):
                mismatches.append((key, item[:-2] if item == "classes" else "decorators", expected[item].get(key),
                                   actual[item].get(key)))
    accesses = {"Load": ("read", "call"), "Store": ("write", "readwrite", "annotate"), "Del": ("del",)}
    for line, col, name, ctx, key in expected.get("names", ()):
        found = actual["names"].get((line, col, name))
        incomparable = isinstance(key, (tuple, list))
        if found is None:
            mismatches.append((key if not incomparable else "<module>#1", f"name {name} {line}:{col + 1}", ctx, None))
        elif found[0] not in accesses[ctx]:
            mismatches.append((key if not incomparable else "<module>#1", f"name {name} {line}:{col + 1}",
                               (ctx, key), found))
        elif incomparable:
            NOT_COMPARABLE[key[1]] += 1         # the access is compared; the binding scope has no run-time answer
        elif found[1] != key:
            mismatches.append((key, f"name {name} {line}:{col + 1}", (ctx, key), found))
    for key, value in expected.get("complexity", {}).items():
        if actual["complexity"].get(key) != value:
            mismatches.append((key, "complexity", value, actual["complexity"].get(key)))
    for key, facts in expected["classes"].items():
        if actual["inherits"].get(key, 0) != len(facts["bases"]):
            mismatches.append((key, "inherits edges", len(facts["bases"]), actual["inherits"].get(key, 0)))
    return mismatches


# -- why the project's parser failed --------------------------------------------------------------
FSTRING_PEP701 = "f-string (PEP 701: 入れ子の同じ引用符・式中の バックスラッシュ や # や改行・入れ子の f-string)"
_LEXER_PREFIXES = {"", "f", "r", "b", "u", "rf", "rb", "fr", "br", "F", "R", "B", "U", "RF", "RB", "FR", "BR"}


def classify_failure(source, line, col):
    """A syntax category for a parse failure at ``line`` (original line, 1-based)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "CPython も拒否"
    stmt = None
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if stmt is None or (node.lineno >= stmt.lineno and (node.end_lineno or 0) <= (stmt.end_lineno or 0)):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.If, ast.For,
                                         ast.While, ast.With, ast.Try, ast.AsyncFor, ast.AsyncWith, ast.Match,
                                         ast.TryStar)) or node.lineno == line:
                    stmt = node
    tokens = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        pass
    lo = stmt.lineno if stmt is not None else line
    hi = (stmt.end_lineno or lo) if stmt is not None else line
    in_stmt = [t for t in tokens if lo <= t.start[0] <= hi]
    for t in in_stmt:
        if t.type == tokenize.FSTRING_START:
            end = next((u for u in in_stmt if u.type == tokenize.FSTRING_END and u.start >= t.start), None)
            if end is not None and t.start <= (line, col - 1) <= end.end:
                return FSTRING_PEP701
    if any(t.type == tokenize.FSTRING_START and t.start[0] <= line <= t.end[0] for t in in_stmt):
        return FSTRING_PEP701
    for t in in_stmt:
        if t.type == tokenize.NAME and t.string in ("match", "case", "type") and t.start[0] == line and                 t.start[1] == len(source.splitlines()[line - 1]) - len(source.splitlines()[line - 1].lstrip()):
            return "ソフトキーワード (match / case / type) を名前に使う文"
    for t in in_stmt:
        if t.type == tokenize.OP and t.string == ";" and t.start[0] == line:
            return "セミコロンで区切った複数の文"
    nodes = list(ast.walk(stmt)) if stmt is not None else []
    parents = {}
    for node in nodes:
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in nodes:
        if isinstance(node, (ast.Yield, ast.YieldFrom)) and not isinstance(parents.get(node), ast.Expr):
            return "yield 式 (文以外の位置の yield / yield from)"
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) and \
                any(gen.is_async for gen in node.generators):
            return "async 内包表記 (async for)"
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.type_params:
            return "PEP 695 型引数"
        if isinstance(node, ast.TypeAlias):
            return "PEP 695 type 文"
    for t in in_stmt:
        if t.type == tokenize.NAME and not t.string.isascii():
            return "非 ASCII の識別子"
        if t.type == tokenize.STRING:
            prefix = t.string[:len(t.string) - len(t.string.lstrip("rRbBuUfF"))]
            if prefix not in _LEXER_PREFIXES:
                return f"字句: 文字列の接頭辞 {prefix!r}"
        if t.type == tokenize.FSTRING_START:
            prefix = t.string.rstrip("'\"")
            if prefix not in _LEXER_PREFIXES:
                return f"字句: 文字列の接頭辞 {prefix!r}"
        if t.type == tokenize.NUMBER and t.string.lower().startswith(("0x", "0o", "0b")) is False and \
                "_" in t.string and t.string[0] == ".":
            return "字句: 数値"
    for node in nodes:
        if isinstance(node, ast.Yield) and isinstance(node.value, ast.Tuple) and isinstance(parents.get(node), ast.Expr):
            source_line = source.splitlines()[node.lineno - 1]
            if source_line[node.value.col_offset:node.value.col_offset + 1] != "(":
                return "yield のタプル (yield a, b)"
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Tuple) and                 any(isinstance(elt, ast.Slice) for elt in node.slice.elts):
            return "添字のタプルにスライス (x[i, :])"
        if isinstance(node, ast.Assign) and len(node.targets) > 1 and                 any(isinstance(t, (ast.Tuple, ast.List)) for t in node.targets):
            return "連鎖代入の対象にタプル (a, b = c = …)"
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Tuple):
        return "式文がタプル (a, b)"
    if isinstance(stmt, ast.Delete) and len(stmt.targets) > 1:
        return "del の複数の対象 (del a, b)"
    if isinstance(stmt, ast.Assign) and len(stmt.targets) > 4:
        return "5 つ以上の連鎖代入 (a = b = c = d = e = …)"
    for node in nodes:
        if isinstance(node, ast.Starred) and isinstance(node.ctx, ast.Load) and                 not isinstance(parents.get(node), ast.Call):
            return "* の展開 (表示・return・yield・添字の中の *x)"
        if isinstance(node, ast.Slice):
            segment = ast.get_source_segment(source, node) or ""
            if segment.rstrip().endswith(":"):
                return "スライスの末尾の : (x[a:b:])"
    for node in nodes:
        if isinstance(node, ast.Starred) and not isinstance(parents.get(node), (ast.Call,)):
            parent = parents.get(node)
            if isinstance(parent, (ast.Tuple, ast.List, ast.Set)) and not isinstance(
                    parents.get(parent), (ast.Assign, ast.For)) or isinstance(parent, ast.Subscript):
                return "* の展開 (return / yield / 代入の右辺 / 添字 / 集合)"
        if isinstance(node, ast.Lambda):
            return "lambda (優先順位・引数の形)"
        if isinstance(node, ast.NamedExpr):
            return "代入式 :="
    if stmt is not None and isinstance(stmt, (ast.Global, ast.Nonlocal)):
        return "global / nonlocal"
    kinds = sorted({type(node).__name__ for node in nodes if isinstance(node, ast.expr)})
    head = type(stmt).__name__ if stmt is not None else "?"
    return f"その他 (文 {head})"


# -- one file --------------------------------------------------------------------------------------
def check_one(job):
    from orionparser.graph.py_deep import call_deep     # trees as deep as CPython accepts
    return call_deep(_check_one, job)


def _check_one(job):
    warnings.simplefilter("ignore", SyntaxWarning)   # invalid escapes in the corpus: CPython only warns
    path, root = job
    from py_ast_oracle import oracle_for_file
    from orionparser.graph.py_builder import build_py_graph, PyParseError, read_python_source, validate_py_graph

    result = {"file": path, "root": root}
    start = time.time()
    expected = oracle_for_file(path)
    if "oracle_error" in expected:
        result["mismatches"] = [("<module>#1", "oracle error", expected["oracle_error"], None)]
        return result
    if "error" in expected:
        result["excluded"] = "CPython が拒否: " + expected["error"]
        return result
    try:
        graph = build_py_graph(Path(path), root=root)
    except PyParseError as error:
        result["parser_failure"] = ("構文木なし", 0, 0, str(error))
        return result
    except Exception:  # noqa: BLE001 - a builder bug is reported as a mismatch
        result["mismatches"] = [("<module>#1", "builder error", None, traceback.format_exc(limit=6))]
        result["seconds"] = round(time.time() - start, 2)
        return result
    errors = graph.graph.get("parse_errors") or []
    if errors:
        first = errors[0]
        source = read_python_source(path)
        line, col = graph.graph.get("first_error", (first[1], 1))
        if first[0] == "f-string" and "first_error" not in graph.graph:
            category = FSTRING_PEP701
            line, col = first[1], 1
        else:
            category = classify_failure(source, line, col)
        result["parser_failure"] = (category, line, col, f"{len(errors)} 箇所")
        return result
    problems = validate_py_graph(graph)
    actual = graph_facts(graph)
    NOT_COMPARABLE.clear()
    result["mismatches"] = compare(expected, actual)
    result["not_comparable"] = dict(NOT_COMPARABLE)
    if problems:
        result["mismatches"].append(("<module>#1", "validate_py_graph", [], problems[:5]))
    result["scopes"] = len(expected["scopes"])
    result["nodes"] = graph.number_of_nodes()
    result["edges"] = graph.number_of_edges()
    result["fallbacks"] = graph.graph.get("fallbacks", 0)
    result["seconds"] = round(time.time() - start, 2)
    return result


def short(value, limit=220):
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def main(argv=None):
    warnings.simplefilter("ignore", SyntaxWarning)
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--corpus", action="append", choices=sorted(corpora()), help="corpus (repeatable; default all)")
    cli.add_argument("--file", action="append", help="check these files only")
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--show", type=int, default=30, help="mismatches shown per corpus")
    cli.add_argument("--limit", type=int, default=0)
    args = cli.parse_args(argv)
    started = time.time()
    if args.file:
        plan = {"files": [(str(Path(f).resolve()), str(Path(f).resolve().parent)) for f in args.file]}
    else:
        names = args.corpus or ["repo", "fixtures", "parser_sample", "stdlib"]
        plan = {name: corpus_files(name) for name in names}
        if args.limit:
            plan = {name: files[:args.limit] for name, files in plan.items()}
    print(f"Python {sys.version.split()[0]} ({sys.executable})  oracle: ast + symtable")
    jobs = [(name, job) for name, files in plan.items() for job in files]
    results = defaultdict(list)
    index = {job[0]: name for name, job in jobs}
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs, maxtasksperchild=50) as pool:
            for result in pool.imap_unordered(check_one, [job for _, job in jobs], chunksize=2):
                results[index[result["file"]]].append(result)
    else:
        for name, job in jobs:
            results[name].append(check_one(job))
    failed = False
    header = f"{'corpus':<14} {'files':>6} {'match':>6} {'differ':>6} {'scopes':>7} {'mismatch':>8} " \
             f"{'excluded':>8} {'parser-fail':>11}"
    print(header)
    print("-" * len(header))
    for name in plan:
        rows = results[name]
        compared = [r for r in rows if "mismatches" in r]
        matched = [r for r in compared if not r["mismatches"]]
        count = sum(len(r["mismatches"]) for r in compared)
        excluded = [r for r in rows if "excluded" in r]
        failures = [r for r in rows if "parser_failure" in r]
        print(f"{name:<14} {len(rows):>6} {len(matched):>6} {len(compared) - len(matched):>6} "
              f"{sum(r.get('scopes', 0) for r in compared):>7} {count:>8} {len(excluded):>8} {len(failures):>11}"
              f"  corpus {corpus_digest(plan[name])}")
        if count or failures:
            failed = True
        apart = Counter()
        for r in rows:
            apart.update(r.get("not_comparable") or {})
        if apart:
            print(f"    {name}: names whose binding scope has no run-time answer (access still compared): "
                  + ", ".join(f"{reason} {n}" for reason, n in apart.most_common()))
    for name in plan:
        rows = results[name]
        root_of = {r["file"]: r["root"] for r in rows}

        def rel(path):
            try:
                return os.path.relpath(path, root_of[path]).replace("\\", "/")
            except ValueError:
                return path

        compared = [r for r in rows if "mismatches" in r]
        kinds = Counter()
        for r in compared:
            for key, item, _, _ in r["mismatches"]:
                kinds[item.split(" ")[0]] += 1
        if kinds:
            print(f"\n[{name}] mismatches by item: {dict(kinds.most_common())}")
            shown = 0
            for r in sorted(compared, key=lambda r: r["file"]):
                for key, item, exp, act in r["mismatches"]:
                    if shown >= args.show:
                        break
                    print(f"  {rel(r['file'])} :: {key} :: {item}\n      CPython: {short(exp)}\n      graph:   {short(act)}")
                    shown += 1
            files = Counter(rel(r["file"]) for r in compared for _ in r["mismatches"])
            print(f"  files with mismatches ({len(files)}): " + ", ".join(f"{f} ({n})" for f, n in files.most_common(40)))
        excluded = [r for r in rows if "excluded" in r]
        if excluded:
            print(f"\n[{name}] out of scope: {len(excluded)} files")
            for r in sorted(excluded, key=lambda r: r["file"]):
                print(f"    {rel(r['file'])}: {r['excluded']}")
        failures = [r for r in rows if "parser_failure" in r]
        if failures:
            by_cat = Counter(r["parser_failure"][0] for r in failures)
            print(f"\n[{name}] the project's parser fails: {len(failures)} files, by syntax:")
            for category, number in by_cat.most_common():
                print(f"  {number:>5}  {category}")
                for r in sorted((r for r in failures if r["parser_failure"][0] == category), key=lambda r: r["file"]):
                    _, line, col, detail = r["parser_failure"]
                    print(f"           {rel(r['file'])}:{line}:{col} ({detail})")
        fallbacks = sum(r.get("fallbacks", 0) for r in compared)
        if compared:
            print(f"\n[{name}] nodes placed at the parent's location (AST dict without a position): {fallbacks}")
            biggest = max(compared, key=lambda r: r.get("nodes", 0))
            print(f"[{name}] largest graph: {rel(biggest['file'])} nodes {biggest.get('nodes')} edges "
                  f"{biggest.get('edges')}; slowest: " + ", ".join(
                      f"{Path(r['file']).name} {r.get('seconds')}s"
                      for r in sorted(compared, key=lambda r: -(r.get('seconds') or 0))[:3]))
    print(f"\nelapsed {time.time() - started:.1f}s  jobs {args.jobs}  exit {1 if failed else 0}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
