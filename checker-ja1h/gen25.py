"""gen25.py SEED N OUT (Checker JA1h): var q = <random expression with an untyped j>; the use of q behind it in an annotation; helper methods with Class<X>, X[], functional parameters; element types incl. Class<?>"""
import random,sys
TA='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
B0='''package p; public class B0 { static boolean b; static Object o; static int i; static long l; static String s; static int[] ia; static String[] sa; static C cc; static Integer bx; static java.util.List<String> ls; static E0 en;
static <X> X g(X x) { return x; } static Object h(Object x) { return x; } static String hs(Object x) { return null; } static int hi(int x) { return 1; } static void vv(Object x) { }
static <X> Class<X> cx(X x) { return null; } static <X> Class<X> cl(java.util.function.Supplier<X> x) { return null; } static <X> Class<X> cf(java.util.function.Function<String, X> x) { return null; } static Class<?> cw(Object x) { return null; } static <X> Class<X> ca(X... x) { return null; }
static <X> X sup(java.util.function.Supplier<X> x) { return null; } static <X> X[] ar(java.util.function.Supplier<X> x) { return null; } static <X, Y> Y fu(java.util.function.Function<X, Y> f, X x) { return null; } static <X> X pr(java.util.function.Predicate<X> f, X x) { return null; } static int hr(Runnable r) { return 1; } static int hsu(java.util.function.Supplier<Object> f) { return 1; }
static <X> X two(X a, X b) { return a; } static <X extends Comparable<X>> X mx(X a, X b) { return a; } static <X> Class<? extends X> ce(java.util.function.Supplier<? extends X> x) { return null; } static <X> X co(java.util.concurrent.Callable<X> x) { return null; }
static int ov(int x) { return 1; } static String ov(String x) { return x; } static int ov(Runnable x) { return 1; } static Class<String> ov2(Object x) { return null; } static int ov2(int... x) { return 1; } }
class C { int x; static int sx; C() { } C(Object o) { } int m() { return 1; } <X> X g2(X x) { return x; } static <X> X sg(X x) { return x; } <X> Class<X> cc2(java.util.function.Supplier<X> x) { return null; } class I { } }
class Q<X> { X x; Q() { } Q(X x) { } Q(java.util.function.Supplier<X> a, int i) { } X get() { return x; } Class<X> cls() { return null; } Q<X> self() { return this; } } enum E0 { X, k } sealed interface SI permits S1, S2 { } final class S1 implements SI { } record S2(Object a, int b) implements SI { }'''
W=[0]
def mk(R):
    c=lambda *a:R.choice(a)
    A=["j"]*9+["1",'"a"',"null","o","i","s","b","cc","new C()","ia","bx","ls","sa","'a'","2L","1.5","true","C.class","String.class","en","E0.X","new Q<>(1)","this","sa.length","(j)","new int[0]"]
    def ex(d):
        if d<=0 or R.random()<.1: return R.choice(A)
        k=R.randrange(44); x=lambda:ex(d-1)
        if k==0: return "(%s)"%x()
        if k<=2: return c("-","~","!","+")+prim(d)
        if k<=6: return prim(d)+c("+","+","-","==","&&","<","|","!=","||","<<","%","^",">>>","*")+prim(d)
        if k<=10: return "%s?%s:%s"%(c("b","true","j","i==1","(j==1)","false"),nq(d),nq(d))
        if k<=13: return sw(d)
        if k==14: return "(%s)%s"%(c("int","String","C","Object","Runnable","long","Integer","C&Runnable","int[]","Class<?>","java.util.List<String>"),prim(d))
        if k<=16: return "%s%s%s"%(c("j","o","i","s","b","ia[0]","j.x","j[0]","cc.x","bx","sa[0]"),c("=","=","+=","<<=","&=","-="),x())
        if k==17: return prim(d)+c(".x","[0]",".length",".foo.x","[j]","[0][1]")
        if k<=19: return prim(d)+c(".m()",".toString()",".get()",".g2(%s)"%arg(d),".equals(%s)"%arg(d),".getClass()",".self().get()",".cls()",".cc2(%s)"%arg(d),".<Object>g2(%s)"%arg(d))
        if k<=30: return c("g","h","hs","hi","cx","cl","cf","cw","ca","sup","ar","hr","hsu","ce","co","ov","ov2","nope","B0.g","B0.<Object>g","B0.<String>cl","C.sg","java.util.List.of","String.valueOf","java.util.Optional.of","cl","cx","cl")+"("+arg(d)+")"
        if k<=32: return c("two","fu","pr","mx","ca","ov2","java.util.Map.of","Math.max","B0.<Object>two","nope")+"(%s,%s)"%(arg(d),arg(d))
        if k<=34: return c("new Q<>(%s)","new Q<Object>(%s)","new C(%s)","new Q<>(%s){}","new C(%s){}","new Q<>(%s,1)","new Q<>(%s).x","new Q<>(%s).cls()","new Q<>(%s).get()","new java.util.ArrayList<>(%s)","new Nope(%s)")%arg(d)
        if k==35: return prim(d)+" instanceof "+c("C","String","C cz%d"%nx(),"S2(var a%d, int b%d)"%(nx(),nx()))
        if k==36: return c("new int[]{%s}","new Object[]{%s}","new int[%s]","new int[]{%s}[0]","new String[]{%s}.length","new j[]{%s}")%x()
        if k==37: return c("j.new I()","cc.new I()","j.new C(%s)"%arg(d))
        if k==38: return c("j++","--j","i++","ia[0]--","j.x++","-j--")
        if k==39: return "new C(){Object w=%s;}"%x()
        if k==40: return "new C(){int m(){return %s;}}.m()"%x()
        if k==41: return "%s+%s+%s"%(prim(d),c('""',"j","1"),prim(d))
        if k==42: return "(Runnable)()->%s"%c("{}","j.m()","{var w%d=j;}"%nx())
        return x()
    def nx(): W[0]+=1; return W[0]
    def prim(d):
        e=ex(d-1); return e if e.replace(".","").replace("[0]","").isalnum() else "(%s)"%e
    def nq(d):
        e=ex(d-1); return "(%s)"%e if "?" in e or "=" in e or "->" in e else e
    def sw(d):
        n=R.randrange(1,5); o=[]; kind=R.randrange(4)
        if kind==0: return "switch(i){%s default: %s}"%("".join("case %d: %s "%(q,st(d)) for q in range(1,n)),st(d))
        L=(["case C c%d->"%nx(),"case String c%d when j->"%nx(),"case null->","case Integer c%d->"%nx()][:n-1]+["default->"]) if kind==1 else ["case %d->"%q for q in range(1,n)]+["default->"]
        for y in L: o.append(y+(ex(d-1)+";" if R.random()<.7 else "{%s}"%st(d) if R.random()<.8 else "throw null;"))
        return "switch(%s){%s}"%("o" if kind==1 else c("i","1","j"),"".join(o))
    def st(d):
        r="r%d"%nx(); e=lambda:ex(d-1)
        return c("yield %s;"%e(),"yield %s;"%e(),"if(b)yield %s;else yield %s;"%(e(),e()),"{var %s=%s;yield %s;}"%(r,e(),r),"final var %s=%s;yield (%s);"%(r,e(),r),"for(var %s:%s)if(b)yield %s;yield %s;"%(r,e(),r,e()),"try{yield %s;}catch(Exception %s){yield %s;}"%(e(),r,e()),"while(b){yield %s;}yield %s;"%(e(),e()),"synchronized(o){yield %s;}"%e(),"lab:{if(b)break lab;yield %s;}yield %s;"%(e(),e()),"switch(1){case 1->{yield %s;}default->{yield %s;}}"%(e(),e()))
    def lam(d):
        v="x%d"%nx(); p=c("()","()","()",v,"(%s)"%v,"(var %s)"%v,"(String %s)"%v)
        return p+"->"+c(ex(d-1),ex(d-1),"{return %s;}"%ex(d-1),"{if(b)return %s;return %s;}"%(ex(d-1),ex(d-1)),v if "x" in p else "j",v+".x" if "x" in p else "j.x","{}")
    def arg(d):
        r=R.random()
        if r<.5: return ex(d-1)
        if r<.6: return c("j::m","C::new","String::valueOf","(j::m)","o::equals","b?j::m:null","j.x::m","cc::m","int[]::new")
        if r<.9: return lam(d)
        if r<.95: return "b?%s:%s"%(lam(d),nq(d))
        return "switch(1){default->%s;}"%lam(d)
    return ex,arg,nx
def G(r):
    W[0]=0; ex,arg,nx=mk(r); c=lambda *a:r.choice(a); p=lambda q:r.random()<q; d=c(1,1,2,2,3)
    ty=c("int","int","String","long","boolean","char","Class<?>","Class<?>","E","int[]","Class<?>[]"); b=ty.replace("[]","")
    v={"int":"1","String":'"a"',"long":"5L","boolean":"true","char":"'c'","Class<?>":"null","E":"E.X"}[b]
    ft=b if b not in("Class<?>","E") or p(.5) else "int"; fv=v if ft==b else "1"
    t={"E":"E.X"}
    fld="static final %s q = %s;"%(ft,fv)
    k=r.randrange(12)
    if k<7: D="%svar q = %s; %%s"%(c("","","final "),ex(d))
    elif k==7: D="for (var q : %s) { %%s }"%ex(d)
    elif k==8: D="for (var q = %s; b; ) { %%s }"%ex(d)
    elif k==9: D="var r = %s; var q = %s; %%s"%(ex(d),ex(d).replace("j","r"))
    elif k==10: D="try (var q = %s) { %%s } catch (Exception e) { }"%ex(d)
    else:
        l=c("q -> { %s }","(q) -> { %s }","(var q) -> { %s }"); a=arg(d)
        D=c("two(#, %L);","fu(%L, #);","pr(%L, #);","j.m(%L);","g(#).m(%L);","new Q<>(#).self().get().m(%L);","ca(#, %L);","nope(%L, #);","cx(b ? %L : #);","two(g(#), g(%L));","new C(two(#, %L));","fu(z -> %L, #);","two(#, () -> %L);","two(switch (1) { default -> %L; }, #);").replace("%L",l).replace("#",a.replace("%","%%"))
    val=c("q","q","q","(q)","-q","q + 1",'"" + q',"q.x","!q","(int) q","b ? q : 1","1 + (b ? q : 2)","{ q }","(String) q","q == 1","q.x.k","(q).x","q + q")
    if "%" in D.replace("%s",""): D=D.replace("%s","\0").replace("%%","%").replace("%","%%").replace("\0","%s")
    if D.count("%s")!=1: return None
    u=c("M.f(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? null : new @An(v = %s) Q<>() { });","new H(b ? new @An(v = %s) Q<>() { } : null);","hr(() -> { M.f(b ? new @An(v = %s) Q<>() { } : null); });","new C() { { M.f(b ? new @An(v = %s) Q<>() { } : null); } };")%val
    body="if (false) { var j = %s; %s }"%(c("j = null","j = 1","g(j = null)","(j = 1).x","j"),D%u)
    f=c(*["Object z = switch (1) { default -> { %s yield 1; } };"]*4,"static int z = switch (1) { default -> { %s yield 1; } };","Object z = new C(switch (1) { default -> { %s yield 1; } });").replace("%s",body)
    host="class A { %s %s }"%(fld,f)
    if p(.06): host="enum A { AA(switch (1) { default -> { %s yield 1; } }); A(int i) { } static class F { %s } }"%(body,fld)
    m="package p; import static p.B0.*; %s enum E { X, k } %s@interface An { %s v(); }"%(host,TA,ty)
    M=lambda g:"\3M.java\npackage p; class M { static %s f(%s x) { return x; } } class H { %s H(Object x) { } }\3B0.java\n%s"%((("<X> X","X","<X>") if g else ("Object","Object",""))+(B0,))
    return m+"\2wn"+M(0)+"\2wg"+M(1)
if __name__=="__main__":
    a,N=int(sys.argv[1]),int(sys.argv[2]); i=n=0
    with open(sys.argv[3],"w") as f:
        while n<N:
            g=G(random.Random(a*1000003+i)); i+=1
            if g: f.write("\1v%d_%d\n%s\n"%(a,i,g)); n+=1
