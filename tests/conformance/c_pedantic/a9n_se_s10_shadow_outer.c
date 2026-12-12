void f(void) { char k; enum { H = sizeof ({ int j = 0; k; }) }; _Static_assert(H == 4, "h"); }
