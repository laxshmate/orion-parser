#define CAT(a, b) a##b
#define caf\u00e9 1
#undef caf\u00e9
int CAT(caf, \u00e9) = 2;
int g(void) { return caf\u00e9; }
