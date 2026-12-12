void f(void) { enum { A = sizeof ({ short k = 0; k; }), B }; _Static_assert(B == 2, "b"); }
