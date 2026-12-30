import ast,sys; sys.path.insert(0,"/home/user/ja1i-work/mut"); import new_muts as N
p="/home/user/wt/ja1i/tools/conformance/check_java_mutations.py"; s=open(p,encoding="utf-8").read(); L=s.split("\n"); t=ast.parse(s)
drop=set(l.strip() for l in open("/home/user/ja1i-work/mut/drop.txt")) if len(sys.argv)>1 else set()
def lit(x):
    out=[]; parts=x.split("\n"); parts=[q+"\n" for q in parts[:-1]]+([parts[-1]] if parts[-1] else [])
    lines=[repr(q) if "'" in q and '"' not in q else "'"+q.replace("\\","\\\\").replace("'","\\'").replace("\n","\\n")+"'" for q in parts] or ["''"]
    return "\n     ".join(lines)
def entry(n,m,a,b): return '    ("%s", "%s",\n     %s,\n     %s),'%(n,m,lit(a),lit(b))
node=[x for x in t.body if isinstance(x,ast.Assign) and getattr(x.targets[0],"id",0)=="MUTATIONS"][0].value
ed=[]
for e in node.elts:
    n=ast.literal_eval(e.elts[0])
    if n in N.UPD: ed.append((e.lineno-1,e.end_lineno-1,entry(n,*N.UPD[n]) if n not in drop else None))
for a,b,x in sorted(ed,reverse=True): L[a:b+1]=[x] if x else []
s="\n".join(L)
if "java_typenames" not in s.split("MUTATIONS = [")[0]: s=s.replace('"java_untyped", "model")','"java_untyped", "java_types", "java_typenames", "model")')
i=s.index("\n]\n",s.index("MUTATIONS = ["))
new="\n".join(entry(*m) for m in N.NEW if m[0] not in drop)
s=s[:i]+"\n    # [JA1i] what a type as written can be, fields that a type from elsewhere may give, values that are not decided, other calls,\n    # the types of the values of a switch\n"+new+s[i:]
open(p,"w",encoding="utf-8").write(s)
