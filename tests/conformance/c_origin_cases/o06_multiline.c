int f(int); int g(int); int h(int, int); void v(void);
#define M3(a, b, c) a + b + c
int t(int a) {
    int r = M3(
        f(a),
        g(a),
        h(a,
          a));
    r += M3(f(1), f(2),
            f(3));
    return r;
}
