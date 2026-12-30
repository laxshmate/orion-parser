"""mutg.py SEED OUT N : real TypeScript tests (all kinds) with 1-4 broken tokens, some cut into a piece, some with await regexps"""
import sys,json,random,re,os
r=random.Random(sys.argv[1]); N=int(sys.argv[3]); L=os.environ["ORION_LANG"]+"/cases/"
P=[x for f in ("ts-conformance","ts-compiler-tests") for x in json.load(open(L+f+".json")) if len(x["source"])<6000]
TK=re.compile(r"\s+|//[^\n]*|/\*.*?\*/|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`[^`]*`|[\w$]+|=>|\?\.|\.\.\.|</|/>|[-+*/&|<>=!?]=?|.",re.S)
V="( ) [ ] { } < > </ /> , ; : . ? ?. ! = => | & + - * / @ # ... ` ${ '' \" ' \\ if else for while do switch case default break return throw try catch finally class extends implements interface enum namespace module declare abstract static public private readonly get set async await yield import export from as satisfies type keyof typeof infer is asserts in of instanceof new void null this super function const let var using delete constructor unique accessor override 0 1n .5 1_ 0x 'x' `a` /x/ /[/ a T \n // /* */ <T> <div> </div> {a} [a] (a) @a ?: != ** >> >>= ?? &&= -- ++ ~ § \u2028 #x \\u0061 import.meta await/x/ export{}".split(" ")
seen=set()
with open(sys.argv[2],"w") as w:
    while len(seen)<N:
        x=r.choice(P); s=x["source"]; n=x["name"]
        if r.random()<.5:
            a=s.split("\n"); k=r.randint(1,min(12,len(a))); i=r.randint(0,len(a)-k); s="\n".join(a[i:i+k])
        t=TK.findall(s)
        if not t: continue
        for _ in range(r.choice([1,1,1,2,3,4])):
            i=r.randrange(len(t)); q=r.random()
            if q<.3: del t[i]
            elif q<.6: t.insert(i,r.choice(V))
            elif q<.8: t[i]=r.choice(V)
            elif q<.88: t.insert(i,r.choice(t))
            elif q<.94: j=r.randrange(len(t)); t[i],t[j]=t[j],t[i]
            else: t=t[:i]
            if not t: break
        s="".join(t); n=re.sub(r"[^\w.]","_",n)
        if r.random()<.1: n=re.sub(r"\.tsx?$",r.choice([".mts",".cts",".tsx",".d.ts"]),n)
        if (n,s) in seen: continue
        seen.add((n,s)); w.write(json.dumps({"name":n,"source":s})+"\n")
