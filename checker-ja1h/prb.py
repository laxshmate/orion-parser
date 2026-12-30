"""prb.py SEED N [show]: type or no type of every var / implicit lambda parameter: javac (Pr) against Orion's var.untyped, accepted programs, one world"""
import sys,random,subprocess,collections,re,json
import gen25
from orionparser.graph import java_builder as JB
from orionparser.languages.java.pipeline import JavaPipeline
a,N=int(sys.argv[1]),int(sys.argv[2]); sh=int(sys.argv[3]) if len(sys.argv)>3 else 6
S={}; f="out/prb%d"%a; M="\3M.java\npackage p; class M { static <X> X f(X x) { return x; } }\3B0.java\n"+gen25.B0
i=0
while len(S)<N:
    r=random.Random(a*7919+i); i+=1; gen25.W[0]=0; ex,arg,nx=gen25.mk(r); d=r.choice((1,1,2,2,3)); k=r.randrange(12)
    lam=lambda: r.choice(("q -> { }","(q) -> { }","(var q) -> { }","q -> q","q -> 1","q -> q.x"))
    if k<6: D="var q = %s;"%ex(d)
    elif k<7: D="for (var q : %s) { }"%ex(d)
    elif k<8: D="var r = %s; var q = %s;"%(ex(d),ex(d).replace("j","r"))
    elif k<9: D="var r = %s; %s"%(ex(d),r.choice(("two(r, %s);","fu(%s, r);","r.m(%s);","g(r).m(() -> %s);","for (var q : r) { }","cx(b ? %s : r);","var q = (r = null);","var q = r.x + 1;")).replace("%s",lam()))
    else: D=r.choice(("two(#, %s);","fu(%s, #);","pr(%s, #);","g(#).m(%s);","ca(#, %s);","nope(%s, #);","cx(b ? %s : #);","two(g(#), g(%s));","new C(two(#, %s));","fu(z -> %s, #);","two(#, () -> %s);","two(switch (1) { default -> %s; }, #);","new Q<>(%s, #);","new Q<>(new C(#), %s);","new Q<Object>(#) { }.m(%s);","vv(two(%s, #));","two(#, (java.util.function.Function<String, Object>) %s);","two(#, new Object[] { fu(%s, 1) });","fu(#, 1).m(%s);","two(two(#, 1), sup(() -> %s));")).replace("%s",lam()).replace("#",arg(d))
    b="if (false) { var j = j = null; %s }"%D
    S["p%d"%i]="package p; import static p.B0.*; class A { static int z0; Object z = switch (1) { default -> { %s yield 1; } }; }"%b
open(f+".b","w").write("".join("\1%s\n%s\n\2w%s\n"%(n,s,M) for n,s in S.items()))
subprocess.run(["bash","-c",". ./env.sh; nice -n 3 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp cls8 Pr %s.b %s.p 2>/dev/null"%(f,f)])
P=JavaPipeline(); C=collections.Counter(); shown=collections.Counter()
for l in open(f+".p"):
    n,v,*vs=l.rstrip("\n").split("\t"); n=n.split("@")[0]; C[v.split()[0]]+=1
    if v!="OK": continue
    s=S[n]; B=JB._Builder(s,"A.java",P.parse(s)); g=B.build(); O={}
    for x in B.declared.values(): 
        O[x.ast["nameRange"][0] if "nameRange" in x.ast else x.ast["range"][0]]=x
    for y in vs:
        m=re.match(r"(\d+)(.)",y); p=int(m[1]); w=re.match(r"\w+",s[p:]); o=[x for x in B.declared.values() if x.name==(w and w[0]) and x.ast["range"][0]<=p<x.ast["range"][1]]
        if len(o)!=1: C["?"]+=1; continue
        if o[0].name=="j": continue
        k=(m[2],bool(o[0].untyped),o[0].kind); C[k]+=1
        if k[:2] not in(("E",True),("T",False)):
            shown[k]+=1
            open("out/prb.mis","a").write(json.dumps([a,k[0],k[1],k[2],s[p:p+3],s[s.index("var j"):s.rindex(" yield 1; }")],y,n])+"\n")
import os; os.remove(f+".b"); os.remove(f+".p"); print(dict(C))
