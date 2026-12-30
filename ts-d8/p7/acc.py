"""attack: ordinary code that stays right or nearly right: other line breaks, comments, semicolons, words that are keywords"""
import json,random,sys,re,os
sys.path.insert(0,"/home/user/tsd7-work")
r=random.Random(sys.argv[1]); src=[]
for g in ("ZK","ZL","W7","Y9","YE"):
    for d in ("/home/user/tsd6-work","/home/user/cktsd5","/home/user/tsd5-work","/home/user/tsd7-work"):
        f=f"{d}/cases/{g}.jsonl"
        if os.path.exists(f): src+=[json.loads(l) for l in open(f)]; break
import ast as A
t=A.parse(open("/home/user/wt/tsd7/tools/conformance/check_ts_diag_variants.py").read()); O=[]
for n in t.body:
    if isinstance(n,A.Assign) and n.targets[0].id in("ORDINARY","SHORT"): O+=A.literal_eval(n.value)
W=re.compile(r"\s+|//[^\n]*|/\*.*?\*/|`[^`$]*`|[\w$]+|=>|\.\.\.|\?\.|&&|\|\||\?\?|[<>=!]==?|'[^'\n]*'|\"[^\"\n]*\"|.",re.S)
K="abstract accessor any as asserts async await break case catch class const continue debugger declare default delete do else enum export extends finally for from function get global if implements import in infer instanceof interface intrinsic is keyof let module namespace never new null number object of out override private protected public readonly require return satisfies set static string super switch this throw try type typeof undefined unique using var void while with yield true".split()
S=set(); out=[]
while len(out)<int(sys.argv[2]):
    if r.random()<.5: x={"name":r.choice(["x.ts","x.mts","x.tsx","x.cts"]),"source":" ".join(r.sample(O,r.choice([1,1,2])))}
    else:
        x=r.choice(src)
        if len(x["source"])>1200: continue
    t=W.findall(x["source"]); 
    for _ in range(r.choice([1,1,2,3])):
        i=r.randrange(len(t)); q=r.random()
        if q<.35: 
            ids=[k for k,w in enumerate(t) if re.match(r"[A-Za-z_$]",w)]
            if ids: t[r.choice(ids)]=r.choice(K)
        elif q<.55: t.insert(i,r.choice(["\n","\n"," /*c*/ "," //c\n"]))
        elif q<.7:
            sp=[k for k,w in enumerate(t) if w.isspace()]
            if sp: t[r.choice(sp)]=r.choice(["\n","\n\n","\t","/**/","\u2028"])
        elif q<.8: t.insert(i,";")
        elif q<.9: t.insert(i," "+r.choice(K)+r.choice([" ","\n"]))
        else:
            sp=[k for k,w in enumerate(t) if w in(";",",")]
            if sp: t[r.choice(sp)]=r.choice(["","\n",",",";"])
    s="".join(t)
    if s not in S: S.add(s); out.append({"name":x["name"],"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
