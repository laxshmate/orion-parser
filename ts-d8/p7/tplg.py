import json,random,sys
r=random.Random(sys.argv[1]); S=set(); out=[]
E=["\\x","\\x4","\\x41","\\u","\\u12","\\u0041","\\u{","\\u{61}","\\u{zz}","\\u{110000}","\\u{61","\\0","\\01","\\08","\\1","\\8","\\\\","\\n","\\\n","\\\r\n","\\`","\\$","${b}","${`x`}","$","{","}","x","u","4","a","\n","\r\n","\\\u2028","\\u{D800}","\\uD83D\\uDE00","\\uD83D","\\u{1F600}","\u00e9","'"]
while len(out)<int(sys.argv[2]):
    s=r.choice(["a","a","a.b","a?.b","f()","@a","new a","await a","type T = ","type T = a","", "a<T>"])+"`"+"".join(r.choice(E) for _ in range(r.randint(0,6)))+"`"+r.choice(["",";"," class C {}","\nawait /x/;"])
    if s not in S: S.add(s); out.append({"name":r.choice(["x.ts","x.mts","x.tsx"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
