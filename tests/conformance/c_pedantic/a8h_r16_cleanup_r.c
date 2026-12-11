void release(long *p);
void f(void) { int x __attribute__((cleanup(release))) = undeclared; }
