import sys,json,signal,time; tree=sys.argv[1]; sys.path.insert(0,tree+"/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
def al(*a): raise TimeoutError
signal.signal(signal.SIGALRM,al)
T("x.ts").parse("a")
L=[json.load(open("tmp/hang1.json"))]+[[ "x.ts",s] for s in json.load(open("tmp/hangs.json"))]
for n,s in L:
    p=T(n); p.ast_shape="estree"; signal.alarm(20); t=time.process_time()
    try: p.parse(s); r="accept"
    except TimeoutError: r="TIMEOUT"
    except Exception as e: r=[type(e).__name__,getattr(e,"code",None),getattr(e,"offset",None)]
    signal.alarm(0); print(tree[-7:],n,repr(s[-70:]),r,round(time.process_time()-t,2),flush=True)
