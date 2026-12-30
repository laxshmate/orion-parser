"""expo.py SEED N : random nested units, 12 and 24 levels deep: whose time explodes?"""
import sys,random,time,signal,json
from core import *
r=random.Random(sys.argv[1]); run=lib("T"); g=run.__globals__; T,E=g["TypeScriptPipeline"],g["SourceSyntaxError"]
O=["(","(a, ","(a = ","({ a: ","({ a = ","({ [","([","([a, ","(a: ","(a?: ","(...","async (","async <T>(","<T>(","<T,>(","<a<","a<","f<","f(","f<T>(","a ? ","a ? (b) : ","a ? (b): ","a ? (","a ? (b, ","a => ","(a) => ","(a): ","(a): T => ","() => { ","{ ","x = ","`${","`${(","@a(","@(","new (","new a<","a as (","a as T<","<(","[","[a, ...","class { [","class { a = ","class extends ","function (a = ","async function (a = ","async function* () { await (","await (","await a<","yield (","typeof (","!(","-(","a!(","a?.(","a?.[","a[","...(","({ a(b = ","({ get a() { return ","type T = (","type T = { a: ","type T = [","let a: (","let [a = ","let {a = ","(this: ","(a: typeof b<","a extends b ? ","infer U extends ","(new (","(abstract new (","a is ","{ [a in ","<a b={","<a>{","<a>","<a {...","<a b=<b c={","/*c*/(","if (","for (","for (const a of ","switch (a) { case ","label: (","export default (","namespace N { "]
C={"(":")","[":"]","{":"}","`":"`"}
def close(s):
    st=[]
    i=0
    while i<len(s):
        c=s[i]
        if s.startswith("`${",i): st.append("}`"); i+=3; continue
        if c in "([{": st.append(C[c])
        elif c in ")]}" and st: st.pop()
        i+=1
    return "".join(reversed(st))
M=["",""," : c"," => 1"," => b"," : c => d",">",">()",") => b",": d"," { }",", b","; "," ? 1 : 2","</a>","/>"," = 1",": T => 1",": T"," as T","(","!"]
class TO(Exception): pass
def al(*a): raise TO()
signal.signal(signal.SIGALRM,al)
for f in ("x.ts","x.tsx","x.mts"): 
    try: T(f).parse("a")
    except Exception: pass
hits=0
for i in range(int(sys.argv[2])):
    u="".join(r.choice(O) for _ in range(r.choice([1,1,2,2,3]))); v=close(u); v=r.choice(M)+v if r.random()<.5 else v+r.choice(M)
    if r.random()<.2: v=r.choice(M)+v+r.choice(M)
    f=r.choice(["x.ts","x.ts","x.tsx","x.mts"]); p=r.choice(["x = ","","","type T = ","await 1; x = "]); t=[]
    for n in (10,20,40):
        s=p+u*n+"1"+(v*n if r.random()<.9 else "")+r.choice([";",""]); q=T(f); q.ast_shape="estree"; b=time.process_time(); signal.alarm(8)
        try: q.parse(s); a="accept"
        except E as e: a=[e.code,e.offset]
        except TO: a="TIMEOUT"
        except RecursionError: a="RecursionError"
        except BaseException as e: a="CRASH "+type(e).__name__+str(e)[:80]
        signal.alarm(0); t.append(round(time.process_time()-b,3))
        if a=="TIMEOUT" or t[-1]>1.5: break
    if a=="TIMEOUT" or t[-1]>1 or "CRASH" in a: hits+=1; print(f,n,t,a,repr(p),repr(u),repr(v),flush=True)
print("done",sys.argv[1],i+1,hits)
