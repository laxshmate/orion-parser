// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
#ifdef A
int only_a(int x) { return f(x); }
#else
int only_not_a(int x) { return g(x); }
#endif
#if defined(B)
static int helper(void) { return h(1); }
#endif
int t(int x) {
#ifdef B
    return helper() + x;
#else
    return x;
#endif
}
