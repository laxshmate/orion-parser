"""see.py BUNDLE:PROGRAM:OFFSET ... : text around a place, reason and what blocks it"""
import sys; from ck import *
D=["out/","../new/out/","../out/","/home/user/ja1f-work/ck/new/out/","/home/user/ckja1c/new/out/","/home/user/ckja1c/out/"]
import os
for a in sys.argv[1:]:
    b,n,o=a.split(":"); o=int(o); p=next(d+b+".b" for d in D if os.path.exists(d+b+".b") and os.path.getsize(d+b+".b")>100); s=read_bundle(p)[n].split("\2")[0]
    g=build_java_graph(s,path="A.java",tree=JavaPipeline().parse(s)); W=int(os.environ.get("WI","350"))
    print("==",a); print(s[max(0,o-W):o]+"⟦⟧"+s[o:o+W//2])
    for u,d in g.nodes(data=True):
        if d["kind"]=="Use" and d["range"][1]==o: print("   USE",d.get("space"),d.get("blocked_by"),d.get("lexical"),[(g.nodes[v].get("reason") or v) for _,v,e in g.out_edges(u,data=True) if e["layer"]=="ref"])
