"""fuzz.py GROUP SEED N : the version under test against TypeScript 5.9.3. res/G-S.sum.json (counts), res/G-S.bad.jsonl (every input that does not agree, crashes of TypeScript included). Resumable (.pos)."""
import sys,json,threading,collections,os,time
from core import *; from gens import gen
g,seed,N=sys.argv[1],sys.argv[2],int(sys.argv[3]); B=f"{W}/res/{g}-{seed}"
if os.path.exists(B+".sum.json") and json.load(open(B+".sum.json"))["n"]>=N: sys.exit()
st={"n":0,"c":{}}; keep=[]
if os.path.exists(B+".pos"):
    st=json.load(open(B+".pos")); keep=open(B+".bad.jsonl","rb").read()[:st["b"]]; open(B+".bad.jsonl","wb").write(keep)
else: open(B+".bad.jsonl","w").close()
C=collections.Counter(st["c"]); run=lib("T"); it=gen(g,seed)
import itertools
cases=itertools.islice(it,st["n"],N); o=Oracle(); q=collections.deque(); sem=threading.Semaphore(400)
def feed():
    for n,s in cases:
        sem.acquire(); q.append((n,s)); o.p.stdin.write(json.dumps({"name":n,"source":s})+"\n"); 
        if len(q)<50: o.p.stdin.flush()
    o.p.stdin.close()
threading.Thread(target=feed,daemon=True).start()
w=open(B+".bad.jsonl","ab"); i=st["n"]; seen=set()
def save(): w.flush(); json.dump({"n":i,"c":dict(C),"b":w.tell()},open(B+".pos","w"))
for l in o.p.stdout:
    n,s=q.popleft(); sem.release(); i+=1
    ref=fix(s,json.loads(l)); h=hash((n,s))
    if h in seen: C["dup"]+=1; continue
    seen.add(h); r=run(n,s,ref); k=r["v"]+("-"+r["kind"] if "kind" in r else ""); C[k]+=1
    if "crash" not in ref: C["ts-reject" if ref["diagnostics"] else "ts-accept"]+=1
    if r["v"]!="agree":
        d=ref.get("diagnostics"); w.write((json.dumps({"i":i,"name":n,"source":s,"k":k,"ts":(d[:2] if d else "accept") if "crash" not in ref else ref["crash"],"r":r})+"\n").encode())
    if r.get("t",0)>2: C["slow"]+=1; print("SLOW",r["t"],len(s),repr(s[:200]))
    if i%500==0: save()
save(); json.dump({"n":i,"c":dict(C)},open(B+".sum.json","w")); print(g,seed,i,dict(C),flush=True)
