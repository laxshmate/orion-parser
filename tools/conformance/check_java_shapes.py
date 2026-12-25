"""Ask javac's parser which shapes it accepts around annotated method references, casts, modifiers of patterns, explicit
type arguments, `throws` and stray semicolons, and compare with Orion (java-property-graph-spec.md 2.4).

Every combination of a shape and a place is a file of its own.  Orion has to accept what javac's parser accepts and to
refuse what it refuses.  Three shapes are the exception, where javac is stricter than the grammar of JLS SE 21; they are
accepted, and the check asks javac itself for the evidence:

- a stray `;` before a record that is the first declaration (JLS 7.6): javac accepts it behind another declaration
- a pattern javac's lookahead in a `case` does not recognize (JLS 14.30.1): javac accepts the same pattern behind `instanceof`
- a method reference to a type with annotations inside its name, `a.@X B::c` (JLS 15.13): javac accepts the type elsewhere

Three mistakes that javac's parser lets through and its attribution always refuses are refused by the grammar (JLS 4.5.1,
15.16, 15.14): a primitive type as type argument, a cast of a lambda expression to a primitive type, and `B::c++`.
"""
import argparse
from collections import Counter
from itertools import product
from pathlib import Path
import subprocess
import tempfile

from check_java_modules import ROOT
from orionparser.languages.java.pipeline import JavaPipeline

REFERENCES = ["@X B::c", "@X B::new", "@X a.B::c", "a.@X B::c", "@X B<C>::c", "@X B<@Y C>.D::new", "@X B[]::new", "@X int[]::new",
              "@X B @Y []::new", "@X(1) @Y B::<D>c", "B::c", "int[]::new"]
PLACES = ["Object o = {};", "Object o = ({});", "Object o = (T<U>) {};", "Object o = (T) {};", "Object o = (T[]) {};", "Object o = (int) {};",
          "Object o = (T & U<V>) {};", "Object o = (T<U> & V) {};", "Object o = (T & U) {};", "Object o = (@Y T) {};", "Object o = (T<U>.V) {};",
          "Object o = (T<U>) (V<W>) {};", "Object o = p ? {} : q;", "Object o = p ? q : {};", "Object o = {} == p;", "Object o = p + {};",
          "Object o = {} instanceof T;", "Object o = !{};", "Object o = -{};", "Object o = q = {};", "Object[] o = {{ {}, {} }};", "Object o = a[{}];",
          "Object o = new T({}, 1);", "Object o = () -> {};", "Object o = x -> {};", "Object o = f({});", "Object o = {}.x;", "Object o = {}::y;",
          "Object o = switch ({}) {{ default -> {}; }};", "@Z({}) int o;", "@Z(a = {}) int o;",
          "void m() {{ return {}; }}", "void m() {{ throw {}; }}", "void m() {{ {}; }}", "void m() {{ if ({}) ; }}", "void m() {{ for (T t : {}) ; }}",
          "void m() {{ assert {} : {}; }}", "void m() {{ synchronized ({}) {{ }} }}", "void m() {{ switch (a) {{ case {}: }} }}",
          "void m() {{ var v = {}; v += {}; }}",
          "Object o = {}.x();", "Object o = {}[0];", "Object o = {}.<T>x();", "Object o = {}.new T();", "Object o = {}::y::z;", "Object o = {}::y.z;",
          "Object o = {}++;", "Object o = ({}).x;", "Object o = {}.class;", "void m() {{ switch (a) {{ case 1, {}: }} }}", "void m() {{ switch (a) {{ case {} == 1: }} }}",
          "void m() {{ switch (a) {{ case ({}): }} }}", "void m() {{ switch (a) {{ case 1 == {} -> {{ }} default -> {{ }} }} }}", "@Z({} == 1) int o;", "@Z(({})) int o;",
          "@Z({{ {}, 1 }}) int o;", "@Z(p ? {} : q) int o;", "A() {{ this({}); }}", "A() {{ super({}); }}"]
TYPES = ["T", "a.T", "T<U>", "T<U>.V", "T<U>.V<W>", "T<?>[]", "T[]", "int", "int[]", "T & U", "T<U> & V", "T & U<V>", "@Y T", "@Y T<U>", "@Y int",
         "a.@Y T", "T @Y []", "T<U[]>", "T<a.U, V>", "T<T<U>>",
         "a[i]", "a[i][j]", "a.b[c.d]", "a[i].b", "a < b", "a > b", "a >> b", "a & b", "a[i] & b[j]", "f(a)", "a == b", "a, b"]
OPERANDS = ["x", "1", "+1", "-1", "-x", "++x", "--x", "!x", "~x", "(x)", "(x) + 1", "this", "super.x", "new T()", "null", "\"s\"", "x -> x", "(x) -> x",
            "() -> x", "switch (x) { default -> 1; }", "int.class", "x.y", "@X B::c", "*x", ".x", "[0]", "", "? 1 : 2", "&& x", "instanceof T"]
MODIFIERS = ["", "final", "@X", "@X final", "final @X", "final final", "@X @Y(1)", "static", "abstract"]
PATTERNS = ["{} B b", "{} B(int a)", "{} B()", "{} B<C>(int a)", "{} a.B(int a)", "{} B<C>.D(int a)", "{} B<C>.D d", "{} B<C>[] b", "{} B[] b",
            "{} int[][] b", "{} var v", "{} B", "B({} int a)", "B({} var a)", "B({} C(int a))", "B(int z, {} C(int a))", "B(int z, {} int a)", "B({} C[] a, int z)",
            "B(C(), {} D(int a))", "B(C<D> c, {} D(int a))", "B(int a, C<D>.E({} int b))", "B(C({} D(int a)))", "{} B(final int a, C c)", "a.@Y B({} int a)"]
PATTERN_PLACES = ["void m() {{ switch (o) {{ case {} -> {{ }} default -> {{ }} }} }}", "void m() {{ switch (o) {{ case {}: default: }} }}",
                  "void m() {{ switch (o) {{ case {} when b > 1 -> {{ }} default -> {{ }} }} }}", "boolean p = o instanceof {};",
                  "boolean p = o instanceof {} && b;", "Object p = switch (o) {{ case {} -> 1; default -> 2; }};"]
GRAMMAR = ("primitive type argument requires array dimensions", "lambda requires a reference cast",
           "expected a variable before ++")
ARGUMENTS = ["<?>", "<? extends B>", "<? super B>", "<@X ?>", "<B, ?>", "<B>", "<B<?>>", "<int>", "<int[]>", "<B, C<D>>", "<@X B>", "<>"]
CALLS = ["Object o = this.{}m();", "Object o = B.{}m();", "Object o = super.{}m();", "Object o = A.super.{}m();", "Object o = f().{}m();",
         "Object o = new {} B();", "Object o = b.new {} C();", "Object o = B::{}m;", "Object o = B::{}new;", "Object o = this::{}m;", "Object o = super::{}m;",
         "Object o = B<C>::{}m;", "A() {{ {}this(); }}", "A() {{ {}super(); }}", "A() {{ b.{}super(); }}"]
THROWN = ["B", "a.B", "@X B", "a.@X B", "B<C>", "a.B<C>", "B<C>.D", "a.B<C>.@X D", "B, C", "B, C<D>", "B<C>, D", "@X B<C>", "B[]", "int", "B<?>", "B<>"]
THROWS = ["void m() throws {} {{ }}", "A() throws {} {{ }}", "abstract void m() throws {};", "<T> void m() throws {} {{ }}", "int m()[] throws {} {{ }}"]
DECLARATIONS = ["class {n} {{ }}", "interface {n} {{ }}", "enum {n} {{ }}", "record {n}() {{ }}", "@interface {n} {{ }}", "@X class {n} {{ }}",
                "@X record {n}() {{ }}", "public record {n}(int a) {{ }}", "final record {n}<T>() {{ }}", "final class {n} {{ }}", "sealed interface {n} permits B {{ }}"]
HEADS = ["", ";", ";;", "import a.B;", "import a.B; ;", "package p;", "package p; ;", "package p; import a.B; ; ;"]


def cases():
    """(group, source, the source that shows a difference to be javac's)"""
    for reference, place in product(REFERENCES, PLACES):
        yield "annotated reference", "class A { " + place.replace("{{", "\0").replace("}}", "\1").replace("{}", reference).replace("\0", "{").replace("\1", "}") + " }", \
            "class A { a.@X B x; }" if reference.startswith("a.@X") else None
    for kind, operand in product(TYPES, OPERANDS):
        yield "cast", f"class A {{ Object o = ({kind}) {operand}; }}", None
    for modifier, pattern in product(MODIFIERS, PATTERNS):
        text = pattern.replace("{}", modifier).strip()
        for place in PATTERN_PLACES:
            yield "pattern", f"class A {{ {place.format(text)} }}", f"class A {{ {PATTERN_PLACES[3].format(text)} }}"
    for arguments, call in product(ARGUMENTS, CALLS):
        yield "explicit type arguments", f"class A {{ {call.format(arguments)} }}", None
    for thrown, place in product(THROWN, THROWS):
        yield "throws", f"class A {{ {place.format(thrown)} }}", None
    for head, first, second in product(HEADS, DECLARATIONS, ["", "; ", "; record C() { }", "record C() { }"]):
        first = first.format(n="A")
        yield "stray semicolon", f"{head} {first} {second}", f"class Z {{ }} ; {first} {second}"


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--jdk", type=Path, default=ROOT / ".venv/toolchains/jdk-21.0.2")
    cli.add_argument("--save", type=Path, help="write the accepted files here (for check_java_positions.py)")
    args = cli.parse_args()
    groups, evidence = {}, {}
    for group, source, other in cases():
        groups.setdefault(source, group)
        evidence.setdefault(source, other)
    sources = list(dict.fromkeys([*groups, *(e for e in evidence.values() if e)]))
    counts, failures, verdicts = Counter(), [], {}
    pipeline = JavaPipeline()
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        subprocess.run([args.jdk / "bin/javac", "-d", stage, ROOT / "tools/conformance/JavaStageOracle.java"], check=True)
        paths = {}
        for i, source in enumerate(sources):
            path = stage / f"c{i}" / "A.java"
            path.parent.mkdir()
            path.write_text(source)
            paths[str(path)] = source
        names = list(paths)
        for start in range(0, len(names), 1000):
            output = subprocess.check_output([args.jdk / "bin/java", "-cp", stage, "JavaStageOracle", *names[start:start+1000]], text=True)
            for line in output.splitlines():
                _, path, where, code = line.split("\t")
                verdicts[paths[path]] = where != "parse", code
    for i, (source, group) in enumerate(groups.items()):
        accepted, code = verdicts[source]
        try:
            pipeline.parse(source)
            mine = "accepted"
        except ValueError as error:
            mine = str(error)
        if accepted == (mine == "accepted"):
            counts[group, "both accept" if accepted else "both refuse"] += 1
            if accepted and args.save:
                path = args.save / f"{i}" / "A.java"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source)
        elif mine == "accepted" and evidence[source] and verdicts[evidence[source]][0]:
            counts[group, "only javac refuses (JLS allows it)"] += 1
        elif accepted and code != "-" and mine.endswith(GRAMMAR):
            counts[group, "refused here by the grammar, by javac in attribution"] += 1
        else:
            counts[group, "DIFFERENT"] += 1
            failures.append((source, mine, code))
    for source, mine, code in failures:
        print(f"{source}\n    Orion: {mine}; javac: {code}")
    for (group, what), n in sorted(counts.items()):
        print(f"{n:6} {group}: {what}")
    print(f"{len(groups)} cases, {len(failures)} differences")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
