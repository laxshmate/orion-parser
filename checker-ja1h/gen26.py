"""gen26.py SEED N OUT (Checker JA1h): element types / bounds / constants whose names are those of java.lang, of all origins (import single, on demand, static, other file, inherited, member, outer class, type variable, own type `java`), real Target imported or written out"""
import random,sys,re
def G(r):
    c=lambda *a:r.choice(a); p=lambda q:r.random()<q
    sh=c("String","String","String","Class","Class","Object","Integer","Enum","Deprecated","annotation","E")
    KIND=c("enum","enum","enum","ann","ann","cls","itf")
    consts=lambda t,v:"%s X = %s, k = %s;"%(t,v,v)
    VT={"int":"1","java.lang.String":'"s"',"long":"5L","boolean":"true","char":"'c'","byte":"1"}
    ct=c(*VT)
    def ty(n):
        return {"enum":"enum %s { X, k; %s }"%(n,c("","static final int y = 1;")),"ann":"@interface %s { int value() default 1; %s }"%(n,consts(ct,VT[ct])),"cls":"class %s { static final %s }"%(n,consts(ct,VT[ct])),"itf":"interface %s { %s }"%(n,consts(ct,VT[ct]))}[KIND]
    pub=lambda t:"public static "+t.replace("static final","public static final") if KIND!="itf" else "public static "+t
    org=c("single","ssingle","demand","sdemand","pkg","inherit","member","outer","u","ujava","ownjava","ownjava","pkgjava","tv","nestedann","none","none")
    jorg=org in("ownjava","pkgjava","ujava","nestedjava")
    q=c("java.lang."+sh,"java.lang."+sh,sh) if jorg else c(sh,sh,sh,"java.lang."+sh if sh!="annotation" and sh!="E" else sh)
    imp=[];mem="";ext="";files=[];anin="";outer=None
    T=ty(sh)
    J='class java { static class lang { static %s static class annotation { @interface Documented { } @interface Foo { } @interface Retention { int value() default 1; } } } }'%T
    if org=="single": mem="static "+T; imp=["import p.A.%s;"%sh]
    elif org=="ssingle": mem="static "+T; imp=["import static p.A.%s;"%sh]
    elif org=="demand": mem="static "+T; imp=["import p.A.*;"]
    elif org=="sdemand": mem="static "+T; imp=["import static p.A.*;"]
    elif org=="pkg": files.append((sh+".java","package p; "+T))
    elif org=="inherit": files.append(("PP.java","package p; class PP { static %s }"%T)); ext=" extends PP"
    elif org=="member": mem="static "+T
    elif org=="outer": outer=T
    elif org=="u": files.append(("u/U.java","package u; public class U { %s }"%pub(T))); imp=[c("import u.U.%s;"%sh,"import static u.U.%s;"%sh,"import u.U.*;","import static u.U.*;")]
    elif org=="ownjava": mem="static "+J; imp=[c("import p.A.java;","import static p.A.java;","import p.A.*;","import static p.A.*;","")]
    elif org=="pkgjava": files.append(("java.java","package p; "+J))
    elif org=="ujava": files.append(("u/java.java","package u; public "+J.replace("static class","public static class").replace("static enum","public static enum").replace("static @","public static @").replace("static interface","public static interface"))); imp=[c("import u.java;","import u.*;")]
    tm=c("full","full","imp","imp","dem","sta") if not jorg else c("imp","imp","dem","sta")
    tgt={"full":"@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE)","imp":"@Target(ElementType.TYPE_USE)","dem":"@Target(ElementType.TYPE_USE)","sta":"@Target(TYPE_USE)"}[tm]
    imp+={"full":[],"imp":["import java.lang.annotation.Target;","import java.lang.annotation.ElementType;"],"dem":["import java.lang.annotation.*;"],"sta":["import java.lang.annotation.Target;","import static java.lang.annotation.ElementType.TYPE_USE;"]}[tm]
    r.shuffle(imp)
    if p(.4): 
        x=c("@java.lang.annotation.Documented","@java.lang.annotation.Foo","@java.lang.Deprecated","@Deprecated","@java.lang.annotation.Retention","@java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.CLASS)") if jorg or p(.0) else c("@java.lang.annotation.Documented","@java.lang.Deprecated","@Deprecated","@java.lang.annotation.Retention(java.lang.annotation.RetentionPolicy.CLASS)")
        tgt=c(tgt+" "+x,x+" "+tgt)
    el=c(q,q,q,q,"int","long","java.lang.String","E","Class<?>","java.lang.Class<?>","String"); arr=c("","","[]")
    if el=="Class" and sh!="Class": el="Class<?>"
    inner=" static class java { static class lang { %s } }"%("enum String { X, k }") if org=="nestedann" and p(.5) else " enum String { X, k }" if org=="nestedann" else ""
    AN="%s @interface An { %s%s v(); %s }"%(tgt,el,arr,inner.replace(" static"," ",1))
    S="java.lang.String" if not jorg else "String"
    V=[("int","1"),("byte","2"),(S,'"s"'),(S,'"s"'),(S,'"s"'),(S,'"s"'),("long","5L"),("boolean","true"),(q,c("null","%s.X"%q,'"s"')),("Object" if sh!="Object" else "java.lang.Object",'"s"'),(q,"Zz.S"),("int","Zz.I"),("var",'"s"'),("var","1"),("E","E.X")]
    def f(x,fld=0):
        t,v=c(*V)
        if fld and t=="var": t,v="int","1"
        return "final %s %s = %s;"%(t,x,v)
    call=lambda v:c("M.f(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? null : new @An(v = %s) Q<>() { });","new H(b ? new @An(v = %s) Q<>() { } : null);","M.f(b ? (new @An(v = { %s }) Q<>() { }) : null);" if arr else "M.f((b ? new @An(v = %s) Q<>() { } : null));","M.f(b ? new @An(v = %s) Q<>() { } : new @An(v = %s) Q<>() { });").replace("%s",v)
    bd=c(q,q,q,"%s & Runnable"%q if KIND=="itf" else q)
    val=lambda *a:c(*a)
    b=c(lambda:"<T extends %s> void m() { class T { static %s static %s } %s }"%(bd,f("X",1),f("k",1),call(val("T.X","T.X","T.k","T.X + T.k",'T.X + ""',"(T.X)","(%s) T.X"%c(q,S)))),
        lambda:"<U extends %s, T extends U> void m() { class T { static %s } %s }"%(bd,f("X",1),call("T.X")),
        lambda:"static class T { static %s } <T extends %s> void m() { %s }"%(f("X",1),bd,call("T.X")),
        lambda:"static %s void m() { %s %s }"%(f("X",1),f("X"),call(val("X","X","(X)",'X + ""',"(%s) X"%c(q,S)))),
        lambda:"static %s void m(final int k) { %s %s }"%(f("X",1),f("X"),call("X")),
        lambda:"static class T { static %s } void m() { class T { static %s } %s }"%(f("X",1),f("X",1),call("T.X")),
        lambda:"static class T extends %s { static %s } void m() { class T { static %s } %s }"%(q,f("k",1),f("X",1),call(c("T.X","T.k"))),
        lambda:"void m() { class %s { static %s } %s }"%(sh,f("X",1),call("%s.X"%sh)),
        lambda:"<%s> void m() { class %s { static %s } %s }"%(sh,sh,f("X",1),call("%s.X"%sh)),
        lambda:"static class T { static %s } void m() { class T { static final int X = 3; } %s }"%(f("X",1),call("T.X")),
        lambda:"void m() { final int %s = 1; class T { static %s } %s }"%(sh,f("X",1),call("%s.X"%sh)))()
    if org=="tv": b="static class In<%s> { %s }"%(sh,b.replace("static class T","class T") if 1 else b)
    if org=="outer":
        body="class O { static %s static class A { static boolean b; %s %s } } "%(outer,b,"")
        place=c("top","member")
        main=body.replace("static class A { static boolean b;","static class A { static boolean b; "+(AN if place=="member" else ""),1)+(AN if place=="top" else "")
    else:
        place=c("top","top","member"); main="class A%s { static boolean b; %s %s %s } %s"%(ext,mem,b,AN if place=="member" else "",AN if place=="top" else "")
    if place=="top" and p(.15) and "p.A.java" not in " ".join(imp): main=main.replace(AN,""); files.append(("An.java","package p; %s %s"%(" ".join(imp),AN)))
    pkg="package p; "; main=pkg+" ".join(imp)+" "+main+" class Q<Z> { Q() { } Q(Object o) { } } "+("" if sh=="E" and org in("pkg",) else "enum E { X, k }" if sh!="E" or org not in("pkg",) else "")
    zz=lambda v:("Zz.java","package p; %s class Zz { static final int I = 1; static final %s S = %s; }"%(" ".join(i for i in imp if "annotation" not in i),q if org not in("inherit","member","outer","tv","nestedann") else "java.lang.String",v)); u="Zz." in main
    ob="java.lang.Object"
    M=lambda g:("M.java","package p; class M { static %s f(%s x) { return x; } } class H { %s H(Object x) { } }"%(("<X> X","X","<X>") if g else ("Object","Object","")))
    ws=[]
    for g in (0,1):
        for v in (("null",'"s"',"%s.X"%q) if u else ("",)):
            ws.append([M(g)]+files+([zz(v)] if u else []))
        if org in("pkg","pkgjava","inherit") : ws.append([M(g)]+([("PP.java","package p; class PP { }")] if org=="inherit" else [])+[x for x in files if x[0]=="An.java"]+([zz('"s"')] if u else []))
    return main+"\n"+"".join("\2w%d"%i+"".join("\3%s\n%s"%f for f in w) for i,w in enumerate(ws))
if __name__=="__main__":
    a,N=int(sys.argv[1]),int(sys.argv[2])
    with open(sys.argv[3],"w") as f:
        for i in range(N): f.write("\1n%d_%d\n%s\n"%(a,i,G(random.Random(a*1000003+i))))
