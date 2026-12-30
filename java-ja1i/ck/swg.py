import sys,re,collections
# w8 output + oracle: places where wn is accepted, wg is not, target open
W={}
for l in open(sys.argv[2]):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n=r[1]
    elif r[0] in("OK","REJ"): W[n]=r[0]+" "+(r[1].replace("compiler.err.","") if len(r)>1 else "")
C=collections.Counter(); ex=collections.defaultdict(list)
for l in open(sys.argv[1]):
    m=re.match(r"(\S+) (\d+) .*(\{'ckja1h.*\})$",l)
    if not m: continue
    d=eval(m[3]); k=(W[m[1]+"@wn"][:2],W[m[1]+"@wg"],*d.values()); C[k]+=1; ex[k].append(m[1])
for k,v in C.most_common(): print(v,k,ex[k][:12])
