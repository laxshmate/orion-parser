"""gen6.py: Checker TS-D5's own inputs -> new5/cases/Z*.jsonl. Fixed seeds. usage: gen6.py [group...]"""
import sys,json,random,re,itertools,os
SEED=os.environ['SEED']; PRE=os.environ['PRE']
sys.path.insert(0,"/home/user/cktsd5"); sys.argv,_a=[sys.argv[0]],sys.argv[1:]
import gen4 as g
W="/home/user/tsd8-work/p7"
K=[("x.mts",""),("x.ts","export {};\n"),("x.tsx","import q from 'q';\n"),("x.cts",""),("x.ts",""),("x.tsx",""),("x.cts","export {};\n"),("x.mts","export {};\n")]
KD=K+[("x.d.ts",""),("x.d.mts",""),("x.d.ts","export {};\n"),("x.d.cts","")]
WORDS="""break case catch class const continue debugger default delete do else enum export extends false finally for function if import in instanceof new null return super switch this throw true try typeof var void while with
implements interface let package private protected public static yield abstract accessor any as asserts assert async await bigint boolean constructor declare defer from get global infer intrinsic is keyof module namespace never number object of out override readonly require satisfies set string symbol type undefined unique unknown using
x foo arguments eval source meta target exports $ _ await1 Await interfac clas funcion retrun constt privat awai \\u0069nterface \\u{63}lass \\u0061wait st\\u0061tic ünï 𠮷 #x""".split()
TOK=["1","0x","1n","1e","08",".5","1.","'s'","'s","`t`","`t${x}u`","`","{}","{ a }","{ a: 1 }","@d","@","=>","=> x","~a","!a","!","}",")","]",":","?","=","= 1",",","/r/","/","/=","...a","...","++","++x","--","<T>x","<","<T>(x)=>1",">",">>","&&","|","|>","*","**","?.","?.x","??","??=",".x",".","\\","#","#!","§","\u200b","\ufeff","<!--","-->","//c","/*c*/","/*","\\u0061","\0"]
BEF=["(await @)","f(await @)","if (await @) g()","if (a) await @","if (a) b(); else await @","await @","x = await @","[await @]","x = {a: await @}","`${await @}`","const r = await @","let r = await @","var r = await @, s","using r = await @","await using r = await @","await @, b","await (x)","await -y","await f()","!await @","await x","for (;;) await @","for (await @;;) f()","for (const a of await @) b","while (await @) a","do a; while (await @)","do await @; while (a)","l: await @","export default await @","export const r = await @","throw await @","switch (await @) { default: b }","switch (a) { case await @: b }","{ await @ }","{ await @; }","class C { static { await @ } }","class C { a = await @ }","class C extends f(await @) {}","class C { [await @] = 1 }","async () => { await @ }","async function f() { await @ }","function f() { await @ }","@d(await @) class C {}","x = a ? await @ : b","new (await @)","await @ as T","await @ satisfies T","await @!","(await @).y","await @.test(s)","await @[0]","(await @)`t`","await a.b","await a<T>","await await @","type T = a; await @","import.meta; await @","try { await @ } catch {}","namespace N { await @ }","await @; f(a)","await @; a.b","await @; (a)","await @; x = {}","await @; [a]","await @; const c = 1","f(a); await @; g()","yield_(await @)"]
TAIL=[""," y"," y;","\nz;"," = 1"," {}","(a)","(a) {}",": T","\n{}"," a b"," 'm'"," * y",";","\n\nawait @;"," C {}","."]
GAP=[" "," /*c*/ ","\t","/**/","\n"," //c\n"," /*\n*/ ","\u2028","\r\n","\u00a0"]
SIMP=["/x/","/\\d/","/a.b/","/[a]/","/(a)/","/a,b/","/x/g"]
def rx(r,p=.8): return r.choice(SIMP) if r.random()<p else g.re_(r)
def fill(r,s,p=.8):
    while "@@R" in s or "await @" in s:
        s=s.replace("await @","await "+rx(r,p).replace("@","\1"),1)
    return s.replace("\1","@")
def semi():
    r=random.Random(SEED+"-semi")
    for b in BEF:
        for w in WORDS+TOK:
            for _ in range(2):
                n,p=r.choice(K); yield n,p+fill(r,b+r.choice(GAP[:4] if r.random()<.75 else GAP)+w+r.choice(TAIL))
def semi2():    # chains of statements without semicolons
    r=random.Random(SEED+"-semi2")
    for i in range(9000):
        n,p=r.choice(K); s=""
        for _ in range(r.randint(2,5)): s+=r.choice(BEF if r.random()<.6 else g.GOOD)+r.choice(["",";"," ","\n",";\n","\n"])+(r.choice(GAP)+r.choice(WORDS+TOK)+r.choice(TAIL) if r.random()<.35 else "")+r.choice(GAP)
        yield n,p+fill(r,s,.85)
MODS=["export","default","declare","abstract","async","const","public","static","accessor","readonly","override","in","out","@a","@a()","@a.b","@(a)","@a<T>()","@a?.b","type","let","using","await using","private","protected"]
DECLS=["class C {}","class {}","class","enum E {}","const enum E {}","enum await {}","namespace N {}","namespace await {}","module await {}","module 'm' {}","global {}","interface I {}","interface await {}","type T = 1","type await = 1","function f() {}","function () {}","function* g() {}","let x = 1","const x = 1","var x","x","x;","x = 1","{ a }","{}","* from 'm'","* as n from 'm'","= x","as namespace N","import a = b.c","import 'm'","(a)","[a]","+",";","","1 +","'s'","`t`","=>","}",")",".x","?.x","in","of","constructor() {}","m() {}","/x/","await /x/","/r/;","@","new C","<T>x","! a","~a","typeof a","return","if (a) b","for (;;) a","extends B {}","C {}","C","a: 1","l: x"]
CM=[" "," ","\n"," /*c*/ "," //c\n","\n/*d*/\n","\t"]
def exports():
    r=random.Random(SEED+"-exports")
    def seq():
        k=r.choice([1,2,2,2,3,3,4]); m=[r.choice(MODS[:6] if r.random()<.4 else MODS[13:19] if r.random()<.55 else MODS) for _ in range(k)]
        return r.choice(CM).join(m)+r.choice(CM)+r.choice(DECLS)
    for i in range(16000):
        n,p=r.choice(KD if i%3 else K); 
        if r.random()<.5: p=""
        a=fill(r,r.choice(["await @;","await @","const re = await @;","f(await @)","await (x);","await x;","await f()","{ await @ }","async function f() { await @ }","await @; await @;"]),.8); s=seq(); k=i%5
        L={0:[a,s],1:[s,a],2:[a,s,a],3:[s],4:[a,s,seq()]}[k]
        yield n,p+"".join(x+r.choice(["\n","\n",";\n"," ","\n;\n"," //c\n","\n/*e*/\n"]) for x in L[:-1])+L[-1]
def missing():
    r=random.Random(SEED+"-missing"); H=["@a","@a()","@a @b","@a.b @c()","export @a","@a export","export default @a","@a export default","@a declare","declare @a","export declare @a","@a abstract","abstract @a","@a public","@a static","@a readonly","@a accessor","@a async","@a const","@a type","export @a export","export @a default","export @a declare","@a @b export @c","@(await /x/)","@a(await /x/)","@a(await x)","export @a(await /\\d/)","@a<T>","@a[0]"]
    T=["+","-","1 +","typeof","x =","l:","{","f(","'y",'"y',"a;","]","??","!","~","delete","void","x ? ","a &&","`${",";","=","=>",")","}","(a) =>","*","/*c*/ +","+ //c\n","//c\n+","if (a)","else","while (a)","do","return","throw","new","x.","[","x[","<T>","in","instanceof","as","satisfies","1","x","","#x","?",":","...","await","await +"]
    for i in range(9000):
        n,p=r.choice(K); s=r.choice(H)+r.choice(CM)+r.choice(T)+r.choice(["\n"," ","\n\n"," //c\n"," /*c*/ ","\n/*c*/"])+fill(r,"await @")+r.choice(["",";","\n;\nf(a);",") ;","};","\n","//e","/*e*/"]); a=fill(r,"await @;\n")
        yield n,p+r.choice(["","",a,"// lead\n","/*lead*/ "])+s
BORD=["}","=>","default","default: a","case 1:","public","static","public y","static static","abstract","declare","export","import","accessor x","readonly z","override","async","get","set","private #x","in x","of","as T","satisfies T","} }","};","});",")","]","else","catch {}","finally","=>{}","=> a","} else {","} catch {}","}}","})","}]","},","} f()","} class C {}","} => a","?.()","!.a","type","namespace","module","declare global","enum","let","using","interface","`","${","}`","@","@a","# x","\\","§"]
STM=["await f();","await (x);","await @;","await @","f(await @)","await x","async function g() { await f() }","async function g() {\n  await f();\n}","class C { static async m() { await f() } }","class C { m() { await @ } }","class C { static { await @ } }","if (a) { await @ }","const o = { async m() { await 1 } }","x = async () => { await f() }","for await (const x of y) { f(x) }","f(a);","g()","let a = 1;","type T = { a: 1 }","interface I { a: 1 }","enum E { A }","namespace N { a }","{ a }","{}",";","function f() {}","class D {}","export { a };","import 'm';","export const c = await @;","l: await @","`${await @}`","try { await @ } finally {}","switch (a) { default: await @ }","await [y]","await +y","await `t`","await /x/ \n (a)","await\n@R","declare const z: 1;","@d class E {}","export default class {}"]
def border():
    r=random.Random(SEED+"-border")
    for i in range(20000):
        n,p=r.choice(K); k=r.randint(1,4); L=[r.choice(STM) for _ in range(k)]; 
        for _ in range(r.choice([1,1,1,2])): L.insert(r.randint(0,len(L)),r.choice(BORD))
        s="".join(x+r.choice(["\n","\n","\n"," ",";\n"," /*c*/ "," //c\n","\n\n"]) for x in L); yield n,p+fill(r,s.replace("@R","/x/"),.8)
def border1():    # full small grid
    for s1 in STM:
        for b in BORD:
            for j,sep in enumerate(("\n"," ")):
                h=(len(s1)*7+len(b)*3+j)%8; n,p=K[h]; yield n,p+fill(random.Random(s1+b),s1.replace("@R","/x/"),1)+sep+b
                n,p=K[(h+3)%8]; yield n,p+fill(random.Random(s1+b),s1.replace("@R","/x/"),1)+sep+b+"\nawait (x);\nf(a)"
PAR=["","a","a, b","a = 1","{ a }","{ a, b: c }","[a]","[a, b] = c","...a","a: T","a?: T","this","this: T","a.b","a()","1","'s'","a + b","(a)","{ a: b.c }","{ a: 1 }","{ m() {} }","{ async m() {} }","{ get a() { return 1 } }","{ a, m() {} }","{ a, async m() {} }","{ *g() {} }","{ m(a) {} }","{ m('s') {} }","{ a: 1, m() {} }","a = await x","a = await @","{ a = await @ }","{ a: await @ }","[await @]","await @","await x","a = await (x)","a = await [x]","a = await -x","a = await !x","a = await `t`","a = await 's'","a = await 1","a = await {}","a = [await @]","{ [await @]: a }","a = f(await x)","a = await","await","{ await }","a = async () => await x","a = () => await x","a = await @, b","a, b = await @","a as T","a!","<T>a","a, ","...[a]","...{ a }","{ ...a }","{ a = 1 }","[a = 1]","a = b = c","yield","async","let","static","enum","readonly a","public a","@d a","function () {}","class {}","null","`t`","#x in a","a ? b : c","a, 1","new.target","import.meta","-a"]
AFT=[" => 1"," => {}","\n=> 1"," {}","\n{}","\n{ b }","\n{ b: 1 }","\n\n{ f(); }"," /*\n*/ {}"," //c\n{}","\n{ m() {} }",": T => 1",": T {}",": T\n{}","","; { }",".x","(a)\n{}","\n[a]\n{}","\n`t`\n{}","!\n{}"," as T\n{}"]
BE=["","","","x = ","f","async ","async\n","x = async ","return ","f(","[","throw ","export default ","a && ","!","await ","yield ","new ","x ? ","x ? y : ","if (a) ","if ","while ","for (;;) ","switch ","do ","else ","l: ","case ","{ ","; ","a, ","typeof ","a<b>","<T>","async <T>","class C extends ","class C { a = ","const a = ","`${","@d","@","function f","function ","=> ","() => ","x => ","async () => ","...","{ a: ","super","import","a?.","delete ","void ","+","1 + ","a ?? ","with ","catch ","in "]
def arrow():
    r=random.Random(SEED+"-arrow")
    for i in range(24000):
        n,p=r.choice(K); s=r.choice(BE)+"("+r.choice(PAR)+")"+r.choice(AFT)
        if r.random()<.3: s=r.choice(["function f() { %s }","async function f() { %s }","class C { static { %s } }","{ %s }","class C { m() { %s } }","namespace N { %s }","async () => { %s }","`${%s}`"]).replace("%s",s)
        a=r.choice(["await @;\n","","","await (x);\n","await @\n","f(a);\n"]); yield n,p+fill(r,a+s+r.choice(["",";","\n","\nawait @;","\nawait x;"]),.7)
def names():
    r=random.Random(SEED+"-names"); D=["enum await {}","const enum await {}","declare enum await {}","namespace await {}","declare namespace await {}","module await {}","declare module await {}","namespace a.await {}","namespace await.a {}","interface await {}","type await = 1","class await {}","function await() {}","let await","const await = 1","var await","var { await } = a","var { a: await } = b","import await from 'm'","import * as await from 'm'","import { await } from 'm'","import { a as await } from 'm'","import await = a.b","export { await }","export { a as await }","export * as await from 'm'","await: a","break await","continue await","function f(await) {}","(await) => 1","await => 1","async await => 1","class C { await() {} }","class C { await = 1 }","class C { static await }","a.await","a?.await","({ await })","({ await: 1 })","({ await() {} })","enum E { await }","enum E { await = 1, b }","interface I { await: 1 }","typeof await","type T = await","type T = typeof await","let x: await","label: await x","for (await of a) b","for (let await of a) b","for await (x of y) z","for await (;;) a","for await (const x in y) z","await","(await)","await;","await.x","await()","await[0]","await + 1","await ? a : b","await = 1","await in a","new await","new await x","await as T","await!","await `t`","await <T>x","await<T>()","await / 2 / 1","@await class C {}","@await() class C {}","class C extends await {}","class C extends await x {}","export default await","export = await","export default await x","using await = a","await using await = a","await using x = a","await using","await using.x","await using\nx = a","for (await using x of y) z","enum\nawait {}","namespace\nawait {}","namespace /*c*/ await {}","\\u0061wait x","enum \\u0061wait {}","namespace \\u0061wait {}"]
    C=["{}","{}","{}","async function f() {{ {} }}","async function* f() {{ {} }}","function f() {{ {} }}","function* f() {{ {} }}","async () => {{ {} }}","() => {{ {} }}","class C {{ static {{ {} }} }}","class C {{ async m() {{ {} }} }}","class C {{ m() {{ {} }} }}","namespace N {{ {} }}","declare namespace N {{ {} }}","{{ {} }}","if (a) {}","async function f() {{ {{ {} }} }}","async function f() {{ class C {{ static {{ {} }} }} }}","async function f() {{ function g() {{ {} }} }}","async function f() {{ namespace N {{ {} }} }}","async function f() {{ if (a) {} }}","switch (a) {{ case 1: {} }}","async function f() {{ switch (a) {{ default: {} }} }}","class C {{ static {{ async () => {{ {} }} }} }}","async function f() {{ () => {{ {} }} }}","try {{ {} }} catch {{}}"]
    A=["","","await @;\n","\nawait @;","await (x);\n","\nawait x;"]
    for d in D:
        for c in C:
            for _ in range(3):
                n,p=r.choice(KD if r.random()<.15 else K); a=r.choice(A); s=c.replace("{{","\2").replace("}}","\3").replace("{}",d).replace("\2","{").replace("\3","}")
                yield n,p+fill(r,s+a if a[:1]=="\n" else a+s)
def tmpl():
    r=random.Random(SEED+"-tmpl"); E=["await @","f(await @)","{ a: await @ }.a","(await @)","await @.x","await x","await @, b","a ? await @ : b","`${await @}`","async () => { await @ }","class { static { await @ } }","class { m() { await @ } }","class { a = await @ }","class { static [await @] = 1 }","class extends f(await @) {}","await @ as T","{ await @ }","[await @]","function () { await @ }","await (a)\n{}","await","","a b","a;","}","await @ }","{","await @ {","...a","@d","await @ x","a = await @","=> 1","(a)\n{}","{ ...await @ }","await {","await }","`","'","/","//c","/*c*/","await / x"]
    F=["`${%s}`","`a${%s}b`","`a${%s}b${%s}c`","t`${%s}`","t.u`a${%s}`","`${%s","`${%s}","`}${%s}`","`$${%s}`","`\\${%s}`","`${ %s }\n${ %s }`","x = `${%s}`","f(`${%s}`)","type T = `${%s}`","`${`${%s}`}`","class C { static { `${%s}` } }","class C { a = `${%s}` }","class C { [`${%s}`] = 1 }","enum E { a = `${%s}` }","import `${%s}`","`${%s}` b","`${%s}`\nb","(`${%s}`)\n{}","`${%s}`;}","`\\u${%s}`"]
    for i in range(12000):
        n,p=r.choice(K); s=r.choice(F)
        while "%s" in s: s=s.replace("%s",r.choice(E),1)
        yield n,p+fill(r,r.choice(["","","await @;\n","await (x);\n"])+s+r.choice(["",";","\n",";\nawait @;","\nawait x;\nf()"]),.45)
def longre():   # around the limit of 1000 characters
    r=random.Random(SEED+"-long"); S=["(await R) static","f(await R) yield","await R interface I {}","if (await R) g() interface I { a: 1 }","await R;\n}","await R x","const r = await R;\nlet let","await R;\nf(a b)","await R;\n[a:1]","await R;\nexport @a +","export @a +\nawait R","@a() +\nawait R;","await R;\nx = {a b}","await R;\n=> a","await R\n}","await R;\nclass C { a b c }","await R)","f(await R","[await R x]","`${await R}` x","await R;\nenum await {}","const { a = await R } = b","await R","await R;","await R;\nawait R;","class K{ static p = f(await R); m(){} }","await R;\nconst a b;","await R; f(a, ;","await R;\nswitch a","await R;\ntype T = ;","await R;\nfor (a of b c) d","(a = await R) => 1","{ await R }","x.y; await R; 1a","await R;\nimport a b","@d(await R) class C {}","await R;\nvar var","async function f() { await R }\n}","await R;\ndo a while b","await R;\n1 +;","await R;\n'abc","await R;\n(a)\n{}"]
    U=["x","a ","\\d","a.b","[a]","a,b","(a)","a+","ab|","a@b ","\\/","[/]","a-"," ","{1}","<a>"]
    for s in S:
        for u in U:
            for L in (10,900,996,997,998,999,1000,1001,1002,1003,1004,1200,3000):
                b=(u*(L//len(u)+1))[:L]; 
                try: re.compile(b)
                except Exception: b=u*(L//len(u))
                if b.endswith("\\"): b=b[:-1]
                n,p=r.choice(K); yield n,p+s.replace("R","/"+b+"/"+r.choice(["","g"]))
def tok(s): return re.findall(r"\s+|//[^\n]*|/\*.*?\*/|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`[^`]*`|[\w$]+|=>|\?\.|\.\.\.|[-+*/&|<>=!?]=?|.",s,re.S)
INS=WORDS[:90]+TOK[:50]+["await","await /x/","await (x)","await x","async","(",")","{","}","[","]",";",",","=>","@d","export","default"]
def mut(src,r,k):
    t=tok(src); idx=[i for i,x in enumerate(t) if x.strip()]
    for _ in range(k):
        if not idx: break
        i=r.choice(idx); q=r.random()
        if q<.34: t[i]=""
        elif q<.62: t[i]=t[i]+" "+r.choice(INS)+" "
        elif q<.74: t[i]=r.choice(INS)
        elif q<.86: t[i]=t[i]+t[i]
        else: j=r.choice(idx); t[i],t[j]=t[j],t[i]
    return "".join(t)
def real(kind,seed,N,noslash=False):
    r=random.Random(seed); pool=[]
    for q in ("AC-conformance","AC-compiler"):
        for l in open(f"/home/user/cktsd-cktsd2/cases/{q}.jsonl"):
            a=json.loads(l)
            if 20<len(a["source"])<900: pool.append(a["source"])
    for i in range(N):
        s=r.choice(pool).replace("\r\n","\n")
        s="\n".join(l for l in s.split("\n") if not l.startswith("//"))
        n,p=r.choice(K); L=s.split("\n"); q=r.random()
        for _ in range(r.choice([1,1,2])): L.insert(r.randint(0,len(L)),fill(r,r.choice(["await @;","const r = await @;","await @","await x;","await (x);","await f()","async function w() { await f(); }","f(await @);"]),.75) if not noslash else r.choice(["await x;","await f()","async function w() { await f(); }","await (x);","const r = await x;","for await (const a of b) c;"]))
        s="\n".join(L); k=r.choice([0,1,1,1,1,2]) 
        if k: s=mut(s,r,k)
        if noslash: s=s.replace("/","+")
        yield n,p+s
def realmut(): yield from real("r",SEED+"-real",26000)
def noslash(): yield from real("n",SEED+"-noslash",12000,True)
def soup():
    r=random.Random(SEED+"-soup"); V=[w for w in WORDS[:100]]+TOK+["(",")","{","}","[","]",";",",","await @","await @","await","await","=>","\n","\n","\n","@a","export","export","async","x","a","f(a)","class C {","}"]
    for i in range(14000):
        n,p=r.choice(K); yield n,p+fill(r," ".join(r.choice(V) for _ in range(r.randint(2,9))),.8)
import itertools
G0={"RA":(semi,5000),"RB":(semi2,4000),"RC":(exports,5000),"RD":(missing,5000),"RE":(border,5000),"RG":(arrow,9000),"RH":(names,2000),"RI":(tmpl,5000),"RK":(realmut,6000),"RL":(noslash,3000),"RM":(soup,6000)}
for q,(gg_,k) in G0.items():
    seen=set(); n=0
    with open(f"/home/user/tsd8-work/p7/cases/{PRE}{q[1]}.jsonl","w") as w:
        for a,s in gg_():
            if (a,s) in seen: continue
            seen.add((a,s)); n+=1; w.write(json.dumps({"name":a,"source":s})+"\n")
            if n>=k: break
    print(q,n,flush=True)
