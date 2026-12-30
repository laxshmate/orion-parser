"""left7.py: every place of the last measurement where 5f46ecaf was right and 774be846 not: what the target says; with the witnesses found then"""
import json,glob,os,re,collections,sys
import dump
from ck import read_bundle
D=["/home/user/ckja1g/new6/out/","/home/user/ckja1g/new/out/","/home/user/ckja1g/out/","/home/user/ja1f-work/ck/new/out/","/home/user/ckja1c/new/out/","/home/user/ckja1c/out/","/home/user/ckja1f/new6/out/","/home/user/ckja1f/new/out/"]
W={}
for d in("wit","witC"):
    for f in glob.glob("../new6/log/%s/*.wit"%d)+glob.glob("../new6/log/%s/*.t3"%d):
        for l in open(f):
            w=l.split()
            if len(w)>3 and w[0] in("NONE","only-rejected","tier1","tier2","tier3","NOTHING"): W.setdefault((w[1],w[2],w[3]),[]).append(w[0])
C=collections.Counter(); L=[]; seen=set(); B={}
for f in sorted(glob.glob("../new6/reg/*.json")):
    b=os.path.basename(f)[:-5]
    for l in open(f):
        r=json.loads(l)
        if r["t"]!="ckja1e" or (b,r["n"],r["k"]) in seen: continue
        seen.add((b,r["n"],r["k"]))
        if b not in B: B[b]=read_bundle(next(x+b+".b" for x in D if os.path.exists(x+b+".b") and os.path.getsize(x+b+".b")>100))
        s=B[b][r["n"]].split("\2")[0]; x=dump.job((r["n"],s))[1][r["k"]]
        if r["k"][0]=="v": st="open" if eval(x)[1] else "ok" if (eval(x)[0]==(r["ans"]==["captured"])) else "WRONG"
        else: st="open" if x[0]=="?" else "ok" if all(a.split(":")[0] in x.rstrip("^").split("|") for a in r["ans"]) else "WRONG"
        w=W.get((b,r["n"],r["k"]),["found then"]); C[st,"captured" if r["k"][0]=="v" else "name",w[-1]]+=1
        if st=="open": L.append((b,r["n"],r["k"],x if x[0]=="?" else "captured",r["ans"],w,"" if r["k"][0]=="v" else s[max(0,int(r["k"])-28):int(r["k"])+2]))
print(len(seen)); [print(q,k) for k,q in sorted(C.items())]
json.dump(L,open("out/left7.json","w"),ensure_ascii=False)
for l in L:
    if l[5][-1] in("NOTHING","NONE","only-rejected"): print(*l)
