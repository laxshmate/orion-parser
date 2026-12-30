"""input generators of Checker TS-D7: gen(name, seed) -> endless iterator of (file name, source)"""
import json,os,random,re,itertools
L=os.environ["ORION_LANG"]+"/cases/"
TK=re.compile(r"[ \t]+|\r?\n|//[^\n]*|/\*.*?\*/|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\$]|\\.)*`|[\w$]+|=>|\?\.|\.\.\.|</|/>|>>>=?|[*]{2}=?|&&=?|\|\|=?|\?\?=?|[=!]==?|<<=?|[-+]{2}|[-+*/%&|^<>=!]=?|.",re.S)
KW="abstract accessor any as asserts assert async await bigint boolean break case catch class const constructor continue debugger declare default defer delete do else enum export extends false finally for from function get global if implements import in infer instanceof interface intrinsic is keyof let module namespace never new null number object of out override package private protected public readonly require return satisfies set static string super switch symbol this throw true try type typeof undefined unique unknown using var void while with yield".split()
PU="{ } ( ) [ ] ; , < > <= >= == != === !== + - * ** / % ++ -- << >> >>> & | ^ ! ~ && || ?? ? : = += -= *= **= /= %= <<= >>= >>>= &= |= ^= &&= ||= ??= => . ... ?. @ # ` ${ </ /> \\".split()
MISC=["a","x","'s'","\"s\"","0","1n","08","1_","0x","#p","`t`","`a${","}b`","/x/","/x","/* c */","/*","// c","//","\n","\n","\n","\r","\r\n","\u2028","\ufeff","\u00a0","é","𠮷","😀","\\u0061","\\u{62}","<T>","<div>","</div>","<>","</>","{}","()","[]","{ a }","import.meta","new.target","await x","yield x","async x","export {};","<<<<<<<","<<<<<<< HEAD\n","\n=======\n","\n>>>>>>> b\n","\n||||||| x\n","#!","<!--","-->"]
_src={}
def src(k):
    if k not in _src: _src[k]=[(x["name"].split("/")[-1],x["source"]) for x in json.load(open(L+k+".json"))]
    return _src[k]
def window(r,s,n):
    a=s.splitlines(True)
    if len(a)<=n: return s
    i=r.randint(0,len(a)-1)
    if r.random()<.6:      # start at a line without indentation
        for j in range(i,max(-1,i-80),-1):
            if a[j][:1] not in " \t}\r\n": i=j; break
    return "".join(a[i:i+r.randint(1,n)])
def ext(r,n,jsx=False):
    b=re.sub(r"(\.d)?\.[mc]?[jt]sx?$","",n); b=re.sub(r"[^\w]","_",b)[:20] or "x"
    m=re.search(r"(\.d)?\.[mc]?[jt]sx?$",n); e=m[0] if m else ".ts"; e={".js":".ts",".jsx":".tsx",".mjs":".mts",".cjs":".cts"}.get(e,e)
    if r.random()<.35: e=r.choice([".ts",".tsx",".mts",".cts",".d.ts",".d.mts",".d.cts"])
    return b+e
def tokmut(r,t,pool=None):
    k=[i for i,x in enumerate(t) if not x.isspace()] or list(range(len(t)))
    if not k: return
    i=r.choice(k); q=r.random()
    if q<.2: del t[i]
    elif q<.27: t.insert(i,t[i])
    elif q<.35:
        n=k.index(i); j=k[min(n+1,len(k)-1)]; t[i],t[j]=t[j],t[i]
    elif q<.4: del t[i:]
    elif q<.44: del t[:i]
    elif q<.52: t.insert(i,"\n")
    elif q<.56:
        nl=[j for j,x in enumerate(t) if "\n" in x and x.isspace()]
        if nl: t[r.choice(nl)]=" "
    elif q<.66: t[i]=r.choice(KW)
    elif q<.74: t.insert(i,r.choice(KW)+" ")
    elif q<.82: t[i]=r.choice(PU)
    elif q<.9: t.insert(i,r.choice(PU))
    elif q<.95: t.insert(i,r.choice(MISC))
    elif q<.98: t[i]=r.choice(MISC)
    else: t.insert(i,r.choice(t))
def mut(r,keys,n,tail=.25):
    while True:
        name,s=r.choice(src(r.choice(keys)))
        if len(s)>200000 and r.random()<.5: s=s[(k:=r.randrange(len(s)-100000)):k+100000]
        s=window(r,s,r.choice([1,2,4,8,n]))
        if len(s)>4000: continue
        t=TK.findall(s)
        for _ in range(r.choice([1,1,1,1,2,3])): tokmut(r,t)
        s="".join(t)
        if r.random()<tail: s=r.choice([s+r.choice(["\nawait 0;\nexport {};","\nexport {};","\nawait /x/;"]),r.choice(["await a;\n","export {};\n","import 'a';await b\n","async function q() {\n","class Q { static {\n","function* g() {\n","namespace N {\n","declare module 'm' {\n","class Q {\n","x = {\n"])+s])
        if s.strip(): yield ext(r,name),s
def A(r): return mut(r,["ts-conformance","ts-compiler-tests"],20)
def B(r): return mut(r,["ts-compiler","ts-lib"],12)
def C(r):   # Test262
    for n,s in mut(r,["js-test262"],25):
        yield n,re.sub(r"(?s)/\*---.*?---\*/","",s)
CH=list("(){}[]<>;,.:?!@#$%^&*-+=|\\/~`'\"_ \n\t\r0159aenuxbo")+["\r\n","\u2028","\u2029","\x85","\xa0","\u200b","\u200c","\u200d","\ufeff","\u180e","\x00","\x0b","\x0c","é","e\u0301","𠮷","😀","\ud800","\udc00","ª","\u2118","℘","\ufffd","ﬀ","İ","${","\\u","\\u{","\\x","//","/*","*/","</","/>","&#x","&amp;","<!--","-->"]
def D(r):   # single characters
    while True:
        name,s=r.choice(src(r.choice(["ts-conformance","ts-conformance","ts-compiler-tests","js-test262","ts-compiler","ts-lib"])))
        s=re.sub(r"(?s)/\*---.*?---\*/","",window(r,s[:100000],r.choice([1,2,4,8])))
        if not s.strip() or len(s)>3000: continue
        for _ in range(r.choice([1,1,1,2,3])):
            i=r.randrange(len(s)+1); q=r.random()
            if q<.3: s=s[:i]+s[i+1:]
            elif q<.7: s=s[:i]+r.choice(CH)+s[i:]
            elif q<.9: s=s[:i]+r.choice(CH)+s[i+1:]
            else: s=s[:i]
        if r.random()<.1: s="\ufeff"+s
        if r.random()<.08: s=s.replace("\n","\r\n")
        if s: yield ext(r,name),s
def J(r):   # JSX tests
    P=[x for k in ("ts-conformance","ts-compiler-tests") for x in src(k) if x[0].endswith("x") and "<" in x[1]]
    X=["<","</",">","/>","/","{","}","<a>","</a>","<a/>","<>","</>","<a.b>","<a:b","-","&nbsp;","&#38;","text"," ","\n","'","\"","=","...","{/*c*/}","{}","this","<a b='","\\u0061","😀","//","<<","<T>","<T,>","=>",".",":"]
    while True:
        n,s=r.choice(P); s=window(r,s,r.choice([2,4,8,16,30]))
        if len(s)>3000: continue
        t=TK.findall(s)
        for _ in range(r.choice([1,1,2,3])):
            if r.random()<.4: tokmut(r,t)
            elif t:
                i=r.randrange(len(t)); 
                if r.random()<.5: t.insert(i,r.choice(X))
                else: t[i]=r.choice(X)
        s="".join(t)
        if s.strip(): yield r.choice(["a.tsx","a.tsx","a.tsx","a.tsx","a.ts"]),s+r.choice(["","","","\nawait x;export {}"])
CTX=["@","{ @ }","function f() { @ }","async function f() { @ }","function* g() { @ }","async function* g() { @ }","class C { @ }","class C { m() { @ } }","class C { static { @ } }","class C { async m() { @ } }","class C { p = @ }","class C { [@] }","class C extends @ {}","interface I { @ }","interface I extends @ {}","type T = @;","type T = { @ };","let x: @ = 1;","let x = @;","x = @","f(@)","[@]","({ @ })","({ a: @ })","(@)","(@) => 1","(@): T => 1","async (@) => 1","async () => { @ }","() => @","`${@}`","a ? @ : b","a ? b : @","enum E { @ }","enum E { a = @ }","namespace N { @ }","declare namespace N { @ }","declare module 'm' { @ }","declare global { @ }","function f(@) {}","function f<@>() {}","f<@>()","new @","switch (a) { @ }","switch (a) { case 1: @ }","switch (a) { case @: }","for (@;;) ;","for (@) ;","for await (@) ;","if (a) @ else b","while (@) ;","do @ while (a)","try { @ } catch {}","try {} catch (@) {}","label: @","import @ from 'm'","import { @ } from 'm'","import @","export @","export { @ }","export default @","export = @","@@ class C {}","class C { @@ m() {} }","class C { m(@@ a) {} }","@@(@) class C {}","let { @ } = a","let [@] = a","({ @ } = a)","[@] = a","a.@","a?.@","a[@]","a as @","<@>a","abstract class C { @ }","declare class C { @ }","return @","throw @","var @","using @","await using @","async @","new.@","import.@","import('a', @)","import 'm' with { @ }","type T = import(@)","type T = [@]","type T<@> = 1","type T = `${@}`","type T = (@) => 1","type T = a extends @ ? b : c","type T = { [@]: 1 }","function f(): @ {}","function f(this: T, @) {}","if (@) ;","with (a) @","get @","set @","static @","accessor @","declare @","abstract @","readonly @","public @","module @","global @","type @","interface @","enum @","class @","function @","extends @","<a>{@}</a>","<a @/>","<a b=@/>","<a @>x</a>","<a>@</a>","<@/>","<@></@>"]
def fill(c,s): 
    c=c.replace("@@","\0"); return c.replace("@",s).replace("\0","@")
ATOM=KW+[p for p in PU if p not in("`","${")]+["a","b","T","1","'s'","1n","`t`","`a${b}`","/x/","#p","\n","{}","()","[]","{ a }","(a)","[a]","<T>","a: T","@d","=> 1","= 1",": T","?: T","...a","await x","() => {}","function () {}","class {}","\\u0061"]
def fname(r): return r.choice(["x.ts","x.ts","x.tsx","x.mts","x.cts","x.d.ts"])
def E(r):   # contexts x 1..4 atoms
    while True:
        s=" ".join(r.choice(ATOM) for _ in range(r.choice([1,1,2,2,2,3,3,4])))
        c=r.choice(CTX); 
        if r.random()<.15: c=fill(r.choice(CTX[:60]),c)
        s=fill(c,s)
        if r.random()<.2: s=s.replace(" ","\n",1) if r.random()<.5 else s.replace(" ","")
        q=r.random()
        if q<.12: s+="\nawait z; export {};"
        elif q<.2: s="export {};\n"+s
        elif q<.26: s="'use strict';\n"+s
        yield (r.choice(["x.tsx","x.tsx","x.ts"]) if "<a" in c or "<@/" in c or "<@><" in c else fname(r)),s
def F(r):   # every single atom and pair in every context, in a random order
    P=[(c,a) for c in CTX for a in ATOM]; 
    while True:
        r.shuffle(P)
        for c,a in P: yield ("x.tsx" if "<" in c and r.random()<.7 else fname(r)),fill(c,a)
def X(r):   # contexts with pieces of real code
    P=["ts-conformance","ts-compiler-tests","js-test262"]
    while True:
        t=[]
        for _ in range(r.choice([1,2,2,3])):
            n,s=r.choice(src(r.choice(P))); a=[x for x in TK.findall(s[:6000]) if not x.startswith(("//","/*"))]
            if not a: continue
            i=r.randrange(len(a)); t+=a[i:i+r.choice([1,3,6,10,16])]
        s="".join(t)
        if r.random()<.7: s=fill(r.choice(CTX),s)
        if s.strip() and len(s)<2000: yield fname(r),s+r.choice(["","","","","\nawait q;export {}"])
GEN=dict(A=A,B=B,C=C,D=D,J=J,E=E,F=F,X=X)
from gens2 import GEN2; GEN.update(GEN2)
from gens3 import GEN3; GEN.update(GEN3)
def gen(k,seed): return GEN[k](random.Random(f"{k}/{seed}"))
