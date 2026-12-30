"""attack: decorators of parameters, with await, in all kinds of functions and places"""
import json,random,sys
r=random.Random(sys.argv[1]); S=set(); out=[]
A=["await","await /x/","await /x","await 1","await a","await (a)","await[a]","await + 1","a, await","await()","{await}","{await: 1}","`${await}`","await => 1","async () => await","function(){ await }","class { m(@e(await) z) {} }","class { async m(@e(await) z) {} }","class { [await] = 1 }","a.await","await.a","yield","yield 1","await /x/g","await;","x"]
def dec(): return r.choice(["@d(%s)","@d(%s)","@d(%s)","@d(%s) @e","@e @d(%s)","@d(%s) @e(%s)","@(%s)","@d[%s]"]).replace("%s",r.choice(A),1).replace("%s",r.choice(A)) if r.random()<.85 else r.choice(["@await","@await.a","@await()","@await /x/","@a"])
def par(): return dec()+r.choice([" "," "," ","\n"])+r.choice(["x","x","x: T","x = 1","x = await","{a}","[a]","...x","public x","this","x?: T","readonly x","", "await","x = await /x/","async"])
def params(): return ", ".join(r.choice([par,par,lambda:"p",lambda:"p = 1",lambda:"p = await"])() for _ in range(r.choice([1,1,1,2,3])))
def fn():
    p=params(); m=r.choice(["m","async m","async *m","*m","constructor","set a","get a","static async m","static m","private async m","async [await]","async 'm'","#m","async #m"])
    q=r.random(); b=r.choice(["{}","{}","{ await }","{ await /x/ }",";"," : T {}"])
    if q<.5: return r.choice(["class C { ","class C { a = 1; ","export class C { ","export default class { ","x = class { ","abstract class C { ","declare class C { ","async function f() { class C { ","function f() { class C { ","@d(await) class C { ","class A extends (class { "])+f"{m}({p}) {b}"+r.choice([" }"," b }"," [await /x/] = 1 }"," async n(@d(await) y) {} }"])
    if q<.65: return r.choice(["({ ","x = { "])+f"{m}({p}) {{}}"+r.choice([" })"," }"])
    if q<.8: return r.choice(["function f","async function f","function* f","async function* f","export async function f","export default async function","export function f","x = async function","x = function","(async function"])+f"({p}) {b}"
    return r.choice(["async ","","x = async ","x = ","export default async ","f(async "])+f"({p}) => "+r.choice(["1","{}","await","await /x/"])+r.choice(["",")"])
while len(out)<int(sys.argv[2]):
    s=r.choice(["","","","await /x/;\n","export {};\n","await x\n"])+fn()+r.choice(["","","\nawait /x/;","\nawait x","\nf(await)"])
    if s not in S: S.add(s); out.append({"name":r.choice(["x.mts","x.mts","x.ts","x.cts","x.tsx"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
