"""ground2.py OUT REG=BUNDLE ... : every place 'right in an old tree, not now'.  Only other files are changed (parents get members h.. of all sorts, every method generic or not).
level A: same A.java; B: annotations outside of the argument around the place are blanked.  Two accepted programs with two answers = ground.
prints per place: level or NONE, and the set of answers seen"""
import sys,json,re,random,subprocess,collections,itertools,os
sys.path[:0]=["/home/user/wt/ckja1h/src"]
from orionparser.languages.java.pipeline import JavaPipeline
from orionparser.graph.java_builder import children
P=JavaPipeline()
VAL={"int":"1","String":'"a"',"long":"5L","boolean":"true","byte":"3","char":"'c'","double":"1.0"}
def nm(v): return v if isinstance(v,str) else v.get("name","") if isinstance(v,dict) else ""
def walk(t):
    st=[(t,())]
    while st:
        n,up=st.pop(); yield n,up
        for c in children(n): st.append((c,(up,n)))
def ups(up):
    while up: up,n=up; yield n
def member(h,kind,tails,enum):
    if kind=="none": return ""
    if kind in VAL: return "static final %s %s = %s;"%(kind,h,VAL[kind])
    if kind=="enum": return "static final %s %s = null;"%(enum,h) if enum else ""
    t=kind[2:]; e=VAL[t]
    ins="".join("static final %s %s = %s;"%(t,x,e) for x in tails if x not in("class",))
    if any(x[:1].isupper() and len(x)>1 for x in tails): ins="".join("static class %s { %s }"%(x,"".join("static final %s %s = %s;"%(t,y,e) for y in tails)) for x in tails if x not in("class",h) and x[:1].isupper())+"".join("static final %s %s = %s;"%(t,x,e) for x in tails if x not in("class",) and not x[:1].isupper())
    return "static class %s { %s }"%(h,ins)
def generic(ws,g):
    "the worlds given already have generic and other methods: keep; also toggles are made by the callers"
    return ws
def variants(rnd,s,files,tree,nodes,e,heads,tails,enum,limit):
    own={x["name"] for x,_ in nodes if x["type"][-11:]=="Declaration" and isinstance(x.get("name"),str)}
    par=set()
    for x,up in nodes:
        k=x["type"]
        if k=="NewClass" and "members" in x: par.add(nm(x["name"]))
        for key in("extends","implements"):
            v=x.get(key)
            for y in (v if isinstance(v,list) else [v] if v else []): par.add(nm(y))
    par={p.split(".")[-1] for p in par}-own
    kinds=["none","int","String","long","boolean","t_int","t_String","enum","t_long","double"]
    hs=sorted(heads)[:5]
    def fixc(c,rand):
        o=[]
        for h,k in zip(hs,c):
            if h=="b": k="none" if k=="none" or rand and rnd.random()<.3 else "boolean"
            if h==enum: k="none" if rand and rnd.random()<.3 or k in("none","enum") else k if k[:2]=="t_" else "t_"+(k if k in("int","String","long","boolean") else "int")
            o.append(k)
        return tuple(o)
    combos=[fixc((k,)*len(hs),0) for k in kinds]+[fixc(tuple(rnd.choice(kinds[1:]) for _ in hs),1) for _ in range(limit)]
    seen=set()
    for c in combos:
        if c in seen: continue
        seen.add(c); mem=" ".join(member(h,k,tails,enum) for h,k in zip(hs,c))
        o=[]
        for f in files:
            n,_,t=f.partition("\n")
            t=re.sub(r"\b((?:class|interface)\s+(\w+)\b[^{;]*\{)",lambda m:m[1]+(mem.replace("static final","public static final").replace("static class","public static class") if m[2] in par else ""),t); o.append(n+"\n"+t)
        yield c,o

def owntypes(s): return {x["name"] for x,_ in walk(P.parse(s)) if x["type"][-11:]=="Declaration" and isinstance(x.get("name"),str)}
def levels(s,k):
    nodes=list(walk(P.parse(s))); blanks=[]
    if k[0]=="v":
        p=int(re.match(r"v(\d+)",k)[1]); name=re.match(r"\w+",s[p:])[0]
        es=[x["range"][1] for x,_ in nodes if x["type"]=="NameExpression" and nm(x["name"]).split(".")[0]==name and x["range"][0]>p]
    else: es=[int(k)]
    for e in es[:6] or [0]:
        hit=[(x,up) for x,up in nodes if "range" in x and x["range"][0]<e<=x["range"][1]]
        args=[]
        for x,up in hit:
            for y in x.get("arguments") or ():
                if y["range"][0]<e<=y["range"][1]: args.append(tuple(y["range"]))
        annot=[x for x,up in nodes if "Annotation" in x["type"] and x["type"].endswith("Annotation") and "range" in x]
        for lo,hi in [(0,len(s)+1)]+sorted(set(args),key=lambda q:q[0]-q[1])+[tuple(x["range"]) for x in annot if x["range"][0]<e<=x["range"][1]][:1]:
            t2=list(s); inn=[]
            for x in annot:
                q=x["range"]
                if x["name"].split(".")[-1] in("Target","Override","FunctionalInterface"): continue
                if lo<=q[0] and q[1]<=hi: inn.append(q)
                elif not (q[0]<=lo and hi<=q[1]): t2[q[0]:q[1]]=" "*(q[1]-q[0])
            heads=set(); tails=set()
            for x,_ in nodes:
                if x["type"] in("NameExpression","ClassLiteral") and "range" in x and any(q[0]<=x["range"][0] and x["range"][1]<=q[1] for q in inn) or "range" in x and x["type"] in("NameExpression","ClassLiteral") and x["range"][1]==e:
                    z=nm(x["name"]).split("."); heads.add(z[0]); tails|=set(z[1:])
                elif x["type"]=="MemberAccess" and any(q[0]<=x["range"][0] and x["range"][1]<=q[1] for q in inn): tails.add(x.get("name") if isinstance(x.get("name"),str) else "x")
            pass
            x=("".join(t2),(lo,hi)==(0,len(s)+1),heads,tails)
            if x[:2] not in [y[:2] for y in blanks]: blanks.append(x)

    return blanks
