void f(void) { enum { H = sizeof (__typeof__(({ short k = 0; k; }))) }; _Static_assert(H == 4, "h"); }
