"""ground4.py OUT GROUND2_OUT[,..] BUNDLE...: random search over the other files for the NONE places: methods, members of every outside type (fields / types of the heads; member types with the names of the types of the file, with the heads inside), element types of an outside annotation, types of outside constants"""
import sys,re,random,subprocess,collections,os,json
sys.path[:0]=["/home/user/wt/ckja1h/src"]
import ground2h as H
rnd=random.Random(9); S={}
for f in sys.argv[3:]: S.update({p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p})
R=[l.rstrip("\n").split("\t") for q in sys.argv[2].split(",") for l in open(q)]; R=[r for r in R if r[0] in os.environ.get("KIND","NONE,NOACC").split(",")]
V={"int":"1","java.lang.String":'"a"',"long":"5L","boolean":"true","byte":"3","char":"'c'","double":"1.5","short":"2","float":"1f"}
LIM=int(os.environ.get("LIM","120")); out=open("out/g5.b","w"); info=[]; N=0
def fld(h,t,own=""):
    return "static final %s %s = %s;"%(t,h,V[t]) if t in V else "static final %s %s = %s.%s;"%(t,h,t,"X")
def rndmem(heads,tails,vt,enum):
    o=[]
    for h in heads:
        q=rnd.random(); t=vt if rnd.random()<.75 else rnd.choice(list(V))
        if h=="b": 
            if q<.6: o.append(fld(h,"boolean"))
            continue
        if q<.25: continue
        up=h[:1].isupper()
        if q<(.35 if up else .85): o.append(fld(h,t))
        else: o.append("static class %s { %s }"%(h,"".join(fld(x,t) for x in tails if x!="class")+"".join("static class %s { %s }"%(x,"".join(fld(y,t) for y in tails if y!="class")) for x in tails if x[:1].isupper() and x!=h)))
    return " ".join(o)
for z,r in enumerate(R):
    s,*W=S[r[2]].split("\2"); k=r[3]; info.append(r); ws=[w.split("\3")[1:] for w in W if "\3" in w] or [["Zz.java\nclass Zz { }"]]
    vs=H.levels(s,k); own=H.owntypes(s); enum=None
    hs=set().union(*(v[2] for v in vs)); tl=set().union(*(v[3] for v in vs)); hs=sorted(h for h in hs if h)[:6]
    late=[p for p in own if len(p)<4]
    for lv,(t2,same,_,_) in enumerate(vs):
        j=0
        for c in range(LIM if same else LIM//2):
            files=[f for f in rnd.choice(ws)]; vt=rnd.choice(["int","int","java.lang.String","long","boolean","double","char","byte"]); o=[]; an={}
            mem=rndmem(hs,tl,vt,enum); 
            if rnd.random()<.35:
                q=rnd.choice(late or ["C"]); mem+=" static class %s%s { %s() { } %s(Object o) { } %s }"%(q,rnd.choice(["","<Z8>"]),q,q,rndmem([h for h in hs if h!=q],tl,vt,enum))
            TU="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
            for m in re.finditer(r"@interface (\w+) \{([^}]*(?:\{ ?\}[^}]*)*)\}",s):
                if rnd.random()<.55:
                    def el(q):
                        if q[1][:1] in "N@" and q[1][:2]!="No" and len(q[1])==1: return q[0] if rnd.random()<.5 else ""
                        ty=vt if rnd.random()<.8 else rnd.choice(list(V)); return "%s%s %s() default %s;"%(ty,q[2],q[3],"{ }" if q[2] else V[ty])
                    mem+=" "+(TU if m[1]!="N" else "")+"static @interface %s { %s }"%(m[1],re.sub(r"([\w.<>?]+)((?:\[\])?) (\w+)\(\)(?: default [^;]*)?;",el,m[2]))
            only=rnd.random()<.3
            tgt=[m for f in files for m in re.findall(r"\b(?:class|interface|enum|record) (\w+)",f)]; pick=rnd.choice(tgt) if tgt else None
            flip=rnd.choice((0,1,2))
            for f in files:
                n,_,t=f.partition("\n")
                def ins(m):
                    if m[2] in("H","H2","M","An") or only and m[2]!=pick: return m[0]
                    x=" ".join(y for y in [mem] if y); body=t[m.end():]
                    for h in hs:
                        if re.search(r"(?:final|static) [\w.<>]+ %s\b"%re.escape(h),body.split("class ")[0]): x=re.sub(r"static final \S+ %s = [^;]*;"%re.escape(h),"",x)
                    return m[1]+x.replace("static ","public static ")
                t=re.sub(r"(\b(?:class|interface)\s+(\w+)\b[^{;()]*\{)",ins,t)
                if rnd.random()<.3: t=re.sub(r"static final (\w+) (\w+) = [^;{]*;",lambda m:m[0] if m[2] not in hs and rnd.random()<.6 else fld(m[2],vt) ,t)
                if "@interface An" in t: t=re.sub(r"(\w[\w.<>?]*)((?:\[\])?) (\w+)\(\)( default [^;]*)?;",lambda m:(lambda ty:"%s%s %s() default %s;"%(ty,m[2],m[3],"{ }" if m[2] else V[ty]))(vt if rnd.random()<.7 else rnd.choice(list(V))) if m[3] not in("n",) else m[0],t)
                o.append(n+"\n"+t)
            if j%4==0: out.write(("\n" if j else "")+"\1%d~%d~%d\n%s"%(z,0 if same else 1,j//4+1000*lv,t2))
            out.write("\2w%d"%j+"".join("\3"+f for f in o)); j+=1; N+=1
out.close(); print("places",len(R),"programs",N,flush=True)
subprocess.run(["bash","-c",". ./env.sh; worp run out/g5.b out/g5.o 2>/dev/null"])
A=collections.defaultdict(lambda:collections.defaultdict(set)); ok=False; cap=set(); acc=set(); wit={}
for l in open("out/g5.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); z,lv,g=n.split("~"); z=int(z); k=info[z][3]; ok=False; u=(z,(lv,int(g)//1000),n,w)
    elif r[0]=="OK": ok=True; acc.add(u)
    elif ok and r[0]=="N" and r[1]==k: A[z][u[1]].add(r[5]); wit.setdefault((z,u[1],r[5]),(n,w))
    elif ok and r[0]=="C" and k[0]=="v" and r[1].split(":")[0]=="V"+re.match(r"v(\d+)",k)[1]: cap.add(u)
for u in acc:
    if info[u[0]][3][0]=="v": A[u[0]][u[1]].add("CAP" if u in cap else "not")
T=collections.Counter()
with open(sys.argv[1],"w") as f:
    for z,r in enumerate(info):
        g="NONE" if A[z] else "NOACC"
        for lv in sorted(A[z]):
            if len(A[z][lv])>1: g="AB"[int(lv[0])]; break
        T[g,"cap" if r[3][0]=="v" else r[4][:12],r[5]]+=1; r=list(r); r[0]=g; r[7]=str(sorted(set().union(*A[z].values()) if A[z] else [])); f.write("\t".join(r)+"\n")
for a,b in sorted(T.items()): print(b,a)
