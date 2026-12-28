int f(struct { struct t { int a; } i; } *x, int y[sizeof(struct t)], union t z) { return 0; }
