void release(long *p);
void f(int x __attribute__((cleanup(release)))) { }
