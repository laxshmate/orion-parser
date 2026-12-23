void g(void); int f(int); void h(void) { f(1 ? g() : g()); }
