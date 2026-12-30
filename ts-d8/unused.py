import ast,re,glob
R="/home/user/wt/tsd8/src/orionparser/"; files=glob.glob(R+"**/*.py",recursive=True); text={f:open(f).read() for f in files}; alltext="\n".join(text.values())
for f in files:
    if "/typescript/" not in f: continue
    for n in ast.walk(ast.parse(text[f])):
        if isinstance(n,ast.FunctionDef) and not n.name.startswith(("p_","t_","__")) and len(re.findall(rf"\b{n.name}\b",alltext))==1: print(f.split("/")[-1],n.name,n.lineno,n.end_lineno)
    for m in re.finditer(r"^(_?[A-Z_]{3,}) = ",text[f],re.M):
        if len(re.findall(rf"\b{m[1]}\b",alltext))==1: print(f.split("/")[-1],m[1])
