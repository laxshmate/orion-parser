// MACROS: A __GNUC__ __linux__
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#ifdef __GNUC__
    x = f(x);
#endif
#if defined(__linux__) && defined(A)
    x = g(x);
#endif
    return x;
}
