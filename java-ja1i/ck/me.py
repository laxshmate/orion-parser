"""me.py [-q] [-s SHOW] [-c] BUNDLE...: javac's answers (cached) against the tree under work and five old ones (cached).
-c: also ckw/ck (every attribute).  Writes out/NAME.me.json: wrong, regressions, names with one answer that are open."""
import sys,os,json,gzip,subprocess,collections,ast,re,hashlib
G="/home/user/ja1i-work/"; OLD=["ckja1h","ckja1g","ckja1f","ckja1e","ckja1d"]
A=sys.argv[1:]; Q="-q" in A; CK="-c" in A; SH=int(A[A.index("-s")+1]) if "-s" in A else 6; J=os.environ.get("J","2")
fs=[a for i,a in enumerate(A) if a[0]!="-" and (not i or A[i-1]!="-s")]
def sh(c,**e): return subprocess.run(["bash","-c",". %senv.sh; %s"%(G,c)],env={**os.environ,**e},capture_output=True,text=True,errors="replace")
def key(f):
    h=hashlib.md5(open(f,"rb").read()).hexdigest()[:8]; return G+"cache/"+os.path.basename(f)[:-2]+"."+h
def oracle(f):
    o=key(f)+".o.gz"
    if not os.path.exists(o):
        w="\2" in open(f,encoding="utf-8",newline="").read(200000)
        r=sh("%s %s; gzip -1 %s"%(("worp run %s"%f if w else "ora %s"%f),o[:-3],o[:-3]))
        if not os.path.exists(o): print(r.stderr[-800:]); raise SystemExit("oracle")
    return o
def dump(f,t):
    o=key(f)+"."+t+".gz"
    if t=="new": o=G+"tmp/new%d.gz"%os.getpid()
    if t=="new" or not os.path.exists(o):
        r=sh("CKTREE=/home/user/wt/%s nice -n 10 python %sck/dump.py %s %s -j %s; gzip -1 -f %s"%("ja1i" if t=="new" else t,G,f,o[:-3],J,o[:-3]))
        if r.returncode: print(r.stderr[-800:]); raise SystemExit("dump")
    d=dict(json.loads(l) for l in gzip.open(o,"rt"))
    if t=="new": os.remove(o)
    return {k.split("#")[0]:v for k,v in d.items()} if "-m" in A else d
def st(x,a):
    if x[0]=="?": return "open"
    if all(p[0]=="=" and p in x.rstrip("^").split("|") for p in a): return "ok"
    return "WRONG" if x[0]=="=" else x
def measure(f):
    o=oracle(f); D={"new":dump(f,"new")}; D.update((t,dump(f,t)) for t in OLD)
    N=D["new"]; ans=collections.defaultdict(lambda:collections.defaultdict(set)); acc=collections.Counter(); caps=collections.Counter(); tot=collections.Counter(); ok=0; W=0
    for l in gzip.open(o,"rt",encoding="utf-8",newline="\n"):
        r=l.rstrip("\n").split("\t")
        if r[0]=="#": q=r[1].rsplit("@",1); n,w=q if len(q)==2 else (q[0],"s"); n=n.split("#")[0] if "-m" in A else n; ok=0; W+=1
        elif r[0]=="OK": ok=1; acc[n]+=1
        elif r[0]=="N" and ok and r[5]!="~<any?>": ans[n,r[1]][r[5].split(":")[0]].add(w)
        elif r[0]=="C" and ok: caps[n,r[1].split(":")[0][1:]]+=1
    C=collections.Counter(programs=len(N),worlds=W,accepted=len(acc),acc_worlds=sum(acc.values())); I=[]
    S=None
    for (n,k),a in ans.items():
        x=N[n]
        if "exc" in x: continue
        x=x.get(k,"-"); C["names"]+=1; s=st(x,a)
        if s=="WRONG": C["WRONG"]+=1; I.append(["WRONG",n,k,x,sorted(a),""]); 
        if s in("ok",): continue
        infile=any(p[0]=="=" for p in a)
        old={t:st(D[t][n].get(k,"-") if "exc" not in D[t][n] else "exc",a) for t in OLD}
        good=[t[-1] for t in OLD if old[t]=="ok"]
        if s=="open" and infile:
            C["open one answer" if len(a)==1 else "open two answers"]+=1
            if good: g="".join(good); C["REG "+g]+=1; I.append(["REG "+g,n,k,x,sorted(a),""])
            elif len(a)==1 and ("メソッドの選択" in x or "継承" in x): C["open one, no old"]+=1; I.append(["ONE",n,k,x,sorted(a),""])
        elif good and s!="WRONG": C["REG? "+s]+=1
    for n in acc:
        x=N[n]
        if "exc" in x: C["EXC"]+=1; I.append(["EXC",n,"0",x["exc"],[],""]); continue
        for k,v in x.items():
            if k[0]!="v": continue
            p=ast.literal_eval(v); q={t:ast.literal_eval(D[t][n].get(k,"None")) for t in OLD if "exc" not in D[t][n]}
            c=caps[n,re.match(r"v(\d+)",k)[1]]; t=None if 0<c<acc[n] else c>0
            if not p[1] and t is not None and bool(p[0])!=t and not (t is False and p[0] is None): C["CAPWRONG"]+=1; I.append(["CAPWRONG",n,k,v,[str(t)],""])
            if not p[1] and t is None: C["CAPWRONG2"]+=1; I.append(["CAPWRONG2",n,k,v,[],""])
            if p[1] and t is not None:
                good="".join(o[-1] for o in OLD if o in q and q[o] and not q[o][1] and bool(q[o][0])==t)
                if good: C["CAPREG "+good]+=1; I.append(["CAPREG "+good,n,k,v,[str(t)],""])
            for o in OLD:
                if o in q and q[o] and q[o][2:]!=p[2:]: C["attr diff "+o[-1]]+=1; o=="ckja1h" and I.append(["ATTR",n,k,v,[str(q[o])],""])
    src={(p.partition("\n")[0].split("#")[0] if "-m" in A else p.partition("\n")[0]):p.partition("\n")[2].split("\2")[0] for p in open(f,encoding="utf-8",newline="").read().split("\1") if p}
    for i in I:
        m=re.match(r"v?(\d+)",i[2]); e=int(m[1]); s=src[i[1]]; i[5]=s[max(0,e-30):e+20].replace("\n"," ")
    nm=os.path.basename(f)[:-2]; json.dump(I,open(G+"out/"+nm+".me.json","w"),indent=0)
    print("==",nm,dict(C),flush=True)
    seen=collections.Counter()
    if not Q:
        for i in I:
            seen[i[0]]+=1
            if seen[i[0]]<=SH and i[0] not in("ATTR",): print("  ",*i)
    if CK:
        o=oracle(f)
        with gzip.open(o,"rt",encoding="utf-8") as z: first=z.readline()
        print(sh("gzip -dc %s > tmp/ck%d.o; python ck/%s.py %s tmp/ck%d.o -n %d -j %s | grep -v '^   '; rm -f tmp/ck%d.*"%(o,os.getpid(),"ckw" if any("@" in l for l in [first]) else "ck",f,os.getpid(),SH,J,os.getpid())).stdout)
    return C
if __name__=="__main__":
    T=collections.Counter()
    os.chdir(G)
    for f in fs: T.update(measure(os.path.abspath(f) if f[0]=="/" else G+f))
    if len(fs)>1: print("TOTAL",dict(T))
