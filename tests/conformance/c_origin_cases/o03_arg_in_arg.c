int f(int); int g(int); int h(int, int); void v(void);
#define ID(x) x
#define TWICE(x) (x) + (x)
#define APPLY(m, y) m(y)
int t(int a) {
    int r = ID(f(ID(g(a))));
    r += TWICE(f(a));
    r += APPLY(TWICE, g(r));
    r += APPLY(ID, f)(a);
    return r;
}
