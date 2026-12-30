"""zq.py FILE|- [-t TRIPLE] [-a] [-n]: snippets (one per line), both modes, disagreements only; -a all; -n no old trees"""
from zl import *
import argparse
p=argparse.ArgumentParser(); p.add_argument("f"); p.add_argument("-t",default=T3[0]); p.add_argument("-a",action="store_true"); p.add_argument("-n",action="store_true"); p.add_argument("-s",action="store_true"); p.add_argument("-b",action="store_true"); p.add_argument("-m",default=""); a=p.parse_args()
S=[l.rstrip("\n") for l in (sys.stdin if a.f=="-" else open(a.f))]; S=[l for l in S if l and not l.startswith("##")]
from concurrent.futures import ThreadPoolExecutor
def job(part):
    A=Ask(a.t); out=[]
    for i,l in part:
        for m in("gnu","strict"):
            if a.m and not m.startswith(a.m): continue
            c=cl(l,a.t,m); o=A(l,m); e=pos(c)==pos(o); r=reg=""
            if not e and not a.n:
                v={k:A(l,m,k) for k in TREES}; reg=" ".join("REG"+k for k in v if pos(v[k])==pos(c))
                r="\n     "+" | ".join(k+" "+v[k][:60] for k in v)
            out.append((i,e,reg,"FR" if c=="OK"!=o else "FA" if o=="OK"!=c else "  ",m[:3],l,c,o,r,msg(c)==msg(o)))
    A.stop(); return out
P=list(enumerate(S)); R=[]
with ThreadPoolExecutor(2) as ex:
    for x in ex.map(job,[P[0::2],P[1::2]]): R+=x
R.sort(key=lambda x:(x[0],x[4])); 
for i,e,reg,k,m,l,c,o,r,q in R:
    if e and not a.a: continue
    if a.s: print("=" if e else "X",k,m,reg,l[-150:]); continue
    if a.b: print("=" if e else "X",k,m,",".join(x[3:] for x in reg.split()),l[-120:],"\n        C",c[:58],"| O",o[:58]); continue
    print("=  " if e else "X  ",k,m,reg,l[-230:],"\n     C",c[:110],"\n     O",o[:110],r if not e else "" if q else "  (msg)")
print("agree",sum(x[1] for x in R),"disagree",sum(not x[1] for x in R),"FR",sum(x[3]=="FR" for x in R),"REG",sum(bool(x[2]) for x in R))
