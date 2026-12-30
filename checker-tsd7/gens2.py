"""second set: mostly accepted sources in unusual layouts"""
import re,random
def _g():
    import gens; return gens
def pieces(r,k,maxlen=2500):
    """statements of a real file that are balanced: from a line without indentation to the next one"""
    G=_g()
    while True:
        n,s=r.choice(G.src(r.choice(k)))
        s=re.sub(r"(?s)/\*---.*?---\*/","",s[:60000]); a=[x for x in re.split(r"\n(?=[^\s})\]])",s) if x.strip()]
        if not a: continue
        i=r.randrange(len(a)); p="\n".join(a[i:i+r.choice([1,1,2,3,5])])
        if len(p)<maxlen: yield n,p
REAL=["ts-conformance","ts-conformance","ts-compiler-tests","js-test262","ts-compiler","ts-lib"]
TAIL=["","","","","\nawait q;\nexport {};","\nexport {};","\nexport const z = await /x/;"]
def Gg(r):  # respaced
    G=_g(); it=pieces(r,REAL)
    for n,s in it:
        t=G.TK.findall(s); p=r.choice([.03,.1,.3]); o=[]
        for x in t:
            if r.random()<p:
                if x.isspace(): x=r.choice([" ","\n","\n","\r\n","\u2028","","/*c*/","/*\n*/"," //c\n","\t\xa0","\ufeff"])
                else: x=r.choice(["\n","\n","/**/","/*\n*/","//\n"," ","\u2029"])+x
            o.append(x)
        yield G.ext(r,n),"".join(o)+r.choice(TAIL)
def H(r):   # an identifier becomes a contextual word everywhere
    G=_g(); it=pieces(r,REAL); W="abstract accessor any as asserts assert async await bigint boolean constructor declare defer from get global infer is keyof let module namespace never number object of out override package private protected public readonly require satisfies set static string symbol type undefined unique unknown using yield interface implements intrinsic target meta source eval arguments NaN \\u0061wait a\\u{73}ync ty\\u0070e é 𠮷x _ $".split()
    for n,s in it:
        t=G.TK.findall(s); ids=sorted({x for x in t if re.fullmatch(r"[A-Za-z_$][\w$]*",x) and x not in G.KW} or {"a"})
        for _ in range(r.choice([1,1,2,3])):
            a,b=r.choice(ids),r.choice(W); t=[b if x==a else x for x in t]
        yield G.ext(r,n),"".join(t)+r.choice(TAIL)
def I(r):   # await in real code
    G=_g(); it=pieces(r,REAL,1500)
    for n,s in it:
        t=G.TK.findall(s); k=[i for i,x in enumerate(t) if x in ("(","=","return","[",":","=>",",","!","+","&&","${","?","{",";","\n","@")]
        for _ in range(r.choice([1,1,2,3])):
            if k: i=r.choice(k); t[i]+=r.choice([" await "," await "," await","\nawait\n"," await /x/ "," await /a.b)/.test(1),"," await (a, (b)) "," await <T>x "," await `x${1}` "," (await) "," await => await "," await in "," await? "," await: ","(await /[/]/)"," for await (const a of b) ; "," await using x = y; "," @(await x) "," @await "," async () => await x "," await -x "," await +/x/ "," await [a] "," await\n/x/g "," { await }, "])
        s="".join(t)
        if r.random()<.35: G.tokmut(r,t); s="".join(t)
        yield re.sub(r"\.d\.",".",G.ext(r,n)),r.choice(["","","","export {};\n","await 0;\n"])+s+r.choice(["","\nexport {};","\nexport {};","\nexport const z = await /x/;","\nimport.meta"])
def Kk(r):  # statements side by side
    G=_g(); it=pieces(r,REAL,700)
    while True:
        ps=[next(it) for _ in range(r.choice([2,2,3]))]; s=ps[0][1]
        for _,p in ps[1:]:
            s=s.rstrip().rstrip(r.choice(["",";","}",")",";}"]))+r.choice(["\n","\n"," ","",";","\n\n","\n;","\n}","/*\n*/"])+p.lstrip()
        yield G.ext(r,ps[0][0]),s+r.choice(TAIL)
MN="get set static async accessor throw declare readonly public private protected abstract override constructor await yield in out export default const enum class function return delete new this super null true type of let var if for import import a 'a' \"constructor\" 1 1n #p [a] [await] * {".split()
MF=["","\n",";","\n;"," a","\na"," a()  {}","\na() {}","()","() {}","\n() {}"," = 1","\n= 1","= 1\n","?","!","? = 1","!: T","\n!","\n?",": T","\n: T"," static {}","\nstatic {}","\nstatic\n{}"," {}","\n{}"," *a() {}","\n*a() {}"," [a]","\n[a]"," 'x'","\n'x'"," 1","\n1"," #q","\n#q","<T>() {}","\n<T>() {}"," @d a","\n@d a"," = a\nb"," = a\n[b]"," = a\n(b)"," = a\n*b() {}"," = a\n/b/"," = () => {}\n()"," = a b",",a","\n,a"]
def M(r):   # class members, object members, type members
    while True:
        k=r.choice([1,1,2,2,3]); s=" ".join(r.choice(MN) for _ in range(k))
        if r.random()<.25: s=s.replace(" ","\n",1)
        s+=r.choice(MF)
        if r.random()<.5: s+=r.choice(["\n"," ",""])+r.choice(MN)+r.choice(MF)
        c=r.choice(["class C { @ }","class C { @ }","class C { @\n}","class C { a\n@ }","class C { a = 1\n@ }","x = class { @ }","class C extends B { @ }","abstract class C { @ }","declare class C { @ }","x = { @ }","interface I { @ }","type T = { @ }","async function f() { class C { @ } }","function* g() { class C { @ } }","enum E { @ }","export default class { @ }","class C { m() {} @ }","class C { static { @ } }"])
        yield r.choice(["x.ts","x.ts","x.mts","x.tsx","x.d.ts"]),c.replace("@",s)+r.choice(["","","","\nawait z;export {}"])
def N(r):   # merge conflicts, shebangs, comments, line ends
    G=_g(); it=pieces(r,REAL[:3],900); K=["<<<<<<< HEAD","=======",">>>>>>> b","||||||| x","<<<<<<<","=======x",">>>>>>>","|||||||"," =======","<<<<<<","========","<<<<<<<\tx","#!/bin/sh","<!-- x","--> x","/*","*/","//","/// <reference path='a' />","/// <reference x />","/// <reference types='a' resolution-mode='import' />","/// <reference types='a' resolution-mode='q' />","/// <amd-module name='a' />","/// <amd-dependency />","// @ts-nocheck","/** @type {*} */","/* @jsx h */","/// <reference no-default-lib='true' lib='x' path='y' />"]
    for n,s in it:
        a=s.split("\n")
        for _ in range(r.choice([1,1,2,3])): a.insert(r.choice([0,r.randint(0,len(a)),r.randint(0,len(a)),len(a)]),r.choice(K))
        e=r.choice(["\n","\n","\n","\r\n","\r","\u2028"]); s=e.join(a)
        if r.random()<.15: s="\ufeff"+s
        yield G.ext(r,n),s+r.choice(TAIL)
# --- a grammar of the language: sources that are mostly accepted -------------------------------------------------------
class P:
    def __init__(s,r): s.r=r; s.d=0
    def c(s,*a): return s.r.choice(a)
    def many(s,f,sep,lo=0,hi=3): return sep.join(f() for _ in range(s.r.randint(lo,hi)))
    def id(s): return s.c("a","b","c","x","T","a","b","as","async","await","yield","of","get","set","type","declare","module","namespace","let","static","using","from","satisfies","is","infer","asserts","abstract","keyof","unique","readonly","accessor","override","out","global","any","string","object","undefined","constructor","require","defer","assert","é","\\u0061","public","interface","package","never","symbol","intrinsic")
    def w(s): return s.c(s.id(),s.id(),"if","class","new","in","this","null","default","delete","typeof","import","function","enum","super","var")
    def e(s,k=0):
        s.d+=1
        try:
            if s.d>5: return s.c("a","b","1","'s'","/x/","(a)","this","null")
            f=s.r.choice([s.prim]*3+[s.e2]*6); return f()
        finally: s.d-=1
    def prim(s): return s.c(s.id,s.id,s.lit,s.arr,s.obj,s.fn,s.cls,s.par,s.tpl,s.arrow)()
    def lit(s): return s.c("1","0x1f",".5","1e3","1n","1_0","'s'","\"t\"","`u`","/x/g","/[/]/","/a(b)/","true","null","this","new.target","import.meta","super.x","super(a)","import('m')","void 0","-1")
    def arr(s): return "["+s.many(lambda:s.c("","...","","")+s.e(),",")+s.c("",",",",,")+"]"
    def obj(s): return "({"+s.many(s.prop,",")+s.c("",",")+"})"
    def prop(s): return s.c(lambda:s.id(),lambda:s.w()+": "+s.e(),lambda:"...("+s.e()+")",lambda:"["+s.e()+"]: "+s.e(),lambda:s.c("","async ","*","async *","get ","set ")+s.w()+"("+s.params()+") "+s.blk(),lambda:"'k': "+s.e(),lambda:"1: "+s.e(),lambda:s.id()+" = "+s.e())()
    def params(s): return s.many(lambda:s.c("","","@d ","public ","readonly ","...","@d() ")+s.pat()+s.c("","?",": "+s.t(),"?: "+s.t()," = "+s.e(),": "+s.t()+" = "+s.e()),", ")
    def pat(s):
        s.d+=1
        try:
            if s.d>5 or s.r.random()<.7: return s.id()
            return s.c(lambda:"["+s.many(lambda:s.c("","...")+s.pat()+s.c(""," = "+s.e()),",")+"]",lambda:"{"+s.many(lambda:s.c(s.id(),s.w()+": "+s.pat(),"..."+s.id(),"["+s.e()+"]: "+s.pat())+s.c(""," = "+s.e()),",")+"}")()
        finally: s.d-=1
    def fn(s): return s.c("","async ")+"function"+s.c(" ","* ")+s.c("",s.id())+s.tps()+"("+s.params()+")"+s.c("",": "+s.t(),": a is "+s.t(),": asserts a")+" "+s.blk()
    def tps(s): return s.c("","","","<"+s.many(lambda:s.c("","const ","in ","out ")+s.id()+s.c(""," extends "+s.t()," = "+s.t()),",",1,2)+">")
    def cls(s): return s.c("","","@d ","@d.e(a) ")+"class "+s.c("",s.id())+s.tps()+s.c(""," extends "+s.lhs()+s.targs()," implements T")+" {"+s.many(s.mem,s.c("\n",";\n"),0,3)+"}"
    def mem(s): return s.c("","","@d ","@(a) ","@d\n")+s.c("","","static ","public ","private static ","readonly ","declare ","accessor ","abstract ","override ")+s.c(lambda:s.w()+s.c("","?","!")+s.c("",": "+s.t())+s.c(""," = "+s.e()),lambda:"#p = "+s.e(),lambda:s.c("","async ","*","async *","get ","set ")+s.c(s.w(),"["+s.e()+"]","'s'","1","#q")+s.tps()+"("+s.params()+")"+s.c("",": "+s.t())+s.c(" "+s.blk(),";"),lambda:"[k: string]: "+s.t(),lambda:"static "+s.blk())()
    def par(s): return "("+s.many(s.e,", ",1,3)+")"
    def tpl(s): return s.c("","a","a<T>")+"`x"+s.many(lambda:"${"+s.e()+"}y","",0,2)+"`"
    def arrow(s): return s.c(lambda:s.c("","async ")+s.id(),lambda:s.c("","async ")+s.tps()+"("+s.params()+")"+s.c("","",": "+s.t()))()+" => "+s.c(s.e,s.blk)()
    def targs(s): return s.c("","","","<"+s.many(s.t,",",1,2)+">")
    def lhs(s): return s.c("a","b.c","(a)","f()","a?.b","a!","this","super","new a")
    def e2(s): return s.c(lambda:s.e()+" "+s.c("+","-","*","/","%","**","&&","||","??","==","!==","<",">",">=","<<",">>",">>>","&","|","^","in","instanceof",",","=","+=","??=","&&=","**=")+" "+s.e(),lambda:s.c("!","-","+","~","typeof ","void ","delete ","await ","++","--","yield ","yield* ","...")+s.e(),lambda:s.e()+s.c("++","--","!"),lambda:s.e()+s.c(".","?.")+s.c(s.w(),"#p"),lambda:s.e()+s.c("[","?.[")+s.e()+"]",lambda:s.e()+s.c("","?.")+s.targs()+"("+s.many(s.e,", ")+")",lambda:"new "+s.lhs()+s.targs()+s.c("","("+s.many(s.e,",")+")"),lambda:s.e()+s.c(" as "," satisfies ")+s.t(),lambda:"<"+s.t()+">"+s.e(),lambda:s.e()+" ? "+s.e()+" : "+s.e(),lambda:s.e()+s.targs(),lambda:s.c("a","(a)","b.c")+" ? "+s.c("(b)","(b, c)","(b): c","async (b)","({ b })","(b?: c)")+" : "+s.c("(c)","c","(c) => d","c => d"," { d }")+s.c(""," : e"," => f"," => f : g"))()
    def t(s):
        s.d+=1
        try:
            if s.d>5: return s.c("T","any","'s'","1","-1","null","this","string")
            return s.c(lambda:s.id(),lambda:s.id()+"."+s.w()+s.targs(),lambda:s.id()+s.targs(),lambda:s.c("any","void","never","null","undefined","unique symbol","-1n","`a${T}b`","typeof a.b<T>","typeof import('m')","import('m').a<T>","this","object","bigint"),lambda:s.t()+s.c(" | "," & ")+s.t(),lambda:"("+s.t()+")",lambda:s.t()+"[]",lambda:s.t()+"["+s.t()+"]",lambda:"keyof "+s.t(),lambda:"readonly "+s.t()+"[]",lambda:"["+s.many(lambda:s.c("","...","a: ","a?: ","...a: ")+s.t()+s.c("","","?"),",")+"]",lambda:s.c("","new ","abstract new ")+s.tps()+"("+s.params()+") => "+s.c(s.t,lambda:"a is "+s.t(),lambda:"asserts a is "+s.t())(),lambda:"{"+s.many(s.tm,s.c(";",",","\n"))+"}",lambda:"{ "+s.c("","readonly ","-readonly ","+readonly ")+"[K in "+s.t()+s.c(""," as "+s.t())+"]"+s.c("","?","-?")+": "+s.t()+s.c("",";")+" }",lambda:s.t()+" extends "+s.t()+" ? "+s.t()+" : "+s.t(),lambda:s.t()+" extends "+s.c("infer U","(infer U extends string)","infer U extends string","[infer U extends T]","infer U extends T ? 1 : 2")+" ? "+s.t()+" : "+s.t(),lambda:"| "+s.t())()
        finally: s.d-=1
    def tm(s): return s.c(lambda:s.c("","readonly ","get ","set ","static ")+s.w()+s.c("","?")+s.c("",": "+s.t()),lambda:s.c("","new ",s.w())+s.tps()+"("+s.params()+")"+s.c("",": "+s.t()),lambda:"[k: "+s.t()+"]: "+s.t(),lambda:"["+s.e()+"]: "+s.t(),lambda:s.c("get ","set ")+s.w()+"("+s.params()+")")()
    def blk(s):
        s.d+=1
        try: return "{"+("" if s.d>4 else " "+s.stmts(0,2)+" ")+"}"
        finally: s.d-=1
    def stmts(s,lo,hi): return "".join(s.st()+s.c(";\n","\n","\n",";"," ") for _ in range(s.r.randint(lo,hi)))
    def st(s):
        s.d+=1
        try:
            if s.d>5: return s.c("a","return","f()","{}",";")
            return s.c(s.e,s.e,s.e,s.blk,s.fn,s.cls,lambda:s.c("let","const","var","using","await using","declare let","export const")+" "+s.many(lambda:s.pat()+s.c("",": "+s.t(),"!: "+s.t())+s.c(""," = "+s.e()," = "+s.e()),", ",1,2),lambda:"if ("+s.e()+") "+s.st()+s.c("","; else "+s.st(),"\nelse "+s.st()),lambda:"for ("+s.c("let a = 1; a; a","const a of "+s.e(),"var a in "+s.e(),"a of b","using a of b",";;","async of => 1;;","let of b",s.e()+" in b","const {a} = b;;","await using a of b")+") "+s.st(),lambda:"for await (const a of "+s.e()+") "+s.st(),lambda:"while ("+s.e()+") "+s.st(),lambda:"do "+s.st()+s.c(";","\n")+" while ("+s.e()+")"+s.c(""," ",";"),lambda:s.c("return ","throw ","break ","continue ","return\n")+s.c("","a",s.e()),lambda:"switch ("+s.e()+") { case "+s.e()+": "+s.st()+"\ndefault: "+s.st()+" }",lambda:"try "+s.blk()+s.c(" catch {}"," catch (a) "+s.blk()," catch ({a}: T) {} finally {}"," finally "+s.blk()),lambda:s.id()+": "+s.st(),lambda:s.c("","declare ","export ")+"interface "+s.id()+s.tps()+s.c(""," extends A<T>, b.c")+" {"+s.many(s.tm,s.c(";","\n",","))+"}",lambda:s.c("","declare ","export ")+"type "+s.id()+s.tps()+" = "+s.t(),lambda:s.c("","const ","declare ","export ","declare const ")+"enum "+s.id()+" {"+s.many(lambda:s.c("a","'b'","c = 1","d = "+s.e(),"if"),",")+"}",lambda:s.c("","declare ","export ")+s.c("namespace ","module ")+s.c("a","a.b","type.if")+" "+s.blk(),lambda:"declare module 'm'"+s.c(""," "+s.blk()),lambda:"declare global "+s.blk(),lambda:"export default "+s.c(s.e,s.fn,s.cls,lambda:"abstract class {}",lambda:"interface A {}")(),lambda:"export "+s.c("{}","{ a }","{ a as b, type c, default as default, 's' as 't' } from 'm'","* from 'm'","* as a from 'm' with { type: 'json' }","type { a }","type * from 'm'","= "+s.e(),"as namespace a","import a = b.c"),lambda:"import "+s.c("'m'","a from 'm'","type a from 'm'","type, { b } from 'm'","* as a from 'm'","{ a, type b as c, type as, type as as, type as as as } from 'm'","a = require('m')","type a = b.c","defer * as a from 'm'","a, * as b from 'm' with { a: 'b' }","type from from 'm'","{} from 'm'"),lambda:"debugger",lambda:"with (a) "+s.st(),lambda:"@d export "+s.cls(),lambda:"export @d "+s.cls(),lambda:s.c("abstract ","declare ","async ","type\n","declare\n","abstract\n","namespace\n","using\n","let\n","async\n")+s.st())()
        finally: s.d-=1
def O(r):
    G=_g(); g=P(r)
    while True:
        s=g.stmts(1,r.choice([1,1,2,3]))
        if len(s)>1200: continue
        q=r.random()
        if q<.25:
            t=G.TK.findall(s); G.tokmut(r,t); s="".join(t)
        elif q<.4:
            t=G.TK.findall(s); s="".join(r.choice(["\n","/*c*/","\n"])+x if r.random()<.08 else x for x in t)
        yield r.choice(["x.ts","x.ts","x.mts","x.mts","x.cts","x.tsx","x.d.ts"]),r.choice(["","","","export {};\n"])+s+r.choice(["","","","export {}","await /x/;export {}"])
JT=["a","A","a.b","A.B.c","a:b","a-b","this","this.a","A<T>","async","if","A.if","A.this","await","_","$","é"]
def Q(r):   # JSX: mostly accepted
    g=P(r)
    def el(d):
        c=lambda *a:r.choice(a); at=lambda:c("",""," a"," a-b='c'"," a:b=\"d\n\""," a={"+g.e()+"}"," {...a}"," a=<b/>"," if"," a='&amp;\\n'"," /*c*/ a //d\n"," a={/*c*/b}"," a={}"," a=<></>"," class='x'"," a = 'b'"," a\n=\n{b}")
        t=c(*JT); o="<"+c("","","","\n"," ")+t+"".join(at() for _ in range(r.randint(0,2)))
        if d>3 or r.random()<.4: return o+c("/>"," />"," / >","/\n>")
        ch=lambda:c(lambda:"text",lambda:" a b\n c ",lambda:"&lt;&#x41;&bogus;",lambda:"{"+g.e()+"}",lambda:"{}",lambda:"{/*c*/}",lambda:"{...a}",lambda:el(d+1),lambda:el(d+1),lambda:"'\"`//c /*d*/",lambda:"@#= ; : async (a)",lambda:"\n\n",lambda:"😀𠮷",lambda:"\\u0061")()
        b="".join(ch() for _ in range(r.randint(0,3)))
        if r.random()<.2: return "<>"+b+c("</>","</ >","<\n/>")
        return o+">"+b+"</"+c("",""," ","\n")+t.replace("<T>","")+c(""," ","\n")+">"
    while True:
        g.d=2; s=r.choice(["x = @","@","(@)","f(@, @)","a ? @ : @","() => @","return @","a && @","@ + 1","@\n@","<T,>(a: T) => @","<T extends U>() => @","class C { a = @ }","class C { [(@)]() {} }","`${@}`","[@, @]","({ a: @ })","!@","a < @","a\n@","await @","@ as T","@;\nawait x;export {}","const a = @\nconst b = 1","if (a) @\nelse @","@.a","@\n(b)","@\n/x/","x = @ /y/ 2"])
        while "@" in s and len(s)<3000: s=s.replace("@",el(0).replace("@","\0"),1)
        s=s.replace("\0","@")
        if r.random()<.25:
            G=_g(); t=G.TK.findall(s); G.tokmut(r,t); s="".join(t)
        yield "x.tsx",s
GEN2=dict(G=Gg,H=H,I=I,K=Kk,M=M,N=N,O=O,Q=Q)
