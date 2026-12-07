int f(int); int g(int); int h(int, int); void v(void);
#define LOOPV(x) _Pragma("GCC unroll 4") for (int i = 0; i < 4; i++) x += f(i)
int t(int a) {
    _Pragma("GCC diagnostic push") a = f(a);
    LOOPV(a);
    return a;
}
