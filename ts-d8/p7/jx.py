"""attack: JSX, types of JSDoc, regular expressions with wrong contents"""
import json,random,sys
r=random.Random(sys.argv[1]); S=set(); out=[]
J=["<a>","</a>","<a.b>","</a.b>","<a:b>","</a:b>","<a-b c-d>","</a-b>","<>","</>","<a","/>",">","</","<a b='c'>","<a b=\"&amp;\"/>","<a b={c}>","<a {...b}>","<a b=<c/>>","<A<T>>","</A>","<a b","=","{","}","{/* c */}","{...a}","{a}","&lt;","text","'","\"","\n","&","//x","/*c*/","<!--","...","<a b=`c`/>","<this/>","<this.a>","</this.a>","<a.b-c/>","<a\\u0062/>","< a >","< / a >","<a / >","1","@a","<T,>","<T extends U>","(a: T)","=> <a/>","async","await x","await /x/","a","b.c",";","=>",":","? <a/> : <b/>","&& <a/>","</b>","<b>","<c/>"]
D=["?","!","*","??","string","T","T[]","function(a, b): c","function()","function(new: T)","function(this: T, ...a)","T?","T!","?T","!T","*","[a: ?T, b?]","{a: ?T}","Array.<T>","(a?: T!)","|","&","null","...T","...","=","T=","(","[",")","]","{","}","{a?: *}","typeof a","keyof T","module:a","'s'",",","<T>","<","asserts a is ?T","this is T?","infer U","extends"]
X=["(","(?<a>","(?<a","(?:","(?=","(?!","(?<=","(?i:","(?-i:","(?ii:","(?z:",")","[","]","[a-","[b-a]","[^","{","{1}","{2,1}","{1,","*","+","?","**","|","\\1","\\2","\\k<a>","\\k<b","\\k","\\p{L}","\\p{X}","\\P{Script=Greek}","\\p","\\u{61}","\\u{zz}","\\u00","\\x4","\\cA","\\c","\\d","\\D-a","\\-","\\_","\\9","\\0","\\01","a","b","-","&&","--","^","$",".","\\q{ab}","\\/","@"]
F=["","g","u","v","uv","gg","y","s","d","z","i","m","gimsuy","U"]
while len(out)<int(sys.argv[2]):
    q=r.random(); j=lambda L,n: "".join(r.choice(L)+r.choice(["",""," "]) for _ in range(r.randint(1,n)))
    n=r.choice(["x.tsx","x.tsx","x.tsx","x.ts"])
    if q<.4: s=r.choice(["x = ","","return ","f(","const a = ","class C { b = ","await /x/; "])+j(J,8)
    elif q<.6: s=r.choice(["type A = ","let x: ","function f(a: ","x as ","f<","class C { a: ","type A = (a: b) => ","interface I { a: "])+j(D,4)
    else:
        n=r.choice(["x.ts","x.mts","x.cts","x.tsx"]); s=r.choice(["","x = ","f(","[","await ","a / ","class C { a = ","`${"])+"/"+"".join(r.choice(X) for _ in range(r.randint(1,5)))+"/"+r.choice(F)
    s+=r.choice(["","",";",")","}","\nawait /x/;","\nlet = ;"," a b"])
    if r.random()<.1: s="export {};\n"+s
    if s not in S: S.add(s); out.append({"name":n,"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
