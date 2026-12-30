import ast,sys
p="/home/user/wt/tsd8/src/orionparser/languages/typescript/pipeline.py"; src=open(p).read(); T=ast.parse(src); L=src.splitlines()
def pure(st):
    if isinstance(st,ast.Raise): return True
    if isinstance(st,ast.Assign): return all(isinstance(t,ast.Name) for t in st.targets)
    if isinstance(st,(ast.If,)): return all(map(pure,st.body+st.orelse))
    if isinstance(st,ast.For): return all(map(pure,st.body+st.orelse))
    return isinstance(st,(ast.Break,ast.Pass,ast.Continue)) or isinstance(st,ast.Expr) and isinstance(st.value,ast.Constant)
def hasraise(st): return any(isinstance(n,ast.Raise) for n in ast.walk(st))
out=[]
def visit(body):
    for st in body:
        if isinstance(st,ast.If) and not st.orelse and pure(st) and hasraise(st): out.append((st.lineno,st.end_lineno)); continue
        for f in ("body","orelse"): visit(getattr(st,f,[]) if isinstance(getattr(st,f,[]),list) else [])
for c in T.body:
    if isinstance(c,ast.ClassDef):
        for f in c.body:
            if isinstance(f,ast.FunctionDef) and f.name in sys.argv[1:]: visit(f.body)
print(sum(b-a+1 for a,b in out),len(out))
for a,b in out: print(f"--- {a}-{b}"); print("\n".join(L[a-1:min(b,a+3)]))
if "--apply" in sys.argv:
    for a,b in sorted(out,reverse=True): del L[a-1:b]
    s="\n".join(L)+"\n"; compile(s,p,"exec"); open(p,"w").write(s); print("applied")
