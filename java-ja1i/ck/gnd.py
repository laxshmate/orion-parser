"""gnd.py KINDREGEX NAME...: for every open name of out/NAME.me.json, other files of the same programs that give another answer:
the element types of the annotations (declared elsewhere, or inherited from a type elsewhere).  A name with one answer is printed."""
import sys,json,re,os,subprocess,gzip,collections,itertools
G="/home/user/ja1i-work/"; rx=re.compile(sys.argv[1]); V={"int":"1","long":"5L","byte":"3","char":"'c'","boolean":"true","double":"1.5","java.lang.String":'"a"',"java.lang.Class<?>":"java.lang.Object.class","short":"3","float":"1f"}
TU="@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
items=[]; out=[]; MAXB=int(os.environ.get("MAXB","6"))
for nm in sys.argv[2:]:
    I=[i for i in json.load(open(G+"out/%s.me.json"%nm)) if rx.match(i[0])]
    if not I: continue
    f=G+"b/%s.b"%nm; S={p.partition("\n")[0]:p.partition("\n")[2] for p in open(f,newline="").read().split("\1") if p}
    by=collections.OrderedDict(); [by.setdefault(i[1],[]).append(i) for i in I]
    for n,l in by.items():
        src,*ws=S[n].split("\2"); ws=[w.split("\3") for w in ws] or [["w0"]]; z=len(items); items.append((nm,n,src,l))
        enums=[]
        for m in re.finditer(r"\b(enum|@interface) (\w+) \{",src):   # with the classes around it
            path=[m[2]]; d=0; i=m.start()
            while i>0:
                i-=1
                if src[i]=="}": d+=1
                elif src[i]=="{":
                    if d: d-=1
                    else:
                        h=re.search(r"(?:class|interface|enum) (\w+)[^{}]*$",src[:i]); path.insert(0,h[1] if h else "?")
            if "?" not in path: enums.append(("p."+".".join(path),m[1]))
        T=dict(V); T.update({e:"%s.%s"%(e,"X") for e,k in enums if k=="enum"}); 
        def body(b,t,a):
            return re.sub(r"[\w.<>?]+(?:\[\])* (\w+)\(\)(?: default [^;]*)?;",lambda m:"%s%s %s() default %s;"%(t,a,m[1],"{ }" if a else T[t]),b)
        used=set(re.findall(r"@(?:p\.)?(An\d?|Bn|In)\b",src)); els=set(re.findall(r"[(,] ?(\w+) = ",src))|{"v","value"}
        def close(x,j):
            d=1
            while d: d+={"{":1,"}":-1}.get(x[j],0); j+=1
            return j
        def whole(x,t,a):
            m=re.search(r"@interface (?:An\d?|Bn|In) \{",x)
            if not m: return x
            d=1; j=m.end()
            while d: d+={"{":1,"}":-1}.get(x[j],0); j+=1
            return x[:m.end()]+" "+"".join("%s%s %s() default %s; "%(t,a,e,"{ }" if a else T[t]) for e in sorted(els))+x[j-1:]
        FL=[(("<X> X f(X x)","java.lang.Object f(java.lang.Object x)"),("<X> X f(int i, X x)","java.lang.Object f(int i, java.lang.Object x)")),(("<Z> H(Object z)","H(java.lang.Object z)"),("<X> H(X x)","H(java.lang.Object x)"),("<X> H(Object x)","H(java.lang.Object x)")),(("<Y> G(Y z)","G(Object z)"),)]
        BK=[(("<X> X f(X x)","Object f(Object x)"),("<X> X f(X x)","java.lang.Object f(java.lang.Object x)")),((" <X> H(java.lang.Object x)"," H(Object x)"),(" <X> H(java.lang.Object x)"," H(java.lang.Object x)")),((" <Y> G(Y z)"," G(Object z)"),)]
        def flip(w,which):
            x="\3".join(w)
            for q_ in which:
                y=x
                for a_,b_ in FL[q_]: y=y.replace(a_,b_)
                if y==x:
                    for b_,a_ in BK[q_]:
                        if y==x: y=y.replace(a_,b_)
                x=y
            return x.split("\3")
        use_=[q_ for q_,z_ in enumerate((r"\bf\(",r"new H\(",r"new G<")) if re.search(z_,src)]
        own={m_[2]:m_[1] for m_ in re.finditer(r"([\w.<>?]+(?:\[\])*) (\w+)\(\) default",re.search(r"@interface An\d? \{(.*)",src)[1])} if re.search(r"@interface An\d? \{",src) else {}
        ws=list(dict.fromkeys("\3".join(flip(w,c_)) for w in ws for r_ in range(len(use_)+1) for c_ in itertools.combinations(use_,r_))); ws=[w.split("\3") for w in ws]; MB=max(MAXB,1<<len(use_))
        heads=sorted(set(re.findall(r"(?<![\w.@])(\w+)(?=\.| *[-+*/,)}&|=<>?:])",src))&set("jkqXS")|set(re.findall(r"\.([jkqXS])\b",src)))
        bases=ws[:MB]; k=0; seen=set()
        for w,(t,a) in itertools.product(bases,itertools.product(T,("","[]"))):
            var=[]
            fl=w[1:]
            if any(re.search(r"@interface (An\d?|Bn|In)\b",x) for x in fl):
                var.append([whole(x,t,a) for x in fl]); var.append([re.sub(r"(@interface (?:An\d?|Bn|In) \{)([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",lambda m:m[1]+body(m[2],t,a)+"}",x) for x in fl])
            if re.search(r"extends (java\.lang\.)?Object\b",src):
                i3="".join(TU+"static @interface %s { %s }"%(u,"".join("%s%s %s() default %s;"%(t,a,e,"{ }" if a else T[t]) for e in sorted(els))) for u in sorted(used))
                f3=[x for x in fl if not x.startswith(("Object.java","java.java"))]
                var+=[f3+["Object.java\npackage p; class Object { %s }"%i3],f3+["java.java\npackage p; class java { static class lang { static class Object { %s } } }"%re.sub(r"@java\.lang\.annotation\.Target\(java\.lang\.annotation\.ElementType\.TYPE_USE\)","@Target(ElementType.TYPE_USE)",i3)]]
                var[-1][-1]=var[-1][-1].replace("package p;","package p; import java.lang.annotation.Target; import java.lang.annotation.ElementType;").replace("java.lang.String","String").replace("java.lang.Class<?>","Class<?>").replace("java.lang.Object.class","String.class")
            if not a:
                an_=set(re.findall(r"new (\w+)(?:<\w*>)?\([^()]*(?:\([^()]*\))?[^()]*\) \{ [^}]",src)); hs=sorted({re.search(r"([\w.]+)$",src[:int(i[2])])[1].split(".")[0] for i in l if i[2][0]!="v"}|{re.match(r"\w+",src[int(re.sub(r"\D","",i[2])):])[0] for i in l if i[2][0]=="v"})
                for j,x in enumerate(fl):
                    for h in re.finditer(r"\bclass (\w+)(?:<\w+>)?(?: extends [\w.<>]+)? ?\{",x):
                        if h[1] not in an_: continue
                        for hs_ in ([[h_] for h_ in hs]+([hs] if len(hs)>1 else [])):
                         fd="".join("public static final %s %s = %s; "%(t,m_,T[t]) for m_ in hs_); bb="public static final boolean b = true; " if re.search(r"(?<![\w.])b\b",src) else ""; ee="public static class E { public static final %s X = %s; } "%(t,T[t]) if "E.X" in src else ""
                         a4="".join(TU+"public static @interface %s { %s }"%(u,"".join("%s %s() default %s;"%(t,e,T[t]) for e in sorted(els))) for u in sorted(used))
                         for q_ in (fd,fd+bb+ee,a4,a4+fd+bb+ee,a4+bb+ee):
                             var.append(fl[:j]+[x[:h.end()]+" "+q_+x[h.end():]]+fl[j+1:])
                             if h[1] in ("Out","PP","B","P1"): e_=close(x,h.end()); var.append(fl[:j]+[x[:h.end()]+" "+q_+x[e_-1:]]+fl[j+1:])
            for j,x in enumerate(fl):
                h=re.search(r"\bclass (\w+)(?:<\w+>)?(?: extends [\w.<>]+)? ?\{",x)
                if h and h[1] not in("M","H","Zz"):
                    ins="".join(TU+"public static @interface %s { %s }"%(u,"".join("%s%s %s() default %s;"%(t,a,e,"{ }" if a else T[t]) for e in sorted(els))) for u in sorted(used))
                    put=lambda z_:var.append(fl[:j]+[x[:h.end()]+" "+z_+x[h.end():]]+fl[j+1:]); put(ins)
                    if own and len(own)>1: 
                        i2="".join(TU+"public static @interface %s { %s }"%(u,"".join("%s%s %s(); "%((t,a,e) if e=="v" else (own.get(e,"int"),"",e)) for e in sorted(own))) for u in sorted(used)); i2=re.sub(r"\bv\(\);","v() default %s;"%("{ }" if a else T[t]),i2) if 0 else i2
                        i2=re.sub(r"(\S+) (\w+)\(\); ",lambda m_:"%s %s() default %s; "%(m_[1],m_[2],"{ }" if m_[1].endswith("[]") else T.get(m_[1],T.get("java.lang."+m_[1],"@N" if m_[1]=="N" else m_[1]+".X"))),i2)
                        put(i2); put("static class A { %s }"%i2) if "@A." in src else 0
                    for c_ in set(re.findall(r"new (\w+)\(\w*\) \{",src))-{"Out"} if not a else ():
                        put("public static class %s { public %s() { } %s }"%(c_,c_,"".join("public static final %s %s = %s; "%(t,m_,T[t]) for m_ in "jkq" if m_ in src)))
                    if "@A." in src: put("static class A { %s }"%ins)
                    if not a:
                        cs=lambda M_:"".join("public static final %s %s = %s; "%(t,m_,T[t]) for m_ in M_ if not re.search(r"static final [\w.]+ %s\b"%m_,x))
                        low=[m_ for m_ in heads if m_!="S"]; put(cs(low)); put(cs(low)+ins)
                        put("public static class S { %s } "%cs(low)+cs(low)); put("public static class S { %s } "%cs(low)+cs(low)+ins); put("public static class E { %s } "%cs(low)+cs(low)+ins)
            var+=[fl[:j]+fl[j+1:] for j,x in enumerate(fl) if not x.startswith("M.")]+[fl]
            if not a and any("static boolean b;" in x or re.search(r"static [\w.<>\[\]]+ \w+;",x) for x in fl):
                hd=set(re.findall(r"(?<![\w.])\w+",src))
                cst=lambda x,T0:re.sub(r"static ([\w.<>\[\]]+) (\w+);",lambda m:m[0] if m[2] not in hd else "static final boolean b = true;" if m[2]=="b" else "static final %s %s = %s;"%(T0,m[2],T[T0]),x)
                var+=[[cst(x,t) for x in fl],[re.sub("static boolean b;","static final boolean b = true;",x) for x in fl]]
                var+=[[re.sub(r"enum E0 \{ X, k \}","class E0 { static final %s X = %s; }"%(t,T[t]),x) for x in fl]]
            nl=[re.sub(r"(static final (?:java\.lang\.)?String \w+ = )null;",r'\1"s";',x) for x in fl]
            if nl!=fl: var+=[nl]+[[re.sub(r"(static final (?:java\.lang\.)?String \w+ = )null;",r'\1"s";',x) for x in v] for v in var]
            if t=="int" and not a:
                for c_ in range(32):
                    g_=lambda i_,x_,y_: x_ if c_>>i_&1 else y_
                    mt="M.java\n%sclass M { static boolean b; static Object o; %s %s %s %s %s static Object h(Object x) { return x; } } class H { %s %s } class G<Z> { %s }"%("package p; " if "package p;" in src else "",g_(0,"static <X> X f(X x) { return x; }","static Object f(Object x) { return x; }"),g_(1,"static <X> X f(Object i, X x) { return x; } static <X> X f(int i, X x) { return x; }","static Object f(Object i, Object x) { return x; } static Object f(int i, Object x) { return x; }"),g_(1,"static <X> X f(X x, String i) { return x; } static <X> X f(X x, long i) { return x; }","static Object f(Object x, String i) { return x; } static Object f(Object x, long i) { return x; }"),g_(2,"static <X> X g(X x) { return x; }","static Object g(Object x) { return x; }"),g_(2,"static <X> X g(Object i, X x) { return x; }","static Object g(Object i, Object x) { return x; }"),g_(3,"<X> H(X x) { }","H(Object x) { }"),g_(4,"<X> H(X x, Object i) { }","H(Object x, Object i) { }"),g_(3,"<Y> G(Y z) { }","G(Object z) { }"))
                    var.append([mt]+[x for x in fl if not x.startswith("M.java")])
            for v in var:
                q="\3".join(v)
                if q in seen: continue
                seen.add(q)
                if not q: q="Zy.java\nclass Zy { }"
                if k%8==0: out.append("\1%d~%d\n%s"%(z,k//8,src))
                out.append("\2w%d\3%s"%(k,q)); k+=1
            
b=G+"out/gnd%d.b"%os.getpid(); open(b,"w",newline="").write("".join(out)); print("programs",len(items),"worlds",sum(o[0]=="\2" for o in out),flush=True)
subprocess.run(["bash","-c",". %senv.sh; worp run %s %s.o >/dev/null 2>&1"%(G,b,b)])
A=collections.defaultdict(set); C=collections.defaultdict(set); acc=collections.Counter()
for l in open(b+".o",encoding="utf-8",newline="\n"):
    r=l.rstrip("\n").split("\t")
    if r[0]=="#": z=int(r[1].split("~")[0]); w=r[1]; ok=0
    elif r[0]=="OK": ok=1; acc[z]+=1
    elif ok and r[0]=="N": A[z,r[1]].add(r[5].split(":")[0])
    elif ok and r[0]=="C": C[z,r[1].split(":")[0][1:]].add(w)
T=collections.Counter(); left=[]
for z,(nm,n,src,l) in enumerate(items):
    bad=[]
    for i in l:
        if i[2][0]=="v":
            c=len(C[z,re.match(r"v(\d+)",i[2])[1]]); two=0<c<acc[z] or c and i[4]==["False"] or c<acc[z] and i[4]==["True"]
        else: two=len(A[z,i[2]]|set(i[4]))>1
        T["two" if two else "one"]+=1
        if not two: bad.append(i)
    if bad: left.append((nm,n,src,bad)); 
os.remove(b); os.remove(b+".o")
print(dict(T))
for nm,n,src,bad in left:
    print("###",nm,n,"\n"+src.strip())
    for i in bad: print("    ",i[0],i[2],i[3],i[4],"|",i[5])
