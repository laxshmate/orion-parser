"""dbg.py NAME SOURCE : absent/decisions of the reader and the tokens yacc gets"""
import sys,os
sys.path.insert(0,os.environ.get("TREE","/home/user/wt/tsd8")+"/src")
import orionparser.languages.javascript.pipeline as J
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
src=eval(sys.argv[2]) if sys.argv[2][0] in "\"'" else sys.argv[2]
p=T(sys.argv[1]); p.ast_shape="estree"
d,parts,r=p._read(src); print("diag",d,"parts",parts); print("absent",r.first.absent,"rows",[(x.kind,x.pos,x.end) for x in r.rows]); print({k:v for k,v in r.first.decided().items() if v}, {k:v for k,v in r.again.decided().items() if v})
f=J.token_function
def g(gr,t):
    n=f(gr,t)
    def h():
        k=n(); print(k.type+":"+str(k.value),end="  ") if k is not None else print("$"); return k
    return h
J.token_function=g
try: t=p.parse(src)
except J.SourceSyntaxError as e: print("\nERR",e); sys.exit()
t.pop("tokens",None); t.pop("comments",None)
if len(sys.argv)>3: import json; print(json.dumps(t["body"],default=str)[:int(sys.argv[3])])
