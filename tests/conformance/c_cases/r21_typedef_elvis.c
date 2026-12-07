typedef int T;
int x1(T T2) { return T2 ?: 1; }
int x2(int a) { T b = a ?: (T)1; return b; }
int x3(void *p) { return (T *)p ? 1 : 0; }
