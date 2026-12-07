typedef int T;
int f2(T);
f3(T x) { return x + f2(x); }
int q2(void) { int T = 2; return T * 3; }
int q3(void) { T y = 4; return y + f3(y); }
void q4(void) { register T w = 1; (void)w; }
