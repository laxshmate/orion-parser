"""uniq.py BUNDLE: names in the file for which javac accepts only one answer over all worlds; the answers of the trees; only where the target is open or wrong and another tree right"""
import sys,json,subprocess,collections,os
f=sys.argv[1]; T=["ckja1h","ckja1g","ckja1f","ckja1e","ckja1d","ckja1c"]; b="out/_u%d"%os.getpid()
subprocess.run(["bash","-c",". ./env.sh; worp run %s %s.o >/dev/null 2>&1; for t in %s; do CKTREE=/home/user/wt/$t python ../new/dump.py %s %s.$t -j 2; done"%(f,b," ".join(T),f,b)])
D={t:dict(json.loads(l) for l in open(b+"."+t)) for t in T}; A=collections.defaultdict(lambda:collections.defaultdict(set)); ok=0; acc=set(); names={}
for l in open(b+".o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); ok=0
    elif r[0]=="OK": ok=1; acc.add(n)
    elif ok and r[0]=="N" and r[5]!="~<any?>": A[n,r[1]][r[5].split(":")[0]].add(w); names[n,r[1]]=r[2]
C=collections.Counter(); ex=collections.defaultdict(list); W=collections.Counter()
def st(x,a): return "open" if x[0]=="?" else "ok" if all(p in x.rstrip("^").split("|") for p in a) else "WRONG" if x[0]=="=" else x
for (n,k),a in A.items():
    if not any(p[0]=="=" for p in a): continue
    s=tuple(st(D[t][n].get(k,"-") if isinstance(D[t][n].get(k,"-"),str) else "exc",a) for t in T)
    if s[0]=="WRONG": W[s]+=1; ex[("W",)+s].append(n+"@"+k)
    if len(a)==1 and s[0]=="open" and "ok" in s[1:]: C[s]+=1; ex[s].append(n+"@"+k)
    elif len(a)>1 and s[0]=="open": W["open, two answers"]+=1
print("programs accepted",len(acc),"WRONG",dict(W)); print("order",T)
for s,c in C.most_common(): print(c,s,len({x.split("@")[0] for x in ex[s]}),"programs",ex[s][:int(sys.argv[2]) if len(sys.argv)>2 else 6])
for s in ex:
    if s[0]=="W": print(s,ex[s][:6])
json.dump({"|".join(k):v for k,v in ex.items()},open(f[:-2]+".uniq.json","w"))
for t in T+["o"]: os.remove(b+"."+t)
