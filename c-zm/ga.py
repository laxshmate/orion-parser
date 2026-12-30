"""ga.py N SEED > stdout: specifiers that end with `)` x attributes x declarator tails x places"""
import random,sys
N=int(sys.argv[1]); R=random.Random(int(sys.argv[2]))
PRE="struct s { int m; long l; } sv; enum e { E0, E1 = 8 }; typedef int T; int y; int *ip; __builtin_va_list ap; void vf(void); "
SP=["__typeof__(int)","__typeof__(y)","__typeof__(*ip)","__typeof__(int *)","__typeof__(struct s)","__typeof__(sv.l)","__typeof__(vf)","__typeof__(int (*)(void))","__typeof__(int[2])","_Atomic(int)","_Atomic(T)","_Atomic(int *)","_Atomic(__typeof__(int))","__typeof__(_Atomic(int))","__typeof__((y))","_Alignas(8) int","int _Alignas(8)","_Alignas(int) int","int","T","struct s","long long","const __typeof__(int)","__typeof__(int) const","volatile _Atomic(int)","__typeof__(__typeof__(int) __attribute__((unused)))","__typeof__(enum e)","enum e","struct { int a; }"]
AT=["__attribute__((unused))","__attribute__((aligned(8)))","__attribute__((aligned))","__attribute__((may_alias))","__attribute__((packed))","__attribute__((unused, aligned(4)))","__attribute__((aligned(4))) __attribute__((unused))","__attribute__(())","__attribute__((deprecated(\"x\")))","__attribute__((aligned(sizeof(int))))","__attribute__((mode(SI)))","__attribute__((vector_size(16)))","__attribute__((aligned(sizeof(__typeof__(int) __attribute__((unused))))))","__extension__","__attribute__((noinline))","__attribute__((cdecl))","__attribute__((nonnull))"]
AB=["","*","**","* const","[2]","(*)[2]","(*)(void)","(*)","(void)","*[2]","(*(*)(void))[2]","* __attribute__((unused))","(* __attribute__((unused)))","(__attribute__((unused)) *)", "(* const)(int)","(*[2])(void)"]
def named(n): return [n,"*"+n,f"({n})",f"(*{n})",f"{n}[2]",f"({n})[2]",f"(*{n})(void)",f"(*{n})[2]",f"{n}(void)",f"({n})(void)",f"* const {n}",f"(*{n}[2])(int)",f"(*(*{n})(void))[2]",f"(({n}))",f"* __attribute__((unused)) {n}",f"(__attribute__((unused)) {n})",f"(__attribute__((unused)) *{n})"]
def spec():
    s=R.choice(SP); a=R.choice(AT); k=R.random()
    if k<.6: return f"{s} {a}"
    if k<.7: return f"{a} {s}"
    if k<.8: return f"{a} {s} {R.choice(AT)}"
    if k<.9: return f"{s} {a} {R.choice(['const','volatile','_Alignas(4)','const volatile'])}"
    return s
def tn():
    t=spec()+" "+R.choice(AB)
    if R.random()<.15: t+=" "+R.choice(AT)
    return t.strip()
def decl(n):
    d=R.choice(named(n))
    if R.random()<.15: d+=" "+R.choice(AT)
    return d
X=[lambda:f"int k = sizeof({tn()});",lambda:f"int k = _Alignof({tn()});",lambda:f"int k = __alignof__({tn()});",
 lambda:f"void h(void) {{ (void)({tn()})y; }}",lambda:f"void h(void) {{ (void)*({tn()})ip; }}",lambda:f"void h(void) {{ (void)({tn()}){{ 0 }}; }}",lambda:f"void h(void) {{ (void)&({tn()}){{ 0 }}; }}",
 lambda:f"int k = _Generic(y, {tn()}: 1, default: 2);",lambda:f"int k = _Generic(ip, default: 2, {tn()}: 1);",lambda:f"int k = _Generic(({tn()})0, default: 2);",
 lambda:f"void h(void) {{ (void)__builtin_va_arg(ap, {tn()}); }}",lambda:f"int k = __builtin_types_compatible_p({tn()}, int);",lambda:f"int k = __builtin_types_compatible_p(int, {tn()});",
 lambda:f"int k = __builtin_offsetof({tn()}, m);",
 lambda:f"__typeof__({tn()}) *k;",lambda:f"_Atomic({tn()}) *k;",lambda:f"_Alignas({tn()}) int k;",lambda:f"_Atomic({tn()}) k;",
 lambda:f"int f({spec()} {decl('x')});",lambda:f"int f({tn()});",lambda:f"int f(int a, {spec()} {decl('x')}, ...);",lambda:f"int f({spec()} {decl('x')}) {{ return 0; }}",lambda:f"int (*f)({spec()} {decl('x')});",lambda:f"int f({tn()}, int);",
 lambda:f"struct z {{ {spec()} {decl('x')}; int b; }};",lambda:f"struct z {{ {spec()} {decl('x')}, {decl('w')}; int b; }};",lambda:f"struct z {{ {spec()} : {R.choice(['2','0','1 + 1'])}; int b; }};",lambda:f"struct z {{ {spec()} x : 2; int b; }};",lambda:f"struct z {{ {spec()} x : 2, : 3, w : 1 {R.choice(AT)}; }};",lambda:f"union z {{ {spec()} {decl('x')}; }} uz;",lambda:f"struct z {{ {spec()} (x) : 2; int b; }};",
 lambda:f"typedef {spec()} {decl('x')};",lambda:f"{spec()} {decl('x')};",lambda:f"extern {spec()} {decl('x')}, {decl('w')};",lambda:f"static {spec()} {decl('x')};",lambda:f"{spec()} typedef x;",
 lambda:f"{spec()} f(void);",lambda:f"{spec()} *f(int a) {{ return 0; }}",lambda:f"static inline {spec()} f(void) {{ return y; }}",lambda:f"{spec()} (f)(void);",lambda:f"{spec()} (*f(void))(int);",
 lambda:f"void h(void) {{ {spec()} {decl('x')}; }}",lambda:f"void h(void) {{ for ({spec()} x = 0; x < 2; x++) ; }}",lambda:f"void h(void) {{ y = 1; {spec()} {decl('x')}; y = 2; }}",lambda:f"void h(void) {{ static {spec()} {decl('x')}; }}",lambda:f"void h(void) {{ L: ; {spec()} (x); }}",
 lambda:f"int f(x) {spec()} {decl('x')}; {{ return 0; }}",lambda:f"int f(x, w) {spec()} (x); int w; {{ return 0; }}",
 lambda:f"int x __attribute__((aligned(sizeof({tn()}))));",lambda:f"int x __attribute__((aligned(_Alignof({tn()}))));",lambda:f"int x __attribute__((aligned(_Generic(y, {tn()}: 8, default: 8))));",lambda:f"int x __attribute__((aligned(({tn()})8)));",lambda:f"int x __attribute__((aligned(__alignof__({tn()}))));",
 lambda:f"int a[sizeof({tn()})];",lambda:f"int f(int a[sizeof({tn()})]);",lambda:f"_Static_assert(sizeof({tn()}), \"\");",lambda:f"enum q {{ Q = sizeof({tn()}) }};",lambda:f"void h(void) {{ switch (y) {{ case sizeof({tn()}): ; }} }}",lambda:f"struct z {{ int b : sizeof({tn()}); }};",
 lambda:f"void h(void) {{ y = sizeof({tn()}) + ({tn()})1; }}",lambda:f"{spec()};",lambda:f"void h(void) {{ {spec()}; }}",
 lambda:f"int k = sizeof(int (*)({tn()}));",lambda:f"int k = sizeof({tn()}) * 2;"]
seen=set()
while len(seen)<N:
    l=PRE+R.choice(X)()
    if l not in seen: seen.add(l); print(l)
