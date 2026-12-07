static x;
const y = 1;
extern z;
g();
static s1, s2 = 2;
main() { register r = 3; auto q = 4; static t; return r + q + t + x + y + g(); }
f(a, b) int a; { return a + b; }
h(a) { return a; }
k(void) { return f(1, 2) + h(3); }
*pz(void) { return 0; }
const volatile cv = 5;
