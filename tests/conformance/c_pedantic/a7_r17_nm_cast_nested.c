enum { K = 3 };
int g(void *p) { return ((int (*)(int n, int a[n][K]))p)(1, 0); }
