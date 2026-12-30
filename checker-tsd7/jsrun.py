import sys,json,hashlib; tree,out=sys.argv[1:]; sys.path.insert(0,tree+"/src"); sys.setrecursionlimit(20000)
from orionparser.languages.javascript.pipeline import JavaScriptPipeline as A,JavaScriptModulePipeline as M,JavaScriptCommonJSPipeline as C, SourceSyntaxError as E
o=[]
for i,s in enumerate(json.load(open("tmp/js.json"))):
    r=[]
    for c in (lambda:A("script"),M):
        try: p=c(); p.ast_shape="estree"; t=p.parse(s); r.append(["ok",hashlib.md5(json.dumps(t,sort_keys=True,default=str).encode()).hexdigest()[:10]])
        except E as e: r.append(["no",e.offset])
        except Exception as e: r.append(["EXC",type(e).__name__+str(e)[:60]])
    o.append(r)
json.dump(o,open(out,"w"))
