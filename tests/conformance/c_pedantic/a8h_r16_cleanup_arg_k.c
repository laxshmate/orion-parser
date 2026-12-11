void release(int *p);
void f(void) { int x __attribute__((__cleanup__(release))), y __attribute__((cleanup(release + undeclared))); }
