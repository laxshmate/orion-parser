int g(void); int f(int p) { return g() ?: ({ 2; }); }
