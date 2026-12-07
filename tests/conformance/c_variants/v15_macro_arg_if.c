// MACROS: A
int f(int); int g(int); int h(int); void v(void);
#define WRAP(x) f(x)
int t(int x) {
    return WRAP(
#ifdef A
        g(x)
#else
        h(x)
#endif
    );
}
