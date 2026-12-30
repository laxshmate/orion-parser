import collections,json
from one import *
C=collections.Counter()
for l in open("tmp/prev.txt"):
    l=l.rstrip("\n")
    if not l.strip(): continue
    try: n,s=l.split(" ",1); s=json.loads('"'+s+'"') if s[0] not in "'\"" else eval(s)
    except Exception: C["unread"]+=1; continue
    ref,r=judge(n,s,("T",)); v=r["T"]; C[v["v"]]+=1
    if v["v"]!="agree": print(n,repr(s[:120]),str(ref.get("diagnostics"))[:60],str(ref.get("crash"))[:60],v)
print(dict(C))
