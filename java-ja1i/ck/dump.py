"""dump.py BUNDLE OUT [-j N]: per program what every use is bound to (CKTREE): {end: place or ?reason}, var: captured, effectively final, constant."""
import sys, json, ck
from ck import build_java_graph, JavaPipeline, VK
from concurrent.futures import ProcessPoolExecutor
pipe=None
def job(a):
    global pipe
    n,s=a; pipe=pipe or JavaPipeline()
    try: g=build_java_graph(s,path="A.java",tree=pipe.parse(s))
    except Exception as x: return n,{"exc":repr(x)[:80]}
    nd=g.nodes; ref={u:(v,d) for u,v,d in g.edges(data=True) if d["layer"]=="ref" and d["access"]!="bind"}; o={}
    def pl(t):
        d=nd[t]
        if d["kind"]=="Unresolved": return "?"+d["reason"]
        if d["kind"]=="Type": return "=P%d"%d["range"][0] if d["category"]=="type-param" else "=T%d"%d["range"][1]
        return "=V%d|=V%d"%(d["range"][0],d["name_range"][0])
    for u,d in nd(data=True):
        if d["kind"]=="Use": o[str(d["range"][1])]=(pl(ref[u][0])+("^" if ref[u][1].get("closure") else "") if u in ref else "pkg")
        elif d["kind"]=="Var" and "name_range" in d: o["v%d%s"%(d["name_range"][0],d["decl_kind"])]=str([d.get(k) for k in ("captured","captured_undecided","effectively_final","effectively_final_undecided","constant","constant_undecided")])
    return n,o
if __name__=="__main__":
    B=[]
    for part in open(sys.argv[1],encoding="utf-8",newline="").read().split("\x01"):
        if part: n,_,s=part.partition("\n"); B.append((n,s.split("\x02")[0]))
    j=int(sys.argv[sys.argv.index("-j")+1]) if "-j" in sys.argv else 2
    with ProcessPoolExecutor(j) as p, open(sys.argv[2],"w") as out:
        for n,o in p.map(job,B,chunksize=10): out.write(json.dumps([n,o])+"\n")
