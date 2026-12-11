typedef long L;
void release(L *p);
void f(void) { int x __attribute__((cleanup(release))), y __attribute__((cleanup(release))); }
