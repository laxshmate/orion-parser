// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#if 0
    this is not C @@@ ;
#endif
#ifdef A
#error "A is not supported"
#endif
#ifdef B
    x = f(x);
#endif
    return x;
}
