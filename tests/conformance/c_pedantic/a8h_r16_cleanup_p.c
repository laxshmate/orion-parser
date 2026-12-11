void release(int (*p)[3]);
void f(void) { int a[3] __attribute__((cleanup(release))); int b[4] __attribute__((cleanup(release))); }
