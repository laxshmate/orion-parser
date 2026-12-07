static x;
const y = 1;
extern z;
int g();
static s1, s2 = 2;
main() { register r = 3; auto q = 4; static t; const u = 1; return r + q + t + u + x + y + g(); }
f(a, b) int a; { return a + b; }
h(a) { return a; }
k(void) { return f(1, 2) + h(3); }
*pz(void) { return 0; }
const volatile cv = 5;
static inline si(void) { return k(); }
