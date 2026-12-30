"""atk4.py SEED N OUT: several calls of the same method (overloaded in many ways) whose arguments have annotations that one kind of method rejects"""
import sys,random
R=random.Random(int(sys.argv[1])); N=int(sys.argv[2]); out=[]
V={"int":"1","long":"5L","String":'"s"',"boolean":"true","char":"'c'"}
TU="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
def anon(v,q): return "new @An(v = %s) %s() { }"%(v,q)
def arg(names):
    v=R.choice(names); q=R.choice(("Q<>","Q<>","Q<>","Q<>","Q2<>","C"))
    if R.random()<.2: v="%s + 1"%v
    x=anon(v,q); k=R.randrange(9)
    if k<4: s="b ? %s : null"%x
    elif k<6: s="b ? null : %s"%x
    elif k<7: s="b ? %s : %s"%(x,anon(R.choice(names),R.choice((q,q,"Q2<>"))))
    elif k<8: s="(b ? %s : null)"%x
    else: s="b ? %s : (b ? %s : null)"%(x,anon(R.choice(names),q))
    return s
EX=["null","1",'"a"',"5L"]
def call(names,d=0):
    a=[arg(names)]
    if R.random()<.35: a.insert(R.randrange(2),R.choice(EX))
    r=R.random()
    if r<.12: a=["M.f(%s)"%", ".join(a)] if R.random()<.5 else a
    m=R.choice(("M.f","M.f","M.f","M.f","f","new H","M.g"))
    return "%s(%s)"%(m,", ".join(a))
OV=["static <X> X f(X x) { return x; }","static Object f(Object x) { return x; }","static <X> Q<X> f(Q<X> x) { return x; }","static Object f(Q<String> x) { return x; }","static <X> X f(Object x) { return null; }","static <X> Object f(Q2<X> x) { return null; }","static Object f(C x) { return null; }","static <X> X f(int i, X x) { return x; }","static Object f(int i, Object x) { return x; }","static <X> X f(long i, X x) { return x; }","static Object f(Object... x) { return x; }","static <X> X f(X x, X y) { return x; }","static Object f(Object x, Object y) { return x; }","static <X extends Q<?>> X f(X x) { return x; }","static <X> X f(X x, String s) { return x; }","static Object f(Object x, String s) { return x; }"]
for z in range(N):
    fld=[];loc=[]; names=["k","q"]
    for n in names: t,u=R.choice(list(V)),R.choice(list(V)); fld.append("static final %s %s = %s;"%(t,n,V[t])); loc.append("final %s %s = %s;"%(u,n,V[u])) if R.random()<.85 else 0
    el=R.choice(list(V)); st=[]
    for i in range(R.choice((2,2,3,3,4))):
        c=call(names); k=R.randrange(8)
        s="\4%s;\5"%c if k<3 else "\4Object z%d = %s;\5"%(i,c) if k<5 else "\4Runnable r%d = () -> { %s; };\5"%(i,c) if k<6 else "\4if (b) { %s; }\5"%c if k<7 else "\4M.h(%s);\5"%c
        st.append(s)
    own=[o for o in R.sample(OV,R.choice((1,1,2)))]
    ext=R.choice((""," extends P1"," extends P1"))
    M=lambda: "M.java\npackage p; class M { %s static <X> X g(X x) { return x; } static Object h(Object x) { return x; } static <X> X g(int i, X x) { return x; } } class H { %s }"%(" ".join(R.sample(OV,R.choice((1,2,2,3,4)))),R.choice(("H(Object x) { }","<X> H(X x) { }","H(Object x) { } <X> H(int i, X x) { }","H(Object x) { } <X> H(Q<X> x) { }","H(Object... x) { }")))
    src="package p; class A%s { static boolean b; %s %s void m() { %s %s } } class Q<X> { } class Q2<X> extends Q<X> { } class C { } %s@interface An { %s v(); }"%(ext," ".join(fld)," ".join("\4%s\5"%o for o in own)," ".join(loc)," ".join(st),TU,el)
    ws=["\2w%d\3%s%s"%(w,M(),"\3P1.java\npackage p; class P1 { %s }"%R.choice(("","",OV[0],OV[1],"static class M { %s %s }"%(OV[0],"static Object h(Object x) { return x; } static <X> X g(X x) { return x; }"),"static class Q<X> { }")) if ext else "") for w in range(10)]
    out.append("\1c%s_%d\n%s\n%s\n"%(sys.argv[1],z,src,"".join(ws)))
open(sys.argv[3],"w",newline="").write("".join(out))
