int g;
void f(void) { static int x = ((int[2]){ g, 1 })[1]; }
