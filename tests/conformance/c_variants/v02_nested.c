// MACROS: A B C
int f(int); int g(int); int h(int); void v(void);
int t(int x) {
#if defined(A)
    x = f(x);
# if defined(B)
    x = g(x);
#  ifdef C
    x = h(x);
#  endif
# else
    v();
# endif
#endif
    return x;
}
