"""ct3.py TREE MODE TEXT WORDS: the frames that report an error with WORDS in it (held ones too)"""
import sys,traceback
sys.path.insert(0,sys.argv[1]+"/src")
import orionparser.graph.c_checks as C
W=sys.argv.pop(4)
k=next(c for c in vars(C).values() if isinstance(c,type) and "reject" in vars(c)); o=k.reject
def r(self,off,msg,*a,**q):
    if W in msg: print("REJ",off,msg[:60],"acting",self.acting,"held",self.held_rejects is not None," < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_stack()[-16:-1])))
    return o(self,off,msg,*a,**q)
k.reject=r
exec(open("tb.py").read())
