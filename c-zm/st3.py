import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.pipeline as P
o=P.CGrammar.act_on_type_name
def r(self,parser): print("AT",[s.type for s in parser.symstack[-8:]],self.pending_chunks); z=o(self,parser); print("after",self.pending_chunks); return z
P.CGrammar.act_on_type_name=r
exec(open("tb.py").read())
