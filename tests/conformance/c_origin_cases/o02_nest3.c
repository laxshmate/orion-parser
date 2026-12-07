int f(int); int g(int); int h(int, int); void v(void);
#define A(x) B(x) + f(x)
#define B(x) C(x) * g(x)
#define C(x) h(x, f(x))
int t(int a) {
    return A(a) + A(f(a));
}
