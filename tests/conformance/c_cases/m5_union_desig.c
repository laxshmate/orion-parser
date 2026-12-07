int f(void), g(void);
void t(void) { union { int a; int b; } u = {.b = f(), g()}; }
