#define CAT(a, b) a##b
int CAT(caf, \u00e9) = 1;
int sum(void) { return CAT(caf, \U000000e9); }
