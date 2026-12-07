// MACROS: A B
int f(int); int g(int); int h(int); void v(void);
#ifdef A
#define CALL f
#else
#define CALL g
#endif
int t(int x) { return CALL(x); }
#ifdef B
#undef CALL
#define CALL h
#endif
int u(int x) { return CALL(x); }
