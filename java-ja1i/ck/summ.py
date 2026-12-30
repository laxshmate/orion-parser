import re,glob,ast,collections,sys
T=collections.Counter()
for f in sorted(glob.glob("log/g[12]*_*.txt")):
    s=open(f).read(); m=re.search(r"^programs (\d+) problems (\{.*?\}) in",s,re.M)
    if not m: continue
    pr=ast.literal_eval(m[2]); bad={k:v for k,v in pr.items() if not re.search("OVER|DECIDEDBUT|VALIDATE",k)}
    ac=re.search(r"^accepted programs (\d+)",s,re.M)[1]; ok=(re.search(r"world OK (\d+)",s) or [0,0])[1]; nm=sum(int(x) for x in re.findall(r"^\s+ok\|\S+ (\d+)",s,re.M))
    r=[]
    for b in s.split("-- against ")[1:]:
        t=b[:6]; d=ast.literal_eval(re.search(r"accepted programs \d+ (\{.*\})",b)[1]); q=re.search(r"REGRESSIONS (\d+) Counter\((.*)\)",b)
        r.append("%s:%s%s"%(t[-1],q[1]," RW%d"%sum(v for k,v in d.items() if k.startswith("right -> wrong")) if any(k.startswith("right -> wrong") for k in d) else "")); T["reg "+t]+=int(q[1])
        x={k:v for k,v in d.items() if "other attributes" in k or "WRONG" in k or "exception" in k or "-> wrong" in k}
        if x: r.append(str(x)[:300])
    T["programs"]+=int(m[1]); T["accepted"]+=int(ac); T["worlds"]+=int(ok); T["names"]+=nm
    print(f[4:-4],m[1],"acc",ac,"worlds",ok,"names",nm,bad,*r)
print(dict(T))
