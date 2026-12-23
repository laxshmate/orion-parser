typedef struct { int x; } R; int f(const R *); int f(r) R *r; { return r->x; } int g(void) { R r = {1}; return f(&r); }
