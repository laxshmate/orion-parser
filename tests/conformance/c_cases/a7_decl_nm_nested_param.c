enum { K = 2 };
void f(int (*cb)(int m, int c[m + K]));
int g(int (*cb)(int m, int c[m])) { return cb != 0; }
