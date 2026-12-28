struct t { char c; }; void f(struct t { int a; } *x, int y[sizeof(struct t) == 4 ? 1 : -1]);
