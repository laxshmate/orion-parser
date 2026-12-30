"""reg6.py ORACLE NEW.dump OLD.dump BUNDLE TREE OUT: every place where an old tree is right and the new one not (names and captured etc.); appended to OUT"""
import sys,json,collections,ast,re
rd=lambda f: dict(json.loads(l) for l in open(f))
N,O=rd(sys.argv[2]),rd(sys.argv[3]); C=collections.Counter(); out=[]
A=collections.defaultdict(lambda: collections.defaultdict(set)); acc=set(); cur=None; ok=False; cap=collections.defaultdict(set); V={}; nw=collections.Counter()
for line in open(sys.argv[1],encoding="utf-8",newline="\n"):
    r=line.rstrip("\n").split("\t")
    if r[0]=="#": cur=r[1].rsplit("@",1)[0]; ok=False
    elif r[0]=="OK": ok=True; acc.add(cur); nw[cur]+=1; caps=cap[cur]; mine=set(); 
    elif r[0]=="N" and ok and cur in N and r[5]!="~<any?>": A[cur][r[1]].add(r[5])
    elif r[0]=="C" and ok: V.setdefault((cur,r[1].split(":")[0][1:]),set()).add(nw[cur])
right=lambda x,ans: x[0]=="=" and all(a[0]=="=" and a.split(":")[0] in x.rstrip("^").split("|") for a in ans)
s=lambda z,ans: "right" if right(z,ans) else "wrong" if z[0]=="=" else "open"
for n in N:
    if n not in acc: continue
    a,b=N[n],O.get(n,{})
    if "exc" in a: C["exception new"]+=1; continue
    if "exc" in b: C["exception old"]+=1; continue
    for k in a:
        x,y=a[k],b.get(k,"?")
        if x==y: 
            if k[0]!="v" and A[n].get(k) and s(x,A[n][k])=="wrong": C["WRONG both"]+=1
            continue
        if k[0]=="v":
            if k not in b: C["var new"]+=1; continue
            p,q=ast.literal_eval(x),ast.literal_eval(y); num=re.match(r"v(\d+)",k)[1]; w=len(V.get((n,num),())); t=None if 0<w<nw[n] else w>0
            f=lambda z: "undecided" if z[1] else "right" if t is not None and bool(z[0])==t else "wrong"
            kind="captured %s -> %s"%(f(q),f(p)) if p[:2]!=q[:2] else "same captured"
            C[kind]+=1
            if p[2:]!=q[2:]: C["other attributes differ %s -> %s"%(q[2:],p[2:])]+=1
            if f(q)=="right" and f(p)!="right": out.append(dict(t=sys.argv[5],n=n,k=k,old=y,new=x,ans=["captured" if t else "not"],w=nw[n]))
            continue
        ans=A[n].get(k)
        if not ans: C["differs, no answer"]+=1; continue
        kind=f"{s(y,ans)} -> {s(x,ans)}"+(" (closure only)" if x.rstrip("^")==y.rstrip("^") else ""); C[kind]+=1
        if s(y,ans)=="right" and s(x,ans)!="right": out.append(dict(t=sys.argv[5],n=n,k=k,old=y,new=x,ans=sorted(ans),w=nw[n]))
print("accepted programs",len(acc),dict(sorted(C.items()))); print("REGRESSIONS",len(out),collections.Counter((s(o["new"],o["ans"]) if o["k"][0]!="v" else "captured",o["new"][:14] if o["k"][0]!="v" else "") for o in out))
with open(sys.argv[6],"a") as f:
    for o in out: f.write(json.dumps(o,ensure_ascii=False)+"\n")
