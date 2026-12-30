"""why.py FILE.bad.jsonl : where the false rejections come from"""
import sys,json,collections,traceback,os
from core import *
run=lib("T"); g=run.__globals__; T,E=g["TypeScriptPipeline"],g["SourceSyntaxError"]
C=collections.defaultdict(list)
for l in open(sys.argv[1]):
    a=json.loads(l)
    if a["k"]!="differ-false-reject": continue
    p=T(a["name"]); p.ast_shape="estree"
    try: p.parse(a["source"]); k="ok"
    except E as e:
        f=[x for x in traceback.extract_tb(e.__traceback__) if x.name not in("error","token_error")][-1]; k=(f.filename.split("/")[-1],f.name,f.lineno,str(e).split(":",1)[1][:50] if f.name!="p_error" else "")
    C[k].append((len(a["source"]),a["name"],a["source"]))
for k,v in sorted(C.items(),key=lambda x:-len(x[1])):
    print(len(v),k)
    for q in sorted(v)[:int(sys.argv[2])]: print("     ",q[1],repr(q[2])[:150])
