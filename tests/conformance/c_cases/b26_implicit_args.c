void a(void) { q(q(1)); kr(1, 2); p1(); }
kr(x, y) int x, y; { return x + y; }
int p1(void);
int q(int v) { while (v) { v = kr(v, -1); } return p1(); }
