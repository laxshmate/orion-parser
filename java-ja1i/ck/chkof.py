"""chkof.py BUNDLE...: every type that javac finds for a type name in an accepted world is one that TypeNames.of allows; how often is it exactly that one"""
import sys,gzip,collections,os
sys.argv=[sys.argv[0]]+sys.argv[1:]; sys.path.insert(0,"/home/user/ja1i-work/ck")
fs=sys.argv[1:]; sys.argv=["me.py"]
import me
from orionparser.graph import java_builder as JB
from orionparser.graph.java_typenames import LANG
from orionparser.languages.java.pipeline import JavaPipeline
P=JavaPipeline(); C=collections.Counter(); bad=[]
J={"java.lang."+b for b in LANG}
real=JB._Builder.path_uses
for f in fs:
    f=os.path.abspath(f); S={p.partition("\n")[0]:p.partition("\n")[2].split("\2")[0] for p in open(f,newline="").read().split("\1") if p}
    ans=collections.defaultdict(set); ok=0; acc=set()
    for l in gzip.open(me.oracle(f),"rt",newline="\n"):
        r=l.rstrip("\n").split("\t")
        if r[0]=="#": n,w=r[1].rsplit("@",1); ok=0
        elif r[0]=="OK": ok=1; acc.add(n)
        elif ok and r[0]=="N" and r[4] in("CLASS","ENUM","INTERFACE","ANNOTATION_TYPE","RECORD","TYPE_PARAMETER"): ans[n,int(r[1])].add((r[5],w))
    for n in acc:
        rec={}
        def pu(self,names,places,ctx,mode,access=JB.J.A_READ,parts=None):
            if mode=="type" and access==JB.J.A_TYPE: rec[places[-1][1]]=(".".join(names),self.names.of(".".join(names),ctx.scope))
            return real(self,names,places,ctx,mode,access,parts)
        JB._Builder.path_uses=pu
        B=JB._Builder(S[n],"A.java",P.parse(S[n]))
        try: B.build()
        except Exception as x: C["exc"]+=1; bad.append((n,0,repr(x),"","")); continue
        for k,(nm,o) in rec.items():
            for a,w in ans.get((n,k),()):
                C["asked"]+=1; last=nm.rsplit(".",1)[-1]
                if a[0]=="=":
                    good=any(x.__class__ is not tuple and (a=="=T%d"%x.ast["range"][1] if hasattr(x,"members") else a=="=P%d"%x.ast["range"][0]) for x in o)
                else:
                    full=a[1:]; good=("jdk",full) in o if full in J else ("elsewhere",last) in o
                C["one" if len(o)==1 else "%d possible"%len(o)]+=1
                if not good: C["BAD"]+=1; bad.append((n,k,nm,a,w,[x if x.__class__ is tuple else x.name for x in o]))
print(dict(C))
for b in bad[:12]: print(b); print("   ",S.get(b[0],"")[:900])
