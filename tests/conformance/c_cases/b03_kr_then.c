f(a) int a; { return a; }
g();
h(a, b) int a; char *b; { return g() + f(a); }
g() { return 1; }
k(void) { int n = h(1, 0); while (n) n--; return n; }
