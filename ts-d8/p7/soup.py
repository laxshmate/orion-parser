"""attack: random rows of tokens of the whole language"""
import json,random,sys
r=random.Random(sys.argv[1])
K="abstract accessor any as asserts async await break case catch class const continue debugger declare default delete do else enum export extends finally for from function get global if implements import in infer instanceof interface is keyof let module namespace never new null of out override private protected public readonly require return satisfies set static super switch this throw try type typeof undefined unique using var void while with yield true".split()
O="{ } ( ) [ ] < > ; , . ... ?. ? : = => + - * / % ** ++ -- ! ~ & | ^ && || ?? += /= << >> @ # == < > ( ) { } ; ,".split()
A=["a","b","T","x","'s'","1","1n","`t`","`a${","}b`","/x/","/a,b/","#p","\n","\n","\n","//c\n","/*c*/","await /x/","await x","@a","<T>","<a>","</a>","{}","()","(a)","[a]","a: T","=> 1"]
S=set(); out=[]
P=["","","","await /x/;\n","export {};\n","class C { ","function f(","type A = ","x = ","for (","interface I { ","async function g() { ","enum E { ","import ","export ","let ","x = <"]
while len(out)<int(sys.argv[2]):
    n=r.choice([1,2,3,3,4,5,6,8,12]); s=r.choice(P)+"".join(r.choice(r.choice([K,O,O,A,A]))+r.choice([" "," "," ","\n",""]) for _ in range(n))+r.choice(["","",";"," }"," ) }","\nawait /x/;","\nexport const c = await /x/;"])
    if s not in S: S.add(s); out.append({"name":r.choice(["x.ts","x.ts","x.mts","x.cts","x.tsx","x.d.ts"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
