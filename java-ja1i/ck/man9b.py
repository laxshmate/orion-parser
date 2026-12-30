import collections,re
A=collections.defaultdict(lambda: collections.defaultdict(list)); ok=0; K={"q61_19":"884","s63_121":"142","s63_1232":"245"}; c=collections.Counter()
def fl():
    if ok and n[0]=="s": A[n]["captured" if K[n] in caps else "not"].append(w)
for l in open("out/_m9.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#":
        if ok: fl()
        n,w=r[1].split("@"); ok=0; caps=set()
    elif r[0] in("OK","REJ"): ok=r[0]=="OK"; c[n,r[0],r[1].split("@")[0] if len(r)>1 else ""]+=1
    elif ok and r[0]=="N" and r[1]==K[n]: A[n][r[5]].append(w)
    elif ok and r[0]=="C": caps.add(re.match(r"V(\d+)",r[1])[1])
if ok: fl()
for k,v in A.items(): print(k,{a:b[:4] for a,b in v.items()})
print(c)
