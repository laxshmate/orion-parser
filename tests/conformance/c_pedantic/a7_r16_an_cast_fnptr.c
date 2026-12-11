enum { N = 4 };
int g(void *p) { return ((int (*)(int a[N]))p)(0); }
