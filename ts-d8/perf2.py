"""the shapes of the checker's table"""
import sys,time,os,json,resource
from core import *
ver=sys.argv[1]; g=lib(ver).__globals__; T,E=g["TypeScriptPipeline"],g["SourceSyntaxError"]; R=lambda a,n:a*n
S=[("a?(b):c=>",lambda n:"x = "+R("a ? (b) : c => ",n)+"c;",(1000,)),("(a,(b",lambda n:"x = "+R("(a, ",n)+"b"+R(")",n)+";",(2000,)),("async<T>(a=",lambda n:"x = "+R("async<T>(a = ",n)+"b"+R(")",n)+";",(1000,2000)),
("a?(b):T{",lambda n:"x = "+R("a ? (b): T { ",n)+"1"+R("}",n),(1000,2000)),("({[<({[<(",lambda n:"x = "+R("({ [<",n)+"(1)"+R(">1]: a })",n)+";",(12,16,18,40,200)),
("(b):T=>{}",lambda n:"x = "+R("a ? (b): T => { ",n)+"1"+R("} : c",n),(1000,)),("type({a:[",lambda n:"type T = "+R("({ a: [",n)+"b"+R("] }) => c",n),(200,)),("type({a=",lambda n:"type T = "+R("({ a = <",n)+"b"+R(">1 }) => c",n),(12,16,200)),("type([a=",lambda n:"type T = "+R("([a = 1 as ",n)+"b"+R("]) => c",n),(12,16,200)),("type(new({",lambda n:"type T = "+R("new ({ [1 as ",n)+"b"+R("]: a }) => c",n),(12,16,200))]
for f,t in (("x.ts","let a;\nexport {}"),("x.ts","await /a/;\nexport {}")): 
    try: p=T(f); p.ast_shape="estree"; p.parse(t)
    except Exception: pass
want=sys.argv[2:]
for name,f,ns in S:
    if want and name not in want: continue
    row=[]
    for n in ns:
        r,w=os.pipe(); pid=os.fork()
        if not pid:
            resource.setrlimit(resource.RLIMIT_CPU,(90,90)); t=time.process_time()
            try: p=T("x.ts"); p.ast_shape="estree"; p.parse(f(n)); x="accept"
            except E as e: x=[e.code,e.offset]
            except BaseException as e: x=type(e).__name__
            os.write(w,json.dumps([n,x,round(time.process_time()-t,2)]).encode()); os._exit(0)
        os.close(w); d=os.read(r,999); os.close(r); os.waitpid(pid,0); row.append(json.loads(d) if d else [n,"killed"])
        if not d: break
    print(ver,name,row,flush=True)
