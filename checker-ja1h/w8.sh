# w7.sh BUNDLE: small measurement: wrong by tree, places
. /home/user/ckja1h/new8/env.sh; cd /home/user/ckja1h/new8; f=$1; b=out/_w7$$
worp run $f $b.o >/dev/null 2>&1
for t in ckja1h ckja1g ckja1f ckja1e ckja1d; do CKTREE=/home/user/wt/$t python ../new/dump.py $f $b.$t -j 1; done
python - $f $b <<'P'
import sys,json,collections,re
f,b=sys.argv[1:]; T=["ckja1h","ckja1g","ckja1f","ckja1e","ckja1d"]; D={t:dict(json.loads(l) for l in open(b+"."+t)) for t in T}
S={p.partition("\n")[0]:p.partition("\n")[2].split("\2")[0] for p in open(f).read().split("\1") if p}
A=collections.OrderedDict(); ok=False; acc=collections.Counter()
for l in open(b+".o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); ok=False
    elif r[0]=="OK": ok=True; acc[n]+=1
    elif r[0]=="N" and ok and r[5]!="~<any?>": A.setdefault((n,r[1]),collections.OrderedDict()).setdefault(r[5].split(":")[0],[]).append(w)
C=collections.Counter()
for (n,k),a in A.items():
    o=[]
    for t in T:
        x=D[t][n].get(k,"-"); x=x if isinstance(x,str) else "exc"
        o.append("open" if x[0]=="?" else "ok" if all(p in x.rstrip("^").split("|") for p in a) else "WRONG" if x[0]=="=" else x)
    C[tuple(o)]+=1
    inf=any(p[0]=="=" for p in a)
    if o[0]=="WRONG" or inf and len(set(o))>1 or "-a" in sys.argv and inf: print(n,k,repr(S[n][max(0,int(k)-14):int(k)]),{p:"".join(w) for p,w in a.items()},dict(zip(T,o)))
print("programs",len(S),"accepted in some world",len(acc)); print(C)
P
rm -f $b.*
