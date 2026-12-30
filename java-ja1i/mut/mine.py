"""mine.py: small programs with several other-file worlds that notice a mutation -> mut/mine.jsonl [name, [[bundle, program, worlds], ...]]"""
import sys,os,json,gzip,re,collections,random,pathlib,tempfile,time,pickle
W="/home/user/wt/ja1i"; sys.path[:0]=[W+"/tools/conformance",W+"/src","/home/user/ja1i-work/mut","/home/user/ja1i-work/ck"]
only=sys.argv[1:]; sys.argv=["me.py"]; sys.dont_write_bytecode=True
import me, check_java_mutations as M, new_muts as N
from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.graph import java_builder as JB, java_model as J
M.FILES=("java_builder","java_constant","java_model","java_reach","java_untyped","java_types","java_typenames","model")
P=JavaPipeline(); D=pathlib.Path("/home/user/ja1i-work/mut"); G="/home/user/ja1i-work/b/"
BUN={"atk1_2":700,"atk1_3":700,"atk1_4":700,"atk4_1":500,"atk4_2":300,"atk5_1":418,"atk5_2":1100,"atk5_3":1100,"gen26_1":281,"gen26_2":271,"gen25_1":300,"gen25_2":300,"r3":250,"w3":96,"sw2":300,"mn":18,"gen24_411":260,"gen24_311":240,"atk6_1":1500,"x1":400}
OPEN={J.REASON_METHOD,J.REASON_HEAD,J.REASON_INHERITED}
def load():
    out=[]
    for b,lim in BUN.items():
        f=G+b+".b"
        if not os.path.exists(f): continue
        S={p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p}; A=collections.OrderedDict(); n=None; ok=0
        for l in gzip.open(me.oracle(f),"rt",newline="\n"):
            r=l.rstrip("\n").split("\t")
            if r[0]=="#": n,w=r[1].rsplit("@",1); ok=0
            elif r[0]=="OK": ok=1; A.setdefault(n,collections.OrderedDict())[w]=({},set())
            elif ok and r[0]=="N" and r[5]!="~<any?>": A[n][w][0][int(r[1])]=(r[4],r[5].split(":")[0])
            elif ok and r[0]=="C": A[n][w][1].add(int(r[1].split(":")[0][1:]))
        c=0
        for n,a in A.items():
            if c>=lim: break
            s,*ws=S[n].split("\2"); W_={w.split("\3")[0].strip():w.split("\3")[1:] for w in ws}
            if any(w not in W_ for w in a): continue
            a={w:v for w,v in a.items() if not any("CRASH" in x for x in W_[w])}
            s=s.strip(); off=len(S[n].split("\2")[0])-len(S[n].split("\2")[0].lstrip()); 
            if off: continue
            out.append((b,n,s,{w:W_[w] for w in a},a)); c+=1
    return out
def view(g):
    nd=g.nodes; use={}; cap={}
    ref={u:v for u,v,d in g.edges(data=True) if d["layer"]=="ref" and d["access"]!="bind"}
    for u,d in nd(data=True):
        if d["kind"]=="Use" and u in ref:
            t=nd[ref[u]]
            use[d["range"][1]]="?"+t["reason"] if t["kind"]=="Unresolved" else ("=P%d"%t["range"][0],) if t["kind"]=="Type" and t["category"]=="type-param" else ("=T%d"%t["range"][1],) if t["kind"]=="Type" else ("=V%d"%t["range"][0],"=V%d"%t["name_range"][0])
        elif d["kind"]=="Var" and ("captured" in d or "captured_undecided" in d): cap[d["name_range"][0]]=None if d.get("captured_undecided") else d["captured"]
    return use,cap
def wrong(v,a,ws):
    use,cap=v
    ends=set().union(*(a[w][0] for w in ws))
    for e in ends:
        x=use.get(e)
        if x is None: continue
        m={a[w][0].get(e) for w in ws}-{None}; pl={q[1] for q in m}
        if x.__class__ is tuple:
            if any(q not in x for q in pl): return "wrong %d"%e
        elif len(pl)==1 and next(iter(pl))[0]=="=" and x[1:] in OPEN and not (x[1:]==J.REASON_INHERITED and any(q[0] in("CLASS","ENUM","INTERFACE","ANNOTATION_TYPE") for q in m)) and not any(q[0] in("METHOD","CONSTRUCTOR") for q in m): return "over %d"%e
    for p,c in cap.items():
        m={p in a[w][1] for w in ws}
        if c is not None and m!={bool(c)}: return "captured %d"%p
        if c is None and len(m)==1 and m=={False}: return "captured? %d"%p
    return None
if __name__=="__main__":
    if (D/"base.pkl").exists(): L=pickle.load(open(D/"base.pkl","rb"))
    else:
        L=[]
        for x in load():
            try: t=P.parse(x[2]); v=view(JB.build_java_graph(x[2],path="Case.java",tree=t))
            except ValueError: continue
            if x[4] and not wrong(v,x[4],list(x[4])): L.append(x)
        pickle.dump(L,open(D/"base.pkl","wb"))
    L.sort(key=lambda x:len(x[2])); print("base",len(L),collections.Counter(x[0] for x in L),flush=True)
    f=D/"mine.jsonl"; done={json.loads(l)[0] for l in open(f)} if f.exists() else set(); tree={}
    ALL=[(n,*N.UPD[n]) for n in N.UPD]+N.NEW
    with tempfile.TemporaryDirectory(dir="/home/user/ja1i-work/tmp") as d:
        stage=pathlib.Path(d); sys.path.insert(0,d)
        for n,m,a,b in ALL:
            if n in done or only and n not in only: continue
            build=M.load(stage,m,a,b); hit=[]; t0=time.time()
            for i,x in enumerate(L):
                t=tree.get(i) or tree.setdefault(i,P.parse(x[2]))
                try: v=view(build(x[2],path="Case.java",tree=t))
                except Exception as e: v=None
                w=wrong(v,x[4],list(x[4])) if v else "exc"
                if w:
                    ws=list(x[4])      # fewest worlds
                    for q in list(ws):
                        r=[z for z in ws if z!=q]
                        if r and (v is None or wrong(v,x[4],r)):
                            if (x[0],x[1]) not in tree: tree[x[0],x[1]]=view(JB.build_java_graph(x[2],path="Case.java",tree=t))
                            if not wrong(tree[x[0],x[1]],x[4],r): ws=r
                    hit.append([x[0],x[1],ws,w,len(x[2])])
                    if len(hit)>=8: break
            open(f,"a").write(json.dumps([n,hit])+"\n"); print(n,len(hit),"%.0f"%(time.time()-t0),flush=True)
