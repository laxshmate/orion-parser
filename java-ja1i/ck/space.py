"""space.py BUNDLE ORACLE: space / access / what of every use against the kind javac gives (accepted worlds)"""
import sys,collections; from ck import *; from concurrent.futures import ProcessPoolExecutor
VAR={"FIELD","ENUM_CONSTANT","LOCAL_VARIABLE","PARAMETER","EXCEPTION_PARAMETER","RESOURCE_VARIABLE","BINDING_VARIABLE"}; TY={"CLASS","INTERFACE","ENUM","RECORD","ANNOTATION_TYPE","TYPE_PARAMETER"}
def job(a):
    n,s,ks=a; C=collections.Counter(); bad=[]
    try: g=build_java_graph(s,path="A.java",tree=JavaPipeline().parse(s))
    except Exception as x: return C,[(n,"EXC",repr(x)[:80])] 
    ref={u:g.nodes[v] for u,v,d in g.edges(data=True) if d["layer"]=="ref"}
    for u,d in g.nodes(data=True):
        if d["kind"]!="Use" or d["range"][1] not in ks: continue
        k=ks[d["range"][1]]; sp=d["space"]; t=ref.get(u); op=t is not None and t["kind"]=="Unresolved"
        c={"v" if x in VAR else "t" if x in TY else "p" if x=="PACKAGE" else "m" for x in k}; C["%s | %s | %s"%("/".join(sorted(c)),sp,"open" if op else "decided")]+=1
        if sp=="value" and c&{"t","p"} or sp=="type" and c&{"v"} or op and sp=="value" and t.get("what")!="symbol" or op and sp=="type" and t.get("what")!="type": bad.append((n,d["range"][1],d["name"],sp,d["access"],sorted(k),op))
    return C,bad
B={n:s.split("\2")[0] for n,s in read_bundle(sys.argv[1]).items()}; K=collections.defaultdict(lambda: collections.defaultdict(set)); ok=False
for l in open(sys.argv[2]):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n=r[1].rsplit("@",1)[0] if "@" in r[1] else r[1]; ok=False
    elif r[0]=="OK": ok=True
    elif r[0]=="N" and ok and r[5]!="~<any?>" and r[4]!="-": K[n][int(r[1])].add(r[4])
T=collections.Counter(); bad=[]
with ProcessPoolExecutor(3) as p:
    for C,b in p.map(job,[(n,B[n],dict(K[n])) for n in K],chunksize=20): T+=C; bad+=b
print(sys.argv[1],"BAD",len(bad),bad[:6]); print("   ",dict(T))
