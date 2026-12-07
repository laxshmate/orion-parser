int h(void);
f(a, b) int a; { return a + b + h(); }
g(a) int *a; { if (a) return *a; return f(1, 2); }
k(a, b, c) char c; float b; int a; { switch (a) { case 1: return g(&a); } return (int)b + c; }
