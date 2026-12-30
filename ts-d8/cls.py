import json,sys,collections,re
C=collections.defaultdict(list)
for f in sys.argv[1:]:
  for l in open(f):
    a=json.loads(l)
    if a["k"]!="noref":
        t=a["r"].get("tree"); 
        if t:
            g=lambda q:(re.search(rf"'{q}': (.*?)(?:, '|$)",t) or [0,""])[1]
            k=(g("kind"),g("type"),g("key"),g("orion")[:22] if g("kind") in("'token'","'type'") else "",g("oracle")[:22] if g("kind") in("'token'","'type'") else "")
        else: k=("reject",str(a["r"]["got"][0]))
        C[k].append((a["name"],a["source"]))
for k,v in sorted(C.items(),key=lambda x:-len(x[1])): print(len(v),k); [print("     ",n,repr(s)[:210]) for n,s in sorted(v,key=lambda x:len(x[1]))[:4]]
