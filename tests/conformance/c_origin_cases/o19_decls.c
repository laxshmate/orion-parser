int f(int); int g(int); int h(int, int); void v(void);
#define DECL(T, n, init) T n = init
#define ZERO 0
#define ADD(a, b) ((a) + (b))
int t(int a) {
    DECL(int, x, f(a));
    DECL(int, y, ZERO);
    int z = ADD(x, ADD(y, 3));
    while (ADD(z, -10) > 0) z = ADD(z, -1);
    return ADD(ADD(x, y), z);
}
