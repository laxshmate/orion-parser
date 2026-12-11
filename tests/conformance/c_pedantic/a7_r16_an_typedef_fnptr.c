enum { N = 4 };
int g(void) { typedef int (*cb)(int a[N]); cb x = 0; return x != 0; }
