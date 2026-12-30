"""fz.py SEED N OUT: random expressions / statements around an untyped j"""
import sys,random
sys.path.insert(0,"/home/user/ja1h-work")
from t1 import C,E
R=random.Random(1)
C+="static <X> X gfu(java.util.function.Function<String,X> f){return null;} static int hfu(java.util.function.Function<Integer,Object> f){return 1;} static <X> int c1(X x,java.util.function.Consumer<X> f){return 1;} static int c2(Object x,java.util.function.Consumer<String> f){return 1;} static <X> X c3(java.util.function.Consumer<X> f){return null;} static <X> java.util.function.Consumer<X> cid(java.util.function.Consumer<X> f){return f;} static <X> int c5(java.util.function.Consumer<X> f,X x){return 1;} static int hsu(java.util.function.Supplier<Object> f){return 1;} static int c7(Object x,java.util.function.Function<Object,Object> f){return 1;} static int hrr(Runnable f,Object o){return 1;} static byte by; static long lo; static C cc; static <X extends Number> X gnu(X x){return x;} static java.util.List<String> hl(Object x){return null;}"
E+="record Rg<X>(X x){} class Cg<X>{Cg(X x,java.util.function.Consumer<X> f){} java.util.function.Consumer<X> f; void m(java.util.function.Consumer<X> f){} static <Y> void s(Y y,java.util.function.Consumer<Y> f){}} class D extends C{}"
ATOM=["j"]*8+["1","\"a\"","null","o","i","s","b","cc","new C()","ia","'a'","2L","1.5","by","lo","true","this","C.class","new D()","new Q<>(1)","new Q<Object>()"]
c=lambda *a:R.choice(a)
def ex(d):
    if d<=0 or R.random()<.12: return R.choice(ATOM)
    k=R.randrange(34); x=lambda:ex(d-1)
    if k==0: return "(%s)"%x()
    if k<=2: return "%s%s"%(c("-","~","!","-"),prim(d))
    if k<=5: return "%s%s%s"%(prim(d),c("+","+","-","==","&&","<","|","!=","||","<<"),prim(d))
    if k<=9: return "%s?%s:%s"%(c("b","true","b","j","i==1"),noq(d),noq(d))
    if k<=11: return sw(d)
    if k==12: return "(%s)%s"%(c("int","String","C","Object","Runnable","long","boolean"),prim(d))
    if k==13: return "%s%s%s"%(c("j","o","i","s","b","j","ia[0]","j.x"),c("=","=","+="),x())
    if k==14: return prim(d)+c(".x",".f",".foo","[0]",".length",".o")
    if k==15: return prim(d)+c(".m()",".toString()",".get()",".id(%s)"%arg(d),".g2(%s)"%arg(d),".equals(%s)"%arg(d),".hashCode()",".m2(%s)"%arg(d))
    if k<=25: return c("g","h","hs","hi","gl","gn","ov","ov2","ov3","hl","gq","gv","hv","nope","hc","B0.g","B0.<Object>g","B0.h","gcl","C.sg","java.util.List.of","String.valueOf","gnu","g","g","h","gsup","hsu","gfu","hfu","c3","cid")+"("+arg(d)+")"
    if k==26: return c("gg","c1","c5","c2","gfun","Math.max","gv","hs2","hv","c7","hrr")+"(%s,%s)"%(arg(d),arg(d))
    if k<=28: return c("new Q<>(%s)","new Q<Object>(%s)","new C(%s)","new Q<>(%s){}","new C(%s){}","new C2(%s)","new Q<>(%s)","new C(%s){Object w=j;}")%arg(d)
    if k==29: return "%s instanceof %s"%(prim(d),c("C","String"))
    if k==30: return c("new int[]{%s}","new Object[]{%s}","new int[]{%s}[0]")%x()
    if k==31: return "j.new C()"
    if k==32: return c("j++","--j","i++")
    return x()
def prim(d):
    e=ex(d-1); return e if e.replace(".","").isalnum() else "(%s)"%e
def noq(d):
    e=ex(d-1); return "(%s)"%e if "?" in e or "=" in e and e[0] not in "({" else e
def sw(d):
    n=R.randrange(1,5); o=[]
    if R.random()<.2:
        return "switch(i){%s default: %s}"%("".join("case %d: %s "%(i,st(d)) for i in range(1,n)),st(d))
    for i in range(1,n+1):
        o.append(("case %d->"%i if i<n else "default->")+(x+";" if (x:=ex(d-1)) and R.random()<.75 else "{%s}"%st(d)))
    return "switch(%s){%s}"%(c("i","1","j"),"".join(o))
W=[0]
def st(d):
    W[0]+=1; r="r%d"%W[0]
    return c("yield %s;"%ex(d-1),"yield %s;"%ex(d-1),"if(b)yield %s;else yield %s;"%(ex(d-1),ex(d-1)),"{var %s=%s;yield %s;}"%(r,ex(d-1),r),"if(b){yield %s;}throw null;"%ex(d-1),"for(var %s:%s)if(b)yield %s;yield %s;"%(r,ex(d-1),r,ex(d-1)),"try{yield %s;}finally{}"%ex(d-1))
def lam(d):
    p=c("x","(x)","()","(var x)","(String x)","x"); p=p.replace("x","x%d"%W[0]); W[0]+=1
    return p+"->"+c("%s"%ex(d-1),"{}","{return %s;}"%ex(d-1),lamq(d) if d>1 else "{}")
def lamq(d):
    v="q"; return c("%s->{}","(%s)->{}","(var %s)->{}","%s->%s.x","%s->1","%%s->%s"%ex(d-1).replace("%","")).replace("%s",v)
def arg(d):
    r=R.random()
    if r<.55: return ex(d-1)
    if r<.65: return c("j::m","new C()::m","B0::hs","B0::g","C::new","(j::m)","o::equals","j.x::m","g(j)::x","b?j::m:null","b?B0::g:j::m")
    if r<.75: return lam(d)
    if r<.9: return lamq(d)
    if r<.95: return "b?%s:%s"%(lamq(d),noq(d))
    return "switch(1){default->%s;}"%lamq(d)
LIB="class B0{%s}\n%s"%(C.replace("A.","B0.").replace("private",""),E)
