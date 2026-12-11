#define CAT(a, b) a##b
#define CAT2(a, b) CAT(a, b)
int sum(void) { return CAT2(un, def) + 1; }
