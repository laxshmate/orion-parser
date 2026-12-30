"""gen22.py SEED N OUT (Checker JA1g): variables without a type (var in its own initializer, what comes from it, what only mentions it), lambda parameters, for, patterns, groups of switch, resources, catch; types of the values; the same three names everywhere."""
import random,sys
TA='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
DF={"int":"0","long":"0","byte":"0","char":"0","short":"0","double":"0","float":"0","boolean":"true","String":'""',"E":"E.X","Class<?>":"Object.class","N":"@N"}
def G(r):
    c=lambda *a: r.choice(a); p=lambda q: r.random()<q; n=[10]; vs=[]
    def num(): n[0]+=1; return n[0]
    ty=c("int","int","int","int","String","long","char","byte","boolean","E","double")
    et=c(ty,ty,ty,{"int":"long","String":"String","long":"double","char":"int","byte":"short","boolean":"boolean","E":"E","double":"double"}[ty],ty+"[]"); eu=c("int","String","int[]","Class<?>","E",ty)
    V={"int":("5","70000","'c'","P.k","Out.k","-1","1 << 3"),"String":('"a"','"b" + 1',"Out.s"),"long":("5","5L","Long.MAX_VALUE"),"char":("'c'","65","'\\uffff'"),"byte":("5","-1","(byte) 300"),"boolean":("true","1 > 2","!Out.b"),"E":("E.X",),"double":("1","1.5","2F","1 / 0.0")}
    N=("k","q","j")
    used=set()
    def new():
        l=[y for y in N if y not in used]; x=c(*N) if p(.3) else c(*l) if l else "z%d"%num(); used.add(x); return x
    def final(x):
        t=ty if p(.75) else c(*V); return "final %s %s = %s;"%(t,x,c(*V[t]))
    def nonc(x): return c("int %s = 3;","final Integer %s = 3;","final Object %s = null;","Object %s = 1;","final int[] %s = { 1 };","var %s = 7;","final int %s; %s = 4;","var %s = new C();","final var %s = o;").replace("%s",x)
    def decl(x): return final(x) if p(.7) else "final var %s = %s;"%(x,c(*V[ty])) if p(.3) else nonc(x)
    def src(j): # what mentions j
        return c("#","#","#","(#)","1 + #","\"\" + #","-#","!#","(int) #","(String) #","(byte) #","true ? 1 : #","b ? # : 1","b ? 1 : 2","# == null","# instanceof C","new int[] { # }","new int[#]","new Q<Object>(#)","new Q<>(#)","new C() { Object w = #; }","h(#)","hs(#)","hl(#)","#.x","#.m()","#[0]","# = null","(Runnable) () -> { Object w = #; }","switch (1) { default -> { Object w = #; yield 1; } }","switch (1) { default -> #; }","switch (#) { default -> 1; }","(Runnable) #::m","5","\"a\"","C.class","new C()").replace("#",j)
    def val(x):
        o={"int":("1 + #","#","-#","#","(#)","~#","(int) #","b0 ? # : 1","# % 3","1 / #","(@An(v = #) int) 3"),"String":('"" + #','# + 1','(String) #','true ? # : "a"',"#"),"boolean":("!#","# && true","# == true","#"),"long":("1 + #","-#","(long) #"),"char":("(char) #","#","# + 1"),"byte":("(byte) #","-#","#"),"E":("#","(#)"),"double":("# + 1","-#","#")}[ty]
        return c("#","#","#",*o).replace("#",x).replace("b0","true")
    def leafan():
        def one(): return val(c(*N,"k")) if p(.93) else c("1",'"a"',"E.X","T.k","A.k","j.x","-j.x","1 + j.x.y","C.class")
        v=one() if not et.endswith("[]") or p(.4) else "{ %s }"%", ".join(one() for _ in range(c(1,2)))
        s="v = "+v
        if p(.3): s+=", u = "+(c("k","q","j") if p(.6) else {"int":"1","String":'"s"',"int[]":"{ 1 }","Class<?>":"C.class","E":"E.X"}.get(eu,"1"))
        if p(.06): s="n = @N(%s)"%c("k","q","j")
        return "@An(%s)"%s
    def leaf():
        a="new %s Q<>() { }"%leafan()
        a=c("b ? %s : null","b ? %s : null","b ? null : %s","b ? null : (%s)","b ? "+a+" : %s","o instanceof C %s ? %%s : null"%c(*N)).replace("%s",a)
        s=c(*["M.f(%s);"]*6,"new H(%s);","M.f(M.f(%s));","M.f((%s));","M.f(1, %s);")%a
        return s if p(.85) else c("Object y%d = new %s C() { };"%(num(),leafan()),"Object y%d = (%s String) null;"%(num(),leafan()),"class Y%d { %s int w; }"%(num(),leafan()))
    def wrap(b,d):
        x=new(); o=c(*N) if p(.3) else ([y for y in N if y!=x and y not in used] or ["j"])[0]; used.add(o); z=num(); q=r.random(); D=decl(new())+" " if p(.3) else ""
        if p(.5) and q<.42 or q>.97: used.clear()
        if q<.17: return D+"hr(() -> { %s });"%b
        if q<.23: return D+"{ %s }"%b
        if q<.42: return D+"%svar %s = %s;"%(c("","","","final "),o,c("switch (1) { default -> { %s yield 1; } }","switch (1) { default -> { %s yield 1; } }","new C() { Object f = switch (1) { default -> { %s yield 1; } }; }","new C() { void n() { %s } }","new C() { { %s } }","hh(() -> { %s })","h(switch (1) { default -> { %s yield 1; } })","(Runnable) () -> { %s }").replace("%s",b))
        if q<.6: return D+"if (false) { %svar %s = %s; %s }"%(c("","","","final "),x,src(o),b)
        if q<.66: return D+"for (var %s : %s) { %s }"%(x,c(src(o),"new int[] { %s }"%o,"hl(%s)"%o,"new int[] { 1 }"),b)
        if q<.76: return D+c("h1(1, %s -> { %%s });","h1(%s, %s -> { %%s });"%(o,"%s"),"hc(%s -> { %%s });","h1(1, (var %s) -> { %%s });","h1(1, (Integer %s) -> { %%s });",o+".m(%s -> { %%s });").replace("%s",x,1).replace("%%s","%s").replace("%s",b)
        if q<.8: return D+"if (o instanceof C %s) { %s }"%(x,b)
        if q<.83: return D+"if (o instanceof R(%s %s)) { %s }"%(c("var","Object"),x,b)
        if q<.87: return D+"switch (o) { case C %s -> { %s } default -> { } }"%(x,b)
        if q<.9: return D+"switch (1) { case 1: %s default: %s }"%(decl(x),b)
        if q<.93: return D+"try (var %s = res(%s)) { %s }"%(x,o,b)
        if q<.95: return D+"try { hr(null); } catch (RuntimeException %s) { %s }"%(x,b)
        if q<.97: return D+"for (var %s = %s; false; ) { %s }"%(x,src(o),b)
        return D+"yield %s;"%c("(Runnable) () -> { %s }"%b,"new C() { Object f = switch (1) { default -> { %s yield 1; } }; }"%b) if d else D+b
    b=(decl(new())+" " if p(.5) else "")+leaf()+(" "+leaf() if p(.25) else "")
    k=c(1,2,2,3,3,4)
    for i in range(k): b=wrap(b,i==k-1 and "yield 1" not in b[-9:])
    fld=" ".join(c("static ","","static ")+final(x) for x in N if p(.8))
    m=c("Object z = switch (1) { default -> { %s yield 1; } };","Object z = switch (1) { default -> { %s yield 1; } };","static Object z = switch (1) { default -> { %s yield 1; } };","Object z = M.f(switch (1) { default -> { %s yield 1; } });","void m() { %s }","{ %s }","Object z = (Runnable) () -> { %s };","A(int i) { this(switch (1) { default -> { %s yield 1; } }); }").replace("%s",b,1)
    m=m.replace("; yield 1; } }","; } }") if b.rstrip().endswith(";") and "yield (Run" in b[:60] and p(.0) else m
    loc=c("top","top","member","out"); an="@interface An { %s v() default %s; %s u() default %s; N n() default @N; }"%(et,DF.get(et,"{ }"),eu,DF.get(eu,"{ }"))
    t="class A%s { A() { } A(Object o) { } static boolean b; static Object o; static Object h(Object x) { return x; } static Object hh(Runnable x) { return x; } static String hs(Object x) { return null; } static java.util.List<String> hl(Object x) { return null; } static <X> void h1(X x, java.util.function.Consumer<X> c) { } static void hc(java.util.function.Consumer<String> c) { } static void hr(Runnable r) { } static java.io.StringReader res(Object o) { return null; } %s %s %s }"%(c("","",""," extends D0"," extends Out")," "+fld,m,TA+an if loc=="member" else "")
    t=t.replace("extends Out {","extends Out {")
    t+=" class D0 { %s } class Q<Z> { Q() { } Q(Object o) { } } class C { } record R(Object a) { } enum E { X, k, q } class P { static final int k = 1; } class T { %s } @interface N { %s value() default %s; }"%(("static "+final(c(*N))) if p(.6) else "",final("k").replace("final","static final"),*c(("int","0"),("String",'""'),("E","E.X")))
    if loc=="top": t+=" "+TA+an
    ws=[]
    U="static final int q = 90; static final String j = \"o\";"
    for w,f,h,u,sw in (("w0","<X> X f(X x)","<Z> ","",0),("wn","Object f(Object x)","","",0),("wu","<X> X f(X x)","<Z> ",U,0),("wv","Object f(Object x)","",U,0),("wa","<X> X f(X x)","<Z> ","",1),("wb","Object f(Object x)","","",1)):
        if u and "extends Out" not in t or sw and loc!="out": continue
        a=an if not sw else an.replace("%s v() default %s"%(et,DF.get(et,"{ }")),"%s v() default %s"%((lambda y:(y,DF[y]))(c("int","long","String","E","boolean","char","double"))))
        ws.append("\2%s\3Out.java\nclass Out { static final int k = 3; static final String s = \"o\"; static final boolean b = true; Out() { } Out(Object o) { } %s }\3M.java\nclass M { static %s { return x; } static %s { return x; } } class H { %sH(Object z) { } }"%(w,u.replace("static final int k","static final int k9"),f,f.replace("(","(int i, "),h)+("\3An.java\n"+TA+a if loc=="out" else ""))
    return t+"".join(ws)
if __name__=="__main__":
    s,N=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as f:
        for i in range(N): f.write("\1y%d_%d\n"%(s,i)+G(random.Random(s*1000003+i)))
