"""sw.py: switch expressions with a value without a type and typed values of several kinds; all types are in this file"""
import itertools
V={"o":"o","s":"s","i":"i","c":"c","d":"d","one":"1","two":"2L","str":'"a"',"newC":"new C()","newD":"new D()","castO":"(Object) o","castC":"(C) o","castI":"(int) 5L","nul":"null","th":"this","cls":"C.class","arr":"new int[0]","call":"mk()","bx":"bx","cond":"b ? 1 : 2","plus":"i + 1","lng":"l","par":"(o)","paris":"(1)","neg":"-1","neg2":"-i"}
o=[]; n=0
AN='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); }'
def add(name,e,inn="fld"):
    t="package p; class A { static final int q = 1; static boolean b; static Object o; static String s; static int i; static long l; static C c; static D d; static Integer bx; static String mk() { return null; } Object z = switch (1) { default -> { if (false) { var j = j = null; var q = %s; M.f(b ? new @An(v = q) Q<>() { } : null); } yield 1; } }; } class C { } class D extends C { } class Q<Z> { } %s"%(e,AN)
    M=lambda g:"\3M.java\npackage p; class M { static %s { return x; } }"%("<X> X f(X x)" if g else "Object f(Object x)")
    o.append("\1%s\n%s\n\2wn%s\2wg%s\n"%(name,t,M(0),M(1)))
for (a,x),(c,y) in itertools.product(V.items(),V.items()):
    if a==c: continue
    add("r.%s.j.%s"%(a,c),"switch (1) { case 1 -> %s; case 2 -> j; default -> %s; }"%(x,y))
    add("r.%s.%s.j"%(a,c),"switch (1) { case 1 -> %s; case 2 -> %s; default -> j; }"%(x,y))
for a,x in V.items():
    for c,y in V.items():
        if a!=c: add("y.%s.j.%s"%(a,c),"switch (1) { case 1: yield %s; case 2: yield j; default: yield %s; }"%(x,y))
    add("r2.%s"%a,"switch (1) { case 1 -> %s; case 2 -> %s; default -> j; }"%(x,x)); add("y2.%s"%a,"switch (1) { case 1: yield %s; case 2: yield %s; default: yield j; }"%(x,x)); add("y1.%s"%a,"switch (1) { case 1: yield %s; default: yield j; }"%x); add("b.%s"%a,"switch (1) { case 1 -> { yield %s; } default -> j; }"%x); add("nl.%s"%a,"switch (1) { case 1 -> null; case 2 -> %s; default -> j; }"%x)
open("out/sw.b","w").write("".join(o)); print(len(o))
