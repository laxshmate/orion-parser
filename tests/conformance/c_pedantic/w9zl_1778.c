struct t { int b; }; int f(x, y) struct t *x; int y __attribute__((aligned(__builtin_offsetof(struct t, b) + 8))); { return 0; }
