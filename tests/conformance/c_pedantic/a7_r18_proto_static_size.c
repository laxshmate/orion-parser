void f(int a[static 3]);
int g(void) { int x[2]; f(x); return 0; }
