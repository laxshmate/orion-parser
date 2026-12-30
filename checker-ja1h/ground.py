"""ground.py V O: forms where non-generic h is accepted, 5f46ecaf right, target open, and generic h is rejected (or same answer)"""
import sys,re,collections
V=[l for l in open(sys.argv[1]) if l[:4]!="    "]; O={}; c=None
for l in open(sys.argv[2]):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": c=r[1]
    elif r[0] in("OK","REJ","CRASH"): O[c]=r[0]+" "+(r[1].replace("compiler.err.","").split("@")[0] if len(r)>1 else "")
A=[];B=[]
for l in V:
    n=l.split()[0]; v=re.findall(r"'(\w+)[^']*'",l[l.index("['")+3:].split("', '",2)[-1] if 0 else l.split("',",1)[1])
    t=re.findall(r"'(OPEN|ok|WRONG)[^']*'",l)
    if n.endswith(".non") and t[0]=="OPEN" and t[3]=="ok": (A if O[n[:-3]+"gen"][:2]!="OK" else B).append((n[:-4],O[n[:-3]+"gen"]))
print("no ground",len(A),A); print("ground (generic accepted)",len(B))
