void release(long *p);
void f(void) { for (int i __attribute__((cleanup(release))) = 0; ;) ; }
