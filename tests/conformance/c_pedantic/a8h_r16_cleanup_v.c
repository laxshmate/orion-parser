void release(long *p);
void f(void) { register int x __attribute__((cleanup(release))); }
