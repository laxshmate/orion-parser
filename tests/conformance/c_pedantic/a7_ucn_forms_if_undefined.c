#define DEF(a, b) defined(a##b)
#if DEF(caf, \u00e9)
int x = y;
#else
int x;
#endif
