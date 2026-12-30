import sys
sys.path.insert(0,"/home/user/wt/zm/src")
import orionparser.graph.c_decls as D
o=D.DeclChecks.check_va_arg
def f(self,e):
    print("VA",self.expr_ft(e["arguments"][0]),self.value_ft(e["arguments"][0]),self.ctype.get(self.lookup(e["arguments"][0].get("name")))); return o(self,e)
D.DeclChecks.check_va_arg=f
sys.argv.insert(1,"/home/user/wt/zm")
exec(open("tb.py").read())
