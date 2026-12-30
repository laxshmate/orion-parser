import sys,json,itertools; sys.path.insert(0,"/home/user/wt/tsd8/src")
from gens import gen
from orionparser.languages.typescript.pipeline import TypeScriptPipeline as T
n=0
for g,s in (("OLD1","x"),("AW","9"),("K","9"),("I","9")):
    for name,src in itertools.islice(gen(g,s),int(sys.argv[1])):
        if "await" not in src: continue
        p=T(name)
        try: d,parts,r=p._read(src)
        except Exception: continue
        if d is not None: continue
        for k,a,b in parts:
            if k=="kept" and any(i in r.gaps and r.gaps[i][1] for i in range(a,b)): n+=1; print(g,name,repr(src)[:300],[r.gaps[i] for i in range(a,b) if i in r.gaps][:2],flush=True); break
print(n)
