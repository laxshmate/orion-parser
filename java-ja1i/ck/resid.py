"""resid.py FILE(bundle prog key ans rows of ckja1h g7_x) : which are still open with the tree under work; writes out/resid.me.json, b/resid.b"""
import sys,json,collections,os,ck,dump
R=[l.rstrip("\n").split("\t") for f in sys.argv[1:] for l in open(f)]; D=collections.OrderedDict()
for r in R:
    if r[0]=="NONE": D.setdefault((r[1],r[2]),[]).append((r[3],r[5] if len(r)>5 else "",r[6] if len(r)>6 else ""))
I=[]; o=[]; T=collections.Counter()
cache={}
for (b,n),l in D.items():
    p="/home/user/ja1i-work/b/%s.b"%b
    if not os.path.exists(p): print("no",b); continue
    if b not in cache: cache.clear(); cache[b]={x.partition("\n")[0]:x.partition("\n")[2] for x in open(p,newline="").read().split("\1") if x}
    s=cache[b][n]; g=dump.job((n,s.split("\2")[0]))[1]; keep=[]
    for k,old,ans in l:
        x=g.get(k,"-"); a=ans or old
        und=x[0]=="?" if k[0]!="v" else x.startswith("[None, True")
        T["open" if und else "decided",k[0]=="v"]+=1
        if und: keep.append(["CAPREG x" if k[0]=="v" else "REG x",b+"~"+n,k,x,[{"captured":"True","not":"False"}.get(eval(a)[0],eval(a)[0].split(":")[0])],""])
        elif k[0]!="v" and not any(q.split(":")[0] in x for q in eval(a)): print("WRONG?",b,n,k,x,a)
    if keep: I+=keep; o.append("\1%s~%s\n%s"%(b,n,s if s.endswith("\n") else s+"\n"))
json.dump(I,open("/home/user/ja1i-work/out/resid.me.json","w")); open("/home/user/ja1i-work/b/resid.b","w",newline="").write("".join(o)); print(dict(T))
