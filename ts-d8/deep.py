"""deep.py VER N... [-s name] : nested shapes; answer, seconds; one forked child each"""
import sys,os,json,time,resource
from core import *
R=lambda a,n:a*n
S={"[(a@":(lambda n:R("[(a",n)+"@"),"[(a[ closed":(lambda n:"x = "+R("[(a, ",n)+"1"+R(")]",n)),"({a:(":(lambda n:"x = "+R("({a: ",n)+"b"+R("})",n)),"({a:(@":(lambda n:R("({a: ",n)+"@"),
"f(a<(":(lambda n:"x = "+R("f(a<(",n)+"1"+R("))",n)),"f(a<(@":(lambda n:R("f(a<(",n)+"@"),"`${(a,":(lambda n:"x = "+R("`${(a, ",n)+"b"+R(")}`",n)),"`${(a,@":(lambda n:R("`${(a, ",n)+"@"),"`${":(lambda n:"x = "+R("`${",n)+"b"+R("}`",n)),
"a=>":(lambda n:"x = "+R("a => ",n)+"1"),"(a,(":(lambda n:"x = "+R("(a, ",n)+"b"+R(")",n)),"T<T<":(lambda n:"let a: "+R("T<",n)+"b"+R(">",n)),"f(f(":(lambda n:R("f(",n)+"1"+R(")",n)),"((":(lambda n:"x = "+R("(",n)+"b"+R(")",n)),
"[[":(lambda n:"x = "+R("[",n)+R("]",n)),"{{":(lambda n:R("{",n)+R("}",n)),"type((":(lambda n:"type T = "+R("(",n)+"b"+R(")",n)),"fn":(lambda n:R("function f() { ",n)+R("}",n)),"class":(lambda n:R("class C { a = ",n)+"1"+R("}",n)),"()=>{":(lambda n:R("() => { ",n)+R("}",n)),
"async a=>":(lambda n:"x = "+R("async a => ",n)+"1"),"(a)=>":(lambda n:"x = "+R("(a) => ",n)+"1"),"-":(lambda n:"x = "+R("- ",n)+"1"),"a?b:":(lambda n:"x = "+R("a ? b : ",n)+"1"),"if":(lambda n:R("if (a) ",n)+"b"),"let[":(lambda n:"let "+R("[",n)+"a"+R("]",n)+" = b"),"let{":(lambda n:"let "+R("{ a: ",n)+"a"+R("}",n)+" = b"),
"a[":(lambda n:R("a[",n)+"1"+R("]",n)),"new":(lambda n:R("new ",n)+"a"),"a=":(lambda n:R("a = ",n)+"1"),"await(":(lambda n:R("await (a, ",n)+"1"+R(")",n)+"; export {}"),"T cond":(lambda n:"type T = "+R("a extends b ? c : ",n)+"d"),"T{":(lambda n:"type T = "+R("{ a: ",n)+"d"+R("}",n)),"T[":(lambda n:"type T = "+R("[",n)+"d"+R("]",n)),"T(a:)=>":(lambda n:"type T = "+R("(a: ",n)+"d"+R(") => c",n)),
"ns":(lambda n:R("namespace N { ",n)+R("}",n)),"jsx":(lambda n:"x = "+R("<a>",n)+R("</a>",n)),"jsx{":(lambda n:"x = "+R("<a>{",n)+"1"+R("}</a>",n)),"keyof":(lambda n:"type T = "+R("keyof ",n)+"a"),"T`":(lambda n:"type T = "+R("`${",n)+"a"+R("}`",n)),"yield":(lambda n:"function* g() { "+R("yield ",n)+"1 }"),"for":(lambda n:R("for (;;) ",n)+"a"),"(a=":(lambda n:"x = "+R("(a = ",n)+"b"+R(")",n)),"{a(){":(lambda n:"x = "+R("{ a() { x = ",n)+"1"+R("} }",n)),"@(":(lambda n:R("@(",n)+"1"+R(" class {})",n)+" class C {}"),"<T>":(lambda n:"x = "+R("<T>",n)+"a"),"dostmt":(lambda n:R("do ",n)+"a;"+R(" while (b)",n)),"a+(":(lambda n:R("a + (",n)+"b"+R(")",n)),"a<b<":(lambda n:"x = "+R("a<",n)+"b"+R(">",n)+"()"),"switch":(lambda n:R("switch (a) { case ",n)+"1:"+R("}",n))}
if __name__=="__main__":
    a=sys.argv[1:]; ver=a[0]; only=None
    if "-s" in a: only=a[a.index("-s")+1:]; a=a[:a.index("-s")]
    G=lib(ver)["__globals__"] if 0 else lib(ver).__globals__; T,E=G["TypeScriptPipeline"],G["SourceSyntaxError"]
    for f in ("x.ts","x.tsx"):
        for t in ("let a;\nexport {}","await /a/;\nexport {}"):
            try: p=T(f); p.ast_shape="estree"; p.parse(t)
            except Exception: pass
    for name,f in S.items():
        if only and name not in only: continue
        row=[]
        for n in map(int,a[1:]):
            r,w=os.pipe(); pid=os.fork()
            if not pid:
                resource.setrlimit(resource.RLIMIT_CPU,(60,60)); resource.setrlimit(resource.RLIMIT_AS,(5<<30,5<<30)); t=time.process_time()
                try: p=T("x.tsx" if name.startswith("jsx") else "x.ts"); p.ast_shape="estree"; p.parse(f(n)); x="accept"
                except E as e: x=[e.code,e.offset]
                except BaseException as e: x=type(e).__name__
                os.write(w,json.dumps([x,round(time.process_time()-t,2)]).encode()); os._exit(0)
            os.close(w); d=b""
            while (c:=os.read(r,9999)): d+=c
            os.close(r); st=os.waitpid(pid,0)[1]; row.append(json.loads(d) if d else ["killed",st])
        print(ver,name,row,flush=True)
