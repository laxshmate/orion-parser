import re,sys
S={p.partition("\n")[0]:p.partition("\n")[2] for p in open("/home/user/ja1i-work/b/resid.b",newline="").read().split("\1") if p}
TU="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
M=lambda f,g,h:"M.java\nclass M { static boolean b; %s %s } class H { %s } class G<Z> { G(Object z) { } }"%("static <X> X f(X x) { return x; }" if f else "static Object f(Object x) { return x; }","static <X> X f(int i, X x) { return x; }" if g else "static Object f(int i, Object x) { return x; }","<Z> H(Object z) { }" if h else "H(Object z) { }")
o=[]
def add(k,ws):
    n=next(x for x in S if x.endswith("~"+k)); s=S[n].split("\2")[0]
    o.append("\1%s\n%s"%(n,s)+"".join("\2w%d\3%s"%(i,"\3".join(w)) for i,w in enumerate(ws))+"\n")
OUT0="class Out { static final int k = 3; static final String s = \"o\"; static final boolean b = true; Out() { } Out(Object o) { } %s }"
add("y502_2001",[[M(f,g,h),"Out.java\n"+OUT0%(TU+"static @interface An { %s v(); }"%t)] for f in(0,1) for g in(0,1) for h in(0,1) for t in("char","int")])
add("y502_911",[[M(f,g,h),"Out.java\n"+OUT0%""] for f in(0,1) for g in(0,1) for h in(0,1)])
add("u501_776",[[M(f,g,h),"Out.java\nclass Out { static class A { %s } %s }"%(x,x)] for x in[TU+"static @interface An { boolean v(); int u() default 0; short s() default 0; }"] for f in(0,1) for g in(0,1) for h in(0,1)])
add("y501_1515",[[M(f,g,h),"Out.java\n"+OUT0%"static final int j = 4; static class C { static final int j = 9; static final int k = 2; }","An.java\n"+TU+"@interface An { int v() default 0; int u() default 0; }"] for f in(0,1) for g in(0,1) for h in(0,1)])
open("/home/user/ja1i-work/t.b","w",newline="").write("".join(o))
