"""cmpora.py BUNDLE NAME: old and new JavaAttrOracle.java on flattened programs; every lost line must be a second line of one shared node"""
import sys,os,subprocess,pathlib,collections,shutil
sys.path[:0]=["/home/user/wt/ckja1f/src","/home/user/wt/ckja1f/tools/conformance"]
import check_java_names as K
from java_scope_cases import read_cases
jdk=pathlib.Path(os.environ["ORION_JDK"]); T=pathlib.Path("oo")/sys.argv[2]; shutil.rmtree(T,ignore_errors=True); (T/"f").mkdir(parents=True); T=T.resolve()
if sys.argv[1]=="cases": P={n:(f,s) for n,(f,s) in read_cases(pathlib.Path("/home/user/wt/ckja1f/tests/conformance/java_scope_cases")).items()}
else:
    P={}
    for p in open(sys.argv[1],newline="").read().split("\1"):
        if p: n,_,s=p.partition("\n"); P[n]=("A.java",s.split("\2")[0])
fs=[]
for i,(n,(f,s)) in enumerate(P.items()):
    q=T/"f"/str(i)/f; q.parent.mkdir(parents=True,exist_ok=True); q.write_bytes(s.encode()); fs.append("%d/%s"%(i,f))
R={}
for v,tree in (("old","ckja1e"),("new","ckja1f")):
    c=pathlib.Path(v+"cls").resolve()
    if not (c/"JavaAttrOracle.class").exists(): subprocess.run([jdk/"bin/javac",*K.EXPORTS,"-d",c,"/home/user/wt/%s/tools/conformance/JavaAttrOracle.java"%tree],check=True)
    (T/"lst").write_text("\n".join(fs)); K.oracle(jdk,c,["--release","--separate",*fs],T/v,memory="2g",cwd=T/"f")
    r=R[v]={}; cur=None
    for l in open(T/v):
        l=l.rstrip("\n")
        if l.startswith("file\t"): _,n,a=l.split("\t"); cur=r.setdefault(n,set()) if a=="accepted" else None
        elif l.startswith("error\t"): cur=None
        elif cur is not None: cur.add(l)
sh=collections.defaultdict(dict); cur=None
o=subprocess.run([jdk/"bin/java","-Xss512m","-Xmx2g","-cp",pathlib.Path("cls3").resolve(),"Shared","@"+str(T/"lst")],cwd=T/"f",capture_output=True,text=True).stdout
C=collections.Counter()
for l in o.split("\n"):
    w=l.split("\t")
    if w[0]=="file": cur=w[1]; C["files Shared"]+=1
    elif w[0] in "sd" and w[0]: sh[cur][w[1]]=w; C["shared nodes "+w[0]]+=1
A,B=R["old"],R["new"]; bad=[]
C["accepted"]=len(A); assert A.keys()==B.keys()
for n in A:
    for x in B[n]-A[n]: C["ADDED "+x[0]]+=1; bad.append((n,"added",x))
    left=collections.defaultdict(list)
    for x in B[n]: left[x.split("\t")[0],x.split("\t")[1]].append(x)
    for x in A[n]-B[n]:
        w=x.split("\t"); m=left[w[0],w[1]]; C["lost "+w[0]]+=1
        if w[0]=="c": C["LOST c"]+=1; bad.append((n,"lost",x)); continue
        z=sh[n].get(w[1]); 
        ok=len(m)==1 and z and z[0]=="s"
        if ok and w[0]=="a":
            y=m[0].split("\t"); ok=y[:3]==w[:3] and (y[4]==w[4] or z[3]=="true" and w[4] in("closed","known") and y[4]=="open") and (y[3]==w[3]=="-" or y[3]==("closure" if z[3]=="true" else "own")); C["   between %s -> %s"%(w[4],y[4])]+=1; C["   lost %s in annotation %s, left %s"%(w[3],z[3],y[3])]+=1
        elif ok: ok=False; C["LOST other"]+=1
        if not ok: bad.append((n,"lost",x,m,z))
    for (k,e),m in left.items():
        if k=="a" and len(m)>1: C["two a lines left"]+=1; bad.append((n,"two",m))
print(sys.argv[2],dict(C),"BAD",len(bad),bad[:5]); shutil.rmtree(T)
