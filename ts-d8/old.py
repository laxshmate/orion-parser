"""old.py FILE.bad.jsonl... : run the six older versions on every input that does not agree; prints those that some older version had right (regressions), and counts"""
import sys,json,collections
from one import *
C=collections.Counter()
import hashlib,os
CF=W+"/old/cache.jsonl"; K={}
if os.path.exists(CF):
    for l in open(CF): a=json.loads(l); K[a[0]]=a[1]
cw=open(CF,"a"); key=lambda n,s: hashlib.sha1((n+"\0"+s).encode("utf-8","surrogatepass")).hexdigest()
def goods(n,s):
    k=key(n,s)
    if k not in K: ref,r=judge(n,s,OLD); K[k]=[v for v in OLD if r[v]["v"]=="agree"]; cw.write(json.dumps([k,K[k]])+"\n"); cw.flush()
    return K[k]
for f in sys.argv[1:]:
    out=[]
    for l in open(f):
        a=json.loads(l)
        if a["k"]=="noref": C["ts-crash"]+=1; continue
        good=goods(a["name"],a["source"])
        was={"false-accept":"newaccept","false-reject":"newreject"}.get(a["r"].get("kind"),a["k"])
        C[a["k"]+(" REGRESSION" if good else "")]+=1
        if good: print("REG",a["k"],a["name"],repr(a["source"][:300]),"TS",a["ts"],"T",a["r"].get("got"),a["r"].get("tree","")[:150],"ok in",good,flush=True)
print(dict(C))
