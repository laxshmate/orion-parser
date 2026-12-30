"""attack: comments and tokens between the statements of the two readings"""
import json,random,sys
r=random.Random(sys.argv[1]); S=set(); out=[]
RX=["/a,b/","/\\d/","/x/g","/a/","/[a]/","/a b/","/a;b/","/a}b/","/(a)/","/a=b/","/a:b/"]
C=["//","// ","/**/","/*c*/","//c","/* a","//c = ","//c: ","//c } ","// ) ] ","/","/*","*/","//;","//,","//c \n","//@a "]
T=["1","x","T","a;","= 1",": T","}","]",")","{","=","*/","\n","\nx","\nawait x","\n//e","\nlet a = 1;","/*d*/","//f","; b","\u2028y","`t`","'s'","/","=>","function f(){}","class C{}"]
P=["let r = await ","await ","x = await ","f(await ","export const c = await ","if (a) await ","`${await ","const {a = await ","return_(await ","class C { [await ","let r: T = await ","@d(await ","[await "]
E={"f(await ":")","`${await ":"}`","const {a = await ":"} = o","return_(await ":")","class C { [await ":"] = 1 }","@d(await ":") class D {}","[await ":"]"}
while len(out)<int(sys.argv[2]):
    p=r.choice(P); s=r.choice(["","","export {};\n","a;\n","//h\n"])+p+r.choice(RX)+E.get(p,"")*r.choice([1,1,1,0])+r.choice([""," ","\t","\n",";"])+"".join(r.choice(C+T)+r.choice(["",""," "]) for _ in range(r.randint(1,4)))
    if s not in S: S.add(s); out.append({"name":r.choice(["x.mts","x.cts","x.ts","x.tsx"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
