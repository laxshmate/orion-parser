enum { N = 4 };
int g(int (*cb)(int a[N])) { return cb != 0; }
