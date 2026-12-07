int f(void), g(void);
void t(void) { int a[2][2] = {1, {f(), g()}}; }
