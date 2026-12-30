"""tier3.py OUT.b OUT.o WORK [res,...]: for the places that wit.py leaves without an accepted witness: other annotation values of the same file that javac rejects in the changed world are replaced by a constant (same length), until javac accepts.
Answer: do both meanings occur in accepted programs that keep the place and everything around it?"""
import sys,json,re,collections,subprocess,os
from wit import mapper
E0=os.environ
def run(items,tag):
    b="out/_t3%s"%tag
    with open(b+".b","w") as f:
        for i,(a,w) in items.items(): f.write("\1%s\n%s\2%s"%(i,a,w))
    subprocess.run(["bash","-c",". ./env.sh; worp run %s.b %s.o 2>/dev/null"%(b,b)]); R={}; cur=None
    for l in open(b+".o"):
        r=l.rstrip("\n").split("\t")
        if r[0]=="#": cur=R[r[1].rsplit("@",1)[0]]=[]
        else: cur.append(r)
    os.remove(b+".b"); os.remove(b+".o"); return R
meta=json.load(open(sys.argv[1]+".json")); left=[l.split() for l in open(sys.argv[3]) if l.split()[0] in("NONE","only-rejected","tier2")]
P={p.partition("\n")[0]:p.partition("\n")[2].split("\2") for p in open(sys.argv[1],newline="").read().split("\1") if p}
idx=collections.defaultdict(list)
for k in meta:
    if k[:5]!="want~": b,n,i=k.rsplit("~",2); idx[b,n].append(k)
jobs={}; info={}
for _,b,n,k,*_ in left:
    want=meta["want~%s~%s"%(b,n)][k]
    for v in idx[b,n]:
        tag,ed=meta[v]
        if "+" in tag and "An" not in tag and k[0]!="v": continue
        f,g=mapper(ed); a=P[v][0]
        for w in P[v][1:3]: 
            j="%s~%s~%s~%s~%s"%(b,n,k,tag,w.split("\3")[0].strip()); j=j.replace("@","_"); jobs[j]=[a,w]; info[j]=(f,g,want["ans"],(b,n,k),tag)
res=collections.defaultdict(dict); live=dict(jobs); fixed=collections.Counter()
for it in range(40):
    if not live: break
    R=run(live,"x"); nxt={}
    for j,(a,w) in live.items():
        f,g,ans,key,tag=info[j]; rows=R.get(j) or [["CRASH"]]; e=f(int(re.sub(r"\D.*","",key[2].lstrip("v")))) 
        if rows[0][0]=="OK":
            if key[2][0]=="v": got="captured" if any(r[0]=="C" and r[1].startswith("V%d:"%e) for r in rows) else "not"
            else:
                got=next((r[5] for r in rows if r[0]=="N" and int(r[1])==e),"?"); m=re.match(r"=([VTP])(\d+)(.*)",got)
                if m: got="=%s%d%s"%(m[1],g(int(m[2])),m[3])
            res[key].setdefault(got,[]).append((tag,fixed[j])); continue
        if rows[0][0]!="REJ" or len(rows[0])<3 or tag=="same": continue
        p=int(rows[0][2])
        ms=[m for m in re.finditer(r"@\w+\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)",a) if m.start()<=p<=m.end() and not(key[2][0]!="v" and m.start()<e<=m.end())]
        if not ms: continue
        m=ms[-1]; a2=a[:m.start()]+" "*(m.end()-m.start())+a[m.end():]; 
        if a2==a: continue
        fixed[j]+=1; nxt[j]=[a2,w]
    live=nxt
C=collections.Counter()
for _,b,n,k,*_ in left:
    a=res[b,n,k]; base={x for x in meta["want~%s~%s"%(b,n)][k]["ans"]}; oth={x:min(t,key=lambda z:z[1]) for x,t in a.items() if x not in base and x!="?" and x!="~<any?>"}
    C["tier3" if oth else "NOTHING"]+=1; print("tier3" if oth else "NOTHING",b,n,k,"ans",base,"others",oth)
print(dict(C))
