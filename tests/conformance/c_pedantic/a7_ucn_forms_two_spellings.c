#define CAT(a, b) a##b
int CAT(caf, \u00e9) = 1;
int g(void) { return CAT(caf, \U000000e9); }
