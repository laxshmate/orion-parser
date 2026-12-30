"""wit.py make REGDIR OUT.b | show OUT.b OUT.o : for every "right in an old tree, open in the new one": the other files are changed (the types that may have members; the method generic or not).
Is there a program javac accepts with another answer?  Tier 1: only other files / names of outside types and methods consistently renamed; tier 2: a name replaced only at the parent."""
import sys,json,glob,os,re,collections
sys.path[:0]=["/home/user/wt/ckja1h/src"]
from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.graph.java_builder import children
DIRS=["/home/user/ckja1h/new8/out/","/home/user/ja1h-work/out/","out/","/home/user/ckja1f/new6/out/","/home/user/ckja1f/new/out/","../new/out/","../out/","/home/user/ja1f-work/ck/new/out/","/home/user/ckja1c/new/out/","/home/user/ckja1c/out/"]
def bundle(nm):
    for d in DIRS:
        p=d+nm+".b"
        if os.path.exists(p) and os.path.getsize(p)>100: return p
def nm(v): return v if isinstance(v,str) else v.get("name","") if isinstance(v,dict) else ""
def walk(t):
    st=[(t,())]
    while st:
        n,up=st.pop(); yield n,up
        for c in children(n): st.append((c,(up,n)))
def ups(up):
    while up: up,n=up; yield n
BODY={"ClassDeclaration","InterfaceDeclaration","EnumDeclaration","RecordDeclaration","NewClass","EnumConstant"}
def parents(n):
    "[(name, start, end, interface?)]"
    o=[]
    def ty(t,i,rs=None):
        if isinstance(t,dict): 
            r=t["ranges"]["name"]; r=r if isinstance(r[0][0],int) else r[0]; o.append((t["name"],r[0][0],r[-1][1],i))
        elif t: rs=rs if isinstance(rs[0][0],int) else rs[0]; o.append((t,rs[0][0],rs[-1][1],i))
    k=n["type"]
    if k=="NewClass":
        if "members" in n: ty(n["name"],False,n.get("ranges",{}).get("name"))
        return o
    for key in ("extends","implements"):
        v=n.get(key)
        if not v: continue
        many=isinstance(v,list); rr=n.get("ranges",{}).get(key)
        for i,x in enumerate(v if many else [v]): ty(x,key=="implements" or k=="InterfaceDeclaration",rr and (rr[i] if many else rr))
    return o
def mapper(ed):
    ed=sorted(ed)
    def f(p):
        d=0
        for a,b,t in ed:
            if b<=p: d+=len(t)-(b-a)
        return p+d
    def g(q):
        d=0
        for a,b,t in ed:
            if a+d+len(t)<=q: d+=len(t)-(b-a)
        return q-d
    return f,g
def apply(s,ed):
    o,p="",0
    for a,b,t in sorted(ed): o+=s[p:a]+t; p=b
    return o+s[p:]
WM="W0.java\nclass W0 { static <X> X gg(X x) { return x; } static Object nn(Object x) { return x; } static <X> X gg(Object a, X x) { return x; } static Object nn(Object a, Object x) { return x; } static <X> X gg(Object a, Object b, X x) { return x; } static Object nn(Object a, Object b, Object x) { return x; } } class TAG9 { } class HG { HG() { } <Z> HG(Object z) { } } class HN { HN() { } HN(Object z) { } }"
P=JavaPipeline()
def make():
    regs=collections.defaultdict(lambda: collections.defaultdict(list))
    for f in sorted(glob.glob(sys.argv[2]+"/*.json")):
        b=os.path.basename(f)[:-5]
        for l in open(f):
            r=json.loads(l)
            regs[b][r["n"]].append(r)
    out=open(sys.argv[3],"w"); meta={}; tot=0
    from orionparser.graph.java_builder import build_java_graph
    for b in regs:
        path=bundle(b); T={p.partition("\n")[0]:p.partition("\n")[2] for p in open(path,newline="").read().split("\1") if p}
        for n,rs in regs[b].items():
            parts=T[n].split("\2"); s=parts[0]; ws=[w for w in parts[1:] if "\3" in w] or ["w0\3Zz.java\nclass Zz { }"]
            if not s.isascii(): print("not ascii",b,n)
            tree=P.parse(s); nodes=list(walk(tree)); want={}
            for r in rs:
                k=r["k"]; want.setdefault(k,dict(ans=r["ans"],new=r["new"],old={}))["old"][r["t"]]=r["old"]
            tot+=len(want); places=[]
            g=build_java_graph(s,path="A.java",tree=tree)
            for k in want:
                if k[0]!="v": places.append(int(k)); continue
                p=int(re.match(r"v(\d+)",k)[1]); v=next(d for _,d in g.nodes(data=True) if d["kind"]=="Var" and d["name_range"][0]==p)
                ref={u for u,x,d in g.edges(data=True) if d["layer"]=="ref" and g.nodes[x]["kind"]=="Unresolved"}
                places+=[d["range"][1] for u,d in g.nodes(data=True) if d["kind"]=="Use" and u in ref and d["name"]==v["name"]]
            types={x.get("name"):x for x,_ in nodes if x["type"] in BODY and x["type"][-11:]=="Declaration"}
            V=[]; done=set(); heads=set()
            def add(tag,ed,w):
                key=(tuple(sorted(ed)),json.dumps(w))
                if key not in done: done.add(key); V.append((tag,ed,w))
            add("same",[],{})
            lates=[]; opens=[]
            for e in places:
                hit=[(x,up) for x,up in nodes if "range" in x and x["range"][0]<e<=x["range"][1]]
                ne=[x for x,_ in hit if x["type"]in("NameExpression","ClassLiteral","Type") and x.get("ranges",{}).get("name")]
                hd=set()
                for x in ne: hd.add(nm(x["name"]).split(".")[0].split("[")[0])
                if not hd: hd={re.search(r"\w+$",s[:e])[0]}
                heads|=hd
                for x,up in hit:
                    if x["type"] in("MethodInvocation","NewClass","ConstructorInvocation","EnumConstant") and any(a["range"][0]<e<=a["range"][1] for a in x.get("arguments")or()) and x not in lates: lates.append(x)
                todo=[x for x,_ in hit if x["type"] in BODY]; seen=set()
                while todo:
                    x=todo.pop()
                    if id(x) in seen: continue
                    seen.add(id(x))
                    for p in parents(x):
                        if p not in opens: opens.append(p)
                        t=types.get(p[0].split(".")[-1])
                        if t: todo.append(t)
            for x,_ in nodes:            # bounds of type variables, parents of the types with the name of the head
                if x["type"]=="TypeParameter" or "bounds" in x and x["type"]!="IntersectionType":
                    if x.get("name") in heads or any(y.get("name") in heads for y in ()) or True:
                        for bd in x["bounds"]:
                            if isinstance(bd,dict) and "ranges" in bd and bd["ranges"].get("name"):
                                rr=bd["ranges"]["name"]; p=(bd["name"],rr[0][0],rr[-1][1],"b")
                                if p not in opens and any(e>x["range"][0] for e in places) and x.get("name") in heads|{"V"}: opens.append(p)
                elif x["type"] in BODY and nm(x.get("name")) in heads:
                    for p in parents(x):
                        if p not in opens: opens.append(p)
            allk={"F":lambda h:"static final int %s = 90;"%h+("" if h=="k" else " static final int k = 96;")+("" if h=="S" else " static class S { static final int k = 97; }"),"K":lambda h:"static final int k = 98; static class S { static final int k = 99; }","T":lambda h:"static class %s { static final int k = 91; static class S { static final int k = 92; }%s }"%(h,"" if h=="T" else " static class T { static final int k = 93; }") if h not in("S",) else "static class S { static final int k = 92; }"}
            heads=sorted(h for h in heads if h)
            inn=sorted({p[0] for p in opens if p[0] in types and types[p[0]]["type"]!="EnumDeclaration"})
            for q in inn: allk["E_"+q]=lambda h,q=q: "static class %s<Z8> { %s() { } %s(Object o) { } }"%(q,q,q)
            for q in inn: allk["C_"+q]=lambda h,q=q: "static class %s<Z8> { %s() { } %s(Object o) { } static class T { static final int k = 91; static class S { static final int k = 92; } } static final int k = 95; static class S { static final int k = 94; } }"%(q,q,q)
            M=[]
            for x in lates:
                for kind in ("G","N"):
                    if x["type"]=="MethodInvocation":
                        q=x["ranges"]["name"]; a=x["receiver"]["range"][0] if x["receiver"] else q[0][0]; ed=[(a,q[-1][1],"W0.gg" if kind=="G" else "W0.nn")]
                    elif x["type"]=="NewClass" and isinstance(x["name"],(str,dict)):
                        t=x["name"]; r=x["range"]; a=(t["range"][0] if isinstance(t,dict) else x["ranges"]["name"][0][0]); e2=(t["range"][1] if isinstance(t,dict) else x["ranges"]["name"][-1][1]); ed=[(a,max(e2,x.get("ranges",{}).get("diamond",[0,0])[1]),"H"+kind)]
                    else:       # this(...) / super(...) / X(...): one more parameter and one more constructor
                        c=next(y for y,_ in nodes if x is y or any(z is x for z in ()) ) if 0 else None
                        u=next(up for y,up in nodes if y is x); c=next((y for y in ups(u) if y["type"] in BODY),None)
                        if x["type"]=="ConstructorInvocation" and s[x["ranges"]["target"][0][0]:x["ranges"]["target"][0][1]]=="super": c=types.get(next((p[0] for p in parents(c)),None)) if c else None
                        if not c or "name" not in c or c["type"]=="NewClass" or len(x["arguments"])!=1: continue
                        A=x["arguments"][0]["range"][0]; en=c["type"]=="EnumDeclaration"
                        if x["type"]=="EnumConstant" and not en: continue
                        ed=[(A,A,"(TAG9) null, "),(c["range"][1]-1,c["range"][1]-1," %s %s(TAG9 t9, Object z9) { %s}"%("<Z9>" if kind=="G" else "",c["name"],"" if en else "super(); "))]
                    M.append((kind,ed)); add("M"+kind,ed,{"+":[WM]})
            I=[]
            for i,(p,a,z,itf) in enumerate(opens): 
                itf=itf is True
                simple="." not in p
                if simple and p in types: continue
                for h in heads:
                    for kn,kf in allk.items():
                        mem=kf(h); mi=mem
                        if simple: I.append(("1%s%s"%(kn,h),[],{"mod":[p,mem]}))
                        W="WW"; body=("interface WW<Z9> { %s }"%mem) if itf else "class WW<Z9> { WW() { } WW(Object o) { } %s }"%mem
                        occ=[(m.start(),m.end(),W) for m in re.finditer(r"(?<![\w.])%s(?![\w])"%re.escape(p),s)]
                        I.append(("1r%s%s"%(kn,h),occ,{"+":["WW.java\n"+body]})); I.append(("2%s%s"%(kn,h),[(a,z,W)],{"+":["WW.java\n"+body]}))
            for p in sorted({p for p,*_ in opens if "." not in p and p not in types}): I.append(("1X"+p,[],{"clr":p}))
            for t,ed,w in I: add("I"+t,ed,w)
            if any("int v()" in x for x in ws): 
                for kind,ed in M+[("",[])]:
                    for ty in ("long","String","double"): add("M%s+An%s"%(kind,ty),ed,{"+":[WM],"an":ty})
            for kind,ed in M:
                for t,ed2,w in I:
                    if len(V)>1500: break
                    if any(not(b1<=a2 or b2<=a1) for a1,b1,_ in ed for a2,b2,_ in ed2): continue
                    add("M%s+I%s"%(kind,t),ed+ed2,{**w,"+":w.get("+",[])+[WM]})
            for i,(tag,ed,w) in enumerate(V):
                wl=[]
                for j,W in enumerate(ws[:4]):
                    fs=W.split("\3")
                    if "clr" in w:
                        p=w["clr"]; nf=[]
                        for x in fs:
                            m=re.search(r"\b(class|interface)\s+%s\b[^{]*\{"%re.escape(p),x)
                            if m:
                                i=m.end(); d=1
                                while d: d+={"{":1,"}":-1}.get(x[i],0); i+=1
                                x=x[:m.end()]+(" " if m[1]=="interface" else " %s() { } %s(Object o) { } "%(p,p))+x[i-1:]
                            nf.append(x)
                        if nf==fs: continue
                        fs=nf
                    if "mod" in w:
                        p,mem=w["mod"]; ok=False; nf=[fs[0]]
                        for x in fs[1:]:
                            y=re.sub(r"(\b(?:class|interface)\s+%s\b[^{]*\{)"%re.escape(p),lambda m:m[1]+" "+mem+" ",x,count=1); ok|=y!=x; nf.append(y)
                        if not ok: continue
                        fs=nf
                    if "an" in w: fs=[x.replace("int v() default 0","%s v() default %s"%(w["an"],'""' if w["an"]=="String" else "0")) if x[:3]=="An." else x for x in fs]
                    wl.append("\3".join(["w%d"%j]+fs[1:]+w.get("+",[])))
                if not wl: continue
                name="%s~%s~%d"%(b,n,i); out.write("\1%s\n%s"%(name,apply(s,ed))+"".join("\2"+x for x in wl)); meta[name]=(tag,ed)
            meta["want~%s~%s"%(b,n)]=want
    json.dump(meta,open(sys.argv[3]+".json","w")); print("places",tot,"variants",sum(k[:5]!="want~" for k in meta))
def show():
    meta=json.load(open(sys.argv[2]+".json")); A=collections.defaultdict(lambda: collections.defaultdict(dict)); q=None
    for l in open(sys.argv[3]):
        r=l.rstrip("\n").split("\t")
        if r[0]=="#":
            nn,w=r[1].rsplit("@",1); b,n,i=nn.rsplit("~",2); tag,ed=meta[nn]; f,g=mapper(ed); want=meta["want~%s~%s"%(b,n)]; E={str(f(int(k))):k for k in want if k[0]!="v"}; v=None; vs={k for k in want if k[0]=="v"}; capset=None
        elif r[0] in("OK","REJ","CRASH"):
            v=r[0] if r[0]!="REJ" else "REJ"; err=(r[1].replace("compiler.err.","")+":"+str(g(int(r[2]))) if len(r)>2 else r[1] if len(r)>1 else "")
            for k in vs: A[b,n][k].setdefault((v,"not"),{})[tag+"@"+w]=err
        elif r[0]=="N" and v and r[1] in E:
            pl=r[5]; m=re.match(r"=([VTP])(\d+)(.*)",pl)
            if m: pl="=%s%d%s"%(m[1],g(int(m[2])),m[3])
            if pl!="~<any?>": A[b,n][E[r[1]]].setdefault((v,pl),{})[tag+"@"+w]=err
        elif r[0]=="C" and v:
            p=g(int(r[1][1:].split(":")[0]))
            for k in vs:
                if re.match(r"v%d\D"%p,k): A[b,n][k][(v,"not")].pop(tag+"@"+w,None); A[b,n][k].setdefault((v,"captured"),{})[tag+"@"+w]=err
    C=collections.Counter()
    for key in sorted(k for k in meta if k[:5]=="want~"):
        _,b,n=key.split("~")
        for k,x in meta[key].items():
            a=A[b,n][k]; base={y.split("|")[0] for y in x["ans"]}
            ok={p:t for (v,p),t in a.items() if v=="OK" and t}; oth={p:t for p,t in ok.items() if p not in base}
            t1=[t for p,ts in oth.items() for t in ts if "I2" not in t]; t2=[t for p,ts in oth.items() for t in ts]
            rej={p:sorted(set(t.values()))[:5] for (v,p),t in a.items() if v=="REJ" and p not in base and t}
            res="tier1" if t1 else "tier2" if t2 else "only-rejected" if rej else "NONE"
            C[res,"captured" if k[0]=="v" else x["new"][:24]]+=1
            if res in("NONE","only-rejected") or "-v" in sys.argv: print(res,b,n,k,x["old"],"->",x["new"][:30],"ans",x["ans"],"accepted",{p:sorted(t)[:3] for p,t in ok.items()},"rejected",rej)
    for k,v in sorted(C.items()): print("TOTAL",v,k)
if __name__=="__main__": {"make":make,"show":show}[sys.argv[1]]()
