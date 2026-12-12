void f(void) { enum { H = sizeof ({ enum { Q = 3 } e = Q; e; }) }; _Static_assert(H == 2, "h"); }
