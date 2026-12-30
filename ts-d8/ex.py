import sys,json,time; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
T("x.ts").parse("a")
for p,u,v in json.load(open("/home/user/tsd8-work/ex.json")):
    for n in (4,8,12,14,16,18):
        q=T("x.ts"); q.ast_shape="estree"; t=time.process_time()
        try: q.parse(p+u*n+"1"+v*n); a="accept"
        except Exception as e: a=getattr(e,"code",type(e).__name__)
        t=time.process_time()-t; print(tree[-6:],p+u+v,n,round(t,2),a,flush=True)
        if t>5: break
