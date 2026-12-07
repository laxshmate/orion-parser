int f(int); int g(int); int h(int, int); void v(void);
#define INNER(x) h(x, x)
#define OUTER(x) INNER(f(x))
#define OUTER2(x) INNER(x)
int t(int a) { return OUTER(g(a)) + OUTER2(g(a)); }
