void release(long *p);
void f(void) { __attribute__((cleanup(release))) int x; }
