void release(p) long *p; {}
void f(void) { int x __attribute__((cleanup(release))) = 0; (void)x; }
