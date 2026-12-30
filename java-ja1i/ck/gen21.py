"""gen21.py SEED N OUT (Maker JA1g): the types of the values and of the elements, where the annotation interface is declared, and variables without a type (var in its own initializer, and what gets its type from it)."""
import random,sys
TA='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
ET=["int","int","int","long","byte","char","short","double","float","boolean","String","java.lang.String","int[]","String[]","byte[]","E","E[]","Class<?>","N","N[]","E2"]
DF={"int":"0","long":"0","byte":"0","char":"0","short":"0","double":"0","float":"0","boolean":"true","String":'""',"java.lang.String":'""',"E":"E.X","Class<?>":"Object.class","N":"@N","E2":"E2.X"}
def anno(r,name,fixed=None):
    ts=fixed or [r.choice(ET) for _ in range(3)]
    return "%s@interface %s { %s }"%(TA,name," ".join("%s %s() default %s;"%(t,e,DF.get(t,"{ }")) for t,e in zip(ts,"vus")))
def G(r):
    c=lambda *a: r.choice(a); n=[100]
    def val(t):
        if t in("int","long","short","byte"): return c("1","5","200","70000","-1","'a'" if t=="int" else "3","Integer.MAX_VALUE" if t in("int","long") else "2","Integer.MIN_VALUE * 2" if t=="int" else "4","P.k","P.k + 1")
        return {"char":c("'a'","'\\uffff'","65"),"double":c("1","1.5","2L"),"float":"1","boolean":c("true","1 > 2"),"String":c('"a"','"b" + 1',"java.io.File.separator","O2.S"),"E":c("E.X","E.k"),"Integer":"1","Object":"null"}[t]
    gt=c("int","int","String","boolean","long","char","E","byte","double")
    EL={"int":["int","int","long","int[]","double","float","byte","char"],"String":["String","java.lang.String","String[]"],"boolean":["boolean"],"long":["long","double","float"],"char":["char","int","long","int[]"],"E":["E","E","E[]"],"byte":["byte","int","short","long","byte[]"],"double":["double"]}
    def ety(): return [r.choice(EL[gt]) if r.random()<.85 else r.choice(ET),r.choice(ET),r.choice(EL[gt]) if r.random()<.5 else r.choice(ET)]
    e0=ety()
    GV={"int":"1","long":"1L","byte":"5","char":"'c'","short":"5","double":"1.5","float":"1","boolean":"true","String":'"a"',"java.lang.String":'"b"',"int[]":"{ 1, 2 }","String[]":'{ "a", "b" + 1 }',"byte[]":"5","E":"(E.X)","E[]":"{ E.X, E.k }","Class<?>":"C.class","N":"@N","N[]":"{ @N, @N }","E2":"E2.k"}
    def decl(final=.8,var=True):
        t=gt if r.random()<.5 else c("int","int","int","long","byte","short","char","double","float","boolean","String","String","E","Integer","Object")
        f="final " if r.random()<final else ""
        if var and r.random()<.15: return f+"var k = %s;"%c("1","\"a\"","1L","new C()","'a'","true","new C() { }")
        return f+"%s k = %s;"%(t,val(t))
    typ=r.random()<.3
    def T(st):
        t=gt if r.random()<.5 else c("int","int","long","String","char","boolean","E","byte"); f=c("static final","static final","static final","static","final")
        return st+c("class T { %s %s k = %s; }"%(f,t,val(t)),"class T { %s %s X = %s; }"%(f,t,val(t)),"class T extends P { }","class T extends PS { }","class T extends Out { }","class T { static class S { static final %s k = %s; } }"%(t,val(t))) if r.random()<.8 else "enum T { X, k }"
    def tv(): return "<T extends %s>"%c("P","E","E","PS","Out","E2","PB")
    X=("T.k","T.k","T.X","T.S.k") if typ else ("k",)
    def one():
        x=c(*X)
        if r.random()<.75:
            o={"int":["1 + #","# + 1","-#","~#","(int) #","# / 2","1 / #","# << 2","true ? # : 1","# % 3","# == 1 ? 1 : 2","(@An(v = #) int) 3"],"String":['"" + #',"# + 1","(String) #",'true ? # : "a"'],"boolean":["!#","# && true","# == true","true ? # : false"],"long":["1 + #","-#","(long) #"],"char":["(char) #","# + 1"],"E":["#"],"byte":["(byte) #","-#","# + 1"],"double":["# + 1","-#"]}[gt]
            return c("#","#","(#)",*o).replace("#",x)
        return c(x,x,x,x,"(%s)"%x,"1 + "+x,x+" + 1","-"+x,"!"+x,"~"+x,"(int) "+x,"(byte) "+x,"(String) "+x,'"" + '+x,x+" == 1","%s ? 1 : 2"%x,"true ? %s : 1"%x,'true ? %s : "a"'%x,x+" / 0",x+" % 3","1 / "+x,"%s << 2"%x,"%s && true"%x,"(@An(v = %s) int) 3"%x,x+" + "+x,"1 > "+x,"E.X","1",'"a"',"C.class","@N(v = %s)"%x,"@N","-5","'a'","1L","2.0","true")
    def value():
        q=r.random()
        return "{ }" if q<.01 else "{ %s }"%", ".join(one() for _ in range(c(1,2))) if q<(.4 if "[]" in e0[0] else .03) else one()
    def els(): 
        e=r.choice(["v","v","v","v","vu","vs","s","vus"]); return ", ".join("%s = %s"%(x,value() if x=="v" or r.random()<.4 else GV[e0["vus".index(x)]]) for x in e)
    def an(): return "@%s(%s)"%(c("An","An","An","An","A.An" if loc=="member" else "An"),els())
    loc=c("top","top","member","member","out","none"); 
    def cls():
        q=r.random()
        return "new %s Q<>() { }"%an() if q<.8 else "new Q<%s C>() { }"%an() if q<.85 else "new %s Q<>(new %s C() { }) { }"%(an(),an())
    def st():
        q=r.random()
        if q<.7:
            a="M.b ? %s : %s"%(cls(),c("null","null","null",cls(),"(%s)"%cls())); s=c("M.f(%s);","M.f(%s);","M.f(%s);","new H(%s);","M.f(M.f(%s));","new G<>(%s);")%a
        elif q<.8: s="M.f((%s));"%cls()
        elif q<.9: s="Object z%d = new %s C() { };"%(num(n),an())
        else: s="Object z%d = (%s String) null;"%(num(n),an())
        return s
    def own(b):
        "in the initializer of var"
        k=c("k","j","j"); D={"k":"j","j":"k"}[k]
        ali=c("","","if (false) { var k = %s; { %%s } }"%c("j","1 + j","(j)","new C1(j)","(int) j","M.f(j)","j.foo","-j","switch (1) { default -> j; }","1","true ? j : 1","new int[] { j }"),"if (false) for (var k : %s) { %%s }"%c("j","new int[] { 1 }","new Object[] { j }"),"M.gg(j, k -> { %s });","M.gg(1, k -> { %s });","if (false) { final int k = j; { %s } }") if k=="j" else ""
        b=ali.replace("%s",b,1) if ali else b
        return "%svar %s = %s;"%(c("","","final "),k,c("switch (1) { default -> { %s yield 1; } }","new C() { void n() { %s } }","new C() { { %s } }","(Runnable) () -> { %s }").replace("%s",b))
    b=st()+(" "+st() if r.random()<.3 else "")
    for _ in range(c(1,1,2,2,3)):
        z=num(n); d=(T("") if typ else decl()) if r.random()<.6 else ""
        if not typ and r.random()<.3: b=own(b); 
        b=d+" "+c("{ %s }","{ %s }","{ %s }","Runnable r%d = () -> { %%s };"%z,"class L%d%s { void n() { %%s } }"%(z,tv() if typ and r.random()<.5 else ""),"class L%d { static void n() { %%s } }"%z,"new C() { %s void n() { %%s } };"%(T("static ") if typ else decl(.9,False)) if r.random()<.5 else "new Out() { void n() { %s } };","Object o%d = switch (1) { default -> { %%s yield 1; } };"%z,"if (M.o instanceof C %s) { %%s }"%c("k","j2"),"for (var k : new int[] { 1 }) { %s }" if r.random()<.5 else "M.gg(1, k -> { %s });").replace("%s",b)
    mt=tv()+" " if typ and r.random()<.6 else ""
    fi=c("static Object z = switch (1) { default -> { %s yield 1; } };","Object z = switch (1) { default -> { %s yield 1; } };")
    m=(fi if not typ and r.random()<.6 else c(mt+"void m() { %s }","static "+mt+"void m() { %s }","{ %s }",mt+"A() { %s }",fi,"static class N0 { "+mt+"void m() { %s } }")).replace("%s",b)
    mem=(T(c("static ","static ","")) if typ else c("static ","static ","")+decl(.9,False)) if r.random()<.85 else ""
    t="class A%s { %s %s %s }"%(c("","","",""," extends D0"," extends Out"," implements java.io.ObjectStreamConstants"),mem,m,anno(r,"An",e0) if loc=="member" else "")
    if loc=="top" or loc=="member" and r.random()<.5: t+=" "+anno(r,"An",e0)
    t+=" class D0 { %s } class Q<Z> { Q() { } Q(Object o) { } } class C { } class C1 { C1(Object o) { } } enum E { X, k; } enum E2 { X, k } class P { static final int k = 1; static class S { static final int k = 2; } } class PS { static final String k = \"p\"; static final byte X = 3; static class S { static final long k = 7; } } class PB { static final boolean k = true, X = false; } class O2 { static final String S = \"o\"; } @interface N { %s v() default %s; }"%((c("static ","")+decl(.9,False)) if r.random()<.3 else "",*c(("int","0"),("String",'""'),("long","0")))
    gen="static <X> X f(X x) { return x; }"; non="static Object f(Object x) { return x; }"; HG="<Z> H(Object z) { }"; HN="H(Object z) { }"
    M=lambda f,h: "\3M.java\nclass M { static boolean b; static Object o; static <X> void gg(X x, java.util.function.Consumer<X> c) { } %s } class G<Z> { G(Object z) { } } class H { %s }"%(f,h)
    o=t; ext=loc in("none","out"); fx=e0; fy=ety()
    U="static final int k = 90; static class T { static final int k = 91; static final E X = E.X; }"; V="static final String k = \"q\"; "+anno(r,"An",fy)
    for w,f,h,u,a in (("w0",gen,HG,"",fx),("wn",non,HN,"",fx),("wA",gen,HG,"",fy),("wB",non,HN,"",fy),("wu",gen,HG,U,fx),("wv",non,HN,U,fx),("wU",gen,HG,V,fx),("wV",non,HN,V,fx)):
        if a is fy and not ext or u and "Out" not in t: continue
        o+="\2%s%s\3Out.java\nclass Out { %s }%s"%(w,M(f,h),u,"\3An.java\n"+anno(r,"An",a) if ext else "")
    return o
def num(n): n[0]+=1; return n[0]
if __name__=="__main__":
    seed,N=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as f:
        for i in range(N): f.write("\1u%d_%d\n"%(seed,i)+G(random.Random(seed*1000003+i)))
