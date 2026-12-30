import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.pipeline as P
o=P.CGrammar.after_attributes
def r(self,tok,parser,*a): print("ST",[s.type for s in parser.symstack[-9:]],tok.type,a[:1]); return o(self,tok,parser,*a)
P.CGrammar.after_attributes=r
exec(open("tb.py").read())
