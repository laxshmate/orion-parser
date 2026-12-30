"""ckw.py BUNDLE ORACLE [-j N] [-n SHOW]: one graph of A.java against javac's answers in every world of the other files.
WRONG &c.: from ck.compare, worlds that javac accepts.  A name left open whose answer is in the file:
strong = accepted worlds give different answers; weak = only a world with (type) errors gives another; OVER = no world does."""
import sys, collections, json, signal, re, os
import ck
from ck import J, build_java_graph, JavaPipeline
class OTHER:
    @staticmethod
    def match(pl):
        x = pl[1:] if pl[0] == "~" else ""
        if x.startswith("p."): x = x[2:]
        return "." in x and not x.startswith("java.") and "<" not in x
def read(path):
    out = {}
    for part in open(path, encoding="utf-8").read().split("\x01"):
        if part: n, _, s = part.partition("\n"); out[n] = s.split("\x02")[0]
    return out
def typeann(tree):
    "ranges of the type annotations inside of bodies and initializers (not those in the declarations of classes and members)"
    out = []; st = [(tree, False, False)]
    while st:
        n, body, ann = st.pop()
        if n.__class__ is list: st += [(x, body, ann) for x in n]; continue
        if n.__class__ is not dict: continue
        k = n.get("type", "")
        if k.__class__ is str and k.endswith("Annotation"):
            if body and ann and "range" in n: out.append(n["range"])
        for key, v in n.items():
            if key in ("loc", "ranges", "range", "nameRange"): continue
            b = body
            if key in ("members",): b = False
            elif key in ("initializer", "body", "arguments", "expression") or k == "Block": b = True
            if k in ("ClassDeclaration", "InterfaceDeclaration", "EnumDeclaration", "RecordDeclaration") and key != "constants": b = False
            if k == "EnumConstant": b = key == "arguments"
            st.append((v, b, ann if k.endswith("Annotation") else key not in ("modifiers",)))
    return out
pipe = None
def job(a):
    global pipe
    name, src, worlds = a; pipe = pipe or JavaPipeline(); C = collections.Counter(); P = []
    signal.alarm(120)
    try: g = build_java_graph(src, path="A.java", tree=pipe.parse(src))
    except Exception as x: return name, [("EXC", repr(x)[:300])], C
    P += [("VALIDATE", p) for p in J.validate_java_graph(g)[:3]]
    ans = {}; und = collections.defaultdict(set)
    for w, rows in worlds:
        C["world " + rows[0][0]] += 1
        ok = rows[0][0] == "OK"
        if rows[0][0] in ("PARSE", "CRASH"): P.append(("ORACLE", f"{w} {rows[0]}")) if rows[0][0] == "PARSE" else None; continue
        for r in rows[1:]:
            if r[0] == "N": ans.setdefault(int(r[1]), []).append((w, ok, r[4], r[5], r[2], r[3], (r + [""] * 3)[9]))
        if ok:
            p, c = ck.compare(src, rows[1:], g); C.update({k: v for k, v in c.items() if k in ("javac names", "WRONG", "super undecided", "decl", "this/super", "constants", "captured undecided True", "captured undecided False") or k[:3] == "ok|" or k[:4] == "BOTH" or k[:5] == "javac"})
            P += [(k, f"[{w}] {m}") for k, m in p if k not in ("OPENLOCAL", "openfile", "SUPERUNDEC")]
            for k, m in p:
                if k == "SUPERUNDEC": und[m.split()[0]].add(m)
                if k in ("OPENLOCAL", "openfile"): C["own between-rule: " + k] += 1
    for k, v in und.items(): (C.update({"super undecided, worlds differ": 1}) if len(v) > 1 else P.append(("SUPERONE", str(v))))
    ref = {u: v for u, v, d in g.edges(data=True) if d["layer"] == "ref" and d["access"] != "bind"}
    for n, d in g.nodes(data=True):
        if d["kind"] != "Use" or n not in ref: continue
        t = g.nodes[ref[n]]
        a = ans.get(d["range"][1])
        if t["kind"] != "Unresolved":
            C["decided"] += 1
            for w, ok, k, pl, nm, sh, _ in a or ():
                if not ok and k in ("FIELD", "CLASS", "INTERFACE", "TYPE_PARAMETER") and pl[0] == "~" and OTHER.match(pl): P.append(("DECIDEDBUT", f"{d['range'][1]} [{w}] {nm} {k} {pl} graph {ref[n]}")); break
            continue
        if not a: continue
        good = {(k, pl) for w, ok, k, pl, *_ in a if ok}
        if not any(pl[0] == "=" for k, pl in good): C["open, never in the file"] += 1; continue
        if any(k in ("METHOD", "CONSTRUCTOR") for k, _ in good): continue
        why = t["reason"]; x = a[0]
        if len(good) > 1: C[f"open strong | {why}"] += 1
        elif any(not ok and OTHER.match(pl) for w, ok, k, pl, *_ in a): C[f"open weak | {why}"] += 1
        else: P.append(("OVER " + x[5] + " " + why, f"{d['range'][1]} {x[4]} {sorted(good)} by={d.get('blocked_by')} ok={sum(z[1] for z in a)}/{len(a)}"))
        if "lexical" in d:
            q = g.nodes[d["lexical"]]
            base = [z for z in a if z[0] == "w0" and z[1]]
            if base and base[0][3][0] == "=":
                pls = {"P%d" % q["range"][0], "T%d" % q["range"][1]} if q["kind"] == "Type" else {"V%d:%s" % (p, ck.VK[q["decl_kind"]]) for p in (q["range"][0], q["name_range"][0])}
                if base[0][3][1:] in pls: C["lexical = w0"] += 1
                else: C["lexical != w0"] += 1; P.append(("LEXICAL", f"{d['range'][1]} {x[4]} w0 {base[0][3]} lexical {d['lexical']}"))
    signal.alarm(0)
    ta = typeann(pipe.parse(src))
    def tag(p):
        m = re.match(r"(?:\[\w+\] )?(\d+) ", p[1])
        return ("TA-" + p[0], p[1]) if m and p[0][:4] in ("WRON", "OVER", "CLOS", "RECV", "LEXI") and any(x[0] <= int(m[1]) <= x[1] for x in ta) else p
    P = [tag(p) for p in P]
    if any(p[0][:3] == "TA-" for p in P): P = [("TA-CAPTURED", p[1]) if p[0] == "CAPTURED" else p for p in P]
    return name, P, C
def items(b, o):
    B = read(b); cur = None; W = []
    for line in open(o, encoding="utf-8", newline="\n"):
        r = line.rstrip("\n").split("\t")
        if r[0] == "#":
            n, w = r[1].rsplit("@", 1)
            if n != cur:
                if cur: yield cur, B[cur], W
                cur, W = n, []
            W.append((w, []))
        else: W[-1][1].append(r)
    if cur: yield cur, B[cur], W
ONLY = set(os.environ["ONLY"].split()) if os.environ.get("ONLY") else None
def main():
    from concurrent.futures import ProcessPoolExecutor
    a = sys.argv; j = int(a[a.index("-j") + 1]) if "-j" in a else 1; lim = int(a[a.index("-n") + 1]) if "-n" in a else 5
    T = collections.Counter(); K = collections.Counter(); F = collections.Counter(); allp = []; n = 0
    with ProcessPoolExecutor(j) as pool:
        for name, P, C in (pool.map(job, (x for x in items(a[1], a[2]) if not ONLY or x[0] in ONLY), chunksize=5) if j > 1 else map(job, (x for x in items(a[1], a[2]) if not ONLY or x[0] in ONLY))):
            n += 1; T.update(C)
            for p in P: K[p[0]] += 1; allp.append((name, *p))
            for k in {p[0] for p in P}:
                F[k] += 1
                if F[k] <= lim: print(name, *next(p for p in P if p[0] == k))
    json.dump(allp, open(a[2] + ".diff.json", "w"), indent=0)
    print("programs", n, "problems", dict(K), "in programs", dict(F))
    for k, v in sorted(T.items()): print("  ", k, v)
if __name__ == "__main__": main()
