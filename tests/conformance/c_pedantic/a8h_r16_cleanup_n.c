void release(long *p);
void f(void) { struct X a __attribute__((cleanup(release))); }
