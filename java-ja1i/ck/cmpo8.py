"""cmpo7.py BUNDLE NAME [max]: JavaAttrOracle of 774be846 and of the target on the same flattened programs; every changed line is classified against the source"""
import sys,os,subprocess,pathlib,collections,shutil,re
W="/home/user/wt/ckja1h"; sys.path[:0]=[W+"/src",W+"/tools/conformance"]
import check_java_names as K
from java_scope_cases import read_cases
jdk=pathlib.Path(os.environ["ORION_JDK"]); T=(pathlib.Path("oo")/sys.argv[2]).resolve(); shutil.rmtree(T,ignore_errors=True); (T/"f").mkdir(parents=True)
if sys.argv[1]=="cases": P={n:(f,s) for n,(f,s) in read_cases(pathlib.Path(W+"/tests/conformance/java_scope_cases")).items()}
else:
    P={}
    for p in open(sys.argv[1],newline="",encoding="utf-8").read().split("\1"):
        if p: n,_,s=p.partition("\n"); P[n]=("A.java",s.split("\2")[0])
P=dict(list(P.items())[:int(sys.argv[3]) if len(sys.argv)>3 else None])
# the other files of the first world, so that more programs are accepted
extra={}
if sys.argv[1]!="cases":
    for p in open(sys.argv[1],newline="",encoding="utf-8").read().split("\1"):
        if p and "\2" in p: n=p.partition("\n")[0]; extra[n]=p.split("\2")[1].split("\3")[1:]
fs=[]; src={}
for i,(n,(f,s)) in enumerate(P.items()):
    e=" ".join(x.partition("\n")[2] for x in extra.get(n,())); s=s+("\n"+e if e and "import" not in e and "package" not in e else "")
    q=T/"f"/str(i)/f; q.parent.mkdir(parents=True,exist_ok=True); q.write_bytes(s.encode("utf-8","surrogatepass")); fs.append("%d/%s"%(i,f)); src["%d/%s"%(i,f)]=(n,s)
R={}
for v,tree in (("old","ckja1g"),("new","ckja1h")):
    c=pathlib.Path(v+"cls7").resolve()
    if not (c/"JavaAttrOracle.class").exists(): subprocess.run([jdk/"bin/javac",*K.EXPORTS,"-d",c,"/home/user/wt/%s/tools/conformance/JavaAttrOracle.java"%tree],check=True)
    (T/"lst").write_text("\n".join(fs)); K.oracle(jdk,c,["--release","--separate",*fs],T/v,memory="2g",cwd=T/"f")
    r=R[v]={}; cur=None
    for l in open(T/v,encoding="utf-8",errors="surrogatepass"):
        l=l.rstrip("\n")
        if l.startswith("file\t"): _,n,a=l.split("\t"); cur=r.setdefault(n,set()) if a=="accepted" else None
        elif l.startswith("error\t"): cur=None
        elif cur is not None: cur.add(l)
C=collections.Counter(); ex={}
assert R["old"].keys()==R["new"].keys(); C["accepted"]=len(R["old"])
for n in R["old"]:
    A,B=R["old"][n],R["new"][n]; C["lines"]+=len(B); lost,add=A-B,B-A
    if not lost and not add: continue
    C["programs changed"]+=1; s=src[n][1]; k=lambda x: tuple(x.split("\t")[:3])
    for x in lost:
        y=[z for z in add if k(z)==k(x)]; w=x.split("\t"); z=y[0].split("\t") if len(y)==1 else None; d=[i for i in range(len(w)) if z and i<len(z) and w[i]!=z[i]]
        what=w[0]+(" lost, nothing instead" if not z else " columns %s: %s"%(d," ; ".join(re.sub(r"\d+","N",w[i])+" -> "+re.sub(r"\d+","N",z[i]) for i in d)))
        if z and d==[4]: p=int(z[4][1:]); C["new place is the name"if s.encode("utf-16-le")[2*p:2*(p+len(z[2]))].decode("utf-16-le")==z[2] else "new place is NOT the name"]+=1; ex.setdefault("new place is the name",[]).append(0); ex.setdefault("new place is NOT the name",[]).append((src[n][0],x,y))
        C[what]+=1; ex.setdefault(what,[]).append((src[n][0],x,y))
    for x in add:
        if not any(k(z)==k(x) for z in lost): C["ADDED "+x.split("\t")[0]]+=1; ex.setdefault("ADDED "+x.split("\t")[0],[]).append((src[n][0],x))
print(sys.argv[2],len(P),"accepted",C.pop("accepted"),"lines",C.pop("lines"),"changed programs",C.pop("programs changed",0))
for a,b in C.most_common(): print("   ",b,a,ex[a][:2])
shutil.rmtree(T)
