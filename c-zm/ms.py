"""ms.py OUTDIR GLOB [reg|fr|fa|all] [N] [K] : clusters of mm.py's disagreements"""
import json,sys,re,collections
from zl import *
D=Path(sys.argv[1]); kind=sys.argv[3] if len(sys.argv)>3 else "reg"; N=int(sys.argv[4]) if len(sys.argv)>4 else 40; K=int(sys.argv[5]) if len(sys.argv)>5 else 1
G=collections.defaultdict(list); P=lambda s:re.split(r"void vf\(void\); |void vv\(void\); ",s)[-1]
for f in sorted(D.glob(sys.argv[2]+".jsonl")):
    for l in open(f):
        r=json.loads(l); g=[k for k in("6229","eb8f","efce","94d9") if r["g"][k]]
        if kind=="reg" and not g or kind=="fr" and r["c"]!="OK" or kind=="fa" and r["o"]!="OK": continue
        G[re.sub(r"'[^']*'","''",msg(r["c"]))[:50],re.sub(r"'[^']*'","''",msg(r["o"]))[:50],",".join(x[:2]+x[-2:] for x in g)].append(r)
print(sum(map(len,G.values())),"in",len(G))
for q,v in sorted(G.items(),key=lambda x:-len(x[1]))[:N]:
    print(len(v),q)
    for r in sorted(v,key=lambda r:len(P(r["s"])))[:K]: print("    ",r["m"][:3],P(r["s"])[:230],"|",r["c"].split(" ")[0],r["o"].split(" ")[0])
