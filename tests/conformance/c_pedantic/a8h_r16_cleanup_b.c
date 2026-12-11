void release(const int *p);
void f(void) { int x __attribute__((cleanup(release))) = 0; (void)x; }
