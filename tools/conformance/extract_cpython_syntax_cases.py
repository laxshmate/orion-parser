"""Extract the source snippets of CPython's own tests (python-property-graph-spec.md §16.5).

    python tools/conformance/extract_cpython_syntax_cases.py [--test-dir DIR] [--out FILE] [--summary]

Reads the test modules of ``Lib/test`` (default: the ``test`` package of the running Python) and
collects, mechanically:

* every doctest example (``>>>`` / ``...``) of every docstring of the module;
* every string or bytes constant of the module, and every expression made only of constants
  (``"(" * 200``, ``"a" + "b"``, ``"x %s" % "y"``, ``"{}".format(1)``, ``textwrap.dedent("...")``,
  ``"..." .encode(...)``) — evaluated without running the test;
* f-strings whose fields are constants.

Each snippet is compiled by CPython (``compile(snippet, "<file>", "exec")``; ``bytes`` as bytes)
and classified: ``error`` (SyntaxError, IndentationError, TabError), ``accept`` (compiles), or
``other`` (another exception, e.g. MemoryError).  Snippets are de-duplicated (first occurrence
wins).  Output: JSON Lines ``{"id", "file", "line", "kind", "source" | "source_b64"}``.

Used by ``check_py_rejections.py`` (input set (a)).
"""
from __future__ import annotations

import argparse
import ast
import base64
import doctest
import json
import sys
import sysconfig
import textwrap
import warnings
from pathlib import Path

FILES = (
    "test_syntax.py", "test_grammar.py", "test_exceptions.py", "test_fstring.py", "test_named_expressions.py",
    "test_patma.py", "test_type_params.py", "test_type_aliases.py", "test_unpack_ex.py",
    "test_positional_only_arg.py", "test_keywordonlyarg.py", "test_string_literals.py", "test_tokenize.py",
    "test_eof.py", "test_compile.py", "test_symtable.py", "test_scope.py", "test_global.py",
    "test_generators.py", "test_coroutines.py", "test_flufl.py", "test_utf8source.py", "test_source_encoding.py",
    "test_unicode_identifiers.py", "test_with.py", "test_genexps.py", "test_listcomps.py", "test_setcomps.py",
    "test_dictcomps.py", "test_unpack.py", "test_pep646_syntax.py", "test_baseexception.py", "test_opcodes.py",
    "test_peepholer.py", "test_future_stmt/test_future.py", "test_future_stmt/test_future_multiple_imports.py",
    "test_ast/test_ast.py", "test_compiler_codegen.py", "test_lambda.py", "test_funcattrs.py",
    "test_print.py", "test_raise.py", "test_class.py", "test_super.py",
    "test_typing.py", "test_annotationlib.py", "test_type_annotations.py", "test_string.py", "test_traceback.py",
    "test_cmd_line_script.py", "test_codeop.py", "test_repl.py", "test_unparse.py", "test_ast/snippets.py",
    "test_multiline_string.py", "test_int_literal.py", "test_float.py", "test_complex.py", "test_long.py",
    "test_int.py", "test_bytes.py", "test_unicode_escapes.py", "test_str.py", "test_charmapcodec.py",
)
MAX_SNIPPET = 200_000


def _const(node, env):
    """The value of an expression made of constants, or raise ValueError."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (str, bytes, int, float, bool)) or node.value is None:
            return node.value
        raise ValueError
    if isinstance(node, ast.BinOp):
        left, right = _const(node.left, env), _const(node.right, env)
        if isinstance(node.op, ast.Add) and type(left) is type(right) and isinstance(left, (str, bytes)):
            return left + right
        if isinstance(node.op, ast.Mult):
            if isinstance(left, (str, bytes)) and isinstance(right, int) and 0 <= right <= 100_000:
                if len(left) * right <= MAX_SNIPPET:
                    return left * right
            if isinstance(right, (str, bytes)) and isinstance(left, int) and 0 <= left <= 100_000:
                if len(right) * left <= MAX_SNIPPET:
                    return right * left
            if isinstance(left, int) and isinstance(right, int) and abs(left) < 10 ** 6 and abs(right) < 10 ** 6:
                return left * right
        if isinstance(node.op, ast.Mod) and isinstance(left, (str, bytes)):
            return left % right
        if isinstance(node.op, (ast.Add, ast.Sub)) and isinstance(left, int) and isinstance(right, int):
            return left + right if isinstance(node.op, ast.Add) else left - right
        raise ValueError
    if isinstance(node, ast.Tuple):
        return tuple(_const(e, env) for e in node.elts)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue) and value.format_spec is None:
                inner = _const(value.value, env)
                parts.append({-1: str, 115: str, 114: repr, 97: ascii}[value.conversion](inner))
            else:
                raise ValueError
        return "".join(parts)
    if isinstance(node, ast.Call):
        func = node.func
        if node.keywords:
            raise ValueError
        args = [_const(a, env) for a in node.args]
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) and func.value.id == "textwrap" and func.attr == "dedent":
                return textwrap.dedent(*args)
            if isinstance(func.value, ast.Name) and func.value.id == "textwrap" and func.attr == "indent":
                return textwrap.indent(*args)
            base = _const(func.value, env)
            if isinstance(base, str) and func.attr in ("format", "encode", "join", "replace", "strip", "lstrip",
                                                         "rstrip", "lower", "upper"):
                if func.attr == "join":
                    raise ValueError
                return getattr(base, func.attr)(*args)
            if isinstance(base, bytes) and func.attr in ("decode", "replace", "strip"):
                return getattr(base, func.attr)(*args)
        if isinstance(func, ast.Name) and func.id in ("dedent",):
            return textwrap.dedent(*args)
        raise ValueError
    if isinstance(node, ast.Name) and node.id in env:
        return env[node.id]
    raise ValueError


def _snippets_of(path):
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    tree = ast.parse(text)
    out = []
    parser = doctest.DocTestParser()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc and ">>>" in doc:
                try:
                    examples = parser.get_examples(doc)
                except ValueError:
                    examples = []
                start = node.body[0].lineno if node.body else 1
                for example in examples:
                    out.append((example.source, start + example.lineno, "doctest"))
        # module-level string variables used in doctests (__test__ dicts)
    seen_nodes = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr, ast.Call)):
            continue
        if id(node) in seen_nodes:
            continue
        try:
            value = _const(node, {})
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, UnicodeError):
            continue
        if isinstance(value, (str, bytes)) and value and len(value) <= MAX_SNIPPET:
            out.append((value, getattr(node, "lineno", 0), "constant"))
            for child in ast.walk(node):
                seen_nodes.add(id(child))
    # strings inside __test__ dict values that are doctests
    return out


def classify(snippet):
    """'error' / 'accept' / 'other' and the exception's type name."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            compile(snippet, "<file>", "exec", dont_inherit=True)
        except SyntaxError as error:
            return "error", type(error).__name__
        except Exception as error:  # noqa: BLE001 - MemoryError, RecursionError, ValueError, ...
            return "other", type(error).__name__
    return "accept", None


def extract(test_dir=None, files=FILES):
    test_dir = Path(test_dir) if test_dir else Path(sysconfig.get_paths()["stdlib"]) / "test"
    rows = []
    seen = set()
    for name in files:
        path = test_dir / name
        if not path.exists():
            continue
        for snippet, line, how in _snippets_of(path):
            key = (type(snippet).__name__, snippet)
            if key in seen:
                continue
            seen.add(key)
            kind, exc = classify(snippet)
            row = {"id": f"{name}:{line}:{len(rows)}", "file": name, "line": line, "how": how, "kind": kind,
                   "exception": exc}
            if isinstance(snippet, bytes):
                row["source_b64"] = base64.b64encode(snippet).decode("ascii")
            else:
                row["source"] = snippet
            rows.append(row)
    return rows


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--test-dir", default=None)
    cli.add_argument("--out", default=None)
    cli.add_argument("--summary", action="store_true")
    args = cli.parse_args(argv)
    rows = extract(args.test_dir)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=True, separators=(",", ":")) + "\n")
    from collections import Counter
    by = Counter((r["file"], r["kind"]) for r in rows)
    files = sorted({r["file"] for r in rows})
    print(f"{len(rows)} snippets from {len(files)} files: "
          f"error {sum(1 for r in rows if r['kind'] == 'error')}, accept {sum(1 for r in rows if r['kind'] == 'accept')}, "
          f"other {sum(1 for r in rows if r['kind'] == 'other')}")
    if args.summary:
        for f in files:
            print(f"  {f:45s} error {by[(f, 'error')]:5d}  accept {by[(f, 'accept')]:5d}  other {by[(f, 'other')]:3d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
