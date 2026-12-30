import re,itertools
out=open("out/_m9.b","w")
def get(b,n): return next(p.partition("\n")[2] for p in open("out/%s.b"%b).read().split("\1") if p.partition("\n")[0]==n).replace("\4","").replace("\5","").split("\2")
s,*w=get("gen18_61","q61_19"); print([x[:3] for x in w]); out.write("\1q61_19\n"+s); i=0
for x in w:
    for g in ("","<Y> "):
        y=x.split("\3",1)[1].replace("class G<Z> { G(Object z)","class G<Z> { %sG(Object z)"%g); out.write("\2w%d\3%s"%(i,y)); i+=1
for n in ("s63_121","s63_1232"):
    s,*w=get("gen19_63",n); print(n,"An in file:", "@interface An" in s,"\n",s[s.index("M.b ?")-5:][:240]); out.write("\1%s\n%s"%(n,s)); i=0
    for x in w[:2]:
        for t,d in (("int","0"),("long","0"),("double","0"),("String",'""'),("byte","0")):
            for u in ("","long"):
                y=x.split("\3",1)[1]; y=y.replace("int v() default 0","%s v() default %s"%(t,d)); y=y.replace("int u()","long u()") if u else y; y=y.replace("int[] w","long[] w") if u else y; out.write("\2w%d\3%s"%(i,y)); i+=1
