void release(long *p);
void f(void) { static int x __attribute__((cleanup(release))); (void)x; }
