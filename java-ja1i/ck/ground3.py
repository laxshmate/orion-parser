"""ground3.py OUT GROUND2_OUT BUNDLE...: the NONE places of ground2: the types String / Class / java come from other files in all forms, An (when from elsewhere) has all element types, PP has fields and types"""
import sys,re,subprocess,collections,itertools,random
rnd=random.Random(3); S={}
for f in sys.argv[3:]: S.update({p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p})
R=[l.rstrip("\n").split("\t") for l in open(sys.argv[2])]; R=[r for r in R if r[0] in("NONE","NOACC")]
TA='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
C={"int":"1","java.lang.String":'"s"',"long":"5L","boolean":"true"}
def decls(n):
    o=["enum %s { X, k }"%n,"enum %s { k; static final int X = 1; }"%n]
    for t,v in C.items():
        o.append("@interface %s { int value() default 1; %s X = %s; %s k = %s; }"%(n,t,v,t,v)); o.append("class %s { static final %s X = %s, k = %s; }"%(n,t,v,v)); o.append("interface %s { %s X = %s, k = %s; }"%(n,t,v,v))
    return o
def M(g): return "M.java\npackage p; class M { static %s f(%s x) { return x; } } class H { %s H(Object x) { } } class H2<X> { H2(X x) { } }"%(("<X> X","X","<X>") if g else ("Object","Object",""))
out=open("out/g3.b","w"); info=[]; N=0
for z,r in enumerate(R):
    s,*W=S[r[2]].split("\2"); base=W[0].split("\3")[1:]; k=r[3]; info.append(r)
    names=[n for n in("String","Class") if re.search(r"(?<![\w.])%s\b"%n,s)] or ["String"]
    pkg=re.match(r"\s*package p;",s)
    spans=[(m.start(),m.end()) for m in re.finditer(r"(?:M\.f|new H2?(?:<>)?)\(.*?\);",s)]
    texts=[(0,s)]
    if len(spans)>1:
        for a,b in spans:
            if k[0]=="v" or a<int(k)<=b: texts.append((1,re.sub(r"@An\(v = .*?\)(?= Q<>)",lambda m:m[0] if a<=m.start()<b else " "*len(m[0]),s)))
    anout="@interface An" not in s; anf=next((f for f in base if "@interface An" in f and f.startswith("An.")),None)
    vs=[]
    for n in names:
        for d in decls(n):
            for loc in ("pkg","u","PP","java"):
                if loc=="pkg" and re.search(r"import (static )?[\w.]+\.%s;"%n,s): continue
                if loc=="u" and "import u" not in s and "import static u" not in s: continue
                if loc=="PP" and "extends PP" not in s: continue
                if loc=="java" and "java.lang.%s"%n not in s: continue
                vs.append((n,d,loc))
    vs.append((names[0],"class Zq { }","none"))
    if "extends PP" in s:
        for t,v in C.items(): vs.append(("X","static final %s X = %s, k = %s;"%(t,v,v),"PPm")); vs.append(("X","static class T { static final %s X = %s, k = %s; }"%(t,v,v),"PPm"))
    es=["orig"]
    if anout: es+=["int","long","java.lang.String","String","Class","Class<?>","boolean","Object"]
    combos=[(v,e,zv) for v in vs for e in es for zv in ("null","X")]
    if len(combos)>110: combos=rnd.sample(combos,110)
    j=0
    for lv,t in texts:
        for (n,d,loc),e,zv in combos:
            for g in (0,1):
                fs=[f for f in base if not f.startswith(("M.","String.java","Class.java","java.java","PP.","u/"))]
                imp=" ".join(re.findall(r"import [^;]*;",s))
                if loc=="pkg": fs.append("%s.java\npackage p; %s"%(n,d))
                if loc=="java": fs.append("java.java\npackage p; class java { static class lang { static %s } }"%d)
                if "import u" in s or "import static u" in s:
                    dd=d if loc=="u" else "enum %s { X, k }"%n
                    m=re.search(r"import (?:static )?u\.(\w+|\*)(?:\.(\w+|\*))?;",s)
                    if m[2] is None: fs.append("u/%s.java\npackage u; public %s"%(re.match(r"\S+ (\w+)",dd)[1],dd.replace("static final","public static final")))
                    else: fs.append("u/U.java\npackage u; public class U { public static %s }"%dd.replace("static final","public static final"))
                if "extends PP" in s: fs.append("PP.java\npackage p; class PP { %s }"%("static "+d if loc=="PP" else d if loc=="PPm" else ""))
                if e!="orig" and anf: fs=[re.sub(r"\{ \S+? v\(\)","{ %s%s v()"%(e,"[]" if "[] v()" in f else ""),f) if f is anf else f for f in fs]
                fs=[re.sub(r" S = [^;]*;"," S = %s;"%("null" if zv=="null" else "%s.X"%n if "enum" in d else '"s"'),f) if f.startswith("Zz") else f for f in fs]
                if j%4==0: out.write(("\n" if j else "")+"\1%d~%d~%d\n%s"%(z,lv,j//4,t))
                out.write("\2w%d"%j+"".join("\3"+f for f in [M(g)]+fs)); j+=1; N+=1
out.close(); print("places",len(R),"programs",N,flush=True)
subprocess.run(["bash","-c",". ./env.sh; worp run out/g3.b out/g3.o 2>/dev/null"])
A=collections.defaultdict(lambda:collections.defaultdict(set)); ok=False; cap=set(); acc=set()
for l in open("out/g3.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); z,lv,_=n.split("~"); z=int(z); k=info[z][3]; ok=False; u=(z,lv,n,w)
    elif r[0]=="OK": ok=True; acc.add(u)
    elif ok and r[0]=="N" and r[1]==k: A[z][lv].add(r[5])
    elif ok and r[0]=="C" and k[0]=="v" and r[1].split(":")[0]=="V"+re.match(r"v(\d+)",k)[1]: cap.add(u)
for u in acc:
    if info[u[0]][3][0]=="v": A[u[0]][u[1]].add("CAP" if u in cap else "not")
T=collections.Counter()
with open(sys.argv[1],"w") as f:
    for z,r in enumerate(info):
        g="NONE" if A[z] else "NOACC"
        for lv in "01":
            if len(A[z][lv])>1: g="AB"[int(lv)]; break
        T[g,"cap" if r[3][0]=="v" else r[4][:12],r[5]]+=1; r=list(r); r[0]=g; r[7]=str(sorted(set().union(*A[z].values()))); f.write("\t".join(r)+"\n")
for a,b in sorted(T.items()): print(b,a)
