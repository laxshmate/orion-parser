"""Check positioned rejection of delimiter deletions and balanced invalid C17 inputs."""
import argparse
import csv
import re
import subprocess

from check_c17 import DEFAULT_CLANG, FLAGS, ROOT, check_version
from orionparser.languages.c.lexer import CParseError
from orionparser.languages.c.pipeline import CPipeline


def malformed_inputs(pipeline):
    seen = set()
    with (ROOT / "docs/conformance/c17-examples.tsv").open(encoding="utf-8") as stream:
        inputs = dict.fromkeys(row["source"] for row in csv.DictReader(stream, delimiter="\t"))
    for source in inputs:
        if source.startswith("fixture:"):
            source = (ROOT / "tests/languages/c" / source.removeprefix("fixture:")).read_text(encoding="utf-8")
        for token in pipeline.tokenize(source):
            if token["type"] not in {"(", ")", "[", "]", "{", "}"}:
                continue
            offset = token["offset"]
            # Preserve neighboring token boundaries and all physical line positions.
            length = len(token["value"])
            bad = source[:offset] + " " * length + source[offset + length:]
            if bad not in seen:
                seen.add(bad)
                yield bad


def check_rejection(pipeline, compiler, source, *, reference_accepts=False):
    try:
        pipeline.parse(source)
    except CParseError as error:
        if not (0 <= error.offset <= len(source) and error.line > 0 and error.column > 0):
            raise ValueError(f"invalid diagnostic position in {source!r}") from error
    else:
        raise ValueError(f"Orion accepted invalid input: {source!r}")
    result = subprocess.run([compiler, *FLAGS, "-Wno-deprecated-non-prototype", "-ferror-limit=1",
                             "-x", "cpp-output", "-fsyntax-only", "-"], input=source.rstrip("\n") + "\n",
                            capture_output=True, text=True, encoding="utf-8")
    if reference_accepts:
        if result.returncode:
            raise ValueError(f"reference behavior changed for {source!r}: {result.stderr}")
    elif not result.returncode or not re.search(r"<stdin>:\d+:\d+: error:", result.stderr):
        raise ValueError(f"expected a Clang diagnostic for {source!r}: {result.stderr}")


def check_semantic_diagnostics(pipeline, compiler):
    with (ROOT / "docs/conformance/c17-semantic-diagnostics.tsv").open(encoding="utf-8") as stream:
        cases = list(csv.DictReader(stream, delimiter="\t"))
    for case in cases:
        source = case["source"]
        unit = pipeline.parse(source)
        value = unit["declarations"][0]["body"]["items"]
        for part in case["ast_path"].split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        if value != case["expected"]:
            raise ValueError(f"unexpected syntax tree for {source!r}: {value!r}")
        result = subprocess.run([compiler, *FLAGS, "-x", "cpp-output", "-fsyntax-only", "-"],
                                input=source + "\n", capture_output=True, text=True, encoding="utf-8")
        errors = [line for line in result.stderr.splitlines() if ": error:" in line]
        if not result.returncode or len(errors) != 1 or case["clang_diagnostic"] not in errors[0]:
            raise ValueError(f"unexpected semantic diagnostic for {source!r}: {result.stderr}")
    print(f"{len(cases)} type-dependent diagnostics distinguished from syntax rejection")


# '$' in an identifier (GNU -fdollars-in-identifiers): Clang 18 accepts it by default and reports
# "'$' in identifier" only under -pedantic (an error with -pedantic-errors, never in a system header).
# The strict parse must reject it at the same line and column as Clang; GNU mode and a system
# header (line marker flag 3) must accept it, as Clang does without -pedantic-errors.
DOLLAR_IDENTIFIERS = (
    "int $x;",
    "int a$b = 1;",
    "int f$(void) { return 0; }",
    "struct s$ { int m; };",
    "struct s { int m$; };",
    "int f(void) { l$: return 0; }",
    "enum { E$ };",
    "typedef int t$;",
    "int f(int p$) { return p$; }",
    "int $;",
    "int a$1$, $2;",
    "int f(void) { struct { int $m; } $v; return $v.$m + f(); }",
)
# The UCN spelling of '$' is not an identifier character in Clang 18 in any mode ("character '$'
# cannot be specified by a universal character name"), so every Orion mode rejects it too.
DOLLAR_UCNS = ("int \\u0024y;", "int y\\U00000024;")


def clang_error(compiler, flags, source):
    result = subprocess.run([compiler, *flags, "-x", "cpp-output", "-fsyntax-only", "-"], input=source + "\n",
                            capture_output=True, text=True, encoding="utf-8")
    return result.returncode, result.stderr


def check_dollar_identifiers(pipeline, compiler):
    position = re.compile(r"<stdin>:(\d+):(\d+): error: '\$' in identifier \[-Werror,-Wdollar-in-identifier-extension\]")
    marker = '# 1 "/usr/include/x.h" 1 3 4\n'
    default_flags = [*FLAGS[:-1], "-Werror"]                     # no -pedantic: every other warning is an error
    system_flags = [*FLAGS, "-Wno-gnu-line-marker"]
    for source in DOLLAR_UCNS:
        for gnu, prefix in ((False, ""), (True, ""), (False, marker)):
            try:
                pipeline.parse_with_positions(prefix + source, gnu_extensions=gnu)
            except CParseError:
                pass
            else:
                raise ValueError(f"Orion accepted {prefix + source!r} (gnu_extensions={gnu})")
        for flags, prefix in ((FLAGS, ""), (default_flags, ""), (system_flags, marker)):
            rc, stderr = clang_error(compiler, flags, prefix + source)
            if not rc or "character '$' cannot be specified by a universal character name" not in stderr:
                raise ValueError(f"Clang reference changed for {prefix + source!r}: {stderr}")
    for source in DOLLAR_IDENTIFIERS:
        try:
            pipeline.parse(source)
        except CParseError as error:
            orion = (error.line, error.column)
            if "'$' in identifier" not in error.message:
                raise ValueError(f"unexpected Orion diagnostic for {source!r}: {error.message}") from error
        else:
            raise ValueError(f"strict parse accepted {source!r}")
        rc, stderr = clang_error(compiler, FLAGS, source)
        first = position.search(stderr)
        if not rc or first is None or (int(first[1]), int(first[2])) != orion:
            raise ValueError(f"Clang -pedantic-errors differs for {source!r} (Orion {orion}): {stderr}")
        pipeline.parse_with_positions(source, gnu_extensions=True)
        pipeline.parse_with_positions(marker + source)
        for flags, prefix in ((default_flags, ""), (system_flags, marker)):
            rc, stderr = clang_error(compiler, flags, prefix + source)
            if rc:
                raise ValueError(f"Clang rejects {prefix + source!r} with {flags}: {stderr}")
    print(f"{len(DOLLAR_IDENTIFIERS)} '$' identifiers rejected by the strict parse at Clang's -pedantic-errors "
          f"position and accepted in GNU mode and system headers as by Clang; {len(DOLLAR_UCNS)} UCN spellings "
          "of '$' rejected in every mode by both")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--clang", default=DEFAULT_CLANG)
    compiler = cli.parse_args().clang
    check_version(compiler)
    pipeline = CPipeline()
    count = 0
    for source in malformed_inputs(pipeline):
        check_rejection(pipeline, compiler, source)
        count += 1
    print(f"{count} distinct delimiter deletions rejected with positions by Clang and Orion")
    with (ROOT / "docs/conformance/c17-balanced-rejections.tsv").open(encoding="utf-8") as stream:
        cases = list(csv.DictReader(stream, delimiter="\t"))
    for case in cases:
        check_rejection(pipeline, compiler, case["source"])
    print(f"{len(cases)} balanced invalid translation units rejected with positions by Clang and Orion")
    for source in ("int * _Atomic (p);", "int f(int [const *]);"):
        check_rejection(pipeline, compiler, source, reference_accepts=True)
    print("2 C17 declarator differences reproduced against Clang")
    check_dollar_identifiers(pipeline, compiler)
    check_semantic_diagnostics(pipeline, compiler)



if __name__ == "__main__":
    main()
