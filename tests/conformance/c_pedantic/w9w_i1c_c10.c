int g;
void f(void) { static int x = ((struct { int a; int b; }){ 1, g }).a; }
