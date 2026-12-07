int f(int);
#define SQ(x) ((x)*(x))
#define CALL(g, a) g(a)
int use(int v) {
    int r = SQ(f(v));
    if (r > 3) return CALL(f, r + 1);
    for (int i = 0; i < 2; i++) r += f(i);
    return r;
}
