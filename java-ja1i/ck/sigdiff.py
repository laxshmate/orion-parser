"""programs whose graph is not the one of 578a03a9 (sigg / sigg2) -> b/ch_w.b, b/ch_s.b"""
import json,os,collections
G="/home/user/ja1i-work/"; J="/home/user/ja1h-work/"; T=collections.Counter(); out={k:open(G+"b/ch_%s.b"%k,"w",encoding="utf-8",newline="") for k in "ws"}
R=sorted(set(open(J+"bundles.txt").read().splitlines()+open(J+"bundles2.txt").read().splitlines())); old=set(open(J+"bundles.txt").read().splitlines())
for l in R:
    g,k,f=l.split(); b=os.path.basename(f)[:-2]; q=G+"sig/%s.%s"%(g,b)
    if not os.path.exists(q): T["missing "+("old" if l in old else "new")]+=1; continue
    d=next(J+x+"/"+g+"."+b for x in("sigg","sigg2") if os.path.exists(J+x+"/"+g+"."+b)); a=dict(json.loads(x) for x in open(d)); n=dict(json.loads(x) for x in open(q))
    o="old" if l in old else "new"; T[o+" programs"]+=len(a); T[o+" hashed"]+=len(n)
    ch={x for x in n if a.get(x)!=n[x]}; T[o+" changed"]+=len(ch); T[o+" exc"]+=sum(x[:4]=="exc " and not x.startswith("exc ValueError line") for x in n.values()); T[o+" syntax"]+=sum(x.startswith("exc ValueError line") for x in n.values())
    if ch:
        for p in open(f,encoding="utf-8",newline="").read().split("\1"):
            if p and p.partition("\n")[0] in ch: x,_,s=p.partition("\n"); out[k].write("\1%s~%s\n%s"%(g+"."+b,x,s if s.endswith("\n") else s+("\n" if k=="s" else "")))
print(dict(T))
