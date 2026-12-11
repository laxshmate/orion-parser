void release(int *p, int q);
void f(void) { int x __attribute__((cleanup(release))) = 0; (void)x; }
