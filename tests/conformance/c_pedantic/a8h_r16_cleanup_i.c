void release(long *p);
static int x __attribute__((cleanup(release)));
