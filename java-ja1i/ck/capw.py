import sys,json,collections,subprocess,os,re
f="out/cap1.b"; subprocess.run(["bash","-c",". ./env.sh; worp run %s out/cap1.o"%f],capture_output=True); T=["ckja1g","ckja1f","ckja1e","ckja1d"]; D={}
for t in T: subprocess.run([sys.executable,"../new/dump.py",f,"out/cap1.d","-j","1"],env={**os.environ,"CKTREE":"/home/user/wt/"+t}); D[t]=dict(json.loads(l) for l in open("out/cap1.d"))
S={p.partition("\n")[0]:p.partition("\n")[2].split("\2")[0] for p in open(f).read().split("\1") if p}
acc=collections.defaultdict(dict)
for l in open("out/cap1.o"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": n,w=r[1].split("@")
    elif r[0] in("OK","REJ","CRASH"): ok=r[0]; acc[n].setdefault(w,[ok,set()]) 
    elif r[0]=="C" and ok=="OK": acc[n][w][1].add(int(re.match(r"V(\d+)",r[1])[1]))
C=collections.Counter(); ex={}
for n,a in acc.items():
    vs=[k for k in D["ckja1g"][n] if k[0]=="v" and S[n][int(re.match(r"v(\d+)",k)[1])]=="q"]
    k=vs[-1]; p=int(re.match(r"v(\d+)",k)[1]); ans={(p in c) for o,c in a.values() if o=="OK"}
    r=tuple("undecided" if eval(D[t][n][k])[1] else str(eval(D[t][n][k])[0]) for t in T); key=("javac captured in accepted worlds",tuple(sorted(ans)),r); C[key]+=1; ex.setdefault(key,[]).append(n)
print(T)
for k,q in C.most_common(): print(q,k,ex[k])
