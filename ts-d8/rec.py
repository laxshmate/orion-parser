import sys; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
import time,traceback
for nm,f in (("[(a@",lambda n:"[(a"*n+"@"),("(a,(b",lambda n:"x = "+"(a, "*n+"b"+")"*n+";"),("T<T<",lambda n:"let a: "+"T<"*n+"b"+">"*n+";"),("type ((",lambda n:"type T = "+"("*n+"b"+")"*n+";"),("a=>",lambda n:"x = "+"a => "*n+"1")):
  for n in map(int,sys.argv[2:]):
    p=T("x.ts"); p.ast_shape="estree"; t=time.process_time()
    try: p.parse(f(n)); r="ok"
    except Exception as e: r=type(e).__name__+" "+str(e)[:90]+" @"+" <- ".join(x.name for x in traceback.extract_tb(e.__traceback__)[-4:])
    print(nm,n,round(time.process_time()-t,2),r,flush=True)
