import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.languages.c.pipeline as P
K=next(c for c in vars(P).values() if isinstance(c,type) and "declarators_in_progress" in vars(c)); O=K.error
def e(self,pos,msg):
    r=O(self,pos,msg); print("E",pos,msg[:40],[s.type for s in getattr(self,"_parser",None).symstack] if getattr(self,"_parser",None) else None,self.tolerant,getattr(r,"unacted",None)); return r
K.error=e
sys.argv.insert(1,"x"); exec(open("tb.py").read())
