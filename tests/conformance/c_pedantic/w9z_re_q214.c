struct t { struct t *n; }; struct t f(void) { struct t r = {0}; return r; }
