#define ID(x) x
int f(void) { return ID(ID(1) 2); }
