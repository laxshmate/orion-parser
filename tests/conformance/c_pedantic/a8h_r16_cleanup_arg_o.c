void release(int *p);
void f(void) { int x __attribute__((cleanup(release))) __attribute__((cleanup(release))); }
