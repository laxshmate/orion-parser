// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef A
    x = f(x);
#endif
    x++;
#ifdef B
    x = g(x);
#endif
    return x;
}
int u(int x) {
#ifdef A
    while (x) x = h(x);
#endif
    return x;
}
