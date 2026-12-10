const int n = 3;
void f(void) { static int a[n]; struct { int d[n]; } s; (void)a; (void)s; }
