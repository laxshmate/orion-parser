exec(open("gen25.py").read().split("W=[0]")[0]); o=[]
B0=B0.replace("class C {","class C ")if 0 else B0
X={"clj":"cl(() -> j)","clblk":"cl(() -> { return j; })","cf":"cf(x -> j)","cfx":"cf(x -> x.foo(j))","ce":"ce(() -> j)","cx":"cx(sup(() -> j))","cc2":"cc.cc2(() -> j)","cls":"new Q<>(sup(() -> j)).cls()","clscl":"new Q<>(() -> j, 1).cls()","getClass":"sup(() -> j).getClass()","ar":"ar(() -> j)","sup":"sup(() -> j)","co":"co(() -> j)","supp":"sup(() -> j.x)","clg":"cl(() -> g(j))","clcond":"cl(() -> b ? j : 1)","clm":"cl(j::m)","switch":"cl(() -> switch (1) { default -> j; })","q":"new Q<>(j) { }.cls()","qq":"cl(() -> new Q<>(j))","caa":"ca(sup(() -> j), 1)","condcl":"b ? cl(() -> j) : null","swcl":"switch (1) { default -> cl(() -> j); }","anon":"cl(() -> new C() { Object w = j; })","lst":"java.util.List.of(cl(() -> j)).get(0)","opt":"java.util.Optional.of(1).map(x -> j)","optc":"java.util.Optional.of(1).map(x -> j).get()","supget":"sup(() -> j).x","two":"two(sup(() -> j), 1)","hr":"hr(() -> j)"}
for n,e in X.items():
    for loc in("out","in"):
        for ty in("Class<?>","int","String","Class<?>[]"):
            an=TA+"@interface An { %s v(); }"%ty
            for ft,fv in(("int","1"),("String",'"a"')):
                if loc=="in" and ty in("int","String") and ft!=ty: continue
                t="package p; import static p.B0.*; class A { static final %s q = %s; Object z = switch (1) { default -> { if (false) { var j = j = null; var q = %s; M.f(b ? new @An(v = q) Q<>() { } : null); } yield 1; } }; } %s"%(ft,fv,e,an if loc=="in" else "")
                M=lambda g:"\3M.java\npackage p; class M { static %s f(%s x) { return x; } }\3B0.java\n%s"%(("<X> X","X") if g else ("Object","Object"),)[0:0] if 0 else "\3M.java\npackage p; class M { static %s }\3B0.java\n%s"%("<X> X f(X x) { return x; }" if g else "Object f(Object x) { return x; }",B0)
                A="\3An.java\npackage p; "+an if loc=="out" else ""
                o.append("\1%s.%s.%s.%s\n%s\n\2wn%s\2wg%s\n"%(n,loc,ty,ft,t,M(0)+A,M(1)+A))
open("out/pt.b","w").write("".join(o)); print(len(o))
