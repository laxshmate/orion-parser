struct q; extern struct q g(int); struct q { int x; }; int f(void) { return g(1).x; }
