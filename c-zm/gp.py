"""gp.py N SEED: errors in the expressions of a parameter's bounds, typeof, _Alignas, casts and type names; one or two errors in different places"""
import random,sys
N=int(sys.argv[1]); R=random.Random(int(sys.argv[2])); C=R.choice; ch=lambda p:R.random()<p
PRE="typedef int T; struct k { int m; int n[4]; int w : 3; } ks, *kp; int x, y, arr[4]; int *ip; double d; void *vp; int g(int, int); int g1(int); typedef float V4 __attribute__((ext_vector_type(4))); typedef int I4 __attribute__((vector_size(16))); V4 v4; I4 i4; struct q; struct q *qp; void vf(void); __builtin_va_list ap; const int cx = 1; extern int inc[]; _Complex double cd; "
def leaf(): return C(["1","2","x","y","d","ip","kp","ks","v4","i4","qp","arr","vf","vp","cx","\"a\"","ks.m","arr[1]","kp->n","'c'","1.5","cd","inc","0","(void)0","*qp","ks.w","T1"]).replace("T1","g1")
def tn(k=0): return C(["int","T","V4","I4","char","struct q","struct k","void","int *","struct q *","int[2]","int (*)(void)","double","short","float","int[-1]","enum { QA }","_Atomic(int)","__typeof__(%s)"%(ex(3) if k<1 else "x"),"int[%s]"%(ex(3) if k<1 else "2")]) if not ch(.02) else "int(void)"
def ex(k=0):
    if k>2 or ch(.12+.12*k): return leaf()
    e=lambda:ex(k+1)
    return C([lambda:f"g1({e()})",lambda:f"g({e()}, {e()})",lambda:f"({e()})",lambda:f"({e()})->m",lambda:f"({e()}).m",lambda:f"({e()})[{e()}]",lambda:f"*({e()})",lambda:f"&({e()})",lambda:f"-({e()})",lambda:f"!({e()})",lambda:f"~({e()})",
     lambda:f"({e()}) + ({e()})",lambda:f"({e()}) - ({e()})",lambda:f"({e()}) * ({e()})",lambda:f"({e()}) % ({e()})",lambda:f"({e()}) << ({e()})",lambda:f"({e()}) == ({e()})",lambda:f"({e()}) < ({e()})",lambda:f"({e()}) && ({e()})",lambda:f"({e()}) & ({e()})",
     lambda:f"({e()}) = ({e()})",lambda:f"({e()}) += ({e()})",lambda:f"({e()})++",lambda:f"--({e()})",lambda:f"({e()}), ({e()})",lambda:f"({e()}) ? ({e()}) : ({e()})",lambda:f"({e()}) ?: ({e()})",
     lambda:f"({tn(k)})({e()})",lambda:f"sizeof({e()})",lambda:f"sizeof({tn(k)})",lambda:f"_Alignof({tn(k)})",lambda:f"__builtin_convertvector({e()}, {tn(k)})",lambda:f"__builtin_convertvector({e()}, V4)",lambda:f"__builtin_shufflevector({e()}, {e()}, 0, 1)",
     lambda:f"__builtin_va_arg(ap, {tn(k)})",lambda:f"__builtin_va_arg({e()}, int)",lambda:f"__builtin_choose_expr({e()}, {e()}, {e()})",lambda:f"__builtin_offsetof({tn(k)}, m)",lambda:f"__builtin_offsetof(struct k, n[{e()}])",lambda:f"__builtin_types_compatible_p({tn(k)}, {tn(k)})",lambda:f"__builtin_bit_cast({tn(k)}, {e()})",
     lambda:f"_Generic({e()}, int: {e()}, default: {e()})",lambda:f"_Generic({e()}, {tn(k)}: {e()})",lambda:f"({tn(k)}){{ {e()} }}",lambda:f"((struct k){{ .m = {e()} }}).m",lambda:f"__builtin_abs({e()})",lambda:f"__atomic_load_n({e()}, 0)",lambda:f"__sync_fetch_and_add({e()}, 1)",lambda:f"({e()})({e()})",lambda:f"__extension__ ({e()})",lambda:f"__real__ ({e()})",lambda:f"__builtin_expect({e()}, 1)",lambda:f"__builtin_strlen({e()})"])()
AT=["__attribute__((unused))","__attribute__((aligned(3)))","__attribute__((aligned(8)))","__attribute__((vector_size(3)))","__attribute__((mode(ZZ)))","__attribute__((regparm(9)))"]
def par(n):
    t=C(["int"]*6+["struct q","void","T","unsigned float",f"__typeof__({ex(1)})",f"_Alignas({ex(1)}) int",f"_Atomic({tn()})",f"__typeof__({tn()})","enum zz","struct k"])
    if ch(.1): t=C([t+" "+C(AT),C(AT)+" "+t])
    d=C([f"{n}[{ex()}]"]*8+[f"{n}[2][{ex()}]",f"{n}[{ex()}][{ex(1)}]",f"(*{n})[{ex()}]",f"(*{n})(int b[{ex()}])",f"*{n}",n,f"{n}[static {ex()}]",f"{n}[]",f"[{ex()}]",f"{n}[{ex()}](void)"])
    if ch(.1): d+=" "+C(AT)
    return t+" "+d
def ps(): return ", ".join(par(n) for n in "abc"[:C((1,1,2,2,3))])
X=[lambda:f"void h({ps()});",lambda:f"void h({ps()}) {{ }}",lambda:f"void h({ps()}) {{ !(int){{g1(1, 2)}}; }}",lambda:f"int (*h)({ps()});",lambda:f"typedef void H({ps()});",lambda:f"struct z {{ int (*f)({ps()}); }};",lambda:f"void h(void) {{ void f({ps()}); }}",lambda:f"int h(a, b) {par('a')}; int b; {{ return 0; }}",lambda:f"int k = sizeof(int (*)({ps()}));",lambda:f"void h(void) {{ (void)(int (*)({ps()}))0; }}",
 lambda:f"void h({ps()}); int k = {ex(1)};",lambda:f"int xx[{ex()}];",lambda:f"void h(void) {{ static int xx[{ex()}]; }}",lambda:f"struct z {{ int xx[{ex()}]; int ww : {ex(1)}; }};",lambda:f"__typeof__({ex()}) xx[{ex(1)}];",lambda:f"_Alignas({ex()}) int xx[{ex(1)}];",lambda:f"int xx[{ex()}] {C(AT)};",lambda:f"int xx __attribute__((aligned({ex()})));",lambda:f"int k = sizeof({tn()});",lambda:f"int k = ({tn()})({ex()});",lambda:f"enum z {{ ZA = {ex()}, ZB = {ex(1)} }};",lambda:f"void h({ps()}) 5;"]
seen=set()
while len(seen)<N:
    l=PRE+C(X[:10] if ch(.6) else X)()
    if l not in seen and len(l)<900: seen.add(l); print(l)
