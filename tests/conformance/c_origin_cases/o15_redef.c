int f(int); int g(int); int h(int, int); void v(void);
#define M(x) f(x)
int t1(int a) { return M(a); }
#undef M
#define M(x) \
    g(x)
int t2(int a) { return M(a); }
