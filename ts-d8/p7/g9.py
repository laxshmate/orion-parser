import json,random
r=random.Random(__import__("sys").argv[1])
T="a b c 1 'x' ( ) [ ] { } . , ; : ? ?. ?? + - * % ** ++ -- ! ~ = == === != < > <= => << && || & | ^ @ # ... += in of as is if for do try new let const var class this super null true typeof void delete async static function export import enum type return throw case default with extends public declare abstract get set using satisfies instanceof \\d \\w \\. ` ${ a.b f(a) a=b {a:1} [a,b] (a,b) /*c*/ \\/ $ _ a? a?: @a @a() <T> </T> 0x1 1_0 1e3".split(" ")
W=["await /%s/;","(await /%s/)","f(await /%s/);","`${await /%s/}`;","[await /%s/];","x = await /%s/g;","{ await /%s/ }","if (await /%s/) a;","const a = await /%s/;","class K { p = f(await /%s/) }","({a: await /%s/});","while (await /%s/) {}","export default await /%s/;","a[await /%s/];","async () => { await /%s/ };","@a(await /%s/) class D {}","class K { [await /%s/]() {} }","function f(a = await /%s/) {}","enum E { A = await /%s/ }","namespace N { await /%s/ }","switch (a) { case await /%s/: b }","for (await /%s/;;) a;","return await /%s/;","throw await /%s/;","class C extends f(await /%s/) {}","(a = await /%s/) => 1;","type T = await /%s/;","do a; while (await /%s/)","l: await /%s/","await a.b(/%s/);"]
E=["","\nf(a);","\nstatic\n}","\na b;","\nexport {};","\nx = ;","\n}","\nlet x: = 1;","\nclass C { a b c }","\n(a)\n{}","\nawait /x/;","\nawait f();","\nlet await = 1;"]
C={}
while len(C)<9000:
    e=r.choice([""," "]).join(r.choice(T) for _ in range(r.randint(1,7)))
    if e[0] in "/*": continue
    s=r.choice(["","","await /x/;\n","let q;\n","export {};\n"])+r.choice(W).replace("%s",e)+r.choice(E)
    n=r.choice(["x.mts","x.ts","x.ts","x.cts","x.tsx"]); C[n,s]=1
open("cases/"+__import__("sys").argv[2]+".jsonl","w").writelines(json.dumps({"name":n,"source":s})+"\n" for n,s in C)
