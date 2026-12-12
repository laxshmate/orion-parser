void f(void) { enum { H = sizeof ({ int k = 0; k; }) }; _Static_assert(H == 4, "h"); }
