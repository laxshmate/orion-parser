"""gen23.py SEED N OUT (Checker JA1g): gen19 / gen21 / gen22 in a package, with own types moved into A and imported by a single / static / on-demand import; E may be called String, Class or Integer"""
import sys,random,re
sys.path[:0]=["/home/user/ckja1h/new6","/home/user/ja1g-work/ck","/home/user/ckja1h/new7"]
import gen19,gen21,gen22
def body(s,i):
    j=s.index("{",i); d=0
    while 1:
        d+={"{":1,"}":-1}.get(s[j],0); j+=1
        if d==0: return j
def G(r):
    t=r.choice((gen19,gen21,gen22)).G(r); s,*w=t.split("\2")
    nm="E"
    if r.random()<.5:
        nm=r.choice(("String","String","Class","Integer")); f=lambda x: re.sub(r"(?<![\w.])E(?=[\s.\[)>,])",nm,re.sub(r"(?<![\w.])(String|Class|Integer)\b",r"java.lang.\1",x)); s=f(s); w=[f(x) for x in w]
    mv=[]; pre=[]
    m=re.search(r"class A\b[^{]*\{|interface A\b[^{]*\{",s)
    if not m: return None
    for q in (r"(?<=\s)enum %s \{"%nm,r"(?<=\s)class P \{",r"(?<=\s)class PS \{",r"@java\.lang\.annotation\.Target\(java\.lang\.annotation\.ElementType\.TYPE_USE\) @interface An \{",r"(?<=\s)class Q<Z> \{",r"(?<=\s)@interface N \{"):
        x=re.search(q,s)
        if not x or r.random()<.35: continue
        d=0; top=s[:x.start()].count("{")-s[:x.start()].count("}")
        if top: continue
        e=body(s,x.end()-1); t1=s[x.start():e]; s=s[:x.start()]+s[e:]; n=re.search(r"(?:enum|class|@interface) (\w+)",t1)[1]
        mv.append("static "+t1 if t1[0]!="@" else t1.replace("@interface","static @interface")); pre.append(r.choice(("import p.A.%s;"%n,"import p.A.%s;"%n,"import static p.A.%s;"%n)))
    if mv and r.random()<.12: pre=[r.choice(("import p.A.*;","import static p.A.*;"))]
    m=re.search(r"class A\b[^{]*\{|interface A\b[^{]*\{",s); s="package p; "+" ".join(dict.fromkeys(pre))+" "+s[:m.end()]+" "+" ".join(mv)+" "+s[m.end():]
    imp=" ".join("import p.A.%s;"%re.search(r"(?:enum|class|@interface) (\w+)",x)[1] for x in mv)
    w=[x.split("\3")[0]+"".join("\3"+y.replace("\n","\npackage p; "+imp+" ",1) for y in x.split("\3")[1:]) for x in w]
    return s+"".join("\2"+x for x in w)
if __name__=="__main__":
    a,N=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as f:
        for i in range(N):
            g=G(random.Random(a*1000003+i))
            if g: f.write("\1i%d_%d\n"%(a,i)+g)
