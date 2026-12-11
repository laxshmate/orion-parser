void release(long *p);
void f(void) { int a; int a __attribute__((cleanup(release))); }
