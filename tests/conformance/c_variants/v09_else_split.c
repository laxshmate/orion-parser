// MACROS: A
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef A
    if (x > 1) {
        x = f(x);
    } else
#endif
    {
        x = g(x);
    }
    return x;
}
