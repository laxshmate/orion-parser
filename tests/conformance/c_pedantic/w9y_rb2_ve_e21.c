#define OM(a,b) ((a) ?: (b))
int f(int p) { return OM(p, ({ 1; })); }
