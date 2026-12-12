void f(void) { enum { H = sizeof ({ double a[3]; a; }) }; _Static_assert(H == 24, "h"); }
