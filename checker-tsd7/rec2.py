import sys; sys.path.insert(0,"/home/user/wt/cktsd7/src")
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
import orionparser.languages.typescript.reader as R, traceback
o=sys.setrecursionlimit
def s(n): print("  setrecursionlimit",n); o(n)
sys.setrecursionlimit=s
for n in (3000,8000):
    p=T("x.ts"); p.ast_shape="estree"
    try: p.parse("x = "+"a => "*n+"1"); print("ok")
    except RecursionError as e: print(n,"traceback depth",len(traceback.extract_tb(e.__traceback__,limit=None)), sys.getrecursionlimit())
