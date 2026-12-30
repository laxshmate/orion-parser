"""ct.py TREE MODE TEXT: as tb.py, with the errors collected before a syntax error"""
import sys
sys.path.insert(0,sys.argv[1]+"/src")
import orionparser.languages.c.source_map as S
o=S._first_found
def f(found,*k):
    for x in found: print("  F",x[0]+1,x[1].split(":",1)[-1][:110],x[2:])
    return o(found,*k)
S._first_found=f
c=S.analyze_c_unit
A=S._semantic_error_before
def a(error,*k):
    print("ERR",error.offset+1,getattr(error,"message",error),{x:v for x,v in vars(error).items() if x not in("source_text","source","line","column","message","offset")})
    return A(error,*k)
S._semantic_error_before=a
exec(open("tb.py").read())
