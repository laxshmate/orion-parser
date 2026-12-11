void g(void);
void f(void) { __atomic_load_n(&g, 0); }
