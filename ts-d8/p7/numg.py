import json,random,sys
r=random.Random(sys.argv[1]); S=set(); out=[]
N=["1","1.","1.5","0x1","1e5","01","08","1n","1_","0b1",".5","1e","0"]; P=["n","a","\\u{61}","\\u0061","𠀀","é","\\u{20000}","\\ud840\\udc00","e","_","1","$","\\u{6e}","\\u006e","\\u{","\\u{61","n","x"]
while len(out)<int(sys.argv[2]):
    s=r.choice(["","x = ","𠀀 = ","'𠀀';","a."])+r.choice(N)+"".join(r.choice(P) for _ in range(r.randint(1,5)))+r.choice([""," ;","\nawait /x/;"])
    if s not in S: S.add(s); out.append({"name":r.choice(["x.ts","x.mts"]),"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
