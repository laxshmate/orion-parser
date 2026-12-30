"""grids: every place of a name x every word, plain and with an escape; two words in a row; comments and line breaks at every place of accepted statements"""
import itertools,random
CW="abstract accessor any as asserts assert async await bigint boolean constructor declare defer from get global infer is keyof let module namespace never number object of out override package private protected public readonly require satisfies set static string symbol type undefined unique unknown using yield interface implements intrinsic target meta a".split()
RW="break case catch class const continue debugger default delete do else enum export extends false finally for function if import in instanceof new null return super switch this throw true try typeof var void while with".split()
PL=["let @ = 1;","var @;","const { @ } = a;","const { a: @ } = a;","const { @: a } = a;","const { ...@ } = a;","const [@, ...a] = b;","let @: T;","function @() {}","function f(@) {}","function f(@: T) {}","function f(@?) {}","function f(...@) {}","function f(public @) {}","function f({ @ }) {}","function f(this: T, @ = 1) {}","(@) => 1;","(@, a) => 1;","(@: T) => 1;","(@): T => 1;","(@ = 1) => 1;","@ => 1;","async @ => 1;","async (@) => 1;","async (@: T): Promise<@> => 1;","x = function @() {};","x = async function @() {};","class @ {}","abstract class @ {}","class @<T> extends @ {}","x = class @ {};","class C extends @ {}","class C extends @.@ {}","class C implements @ {}","interface @ {}","interface I extends @, @.a {}","type @ = 1;","type T = @;","type T = @.@;","type T = @<@>;","type T = @[];","type T<@> = 1;","type T<in @> = 1;","type T<const @ extends @ = @> = 1;","function f<@>() {}","enum @ {}","enum E { @ }","enum E { @ = 1, b }","const enum @ { a }","declare enum @ {}","namespace @ {}","namespace @.@ {}","namespace a.@ {}","module @ {}","declare module @ {}","declare namespace @ {}","declare let @: T;","declare function @(): @;","declare class @ {}","declare type @ = 1;","declare interface @ {}","declare const enum @ {}","declare abstract class @ {}","import @ from 'm';","import type @ from 'm';","import @, { a } from 'm';","import { @ } from 'm';","import { a as @ } from 'm';","import { @ as a } from 'm';","import { type @ } from 'm';","import { type @ as a } from 'm';","import { type a as @ } from 'm';","import type { @ } from 'm';","import * as @ from 'm';","import type * as @ from 'm';","import @ = a.@;","import @ = require('m');","import type @ = a.b;","import type @ = require('m');","export import @ = a;","export { @ };","export { @ as a };","export { a as @ };","export { @ } from 'm';","export { @ as @ } from 'm';","export { type @ };","export { type @ as @ };","export type { @ };","export * as @ from 'm';","export type * as @ from 'm';","export default @;","export = @;","export as namespace @;","export let @ = 1;","export function @() {}","export class @ {}","export enum @ {}","export type @ = 1;","export interface @ {}","export namespace @ {}","export default function @() {}","export default class @ {}","export default abstract class @ {}","export default interface @ {}","export default async function @() {}","@: a;","@;","@.a;","a.@;","a?.@;","a!.@;","@();","@(a);","@ (a, b);","@[a];","@`x`;","@!;","@++;","@ = 1;","@ += 1;","(@);","[@];","[@] = a;","({ @ });","({ @ } = a);","({ @: 1 });","({ @() {} });","({ get @() { return 1 } });","({ set @(a) {} });","({ async @() {} });","({ *@() {} });","({ async *@() {} });","({ @ = 1 } = a);","({ a: @ } = b);","new @;","new @();","new @.a<T>();","new.target;","a + @;","@ + a;","@ in a;","@ instanceof a;","@ as T;","a as @;","a satisfies @;","@ satisfies @;","<@>a;","typeof @;","void @;","delete @.a;","!@;","-@;","a ? @ : b;","@ ? a : @;","a ? (@) : b;","a ? (@) : b => c;","a ? b : @;","`${@}`;","@<T>(a);","@<T>`x`;","f<@>(a);","f<@.a>();","f(@);","f(...@);","if (@) a;","while (@) a;","do a; while (@)","for (@ of a) ;","for (@ in a) ;","for (@;;) ;","for (let @ of a) ;","for (const @ of a) ;","for (let @ = 1;;) ;","for (var @ in a) ;","for (using @ of a) ;","for (using @ = a;;) ;","for (await using @ of a) ;","for (@.a of b) ;","for (const a of @) ;","switch (@) { case @: a }","return @;","throw @;","try {} catch (@) {}","using @ = a;","await using @ = a;","class C { @ }","class C { @; }","class C { @ = 1 }","class C { @: T }","class C { @?: T }","class C { @!: T }","class C { @() {} }","class C { @?() {} }","class C { static @ }","class C { static @() {} }","class C { get @() { return 1 } }","class C { set @(a) {} }","class C { async @() {} }","class C { *@() {} }","class C { public @ }","class C { readonly @ = 1 }","class C { accessor @ }","class C { declare @: T }","class C { private static @ }","class C { #@ }","class C { a = @ }","class C { [@]() {} }","class C { [@] = 1 }","class C { [@: string]: T }","class C { static [@: string]: T }","class C { constructor(public @) {} }","class C { constructor(readonly @: T) {} }","class C { constructor(private readonly @ = 1) {} }","class C { a: @ }","class C { a(): @ { } }","class C { a(@) {} }","abstract class C { abstract @; }","abstract class C { abstract @(): @; }","class C { static { @; } }","class C { static { @: a } }","interface I { @ }","interface I { @: T }","interface I { @?: T; b }","interface I { @(): T }","interface I { @<T>(a): T }","interface I { readonly @: T }","interface I { get @(): T }","interface I { set @(a) }","interface I { [@: string]: T }","interface I { [@]: T }","interface I { readonly [@: string]: T }","interface I { (@: T): @ }","interface I { new (@): @ }","type T = { @: @ };","type T = { [@ in a]: b };","type T = { [a in @]: b };","type T = { [a in b as @]: c };","type T = { readonly [@ in keyof @]?: @[@] };","type T = [@];","type T = [@: a];","type T = [@?: a];","type T = [...@: a];","type T = [...@];","type T = [@?];","type T = (@) => 1;","type T = (@: a) => @;","type T = (@?: a, ...b) => c;","type T = (@, a) => 1;","type T = new (@) => 1;","type T = <@>() => @;","type T = (@);","type T = (@)[];","type T = @ | a;","type T = a & @;","type T = keyof @;","type T = readonly @[];","type T = unique @;","type T = typeof @;","type T = typeof @.@;","type T = typeof a.@<b>;","type T = a[@];","type T = @[a];","type T = @ extends @ ? @ : @;","type T = a extends infer @ ? @ : b;","type T = a extends infer @ extends b ? c : d;","type T = a extends (infer @)[] ? c : d;","type T = `${@}`;","type T = import('m').@;","type T = import('m').@<a>;","type T = import('m').a.@;","function f(a): @ {}","function f(@): @ is T {}","function f(@): asserts @ {}","function f(@): asserts @ is T {}","function f(a): a is @ {}","function f(this: @) {}","type T = (@) => @ is a;","type T = (a) => asserts @;","interface I { a(): @ is T }","class C { a(): this is @ {} }","@@ class C {}","@@() class C {}","@@.a class C {}","@a.@ class C {}","class C { @@ a }","class C { @@ a() {} }","class C { a(@@ b) {} }","class C { @@ @ }","@(@) class C {}","declare global { let @; }","declare module 'm' { export let @: T; }","namespace N { export let @; }","namespace N { @; }","function f() { @; }","function f() { let @; }","function f() { type @ = 1; }","async function f() { @; }","async function f() { type T = @; }","async function f() { let a: @; }","function* g() { @; }","function* g() { type T = @; }","async function f() { (@) => 1; }","async function f() { x = { @: 1 } }","async function f() { x = { @() {} } }","async () => { class C { @ } }","async () => { class @ {} }","function* g() { interface @ {} }","async () => { interface @ {} }","async () => { enum E { @ } }","async () => { let { @: a } = b }","async () => a.@;","() => @;","() => @.a;","async () => { @: a }","label: @;","{ @ }","{ @: 1 }","if (a) @; else @;","@\na;","a\n@;","a\n@\nb;","let a\n@ = 1;","x = <@>a</@>;","x = <@/>;","x = <@.@/>;","x = <a.@ b/>;","x = <a @/>;","x = <a @='b'/>;","x = <a @={b}/>;","x = <a @:@='c'/>;","x = <@:@/>;","x = <a {...@}/>;","x = <a>{@}</a>;","x = <a>@</a>;","x = <a<@>/>;","import a from 'm' with { @: 'b' };","import('m', { with: { @: 'b' } });","export * from 'm' with { @: 'b' };","type T = import('m', { with: { @: 'b' } });","function f(@@ a) {}","f(@ => @);","f(async @ => @);","x = { ...@ };","x = @ => @;","x = { @ };","x = [...@];","let a = @, b = @;","let a: @ = @;","let a = <T>(@) => 1;","let a = <T,>(@) => 1;","let a = <@>(a) => 1;","let a = <@,>(a) => 1;","let a = <@ extends T>(a) => 1;"]
def esc(r,w):
    if w.startswith("\\"): return w
    i=r.randrange(len(w)); return w[:i]+r.choice(["\\u%04x","\\u{%x}"])%ord(w[i])+w[i+1:]
AF=["","","\nexport {};","\nexport {};","\nawait 0;\nexport {};"]; EX=["x.ts","x.ts","x.ts","x.mts","x.cts","x.tsx","x.d.ts"]
def W(r):
    while True:
        P=[(p,w,k) for p in PL for w in CW for k in (0,0,1)]+[(p,w,k) for p in PL for w in RW for k in (0,1)]; r.shuffle(P)
        for p,w,k in P:
            w2=esc(r,w) if k else w; s=""
            n=p.count("@@"); parts=p.replace("@@","\0").replace("@a.","\1").replace("@(@)","\2")
            s=parts.replace("@",w2).replace("\0","@"+w2).replace("\1","@a.").replace("\2","@("+w2+")")
            f="x.tsx" if "<a" in p and "x =" in p or "x = <" in p else r.choice(EX)
            yield f,r.choice(["","","","'use strict';\n","class Q { static {} }\n","import 'q';\n"])+s+r.choice(AF)
MODS="abstract accessor async const declare default export in public private protected readonly static out override".split()
P2=["class C { [@] }","class C { [@]: T }","class C { [@: T]: T }","class C { [@?]: T }","class C { [@, a]: T }","class C { [@ = 1]: T }","interface I { [@] }","interface I { [@]: T }","interface I { [@: T]: T }","type T = { [@] }","type T = { [@]: T }","type T = { [@ in a]: T }","type T = (@) => 1","type T = (@: T) => 1","type T = (@, a) => 1","type T = (@?) => 1","type T = [@]","type T = [@: a]","type T<@> = 1","type T<@ extends a> = 1","function f<@>() {}","class C<@> {}","interface I<@> {}","function f(@) {}","function f(@: T) {}","function f(@, a) {}","function f(@?: T) {}","function f(@ = 1) {}","(@) => 1","(@): T => 1","(@: T) => 1","(@, a) => 1","async (@) => 1","x = { @ }","x = { @: 1 }","x = { @() {} }","x = { @, a }","x = { @ = 1 }","({ @ } = a)","let { @ } = a","let { @: a } = b","let [@] = a","class C { @ }","class C { @; }","class C { @() {} }","class C { @ = 1 }","class C { @: T }","class C { @?: T }","class C { @<T>() {} }","class C { constructor(@) {} }","class C { constructor(@: T, a) {} }","class C { constructor(@ = 1) {} }","class C { m(@) {} }","class C { set a(@) {} }","interface I { @ }","interface I { @: T }","interface I { @() }","type T = { @ }","type T = { @: T }","type T = { @(): T }","enum E { @ }","@","@;","@ = 1","@ a","@ a = 1","@ class C {}","@ function f() {}","@ enum E {}","@ namespace N {}","@ interface I {}","@ type T = 1","@ let a","@ const a = 1","@ var a","@ { a }","@ (a)","@ [a]","@ import a = b","@ abstract class C {}","namespace N { @ }","declare namespace N { @ }","declare module 'm' { @ a }","{ @ }","label: @","if (a) @","import { @ } from 'm'","import @ from 'm'","export { @ }","export { @ } from 'm'","import type { @ } from 'm'","import type @ from 'm'","type T = @","type T = @[]","let a: @","a as @","f<@>()","<@>a","for (@ of a) ;","for (@ in a) ;","for (@ = 1;;) ;","for (let @ of a) ;","() => @","a.@","new @","typeof @","type T = typeof @","type T = keyof @","type T = a extends @ ? b : c","type T = `${@}`","function f(): @ {}","class C extends @ {}","class C implements @ {}","class @ {}","interface @ {}","enum @ {}","namespace @ {}","type @ = 1","let @ = 1","function @() {}"]
def V(r):   # two or three words in a row at each place
    A=MODS+CW+["this","new","enum","function","class","'s'","1","#p","[a]","{ a }","...a","@d","*","a","if","import","var","null"]
    while True:
        p=r.choice(P2); k=r.choice([2,2,2,3]); ws=[r.choice(MODS)]*(r.random()<.7); ws+=[r.choice(A) for _ in range(k-len(ws))]
        if r.random()<.1: ws=[esc(r,w) if w.isalpha() and r.random()<.5 else w for w in ws]
        yield r.choice(EX),p.replace("@",r.choice([" "," "," ","\n"]).join(ws))+r.choice(AF)
def L(r):   # a line break or a comment at each place of accepted statements
    from gens import TK; WW=["a","T","type","async","await","get","of"]; TR=["\n","\n","/**/","/*\n*/","//c\n","\u2028","\r\n"]
    while True:
        P=list(PL); r.shuffle(P)
        for p in P:
            s=p.replace("@@","@a").replace("@",r.choice(WW)) if "@@" not in p and "@a." not in p else p.replace("@@","@a")
            t=[x for x in TK.findall(s)]; k=r.choice([1,1,2,9]); 
            for _ in range(k):
                i=r.randrange(len(t)+1); t.insert(i,r.choice(TR))
            yield ("x.tsx" if "x = <" in p else r.choice(EX)),"".join(t)+r.choice(AF)
GEN3=dict(W=W,V=V,L=L)
import os,json
ROOTS=["/home/user/cktsd5/new5","/home/user/cktsd5","/home/user/cktsd5/third_party","/home/user/cktsd2-new","/home/user/cktsd2-new/third_party","/home/user/cktsd2-tsd3","/home/user/cktsd-cktsd2"]
def oldset(part):
    gs=open("/home/user/cktsd5/new5/groups.txt").read().split()+["Z"+c for c in "ABCDEFGHIJKLMNOPQ"]
    for i,g in enumerate(gs):
        for q in ROOTS:
            p=f"{q}/cases/{g}.jsonl"
            if os.path.exists(p): break
        else: print("MISSING",g); continue
        for l in open(p):
            a=json.loads(l); yield a["name"],a["source"]
GEN3["OLD0"]=lambda r: itertools.islice(oldset(0),0,None,2); GEN3["OLD1"]=lambda r: itertools.islice(oldset(0),1,None,2)
def R(r):   # accepted real code and grammar output with escapes in some words
    import gens2,gens; it=gens2.pieces(r,gens2.REAL,1200); g=gens2.P(r); import re
    while True:
        if r.random()<.5: n,s=next(it); n=gens.ext(r,n)
        else: n,s=r.choice(EX+["x.ts"]),g.stmts(1,2)
        t=gens.TK.findall(s); k=[i for i,x in enumerate(t) if re.fullmatch(r"[A-Za-z_$][\w$]*",x)]
        if not k or len(s)>1500: continue
        for i in r.sample(k,min(len(k),r.choice([1,1,2,4]))):
            if t[i] in RW and r.random()<.8: continue
            t[i]=esc(r,r.choice(CW) if r.random()<.5 and t[i] not in RW else t[i])
        yield n,"".join(t)+r.choice(AF)
HB=["a","a.b","a?.b","a?.[b]","a?.()","a?.b.c","a!","new a","new a()","new a.b","(a)","(a?.b)","f()","f`x`","super.a","this","null","1","'s'","`t`","[a]","{}","{a}","class {}","class extends a<T> {}","function () {}","function () {}()","import('m')","import.meta","a[b]","a!.b","a?.b!","new.target","await a","await","yield","async","async()","/x/","a++","-a","a as b","a = b","a, b","@d class {}","#p","any","object","string","void","undefined","typeof a","<T>a","a<T>.b","a<T>()","a<T>`x`","new (a)","new new a","a.if","a.b.c","(a, b)","(a => 1)","a?.b()","a?.b[c]","a?.<T>()","new a?.b","new a<T>()","a<T>?.b","a\n.b"]
HT=["","","<T>","<T,>","<>","<T, U>","<T<U>>","<T<U<V>>>","<T>()","<T><U>","\n<T>","<(a) => b>","<[a, b]>","<{ a: 1 }>","<typeof a>","<'s'>","<infer U>","<T","T>","<<T>(a: T) => b>","<T>.a","<T>!","<T> [a]","<T>`x`"," <T> ","/*c*/<T>"]
HC=["class C extends @ {}","class C extends @ { a }","x = class extends @ {}","class extends @ {}","export default class extends @ {}","abstract class C<T> extends @ {}","class C extends @ implements a {}","class C implements @ {}","class C implements a, @ {}","class C implements @, a<T> {}","interface I extends @ {}","interface I extends @, a {}","interface I extends a<T>, @ { a: 1 }","declare class C extends @ {}","@d class C extends @ {}".replace("@d","\0d"),"x = @;","x = @","(@);","f(@, a);","x = @ + 1;","x = [@];","new (@);","`${@}`;","@;","x = @\ny;","if (@) a;","() => @;","const { a = @ } = b;","class C { a = @; }","class C { [@] = 1 }","class C { @d(@) a }".replace("@d(@","\0d(@"),"\0(@) class C {}","\0@ class C {}","\0@\nclass C {}","class C { \0@ a }","class C { \0@ a() {} }"]
def T_(r):  # expressions with type arguments in heritage clauses, decorators and elsewhere
    while True:
        c=r.choice(HC); s=c.replace("@",r.choice(HB)+r.choice(HT)+(r.choice(HT) if r.random()<.15 else "")).replace("\0","@")
        if r.random()<.12: s="async function q() { "+s+" }"
        elif r.random()<.05: s="function* q() { "+s+" }"
        yield r.choice(EX+["x.tsx"]),s+r.choice(AF)
PR=["a: @","a?: @","...a: @","this: @","@d a: @","{ a }: @","[a]: @","a = 1"]
def Y(r):   # random types in every place
    import gens2; g=gens2.P(r)
    TP=["type T = @;","let a: @;","let a: @ = 1;","function f(a: @): @ {}","(a: @): @ => 1;","x = a as @;","x = <@>a;","f<@>(a);","class C { a: @; b(c?: @): @ {} }","interface I { a: @; (b: @): @ }","type T<U extends @ = @> = @;","a satisfies @ ? 1 : 2;","x = a ? (b as @) : c;","x = a ? (b): @ => 1 : 2;","x = async <T,>(a: @): Promise<@> => 1;","declare function f(a: @): a is @;","type T = (a: @) => @;","type T = new () => @;","type T = [@, a?: @, ...@];","type T = { [K in @ as @]: @ };","type T = @ extends @ ? @ : @;","new a<@>(b);","x = a<@>;","x = a<@>`t`;","class C extends a<@> {}","type T = `${@}`;","export default a as @;","for (const a of b as @) ;","type T = typeof a<@>;","type T = import('m', { with: { 'resolution-mode': 'import' } }).a<@>;","let a: @, b: @;","abstract class C { abstract a(): @; get b(): @; }","enum E { a = <@>1 }","type T = @\ntype U = @","let a: @\n(b)","let a: @\n[b]","let a: @\n<T>b"]
    while True:
        s=r.choice(TP)
        while "@" in s: g.d=r.choice([1,2,3,4]); s=s.replace("@",g.t().replace("@","\0"),1)
        s=s.replace("\0","@")
        if len(s)>800: continue
        if r.random()<.2:
            from gens import TK,tokmut; t=TK.findall(s); tokmut(r,t); s="".join(t)
        yield r.choice(EX),s+r.choice(AF)
GEN3.update(R=R,T=T_,Y=Y)
def AW(r):  # the other generators in a file whose text holds "await" and that is a module
    import gens; G=[gens.GEN[k](random.Random(r.random())) for k in "WTYVOQLHGMR"]
    while True:
        n,s=next(r.choice(G)); 
        yield n,r.choice(["","export {};\n","// await\n"])+s+r.choice(["\nawait 0;\nexport {};","\nexport {}; // await","\nimport.meta.await;","\nexport const await1 = 1;","\nexport { a as await };","\nexport async function q1() { await a }"])
GEN3["AW"]=AW
def BAD(r):
    import glob
    for f in sorted(glob.glob("/home/user/cktsd7/res/*.bad.jsonl")):
        if "smoke" in f: continue
        for l in open(f): a=json.loads(l); yield a["name"],a["source"]
GEN3["BAD"]=BAD
GEN3["OLDS"]=lambda r: itertools.islice(oldset(0),r.randrange(16),None,16)
def FILE(r):
    for l in open(os.environ["CASES"]): a=json.loads(l); yield a["name"],a["source"]
GEN3["FILE"]=FILE
def MINE(r):
    import sys; sys.path.insert(0,"/home/user/wt/tsd8/tools/conformance"); import random_typescript as R
    while True: yield from R.inputs(r.random(),1000)
GEN3["MINE"]=MINE
