"""atk5.py SEED N OUT: a name in the value of an annotation is a variable of the file or a field that a type from elsewhere gives; every place of an annotation"""
import sys,random
R=random.Random(int(sys.argv[1])); N=int(sys.argv[2]); out=[]
V={"int":["1","0","70000"],"long":["5L"],"java.lang.String":['"s"'],"boolean":["true"],"char":["'c'"],"byte":["3"],"double":["1.5"],"short":["7"],"float":["2f"]}
TU="@java.lang.annotation.Target({java.lang.annotation.ElementType.TYPE_USE, java.lang.annotation.ElementType.LOCAL_VARIABLE, java.lang.annotation.ElementType.TYPE, java.lang.annotation.ElementType.FIELD}) "
def con(n,t=None,st="static final "):
    t=t or R.choice(list(V)); return "%s%s %s = %s;"%(st,t,n,R.choice(V[t]))
def val():
    f=R.choice(["k"]*6+["(k)","-k","!k","~k","k + 1",'k + ""',"k.x","(k).x","k.k","(k + 1).x","k ? 1 : 2","1 + (B ? k : 2)","k + q","k == q","(int) k","(java.lang.String) k","1 / k","1 % k","k / 0","k << 2","1 / (k - 1)","{ k }","{ k, 1 }",'{ "a", k }',"{ k, q }","{ (int) k + k, k.x }","k + E.X","U.c + k","U.c == k","k + U.d","@In(k)","{ @In(k), @In(1) }","T.x","U.c ? k : 1","{ k + 1, 2L }",'"" + k',"'a' + k","k > 1","k && B","E.X","1","C.class"])
    return f
EL=["int","long","String","java.lang.String","boolean","char","byte","double","E","Class<?>","In","short"]
for z in range(N):
    el=R.choice(EL); ar=R.choice(("","","[]")); el2=R.choice(EL); 
    outer=[]; loc=[]
    for n in ("k","q"):
        x=R.random()
        if x<.45: outer.append("static final %s %s = %s;"%((lambda t:(t,n,R.choice(V[t])))(R.choice(list(V)))))
        if .3<x<.95: loc.append(con(n,st="final "))
    if R.random()<.2: loc.append(R.choice(("int k = 5;","final int k = U.c;","final var k = U.c;","final var k = 1;","final java.lang.String q = U.d;","final Integer k = 1;")) if not any(" k =" in l for l in loc) else "")
    v1,v2=val(),val(); an=R.choice(["@An(v = %s)"%v1]*3+["@An(v = %s, w = %s)"%(v1,v2),"@An(w = %s)"%v1])
    use=R.choice(["%s int z;","Object z = (%s java.lang.String) null;","%s class L { }","class L extends %s D { }","new %s D() { };","Object z = new %s Q<>() { };","M.f(b ? new %s Q<>() { } : null);","M.f(b ? new %s Q<>() { } : null);","M.f((new %s D() { }));","M.h(new %s D() { });","for (%s int i = 0; b; ) { }","java.util.List<%s java.lang.String> z = null;","{ %s int z; }","if (b) M.h(new %s D() { });"])%an
    if R.random()<.35: use+=" "+R.choice(["M.f(b ? new %s Q<>() { } : null);","%s int z9;"])%("@An(v = %s)"%val())
    ty="class T { static final %s x = %s; }"%(lambda t:(t,R.choice(V[t])))(R.choice(list(V)))
    host=R.randrange(5)
    if host==0: body="class A extends Out { static boolean b; static final boolean B = true; %s void m() { %s %s } }"%(" ".join(outer)," ".join(loc),use)
    elif host==1: body="class A { static boolean b; static final boolean B = true; %s void m() { %s new Out() { void n() { %s } }; } }"%(" ".join(outer)," ".join(loc),use)
    elif host==2: body="class A { static boolean b; static final boolean B = true; %s void m() { %s class L0 extends Out { void n() { %s } } } }"%(" ".join(outer)," ".join(loc),use)
    elif host==3: body="class A { static boolean b; static final boolean B = true; %s static class I extends Out { %s void m() { %s %s } } }"%(" ".join(outer)," ".join("" for _ in outer)," ".join(loc),use)
    else: body="class A { static boolean b; static final boolean B = true; %s Object y = new Out() { Object o = switch (1) { default -> { %s if (false) { var k = k = 1; %s } yield 1; } }; }; }"%(" ".join(outer)," ".join(l for l in loc if " k " not in l),use)
    andef=TU+"@interface An { %s%s v() default %s; %s w() default %s; } %s@interface In { int value() default 0; }"%(el,ar,"{ }" if ar else {"int":"1","long":"1","String":'"a"',"java.lang.String":'"a"',"boolean":"true","char":"'a'","byte":"1","double":"1","E":"E.X","Class<?>":"E.class","In":"@In","short":"1"}[el],el2,{"int":"1","long":"1","String":'"a"',"java.lang.String":'"a"',"boolean":"true","char":"'a'","byte":"1","double":"1","E":"E.X","Class<?>":"E.class","In":"@In","short":"1"}[el2],TU)
    own=R.random()<.7
    src="package p; %s class D { } class Q<X> { } enum E { X } class C { } %s %s"%(body,ty,andef if own else "")
    ws=[]
    for w in range(12):
        ms=[]
        for n in ("k","q"):
            x=R.random()
            if w<2 or x<.4: continue
            ms.append(con(n) if x<.85 else "static int %s = 1;"%n if x<.9 else "static class %s { static final int x = 1, k = 2; }"%n if x<.95 else "static final E %s = E.X;"%n)
        if R.random()<.12: ms.append("static class T { static final %s x = %s; }"%(lambda t:(t,R.choice(V[t])))(R.choice(list(V))))
        if R.random()<.12: ms.append(TU+"static @interface An { %s v() default %s; int w() default 1; }"%(lambda t:(t,R.choice(V[t])))(R.choice(list(V))))
        if R.random()<.05: ms.append("static class E { static final int X = 1; }")
        fl=["M.java\npackage p; class M { static %s { return x; } static Object h(Object x) { return x; } }"%("<X> X f(X x)" if w&1 else "Object f(Object x)"),"Out.java\npackage p; class Out { %s }"%" ".join(ms),"U.java\npackage p; class U { %s %s }"%(con("c"),con("d"))]
        if not own: fl.append("An.java\npackage p; "+TU+"@interface An { %s v() default %s; %s w() default %s; } %s@interface In { int value() default 0; }"%(*(lambda t:(t,R.choice(V[t])))(R.choice(list(V))),*(lambda t:(t,R.choice(V[t])))(R.choice(list(V))),TU))
        ws.append("\2w%d\3%s"%(w,"\3".join(fl)))
    out.append("\1e%s_%d\n%s\n%s\n"%(sys.argv[1],z,src,"".join(ws)))
open(sys.argv[3],"w",newline="").write("".join(out))
