import re,os,json,sys; sys.argv=["x"]
import sigi; sigi.F=None
J="/home/user/ja1h-work/"; n=c=0
for l in sorted(set(open(J+"bundles.txt").read().splitlines()+open(J+"bundles2.txt").read().splitlines())):
    g,k,f=l.split(); a=None
    for p in open(f,encoding="utf-8",newline="").read().split("\1"):
        if p:
            s=p.split("\2")[0]
            if re.search(r"\bvar\b",s) and "switch" in s and "@" in s and re.search(r"class\s+\w+\s+(?:extends|implements)\s+[\w.]+<",s):
                x,_,t=p.partition("\n"); q=sigi.job((x,t.split("\2")[0]))[1]; n+=1
                if a is None: a=dict(json.loads(z) for z in open("/home/user/ja1i-work/sig/%s.%s"%(g,os.path.basename(f)[:-2])))
                if a[x]!=q: c+=1; print("changed",f,x)
print(n,c)
