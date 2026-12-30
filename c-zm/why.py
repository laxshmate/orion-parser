"""why.py TREE MODE TEXT: the line of _semantic_error_before that drops each collected error"""
import sys
sys.path.insert(0,sys.argv[1]+"/src")
import orionparser.languages.c.source_map as S
src=open(S.__file__).read().split("\n"); L=[None]
def tr(fr,ev,arg):
    if fr.f_code.co_name!="_semantic_error_before": return None
    def loc(f,e,a):
        if e=="line":
            t=src[f.f_lineno-1].strip()
            if t.startswith("continue") or t.startswith("found.append"): print("  ",f.f_lineno,t[:90],"|",str(f.f_locals.get("message"))[-70:],f.f_locals.get("acting"))
        return loc
    return loc
import threading; threading.settrace(tr); sys.settrace(tr)
exec(open("tb.py").read())
