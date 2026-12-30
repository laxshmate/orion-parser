"""exceptions other than SourceSyntaxError with the default (legacy) shape, and the same acceptance as with estree"""
import sys,itertools,collections; sys.path.insert(0,"/home/user/wt/cktsd7/src")
from gens import gen
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
from orionparser.languages.javascript.pipeline import SourceSyntaxError as E
C=collections.Counter()
for k in "AOTWGIQK":
    for n,s in itertools.islice(gen(k,"legacy"),2500):
        r=[]
        for shape in ("estree",None):
            p=T(n)
            if shape: p.ast_shape=shape
            try: p.parse(s); r.append("ok")
            except E as e: r.append([e.code,e.offset])
            except Exception as e: r.append("EXC "+type(e).__name__)
        C["same" if r[0]==r[1] else "DIFF"]+=1
        if r[0]!=r[1] or "EXC" in str(r): print(k,n,repr(s[:150]),r)
print(dict(C))
