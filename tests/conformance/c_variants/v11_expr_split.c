// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
    int r = f(x)
#ifdef A
        + g(x)
#endif
        ;
    return r
#ifdef B
        * h(r)
#endif
        ;
}
