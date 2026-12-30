import sys; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
import time
S={"a?(b)=>(c):d=>":"a ? (b) => (c) : d => ","a?(b):c=>":"a ? (b) : c => ","a?(b)=>c:":"a ? (b) => c : ","a?(b):(c)=>":"a ? (b) : (c) => ","a?(b,c):d=>":"a ? (b, c) : d => "}
T("x.ts").parse("a")
for nm,u in S.items():
  for n in (25,50,100,200,400,800):
    p=T("x.ts"); p.ast_shape="estree"; t=time.process_time()
    try: p.parse("x = "+u*n+"1;"); r="accept"
    except Exception as e: r=type(e).__name__+str(getattr(e,"code",""))
    t=time.process_time()-t; print(tree[-7:],nm,n,round(t,2),r,flush=True)
    if t>30: break
