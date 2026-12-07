// MACROS: A
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef A
    if (x) {
        x = f(x);
#else
    if (x > 2) {
        x = g(x);
#endif
    }
    return x;
}
