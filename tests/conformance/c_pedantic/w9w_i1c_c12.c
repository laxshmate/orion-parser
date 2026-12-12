int g;
void f(void) { static int x = ((union { int a; float b; }){ g }).a; }
