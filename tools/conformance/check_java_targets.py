"""Ask javac what may stand before `=`, `+=` and beside `++` / `--` (JLS 15.8.5, 15.14, 15.15, 15.26), and compare.

Every operand is put into a class where its names are declared, so that javac accepts exactly the variables.  Orion
decides from the syntax alone; javac's parser takes any expression and the error comes from attribution, so the
reference is the outcome after both stages.  The tree Orion builds is compared with javac's by the case
"parenthesized targets" of check_java_positions.py.
"""
import argparse
from collections import Counter
from pathlib import Path
import subprocess
import tempfile

from check_java_modules import ROOT
from orionparser.languages.java.pipeline import JavaPipeline

FRAME = """class B {{ int y; }}
class T extends B {{ int x; static int s; int[] a; int[][] n; T t; boolean c; int f() {{ return 1; }} T g() {{ return this; }}
int[] h() {{ return a; }} void m(int p) {{ int v = 0; {0} }} }}
"""
VARIABLES = ["x", "a[0]", "this.x", "(this).x", "t.x", "(t).x", "g().x", "h()[0]", "(a)[0]", "n[0][1]", "(n[0])[1]", "T.s",
             "T.this.x", "super.y", "T.super.y", "v", "p", "new T().x", "(t = g()).x", "(c ? t : t).x", "((T) t).x", "t.t.x", "t.a[v]"]
VALUES = ["f()", "x + 1", "1", "this", "x = 1", "x++", "++x", "-x", "(int) x", "null", '"s"', "new T()", "T.class", "c ? x : v",
          "g()", "!c", "this.f()", "new int[1]", "t instanceof T", "switch (x) { default -> x; }", "x += 1"]
FORMS = ["{} = 2;", "{} += 1;", "{} >>>= 1;", "{}++;", "{}--;", "++{};", "--{};", "int q = {} = 2;", "f(); v = 1 + {}++;", "int q = - --{};"]
WRAPS = ["{}", "({})", "(({}))", "( /* c */ ( ( {} ) ) )"]

# What attribution says of an operand that is no variable: in general, `this`, and `T.class` (a field that is final).
NOT_A_VARIABLE = {"compiler.err.unexpected.type", "compiler.err.cant.assign.val.to.this", "compiler.err.cant.assign.val.to.var"}


def cases():
    for operand in VARIABLES + VALUES:
        for wrap in WRAPS:
            if wrap == "{}" and operand in VALUES and any(c in operand for c in " +=-") and operand != "new T()":
                continue                # without parentheses the operator belongs to a part of it
            for form in FORMS:
                yield form.format(wrap.format(operand))
    # the lambda, cast and statement readings of `(x)`
    yield from ["(x) = (v) = 1;", "(x) = v = (a[0]) = 1;", "((x) = 1);", "(x);", "((x)++);", "for ((x) = 0; (x) < 1; (x)++) ;",
                "for (int i = 0; i < 1; (i) += 1, --(i)) ;", "int q = (x) + 1;", "int q = (x) - (v);", "int q = (int) (x)++;", "int q = (int) (x) = 1;",
                "int q = (v)++ + ++(v);", "int q = (x)+++v;", "Runnable r = () -> (x) = 1;", "Runnable r = () -> (x)++;", "java.util.function.IntUnaryOperator r = (x) -> (x) + 1;",
                "java.util.function.IntUnaryOperator r = (i) -> (i)++;", "int q = switch (x) { case 1 -> { yield (x)++; } default -> (x) = 1; };",
                "switch (x) { case 1 -> (x) = 1; default -> (x)++; }", "switch (x) { case 1 -> (x); default -> { } }",
                "if (c) (x) = 1; else (x)--;", "l: (x) = 1;", "do (x)++; while (c);", "(x)[0] = 1;", "(a) = (h());", "(a) = {1};", "(x) = ;", "() = 1;",
                "(x, v) = 1;", "((a)[(v)]) = (1);", "(x)++ ++;", "((x)++)++;", "++(++x);", "++x++;", "(c) = true;", "(c) &= (c) |= true;", "!(c) = true;",
                "- (x) = 1;", "(x) == 1;", "(x) =+ 1;", "return (x) = 1;", "return; "]


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jdk", type=Path, default=ROOT / ".venv/toolchains/jdk-21.0.2")
    args = cli.parse_args()
    counts, failures = Counter(), []
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        subprocess.run([args.jdk / "bin/javac", "-d", stage, ROOT / "tools/conformance/JavaStageOracle.java"], check=True)
        paths = {}
        for i, case in enumerate(dict.fromkeys(cases())):
            path = stage / f"c{i}" / "T.java"
            path.parent.mkdir()
            path.write_text(FRAME.format(case))
            paths[str(path)] = case
        output = subprocess.check_output([args.jdk / "bin/java", "-cp", stage, "JavaStageOracle", *paths], text=True)
        pipeline = JavaPipeline()
        for line in output.splitlines():
            _, path, where, code = line.split("\t")
            result = pipeline.analyze_file(Path(path))
            syntactic = where in ("-", "parse") or code in NOT_A_VARIABLE
            if not syntactic:           # an error no parser can see (types); Orion accepts what javac's parser accepts
                counts[f"rejected by the types ({code})"] += 1
                if not result.success:
                    failures.append((paths[path], result.errors, where, code))
                continue
            counts[f"javac {'accepts' if where == '-' else f'rejects in {where}: {code}'}"] += 1
            if result.success != (where == "-"):
                failures.append((paths[path], result.errors or "accepted", where, code))
    for case, orion, where, code in failures:
        print(f"{case}\n    Orion {orion}; javac {where} {code}")
    for what, n in sorted(counts.items()):
        print(f"{n:5} {what}")
    print(f"{sum(counts.values())} cases, {len(failures)} differences")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
