#define CAT(a, b) a##b
int CAT(caf, \u00e9) = 1;
#define caf\u00e9 2
int sum(void) { return CAT(caf, \u00e9); }
