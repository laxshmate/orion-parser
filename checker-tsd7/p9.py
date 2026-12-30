import sys,time; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
R="x"*990; f="f(a);\n"*10000
S={"f(a) let":"await f();\nf(a) let;\n"+f,"a b":"await f();\nx = a b;\n"+f,"g } ":"async function g() { await f() }\n}\n"+f,"a<T> assert":"await a<T>\nassert y\n"+f,"}x10000":"await f();\n}\n"*10000,"/@990/x20":("await /@"+R+"/;\n")*20,"/a@b,/x20":("await /"+"a@b,"*240+"/;\n")*20}
for n in ("x.mts",):
    try: T(n).parse("await /a/")
    except Exception as e: print(e)
for k,s in S.items():
    p=T("x.mts"); p.ast_shape="estree"; t=time.process_time()
    try: p.parse(s); a="accept"
    except Exception as e: a=[e.code,e.offset]
    print(tree[-6:],k,round(time.process_time()-t,2),a,flush=True)
