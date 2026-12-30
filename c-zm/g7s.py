"""g7.py: Checker 7's sets around §12.22.23 -> gen/{na..nh}.txt (seed 7701). One snippet per line, \\n = newline."""
import random
from pathlib import Path
G=Path("/home/user/a9zl/mp10/gen"); R=random.Random(__import__("sys").argv[1]); c=R.choice; ch=lambda p:R.random()<p
def save(n,k,f):
    S=[];seen=set()
    for _ in range(k*40):
        s=f().strip()
        if s not in seen: seen.add(s); S.append(s)
        if len(S)==k: break
    (G/f"{n}.txt").write_text("\n".join(S)+"\n"); print(n,len(S))
P0="struct s { int m; long l; int w : 3; }; union uu { int a; }; enum e { E0, E1 = 8 }; typedef int T; extern int g[]; int y; int *ip; struct s sv; struct q; struct q *qp; void vf(void);"
GA=["unused","aligned(8)","aligned","packed","may_alias","deprecated","aligned(4)","vector_size(16)","aligned(sizeof(long))","mode(SI)","deprecated(\"a\")","aligned(E1)"]
def gat(l=None): return f"__attribute__(({', '.join(c(l or GA) for _ in range(c((1,1,1,2))))}))"
BA=["aligned(u)","aligned(3)","aligned(*qp)","aligned(y.m)","vector_size(3)","vector_size()","vector_size(1,2)","mode(ZZ)","mode()","regparm(9)","regparm()","regparm(u)","section(1)","aligned(1,2)","deprecated(1)","aligned(08)","cleanup(u)","aligned(y)","alias(1)","ext_vector_type(0)","aligned(sizeof(struct q))","aligned(ip)","aligned(4 8)","vector_size(sizeof(struct q))","weak(1)","aligned(-8)","visibility(\"x\")","aligned(1.0)"]
# --- na: specifiers that end with ')' + attributes + every follower, valid mostly
def tysp(): return c(["__typeof__(int)","__typeof__(y)","typeof(T)" ,"_Atomic(int)","_Atomic(T)","__typeof__(int *)","__typeof__(sv.m)","__typeof__(struct s)","__typeof__(enum e)","_Alignas(8) int","int _Alignas(16)","__typeof__(int) const","const __typeof__(T)","__typeof__(__typeof__(int))","_Atomic(__typeof__(y))","T","int","struct s","enum e","__typeof__(g[0])","__typeof__(&y)","__typeof__(vf)","__typeof__(int[2])","__typeof__(\"ab\")"])
def decl(n): return c([n,f"({n})",f"*{n}",f"(*{n})",f"(*{n})(void)",f"{n}[2]",f"({n})[2]",f"({n}[2])",f"(*{n})[3]",f"*(*{n})(int)",f"(*{n}[2])(void)"])
def na():
    t=tysp(); a=gat(["unused","aligned(8)","aligned","may_alias","aligned(4)","deprecated","aligned(E1)"]) if ch(.9) else gat()
    k=R.randrange(13)
    if k==0: s=f"{t} {a} {decl('x')};"
    elif k==1: s=f"struct z {{ {t} {a} {decl('x')}; int k; }};"
    elif k==2: s=f"struct z {{ {t.replace('_Alignas(8) ','')} {a} {c([': 2','x : 2','x : 2, : 3',': 0'])}; int k; }};"
    elif k==3: s=f"int f({t} {a} {decl('x')});"
    elif k==4: s=f"int f({t} {a}{c(['',' [2]',' (void)',' *',' (*)(void)',' (*)[2]',' * const',' *[2]'])});"
    elif k==5: s=f"int f(a) {t} {a} {decl('a')}; {{ return 0; }}"
    elif k==6: s=f"void f(void) {{ {t} {a} {decl('x')}; }}"
    elif k==7: s=f"int k = {c(['sizeof','_Alignof','__alignof__'])}({t} {a}{c(['',' *',' (*)(void)',' [2]',' *[2]',' (*)[2]'])});"
    elif k==8: s=f"void f(void) {{ (void)({t} {a}{c(['',' *'])}){c(['0','y','ip','{ 0 }','1.5'])}; }}"
    elif k==9: s=f"typedef {t} {a} {decl('X')}; X v;"
    elif k==10: s=f"__typeof__({t} {a}{c(['',' *'])}) {decl('x')};"
    elif k==11: s=f"int k = _Generic(y, {t} {a}{c(['',' *'])}: 1, default: 2);"
    else: s=f"{t} {a} f({t} {a} {decl('x')}, {t} {a}) {{ return 0; }}" if ch(.5) else f"{t} {a} {decl('x')}, {a} {decl('z')};"
    return P0+" "+s
# --- nb: tags, typedefs of the same name, scopes, strings in an attribute's argument, pragmas
def nb():
    n=c("ab"); k=c(["enum","enum","enum","struct","union"]); body={"enum":f"{{ {n.upper()} = 8 }}","struct":"{ int m, k; }","union":"{ int m; long k; }"}[k]
    d=c([f"typedef {k} {n} {body} {n};",f"typedef {k} {n} {body} {n}, *P{n};",f"{k} {n} {body};",f"typedef {k} {n} {n}; {k} {n} {body};" if k!="enum" else f"enum {n} {body}; typedef enum {n} {n};",f"{k} {n} {body} {n};",f"typedef int {n}; {k} {n} {body};",f"extern {k} {n} {body} {n};",f"void {n}(void); {k} {n} {body};"])
    use=c([f"{k} {n}"]*6+[f"{c(['enum','struct','union'])} {n}",n,f"const {k} {n}",f"{k} {n} *",f"{k} {n}[2]",f"{k} {n} (*)({k} {n})",f"{k} q{n} *"])
    e=c([f"sizeof({use})",f"_Alignof({use})",f"({use})8",f"_Generic(({use})8, {use}: 8, default: 4)",f"_Generic(1, int: sizeof({use}), default: 4)",f"8 + 0 * sizeof({use})",f"sizeof({use}) ? 8 : 4",f"__builtin_types_compatible_p({use}, {use}) * 8",f"_Generic(\"{c(['enum','struct'])} {n}\", char *: 8)",f"sizeof(__typeof__({use}))",f"sizeof(({use} *)0)",f"sizeof(_Atomic({use}))",f"8 + sizeof({use}) - _Alignof({use})",f"__alignof__(({use} *)0)"])
    a=c(["aligned","aligned","aligned","vector_size","alloc_align"]); e=e if a!="vector_size" else f"4 * ({e})"
    x=f"__attribute__(({a}({e})))"
    if a=="alloc_align": s=f"void *x(int) __attribute__((alloc_align(8 - 7 + 0 * ({e}))));"
    else: s=c([f"int x {x};",f"int {x} x;",f"struct z {{ int x {x}; int j; }};",f"int f(int x {x});",f"void f(void) {{ int x {x}; }}",f"typedef int X {x};",f"void f({k} {n} *p) {{ int x {x}; }}",f"void f(void) {{ {c(['enum','struct'])} {n} {{ {c(['QQ','int QQ;'])} }}; int x {x}; }}",f"void f(int {n}) {{ int x {x}; }}",f"struct {{ int j; }} {x} x;"])
    p=""
    if ch(.25): p=f"#pragma {c(['GCC','clang'])} diagnostic {c(['ignored','warning','error'])} \"-W{c(['pedantic','gnu','gnu-enum-forward-reference','extra','everything','gnu-alignof-expression'])}\"\\n"
    if ch(.12): s="__extension__ "+s
    return p+d+" "+s if ch(.7) else d+"\\n"+p+s
# --- nc: typeof operands x initializers
def nc():
    o=c(["y.m","*y","u","sv.b","sv.w","sv->m","y()","&1","vf()","vf","g","int[]","int[2]","int[-1]","int[1 / 0]","int[u]","struct q","struct q *","*qp","void","sizeof(struct q)","_Generic(1, char: 2)","_Generic(1, default: sv)","__typeof__(y.m)","__typeof__(u) *","_Atomic(int[2])","_Atomic(y)","(char)sv","(struct s){ .m = 1 }","(struct s){ .n = 1 }","(int[]){ 1, u }","((struct s *)0)->w","y = 1","y++","-ip","!sv","1 ? sv : 1","ip + ip","\"ab\"","L'a'","enum e","enum nope","union s","sv","ip[sv]","__real__ sv","__builtin_choose_expr(y, 1, 2)","__builtin_offsetof(struct s, zz)","__extension__ y.m","(y.m)","(void)y.m","int (*)(void)","int(void)","T","T *","08","1.5.2","g[0]"])
    if ch(.06): o="({ "+c(["y.m","1","u","sv"])+"; })"
    i=c(["{ [0] = 1 }","{ .m = 1 }","{ 1 }","{ 1, 2 }","1","{ { 1 } }","{ [0] = { [1] = 1 } }","{ .zz = 1 }","{ [-1] = 1 }","{ [y] = 1 }","{ [0 ... 1] = 3 }","u","{ u }","&y","\"ab\"","{ \"ab\" }","{ }","{ [0].m = 1 }","{ .m.k = 2 }","sv","{ sv }","{ [u] = 1 }","{ .m[0] = 1 }","{ .l = y.m }"])
    d=c(["x","x","x","x[2]","x[]","*x","(*x)[2]","x[-1]"]); t=f"{c(['__typeof__','__typeof__','__typeof__','typeof','const __typeof__','static __typeof__'])}({o})"
    s=c([f"{t} {d} = {i};",f"{t} {d} = {i};",f"{t} {d} = {i}, z[-1];",f"struct z {{ {t} {d if '[]' not in d else 'x'}; int k; }} v = {{ .x = {i} }};",f"int k = sizeof(({t}){i});" if i[0]=="{" else f"int k = sizeof({t});",f"__extension__ {t} {d} = {i};",f"{t} {d};",f"{t} f(int x) {{ return {i}; }}" if i[0]!="{" else f"{t} f(void);"])
    if ch(.35): s=f"void h(int n) {{ {s} }}" if " f(int x) {" not in s else s
    return P0+" "+s
# --- nd: two errors in the stages of one declaration (K4), all contexts
SP=["int","int","int","static extern int","int char","unsigned float","_Alignas(3) int","_Alignas(y.m) int","_Alignas(struct q) int","_Alignas(u) int","_Atomic(int[2])","_Atomic(struct q)","__typeof__(y.m)","__typeof__(u)","struct { int a[-1]; }","enum s","struct q","void","__typeof__(int[-1])","_Alignas(sizeof(struct q)) int","enum { Q = 1 / 0 }","long long long","T int","_Alignas(int(void)) int","_Noreturn int","struct s","restrict int","_Alignas(8) register int"]
DC=["x","x","x[2]","x[-1]","x[*qp]","x[y.m]","x[2][]","x[]","x(void)","x(void)[2]","x[2](void)","*x","(*x)(void, int)","x(int, void)","x(int a, int a)","x[1.5]","x[u]","(*x)[-1]","x(struct s { int a; } b, int c[-1])","*x[ip]"]
AF=["","","= 1","= u","= { 1, 2 }","= \"a\"","= y.m",": 2",": 3.5",": 99","5","= 08","__asm__(\"\")","__asm__(1)","= sizeof(struct q)"]
def at2(): return f"__attribute__(({c(BA if ch(.65) else GA)}{', '+c(BA) if ch(.3) else ''}))"
def nd():
    sp=c(SP); w=sp.split(" ")
    if ch(.45):
        if "{" in sp or "(" in sp: sp=c([at2()+" "+sp,sp+" "+at2()])
        else: i=R.randrange(len(w)+1); w.insert(i,at2()); sp=" ".join(w)
    d=c(DC); a=at2() if ch(.6) else ""; f=c(AF)
    k=R.randrange(9); D=f"{sp} {d} {a} {f}".strip()
    if k<3: s=D+";"
    elif k==3: s=f"void h(void) {{ {D}; }}"
    elif k==4: s=f"struct z {{ {sp} {d} {f if f[:1]==':' else ''} {a}; }};"
    elif k==5: s=f"int f({sp} {d} {a});"
    elif k==6: s=f"int f(x) {sp} {d} {a}; {{ return 0; }}"
    elif k==7: s=f"typedef {sp} {d} {a};"
    else: s=f"{sp} {d} {a}, {at2() if ch(.3) else ''} z{c(['','[-1]','[u]',' = u'])};"
    return P0+" "+" ".join(s.split(" "))
# --- ne: attributes inside type names (K5)
def ne():
    b=c(["int","int","T","struct s","unsigned","struct q","void","__typeof__(y)","_Atomic(int)","__typeof__(int[-1])","static int","int char","u","enum e","const int"])
    a=at2() if ch(.75) else gat(); a2=at2() if ch(.25) else ""
    d=c(["","",""," *"," [2]"," [-1]"," [u]"," (void)"," (*)(void)"," (void)(void)"," (*)[-1]"," *[2]"," (int, void)"," (*)(int a, int a)"," [2][]"," []"," (*)[*qp]"])
    pos=R.randrange(5); tn={0:f"{a} {b}{d}",1:f"{b} {a}{d}",2:f"{b}{d} {a}",3:f"{b} * {a}{d}",4:f"{b} (* {a}){'(void)' if ch(.5) else '[2]'}"}[pos]
    if a2: tn=f"{a2} {tn}" if ch(.5) else f"{tn} {a2}"
    e=c(["1","y","u","y.m","sv","{ 0 }"])
    k=c([f"sizeof({tn})",f"_Alignof({tn})",f"({tn})({e})" if e[0]!="{" else f"({tn}){e}",f"sizeof({tn}) + {e if e[0]!='{' else 1}",f"_Generic(y, {tn}: 1, default: 2)",f"_Generic({e if e[0]!='{' else 1}, {tn}: 1, default: 2)",f"__builtin_offsetof({tn}, m)",f"__builtin_types_compatible_p({tn}, {tn})",f"sizeof(__typeof__({tn}))",f"sizeof(_Atomic({tn}))"])
    s=c([f"int k = {k};",f"int k[{k}];",f"void h(int n) {{ (void)({k}); }}",f"struct z {{ int k : {k}; }};",f"int k __attribute__((aligned({k})));",f"_Alignas({tn}) int k;",f"__typeof__({tn}) k{c(['','[-1]',' = u',' 5'])};",f"_Atomic({tn}) k;",f"int f(int a[{k}]);",f"void h(__builtin_va_list v) {{ __builtin_va_arg({c(['v','u','y'])}, {tn}); }}",f"int k = {k} 5;",f"_Static_assert({k}, \"\");",f"enum {{ QQ = {k} }};",f"void h(int n) {{ switch (n) {{ case {k}: ; }} }}"])
    return P0+" "+s
# --- nf: parameters and K&R followed by syntax errors (K6)
def nf():
    d=c(DC+["","[2]","(*)(void)","(int, void)","*","x(void) "]); sp=c(SP) if ch(.4) else c(["int","T","struct s","__typeof__(int)","_Atomic(int)","register int","const"])
    a=at2() if ch(.35) else gat(["unused","aligned(8)"]) if ch(.3) else ""
    t=c(["","","","= 1","= u",": 2","{ }","5","u","[2]","(void)","__asm__(\"\")","__asm__","...",", ...",", 5",";","]","= { 1 }","[[]]","[[deprecated]]","restrict","int"])
    p=f"{sp} {d} {a} {t}".strip() if ch(.8) else f"{a} {sp} {d} {t}"
    if ch(.35): p=c([f"{p}, {c(SP)} y1",f"{c(SP)} y0, {p}"])
    e=c([";",";",";"," { }","[2];","(void);"," = 0;"," 5;"," : 2;"," __attribute__((aligned(3)));",", x[-1];"," __asm__(\"\");"])
    k=R.randrange(7)
    s=[f"int f({p}){e}",f"int f({p}){e}",f"int (*f)({p}){e}",f"void h(void) {{ int f({p}){e} }}",f"struct z {{ int (*f)({p}){c([';',' : 2;',' = 1;',''])} }};",f"int f(x) {p}{c([';',';','',', y9;'])} {c(['{ return 0; }','','int z[-1];'])}",f"int k = sizeof(int (*)({p}));"][k]
    return P0+" "+s
# --- ng: members (K7)
def ng():
    M=[]
    for i in range(c((1,1,2,3))):
        n=f"m{i}"; sp=c(["int"]*4+["T","__typeof__(int)","_Atomic(int)","unsigned","_Bool","char","enum e","long","float","struct q","__typeof__(y.m)","enum s","_Alignas(8) int","struct { int a; }","union { int a; struct s b; }","const int","long long"])
        if ch(.3): sp=c([gat()+" "+sp,sp+" "+gat(),at2()+" "+sp])
        d=c([n]*4+["",f"*{n}",f"{n}[2]",f"{n}[-1]",f"({n})",f"(*{n})(int x = 5)",f"(*{n})(int = 5, int b)",f"(*{n})(int x = u, int, void)",f"{n}[]",f"{n}(void)",f"(*{n})(void (*g)(int q = 1))",f"(*{n})(int x[-1] = 5)",f"(*{n})(int x = (1, 2), int y[u])",f"{n}[y.m]"])
        w=c(["","","",": 2",": 3",": 0",": 33",": -1",": u",": y.m",": 1.5",": sizeof(struct q)",": E1",": y",": (y = 1)",": 1 ? 2 : 3",": 5 6"])
        a=c(["","",gat(),at2()]); b=c(["","","",gat(),at2()]) if w else ""
        if ch(.7) and w and a: b,a=a,""
        M.append(f"{sp} {d} {a} {w} {b}".strip()+c([";"]*6+[f", x{i};",f", x{i} : 3;",f", {gat()} y{i} : 2;",f", * {gat()} y{i};",f", {at2()} : 4;"," __asm__(\"\");"," __asm__;"," = 1;",""]))
    s=f"{c(['struct','struct','union'])} z {{ {' '.join(M)} }}{c([';',';',';',' v;',' v = { 1 };',' '+at2()+';',' __attribute__((packed));'])}"
    if ch(.2): s=f"void h(void) {{ {s} }}"
    if ch(.1): s="__extension__ "+s
    return P0+" "+" ".join(s.split())
# --- nh: `[[`, macros around attribute arguments, labels, switch, asm (K8-K10)
def nh():
    k=R.randrange(8)
    if k==0:
        o=c(["[[ x ]","[[","[[ x","[ [ x ] ","[[deprecated","[[deprecated]","[[deprecated] ]","[[deprecated]]","[[]]","[[ 0 ]"])
        s=c([f"int a, {o} ;",f"int a, {o} b;",f"int ({o} a);",f"int a{o};",f"int k = ({o});",f"int k = g{o};",f"int k = sizeof({o} int);",f"int f({o} int a);",f"int f(int a, {o} int b);",f"void h(void) {{ y = g{o}; }}",f"void h(void) {{ int a, {o} b; }}",f"void h(void) {{ vf({o}); }}",f"{o} T;",f"{o} int x;",f"int {o} x;",f"int * {o} x;",f"struct {o} zz {{ int a; }};",f"struct z {{ {o} int a; }};",f"struct z {{ int a {o}; }};",f"struct z {{ int a, {o} b; }};",f"enum {o} zz {{ ZA }};",f"enum {{ ZA {o} }};",f"typedef int X, {o} Y;",f"int (*p){o}(void);",f"int k = {{ {o} = 1 }};",f"T; {o} T; __declspec(align(8)) int x;",f"[[fallthrough]] {c(['T','struct s','const T','enum e','static T','T x','int','struct'])}; {o} T;"])
    elif k==1:
        m=c(["#define AL(n) __attribute__((aligned(n)))","#define AL(n) __attribute__((aligned(n), unused))","#define AL(n) __attribute__((vector_size(n)))","#define AL(n, ...) __attribute__((aligned(n)))","#define A1(n) aligned(n)\\n#define AL(n) __attribute__((A1(n)))","#define AL(n) n","#define X8 8 8\\n#define AL(n) __attribute__((aligned(n)))"])
        e=c(["4 8","(4 8)","4)","8, 9","4 u","u 4","*qp","sizeof(int) 8","8","X8","sizeof(int 5)","y.m","1 +","","\"a\" 3","4 5 6","3","enum e","sizeof(enum e) 3","__alignof__(g) 2"])
        s=m+"\\n"+c([f"int x AL({e});",f"int AL({e}) x;",f"struct z {{ int x AL({e}); }};",f"int f(int x AL({e}));",f"int k = sizeof(int AL({e}));",f"AL({e}) int x[-1];",f"int x[-1] AL({e});",f"void h(void) {{ int x AL({e}); }}",f"int x AL({e}) = u;"])
    elif k in(2,3):
        lab=c([at2(),gat(),"__attribute__((weak(1)))","__attribute__((regparm(9)))","__attribute__((unused))","__attribute__((unused(1)))","__attribute__((mode(ZZ)))"])
        s=f"void h(int n) {{ {c(['L:','L: M:','{ L:','if (n) L:','case_:'])} {lab} {c(['int x;','int x = u;','char x = &n;','int x','int x[-1];','static extern int x;',';','x;','n = 1;','{ }','typedef int X;','int x __attribute__((aligned(3)));','int f(void);','T x;','T;','T * x;','return;','int x __attribute__((regparm(9)));'])} }}"
        if "{ L:" in s: s+=" }"
    elif k in(4,5):
        B=[c(["default:","case 1:","case 2:","case 1 ... 3:","case y.m:","case n:","default: default:","case 1: default:"])+" "+c([";",";","break;","int x;","int x[-1];","u;","{ default: ; }","switch (n) { default: ; }","switch (n) { default: ; default: ; }","n = ;","y.m;"]) for _ in range(c((1,2,2,3,4)))]
        s=f"void h(int n) {{ switch ({c(['n','n','n','sv','u','1.5'])}) {{ {' '.join(B)} }} {c(['','','int z[-1];','u;','goto X;','5'])} }}"
    elif k==6:
        o=c(["g","*(int (*)[])ip","*(char (*)[])ip","y","sv","*qp","vf","*(void *)ip","ip","g[0]","1","\"ab\"","*(struct q (*)[])ip","(g)","*&g","u","*(int (*)[3])ip","sv.w","*(int (*)[n])ip","ga","g + 1","(int[]){ 1 }"]); q=c(["m","m","rm","g","r","X","o","V","i","mr","p","mi","im","=m","+m","=r","=g","m,r","0"])
        s=f"extern int ga[]; void h(int n) {{ __asm__(\"\" {': '+chr(34)+q+chr(34)+'('+o+')' if q[0] in '=+' else ': : '+chr(34)+q+chr(34)+'('+o+')'}{c(['',', '+chr(34)+'m'+chr(34)+'('+c(['g','y','*qp'])+')'])}); }}"
    else:
        s=f"__extension__ {c(SP)} {c(DC)} {c(['','__attribute__((aligned(0b1000)))','__attribute__((aligned(sizeof(int[0]) + 8)))','__attribute__((aligned(_Alignof(y))))','= (int[]){ 1, 2 }','= { 1, 2, }',at2()])}{c([';',';',';;','; ;;','; int zz[0];',' 5;'])}"
    return P0+("\\n" if s[0]=="#" else " ")+s
for n,k,f in(("na",1500,na),("nb",1100,nb),("nc",1100,nc),("nd",1800,nd),("ne",1300,ne),("nf",1200,nf),("ng",1200,ng),("nh",1400,nh)): save(n,k,f)
