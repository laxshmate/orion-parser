"""attack: real code cut behind a random token, before a statement that is read again"""
import json,random,sys,re
r=random.Random(sys.argv[1]); src=[]
for g in ("ZK","ZL","YE","W7","Y9"): src+=[json.loads(l) for l in open(f"cases/{g}.jsonl")] if __import__("os").path.exists(f"cases/{g}.jsonl") else [json.loads(l) for d in ("/home/user/tsd6-work","/home/user/cktsd5","/home/user/tsd5-work") for f in [f"{d}/cases/{g}.jsonl"] if __import__("os").path.exists(f) for l in open(f)]
print(len(src)); W=re.compile(r"\s+|//[^\n]*|/\*.*?\*/|[\w$]+|=>|\.\.\.|\?\.|&&|\|\||\?\?|[<>=!]==?|'[^'\n]*'|\"[^\"\n]*\"|.",re.S); S=set(); out=[]
E=["\nexport const c = await /x/;","\nawait /a.b/;","\nexport const c = await x"," export default await x;","\nimport 'm'; await x","\n@d(await /x/) class Q {}","\n;await /x/","\nexport { a }; await /[/]/"]
while len(out)<int(sys.argv[2]):
    x=r.choice(src); s=x["source"]
    if len(s)>3000: continue
    t=W.findall(s); i=r.randrange(1,len(t)+1); j=max(0,i-r.choice([5,10,20,40,80,9999])) 
    s="".join(t[j:i]).rstrip()+r.choice(E)
    if s not in S: S.add(s); out.append({"name":x["name"].replace(".d.",".") ,"source":s})
open(sys.argv[3],"w").writelines(json.dumps(x)+"\n" for x in out)
