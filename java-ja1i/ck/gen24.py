"""gen24.py SEED N OUT (Maker JA1h): (1) variables whose type comes from random expressions with a variable without a type, asked behind
their declaration; (2) names String / Class / java of all origins as the type of an element, a bound, a constant."""
import random,sys,re
import exl,json,os
POOL=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'pool.json'))); BAD=[e for e,x in POOL if x]
TA='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
LIB=exl.LIB.replace("class B0{","class B0{").replace("static ","static ")
def world(*fs): return "\2w%d"+"".join("\3%s\n%s"%f for f in fs)
def one(r,i):
    exl.R=r; exl.W[0]=0; c=lambda *a:r.choice(a); p=lambda q:r.random()<q
    ty=c("int","int","int","String","long","E","Class<?>","boolean","int[]","String[]","java.lang.String")
    VT={"int":"1","String":'"a"',"long":"5L","boolean":"true","E":"E.X","byte":"3"}
    def final(x):
        b=ty.replace("[]","").replace("java.lang.",""); t=b if b in VT and p(.85) else c(*VT); return "final %s %s = %s;"%(t,x,VT[t])
    reg=[True]; used={"j"}; names=["k","q","r"]
    def val(x):
        v=c("#","#","#","#","#","#","#","#","#","#","#","1 + #","-#","#.x","(#).x","(b ? # : 1) + 1","\"\" + #","(#)","(int) #","!#","1 + (b ? 1 : #)","# + (b ? # : #)","b ? # : 1","# + E.X","(# + 1).x","g(#) + #","(int) # + #","#.k","-(#)").replace("#",x)
        if ty.endswith("[]") and p(.5): v="{ %s }"%c(v,"1, "+v,v+", "+val2(c(*names)),'"a", '+v)
        return v
    val2=lambda x:x
    def leaf():
        a="new @An(v = %s) Q<>() { }"%val(c(*names) if p(.85) else "j")
        a=c("b ? %s : null","b ? %s : null","b ? null : %s","b ? (%s) : null","b ? %s : "+"new @An(v = %s) Q<>() { }"%c(*names)).replace("%s",a)
        return c("M.f(%s);","M.f(%s);","M.f(%s);","new H(%s);","M.f((%s));","new H2<>(%s);")%a
    def decl():
        l=[n for n in names if n not in used]
        if not l: return final("z%d"%r.randrange(10**6))
        x=c(*l); used.add(x); e=lambda:c(*BAD) if p(.6) else c(*POOL)[0] if p(.8) else exl.ex(2)
        k=r.randrange(12)
        if k<6 and not reg[0]: return "%svar %s = %s;"%(c("","","final "),x,e())
        if k<6: return "%svar %s = %s;"%(c("","","final "),x,c(e(),e(),"%s = %s"%(x,e()),"g(%s = %s)"%(x,e()),"(%s = null)"%x,"b ? %s : 1"%x,e()))
        if k<9: return final(x)
        return c("int %s = 3;","Object %s = null;","var %s = 1;","final var %s = 7;")%x
    def body(d):
        s=" ".join(decl() for _ in range(r.randrange(0,3)))
        if d<=0 or p(.3): return s+" "+leaf()+(" "+leaf() if p(.3) else "")
        l=[n for n in names if n not in used]; x=c(*l) if l else "y%d"%r.randrange(10**6); 
        k=r.randrange(9)
        if k==0: used.add(x); return s+" for (var %s : %s) { %s }"%(x,c(*BAD) if p(.8) else c('ia','hl(1)','new int[]{j}'),body(d-1))
        if k==1: used.add(x); return s+" for (var %s = %s;b;) { %s }"%(x,c(*BAD),body(d-1))
        if k<=4:
            used.add(x); q=c("%s -> { @ }","(var %s) -> { @ }","(%s) -> { @ }","(String %s) -> { @ }"); f=c("c1(#, %s);","c2(#, %s);","j.m(%s);","new Cg<>(#, %s);","c2(j, new Cg<>(#, %s));","c2(j, cid(%s));","cid(%s);","c5(%s, #);","nope(#, %s);","c1(#, b ? %s : null);","j.m(() -> %s);","java.util.List.of(#).forEach(%s);","c3(%s);")
            save=reg[0]; reg[0]=False; B=body(d-1); reg[0]=save
            return s+" "+(f.replace("%s",q%x)).replace("#",c("j","1","j","j::m","b ? j : 1","new C(j)","(j)","g(j)","\"a\"","j.x","1 + j",c(*BAD))).replace("@",B)
        if k==5: return s+" { %s }"%body(d-1)
        # a lambda or class of its own may hide
        save=set(used),reg[0]; used.clear(); used.add("j"); w=r.randrange(4); reg[0]=w==1
        b=body(d-1); used.clear(); used.update(save[0]); reg[0]=save[1]
        return s+" "+("new C() { void n() { %s } };","new C() { Object y = switch (1) { default -> { %s yield 1; } }; };","class L%d { void n() { %%s } }"%r.randrange(10**6),"new C() { { %s } };")[w]%b
    b="var j = %s; %s"%(c("j = null","j = 1","g(j = null)","(j = 1).x"),body(3)) if p(.7) else "var j = %s;"%c("switch (1) { default -> { %s yield 1; } }","new C() { Object y = switch (1) { default -> { %s yield 1; } }; }","g(switch (1) { default -> { %s yield j; } })","switch (1) { default -> { %s yield j; } }")%body(3)+(" "+leaf() if p(.5) else "")
    if p(.8): b="if (false) { %s }"%b
    fld=" ".join("static "+final(x) for x in names if p(.8))
    f=c(*["Object z = switch (1) { default -> { %s yield 1; } };"]*6,"void m() { Object z = switch (1) { default -> { %s yield 1; } }; }","Object z = (Runnable) () -> { %s };")
    main="package p; import static p.B0.*; class A { static boolean b; static Object o; static int i; static String s; static int[] ia; static C cc; %s %s } enum E { X } class Z extends A { static final int q = 8; } %s@interface An { %s v(); }"%(fld,f.replace("%s",b),TA,ty)
    g=lambda gen:("M.java","package p; class M { static %sf(%s x) { return x; } } class H { %sH(Object x) { } } class H2<X> { H2(X x) { } }"%(("<X> X ","X",) if gen else ("Object ","Object"))+(("<X> ",) if gen else ("",))).__mod__(()) if 0 else None
    def M(gen): return ("M.java","package p; class M { static %s f(%s x) { return x; } } class H { %s H(Object x) { } } class H2<X> { H2(X x) { } }"%(("<X> X","X","<X>") if gen else ("Object","Object","")))
    L=("B0.java","package p; "+LIB)
    return main+"".join(world(M(k),L)%k for k in (0,1))
def two(r,i):
    c=lambda *a:r.choice(a); p=lambda q:r.random()<q
    nm=c("String","String","Class","java.lang.String","java.lang.Class"); sh=nm.rsplit(".",1)[-1]
    k=r.randrange(8); imp="";mem="";top="";oth=[]
    EN="enum %s { X, k; %%s }"%sh
    KIND=c("enum","enum","enum","ann","class")
    if KIND=="ann": EN="@interface %s { int value() default 1; int k = 1; %%s }"%sh
    if KIND=="class": EN="class %s { static final int X = 1, k = 2; %%s }"%sh
    en=EN%""
    if k==0: mem="static "+en; imp=c("import p.A.%s;","import static p.A.%s;","import p.A.*;","import static p.A.*;")%((sh,) if 0 else ()) if 0 else c("import p.A.%s;"%sh,"import static p.A.%s;"%sh,"import p.A.*;","import static p.A.*;")
    elif k==1: oth=[("%s.java"%sh,"package p; "+en)]
    elif k==2: oth=[("u/%s.java"%sh,"package u; public "+en)]; imp=c("import u.%s;"%sh,"import u.*;")
    elif k==3: oth=[("u/U.java","package u; public class U { public static %s }"%en)]; imp=c("import u.U.%s;"%sh,"import static u.U.%s;"%sh,"import u.U.*;","import static u.U.*;")
    elif k==4: oth=[("PP.java","package p; class PP { static %s }"%en)]; top="PP"
    elif k==5: mem="static class java { static class lang { static %s } }"%en; imp=c("import p.A.java;","")
    elif k==6: oth=[("java.java","package p; class java { static class lang { static %s } }"%en)]
    ext=" extends PP" if top else ""
    S="java.lang.String" if k not in(5,6) else c("java.lang.String","CharSequence")
    V=[("int","1"),("byte","2"),(S,'"s"'),(S,'"s"'),(S,'"s"'),("long","5L"),("boolean","true"),(nm,c("null","%s.X"%nm,'"s"')),(nm,"Zz.S"),(nm,"Zz.S"),("java.lang.Object",'"s"'),("int","Zz.I")]
    def f(x): t,v=c(*V); return "final %s %s = %s;"%(t,x,v)
    ann=c("in","in","other"); el=nm if p(.9) else c("int",S); arr=c("","","[]")
    AN=TA+"@interface An { %s%s v(); }"%(el,arr)
    call=lambda v:c("M.f(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? null : new @An(v = %s) Q<>() { });","new H(b ? new @An(v = %s) Q<>() { } : null);","M.f(new C() == null ? null : new @An({ %s }) Q<>() { });".replace("An({ %s })","An(v = { %s })") if arr else "M.f(b ? (new @An(v = %s) Q<>() { }) : null);")%v
    nmX=c(nm,sh,"U0")
    val=lambda *a:c(*a)
    B=[lambda:"<T extends %s> void m() { class T { static %s static %s } %s }"%(nm,f("X"),f("k"),call(val("T.X","T.k","T.X","(T.X)",'T.X + ""',"(%s) T.X"%nm,"(java.lang.String) T.X","T.class"))),
       lambda:"<U extends %s, T extends U> void m() { class T { static %s } %s }"%(nm,f("X"),call("T.X")),
       lambda:"static %s void m() { %s %s }"%(f("X"),f("X"),call("X")),
       lambda:"static %s void m() { %s %s }"%(f("X"),f("X"),call(c("X","(%s) X"%nm,'"" + X'))),
       lambda:"static class T { static %s } <T extends %s> void m() { %s }"%(f("X"),nm,call("T.X")),
       lambda:"static class T { static %s } void m() { class T { static %s } %s }"%(f("X"),f("X"),call("T.X")),
       lambda:"static class T extends %s { static %s } void m() { class T { static %s } %s }"%(nm,f("k"),f("X"),call(c("T.X","T.k"))),
       lambda:"void m() { class %s { static %s } %s }"%(sh,f("X"),call("%s.X"%sh)),
       lambda:"static class T { static %s } void m() { %s %s }"%(f("X"),"class T { static final java.lang.Class<?> X = null; }",call(c("T.X","%s.X"%sh,"T.class")))]
    b=c(*B)(); inner=""
    if k==0 and KIND=="enum" and p(.4):
        mem="static "+EN%("; void m() { %s %s }"%(f("X"),call("X")))[2:]; mem=mem.replace("X, k;","X, k;"); b=c("","static "+f("Y"))
    place=c("top","top","member"); an=AN if place=="top" else ""
    if place=="member": mem+=" "+AN
    main="package p; %s class A%s { static boolean b; %s %s } class Q<Z> { } class C { } %s"%(imp,ext,mem,b,an)
    if ann=="other" and k in(0,4,5): main=main.replace(AN,""); oth=oth+[("An.java","package p; %s %s"%(imp,AN))]
    if p(.7): oth=oth+[("Zz.java","package p; "+imp+" class Zz { static final int I = 1; static final %s S = %s; }"%(nm,c("null","%s.X"%nm)))]; zz=1
    else: zz=0
    def M(g): return ("M.java","package p; class M { static %s f(%s x) { return x; } } class H { %s H(Object x) { } }"%(("<X> X","X","<X>") if g else ("Object","Object","")))
    ws=[]
    for g in (0,1):
        ws.append([M(g)]+oth)
        if k in(1,6) or not zz: ws.append([M(g)]+([] if k in(1,6) else oth)+[("Zz.java","package p; class Zz { static final int I = 1; static final %s S = %s; }"%(nm,'"s"' if "String" in nm else "null"))])
        if k==4: ws.append([M(g),("PP.java","package p; class PP { }")])
    return main+"".join("\2w%d"%i+"".join("\3%s\n%s"%f for f in w) for i,w in enumerate(ws))
if __name__=="__main__":
    a,N=int(sys.argv[1]),int(sys.argv[2]); which={"a":one,"b":two}[sys.argv[4]]
    with open(sys.argv[3],"w") as f:
        for i in range(N): f.write("\1%s%d_%d\n"%(sys.argv[4],a,i)+which(random.Random(a*1000003+i),i)+"\n")
