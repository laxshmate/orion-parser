#define f(x) x f
f(1)(2)
f(1)(2)(3)
#define a a b
#define b a
a
b
#define g(x) g(x)+1
g(g(g(1)))
#define h(x) x
h(h(h(1)))
#define AA BB
#define BB AA
AA BB
#define F(x) x
#define G F(G
G)
#define ID(x) x
#define LP (
ID(F LP 1))
#define EMPTY
#define LPAREN (
F LPAREN 1)
F EMPTY (2)
#define CAT(a,b) a##b
#define XCAT(a,b) CAT(a,b)
CAT(CAT(1,2),3)
XCAT(XCAT(1,2),3)
#define foo foo
#define bar(x) x foo
bar(foo)
#define q(x) x
#define r q(r)
r
q(r)
#define self(x) self(x) x
self(self(1))
#define NIL(x) x
#define G_0(arg) NIL(G_1)(arg)
#define G_1(arg) NIL(arg)
G_0(42)
