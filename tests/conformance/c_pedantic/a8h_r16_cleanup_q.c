void release(int **p);
void f(void) { int a[3] __attribute__((cleanup(release))); }
