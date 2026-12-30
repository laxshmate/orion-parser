"""show.py KINDREGEX NAME...: the programs behind out/NAME.me.json"""
import sys,json,re,os,glob
rx=re.compile(sys.argv[1]); W="-w" in sys.argv
for nm in sys.argv[2:]:
    if nm=="-w": continue
    I=[i for i in json.load(open("/home/user/ja1i-work/out/%s.me.json"%nm)) if rx.match(i[0])]
    S={p.partition("\n")[0]:p.partition("\n")[2] for p in open("/home/user/ja1i-work/b/%s.b"%nm,newline="").read().split("\1") if p}
    d={}
    for i in I: d.setdefault(i[1],[]).append(i)
    for n,l in d.items():
        s=S[n].split("\2"); print("###",nm,n); print(s[0].strip())
        if W: 
            for w in s[1:]: print("   ::",w.replace("\3","\n   >> ").replace("\n"," ")[:600])
        for i in l: print("    ",i[0],i[2],i[3],i[4],"|",i[5])
