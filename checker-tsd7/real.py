import sys,json,time,os; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
D={x["name"]:x["source"] for x in json.load(open(os.environ["ORION_LANG"]+"/cases/ts-compiler.json"))}
L={x["name"]:x["source"] for x in json.load(open(os.environ["ORION_LANG"]+"/cases/ts-lib.json"))}
T("x.ts").parse("let a = 1"); tot=0
S=[(n,D[n]) for n in sorted(D,key=lambda n:-len(D[n])) if n in sys.argv[2:] or len(sys.argv)<3][:14]+([("lib.dom.d.ts",L["lib.dom.d.ts"])] if len(sys.argv)<3 else [])
for n,s in S:
    p=T(n); p.ast_shape="estree"; t=time.process_time(); p.parse(s); t=time.process_time()-t; tot+=t; print(tree[-7:],n,len(s),round(t,2),flush=True)
print(tree[-7:],"total",round(tot,2))
