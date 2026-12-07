// MACROS: A
int f(int); int g(int); int h(int); void v(void);
#define MODE 1
#include "v18_twice.h"
int t(int x) { return MCALL(x); }
#undef MODE
#ifdef A
#define MODE 1
#else
#define MODE 2
#endif
#undef MCALL
#include "v18_twice.h"
int u(int x) { return MCALL(x); }
