// MACROS: B
// VALUES: LEVEL=1 LEVEL=3 LEVEL=5
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#if LEVEL > 2
    x = f(x);
#endif
#if LEVEL > 4
    x = g(x);
#elif defined(B)
    x = h(x);
#endif
    return x + LEVEL;
}
