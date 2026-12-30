"""one.py FILE|- [VERS]: lines  NAME python-literal ; all versions"""
import sys,json,subprocess
from core import *
P={}
def srv(v):
    if v not in P: P[v]=subprocess.Popen([sys.executable,W+"/srv.py",v],stdin=-1,stdout=-1,text=True)
    return P[v]
O=None
def ask(v,o): p=srv(v); p.stdin.write(json.dumps(o)+"\n"); p.stdin.flush(); return json.loads(p.stdout.readline())
def judge(n,s,vers=("T",)+OLD):
    global O; O=O or Oracle(); ref=O.ask(n,s); return ref,{v:ask(v,{"name":n,"source":s,"ref":ref}) for v in vers}
def fmt(n,s,vers=("T",)+OLD):
    ref,r=judge(n,s,vers); return f"{n} {s!r}\n   TS={(ref.get('diagnostics') or ['accept'])[:2] if 'crash' not in ref else ref['crash'][:300]} | "+" | ".join(f"{v}={x['v']} {str(x.get('got'))[:60]} {x.get('tree','')[:140]}" for v,x in r.items())
if __name__=="__main__":
    vers=tuple(sys.argv[2].split(",")) if len(sys.argv)>2 else ("T",)+OLD
    for l in (sys.stdin if sys.argv[1]=="-" else open(sys.argv[1])):
        if l.strip(): n,s=l.rstrip("\n").split(" ",1); print(fmt(n,eval(s),vers))
