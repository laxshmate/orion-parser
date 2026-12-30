"""lp2.py: like lp.py for new Cg<>(.., q -> ..) in a call with an untyped argument: c2 and Cg in many forms"""
import itertools,subprocess,collections
CF="java.util.function.Consumer<%s> f"
C2=["static int c2(Object a, Object b) { return 1; }","static <X> int c2(X a, Cg<X> b) { return 1; }","static <X> int c2(Object a, Cg<X> b) { return 1; }","static int c2(Object a, Cg<String> b) { return 1; }","static <X> X c2(X a, X b) { return a; }","static int c2(int a, Cg<String> b) { return 1; } static int c2(String a, Cg<Integer> b) { return 1; }","static int c2(String a, Cg<?> b) { return 1; } static int c2(C a, Object b) { return 1; }","static <X extends Cg<?>> X c2(Object a, X b) { return b; }","static <X> int c2(Cg<X> a, Cg<X> b) { return 1; }"]
P0=["int","Object","X","Y","C","String"]
CG=[]
for p in P0+["Object...","Runnable"]:
    for e in ("X","Y","String","java.util.List<X>","?","? super X"):
        ty="<Y> " if "Y" in (p,e) else ""
        CG.append("%sCg(%s x, java.util.function.Consumer<%s> f) { }"%(ty,p,e) if p[-1]!="." else "%sCg(java.util.function.Consumer<%s> f, Object... x) { }"%(ty,e))
CG=["%sCg(%s x, %s f) { }"%("<Y> " if "Y" in (p,e) else "",p,e) for p in P0 for e in ("X","Object","Y","String","int","Runnable")]+["Cg(Object a) { }","Cg() { }","Cg(Object a, java.util.function.Consumer<X> f, int k) { }"]
CG+=["Cg(X x, java.util.function.Consumer<X> f) { } Cg(X x, java.util.function.Function<X,X> f) { }","Cg(Object x, Runnable f) { } Cg(Object x, java.util.function.Consumer<X> f) { }","<Y extends X> Cg(Y y, java.util.function.Consumer<? super Y> f) { }","private Cg(X x, java.util.function.Consumer<X> f) { }"]
F={"dia":"c2(j, new Cg<>(1, %s));","diaC":"c2(j, new Cg<>(new C(j), %s));","diacond":"c2(j, new Cg<>(b ? j : 1, %s));","diar":"c2(j::m, new Cg<>(1, %s));","diast":"c2(j, new Cg<>(\"a\", %s));","dianull":"c2(j, new Cg<>(null, %s));","diaown":"c2(j, new Cg<>(j::m, %s));","diaC2":"c2(j, new Cg<>(new C(), %s));"}
o=[]
for n,f in F.items():
    for par in ("(q) ->","(var q) ->"):
        t="package p; import static p.B0.*; class A { static final int q = 1; Object z = switch (1) { default -> { if (false) { var j = j = 1; %s } yield 1; } }; } @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); }"%(f%(par+" { M.f(b ? null : new @An(v = q) Q<>() { }); }"))
        w=[]
        for g in (0,1):
            M="M.java\npackage p; class M { static %s }"%(("<X> X f(X x) { return x; }") if g else "Object f(Object x) { return x; }")
            for a,c2 in enumerate(C2):
                for i,c in enumerate(CG): w.append("w%d.%d.%d\3%s\3B0.java\npackage p; class B0 { static boolean b; %s } class C { int m() { return 1; } int m(Object x) { return 1; } C() { } C(Object o) { } } class Q<X> { } class Cg<X> { %s }"%(g,a,i,M,c2,c))
        for i in range(0,len(w),4): o.append("\1%s|%s~%d\n%s\n\2"%(n,par.replace(" ",""),i,t)+"\2".join(w[i:i+4]))
open("out/lq.b","w").write("".join(o))
subprocess.run(["bash","-c",". ./env.sh; worp run out/lq.b out/lq.o 2>/dev/null"])
A=collections.defaultdict(lambda:collections.defaultdict(set))
for l in open("out/lq.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); n,i=n.split("~"); ok=False
    elif r[0]=="OK": ok=True
    elif ok and r[0]=="N" and r[5][0]=="=" and r[2]=="q": A[n][r[5]].add(w)
for n in A: 
    print(n,{a:len(w) for a,w in A[n].items()}); p=[x for a,x in A[n].items() if "PARAM" in a]
    if p:
        for x in sorted(p[0])[:3]: g,a,i=map(int,x[1:].split(".")); print("    ",C2[a],"|",CG[i])
