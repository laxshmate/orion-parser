"""pool of single-file cases (all answers decided, 0 differences) and of open ones (two answers) from the bundles"""
import sys,gzip,re,os,random,json,collections,pathlib,pickle,shutil
sys.path[:0]=["/home/user/ja1i-work/ck","/home/user/wt/ja1i/tools/conformance"]; sys.argv=["me.py"]
import me, check_java_names as K
from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.graph.java_builder import build_java_graph
B="w3 r3 sw2 mn atk1_2 atk1_3 atk4_1 atk5_1 atk5_2 gen25_1 gen26_1 gen26_2 gen24_411 gen24_311 u4 a2x".split(); LIM={"sw2":350,"r3":250,"atk4_1":250,"atk5_1":350,"atk5_2":300,"atk1_2":300,"atk1_3":250,"a2x":400}
R=random.Random(3); one={}; two={}
def strip(f):
    n,_,t=f.partition("\n"); return n,t
for b in B:
    f="/home/user/ja1i-work/b/%s.b"%b
    if not os.path.exists(f): continue
    S={p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p}; ok=collections.defaultdict(list); n=None
    for l in gzip.open(me.oracle(f),"rt",newline="\n"):
        if l[0]=="#": n,w=l[2:].rstrip("\n").rsplit("@",1) if "@" in l else (l[2:].rstrip("\n"),"s")
        elif l.startswith("OK"): ok[n].append(w)
    names=[x for x in S if ok[x]]; R.shuffle(names); c=0
    for x in names:
        if c>=LIM.get(b,200): break
        a,*ws=S[x].split("\2"); W={w.split("\3")[0].strip():w.split("\3")[1:] for w in ws} or {"s":[]}
        good=[w for w in ok[x] if w in W and not any("/" in y.partition("\n")[0] for y in W[w])]
        if not good: continue
        for w in good[:1]+good[-1:]:
            fl=[strip(y) for y in W[w]]; im=[]; body=[]
            for q,t in fl:
                im+=re.findall(r"import [^;]*;",t); body.append(re.sub(r"import [^;]*;|^package p;","",t.strip()).replace("public class","class").strip())
            src=a.strip(); 
            m=re.match(r"(package p;)?((?:\s*import [^;]*;)*)",src); src=src[:m.end()]+"".join(" "+i for i in dict.fromkeys(im) if i not in src[:m.end()])+src[m.end():]+"\n"+" ".join(body)
            one["%s-%s-%s"%(b,re.sub(r"\W","_",x),w)]=src
        c+=1
print("candidates",len(one),flush=True)
jdk=pathlib.Path(os.environ["ORION_JDK"]); st=pathlib.Path("/home/user/ja1i-work/mut/stage"); 
if not (st/"ans").exists():
  (st/"c").mkdir(parents=True)
  for n,s in one.items(): (st/"c"/n).mkdir(); (st/"c"/n/"Case.java").write_text(s)
  K.compile_oracle(jdk,st/"classes"); K.oracle(jdk,st/"classes",["--release","--separate",*(n+"/Case.java" for n in one)],st/"ans",memory="1g",cwd=st/"c")
spans,_=K.blocks(st/"ans"); P=JavaPipeline(); out=[]; C=collections.Counter()
for n,s in one.items():
    k=n+"/Case.java"
    if not spans.get(k): C["rejected"]+=1; continue
    L=K.lines_of(st/"ans",spans[k]); t=P.parse(s)
    try: d=K.compare(s,t,build_java_graph(s,path="Case.java",tree=t),L)[0]
    except Exception as x: d=[repr(x)]
    if d: C["differs"]+=1; C[re.sub(r"\d+|'[^']*'","",d[0])[:60]]+=1; continue
    out.append((n,s,L))
pickle.dump(out,open("/home/user/ja1i-work/mut/pool.pkl","wb")); print(len(out),C.most_common(12)); shutil.rmtree(st)
