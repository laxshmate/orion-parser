void release(int *p);
void f(void) { int __attribute__((cleanup(release))) x, y; long z __attribute__((cleanup(release))); }
