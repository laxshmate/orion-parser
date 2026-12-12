void f(void) { int a[sizeof ({ short k = 0; k; }) == 4 ? 1 : -1]; (void)a; }
