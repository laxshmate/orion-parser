// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef A
    if (x) {
#ifdef B
        x = f(x);
#else
        x = g(x);
#endif
    }
#endif
    return x;
}
