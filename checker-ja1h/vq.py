import subprocess
F="java.util.function."
MS={"fu":"static <X,Y> Y fu(%sFunction<X,Y> f, X x) { return null; }"%F,"consX":"static <X> int fu(%sConsumer<X> f, X x) { return 1; }"%F,"consS":"static int fu(%sConsumer<String> f, Object x) { return 1; }"%F,"consI":"static int fu(%sConsumer<Integer> f, int x) { return 1; }"%F,"objobj":"static int fu(Object f, Object x) { return 1; }","xx":"static <X> int fu(X f, X x) { return 1; }","run":"static int fu(Runnable f, Object x) { return 1; }","one":"static int fu(Object x) { return 1; }","ovl":"static int fu(%sConsumer<String> f, int x) { return 1; } static int fu(%sConsumer<Integer> f, String x) { return 1; }"%(F,F),"ovl2":"static int fu(%sConsumer<String> f, Object x) { return 1; } static int fu(%sFunction<String,String> f, Object x) { return 1; }"%(F,F),"none":"static int fz() { return 1; }","wild":"static int fu(%sConsumer<?> f, Object x) { return 1; }"%F,"pred":"static <X> X fu(%sPredicate<X> f, X x) { return null; }"%F,"fx":"static <T extends %sConsumer<String>> int fu(T f, Object x) { return 1; }"%F}
B={"empty":"{ }","null":"{ return null; }","expr":"null","q":"q","call":"hh(q)"}
P=("q ->","(q) ->","(var q) ->")
o=[]
for bn,b in B.items():
    for i,p in enumerate(P):
        for m,d in MS.items():
            o.append("\1%s~%d~%s\nclass A { static Object hh(Object x) { return x; } %s Object z = switch (1) { default -> { if (false) { var j = j = null; fu(%s %s, j); } yield 1; } }; }"%(bn,i,m,d,p,b))
open("out/vq.b","w").write("\n".join(o)); subprocess.run(["bash","-c",". ./env.sh; $ORION_JDK/bin/java $EXP -cp cls8 Pr out/vq.b out/vq.p"])
R={}
for l in open("out/vq.p"):
    n,v,*x=l.rstrip("\n").split("\t"); b,i,m=n.rstrip("@").split("~"); R[b,m,i]=(v.split("@")[0] if v!="OK" else "")+" "+"/".join(y.lstrip("0123456789")[:20] for y in x[1:])
for b in B:
    for m in MS: print(b.ljust(6),m.ljust(7),[R[b,m,str(i)] for i in range(3)])
