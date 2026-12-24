#define A(x) __attribute__((x))
int a A(aligned(8)), b A(unused);
static int f(void) A(noinline); static int f(void) { return a; } int g(void) { return f(); }
