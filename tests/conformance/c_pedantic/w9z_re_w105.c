void *memset(p, c, n) char *p; int c; int n; { return p; } void g(char *p) { memset(p, 0, 1); }
