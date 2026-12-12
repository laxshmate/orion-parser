void f(void) { enum { H = sizeof ({ char *k = 0; k; }) }; _Static_assert(H == 1, "h"); }
