"""atk1.py SEED N OUT: own types named like the JDK's on every road (nested, 4 imports, package, inheritance, type variable, local class) with
literals, annotations with values and element types written with those names."""
import sys,random
R=random.Random(int(sys.argv[1])); N=int(sys.argv[2]); out=[]
P=["String","Object","Class","Enum","Integer","java","annotation","Target","ElementType","lang"]
OUT=[0]
def U(x): return "\4"+x+"\5" if x else x
def ty(n,d=0,mod="static "):
    "a declaration of a type named n"
    k=R.random(); 
    if n=="java": 
        inner=ty("lang",1) if d==0 else "static class lang { }"
        return mod+"class java { %s }"%inner
    if n=="lang": return mod+"class lang { %s }"%" ".join({x:ty(x,2) for x in R.sample(["String","Object","Class","annotation"],R.choice((1,1,2)))}.values())
    if n=="annotation": return mod+"class annotation { %s }"%R.choice(("","static @interface Target { }","static @interface Target { ElementType value(); } static enum ElementType { TYPE_USE }","static @interface Documented { }"))
    c=R.choice([x for x in CONST if x[1]!='"s"'] if OUT[0] else CONST)
    if k<.45: return mod.replace("static ","")+"enum %s { X, k }"%n if "static" not in mod else "static enum %s { X, k }"%n
    if k<.6: return mod+"@interface %s { int X = 1; }"%n
    if k<.7: return mod+"interface %s { %s X = %s; }"%(n,*c)
    return mod+"class %s { static final %s X = %s; }"%(n,*c)
CONST=[("int","1"),("java.lang.String",'"s"'),("boolean","true"),("char","'c'"),("long","5L"),("String",'"s"')]
def imports():
    o=[]; q=R.choice((0,0,1,1,2)); own=["p.A.","p.B.","p.PP.","u.U.","p.A.java.","p.A.java.lang."]
    tm=R.randrange(5)
    o+=[[],["java.lang.annotation.Target","java.lang.annotation.ElementType"],["java.lang.annotation.*"],["java.lang.annotation.Target","static java.lang.annotation.ElementType.TYPE_USE"],["java.lang.annotation.Target"]][tm]
    for _ in range(q):
        n=R.choice(P); a=R.choice(own); s=R.choice(("","static "))
        o.append(s+a+(R.choice((n,"*")))) if R.random()<.8 else o.append(R.choice(("u.%s"%n,"u.*","java.lang.%s"%R.choice(P[:5]),"java.lang.*","java.util.*")))
    R.shuffle(o); return tm,"".join(U("import %s; "%x) if "java.lang.annotation" not in x else "import %s; "%x for x in dict.fromkeys(o))
def tname():
    r=R.random()
    return R.choice(P[:5]) if r<.5 else "java.lang."+R.choice(P[:5]) if r<.9 else R.choice(("p.A.String","A.String","java.lang.annotation.Target","p.Object"))
LIT=['"s"',"1","'c'","true","5L","null","String.X","Object.X","b ? 1 : 2","switch (1) { default -> 1; }","switch (1) { default -> { yield \"s\"; } }",'b ? "a" : null',"new C()",'"a" + 1',"-1",'("s")']
def decl(st="",fin=None):
    f="final " if (fin if fin is not None else R.random()<.6) else ""
    t=R.choice(("String","java.lang.String","Object","java.lang.Object","Integer","java.lang.Integer")) if R.random()<.7 else tname()
    l=R.choice(LIT[:2]+LIT) 
    if R.random()<.5: l={"String":'"s"',"Object":R.choice(LIT),"Integer":"1"}.get(t.rsplit(".",1)[-1],l)
    return t,f,l
for z in range(N):
    tm,im=imports(); mem=[]; names=set()
    OUT[0]=0
    for n in R.sample(P,R.choice((0,1,1,1,2))): mem.append(U(ty(n))); names.add(n)
    TV=R.choice(("","","<T>","<String>","<T extends String>","<Object>","<java>","<T extends java.lang.String>","<Class>"))
    ext=R.choice(("","","",""," extends PP"," extends B"," extends java.lang.Object"," extends Object"))
    for i in range(R.choice((0,1,1,2))):
        t,f,l=decl(); mem.append(U("static %s%s f%d = %s;"%(f,t,i,l)))
    if R.random()<.25: t,_,l=decl(); mem.append(U("static %s g%d() { return %s; }"%(t,0,l)))
    tgt={0:"@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE)",1:R.choice(("@Target(ElementType.TYPE_USE)","@Target({ElementType.TYPE_USE})")),2:"@Target(ElementType.TYPE_USE)",3:"@Target(TYPE_USE)",4:"@Target(java.lang.annotation.ElementType.TYPE_USE)"}[tm]
    if R.random()<.12: tgt+=U(R.choice((" @java.lang.annotation.Documented"," @java.lang.annotation.Target"," @Target"," @annotation.Target"," @java.lang.Deprecated")))
    el=R.choice(("String","java.lang.String","Class","java.lang.Class","Class<?>","int","Enum","Object","Integer","java.lang.Enum","String[]","java.lang.String[]","Target","p.A.String","ElementType"))
    an="%s @interface An { %s v()%s; }"%(tgt,el,R.choice(("","","",' default "x"')) if "String" in el and "[" not in el else "")
    where=R.choice(("top","top","member","out"))
    # the value: a name with a different meaning for the generic and the other method
    form=R.randrange(6); c1,c2=R.choice(CONST),R.choice(CONST)
    if form<2: mem.append("static final %s X = %s;"%c1); body="final %s X = %s;"%c2; v=R.choice(("X","X","(X)",'X + ""',"{ X }"))
    elif form<4: nm=R.choice(("T","String","Object","Class","Integer")); mem.append(ty(nm)) if nm not in names else 0; body="class %s { static final %s X = %s; }"%(nm,*c2); v=R.choice((nm+".X",nm+".X","{ %s.X }"%nm,nm+".class",'@%s'%nm))
    else: mem.append("static class T { static final %s X = %s; }"%c1); body=""; v=R.choice(("T.X","String.X","java.lang.String.X"))
    mt=R.choice(("","","<T extends String> ","<T extends java.lang.String> ","<T extends Class> ","<T extends E> "))
    if R.random()<.3: t,f,l=decl(); body+=U(" %s%s y = %s;"%(f,t,l))
    if R.random()<.12: body+=" var y2 = new C() { %s };"%U("static String s = \"a\"; java.lang.Object o = 1;" if R.random()<.5 else ty(R.choice(P[:5])))
    use=R.choice(("M.f(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? null : new @An(v = %s) Q<>() { });","new H(b ? new @An(v = %s) Q<>() { } : null);","@An(v = %s) int z;"))%v
    m="static boolean b; %svoid m() { %s %s }"%(U(mt),body,use)
    R.shuffle(mem); mem=" ".join(mem)
    if where=="member": mem+=" "+an.replace("@interface","static @interface")
    src="package p; %sclass A%s%s { %s %s } class Q<Z> { } class C { } enum E { X }%s"%(im,U(TV),U(ext),mem,m," "+an if where=="top" else "")
    M=lambda g:"M.java\npackage p; class M { static %s { return x; } } class H { %s }"%("<X> X f(X x)" if g else "java.lang.Object f(java.lang.Object x)","<X> H(X x) { }" if g else "H(java.lang.Object x) { }")
    ws=[]; OUT[0]=1
    for w in range(6):
        fl=[M(w&1)]
        fl.append("PP.java\npackage p; class PP { %s }"%(" ".join(ty(n) for n in R.sample(P,R.choice((0,1,1,2)))) if w>1 else ""))
        fl.append("B.java\npackage p; class B %s{ %s }"%(R.choice(("","","extends A ")) if "extends" not in ext else ""," ".join(ty(n) for n in R.sample(P,R.choice((0,1)))) if w>1 else ""))
        fl.append("u/U.java\npackage u; public class U %s{ %s }"%("",(" ".join("public "+ty(n) for n in R.sample(P,R.choice((0,1,2)) if w else 0)))))
        for n in R.sample(P,R.choice((0,1,2)) if w>1 else 0):
            if n not in("lang",): fl.append("%s.java\npackage p; %s"%(n,ty(n,0,"")))
        if "import u.%s"%"" in im:
            for n in R.sample(P,2): fl.append("u/%s.java\npackage u; public %s"%(n,ty(n,0,"")))
        if where=="out": fl.append("An.java\npackage p; @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { %s v(); }"%R.choice(("int","java.lang.String","long","p.A.String","java.lang.Class<?>","String","E")))
        ws.append("\2w%d\3%s"%(w,"\3".join(fl)))
    out.append("\1a%s_%d\n%s\n%s\n"%(sys.argv[1],z,src,"".join(ws)))
open(sys.argv[3],"w",newline="").write("".join(out))
