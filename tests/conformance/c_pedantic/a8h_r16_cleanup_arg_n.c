void release(int *p);
int g(void) { int x __attribute__((cleanup(release))) = 0, y[sizeof(struct Q)]; return x; }
