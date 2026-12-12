void f(void) { enum { H = sizeof ({ long double k = 0; k; }) }; _Static_assert(H == 1, "h"); }
