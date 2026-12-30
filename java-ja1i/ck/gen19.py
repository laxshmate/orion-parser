"""gen19.py SEED N OUT (Checker JA1f): small programs around one late argument: every kind of declaration of k / T (member, inherited, two or three locals, type variables) x border x expression; worlds: method generic / not / both, An with another element type."""
import random,sys
def G(r):
    c=lambda *a: r.choice(a); n=[100]
    def num(): n[0]+=1; return n[0]
    KM=["","","static final int k = #;","final int k = #;","static int k = #;","static final Integer k = #;","private static final int k = #;","static final E k = E.X;","static final int k; static { k = #; }","static final long k = #L;","static final int k = new Object().hashCode() + #;","static final int k = P.k + #;","static final int k = Out.k + #;"]
    KL=["","","final int k = #;","final int k = #;","int k = #;","final var k = #;","var k = #;","final int k; k = #;","final Integer k = #;","final int k = P.k + #;","final int k = Out.k + #;","final E k = E.X;","final long k = #L;","final byte k = 5;","final char k = 'a';","final int k = (int) 3.5 + #;","final boolean bb = true; final int k = bb ? # : 0;","final int[] k = { # };","final int zz = #, k = zz;","int zz = #; final int k = zz;"]
    TB=["static final int k = #; ","static final int k = #; ","private static final int k = #; ","final int k = #; ","static int k = #; ","static final E k = E.X; ",""]
    def T(st,loc):
        x=r.random(); b=c(*TB)+c("","","static class S { static final int k = #; } ","private static class S { static final int k = #; } ","class S { static final int k = #; } ","static class S extends P { } ","static final P S = null; ")
        if x<.7: return st+"class T%s { %s}"%(c("","",""," extends P"," extends PV"," extends PN"," extends Out"," extends PS"),b)
        if x<.8: return "interface T%s { int k = #; class S { static final int k = #; } }"%c(""," extends I")
        if x<.9: return "enum T { X; static final int k = #; static class S { static final int k = #; } }"
        return "record T(int a) { static final int k = #; }"
    def tv(): return "<%s>"%c("T","T extends P","T extends P","T extends PV","T extends PN","T extends PS","T extends I","T extends C & I","T extends Out","T extends E","V extends P, T extends V","V, T extends V","T extends Comparable<T>","T extends A.T9","T extends java.util.List<P>")
    typ=r.random()<.55
    X=("T.k","T.k","T.S.k","T.k","T.X") if typ else ("k","k","k","k","A.k")
    def ex():
        x=c(*X); return c(x,x,x,"1 + "+x,"(int) "+x,x+" + 1","-"+x,"true ? %s : 0"%x,"true ? 0 : "+x,"%s > 0 ? 1 : 2"%x,"(@An(v = %s) int) 3"%x,"("+x+")")
    def els():
        q=r.random()
        if typ and q<.3: return "c = "+c("T.class","T.class","T[].class","T.S.class","T.S[].class")
        if q<.4: return "e = "+c("k","E.X","T.X" if typ else "k")
        if q<.5: return 's = "" + '+c(*X)
        if q<.6: return "v = %s, u = %s"%(ex(),ex())
        if q<.65: return "w = {%s, %s}"%(ex(),ex())
        return "v = "+ex()
    q=r.random(); an="new @An(%s) Q<>() { }"%els()
    if q<.15: an="new @An(%s) Q<>(%s) { }"%(els(),"new @An(%s) C() { }"%els())
    elif q<.3: an="%s : M.b ? null : %s"%(an,"new @An(%s) Q<>() { }"%els())
    elif q<.35: an="%s : %s"%(an,"(new @An(%s) Q<>() { })"%els())
    elif q<.4: an="new Q<@An(%s) C>() { } : %s"%(els(),an)
    arg="M.b ? %s"%an+("" if " : " in an.replace("? 0 : ","").replace("true ? ","").replace("? 1 : 2","") else " : null")
    if r.random()<.15: arg="M.o instanceof C %s ? %s"%(c("k","T","j"),arg[6:])
    if r.random()<.1: arg="M.b ? null : (%s)"%arg
    call=c(*["M.f(%s)"]*8,"M.f(1, %s)","new H(%s)","new H(%s) { }","new G<>(%s)","new G<Object>(%s)","M.<Object>f(%s)","new <Object>H(%s)","M.f(M.f(%s))","M.g(() -> M.f(%s))","M.g(() -> %s)","M.f(M.b ? M.f(%s) : null)","M.b(%s, null)","M.f((Object) (%s))","M.va(null, %s)")%arg
    st="%s;"%call if call[0] in "Mn" else call; st=c(st,st,"Object z9 = %s;"%call,"if (M.b) "+st,"x: "+st)
    D=lambda p: " ".join(y for y in r.sample([(c(*KL) if not typ or r.random()<.3 else ""),(T("",1) if typ and r.random()<.6 else "")],2) if y) if r.random()<p else ""
    body=D(.6)+" "+st
    for _ in range(c(0,1,1,2,2,3)):
        z=num(); o=D(.6)
        body=o+" "+c("{ %s }","{ %s }","Runnable r%d = () -> { %%s };"%z,"class L%d%s { void n() { %%s } }"%(z,tv() if typ and r.random()<.5 else ""),"class L%d { static %s void n() { %%s } }"%(z,tv() if typ and r.random()<.5 else ""),"class L%d%s { static class N { void n() { %%s } } }"%(z,tv() if typ and r.random()<.5 else ""),"record L%d%s() { %s void n() { %%s } }"%(z,tv() if typ and r.random()<.5 else "",(T("static ",0) if typ else c("","static final int k = #;")) if r.random()<.3 else ""),"enum L%d { Y { void n() { %%s } } }"%z,"interface L%d { default void n() { %%s } }"%z,"new C() { %s%s void n() { %%s } };"%((T(c("","static "),0) if typ else c("","final int k = #;","static final int k = #;")) if r.random()<.4 else "",tv() if typ and r.random()<.4 else ""),"new Out() { void n() { %s } };","Object o%d = switch (1) { default -> { %%s yield 1; } };"%z,"switch (1) { case 1: %s default: }","for (;M.b;) { %s }","class L%d extends D0 { { %%s } }"%z,"class L%d { Object z = switch (1) { default -> { %%s yield 1; } }; }"%z).replace("%s",body) 
    mem=(T(c("static ","static ","","private static "),0) if typ and r.random()<.7 else "")+" "+(c(*KM) if not typ or r.random()<.3 else "")
    mt=tv() if typ and r.random()<.45 else ""
    m=c("%s void m() { %%s }"%mt,"%s void m() { %%s }"%mt,"static %s void m() { %%s }"%mt,"%s A() { %%s }"%mt,"{ %s }","static { %s }","Object z = switch (1) { default -> { %s yield 1; } };","static Object z = switch (1) { default -> { %s yield 1; } };","static class N%s { %s void m() { %%s } }"%(tv() if typ and r.random()<.5 else "",mt),"interface N { default %s void m() { %%s } }"%mt,"void m(%s) { %%s }"%c("final int k","int k") ).replace("%s",body)
    d0=(T("static ",0) if typ and r.random()<.6 else "")+" "+(c(*KM) if not typ or r.random()<.2 else "")
    t="class A%s%s { static class T9 { static final int k = 40; } %s %s }"%(tv() if typ and r.random()<.2 else "",c("","",""," extends D0"," extends Out"),mem,m)
    t+=" class D0 { %s } class Q<Z> { Q() { } Q(Object o) { } } class C { } enum E { X, k } class P { static final int k = 1; static class S { static final int k = 2; } } class PN { static int k = 3; int S; } class PV { private static final int k = 4; private static class S { static final int k = 5; } } class PS { static final int k = 6; private static class S { static final int k = 7; } } interface I { int k = 8; class S { static final int k = 9; } }"%d0
    if r.random()<.5: t+=" "+AN; an_in=True
    else: an_in=False
    while "#" in t: t=t.replace("#",str(num()),1)
    gen="static <X> X f(X x) { return x; } static <X> X f(int i, X x) { return x; } static <X> void b(X a, X b) { } static <X> void va(X... x) { }"; non="static Object f(Object x) { return x; } static Object f(int i, Object x) { return x; } static void b(Object a, Object b) { } static void va(Object... x) { }"
    both="static <X extends Number> X f(X x) { return x; } static Object f(Object x) { return x; } static <X extends Number> X f(int i, X x) { return x; } static Object f(int i, Object x) { return x; } static <X extends Number> void b(X a, X b) { } static void b(Object a, Object b) { } static void va(Object... x) { }"
    M=lambda f,h: "\3M.java\nclass M { static boolean b; static Object o; static void g(java.util.function.Supplier<Object> s) { } %s } class G<Z> { G(Object z) { } } class H { %s }"%(f,h)
    HG="<Z> H(Object z) { }"; HN=HG if "<Object>H" in t else "H(Object z) { }"
    if "M.<Object>f" in t: non=gen
    U="static final int k = 90; static class T { static final int k = 91; static class S { static final int k = 92; } }"
    o=t
    for w,f,h,u,an_ in (("w0",gen,HG,"",""),("wn",non,HN,"",""),("wb",both,HN,"",""),("wL",gen,HG,"","long"),("wM",non,HN,"","long"),("wu",gen,HG,U,""),("wv",non,HN,U,"")):
        if an_ and an_in or u and "Out" not in t: continue
        a="" if an_in else "\3An.java\n"+(AN.replace("int v()","long v()") if an_ else AN)
        o+="\2%s%s\3Out.java\nclass Out { %s }%s"%(w,M(f,h),u,a)
    return o
AN='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v() default 0; int u() default 0; int[] w() default {}; String s() default ""; Class<?> c() default Object.class; E e() default E.X; }'
if __name__=="__main__":
    seed,N=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as f:
        for i in range(N): f.write("\1s%d_%d\n"%(seed,i)+G(random.Random(seed*1000003+i)))
