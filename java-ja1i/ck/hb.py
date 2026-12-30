S={p.partition("\n")[0]:p.partition("\n")[2] for p in open("out/pk.b").read().split("\1")[1:]}
s,*W=S["y503_2224"].split("\2"); o=[]
AN='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) static @interface An { String v(); }'
for i,mem in enumerate(["static class C { static final int k = 9; }","static class C { }","static final int k = 9;","static class P { static final int k = 8; }",AN,"static void hr(Object o) { }","static void hr(Object o) { } static class C { static final int k = 9; }"]):
    for g in(0,1): o.append("\1c%d.%d\n%s\n\2w0\3Out.java\nclass Out { static final int k = 3; static final String s = \"o\"; static final boolean b = true; Out() { } Out(Object o) { } %s }\3M.java\nclass M { static %s { return x; } } class H { }"%(i,g,s,mem,"<X> X f(X x)" if g else "Object f(Object x)"))
open("out/hb.b","w").write("\n".join(o))
