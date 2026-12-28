struct t { char c; }; void f(struct t { int a; } *x, int y[sizeof(struct t) == 1 ? 1 : -1]);
