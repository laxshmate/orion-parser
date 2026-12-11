#define CAT(a, b) a##b
#define caf\u00e9 1
#if CAT(caf, \u00e9)
int x;
#else
int x = y;
#endif
