"""ground4.py OUT GROUND2_OUT[,..] BUNDLE...: random search over the other files for the NONE places: methods, members of every outside type (fields / types of the heads; member types with the names of the types of the file, with the heads inside), element types of an outside annotation, types of outside constants"""
import sys,re,random,subprocess,collections,os,json
sys.path[:0]=["/home/user/wt/ckja1h/src"]
import ground2h as H
rnd=random.Random(9); S={}
for f in sys.argv[3:]: S.update({p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p})
R=[l.rstrip("\n").split("\t") for q in sys.argv[2].split(",") for l in open(q)]; R=[r for r in R if r[0] in os.environ.get("KIND","NONE,NOACC").split(",")]
V={"int":"1","java.lang.String":'"a"',"long":"5L","boolean":"true","byte":"3","char":"'c'","double":"1.5","short":"2","float":"1f"}
LIM=int(os.environ.get("LIM","120")); out=open("out/g6.b","w"); info=[]; N=0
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
        gen=lambda T: "<Z>" if re.search(r"\b%s<"%T,s) else ""
        ats=[(m[1],m[2]) for m in re.finditer(r"@interface (\w+) \{([^{}]*(?:\{ ?\}[^{}]*)*)\}",s)]
        used=sorted(set(re.findall(r"\bnew (?:@\w+(?:\([^()]*(?:\([^()]*\)[^()]*)*\))? )?(\w+)",t2))|set(re.findall(r"(?:extends|instanceof|case) (\w+)",t2)))
        used=[u for u in used if u[:1].isupper() and u in own][:7]
        base=ws; combos=[]
        for files in base[:2] if not any(f.startswith("M.") for f in base[0]) else [next(w for w in base if any(f.startswith("M.java") and "<X> X f(X" in f for f in w)),next(w for w in base if any(f.startswith("M.java") and "<X> X f(X" not in f for f in w))]:
            for vt in ("int","java.lang.String","long","boolean","byte","char","double"):
                fs1="".join(fld(h,vt) for h in hs if h!="b")
                ty1="".join("static class %s { %s%s }"%(h,"".join(fld(x,vt) for x in tl if x!="class"),"".join("static class %s { %s }"%(x,"".join(fld(y,vt) for y in tl if y!="class")) for x in tl if x[:1].isupper() and x!=h)) for h in hs if h!="b" and h[:1].isupper())
                for at in (0,1):
                    am="".join("@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) static @interface %s { %s }"%(n,re.sub(r"([\w.<>?]+)((?:\[\])?) (\w+)\(\)(?: default [^;]*)?;",lambda q:q[0] if q[1]=="N" else "%s%s %s() default %s;"%(vt,q[2],q[3],"{ }" if q[2] else V[vt]),bb)) for n,bb in ats) if at else ""
                    if at and not ats: continue
                    for q in ["","F","T"]+used:
                        mem=am+(fs1 if q=="F" else ty1 if q=="T" else "" if not q else "static class %s%s { %s() { } %s(Object o) { } %s %s }"%(q,gen(q),q,q,fs1,ty1)); combos.append((files,mem,vt))
        for files,mem,vt in combos:
            o=[]
            for f in files:
                n,_,t=f.partition("\n")
                def ins(m):
                    if m[2] in("H","H2","M","An"): return m[0]
                    x=mem; body=t[m.end():].split("class ")[0]
                    for h in hs: 
                        if re.search(r"(?:final|static) [\w.<>]+ %s\b"%re.escape(h),body) and x.startswith("static final"): x=re.sub(r"static final \S+ %s = [^;]*;"%re.escape(h),"",x)
                    return m[1]+x.replace("static ","public static ")
                t=re.sub(r"(\b(?:class|interface)\s+(\w+)\b[^{;()]*\{)",ins,t); 
                if "@interface An" in t: t=re.sub(r"(\w[\w.<>?]*)((?:\[\])?) (\w+)\(\)( default [^;]*)?;",lambda m:"%s%s %s() default %s;"%(vt,m[2],m[3],"{ }" if m[2] else V[vt]) if m[3]!="n" else m[0],t)
                o.append(n+"\n"+t)
            if j%4==0: out.write(("\n" if j else "")+"\1%d~%d~%d\n%s"%(z,0 if same else 1,j//4+1000*lv,t2))
            out.write("\2w%d"%j+"".join("\3"+f for f in o)); j+=1; N+=1
out.close(); print("places",len(R),"programs",N,flush=True)
subprocess.run(["bash","-c",". ./env.sh; worp run out/g6.b out/g6.o 2>/dev/null"])
A=collections.defaultdict(lambda:collections.defaultdict(set)); ok=False; cap=set(); acc=set(); wit={}
for l in open("out/g6.o"):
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
