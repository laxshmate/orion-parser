"""attack: real tests of the compiler with "await" put in at random places"""
import json,random,sys,re
r=random.Random(sys.argv[1]); src=[]
for f in ("cases/MG1.jsonl","cases/MG2.jsonl"): src+=[json.loads(l) for l in open(f)]
import ast as A
t=A.parse(open("/home/user/wt/tsd7/tools/conformance/check_ts_diag_variants.py").read()); O=[]
for n in t.body:
    if isinstance(n,A.Assign) and n.targets[0].id in("ORDINARY","SHORT"): O+=A.literal_eval(n.value)
W=re.compile(r"\s+|//[^\n]*|/\*.*?\*/|`[^`$]*`|[\w$]+|=>|\.\.\.|\?\.|&&|\|\||\?\?|[<>=!]==?|'[^'\n]*'|\"[^\"\n]*\"|.",re.S)
B=["await ","await ","await /x/","await /a.b/g","await /{/","await","(await x)","await\n","await /)/ ","await /'/ ","await `t`","await <T>x "]
S=set(); out=[]
while len(out)<int(sys.argv[2]):
    if r.random()<.25: x={"name":r.choice(["x.mts","x.ts","x.tsx"]),"source":"\n".join(r.sample(O,r.choice([1,2,3])))}
    else:
        x=r.choice(src)
        if len(x["source"])>2500 or ".d." in x["name"]: continue
    t=W.findall(x["source"])
    if not t: continue
    for _ in range(r.choice([1,1,2,2,3,4])):
        i=r.randrange(len(t)); w=t[i]
        if r.random()<.5 and re.match(r"[\w$'\"]",w): t[i]=r.choice(B)+(w if r.random()<.5 else "")
        else: t.insert(i,r.choice(B))
    s=r.choice(["","","export {};\n"])+"".join(t)+r.choice(["","","\nawait /q/;"])
    if s not in S: S.add(s); out.append({"name":x["name"] if r.random()<.5 else "x.mts" if not x["name"].endswith("x") else x["name"],"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
