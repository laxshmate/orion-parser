"""gen20.py SEED N OUT (Checker JA1f): choice of the method (overloads generic / not, varargs, this() / super(), type arguments, method references, nested calls, returns of lambdas, arms of switch, chains of ? :), many same names around,
bodies in bodies (local, anonymous, lambda, record, enum, interface), var in initializers of fields, generic constructors, static borders."""
import random,sys,re
class G:
    def __init__(s,r): s.r=r; s.u=0; s.val=0
    def c(s,*a): return s.r.choice(a)
    def p(s,q): return s.r.random()<q
    def id(s): s.u+=1; return "z%d"%s.u
    def n(s): s.val+=1; return s.val+100
    def U(s,t): return "\4"+t+"\5"
    # values
    def v(s):
        x=s.c("k","k","k","T.k","T.k","T.k","T.S.k","T.T.k"); return s.c(x,x,x,"1 + "+x,"(int) "+x,x+" + 1","-"+x,"A0.B ? %s : 0"%x,"A0.B ? 0 : "+x,"("+x+")","%s + %s"%(x,s.c("k","T.k")),"(%s > 0 ? 1 : k)"%x)
    def els(s):
        z=s.r.random()
        if z<.55: return "v = "+s.v()
        if z<.72: return "v = %s, u = %s"%(s.v(),s.v())
        if z<.8: return "w = {%s, %s}"%(s.v(),s.v())
        if z<.92: return "c = "+s.c("T.class","T.class","T.S.class","T[].class","T.T.class")
        if z<.96: return "v = (@An(v = %s) int) %s"%(s.v(),s.v())
        return "s = "+s.c('"" + k','"a" + T.k')
    def an(s,q=.95): return s.U("@An(%s) "%s.els()) if s.p(q) else ""
    def body(s,d): return s.mem(d-1,2) if d>0 and s.p(.3) else s.c("","","","Object y9 = null;","static final int k = %d;"%s.n(),"@An(%s) Object y8;"%s.els(),"@Dn(%s) Object y7() { return null; }"%s.els(),"@Dn(%s) class D4 { }"%s.els(),"class T { static final int k = %d; }"%s.n())
    def anon(s,d):
        return s.c(*["new %sQ<>() { %s }"]*8,"new %sQ<>(null) { %s }","new %sC() { %s }","new %sC() { %s }","new Q<%sC>() { %s }","new Q<%sT>() { %s }","new %sI() { %s }","new %sIQ<>() { %s }","new %sOut() { %s }","new %sQ2<>(null) { %s }","new @An() Q<%sT>() { %s }","new ON().new %sIN<>() { %s }","new ON.%sSN<>() { %s }","new ON.%sSN<>() { %s }")%(s.an(),s.body(d))
    def arg(s,d):
        x=s.r.random(); A=lambda: s.arg(d-1) if d>0 else s.anon(0); N=lambda: s.c("null","null",s.anon(0),"new Q<>()","\"\"")
        b=lambda: s.c("A0.b","A0.b","A0.b","A0.o instanceof C k","A0.o instanceof C T","!(A0.o instanceof C k)","A0.b && A0.o instanceof C k")
        if d<=0 or x<.12: return s.anon(d)
        if x<.5: 
            t=(A(),N()); t=t if s.p(.5) else t[::-1]
            return "%s ? %s : %s"%(b(),*("(%s)"%y if " ? " in y and i==0 and s.p(.3) else y for i,y in enumerate(t)))
        if x<.6: return "(%s)"%A()
        if x<.7: return s.call(d-1)
        if x<.75: return "(Object) (%s)"%A()
        if x<.8: return s.c("switch (1) { default -> %s; }","switch (1) { case 1 -> null; default -> %s; }","switch (1) { default -> { "+s.locs(.6)+" yield %s; } }")%A()
        if x<.88: return s.c("A0.s(() -> %s)","A0.s(() -> { "+s.locs(.6)+" return %s; })","A0.sp(() -> %s)","A0.sp(() -> { "+s.locs(.6)+" return %s; })")%A()
        if x<.9: return s.c("A0.fn({v} -> %s)","A0.fn({v} -> { "+s.locs(.6)+" return %s; })","A0.fn((String {v}) -> { "+s.locs(.6)+" return %s; })","A0.map(\"\", {v} -> { "+s.locs(.6)+" return %s; })","A0.map(\"\", {v} -> %s)","A0.map(\"\", {v} -> A0.b ? %s : null)","A0.s(() -> { "+s.dcl()+" return %s; })","A0.map(\"\", {v} -> A0.f((%s)))").replace("{v}",s.c("k","T","v7"))%A()
        if x<.92: return "new Object[] { %s }"%A()
        if x<.95: return "%s.hashCode()"%(lambda y: y if y.startswith("new") else "("+y+")")(A())
        return "A0.ref(%s::hashCode)"%(lambda y: y if y.startswith("new") else "("+y+")")(A())
    def call(s,d):
        a=s.arg(d)
        f=s.c(*["A0.f(%s)"]*7,*["f(%s)"]*3,"g(%s)","this.f(%s)","A0.<Object>f(%s)","this.<Object>g(%s)","A.<Object>f(%s)","new G<>(%s)","new G<Object>(%s)","new H(%s)","new <Object>H(%s)","new GG<>(%s)","A0.f(1, %s)","A0.va(%s)","A0.va(1, %s, null)","A0.va(%s, %s)","super.sf(%s)","A0.qq(%s)","new A0().f(%s)","new R9<>(%s)","new G<>(%s) { }","new H(%s) { }","A0.f(A0.<Object>f(%s))")
        return f.replace("%s",a,1) if f.count("%s")==1 else f%(a,s.arg(d-1))
    def dcl(s): return s.U(s.c("@Dn(%s) class T { }","@Dn(%s) class D7 { static final int k = 31; }","class D8<@An(%s) T extends P> { }","@Dn(%s) final int k = 32;","Q<@An(%s) C> d6 = null;","record D5(@An(%s) Object k) { }")%s.els())+" "
    # declarations
    def K(s,st=""):
        return s.U(st+s.c(*["final int k = %d;"]*9,"int k = %d;","final var k = %d;","final Integer k = %d;","final int k = \"a\".length() + %d;","final short k = %d;","final long k = %dL;","final String k = \"s%d\";")%s.n())
    def T(s,st=""):
        k=s.c("static final int k = %d;","static final int k = %d;","static final int k = %d;","private static final int k = %d;","static int k = %d;","final int k = %d;","")
        m=(k%s.n() if k else "")+(" static class S { static final int k = %d; }"%s.n() if s.p(.5) else "")+(" static class T%s { }"%"" if 0 else "")
        x=s.r.random()
        if x<.78: return s.U(st+"class T%s { %s }"%(s.c("","","",""," extends P"," extends PV"," extends Out"),m))
        if x<.86: return s.U("interface T { int k = %d; class S { static final int k = %d; } }"%(s.n(),s.n()))
        if x<.93: return s.U("enum T { X; static final int k = %d; }"%s.n())
        return s.U("record T(int a) { static final int k = %d; }"%s.n())
    def V(s): return s.U("var %s = new C() { Object q = new @An(v = %s) C() { }; };"%(s.c("k","T","j9"),s.c("k","T.k","1 + k","j9")))
    def locs(s,q=.45):
        x=[s.K()] if s.p(q) else []; x+=[s.T()] if s.p(q) else []; x+=[s.V()] if s.p(.05) else []; s.r.shuffle(x); return " ".join(x)
    def tv(s,q):
        return s.c("<T>","<T extends P>","<T extends P>","<T extends P>","<T extends PP>","<T extends PN>","<T extends PV>","<T extends I>","<T extends C & I>","<T extends Out>","<V extends P, T extends V>","<V, T extends V>","<T extends A>") if s.p(q) else ""
    def st(s,d):
        x=s.r.random()
        if x<.04: return s.U("if (!(A0.o instanceof C %s)) return;"%s.c("k","T","j5"))
        if x<.08: return s.dcl()
        if d<=0 or x<.5: return s.U(s.c("%s;","Object {i} = %s;","if (A0.b) %s;","{ %s; }","x: %s;","var {i} = %s;","for (; A0.b; %s) { }","while (A0.b) %s;","switch (1) { default -> %s; }").replace("{i}",s.id())%s.call(s.c(1,2,2,3)))
        return s.wrap(d-1)
    def sts(s,d,q=.45): return s.locs(q)+" "+" ".join(s.st(d) for _ in range(s.c(1,1,2)))+s.locs(.1)
    def wrap(s,d):
        i=s.id(); x=s.r.random()
        if x<.2: return s.U("{ %s }"%s.sts(d))
        if x<.38: return s.U("Runnable %s = () -> { %s };"%(i,s.sts(d)))
        if x<.45: return s.U("java.util.function.Consumer<Object> %s = %s -> { %s };"%(i,s.c("k","T",i+"q"),s.sts(d)))
        if x<.6: return s.U("class C%s%s%s { %s }"%(i,s.tv(.5),s.c("","",""," extends P"," extends D0"," extends Out"),s.own(.3)+" "+s.mem(d,2,i)))
        if x<.72: return s.U("Object %s = new C() { %s };"%(i,s.own(.25)+" "+s.mem(d,2)))
        if x<.79: return s.U("record R%s%s(int a%s) { %s }"%(i,s.tv(.4),i,s.own(.3)+" "+s.mem(d,2,None,False)))
        if x<.85: return s.U("enum E%s { X%s { %s }; %s }"%(i,i,s.mem(d,1),s.own(.3)))
        if x<.89: return s.U("interface I%s%s { %s default %s void m() { %s } }"%(i,s.tv(.4),s.own(.3),s.tv(.4),s.sts(d)))
        if x<.93: return s.U("switch (1) { case 1: %s default: %s }"%(s.sts(d),s.sts(d-1)))
        if x<.97: return s.U("try { %s } catch (Exception %s) { %s }"%(s.sts(d),s.c("k","T",i),s.sts(d-1)))
        return s.U("for (int %s = 0; A0.b; ) { %s }"%(s.c("k","T",i),s.sts(d)))
    def own(s,q): return (s.K("static ") if s.p(q) else "")+" "+(s.T(s.c("static ","static ","")) if s.p(q) else "")
    def mem(s,d,n,cls=None,inst=True):
        o=[]
        for _ in range(s.r.randint(1,n)):
            x=s.r.random(); t=s.c("","","static ") if inst else s.c("","static ")
            if x<.45: o.append(s.U("%s%s void %s(%s) { %s }"%(t,s.tv(.5),s.id(),s.c("","","","final int k","Object T"),s.sts(d))))
            elif x<.55: o.append(s.U("%s{ %s }"%(t if inst else "static ",s.sts(d))))
            elif x<.67: o.append(s.U("%sObject %s = %s;"%(t if inst else "static ",s.id(),s.call(2))))
            elif x<.88: o.append(s.U("%sObject %s = switch (1) { default -> { %s yield %s; } };"%(t if inst else "static ",s.id(),s.sts(d,.6),s.c("null","(Runnable) () -> { %s }"%s.sts(d),"(Runnable) () -> { %s }"%s.sts(d),"new C() { { %s } }"%s.sts(d)))))
            elif cls and inst: o.append(s.U("C%s(%s) { %s %s }"%(cls,"Object q",s.c("","super();"),s.sts(d))))
            else: o.append(s.U("static class %s%s { %s %s }"%("N"+s.id(),s.tv(.4),s.own(.4),s.mem(d-1,1) if d>0 else "")))
        return " ".join(o)
    def ctors(s):
        if not s.p(.45): return ""
        return s.U(s.tv(.5)+" A(int i%s) { %s(%s); %s }"%(s.c("",", int k",", Object T"),s.c("this","super","this","<Object>this","<Object>super"),s.arg(s.c(1,2,3)),s.sts(1)))
    def program(s):
        ctor=s.c("A(Object o) { }","<Z> A(Object o) { }","<Z> A(Z o) { }","A(Object o) { } <Z> A(Q<Z> o) { }","A(Object... o) { }")
        gen="static <X> X f(X x) { return x; }"; non="static Object f(Object x) { return x; }"
        F=[gen,non,gen+" static Object f(String x) { return x; }",non+" static <X> X f(Q<X> x) { return null; }",non+" static <X extends Number> X f(X x) { return x; }","static <X> void f(Object x) { }","static Object f(Object... x) { return x; }","static <X> X f(X... x) { return null; }","static <X> Object f(Q<X> x) { return x; } "+non]
        g=s.c("<X> X g(X x) { return x; }","Object g(Object x) { return x; }","<X> Object g(Q<X> x) { return x; } Object g(Object x) { return x; }")
        sup=s.c("","","",""," extends D0"," extends D0"," extends Out")
        inf=s.r.choice(F) if s.p(.8) else ""
        head="class B0 { B0() { } %s }"%s.c("B0(Object o) { } Object sf(Object o) { return o; }","<Z> B0(Z o) { } <Z> Z sf(Z o) { return o; }","<Z> B0(Q<Z> o) { } B0(Object o) { } Object sf(Object o) { return o; } <Z> Object sf(Q<Z> o) { return o; }")
        t="class A%s%s { A() { } %s %s %s %s %s %s }\n"%(s.tv(.2),sup or s.c("",""," extends B0"),ctor,inf,g,s.own(.55),s.ctors(),s.mem(s.c(1,2,2,3),2))
        t+=head+" class D0 { D0() { } D0(Object o) { } %s }"%s.own(.7)
        if s.p(.3): t+=" enum E0 { X(%s); %s %s }"%(s.arg(3),s.own(.5),s.c("E0(Object o) { }","<Z> E0(Z o) { }","<Z> E0(Object o) { }"))
        t+=" class P { static final int k = 6; static class S { static final int k = 7; } } class PP extends P { } class PN { static int k = 1; } class PV { private static final int k = 5; private static class S { static final int k = 6; } } interface I { int k = 4; class S { static final int k = 8; } } class C { }"
        els="int v() default 0; int u() default 0; int[] w() default {}; String s() default \"\"; Class<?> c() default Object.class;"
        QQ="class Q<Z> { Q() { } Q(Object o) { } } class Q2<Z> { <Y> Q2(Y o) { } } interface IQ<Z> { } class ON { class IN<Z> { } static class SN<Z> { } }"
        inq=s.p(.7); t+=" "+QQ if inq else ""
        rest="\3An.java\n@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { %s } @interface Dn { %s }"%(els,els)+("" if inq else "\3Q.java\n"+QQ)
        Hs=["H(Object z) { }","<Z> H(Object z) { }","<Z> H(Z z) { }","H(Object z) { } <Z> H(Q<Z> z) { }"]
        def A0(f,h): return "\3A0.java\nclass A0 { static boolean b; static final boolean B = true; static Object o; static Object ref(java.util.function.Supplier<Object> x) { return x; } static <X> Object s(java.util.function.Supplier<X> s) { return s; } static Object fn(java.util.function.Function<String, Object> s) { return s; } static <X, Y> Y map(X x, java.util.function.Function<X, Y> s) { return null; } static Object sp(java.util.function.Supplier<Object> s) { return s; } %s %s %s %s } class G<Z> { G(Object z) { } } class GG<Z> { GG(Z z) { } <Y> GG(Q<Y> z) { } } record R9<Z>(Z z) { } class H { %s }"%(f,f.replace(" f("," f(int i, "),"static Object va(Object... x) { return x; } static Object va(Object a, Object b) { return a; }" if h%2 else "static <X> X va(X... x) { return null; }","static <X> void qq(Q<String> q) { }" if h%2 else "static void qq(Q<String> q) { }",Hs[h])
        fs=list(range(len(F))); s.r.shuffle(fs); w0=fs[0]
        pick=[w0]+[i for i in (0,1) if i!=w0]+s.r.sample([i for i in fs[1:] if i>1],1)
        o=[("w%d"%j,F[i],s.r.randrange(4) if j else s.r.randrange(4),"") for j,i in enumerate(pick)]
        if re.search(r"\bOut\b",t): 
            z="static final int k = 90; static class T { static final int k = 91; static class S { static final int k = 92; } } static class S { static final int k = 93; }"
            o+=[("u%d"%j,F[i],j,z) for j,i in enumerate((0,1))]
        return t+"".join("\2%s\3Out.java\nclass Out { %s }%s%s"%("w"+n,b,rest,A0(f,h)) for n,f,h,b in o)
if __name__=="__main__":
    seed,n=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as out:
        for i in range(n): out.write("\x01r%d_%d\n"%(seed,i)+G(random.Random(seed*1000003+i)).program())
