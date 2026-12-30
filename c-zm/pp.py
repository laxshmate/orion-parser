import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.source_map as S, orionparser.graph.c_checks as C
o=S._error_before_preprocessing_error
def r(*a):
    z=o(*a)
    if not getattr(S._ORDERING,"preprocessing",False): print("PP",a[0][-60:],"->",z)
    return z
S._error_before_preprocessing_error=r
k=next(c for c in vars(C).values() if isinstance(c,type) and "reject" in vars(c)); oo=k.reject
def rr(self,off,msg,*a,**q): print("REJ",off,msg[:80]); return oo(self,off,msg,*a,**q)
k.reject=rr
exec(open("tb.py").read())
