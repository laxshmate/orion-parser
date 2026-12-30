import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.pipeline as P
o=P.CGrammar.undeclared
def r(self,tok,*a): print("ST",[(s.type,getattr(s,'span',None)) for s in self._parser.symstack[-6:]]); return o(self,tok,*a)
P.CGrammar.undeclared=r
exec(open("tb.py").read())
