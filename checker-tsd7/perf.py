"""perf.py VER out [names] : CPU seconds for shapes at growing sizes; each in a forked child with a limit of 90 s and what it answered"""
import sys,os,time,json,resource,signal
from core import *
ver=sys.argv[1]; run=lib(ver); T=run.__globals__["TypeScriptPipeline"]; E=run.__globals__["SourceSyntaxError"]
R=lambda a,n:a*n
S={}
def s(name,f,sizes,file="x.ts"): S[name]=(f,sizes,file)
K=(1000,2000,4000,8000)
s("a<b<c",lambda n:"x = "+R("a<",n)+"b;",K); s("a<b<c>",lambda n:"x = "+R("a<",n)+"b"+R(">",n)+"();",K); s("a<b<c>.tsx",lambda n:"x = "+R("a<",n)+"b"+R(">",n)+"();",K,"x.tsx")
s("f(a<b,",lambda n:"x = "+R("f(a<b, ",n)+"1"+R(")",n)+";",K); s("f(a<(b,",lambda n:"x = "+R("f(a<(",n)+"1"+R("))",n)+";",K)
s("(a,(b",lambda n:"x = "+R("(a, ",n)+"b"+R(")",n)+";",K); s("(a,(b =>",lambda n:"x = "+R("(a, ",n)+"b"+R(")",n)+" => 1;",K)
s("(a=(b",lambda n:"x = "+R("(a = ",n)+"b"+R(")",n)+";",K); s("(a=(b =>",lambda n:"x = "+R("(a = ",n)+"b"+R(") => 1",n)+";",K)
s("({a:(",lambda n:"x = "+R("({a: ",n)+"b"+R("})",n)+";",K); s("({a=(",lambda n:"x = "+R("({a = ",n)+"b"+R("})",n)+";",K); s("([(",lambda n:"x = "+R("([",n)+"b"+R("])",n)+";",K); s("([a=(",lambda n:"x = "+R("([a = ",n)+"b"+R("])",n)+";",K)
s("(a?(b:",lambda n:"x = "+R("a ? (b) : ",n)+"c;",K); s("a?(b)=>c:",lambda n:"x = "+R("a ? (b) => (c) : d => ",n)+"c;",K); s("a?(b):c=>",lambda n:"x = "+R("a ? (b) : c => ",n)+"c;",K); s("a?(",lambda n:"x = "+R("a ? (b, ",n)+"1"+R(") : c",n)+";",K)
s("a?(b=(",lambda n:"x = "+R("a ? (b = ",n)+"1"+R(") : c",n)+";",K); s("a?(x):",lambda n:"x = "+R("a ? (x) : (",n)+"1"+R(")",n)+";",K)
s("(): (",lambda n:"type T = "+R("(a: ",n)+"b"+R(") => c",n)+";",K); s("type ((",lambda n:"type T = "+R("(",n)+"b"+R(")",n)+";",K); s("type (a,",lambda n:"type T = "+R("({ a }: ",n)+"b"+R(") => c",n)+";",K); s("type ([",lambda n:"type T = "+R("([",n)+"b"+R("])",n)+";",K); s("type ({",lambda n:"type T = "+R("({ a: ",n)+"b"+R("})",n)+";",K)
s("type cond",lambda n:"type T = "+R("a extends b ? c : ",n)+"d;",K); s("type infer",lambda n:"type T = "+R("a extends (infer U extends ",n)+"d"+R(") ? 1 : 2",n)+";",K); s("infer2",lambda n:"type T = "+R("a extends infer U extends b ? ",n)+"d"+R(" : 2",n)+";",K); s("infer3",lambda n:"type T = a extends "+R("infer U extends ",n)+"d ? 1 : 2;",K)
s("T<T<",lambda n:"let a: "+R("T<",n)+"b"+R(">",n)+";",K); s("T[][]",lambda n:"let a: T"+R("[]",n)+";",(4000,8000,16000,32000)); s("T?",lambda n:"let a: "+R("?",n)+"T;",K)
s("async<",lambda n:"x = "+R("async<T>(a = ",n)+"b"+R(")",n)+";",K); s("<T>(",lambda n:"x = "+R("<T>(a, ",n)+"b"+R(")",n)+";",K); s("<T>(a=",lambda n:"x = "+R("<T>(a = ",n)+"b"+R(")",n)+";",K)
s("`${`",lambda n:"x = "+R("`${",n)+"b"+R("}`",n)+";",K); s("`${`open",lambda n:"x = "+R("`${",n)+"b;",K); s("`${(a,`",lambda n:"x = "+R("`${(a, ",n)+"b"+R(")}`",n)+";",K)
s("[[[",lambda n:"x = "+R("[",n)+R("]",n)+";",K); s("[(a@",lambda n:R("[(a",n)+"@",K); s("{{{",lambda n:R("{",n)+R("}",n),K); s("fn nest",lambda n:R("function f() { ",n)+R("}",n),K); s("=>{",lambda n:"x = "+R("() => { x = ",n)+"1"+R("}",n),K); s("a=>",lambda n:"x = "+R("a => ",n)+"1",K); s("(a)=>",lambda n:"x = "+R("(a) => ",n)+"1",K); s("(a):T=>",lambda n:"x = "+R("(a): T => ",n)+"1",K); s("async a=>",lambda n:"x = "+R("async a => ",n)+"1",K)
s("a+b",lambda n:"x = "+R("a + ",n)+"1",(8000,16000,32000,64000)); s("a**b",lambda n:"x = "+R("a ** ",n)+"1",K); s("-a",lambda n:"x = "+R("- ",n)+"1",K); s("a?.b",lambda n:"x = a"+R("?.b",n),(4000,8000,16000)); s("a?.b!",lambda n:"x = a"+R("?.b!",n),(4000,8000,16000)); s("a!!!",lambda n:"x = a"+R("!",n)+".b",(4000,8000,16000)); s("a()()",lambda n:"x = a"+R("()",n),(4000,8000,16000)); s("a<T>()",lambda n:"x = a"+R("<T>()",n),(4000,8000,16000))
s("if else",lambda n:R("if (a) b; else ",n)+"c;",K); s("if if",lambda n:R("if (a) ",n)+"c;",K); s("a:b:",lambda n:"".join(f"a{i}: " for i in range(n))+"c;",K); s("jsx nest",lambda n:"x = "+R("<a>",n)+R("</a>",n),K,"x.tsx"); s("jsx row",lambda n:"x = "+R("<a/>",n),K,"x.tsx"); s("jsx open",lambda n:"x = "+R("<a>",n),K,"x.tsx"); s("jsx attr",lambda n:"x = "+R("<a b={",n)+"1"+R("}/>",n),K,"x.tsx"); s("jsx <a<",lambda n:"x = "+R("<a ",n),K,"x.tsx"); s("jsx mism",lambda n:"x = "+R("<a><b>",n)+R("</a></b>",n),K,"x.tsx")
s("class nest",lambda n:R("class C { a = ",n)+"1"+R("}",n),K); s("dec",lambda n:R("@a ",n)+"class C {}",K); s("dec(",lambda n:"x = "+R("@a(",n)+"1"+R(") class {}",n),K); s("mods",lambda n:"class C { "+R("public ",n)+"a }",K); s("static mods",lambda n:"class C { "+R("static ",n)+"a }",K); s("abstract mods",lambda n:R("abstract ",n)+"class C {}",K); s("declare mods",lambda n:R("declare ",n)+"x",K); s("export mods",lambda n:R("export ",n)+"x",K); s("async async",lambda n:R("async ",n)+"x",K)
s("await await",lambda n:R("await ",n)+"x; export {}",K,"x.ts"); s("await rx",lambda n:R("await /@ab/;\n",n),(4000,8000,16000),"x.mts"); s("await(",lambda n:R("await (a, ",n)+"1"+R(")",n)+"; export {}",K); s("await dec",lambda n:R("@a() +\nawait /x/;\n",n),(1000,2000,4000),"x.mts"); s("await f err",lambda n:"await f();\nf(a) let;\n"+R("f(a);\n",n),(5000,10000,20000),"x.mts"); s("await f line",lambda n:R("await f();\nx = a;\n",n),(4000,8000,16000),"x.mts"); s("await }",lambda n:"await f();\n}\n"*n,(5000,10000,20000),"x.mts"); s("await late export",lambda n:R("await /x/;\nf(a);\n",n)+"export {}",(2000,4000,8000)); s("await params",lambda n:"await a;\n"+R("function f(@a() b) {}\n",n)+"export {}",(2000,4000,8000)); s("await nested dec",lambda n:"".join(f"class C{i} {{ m(@(await) b) {{}} }}\nawait x;\n" for i in range(n))+"export {}",(500,1000,2000)); s("await arrows",lambda n:R("await (a, b);\n(a, (b)); \n",n)+"export {}",(1000,2000,4000)); s("await arrows2",lambda n:R("await x; f((a, b), (c = (d)));\n",n)+"export {}",(1000,2000,4000))
s("lines",lambda n:R("const a = f(b, c);\n",n),(8000,16000,32000)); s("one line",lambda n:R("const a = f(b, c); ",n),(8000,16000,32000)); s("err last",lambda n:R("const a = f(b, c);\n",n)+")",(8000,16000,32000)); s("many errs",lambda n:R("a b\n",n),(8000,16000,32000)); s("long comment",lambda n:R("/* a */ ",n)+"x",(20000,40000,80000)); s("comment lines",lambda n:R("// a\n",n)+"x )",(20000,40000,80000)); s("unterm /*",lambda n:"x\n/*"+R(" a\n",n),(20000,40000,80000)); s("long str",lambda n:"x = '"+R("\\x41b",n)+"'",(20000,40000,80000)); s("long rx",lambda n:"x = /"+R("(a[b]\\d)",n)+"/",(4000,8000,16000)); s("rx unterm",lambda n:"x = /"+R("(a[b]\\d)",n),(4000,8000,16000)); s("long id",lambda n:"x = "+R("\\u0061b",n),(20000,40000,80000)); s("markers",lambda n:R("<<<<<<< a\nx\n=======\ny\n>>>>>>> b\n",n),(1000,2000,4000)); s("many markers=",lambda n:"<<<<<<< a\n"+R("=======\n",n),(4000,8000,16000)); s("templ long",lambda n:"x = `"+R("${a}b",n)+"`",(4000,8000,16000)); s("nonascii ids",lambda n:R("é𠮷 = ñ;\n",n),(4000,8000,16000)); s("object",lambda n:"x = {"+R("a: 1, ",n)+"}",(8000,16000,32000)); s("switch",lambda n:"switch (a) {"+R("case 1: b;\n",n)+"}",(4000,8000,16000)); s("}}}",lambda n:R("}",n),(8000,16000)); s("(((",lambda n:R("(",n),K); s("<<<",lambda n:"x = "+R("<",n),K); s("<<<tsx",lambda n:"x = "+R("<",n),K,"x.tsx"); s("<a<a ts",lambda n:"x = "+R("<a",n),K); s("import attr",lambda n:R("import a from 'm' with { type: 'x' };\n",n),(2000,4000,8000)); s("dot kw",lambda n:R("a.\nb\n",n),(4000,8000,16000)); s("arrow in par",lambda n:R("(a, b) => { ",n)+R("}",n),K); s("(a,b)=>( ",lambda n:R("(a, b) => (",n)+"1"+R(")",n),K); s("f(a=>",lambda n:R("f((a) => ",n)+"1"+R(")",n),K); s("(a)?",lambda n:R("(a) ? ",n)+"1"+R(" : 2",n),K); s("(a)?(b):",lambda n:"x = "+R("(a) ? (b) : ",n)+"1",K); s("a?(b):(c)=>",lambda n:"x = "+R("a ? (b) : (c) => ",n)+"1",K); s("a?(b):({",lambda n:"x = "+R("a ? (b) : { x: ",n)+"1"+R("}",n),K)
s("a?(b):T{",lambda n:"x = "+R("a ? (b): T { ",n)+"1"+R("}",n),K); s("a ? async(",lambda n:"x = "+R("a ? async (b) : ",n)+"1",K); s("(a: {(",lambda n:"x = "+R("({ a: [",n)+"1"+R("] })",n),K)
want=sys.argv[3:]; out=open(sys.argv[2],"a")
for n in ("x.ts","x.tsx","x.mts"):
    for t in ("let a;\nnamespace N{let await=1}\nexport {}","await /a.b/;\nawait x;\nexport {};"):
        try: p=T(n); p.ast_shape="estree"; p.parse(t)
        except Exception: pass
for name,(f,sizes,file) in S.items():
    if want and name not in want: continue
    row=[]
    for n in sizes[:int(os.environ.get("NS","9"))]:
        src=f(n); r,w=os.pipe(); pid=os.fork()
        if not pid:
            resource.setrlimit(resource.RLIMIT_CPU,(int(os.environ.get("LIM","90")),)*2); resource.setrlimit(resource.RLIMIT_AS,(6<<30,6<<30))
            t=time.process_time()
            try: p=T(file); p.ast_shape="estree"; p.parse(src); a="accept"
            except E as e: a=[e.code,e.offset]
            except BaseException as e: a=type(e).__name__
            os.write(w,json.dumps([round(time.process_time()-t,2),a]).encode()); os._exit(0)
        os.close(w); d=b""
        while (c:=os.read(r,9999)): d+=c
        os.close(r); st=os.waitpid(pid,0)[1]; row.append((n,*(json.loads(d) if d else ["killed",f"status {st}"])))
        if not d or row[-1][1]>40: break
    out.write(json.dumps([name,row])+"\n"); out.flush()
