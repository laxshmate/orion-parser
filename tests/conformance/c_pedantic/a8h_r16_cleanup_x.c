void release(int *p);
void f(void) { extern int x __attribute__((cleanup(release))); }
