int f(void), g(void);
void t(void) { int x = {f(), g()}; }
