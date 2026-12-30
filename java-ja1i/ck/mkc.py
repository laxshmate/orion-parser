"""mk.py TREE BUNDLE CACHE [-m MUTATIONS]: the implementer's check (oracle + compare) of TREE on single-file programs."""
import sys, subprocess, pathlib, tempfile, collections, json, os, importlib, types, shutil
T = sys.argv[1]; sys.path[:0] = [T + "/src", T + "/tools/conformance"]
import check_java_names as K
from orionparser.graph import java_builder as JB
from orionparser.languages.java.pipeline import JavaPipeline
def read(path):
    out = {}
    for part in open(path, encoding="utf-8", newline="").read().split("\x01"):
        if part: n, _, s = part.partition("\n"); out[n] = s.split("\x02")[0]
    return out
B = read(sys.argv[2]); c = pathlib.Path(sys.argv[3]).resolve(); jdk = pathlib.Path(os.environ["ORION_JDK"])
if not (c / "answers.txt").exists():
    shutil.rmtree(c, ignore_errors=True)
    for n, s in B.items(): (c / "f" / n).mkdir(parents=True); (c / "f" / n / "A.java").write_bytes(s.encode())
    K.compile_oracle(jdk, c / "cls"); (c / "lst").write_text("\n".join(f"{n}/A.java" for n in B))
    K.oracle(jdk, c / "cls", ["--release", "--separate", *(f"{n}/A.java" for n in B)], c / "answers.txt", memory="2g", cwd=c / "f")
spans, errors = K.blocks(c / "answers.txt"); pipe = JavaPipeline()
P = {n: (s, pipe.parse(s), K.lines_of(c / "answers.txt", spans[f"{n}/A.java"])) for n, s in B.items() if spans.get(f"{n}/A.java")}
def check(build):
    bad = {}; kinds = collections.Counter(); uses = collections.Counter()
    for n, (s, t, rows) in P.items():
        try: p, cnt = K.compare(s, t, build(s, path="A.java", tree=t), rows)
        except Exception as e: p, cnt = ["EXC " + repr(e)], {}
        uses.update({k.split("\t")[2]: v for k, v in cnt.items() if k.startswith("use\t")})
        if p: bad[n] = p
        for x in p: kinds["open but known" if "is known" in x else "other"] += 1
    return bad, kinds, uses
if __name__ == "__main__":
    bad, kinds, uses = check(JB.build_java_graph)
    print("accepted", len(P), "of", len(B), "programs with differences", len(bad), dict(kinds), dict(uses))
    for n, p in list(bad.items())[:6]: print(n, p[:3])
    if "-m" in sys.argv:
        src = open(T + "/src/orionparser/graph/java_builder.py").read()
        for name, a, b in json.load(open(sys.argv[sys.argv.index("-m") + 1])):
            assert src.count(a) == 1, (name, src.count(a))
            m = types.ModuleType("orionparser.graph.jbm"); m.__package__ = "orionparser.graph"; exec(compile(src.replace(a, b), name, "exec"), m.__dict__)
            q, k, u = check(m.build_java_graph)
            print(("DETECTED " if len(q) > len(bad) or k != kinds else "MISSED   ") + name, len(q), dict(k), next(((n, [x for x in p if p != bad.get(n)][:1]) for n, p in q.items() if p != bad.get(n)), None))
