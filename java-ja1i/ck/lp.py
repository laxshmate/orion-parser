"""lp.py: lambda parameters without a type of a call with j::m / inside of new C<>(..): which other files make both answers accepted?"""
B="package p; class B0 { static boolean b; %s } class C { int m() { return 1; } int m(Object x) { return 1; } int m2() { return 1; } C() { } C(Object o) { } } class Q<X> { } class Cg<X> { %s }"
F={"j::m":"c1(j::m, %s);","cond":"c1(j::m, b ? %s : null);","last":"c5(%s, j::m);","list":"java.util.List.of(j::m).forEach(%s);","dia":"c2(j, new Cg<>(1, %s));","diaj":"c2(j, new Cg<>(new C(j), %s));","diacond":"c2(j, new Cg<>(b ? j : 1, %s));","dia1":"c2(j, new Cg<>(%s));","dian":"c2(j, new Cg<>(1, x9 -> c1(1, %s)));"}
MS=["static <X> int c1(X x, java.util.function.Consumer<X> f) { return 1; }","static int c1(Object x, java.util.function.Consumer<String> f) { return 1; }","static int c1(Runnable x, java.util.function.Consumer<String> f) { return 1; }","static <X> int c1(java.util.function.Supplier<X> x, java.util.function.Consumer<X> f) { return 1; }","static <X> int c1(java.util.function.Function<String,X> x, java.util.function.Consumer<X> f) { return 1; }","static int c1(Runnable x, java.util.function.Consumer<String> f) { return 1; } static int c1(java.util.function.Supplier<String> x, java.util.function.Consumer<String> f) { return 1; }","static <X> int c1(X x, java.util.function.Consumer<String> f) { return 1; }"]
CG=["Cg(Object x, java.util.function.Consumer<X> f) { }","Cg(X x, java.util.function.Consumer<X> f) { }","Cg(Object x, java.util.function.Consumer<String> f) { }","Cg(java.util.function.Consumer<X> f) { } Cg(Object o, java.util.function.Consumer<X> f) { }","Cg(java.util.function.Consumer<String> f) { } Cg(int o, java.util.function.Consumer<String> f) { } Cg(C o, java.util.function.Consumer<String> f) { }","<Y> Cg(Y y, java.util.function.Consumer<Y> f) { } <Y> Cg(java.util.function.Consumer<Y> f) { }"]
import re
o=[]
for n,f in F.items():
    for par in ("(q) ->","(var q) ->","q ->"):
        t="package p; import static p.B0.*; class A { static final int q = 1; Object z = switch (1) { default -> { if (false) { var j = j = 1; %s } yield 1; } }; } @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); }"%(f%(par+" { M.f(b ? null : new @An(v = q) Q<>() { }); }"))
        w=[]
        for g in (0,1):
            M="M.java\npackage p; class M { static %s }"%(("<X> X f(X x) { return x; }") if g else "Object f(Object x) { return x; }")
            for m in MS:
                m2=m+" "+re.sub(r"c1\((.*?), (java.util.function.Consumer<\w+> f)\)",r"c5(\2, \1)",m)+" static int c2(Object a, Object b) { return 1; }"
                for c in (CG if "dia" in n else CG[:1]): w.append("w%d.%d.%d\3%s\3B0.java\n%s"%(g,MS.index(m),CG.index(c),M,B%(m2,c)))
        for i in range(0,len(w),4): o.append("\1%s|%s~%d\n%s\n\2"%(n,par.replace(" ",""),i,t)+"\2".join(w[i:i+4]))
open("out/lp.b","w").write("".join(o))
import subprocess,collections
subprocess.run(["bash","-c",". ./env.sh; worp run out/lp.b out/lp.o 2>/dev/null"])
A=collections.defaultdict(lambda:collections.defaultdict(list)); E=collections.Counter()
for l in open("out/lp.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].rsplit("@",1); n=n.split("~")[0]; ok=False
    elif r[0]=="OK": ok=True
    elif r[0]=="REJ": E[n,r[1]]+=1
    elif ok and r[0]=="N" and r[5][0]=="=" and r[2]=="q": A[n][r[5]].append(w)
for n in dict.fromkeys(x.split("\1")[-1].split("~")[0] for x in ()) or sorted({k[0] for k in E}|set(A)): print(n,{a:w[:3]+[len(w)] for a,w in A[n].items()}, "" if len(A[n])>1 else E.most_common(0))
