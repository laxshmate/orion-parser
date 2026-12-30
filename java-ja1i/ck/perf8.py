import sys,os,time,subprocess
T=os.environ.get("CKTREE")
if T and len(sys.argv)>1:
    sys.path.insert(0,T+"/src"); sys.setrecursionlimit(1000)
    from orionparser.graph.java_builder import build_java_graph
    from orionparser.languages.java.pipeline import JavaPipeline
    s=open(sys.argv[1]).read(); t=time.process_time()
    try: tr=JavaPipeline().parse(s); p=time.process_time()-t; t=time.process_time(); g=build_java_graph(s,path="A.java",tree=tr); print("%.2f"%(time.process_time()-t),"(parse %.1f)"%p)
    except Exception as e: print("EXC",type(e).__name__,str(e)[:60])
    sys.exit()
AN=" class Q<Z> { } @java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); }"
W=lambda b:"class A { static boolean b; static final int q = 1; static Object f(Object x) { return x; } Object z = switch (1) { default -> { if (false) { var j = j = null; %s } yield 1; } }; }%s"%(b,AN)
U="f(b ? new @An(v = q) Q<>() { } : null);"
def nest(n,a,b,m): return a*n+m+b*n
F={"assign chain":lambda n:W("var q = "+"j = "*n+"1; "+U),
"assign many vars":lambda n:W(" ".join("var v%d = v%d = null;"%(i,i) for i in range(n))+U),
"var chain":lambda n:W("var v0 = j;"+" ".join("var v%d = v%d;"%(i,i-1) for i in range(1,n))+"var q = v%d; "%(n-1)+U),
"var all refs":lambda n:W("var v0 = j;"+" ".join("var v%d = %s;"%(i,"+".join("v%d"%k for k in range(max(0,i-30),i))) for i in range(1,n))+U),
"ternary right":lambda n:W("var q = "+"b ? 1 : "*n+"j; "+U),
"ternary left":lambda n:W("var q = "+nest(n,"b ? ("," ) : 1","j")+"; "+U),
"calls":lambda n:W("var q = "+nest(n,"f(",")","j")+"; "+U),
"calls 2 args":lambda n:W("var q = "+nest(n,"f(1, ",")","1")+"; "+U),
"binary":lambda n:W("var q = "+"1 + "*n+"j; "+U),
"switch nest":lambda n:W("var q = "+nest(n,"switch (1) { default -> ","; }","j").replace("; ;",";")+"; "+U),
"switch nest yield":lambda n:W("var q = "+nest(n,"switch (1) { default: yield ","; }","j")+"; "+U),
"switch two":lambda n:W("var q = "+nest(n,"switch (1) { case 1 -> 1; default -> ","; }","j")+"; "+U),
"lambda nest":lambda n:W(nest(n,"","","".join("f(1, x%d -> "%i for i in range(n))+"j"+")"*n)+"; "+U),
"lambda block nest":lambda n:W("".join("f(j, x%d -> { "%i for i in range(n))+"f(b ? new @An(v = q) Q<>() { } : null); "+"});"*n),
"lambda in lambda value":lambda n:W("var q = "+"".join("f(x%d -> "%i for i in range(n))+"j"+")"*n+"; "+U),
"diamond nest":lambda n:W("f(j, "+"new Q<>("*n+"x -> { "+U+" }"+")"*n+");"),
"var nest":lambda n:W("".join("var a%d = new Q<Object>() { Object y = switch (1) { default -> { "%i for i in range(n))+U+" yield 1; } }; };"*n),
"lambda args wide":lambda n:W("f(j, "+", ".join("x%d -> 1"%i for i in range(n))+"); "+U),
"many lambda vars":lambda n:W(" ".join("f(j, x -> { %s });"%U for i in range(n))),
"switch wide":lambda n:W("var q = switch (1) { "+" ".join("case %d -> j;"%i for i in range(n))+" default -> 1; }; "+U),
"value long":lambda n:W("var r = j; f(b ? new @An(v = "+" + ".join(["r"]*n)+") Q<>() { } : null);"),
"value nested ?":lambda n:W("var r = j; f(b ? new @An(v = "+"(b ? r : 1) + "*n+"1) Q<>() { } : null);"),
"for each nest":lambda n:W("".join("for (var x%d : %s) { "%(i,"j" if not i else "x%d"%(i-1)) for i in range(n))+U+"} "*n)}
X=lambda b,e="":"class A extends Out { static boolean b; static final int q = 1; %s Object f(Object x) { return x; } void m() { %s } }%s"%(e,b,AN)
F.update({"nest blocked long value":lambda n:X("final int q = 2; f(b ? new @An(v = "+" + ".join(["q"]*n*5)+") Q<>() { } : null);"),
"blocked many annotations":lambda n:X("final int q = 2; "+" ".join("f(b ? new @An(v = q) Q<>() { } : null);" for i in range(n))),
"unknown names":lambda n:X("final int q = 2; "+" ".join("f(b ? new @An(v = q + U.x%d) Q<>() { } : null);"%i for i in range(n))),
"unknown var":lambda n:X("final var q = U.a + U.b; "+" ".join("f(b ? new @An(v = q + 1) Q<>() { } : null);" for i in range(n))),
"decided at the end":lambda n:"class A { static boolean b; static final int q = 1; void m() { final int q = 2; %s { final String q = \"\"; M.f(b ? new @An(v = q) Q<>() { } : null); } } }%s"%(" ".join("M.f(b ? new @An(v = q) Q<>() { } : null);" for i in range(n)),AN),
"facts":lambda n:"class A { "+" ".join("static final java.lang.String s%d = \"a\"; static Object o%d = 1;"%(i,i) for i in range(n))+" void m() { f(b ? new @An(v = 1) Q<>() { } : null); } } @interface B { String v(); }"+AN,
"switch typed wide":lambda n:W("Object o = null; int i = 1; var q = switch (1) { "+" ".join("case %d -> i;"%i for i in range(n))+" case 9999 -> j; default -> o; }; "+U),
"nest switch typed":lambda n:W("int i = 1; var q = "+nest(n,"switch (1) { case 1 -> i; default -> ","; }","j")+"; "+U),
"nest var in switch":lambda n:W("int i = 1; "+"".join("var a%d = switch (1) { case 1 -> i; case 2 -> j; default -> { "%k for k in range(n))+U+" yield 1; } };"*n),
"hierarchy":lambda n:W("var q = switch (1) { case 1 -> new C0(); case 2 -> j; default -> new C%d(); }; "%(n-1)+U)+" class C0 { }"+"".join("class C%d extends C%d { }"%(i,i-1) for i in range(1,n)),
"imports":lambda n:"package p; "+" ".join("import p.A.T%d;"%i for i in range(n))+" class A { "+" ".join("static class T%d { }"%i for i in range(n))+"} "+" ".join("@interface N%d { T%d v(); }"%(i,i) for i in range(n))})
if __name__=="__main__":
    for n,f in F.items():
        for k in ((100,400) if "nest" in n or n in("calls","ternary left","calls 2 args","lambda in lambda value") else (500,2000)):
            open("out/pf.java","w").write(f(k)); r=[]
            for t in("ja1i","ckja1h","ckja1g","ckja1e"):
                try: r.append(subprocess.run([sys.executable,__file__,"out/pf.java"],capture_output=True,text=True,timeout=300,env={**os.environ,"CKTREE":"/home/user/wt/"+t}).stdout.strip())
                except subprocess.TimeoutExpired: r.append("TIMEOUT")
            print(n.ljust(24),k,r,flush=True)
