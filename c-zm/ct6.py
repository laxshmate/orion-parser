import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.graph.c_builder as B
k=next(c for c in vars(B).values() if isinstance(c,type) and "check_bitfield" in vars(c)); o=k.check_bitfield
def r(self,width,value,name,*a): print("CB",name,value,self.check_on,a,self.acting); return o(self,width,value,name,*a)
k.check_bitfield=r
exec(open("tb.py").read())
