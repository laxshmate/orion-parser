"""sh.py BUNDLE ORACLE [names]: javac's answer for every use of the names, with Orion's binding"""
import sys,re; from ck import *
from orionparser.graph.java_builder import build_java_graph as bg
B=read_bundle(sys.argv[1]); O=read_oracle(sys.argv[2]); W=set((sys.argv[3] if len(sys.argv)>3 else "k").split()); P=JavaPipeline()
for n,s in B.items():
    o=O.get(n) or [["none"]]; s=s.split("\x02")[0]; print(n,o[0][:3] if o[0][0]!="OK" else "OK")
    if o[0][0]!="OK" and "-r" not in sys.argv: continue
    try: g=bg(s,path="A.java",tree=P.parse(s))
    except Exception as x: print("   EXC",x); continue
    ref={u:v for u,v,d in g.edges(data=True) if d["layer"]=="ref" and d["access"]!="bind"}; M={}
    for u,d in g.nodes(data=True):
        if d["kind"]=="Use" and u in ref: t=g.nodes[ref[u]]; M[d["range"][1]]="?"+t["reason"] if t["kind"]=="Unresolved" else f"{t['kind']}@{t.get('name_range',t['range'])[0]}"
    seen=set()
    for x in o[1:]:
        if x[0]=="N" and x[2] in W and (x[1],x[5]) not in seen:
            seen.add((x[1],x[5])); e=int(x[1]); m=re.match(r"=([VTP])(\d+)",x[5]); q=int(m[2]) if m else 0
            d=(s[q:q+8] if m[1]!="T" else "..."+s[max(0,q-14):q]) if m else ""
            mk=M.get(e,"-"); ok="" if m and mk.endswith("@"+m[2]) or not m and mk[0]=="?" else "" if m and m[1]=="T" and mk[:4]=="Type" else "   <<<"
            print("   ",repr(s[max(0,e-22):e+4]),"javac",x[4],x[5].split(":")[0],repr(d),"| orion",mk,ok)
