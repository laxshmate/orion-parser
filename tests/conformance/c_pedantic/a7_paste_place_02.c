#define CAT(a, b) a##b
#define W(x) CAT(x, def)
int sum(void) { return W(un); }
