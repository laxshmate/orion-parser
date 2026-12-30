"""corrupt.py N SEED BUNDLES...: random token edits; the builder must not crash, hang or make an unsound graph."""
import sys, random, re, time, signal, collections, ck
from concurrent.futures import ProcessPoolExecutor
from orionparser.graph.java_builder import build_java_graph
from orionparser.graph import java_model as J
from orionparser.languages.java.pipeline import JavaPipeline
T = re.compile(r"\"[^\"]*\"|'[^']*'|\w+|&&|\|\||->|::|\S")
BAG = "{ } ( ) [ ] ; , . < > = ! && || -> :: : ? @ int var final static class record enum interface if else while do for switch case default when yield break continue return try catch finally throw this super new instanceof x y A0 N 1 \"s\" 'c' null true extends implements permits sealed <T> @A \U0001F600 \\u0041 /* */".split()
class TO(Exception): pass
def al(*a): raise TO()
KW = set("int var final static class record enum interface if else while do for switch case default when yield break continue return try catch finally throw this super new instanceof null true false boolean private public void extends implements package import assert synchronized".split())
def edit(r, s):
    if r.random() < .7:
        for _ in range(r.randint(2, 12)):
            m = [x for x in T.finditer(s) if re.match(r"[A-Za-z_]", x[0]) and x[0] not in KW]
            if len(m) < 2: break
            a, b = r.choice(m).span(); s = s[:a] + r.choice(m)[0] + s[b:]
        return s
    for _ in range(r.randint(1, 3)):
        m = list(T.finditer(s)); i = r.randrange(len(m)); a, b = m[i].span(); k = r.random()
        if k < .3: s = s[:a] + s[b:]
        elif k < .55: s = s[:a] + r.choice(BAG) + s[b:]
        elif k < .75: s = s[:a] + r.choice(BAG) + " " + s[a:]
        elif k < .9: c, d = r.choice(m).span(); s = s[:a] + s[c:d] + s[b:]
        elif k < .95: s = s[:b]
        else: c = r.choice(m).start(); lo, hi = sorted((a, c)); s = s[:hi] + " " + s[lo:hi] + s[hi:]
    return s
pipe = None
def job(it):
    global pipe; pipe = pipe or JavaPipeline(); n, s = it
    signal.signal(signal.SIGALRM, al); signal.alarm(60)
    try:
        try: t = pipe.parse(s)
        except ValueError as e: return n, "syntax error" if re.search(r"line \d+, column \d+", str(e)) else "NO POSITION " + str(e)[:80], s
        g = build_java_graph(s, path="A.java", tree=t)
        p = J.validate_java_graph(g)
        return n, "validate: " + re.sub(r"\d+", "N", re.sub(r"^\S+: ", "", re.sub(r"'\w+'", "V", p[0])))[:60] if p else "ok", s
    except TO: return n, "TIMEOUT", s
    except Exception as e: return n, f"{type(e).__name__}: " + re.sub(r"\d+", "N", re.sub(r"label \w+", "label L", str(e)))[:80], s
    finally: signal.alarm(0)
if __name__ == "__main__":
    n, seed = int(sys.argv[1]), int(sys.argv[2]); r = random.Random(seed); src = []
    for f in sys.argv[3:]: src += [v for v in (x.split("\x02")[0].strip() for x in ck.read_bundle(f).values()) if 20 < len(v) < 6000]
    items = [(str(i), edit(r, r.choice(src))) for i in range(n)]
    C = collections.Counter(); ex = {}
    with open(f"out/corrupt{seed}.b", "w") as f:
        for i, s in items: f.write(f"\x01{i}\n{s}")
    with ProcessPoolExecutor(1) as p:
        for i, v, s in p.map(job, items, chunksize=20): C[v] += 1; ex.setdefault(v, []).append(i)
    for k, v in C.most_common(): print(v, k, ex[k][:5])
