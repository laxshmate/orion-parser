int g;
void f(void) { static int *x = &((struct { int a; }){ g }).a; }
