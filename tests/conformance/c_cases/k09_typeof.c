int f(int);
struct S { int m; } s;
typeof(f(1)) a;
__typeof__(int *) b;
__typeof(a) c;
__typeof__(s.m) d;
int g(void) { typeof(f) *fp = f; typeof(fp(1)) e = fp(2); __typeof__(c) arr[2] = {0}; __typeof__(s) t = {1}; return e + arr[0] + fp(3) + t.m + d; }
