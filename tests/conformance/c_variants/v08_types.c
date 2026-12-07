// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
#ifdef A
typedef int T;
#else
typedef long T;
#endif
#ifdef B
int shadow;
#endif
int t(T x) {
    T (y) = x;
#ifdef B
    shadow = f(y);
#endif
    return (int)y;
}
