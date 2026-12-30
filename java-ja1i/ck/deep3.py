"""deep2.py: long and deep forms of what JA1e added (time, recursion)"""
import sys,time,subprocess
P="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); } class Q<X> { Q() { } Q(Object o) { } } class A { static final int k = 1; static boolean b; static <X> X f(X x) { return x; } "
def args(n): return P+"void m() { final int k = 5; "+"f("*n+"new @An(v = k) Q<>() { }"+")"*n+"; } }"
def condargs(n): return P+"void m() { final int k = 5; "+"f(b ? "*n+"new @An(v = k) Q<>() { }"+" : null)"*n+"; } }"
def cond(n): return P+"void m() { final int k = 5; f("+"b ? new @An(v = k) Q<>() { } : "*n+"null); } }"
def parens(n): return P+"void m() { final int k = 5; f("+"("*n+"new @An(v = k) Q<>() { }"+")"*n+"); } }"
def anon(n): return P+"Object z = "+"new @An(v = k) Q<Object>() { static final int k = 3; Object z = "*n+"null"+"; }"*n+"; }"
def anonargs(n): return P+"void m() { final int k = 5; f("+"new @An(v = k) Q<>("*n+"null"+") { }"*n+"); } }"
def anncast(n): return P+"Object z = (@An(v = "+"(@An(v = "*n+"k"+") int) 3"*n+") String) null; }"
def lamvars(n): return P+"Runnable r = () -> { "+"".join("Q<@An(v = k) String> z%d = null; "%i for i in range(n))+"}; }"
def blocks(n): return P+"void m() { "+"".join("{ final int k%d = 5; "%i for i in range(n))+"f(f(new @An(v = k + k0) Q<Object>() { }));"+" }"*n+" } }"
def manyargs(n): return P+"void m() { final int k = 5; "+"".join("final int k%d = 5; "%i for i in range(n))+"f(f(new @An(v = k) Q<Object>() { })); "*n+" } }"
def swexp(n): return P+"Object z = "+"switch (1) { default -> { final int j = 3; yield f("*n+"new @An(v = k) Q<>() { }"+"); } }"*n+"; }"
def lambdas(n): return P+"Object z = "+"(java.util.function.Supplier<Object>) () -> { Q<@An(v = k) String> y; return "*n+"new @An(v = k) Q<>() { }"+"; }"*n+"; }"

def chain_else(n): return P+"void m() { final int k = 5; f("+"b ? new @An(v = k) Q<>() { } : "*n+"null); } }"
def chain_plain(n): return P+"void m() { final int k = 5; f("+"b ? k : "*n+"null); } }"
def chain_then(n): return P+"void m() { final int k = 5; f("+"b ? "*n+"new @An(v = k) Q<>() { }"+" : new @An(v = k) Q<>() { }"*n+"); } }"
def chain_pat(n): return P+"static Object o; void m() { final int k = 5; f("+"".join("o instanceof String s%d ? new @An(v = k) Q<>() { } : "%i for i in range(n))+"null); } }"
def chain_and(n): return P+"static Object o; void m() { final int k = 5; f("+" && ".join("o instanceof String s%d"%i for i in range(n))+" ? new @An(v = k) Q<>() { } : null); } }"
def nestcond(n): return P+"void m() { final int k = 5; "+"f(b ? new @An(v = k) Q<>("*n+"null"+") { } : null)"*n+"; } }"
def manycalls(n): return P+"void m() { final int k = 5; "+"f(b ? new @An(v = k) Q<>() { } : null); "*n+"} }"
def manylocals(n): return P+"void m() { "+"".join("final int k%d = 5; "%i for i in range(n))+"".join("f(b ? new @An(v = k%d) Q<>() { } : null); "%i for i in range(n))+"} }"
def manynames(n): return P+"void m() { final int k = 5; f(b ? new @An(v = "+" + ".join(["k"]*n)+") Q<>() { } : null); } }"
def bounds(n): return P+"class P { static final int k = 1; } <T0 extends P"+"".join(", T%d extends T%d"%(i+1,i) for i in range(n))+"> void m() { f(b ? new @An(v = T%d.k) Q<>() { } : null); } static class T%d { static final int k = 3; } }"%(n,n)
def boundnames(n): return P+"class P { static final int k = 1; } <T0 extends P"+"".join(", T%d extends T%d"%(i+1,i) for i in range(n))+"> void m() { "+"".join("f(b ? new @An(v = T%d.k) Q<>() { } : null); "%i for i in range(n))+" } }"
def supers(n): return P+"static class B0 { static final int k = 1; } "+"".join("static class B%d extends B%d { } "%(i+1,i) for i in range(n))+"void m() { class T extends B%d { } f(b ? new @An(v = T.k) Q<>() { } : null); } static class T extends B%d { } }"%(n,n)
def elems(n): return P+"@interface W { int[] w(); } void m() { final int k = 5; f(b ? new @An(v = "+"true ? k : "*n+"3) Q<>() { } : null); } }"
def anns(n): return P+"void m() { final int k = 5; f(b ? new @An(v = "+"(@An(v = "*n+"k"+") int) 3"*n+") Q<>() { } : null); } }"
def lamblocks(n): return P+"Object z = switch (1) { default -> { "+"yield (Runnable) () -> { final int k = 4; f(b ? new @An(v = k) Q<>() { } : null); Object y = switch (1) { default -> { "*n+"yield 1;"+" } }; }; } };"[:-6]*0+"yield 1; "+"} }; "*0+"} }; }" if n==0 else P+"void m() { final int k = 5; "+"Runnable r%d = () -> { f(b ? new @An(v = k) Q<>() { } : null); "*0+"".join("Runnable r%d = () -> { final int j%d = 1; f(b ? new @An(v = k + j%d) Q<>() { } : null); "%(i,i,i) for i in range(n))+" }; "*n+"} }"
def thiscalls(n): return P+"A(Object o) { } A() { this("+"b ? new @An(v = k) Q<>() { } : "*n+"null); } }"
C=dict(args=400,condargs=400,cond=1500,parens=400,anon=200,anonargs=300,anncast=400,lamvars=3000,blocks=1000,manyargs=1000,swexp=200,lambdas=300,chain_else=3000,chain_plain=3000,chain_then=600,chain_pat=1000,chain_and=1000,nestcond=300,manycalls=3000,manylocals=2000,manynames=3000,bounds=400,boundnames=600,supers=400,elems=1000,anns=300,lamblocks=300,thiscalls=1500)
if len(sys.argv)==1:
    for k in C:
        for q in (1,2,4):
            t=time.time()
            try: r=subprocess.run([sys.executable,__file__,k,str(C[k]//2*q)],capture_output=True,text=True,timeout=240); print(k,C[k]//2*q,r.stdout.strip()[-200:],r.stderr.strip()[-200:],"exit",r.returncode,flush=True)
            except subprocess.TimeoutExpired: print(k,"TIMEOUT",flush=True)
else:
    import os; sys.path[:0]=[os.environ.get("CKTREE","/home/user/wt/ja1g")+"/src"]
    from orionparser.graph.java_builder import build_java_graph; from orionparser.graph import java_model as J; from orionparser.languages.java.pipeline import JavaPipeline
    s=globals()[sys.argv[1]](int(sys.argv[2])); t=time.time(); tree=JavaPipeline().parse(s); u=time.time(); g=build_java_graph(s,path="A.java",tree=tree); w=time.time(); print(f"parse {u-t:.1f} build {w-u:.1f} nodes {len(g)} invalid {len(J.validate_java_graph(g))}")
