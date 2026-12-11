void release(void *p);
void f(void) { const int x __attribute__((cleanup(release))) = 0; (void)x; }
