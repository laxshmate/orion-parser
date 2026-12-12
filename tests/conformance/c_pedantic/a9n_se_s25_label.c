void f(void) { enum { H = sizeof ({ int k = 0; L: k; }) }; _Static_assert(H == 2, "h"); }
