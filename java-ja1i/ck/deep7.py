"""deep7.py [form n]: CPU seconds of forms that the changes touch, target against 774be846 and 5f46ecaf"""
import sys,subprocess,os,time
sys.path.insert(0,"/home/user/ckja1g/new6")
P="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); } class Q<X> { Q() { } Q(Object o) { } } class A { static final int k = 1; static boolean b; static <X> X f(X x) { return x; } static Object o; "
U="f(b ? new @An(v = k) Q<>() { } : null); "
def nestvar(n): return P+"Object z = switch (1) { default -> { "+"".join("var v%d = switch (1) { default -> { "%i for i in range(n))+U+"yield 1; } }; "*n+"yield 1; } }; }"
def nestvar_use(n): return P+"Object z = switch (1) { default -> { "+"".join("var v%d = switch (1) { default -> { f(b ? new @An(v = v0) Q<>() { } : null); "%i for i in range(n))+"yield 1; } }; "*n+"yield 1; } }; }"
def manyvar(n): return P+"Object z = switch (1) { default -> { var j = switch (1) { default -> { "+"if (false) { "+"".join("var q%d = %s; "%(i,"q%d"%(i-1) if i else "j") for i in range(n))+"f(b ? new @An(v = q%d) Q<>() { } : null); } yield 1; } }; yield 1; } }; }"%(n-1)
def manylam(n): return P+"Object z = switch (1) { default -> { var j = switch (1) { default -> { "+"".join("m1(x%d -> { "%i for i in range(n))+U+"}); "*n+"yield 1; } }; yield 1; } }; }"
def scopes(n): return P+"void m() { "+"".join("{ final int k%d = 5; "%i for i in range(n))+"f(b ? new @An(v = "+" + ".join("k%d"%i for i in range(n))+") Q<>() { } : null); "+"} "*n+"} }"
def scopes2(n): return P+"void m() { "+"".join("{ final int k%d = 5; "%i for i in range(n))+U*n+"} "*n+"} }"
def vals(n): return P.replace("int v();","int[] v();")+"void m() { final int k = 5; f(b ? new @An(v = { "+", ".join(["k"]*n)+" }) Q<>() { } : null); } }"
def capval(n): return P.replace("class A {","class A extends U {").replace("int v();","int[] v();")+"void m() { final int k = 5; new C() { Object q = new @An(v = { "+", ".join(["k"]*n)+" }) C() { }; }; } }"
def capval2(n): return P.replace("class A {","class A extends U {").replace("int v();","int[] v();")+"void m() { "+"".join("final int k%d = 5; "%i for i in range(n))+"new C() { Object q = new @An(v = { "+", ".join("k%d"%i for i in range(n))+" }) C() { }; }; } }"
def elems(n): return P.replace("int v();"," ".join("int v%d() default 0;"%i for i in range(n)))+"void m() { final int k = 5; "+"".join("f(b ? new @An(v%d = k) Q<>() { } : null); "%i for i in range(n))+"} }"
def fams(n): return P.replace("@interface An { int v(); }","@interface Bn { int v(); }",1)+"void m() { final int k = 5; f("+"b ? new @An(v = k) Q<>() { } : "*n+"null); } }"
def dupnames(n): return "class A { "+"void m() { int x; } "*n+"}"
def dupblocks(n): return "class A { void m() { "+"{ int x; } "*n+"} }"
def bounds2(n): return P+"class P { static final int k = 1; } <T0 extends P"+"".join(", T%d extends T%d"%(i+1,i) for i in range(n))+"> void m() { "+"".join("f(b ? new @An(v = T%d.k) Q<>() { } : null); "%(n-i) for i in range(n))+" } }"
def bounds3(n): return P+"interface P { int k = 1; } <T0 extends P, S0 extends P"+"".join(", T%d extends T%d, S%d extends S%d"%(i+1,i,i+1,i) for i in range(n))+"> void m() { f(b ? new @An(v = T%d.k) Q<>() { } : null); } }"%n
def supersmany(n): return P+"".join("static class B%d %s { %s } "%(i,"extends B%d"%(i-1) if i else "","static final int k = 1;" if not i else "") for i in range(n))+"void m() { "+"".join("f(b ? new @An(v = B%d.k) Q<>() { } : null); "%i for i in range(n))+"} }"
def constchain(n): return P+"".join("static final int c%d = %s; "%(i,"c%d + 1"%(i-1) if i else "1") for i in range(n))+"void m() { final int k = 5; "+"".join("f(b ? new @An(v = c%d + k) Q<>() { } : null); "%i for i in range(n))+"} }"
def bigvalue(n): return P+"void m() { final int k = 5; "+("f(b ? new @An(v = "+" + ".join(["k"]*60)+") Q<>() { } : null); ")*n+"} }"
J=P+"static <Y> Object h(Y y, java.util.function.Consumer<Y> c) { return y; } Object z = switch (1) { default -> { if (false) { var j = j = null; "
def lamu(n): return J+"".join("j.m(x%d -> { "%i for i in range(n))+U+"}); "*n+"} yield 1; } }; }"
def lame(n): return J+"j.m("+"".join("x%d -> j.m("%i for i in range(n))+"1)"+")"*n+"; } yield 1; } }; }"
def diam(n): return J+"var q = h("+"new Q<>("*n+"x -> { "+U+"}"+")"*n+", null); } yield 1; } }; }"
def diaml(n): return J+"var q = "+"new Q<>("*n+"j"+").a(y -> { })"*n+"; } yield 1; } }; }"
def calls(n): return J+"".join("var r%d = f(h(%s, x -> { })); "%(i,"r%d"%(i-1) if i else "j") for i in range(n))+"} yield 1; } }; }"
def plus(n): return J+"".join("var r%d = 1 + ("%i for i in range(1))+" + ".join(["j"]*n)+"); "+U+"} yield 1; } }; }"
def swn(n): return J+"var q = "+"switch (1) { default -> { yield "*n+"j"+"; } }"*n+"; } yield 1; } }; }"
def swl(n): return J+"j.m("+"switch (1) { default -> "*n+"x -> 1"+"; }"*n+"); } yield 1; } }; }"
def condn(n): return J+"var q = "+"b ? "*n+"j"+" : 1"*n+"; } yield 1; } }; }"
def names(n): return J+"var q = j; Object w = new C() { Object y = new @An(v = "+" + ".join(["q"]*n)+") Q<>() { }; }; } yield 1; } }; }"
def lamargs(n): return J+"h(1, "+", ".join("x%d -> { }"%i for i in range(n))+"); } yield 1; } }; }"
import deep3f as deep3
O=dict(cond=1500,thiscalls=1500,boundnames=600,chain_pat=1000,manycalls=2000,manylocals=1000,manynames=2000,nestcond=300,supers=400,args=300,blocks=800)
C=dict(lamu=80,lame=80,diam=80,diaml=80,calls=500,plus=1500,swn=80,swl=80,condn=300,names=300,lamargs=1500,nestvar=100,nestvar_use=100,manyvar=1000,manylam=100,scopes=500,scopes2=500,vals=2000,capval=2000,capval2=1000,elems=1000,fams=2000,dupnames=3000,dupblocks=6000,bounds2=600,bounds3=600,supersmany=300,constchain=800,bigvalue=200)
if len(sys.argv) in (1,2):
    for k,n in {**C,**O}.items():
        if len(sys.argv)==2 and k not in sys.argv[1].split(','): continue
        r=[]
        for t in ("ja1h","ckja1g","ckja1f"):
            for q in (1,2):
                try: x=subprocess.run([sys.executable,__file__,k,str(n*q)],capture_output=True,text=True,timeout=100,env={**os.environ,"CKTREE":"/home/user/wt/"+t}); r.append(x.stdout.strip() or x.stderr.strip()[-60:])
                except subprocess.TimeoutExpired: r.append("TIMEOUT")
        print(k,n,"%s %s | %s %s | %s %s"%tuple(r),flush=True)
else:
    T=os.environ["CKTREE"]; sys.path.insert(0,T+"/src")
    from orionparser.graph.java_builder import build_java_graph; from orionparser.languages.java.pipeline import JavaPipeline
    f=globals().get(sys.argv[1]) if sys.argv[1] in C else getattr(deep3,sys.argv[1]); s=f(int(sys.argv[2])); tree=JavaPipeline().parse(s); a=time.process_time(); g=build_java_graph(s,path="A.java",tree=tree); print("%.2f"%(time.process_time()-a))
