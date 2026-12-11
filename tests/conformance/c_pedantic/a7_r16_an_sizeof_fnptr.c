enum { N = 4 };
int g(void) { return sizeof(int (*)(int a[N * 2])); }
