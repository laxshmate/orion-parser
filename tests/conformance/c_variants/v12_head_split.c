// MACROS: A
int f(int); int g(int); int h(int); void v(void);
#ifdef A
static long
#else
int
#endif
t(int x
#ifdef A
  , int y
#endif
) {
    return f(x);
}
