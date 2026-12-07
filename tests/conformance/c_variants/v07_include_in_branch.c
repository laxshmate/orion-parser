// MACROS: A
int f(int); int g(int); int h(int); void v(void);
#ifdef A
#include "v07_inc.h"
#define USE(x) FROM_HDR(x)
#else
#define USE(x) f(x)
#endif
int t(int x) { return USE(x); }
