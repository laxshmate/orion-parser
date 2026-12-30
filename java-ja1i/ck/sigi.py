"""sig.py BUNDLE OUT [-j N]: per program a hash of the whole graph (every node with every attribute, every edge) (CKTREE)"""
import sys,json,hashlib,ck
from ck import build_java_graph,JavaPipeline
from concurrent.futures import ProcessPoolExecutor
pipe=None
import os,re
F=os.environ.get("FILTER")
X=re.compile(r"@|\bextends\s+(?:java\.lang\.)?Object\b|\bString\s*(?:\{|<|extends|implements)|<\s*String\s+extends|import\s+static|import[^;]*String|\\u")
def job(a):
    global pipe
    n,s=a; pipe=pipe or JavaPipeline()
    try: g=build_java_graph(s,path="A.java",tree=pipe.parse(s))
    except Exception as x: return n,"exc "+type(x).__name__+" "+str(x)[:60]
    return n,hashlib.md5(repr((sorted((u,sorted(d.items(),key=lambda x:x[0])) for u,d in g.nodes(data=True)),sorted((u,v,sorted(map(repr,d.items()))) for u,v,d in g.edges(data=True)))).encode("utf-8","surrogatepass")).hexdigest()
if __name__=="__main__":
    B=[]
    for part in open(sys.argv[1],encoding="utf-8",newline="").read().split("\x01"):
        if part: n,_,s=part.partition("\n"); T=s.split("\x02")[0]; (not F or X.search(T)) and B.append((n,T))
    j=int(sys.argv[sys.argv.index("-j")+1]) if "-j" in sys.argv else 2
    with ProcessPoolExecutor(j) as p, open(sys.argv[2]+".part","w") as out:
        for n,o in p.map(job,B,chunksize=10): out.write(json.dumps([n,o])+"\n")
    import os; os.rename(sys.argv[2]+".part",sys.argv[2])
