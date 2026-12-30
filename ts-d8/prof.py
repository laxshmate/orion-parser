import sys,cProfile,pstats; sys.path.insert(0,"/home/user/wt/tsd8/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
p=T(sys.argv[2] if len(sys.argv)>2 else "x.ts"); p.ast_shape="estree"; s=eval(sys.argv[1]); 
def f():
    try: p.parse(s)
    except Exception as e: print(repr(e)[:100])
try: p.parse("a")
except Exception: pass
import threading; pr=cProfile.Profile(); pr.runcall(f); pstats.Stats(pr).sort_stats("tottime").print_stats(12)
