"""old.py FILE.bad.jsonl... : run the six older versions on every input that does not agree; prints those that some older version had right (regressions), and counts"""
import sys,json,collections
from one import *
C=collections.Counter()
for f in sys.argv[1:]:
    out=[]
    for l in open(f):
        a=json.loads(l)
        if a["k"]=="noref": C["ts-crash"]+=1; continue
        ref,r=judge(a["name"],a["source"],OLD); good=[v for v in OLD if r[v]["v"]=="agree"]
        was={"false-accept":"newaccept","false-reject":"newreject"}.get(a["r"].get("kind"),a["k"])
        C[a["k"]+(" REGRESSION" if good else "")]+=1
        if good: print("REG",a["k"],a["name"],repr(a["source"][:300]),"TS",a["ts"],"T",a["r"].get("got"),a["r"].get("tree","")[:150],"ok in",good,flush=True)
print(dict(C))
