#define DEF(a, b) defined(a##b)
#define caf\u00e9 1
#if DEF(caf, \u00e9)
int x;
#else
int x = y;
#endif
