"""mm.py OUTDIR TRIPLES SETS.. [-e K] : the recorded sets with the current tree. OUTDIR/SET_TRIPLE.jsonl (only disagreements + changed), .sum (the two
summary lines), .done; a set with .done is skipped, one in progress goes on from OUTDIR/SET_TRIPLE.part. -e K: every K-th text. 2 workers."""
import argparse
from zl import *
p=argparse.ArgumentParser(); p.add_argument("out"); p.add_argument("t"); p.add_argument("sets",nargs="+"); p.add_argument("-e",type=int,default=1); a=p.parse_args()
D=Path(a.out); D.mkdir(parents=True,exist_ok=True)
SETS=[y for x in a.sets for y in {"S5":S5,"S6":S6,"S7":S7}.get(x,[x])]
def job(q):
    s,t=q; b=D/f"{s}_{t}"; done=Path(f"{b}.done")
    if done.exists(): return
    R=records(s,t); texts=list(dict.fromkeys(k[0] for k in R)); keep=set(texts[::a.e]); part=Path(f"{b}.part"); V={}
    if part.exists():
        for l in open(part):
            try: i,m,o=json.loads(l)
            except ValueError: continue
            V[texts[i],m]=o
    idx={x:i for i,x in enumerate(texts)}; A=Ask(t)
    with open(part,"a",buffering=1) as fh:
        for (x,m) in R:
            if x not in keep or (x,m) in V: continue
            V[x,m]=A(x,m); fh.write(json.dumps([idx[x],m,V[x,m]])+"\n")
    lines=[]; bad=[]
    for m in("gnu","strict"):
        n=eq=r62=reb=ref=r94=nfr=fr=fa=hang=intr=ck=cd=0
        for i,((x,mm),r) in enumerate(R.items()):
            if mm!=m or x not in keep: continue
            o=V[x,m]; n+=1; c=r["c"]; e=pos(o)==pos(c); eq+=e; hang+=o in BAD; intr+=o.startswith(("INTERNAL","Recur"))
            if i%25==0: ck+=1; cd+=pos(cl(x,t,m))!=pos(c)
            if e: continue
            old={"6229":r["a"],"eb8f":r["e"],"efce":r["o"],"94d9":None}
            for k in old:
                if old[k] is None: old[k]=A(x,m,k)
            g={k:pos(v)==pos(c) for k,v in old.items()}
            r62+=g["6229"]; reb+=g["eb8f"]; ref+=g["efce"]; r94+=g["94d9"]; fr+=c=="OK"; nfr+=c=="OK" and any(g.values()); fa+=o=="OK"
            if any(g.values()): cc=clang(tmp(x),t,m); g["ck"]=pos(cc)==pos(c)
            bad.append(dict(s=x,m=m,c=c,o=o,g=g,old=old))
        lines.append(f"{s} {t} {m} n {n} eq {eq} REG62 {r62} REGeb {reb} REGef {ref} REG94 {r94} NEWFR {nfr} FR {fr} FA {fa} int {intr} hang {hang} clangck {ck}/{cd}")
    A.stop(); Path(f"{b}.jsonl").write_text("".join(json.dumps(r)+"\n" for r in bad)); Path(f"{b}.sum").write_text("\n".join(lines)+"\n"); done.touch(); part.unlink()
    print("\n".join(lines),flush=True)
def tmp(x): f=tf(); f.write_text(x.replace("\\n","\n")+"\n"); return f
with ThreadPoolExecutor(2) as ex: list(ex.map(job,[(s,t) for t in a.t.split(",") for s in SETS]))
print("ALLDONE",flush=True)
