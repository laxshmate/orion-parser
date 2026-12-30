import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.graph.c_decls as D
o=D.DeclChecks.with_built
def f(self,e,made):
    r=o(self,e,made); print("WB",e.get("type"),[(k[0],k[1][:40],self.start_of(k[2]),self.end_of(k[2])) for k in r]); import traceback; print(" ".join(f.name for f in traceback.extract_stack()[-9:-1])); return r
D.DeclChecks.with_built=f
sys.argv.insert(1,"/home/user/wt/zm")
exec(open("tb.py").read())
