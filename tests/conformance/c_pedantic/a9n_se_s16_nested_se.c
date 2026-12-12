void f(void) { enum { H = sizeof ({ int k = 0; ({ long m = 0; m; }); }) }; _Static_assert(H == 4, "h"); }
