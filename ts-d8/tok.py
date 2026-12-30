import sys; from core import *
o=Oracle(); P=lib("T").__globals__["TypeScriptPipeline"]
for n,s in [("x.ts",x) for x in ["a.import","(a).import","a`x`.import","a().import","a[0].import","this.import","a.b.import","a!.import","(a).b.import","new (a).super","(a).null","(a).this","a.true","(a).true","new a {}","type T = (a.import)","@a.class class C {}","@a.class interface I {}","f(a.class)","1..class","'s'.class","`x`.class","/x/.class","[].class","{}\n(b).class","x = {}.class","(a, b).class","(a)?.class","function(){}.class","x = function(){}.class","super.class","import.meta.class","(await a).class","((a)).class","(a).x.class","(a)[0].class","f((a).class)"]]+[("x.tsx",x) for x in ["<a b={(c).class}/>","<a b={c.class}/>","<a>{(c).class}</a>","<a>{c.class}</a>","<a>{(c).d}</a>","<a>{(c).d.e}</a>","<a>{c.d}</a>","<a>{c[0].d}</a>","<a>{(c).if}</a>","<a.if/>","<a>{c().d}</a>"]]:
    r=o.ask(n,s)
    if r.get("diagnostics"): print(s,r["diagnostics"]); continue
    p=P(n); p.ast_shape="estree"; t=p.parse(s)
    e=[x["type"] for x in r["ast"]["tokens"]]; g=[x["type"] for x in t["tokens"]]
    print("same" if e==g else "DIFF",repr(s),[(x["value"],a,b) for x,a,b in zip(t["tokens"],e,g) if a!=b] or [ (x["value"],x["type"]) for x in t["tokens"]][-3:-1])
