"""kill.py PART PARTS: which mutations the cases / the pool notice -> mut/kill_PART.jsonl (resumable)"""
import sys,os,json,pickle,tempfile,pathlib,time
W="/home/user/wt/ja1i"; sys.path[:0]=[W+"/tools/conformance",W+"/src","/home/user/ja1i-work/mut"]
part,parts=int(sys.argv[1]),int(sys.argv[2]); sys.dont_write_bytecode=True
import check_java_mutations as M, check_java_names as K, new_muts as N
from java_scope_cases import read_cases
from orionparser.languages.java.pipeline import JavaPipeline
M.FILES=("java_builder","java_constant","java_model","java_reach","java_untyped","java_types","java_typenames","model")
P=JavaPipeline(); D=pathlib.Path("/home/user/ja1i-work/mut")
ALL=[(n,*N.UPD[n]) for n in N.UPD]+N.NEW
if len(sys.argv)>3: ALL=[m for m in ALL if m[0] in sys.argv[3:]]
f=D/("kill_%d.jsonl"%part); done={json.loads(l)[0] for l in open(f)} if f.exists() and len(sys.argv)<=3 else set()
A=K.read_answers(pathlib.Path(W)/"tests/graph_java/answers.txt"); C=[(n,s,P.parse(s),A[n]) for n,(fl,s) in read_cases().items()] if (D/"useold").exists() else []
pool=sorted(pickle.load(open(D/"pool.pkl","rb")),key=lambda x:len(x[1])); T=[(n,s,None,L) for n,s,L in pool]
tree={}
with tempfile.TemporaryDirectory(dir="/home/user/ja1i-work/tmp") as d:
    stage=pathlib.Path(d); sys.path.insert(0,d)
    for i,(n,m,a,b) in enumerate(ALL):
        if i%parts!=part or n in done: continue
        t0=time.time(); mod=M.load(stage,m,a,b); hit=[]; exc=0
        for c in C+T:
            nm,s,t,L=c
            if t is None: t=tree.get(nm) or tree.setdefault(nm,P.parse(s))
            try: x=K.compare(s,t,mod(s,path="Case.java",tree=t),L,**K.rules(nm))[0]
            except Exception as e: x=[repr(e)[:80]]; exc=1
            if x: hit.append(nm)
            if len(hit)>=12: break
        open(f,"a").write(json.dumps([n,hit,exc],ensure_ascii=False)+"\n"); print(n,len(hit),"%.0f s"%(time.time()-t0),flush=True)
