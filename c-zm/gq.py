"""gq.py N SEED: two to four things in one declaration, block or parameter list, some wrong in Sema, the type names, the lexer or the syntax"""
import random,sys
N=int(sys.argv[1]); R=random.Random(int(sys.argv[2])); C=R.choice; ch=lambda p:R.random()<p
PRE="struct s { int m; long l; int w : 3; } sv; int y, *ip; struct q; struct q *qp; enum e { E0, E1 = 8 }; typedef int T; void vf(void); int g1(int); "
EX=["1","2","y","y ?: 1","u","08","5 6","y.m","1 = 2","1 / 0","1.5 % 2","*qp","sizeof(struct q)","sizeof(int [-1])","sv.zz","(y = 1)","-1","0","sizeof(void)","0b11","u + 08","y.m + u","g1(ip)","g2(1)","({ 1; })","(int){ y.m }","_Alignof(y)","sizeof(enum nn)","(struct q)1","1 +","sizeof(int (void, int))","E1","__builtin_offsetof(struct s, zz)","_Generic(1, char: 2)","'ab","\"a\" 1","0x","1.5.2","sizeof(int __attribute__((aligned(3))))","(int [u])1"]
AT=["","","","","__attribute__((aligned(3)))","__attribute__((aligned(u)))","__attribute__((unused))","__attribute__((aligned(08)))","__attribute__((mode(ZZ)))","__attribute__((vector_size(3)))","__attribute__((section(1)))","__attribute__((aligned(y.m)))","[[deprecated]]"]
TY=["int"]*9+["T","struct q","void","enum nn","enum s","struct s","unsigned float","long","__typeof__(y.m)","__typeof__(u)","_Alignas(3) int","_Alignas(08) int","_Atomic(int [2])","__int128","const","struct { int a[-1]; }","enum { QQ = 1 / 0 }","__typeof__(y ?: 1)","struct t2 { int a; int a; }"]
e=lambda:C(EX) if ch(.6) else C(EX[:3])
def d(n): return C([n]*3+["*"+n,f"{n}[{e()}]",f"{n}[{e()}]",f"{n}[{e()}]",f"{n}[2][{e()}]",f"(*{n})[{e()}]",f"(*{n})(int a, int b[{e()}])",f"(*{n})(void, int)",f"{n}[]",f"({n})"])
def decl(n,init=True):
    s=f"{C(AT)} {C(TY)} {C(AT)} {d(n)} {C(AT)}"
    if init and ch(.35): s+=" = "+C([e(),"{ "+e()+" }","{ "+e()+", "+e()+" }"])
    return s+C([";"]*14+["",";;"," 5;",")"])
def mem(n): 
    if ch(.35): return f"{C(TY)} {C(AT)} {C([n,n,''])} : {e()} {C(AT)};"
    return decl(n,False)
def st(n): return C([lambda:decl(n)]*5+[lambda:f"y = {e()};",lambda:f"{e()};",lambda:f"if ({e()}) y = {e()};",lambda:f"return {e()};",lambda:f"{{ {decl(n)} y = {e()}; }}",lambda:f"switch (y) {{ case {e()}: ; case {e()}: ; }}",lambda:f"L{n}: {decl(n)}",lambda:f"g1({e()}, {e()});",lambda:f"for (int i = {e()}; i < {e()}; i++) ;",lambda:f"(void)({C(TY)} *){e()};",lambda:"goto X;",lambda:f"y = {e()}, y = {e()};"])()
def par(n): return f"{C(AT)} {C(TY)} {C(AT)} {C([d(n),d(n),d(''),''])} {C(AT)}"
ns="abcd"
def k(): return C((2,2,3,3,4))
X=[lambda:f"struct z {{ {' '.join(mem(n) for n in ns[:k()])} }}{C([';',';',' v;',' 5;'])}",lambda:f"void h(void) {{ {' '.join(st(n) for n in ns[:k()])} }}",lambda:f"void h(void) {{ {' '.join(st(n) for n in ns[:k()])} }}",lambda:f"int f({', '.join(par(n) for n in ns[:k()])}){C([';',';',' { return 0; }',' 5;'])}",lambda:f"int f(a, b) {decl('a',False)} {decl('b',False)} {{ return {e()}; }}",
 lambda:f"enum z {{ {', '.join(x+' = '+e() for x in ('A','B','C')[:k()])} }};",lambda:f"int x[] = {{ {', '.join(e() for _ in range(k()))} }};",lambda:" ".join(decl(n) for n in ns[:k()]),lambda:f"int x = {e()}, {d('b')} = {e()}, {d('c')};",lambda:f"int k = sizeof(int (*)({', '.join(par('') for _ in range(k()))})) + {e()};",lambda:f"struct s v = {{ .m = {e()}, .l = {e()} }};"]
seen=set()
while len(seen)<N:
    l=PRE+" ".join(C(X)().split())
    if "'ab" in l and l.count("'")%2==0: continue
    if l not in seen: seen.add(l); print(l)
