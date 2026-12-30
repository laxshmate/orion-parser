import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser
import orionparser.graph.c_checks as B
k=next(c for c in vars(B).values() if isinstance(c,type) and "note_place" in dir(c)); o=k.note_place
def r(self,e,notes,f):
    print("NP",[(n[0],n[1].get("type"),self.start_of(n[1]),self.end_of(n[1]),self.source[self.start_of(n[1]):self.end_of(n[1])+3],n[2:]) for n in notes if isinstance(n[1],dict)],[n[:1] for n in notes],f); z=o(self,e,notes,f); print("NPR",z); return z
k.note_place=r
exec(open("tb.py").read())
