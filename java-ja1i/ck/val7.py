"""val7.py BUNDLE: programs accepted in some world with an invalid graph (target), and what older trees say"""
import sys,os,subprocess,json
f=sys.argv[1]
if len(sys.argv)==3:
    sys.path.insert(0,os.environ["CKTREE"]+"/src")
    from orionparser.graph.java_builder import build_java_graph; from orionparser.graph.java_model import validate_java_graph; from orionparser.languages.java.pipeline import JavaPipeline
    P=JavaPipeline(); N=set(open("out/_acc").read().split("\n")); o={}
    for p in open(f,newline="").read().split("\1"):
        n,_,s=p.partition("\n")
        if n in N: s=s.split("\2")[0]; o[n]=validate_java_graph(build_java_graph(s,path="A.java",tree=P.parse(s)))
    print(json.dumps(o)); raise SystemExit
subprocess.run(["bash","-c",". ./env.sh; worp run %s out/_val.o"%f],capture_output=True); A=set()
for l in open("out/_val.o"):
    if l[:2]=="#\t": n=l[2:].rstrip("\n").rsplit("@",1)[0]
    elif l[:2]=="OK": A.add(n)
open("out/_acc","w").write("\n".join(A)); os.remove("out/_val.o"); R={}
for t in("ckja1g","ckja1f","ckja1e","ckja1d"): R[t]=json.loads(subprocess.run([sys.executable,__file__,f,"x"],capture_output=True,text=True,env={**os.environ,"CKTREE":"/home/user/wt/"+t}).stdout)
print(f,"accepted",len(A),"invalid",{t:sum(bool(x) for x in r.values()) for t,r in R.items()},"same as 774be846",R["ckja1g"]==R["ckja1f"]); print([(n,x[0]) for n,x in R["ckja1g"].items() if x][:3])
