void f(char p) { enum { H = sizeof ({ long p = 0; p; }) }; _Static_assert(H == 1, "h"); }
