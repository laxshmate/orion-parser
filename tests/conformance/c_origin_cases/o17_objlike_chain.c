int f(int); int g(int); int h(int, int); void v(void);
#define CALLF f
#define ARG (a + 1)
#define EXPR CALLF ARG
int t(int a) { return EXPR + CALLF(ARG) + f(ARG); }
