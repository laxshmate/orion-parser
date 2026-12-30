import itertools
TU='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) '
V={"int":"1","String":'"a"',"boolean":"true","long":"5L","double":"1.5"}
base=lambda fld,val,el:'class A { static boolean b; %s Object y = new Out() { Object z = switch (1) { default -> { if (false) { var k = k = 1; M.f(b ? new @An(v = %s) Q<>() { } : null); } yield 1; } }; }; } enum E { X } class Q<X> { } %s@interface An { %s v(); }'%(fld,val,TU,el)
P={}
for f,fd in (("nofld",""),("fld","static final int k = 1;")):
    for vn,v in {"par":"(k).x","par1":"(k + 1).x","sel":"k.x","selk":"k.k","cond":"(b ? k : 1) + 1","cond2":"k + (b ? k : k)","plusE":"k + E.X","neg":"-k","str":'"" + k',"plain":"k","mix":'{ "a", (int) k + k }',"arr":"{ k.x, k }","not":"!k"}.items():
        for el in ("int","String","boolean","Class<?>","String[]"):
            if v[0]=="{" and "[" not in el: continue
            P["%s.%s.%s"%(f,vn,el)]=base(fd,v,el)
OUT=["class Out { }"]
for t,v in V.items():
    for b in ("","static final boolean b = true;"):
        for E in ("","static class E { static final %s X = %s; }"%(t,v)):
            for arr in ("","[]"):
                for k in ("static final %s k = %s;"%(t,v),"static class k { static final %s x = %s, k = %s; }"%(t,v,v),"static final %s k = %s; static class k { static final %s x = %s, k = %s; }"%(t,v,t,v,v),"static final K9 k = null; static class K9 { static final %s x = %s; }"%(t,v)):
                    for an in ("",TU+"static @interface An { %s%s v(); }"%(t,arr)):
                        if arr and not an: continue
                        OUT.append("class Out { %s %s %s %s }"%(k,b,E,an))
o=[]
for n,t in P.items():
    ws=["\2w%s%d\3M.java\npackage p; class M { static %s { return x; } }\3Out.java\npackage p; %s"%("ng"[g],i,"<X> X f(X x)" if g else "Object f(Object x)",u) for g in(0,1) for i,u in enumerate(OUT) if not g or i<3]
    for q in range(0,len(ws),4): o.append("\1%s#%d\npackage p; %s\n%s"%(n,q,t,"".join(ws[q:q+4])))
open("out/mn2.b","w").write("\n".join(o)); print(len(P),len(OUT))
