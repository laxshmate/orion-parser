import sys,json,re
I=json.load(open("/home/user/ja1i-work/out/%s.me.json"%sys.argv[1])); S={p.partition("\n")[0]:p.partition("\n")[2] for p in open("/home/user/ja1i-work/b/%s.b"%sys.argv[1],newline="").read().split("\1") if p}
seen=set(); a,b=int(sys.argv[3]),int(sys.argv[4]); k=0
for i in I:
    if not re.match(sys.argv[2],i[0]) or i[1] in seen: continue
    seen.add(i[1]); k+=1
    if a<=k<=b:
        s=S[i[1]].split("\2"); print("###",i[1]); print(s[0].strip()); print("  >>",s[1].replace("\3","\n  >> ")[:700] if "-w" in sys.argv else "")
        for j in I:
            if j[1]==i[1]: e=int(re.sub(r"\D","",j[2])); print("   ",j[0],j[2],j[3][:20],j[4],s[0][max(0,e-25):e]+"^"+s[0][e:e+12])
