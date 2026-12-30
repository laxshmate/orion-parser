import subprocess,re
p="/home/user/wt/tsd8/src/orionparser/languages/typescript/pipeline.py"
while True:
    out=[l.split() for l in subprocess.run(["python3","unused.py"],capture_output=True,text=True).stdout.splitlines() if l.startswith("pipeline.py")]
    if not out: break
    L=open(p).read().split("\n")
    for x in sorted(out,key=lambda x:-int(x[2]) if len(x)>3 else 0):
        if len(x)<4: print("const",x); L=[l for l in L if not l.startswith(x[1]+" = ")]; continue
        a,b=int(x[2]),int(x[3])
        while L[a-2].strip().startswith("@"): a-=1
        print(x[1]); del L[a-1:b]
        while not L[a-2].strip() and not L[a-1].strip(): del L[a-1]
    open(p,"w").write("\n".join(L)); compile("\n".join(L),p,"exec")
