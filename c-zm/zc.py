"""zc.py OUT [N] [K]: clusters of zq.py output"""
import re,collections,sys
t=("\n"+open(sys.argv[1]).read()).split("\nX  "); G=collections.defaultdict(list); N=int(sys.argv[2]) if len(sys.argv)>2 else 60; K=int(sys.argv[3]) if len(sys.argv)>3 else 2
for b in t[1:]:
    ls=b.split("\n"); h=ls[0]; c=re.sub(r"^\S+: ","",ls[1].split(" C ",1)[1].lstrip()); o=re.sub(r"^\S+: ","",ls[2].split(" O ",1)[1].lstrip()); reg=" ".join(re.findall(r"REG\w+",h))
    k=(re.sub(r"'[^']*'","''",c)[:50],re.sub(r"'[^']*'","''",o)[:50],reg); G[k].append((h.split("vf(void); ")[-1],ls[1].split()[1],ls[2].split()[1],h[:8]))
print(sum(map(len,G.values())),"in",len(G))
for k,v in sorted(G.items(),key=lambda x:(-("REG" in x[0][2]),-len(x[1])))[:N]:
    print(len(v),k); 
    for x in sorted(v,key=lambda x:len(x[0]))[:K]: print("     ",x[0].split("REG")[-1],x[1],x[2])
