void release(volatile int *p);
void f(void) { int x __attribute__((cleanup(release))), y __attribute__((cleanup(release))); }
