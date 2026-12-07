// MACROS: A B C
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#if defined A
    return f(x);
#elif defined B && !defined C
    return g(x);
#elif defined C
    return h(x);
#else
    return 0;
#endif
}
