"""gnd4.py NAME: open names of atk4 programs: overloads of f, g and H for Q, Q2, C, alone and beside another argument, each generic or not (random)"""
import sys,json,re,random,subprocess,collections
G="/home/user/ja1i-work/"; nm=sys.argv[1]; K=int(sys.argv[2]) if len(sys.argv)>2 else 160
I=[i for i in json.load(open(G+"out/%s.me.json"%nm)) if re.match("(CAP)?REG",i[0])]
S={p.partition("\n")[0]:p.partition("\n")[2] for p in open(G+"b/%s.b"%nm,newline="").read().split("\1") if p}
by=collections.OrderedDict(); [by.setdefault(i[1],[]).append(i) for i in I]; o=[]; Z=list(by)
def ms(R,n,ret="static "):
    out=[]
    for t in ("Q2","Q","C"):
        for ex in ("","l","r"):
            g=R.random()<.5; T="%s<X>"%t if t!="C" else "C"; W="%s<?>"%t if t!="C" else "C"
            for e in ([""] if not ex else ["int i","String i","long i"]):
                a=", ".join([e,"%s x"] if ex=="l" else ["%s x",e] if ex else ["%s x"])
                if n=="H": out.append(("<X> " if g else "")+"H(%s) { }"%(a%(T if g else W)))
                else: out.append(ret+("<X> %s %s(%s) { return x; }"%(T if t!="C" else "C",n,a%T) if g else "Object %s(%s) { return x; }"%(n,a%W)))
    g=R.random()<.5
    if n=="H": out.append(("<X> H(X x) { }" if g else "H(Object x) { }"))
    else: out.append(ret+("<X> X %s(X x) { return x; }"%n if g else "Object %s(Object x) { return x; }"%n))
    return " ".join(out)
for z,n in enumerate(Z):
    s,*ws=S[n].split("\2"); R=random.Random(z); w0=[w for w in ws]
    for k in range(K):
        if k%8==0: o.append("\1%d~%d\n%s"%(z,k//8,s))
        fl=[x for x in R.choice(w0).split("\3")[1:] if not x.startswith("M.")]
        if R.random()<.5: fl=[re.sub(r"class P1 \{.*",R.choice(("class P1 { }","class P1 { %s }"%ms(R,"f"))),x,flags=re.S) for x in fl]
        if R.random()<.6 and "extends P1" in s:
            t,v=R.choice((("char","'c'"),("int","1"),("long","5L"),("String",'"s"'),("boolean","true")))
            fl=[re.sub(r"class P1 \{","class P1 { @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) static @interface An { %s v(); }"%t,x) for x in fl]
        o.append("\2w%d\3%s"%(k,"\3".join(["M.java\npackage p; class M { %s %s static Object h(Object x) { return x; } } class H { %s }"%(ms(R,"f"),ms(R,"g"),ms(R,"H"))]+fl)))
b=G+"out/gn4"; open(b+".b","w",newline="").write("".join(o))
subprocess.run(["bash","-c",". %senv.sh; worp run %s.b %s.o >/dev/null 2>&1"%(G,b,b)])
A=collections.defaultdict(set); C=collections.defaultdict(set); acc=collections.Counter()
for l in open(b+".o",newline="\n"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": z=int(r[1].split("~")[0]); w=r[1]; ok=0
    elif r[0]=="OK": ok=1; acc[z]+=1
    elif ok and r[0]=="N": A[z,r[1]].add(r[5].split(":")[0])
    elif ok and r[0]=="C": C[z,r[1].split(":")[0][1:]].add(w)
T=collections.Counter(); left=[]
for z,n in enumerate(Z):
    bad=[]
    for i in by[n]:
        if i[2][0]=="v": c=len(C[z,re.match(r"v(\d+)",i[2])[1]]); two=0<c<acc[z] or c and i[4]==["False"] or c<acc[z] and i[4]==["True"]
        else: two=len(A[z,i[2]]|set(i[4]))>1
        T["two" if two else "one"]+=1
        if not two: bad.append(i)
    if bad: left.append((n,acc[z],bad))
print(nm,dict(T))
for n,c,bad in left[:12]: print("###",n,c,S[n].split("\2")[0][:1200].strip()); [print("    ",i[0],i[2],i[3][:12],i[4],i[5]) for i in bad]
