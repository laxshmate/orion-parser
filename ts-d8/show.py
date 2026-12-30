import json,glob,sys,collections
G=collections.defaultdict(list)
for f in sys.argv[1:]:
    for l in open(f):
        a=json.loads(l)
        k=a["k"]+" "+(a["ts"].split("\n")[1].strip().split(" (")[0]+" T="+str(a["r"].get("got")if a["r"].get("got")=="accept" else (a["r"].get("got")or[0])[0]) if a["k"]=="noref" else str(a["r"].get("got"))[:20]+a["r"].get("tree","")[:60])
        G[k].append((len(a["source"]),a["name"],a["source"],a["r"].get("tree","")))
for k,v in sorted(G.items(),key=lambda x:-len(x[1])):
    print(len(v),k)
    for n,nm,s,t in sorted(v)[:6]: print("     ",nm,repr(s[:170]),t[:0])
