void *realloc(p, n) char *p; unsigned n; { return p; } void *g(void) { return realloc(0, 1); }
