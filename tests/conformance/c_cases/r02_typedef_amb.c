typedef int T;
f2(T);
void q1(void) { static T; T v = 1; (void)v; }
f3(T x) { return x + f2(x); }
int q2(void) { int T = 2; return T * 3; }
int q3(void) { T y = 4; return y + f3(y); }
