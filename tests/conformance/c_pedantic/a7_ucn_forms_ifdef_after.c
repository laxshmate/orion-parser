#define CAT(a, b) a##b
int CAT(caf, \u00e9) = 1;
#ifdef caf\u00e9
int z = w;
#endif
int g(void) { return CAT(caf, \u00e9); }
