"""gb.py N SEED: tags in prototypes and K&R declarations, tags and typedefs and strings in attribute arguments"""
import random,sys
N=int(sys.argv[1]); R=random.Random(int(sys.argv[2])); C=R.choice
OUT=["","enum t { A0 = 8 }; ","struct t { int b; }; ","union t { int c; long d; }; ","struct t; ","typedef struct t { int b; } t; ","typedef enum t { A0 = 8 } t; ","typedef int t; ","enum t { A0 = 8 }; typedef int t; ","union t; typedef struct u { int q; } t; ","int t; ","extern struct t *gp; ", "enum u { U0 = 4 }; struct t { enum u e; }; "]
def ref(): return C(["struct t","enum t","union t"])
def dfn(): return C(["struct t { int a; }","enum t { A }","union t { int a; long b; }","struct t { struct u { int c; } d; }","struct t { enum u { B } d; }","enum t { A = 8, Z = 1 }","struct { struct t { int a; } i; }","struct __attribute__((packed)) t { char c; int a; }"])
def ty(): return C([ref,ref,dfn])() 
def dl(n): return C([f"*{n}",f"*{n}",f"{n}",f"{n}[2]",f"(*{n})(void)",f"*{n}[]",f"{n}[]",f"(*{n})[2]","*",""])
def nz(n): return C([f"*{n}",f"*{n}",f"{n}",f"**{n}",f"(*{n})[2]"])
def use(n): return C([f"int {n}[sizeof({ref()})]",f"int {n}[sizeof({ref()} *)]",f"int {n} __attribute__((aligned(sizeof({ref()}))))",f"int {n}[sizeof({dfn()})]",f"__typeof__({ty()}) *{n}",f"int (*{n})({ty()} {dl('')})",f"int (*{n})({ty()} *p, {ref()} *r)",f"_Atomic({ref()}) *{n}",f"int {n}[_Alignof({ref()})]",f"int {n}[_Generic(({ref()} *)0, default: 2)]",f"int {n}[__builtin_offsetof({ref()}, a) + 1]",f"int {n}[(sizeof(enum t)) + 1]",f"int {n} __attribute__((aligned(_Alignof({ref()} *))))",f"const {ref()} *{n}",f"int {n}[A]", f"t *{n}",f"int {n}[sizeof(t)]"])
def par(n): return f"{ty()} {dl(n)}" if R.random()<.6 else use(n)
AE=["sizeof(enum t)","sizeof(struct t)","sizeof(union t)","sizeof(enum t *)","sizeof(t)","_Alignof(enum t)","_Alignof(t)","_Alignof(struct t)","(enum t)8","(t)8","_Generic((enum t)0, default: 8)","_Generic((enum t *)0, enum t *: 8, default: 4)","_Generic(\"struct t\", char *: 8)","_Generic(\"enum t\", char *: 8, default: 4)","_Generic(\"union t {\", char *: 8)","_Generic(\"enum t { A }\", char *: 8)","_Generic(L\"struct t\", default: 8)","_Generic(\"\\\"struct t\", char *: 8)","sizeof(\"struct t\")","sizeof(\"enum t\"[0]) * 8","_Generic('\"', int: 8) + 0 * sizeof(\"struct t\")","__builtin_types_compatible_p(enum t, unsigned) * 8","__builtin_types_compatible_p(struct t *, struct t *) * 8","__builtin_offsetof(struct t, b) + 8","sizeof(__typeof__(enum t))","_Generic(\"t\", char *: 8, enum t: 4)","_Generic((char)0, char: 8, enum t: 4, struct t *: 2)","A0","sizeof(struct s { int i; }) * 2","sizeof(enum e2 { E2 })","sizeof(const enum t)","sizeof(enum t const *)","sizeof(enum t[2])","sizeof(enum t (*)(enum t))","sizeof(struct t (*)(struct t *))","sizeof(__attribute__((unused)) enum t)","sizeof(enum t __attribute__((unused)))"]
AT=["aligned({})","aligned({})","vector_size({})","alloc_size({})","nonnull({})","alloc_align({})","assume_aligned({})","aligned({}), unused","unused, aligned({})","section(\"struct t\"), aligned({})"]
def att(): return "__attribute__(("+C(AT).format(C(AE))+"))"
PRG=["","","","#pragma GCC diagnostic ignored \"-Wpedantic\"\\n","#pragma clang diagnostic error \"-Wpedantic\"\\n","#pragma clang diagnostic ignored \"-Wgnu\"\\n"]
X=[lambda:f"int f({par('x')}, {par('y')});",lambda:f"int f({par('x')}, {par('y')}, {par('z')});",lambda:f"void f({par('x')}, {par('y')});",lambda:f"int f({par('x')}, {par('y')}) {{ return 0; }}".replace("[]","[2]"),
 lambda:f"int (*f)({par('x')}, {par('y')});",lambda:f"typedef int F({par('x')}, {par('y')});",lambda:f"struct z {{ int (*f)({par('x')}, {par('y')}); }};",lambda:f"void h(void) {{ int f({par('x')}, {par('y')}); }}",
 lambda:f"int k = sizeof(int (*)({par('')}, {ref()} *));",lambda:f"int f({par('x')}); {ref()} *g;",lambda:f"int f({par('x')}), g({par('y')});",lambda:f"int f(int (*x)({par('p')}), {par('y')});",
 lambda:f"int f(x, y) {ty()} {nz('x')}; {ty()} {nz('y')}; {{ return 0; }}",lambda:f"int f(x, y) {ty()} {nz('x')}, {nz('y')}; {{ return 0; }}",lambda:f"int f(x, y, z) {ty()} {nz('x')}; {use('y')}; {ref()} {nz('z')}; {{ return 0; }}",lambda:f"int f(x) {use('x')}; {{ {ref()} *g; return 0; }}",
 lambda:f"int f(x, y) {ty()} {nz('x')}; {use('y')}; {{ return sizeof({ref()}); }}",
 lambda:f"int x {att()};",lambda:f"int *f(int a, int b) {att()};",lambda:f"int *f(int *a, int *b) {att()};",lambda:f"struct z {{ int x {att()}; }};",lambda:f"typedef int x {att()};",lambda:f"void h(void) {{ int x {att()}; }}",lambda:f"int f(int x {att()});",lambda:f"int f({ty()} *x, int y {att()});",lambda:f"int f(x, y) {ty()} *x; int y {att()}; {{ return 0; }}",lambda:f"{att()} int x;",lambda:f"struct z {{ int a; }} {att()};",lambda:f"int f(void) {{ {ty()} *p; int x {att()}; return 0; }}",lambda:f"struct z {{ {dfn()} i; int x {att()}; }};",lambda:f"enum t {{ A = 8 }} x {att()};"]
seen=set()
while len(seen)<N:
    l=C(PRG)+C(OUT)+C(X)()
    if l not in seen: seen.add(l); print(l)
