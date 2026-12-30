"""atk2.py SEED N: has ``var q = switch …`` (values of many types, one or more without a type) a type?  javac (Pr) against the _Var, in several
worlds (other files with types named like those of java.lang)"""
import sys,random,subprocess,collections,re,os
from orionparser.graph import java_builder as JB
from orionparser.languages.java.pipeline import JavaPipeline
a,N=int(sys.argv[1]),int(sys.argv[2]); sh=int(sys.argv[3]) if len(sys.argv)>3 else 8
G="/home/user/ja1i-work/"; f=G+"tmp/a2_%d"%a; S={}
FLD=["static byte by; static short sh; static char ch; static int i; static long l; static float fl; static double d; static boolean b;","static Integer bi; static Long bl; static Character bc; static Boolean bb; static Byte bby; static Double bd; static java.lang.Integer jbi; static java.lang.Short jbs;","static Object o; static java.lang.Object jo; static String s; static java.lang.String js; static Number n; static CharSequence cs; static Comparable cm; static Enum en; static Class cl; static Class<?> clq;","static C c; static D dd; static F ff; static I ii; static E e; static G<String> gs; static G gr; static G<Integer> gi; static GG gg; static X x; static AO ao;","static int[] ia; static int[][] iaa; static String[] sa; static C[] ca; static Object[] oa; static D[] da;","static final int ci = 5; static final int big = 70000; static final byte cb = 3; static final char cc = 'c'; static final String cs2 = \"k\"; static final int un = U.I;","static int mi() { return 1; } static String ms() { return null; } static C mc() { return null; } static <T> T mg() { return null; } static int mo(int z) { return 1; } static long mo(String z) { return 1; } C inst; static java.util.List<String> li; static java.util.List lr;"]
CL="class C { } class D extends C implements I { } class F extends D { } interface I { } enum E { X, Y { } } class G<Z> { } class GG extends G<String> { } class X extends U { } class AO extends java.lang.Object { } class U { static final int I = 1; }"
AT=["by","sh","ch","i","l","fl","d","b","bi","bl","bc","bb","bby","bd","jbi","jbs","o","jo","s","js","n","cs","cm","en","cl","clq","c","dd","ff","ii","e","gs","gr","gi","gg","x","ao","ia","iaa","sa","ca","oa","da","ci","big","cb","cc","cs2","un","inst","li","lr","mi()","ms()","mc()","mg()","mo(1)",'mo("a")',"1","5L","'x'","1.5","2f",'"a"',"null","true","this","this.inst","A.i","E.X","C.class","int.class","D.class","new C()","new D()","new F() { }","new I() { }","new G<>()","new G<String>()","new G()","new C[1]","new int[] { 1 }","new String[0][1]","new java.lang.Object()","new Object()","(byte) 1","(short) 5","(char) 65","(Object) c","(C) dd","(String) o","(int) 5L","(java.lang.String) null","(Runnable) () -> { }","ia[0]","iaa[0]","ca[0]","ia.length","s.length()","c = dd","i = 1","by += 1","i++","-by","~i","!b","(Integer) i","(Object & Comparable) o","(o instanceof C)","new U()","li.get(0)","ff.inst"]
NUM=["by","sh","ch","i","l","fl","d","bi","bl","bc","1","5L","'x'","1.5","ci","cb","cc","un","(byte) 1","mi()","(short) 5"]
R=None
def ex(k):
    r=R.random()
    if k<=0 or r<.5: return R.choice(AT)
    if r<.62: return "(%s)"%ex(k-1)
    if r<.76: return "b ? %s : %s"%(ex(k-1),ex(k-1))
    if r<.86: return "%s %s %s"%(R.choice(NUM),R.choice(("+","-","*","/","<<","&","<","==")),R.choice(NUM))
    if r<.91: return "%s + %s"%tuple(R.sample([R.choice(("s","js",'"a"',"cs2")),R.choice(AT)],2))
    if r<.95: return "switch (1) { case 1 -> %s; default -> %s; }"%(ex(k-1),ex(k-1))
    return "%s%s"%(R.choice(("-","+","~")),R.choice(NUM))
J=["j","(j)","j.x","j.m()","-j","g0(j)","j + 1","j","b ? j : 1"]
def sw(vals):
    k=R.randrange(3); o=[]
    for z,v in enumerate(vals):
        lab="default" if z==len(vals)-1 else "case %d"%(z+1)
        if k==0 or k==2 and R.random()<.5: o.append("%s -> %s;"%(lab,v) if R.random()<.8 or k==2 else "%s -> { yield %s; }"%(lab,v))
        elif k==2: o.append(R.choice(("%s -> { if (b) yield %s; else yield %s; }"%(lab,v,v),"%s -> { yield %s; }"%(lab,v),"%s -> { try { yield %s; } finally { } }"%(lab,v),"%s -> { while (b) { yield %s; } throw null; }"%(lab,v),"%s -> { L: { yield %s; } }"%(lab,v),"%s -> { class C { } yield %s; }"%(lab,v),"%s -> { synchronized (o) { yield %s; } }"%(lab,v),"%s -> { for (;;) { yield %s; } }"%(lab,v),"%s -> { do { yield %s; } while (b); }"%(lab,v))))
    if k==1: o=[("default" if z==len(vals)-1 else "case %d"%(z+1))+": yield %s;"%v for z,v in enumerate(vals)]
    return "switch (1) { %s }"%" ".join(o)
z=0
TY=["Object","String","Integer","Number","Comparable","Enum","Class","Character","Long","C"]
while len(S)<N:
    R=random.Random(a*100003+z); z+=1
    n=R.choice((2,2,3,3,4)); vals=[ex(R.choice((0,0,1,2))) for _ in range(n)]
    if R.random()<.5:   # related types more often
        fam=R.choice((["i","1","-1","bi","ci","mi()","jbi","(int) 5L","i + 1","null","o","jo"],["c","dd","ff","new C()","new D()","null","ii","o","jo","new F() { }","mc()","x"],["s","js",'"a"',"ms()","cs2","null","cs","cm","o",'s + 1',"jo"],["gs","gr","gg","gi","new G<>()","new G<String>()","null","jo"],["C.class","D.class","cl","clq","C.class","jo"],["by","cb","1","(byte) 1","big","ci","un","ch","cc","'x'","sh"],["ia","oa","ca","da","sa","jo","null"]))
        vals=[R.choice(fam) for _ in range(n)]
    for p in R.sample(range(n),R.choice((1,1,1,2)) if n>2 else 1): vals[p]=R.choice(J)
    fl=" ".join(FLD); fac=R.choice(("","","static Object f1 = 1;",'static String f2 = "a";',"static Integer f3 = 1;",'static java.lang.String f4 = "a";','static Object f5 = b ? 1 : "a"; static String g5() { return "s"; }'))
    pre=R.choice(("","","","class C { } ","final int i = 5; ",'String c = "a"; '))
    host=R.choice(("Object z","int z","Object z","java.lang.Object z"))
    S["p%d"%z]="package p; class A { %s %s static <T> T g0(T t) { return t; } %s = switch (1) { default -> { if (false) { var j = j = null; %svar q = %s; } yield 1; } }; } %s"%(fl,fac,host,pre,sw(vals),CL)
W=[""]+["%s.java\npackage p; class %s%s { }"%(t,t,"<T>" if t in("Class","Comparable") else "") for t in TY[:9]]+["java.java\npackage p; class java { static class lang { static class Object { } static class String { } static class Integer { } static class Short { } } static class util { static class List<Z> { Z get(int i) { return null; } } } }"]
o=[]
for n,s in S.items():
    R=random.Random(n); ws=[W[0]]+[w for w in W[1:] if re.search(r"\b%s\b"%w.split(".")[0],s)]; ws=[ws[0]]+ws[1:]
    o.append("\1%s\n%s%s\n"%(n,s,"".join("\2w%d%s"%(i,"\3"+w if w else "") for i,w in enumerate(ws))))
open(f+".b","w").write("".join(o))
subprocess.run(["bash","-c",". %senv.sh; nice -n 15 $ORION_JDK/bin/java -Xss64m -Xmx2g -XX:+UseSerialGC $EXP -cp $N/new8/cls8:$N/cls Pr %s.b %s.p 2>%s.e"%(G,f,f,f)])
P=JavaPipeline(); C=collections.Counter(); D={}; seen=collections.defaultdict(set)
for l in open(f+".p"):
    n,v,*vs=l.rstrip("\n").split("\t"); n,w=n.split("@"); C[v.split()[0]]+=1
    if v!="OK": continue
    for y in vs:
        m=re.match(r"(\d+)(.)",y); p=int(m[1])
        if S[n][p:p+3] in("q =","q ="): seen[n].add(m[2])
bad=[]; over=[]
for n,t in seen.items():
    s=S[n]; B=JB._Builder(s,"A.java",P.parse(s)); B.build(); q=[x for x in B.declared.values() if x.name=="q"][0]
    C["".join(sorted(t)),q.untyped]+=1
    if "E" in t and not q.untyped: bad.append(n)
    if t=={"T"} and q.untyped: over.append(n)
print(dict(C)); 
for n in bad[:sh]: print("BAD",n,S[n][S[n].index("var j"):S[n].rindex(" } yield 1;")])
for n in over[:sh]: print("OVER",n,S[n][S[n].index("var j")+16:S[n].rindex(" } yield 1;")])
