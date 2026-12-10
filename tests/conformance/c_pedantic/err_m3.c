#define ID(x) x
#define BAD(x) (x +)
int f(void) { return ID(BAD(1)); }
