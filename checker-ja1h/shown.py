import sys,re
S={}
for f in sys.argv[2:]:
    S.update({p.partition("\n")[0]:p.partition("\n")[2].split("\2")[0] for p in open(f,newline="").read().split("\1") if p})
for l in open(sys.argv[1]):
    r=l.rstrip("\n").split("\t")
    if r[0]!="NONE": continue
    s=S[r[2]]; k=r[3]
    if k[0]=="v": print(r[2],r[3],r[4],r[5],r[6],r[7]); continue
    k=int(k); a=s.rfind("@An",0,k); print(r[2],k,r[4][:12],r[5],r[6],r[7],"|",s[a:k]+"<<"+s[k:s.find(" Q",k)])
