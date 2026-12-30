import json,random
r=random.Random(__import__("sys").argv[1]); C=[]
A="-- ++ --- ---- ++++ -- -- ++-- -- +a --!a ++~a --<T>a ++typeof_a ++delete_a ++void_a ++await_a -----a -- -a ++-a ---a a---- a--++ a++b".split(" ")
A=[a.replace("_"," ") for a in A]+["-- --b","-- ++ --","++ \n--","--\n-- b","-- - -a","++++++","------------a","-- <T>a","-- <","++ typeof b"]
R=["/%s/","/%s;/","/%s,/","/%s)/","/%sa/","/%s.x/","/a%s/","/a%sb/","/[%s]/","/{%s}/","/(%s)/","/(%s/"]
W=["await %s;","(await %s)","f(await %s);","`${await %s}`;","[await %s]","x = await %s","{ await %s }","if (await %s) a;","const a = await %s;","class K{ p = f(await %s) }","({a: await %s})","await x; %s","f(%s);","while(await %s) {}","export default await %s;","a[await %s]","async () => { await %s }"]
T=["","\nstatic\n}","\na b;","\nexport {};","\nx = ;","; static\n}","\n}","\nlet x: = 1;"]
for i in range(4000):
    a=r.choice(A); s=r.choice(W)
    e=(r.choice(R)%a) if r.random()<.75 else a
    s=s%e; s=r.choice(["","await /x/;\n","let q;\n"])+s+r.choice(T)
    C.append({"name":r.choice(["x.mts","x.ts","x.cts","x.tsx"]),"source":s})
C=[c for c in {(c["name"],c["source"]):c for c in C}.values()]
open("cases/"+__import__("sys").argv[2]+".jsonl","w").writelines(json.dumps(c)+"\n" for c in C); print(len(C))
