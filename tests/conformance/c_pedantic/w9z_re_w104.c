void *memset(p, c, n) void *p; int c; unsigned long n; { return p; } void g(char *p) { memset(p, 0, 1); }
