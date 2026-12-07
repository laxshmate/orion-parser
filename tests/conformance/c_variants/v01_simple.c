// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef A
    x = f(x);
#endif
    if (x) x = g(x);
#ifndef B
    v();
#else
    x = h(x);
#endif
    return x;
}
