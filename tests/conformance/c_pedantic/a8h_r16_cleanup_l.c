void release(_Bool p);
void f(void) { int x __attribute__((cleanup(release))) = 0; (void)x; }
