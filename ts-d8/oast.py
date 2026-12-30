import sys,json; from core import *
o=Oracle()
def s(n):
    if isinstance(n,list): return [s(x) for x in n]
    if isinstance(n,dict): return {k:s(v) for k,v in n.items() if k not in("loc","tokens","comments") and v not in ([],None,False)}
    return n
r=o.ask(sys.argv[1],eval(sys.argv[2])); print(r.get("diagnostics"),json.dumps(s(r.get("ast",{}).get("body"))))
