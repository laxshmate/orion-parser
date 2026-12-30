import json,glob,collections,re
C=collections.Counter()
for f in glob.glob("res/*-[1-9]*.bad.jsonl"):
    for l in open(f):
        a=json.loads(l)
        if a["k"]=="noref": C[a["ts"].split("\n")[0][:70],tuple(re.findall(r"at (?:Object\.)?(\w+)",a["ts"])[:3]),"typescript/lib/typescript.js" in a["ts"],"T:"+("accept" if a["r"].get("got")=="accept" else "reject" if a["r"].get("got") else str(a["r"])[:80])]+=1
for k,v in C.most_common(): print(v,k)
